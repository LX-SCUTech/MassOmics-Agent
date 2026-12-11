"""网页侧 Agent B：子进程调用 MassOmics-Agent-B 执行器（与 A/C 分离）。

Legacy one-shot plans still run through ``execute_cli.py`` unchanged. Staged plans
(``execution_strategy=staged_autonomous_replanning``) are executed by the shared
``ActAgent`` inside the same subprocess, so Agent A replans autonomously from B's
``scientific_diagnostic.json`` without intermediate user approval. The active
knowledge policy defaults to ``generic_only``; application-literature plot styles
are disabled in that mode and the policy is recorded for Agent C.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

from web_frontend.backend.agent_backends import (
    massomics_b_available,
    massomics_b_root,
    massomics_root,
)
from web_frontend.backend.agent_b.plan_locate import find_massomics_plan_json
from web_frontend.backend.agent_jobs import (
    is_cancelled,
    kill_process_group,
    register_process,
    run_bound_executor,
    unregister_process,
)

_EXECUTE_CLI = Path(__file__).resolve().parent / "execute_cli.py"

DEFAULT_KNOWLEDGE_POLICY = "generic_only"
KNOWLEDGE_POLICY_ENV = "MOA_KNOWLEDGE_POLICY"
STAGED_EXECUTION_STRATEGY = "staged_autonomous_replanning"


def web_knowledge_policy() -> str:
    """Same policy as Agent A/CLI: generic-only unless explicitly overridden."""
    raw = (os.environ.get(KNOWLEDGE_POLICY_ENV) or "").strip()
    return raw or DEFAULT_KNOWLEDGE_POLICY


def literature_styles_enabled(policy: str | None = None) -> bool:
    """Application-literature plot styling is disabled under generic-only."""
    return (policy or web_knowledge_policy()).strip().casefold() != DEFAULT_KNOWLEDGE_POLICY


def _plan_is_staged(plan_path: Path) -> bool:
    try:
        document = json.loads(plan_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if not isinstance(document, dict):
        return False
    if str(document.get("execution_strategy") or "") != STAGED_EXECUTION_STRATEGY:
        return False
    return any(
        str((step or {}).get("phase") or "").strip()
        for step in (document.get("steps") or [])
        if isinstance(step, dict)
    )


def _metadata_csv(upload_dir: str) -> str:
    path = Path(upload_dir) / "metadata.csv"
    return str(path.resolve()) if path.is_file() else ""


def _b_data_dir(upload: Path) -> Path:
    """转换工具只扫目录下的 *.raw，会话文件通常在 upload/raw/。"""
    raw_dir = upload / "raw"
    if raw_dir.is_dir() and (
        any(raw_dir.glob("*.raw")) or any(raw_dir.glob("*.RAW"))
    ):
        return raw_dir
    return upload


def _record_knowledge_policy(outputspace: Path, policy: str) -> Path:
    """Persist the active policy where Agent C reads the session results."""
    path = outputspace / "knowledge_policy.json"
    if path.is_file():
        try:
            recorded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ValueError("unreadable task knowledge policy") from exc
        if not isinstance(recorded, dict) or recorded.get("knowledge_policy") not in {"generic_only", "legacy"}:
            raise ValueError("invalid task knowledge policy")
        if recorded.get("analysis_context") == "benchmark_blind" and recorded["knowledge_policy"] != "generic_only":
            recorded.update(knowledge_policy="generic_only", memory_isolated=True)
            try:
                path.write_text(json.dumps(recorded, ensure_ascii=False, indent=2), encoding="utf-8")
            except OSError as exc:
                raise RuntimeError(json.dumps({
                    "code": "knowledge_policy_write_failed", "path": str(path),
                    "error_type": type(exc).__name__, "message": str(exc),
                    "knowledge_policy": "generic_only",
                }, ensure_ascii=False)) from exc
        return path
    try:
        path.write_text(
            json.dumps(
                {
                    "knowledge_policy": policy,
                    "memory_isolated": policy.strip().casefold() == DEFAULT_KNOWLEDGE_POLICY,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except OSError as exc:
        raise RuntimeError(json.dumps({
            "code": "knowledge_policy_write_failed",
            "path": str(path),
            "error_type": type(exc).__name__,
            "message": str(exc),
            "knowledge_policy": policy,
        }, ensure_ascii=False)) from exc
    return path


async def stream_massomics_b_execution(
    *,
    paths: dict[str, str],
    session_id: str,
    project_root: Path | None = None,
    plan_path: str | Path | None = None,
    goal_text: str = "",
    cancel_event: Optional[asyncio.Event] = None,
    should_stop: Optional[Callable[[], Awaitable[bool]]] = None,
) -> AsyncIterator[dict[str, Any]]:
    """按已确认的 ``plan_*.json`` 启动独立 B 进程，流式转发日志。"""
    b_root = massomics_b_root(project_root)
    if not massomics_b_available(project_root):
        yield {
            "error": (
                "未找到 MassOmics Agent B 工作区（需要 src/executor.py 与 "
                "src/massomics_adapter.py）。请在 MassOmics-Agent 仓库根启动网页，"
                "或设置 WEB_MASSOMICS_B_ROOT。"
            )
        }
        return

    outputspace = Path(paths["outputspace"])
    upload = Path(paths.get("upload") or paths.get("inputspace") or "")
    resolved_plan = Path(plan_path).expanduser().resolve() if plan_path else None
    if resolved_plan is not None and not resolved_plan.is_file():
        yield {"error": f"指定的计划不存在: {resolved_plan}"}
        return
    plan_path = resolved_plan or find_massomics_plan_json(outputspace, upload)
    if plan_path is None:
        yield {
            "error": (
                "未找到 Agent A 产出的 MassOmics 计划（plan_*.json）。"
                "请先完成规划并确认计划后再执行。"
            )
        }
        return

    receipt_path = outputspace / "agent_b_receipt.json"
    adapted_path = outputspace / "agent_b_adapted_plan.json"
    metadata = _metadata_csv(str(upload))
    data_dir = _b_data_dir(upload)
    outputspace.mkdir(parents=True, exist_ok=True)

    policy = web_knowledge_policy()
    staged = _plan_is_staged(plan_path)
    try:
        policy_record = _record_knowledge_policy(outputspace, policy)
    except RuntimeError as exc:
        yield {"error": str(exc)}
        return
    if policy_record.is_file():
        policy = json.loads(policy_record.read_text(encoding="utf-8"))["knowledge_policy"]
    a_root = massomics_root(project_root)
    yield {
        "delta": (
            "⚙️ **Agent B**：MassOmics 执行器（独立进程）\n"
            f"- 工作区：`{b_root}`\n"
            f"- 计划：`{plan_path.name}`\n"
            f"- 数据：`{data_dir}`\n"
            f"- 结果目录：`{outputspace}`\n"
            f"- 知识策略：`{policy}`"
            + ("（应用文献样式已禁用）" if not literature_styles_enabled(policy) else "")
            + "\n"
            f"- 执行方式：{'分阶段自主重规划（共享 ActAgent）' if staged else '一次性计划'}\n\n"
        )
    }

    env = os.environ.copy()
    # Keep b_root first so the B executor wins; append the A root as a fallback
    # so the shared ActAgent/Planner package resolves in nested layouts.
    env["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(b_root), str(a_root)) if part
    )
    env["MASSOMICS_B_ROOT"] = str(b_root)
    env["WEB_MASSOMICS_B_ROOT"] = str(b_root)
    env["WEB_MASSOMICS_ROOT"] = str(a_root)
    env[KNOWLEDGE_POLICY_ENV] = policy
    py_bin = str(Path(sys.executable).resolve().parent)
    env["PATH"] = py_bin + os.pathsep + env.get("PATH", "")

    command = [
        sys.executable,
        str(_EXECUTE_CLI),
        "--plan",
        str(plan_path),
        "--data",
        str(data_dir.resolve()),
        "--outputspace",
        str(outputspace.resolve()),
        "--receipt",
        str(receipt_path.resolve()),
        "--adapted-plan",
        str(adapted_path.resolve()),
    ]
    if metadata:
        command.extend(["--metadata", metadata])

    async def stop_requested():
        return is_cancelled(cancel_event) or (should_stop is not None and await should_stop())

    if await stop_requested():
        yield {"cancelled": True}
        return
    proc = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(b_root),
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    register_process(session_id, proc.pid)
    cancelled = False
    try:
        assert proc.stdout is not None
        while True:
            if await stop_requested():
                cancelled = True
                break
            try:
                line = await asyncio.wait_for(proc.stdout.readline(), timeout=0.4)
            except asyncio.TimeoutError:
                continue
            if not line:
                break
            text = line.decode("utf-8", errors="replace")
            if not text.endswith("\n"):
                text += "\n"
            yield {"delta": text}

        if cancelled or await stop_requested():
            kill_process_group(proc.pid)
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                proc.kill()
            yield {"delta": "\n\n⚠️ **已终止**：Agent B 子进程已停止。\n"}
            yield {"cancelled": True}
            return

        returncode = await proc.wait()
    finally:
        if proc.returncode is None:
            kill_process_group(proc.pid)
        unregister_process(session_id, proc.pid)

    receipt: dict[str, Any] = {}
    if receipt_path.is_file():
        try:
            loaded = json.loads(receipt_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                receipt = loaded
        except json.JSONDecodeError:
            receipt = {}

    if not receipt:
        yield {"error": f"Agent B 未写入回执（退出码 {returncode}）"}
        return

    # B 的 mixOmics ggplot 不是文献图；generic_only 下禁用应用文献样式，
    # 仅按通用绘图契约渲染可编辑 PNG。分阶段运行的产物在时间戳 run_dir 下。
    use_literature = literature_styles_enabled(policy)
    plot_root = Path(str(receipt.get("run_dir") or outputspace))
    try:
        from web_frontend.backend.plot_edit_service import ensure_default_plot_configs

        cancelled, plots = await run_bound_executor(
            lambda: ensure_default_plot_configs(
                plot_root,
                upload_dir=upload if upload.is_dir() else None,
                goal_text=goal_text,
                project_root=project_root,
                use_literature=use_literature,
            ),
            session_id=session_id, cancel_event=cancel_event, should_stop=stop_requested,
        )
        if cancelled:
            yield {"cancelled": True}
            return
        n_lit = len(plots)
        if n_lit:
            style = "文献样式" if use_literature else "通用样式（generic_only 已禁用应用文献样式）"
            yield {"delta": f"📚 已按{style}首次渲染 {n_lit} 张结果图（Vega-Lite）。\n"}
    except Exception as exc:
        yield {"delta": f"ℹ️ 首渲跳过：{exc}\n"}

    had_failure = bool(receipt.get("had_tool_failure")) or returncode != 0
    status = str(receipt.get("status") or ("failed" if had_failure else "success"))
    run_dir_text = str(receipt.get("run_dir") or outputspace)
    if had_failure:
        err = str(receipt.get("error") or "").strip()
        extra = f"：{err}" if err else f"（退出码 {returncode}）"
        yield {
            "delta": (
                f"\n\n---\n⚠️ **Agent B 未完全成功**（status={status}）{extra}\n"
                f"回执：`{receipt_path.name}`\n"
            )
        }
        if not receipt.get("stages"):
            yield {"error": err or f"Agent B 退出码 {returncode}"}
            return
        done: dict[str, Any] = {
            "delta": f"部分阶段已写入 `{run_dir_text}`。\n",
            "execute_done": True,
            "had_tool_failure": True,
            "agent_b_receipt": str(receipt_path),
            "knowledge_policy": policy,
        }
        yield done
        return

    n_stages = int(receipt.get("n_stages") or 0)
    yield {
        "delta": (
            f"\n\n---\n🎉 **Agent B 执行完毕**（{n_stages} 个阶段）。\n"
            f"结果已写入 **{run_dir_text}/**。\n"
        ),
        "execute_done": True,
        "had_tool_failure": False,
        "agent_b_receipt": str(receipt_path),
        "knowledge_policy": policy,
    }


__all__ = [
    "DEFAULT_KNOWLEDGE_POLICY",
    "literature_styles_enabled",
    "stream_massomics_b_execution",
    "web_knowledge_policy",
]
