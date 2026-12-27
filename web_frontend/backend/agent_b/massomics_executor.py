"""网页端核验计划锁并管理共享 Agent B 执行子进程。"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

from web_frontend.backend.agent_jobs import (
    JobEvent,
    is_cancelled,
    kill_process_group,
    register_process,
    run_bound_executor,
    unregister_process,
)

_EXECUTE_CLI = Path(__file__).resolve().parent / "execute_cli.py"


def _attempt_path(session, token):
    from uuid import UUID

    folder = session / "agent_b_attempts"
    if not isinstance(token, str) or UUID(token).hex != token or folder.is_symlink():
        raise ValueError("执行记录路径无效")
    return folder / (token + ".json")


def _load(path):
    if path.is_symlink():
        raise ValueError("执行记录不能是符号链接")
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"无法识别执行记录 {path.name}")
    return value


def current_attempt(session):
    pointer = session / "agent_b_current.json"
    if not pointer.exists():
        return None
    token = _load(pointer).get("attempt_id")
    record = _load(_attempt_path(session, token))
    if record.get("attempt_id") != token or record.get("session") != str(session):
        raise ValueError("执行记录与会话不匹配")
    return record


def interrupted_attempt(session):
    try:
        attempt = current_attempt(session)
        if attempt and attempt.get("status") in {"partial", "failed", "cancelled", "running"}:
            return attempt
    except (ValueError, OSError, KeyError, TypeError) as exc:
        logging.getLogger(__name__).warning("本会话的执行记录暂不可用：%s", exc)
    return None


def resume_option(session, review):
    """Only the explicitly recorded attempt is eligible. Never search for a run."""
    from src.run_directories import existing_run_directory

    if not review:
        return None
    try:
        attempt = interrupted_attempt(session)
        if (not attempt or attempt["plan_sha256"] != review["sha256"]
                or Path(attempt["plan_path"]).name != review["candidate"]):
            return None
        run = existing_run_directory(session, attempt["run_dir"])
        if (run / "plan_confirmation.json").is_file():
            return attempt["attempt_id"]
    except (ValueError, OSError, KeyError, TypeError) as exc:
        logging.getLogger(__name__).warning("无法读取本会话续跑记录：%s", exc)
    return None


def input_files(upload):
    """Only user inputs, including the real sample table, belong to a run."""
    from src.acquisition_inputs import is_internal_input
    for path in sorted(upload.iterdir()):
        if path.name.startswith(".") or is_internal_input(path):
            continue
        if path.is_symlink():
            raise ValueError("请将原始输入文件直接上传至本会话")
        if path.is_dir():
            yield from input_files(path)
        elif path.is_file():
            yield path


def input_stamp(path):
    stat = path.stat()
    return [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]


def input_snapshot(upload, cancelled=None, *, expected=None, stamps=None):
    """Compare names first so incremental uploads need at most one full content check."""
    import hashlib

    files = {path.relative_to(upload).as_posix(): path for path in input_files(upload)}
    if expected is not None and (not isinstance(expected, dict) or files.keys() != expected.keys()):
        return None
    result = {}
    for name, path in files.items():
        digest = hashlib.sha256()
        before = input_stamp(path)
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                if cancelled and cancelled.is_set():
                    raise InterruptedError("已取消输入核对")
                digest.update(chunk)
        if before != input_stamp(path):
            raise ValueError("输入文件正在写入，完成后可继续")
        if stamps is not None:
            stamps[name] = before
        result[name] = digest.hexdigest()
    return result


def _save_attempt(session, attempt, status, **fields):
    from agent_b.plan_facts import _atomic_json
    from datetime import datetime, timezone

    attempt.update(status=status, updated_at=datetime.now(timezone.utc).isoformat(), **fields)
    _atomic_json(_attempt_path(session, attempt["attempt_id"]), attempt)


def _find_revision_seed(session, plan, record, identity):
    """Locate the prior run inside the same session for a confirmed revised plan."""
    import hashlib
    from src.run_directories import existing_run_directory

    session_root = Path(session).resolve()
    plan_resolved = Path(plan).resolve()
    plan_sha = record.get("plan_sha256") or ""

    def _valid_seed(run_dir_raw, attempt_id_raw=None):
        if not run_dir_raw:
            return None, None
        try:
            seed_run = existing_run_directory(session_root, run_dir_raw)
        except (OSError, ValueError, TypeError):
            return None, None
        if not (seed_run / "plan_final.json").is_file():
            return None, None
        if attempt_id_raw:
            try:
                src = _load(_attempt_path(session_root, attempt_id_raw))
            except (OSError, ValueError, TypeError):
                return None, None
            if src.get("inputs") != identity["inputs"] or src.get("metadata") != identity["metadata"]:
                return None, None
            return str(seed_run), str(attempt_id_raw)
        return str(seed_run), None

    src_run = record.get("revision_source_run_dir")
    src_att = record.get("revision_source_attempt_id")
    if src_run:
        found = _valid_seed(src_run, src_att)
        if found[0]:
            return found

    attempts_dir = session_root / "agent_b_attempts"
    if not attempts_dir.is_dir():
        return None, None
    candidates = []
    for path in attempts_dir.glob("*.json"):
        try:
            data = _load(path)
        except (OSError, ValueError, TypeError):
            continue
        if data.get("status") != "awaiting_confirmation" or not data.get("revision_file"):
            continue
        rev_path = Path(data["revision_file"])
        matched = False
        try:
            if rev_path.resolve() == plan_resolved:
                matched = True
            elif plan_sha and rev_path.is_file():
                matched = hashlib.sha256(rev_path.read_bytes()).hexdigest() == plan_sha
        except OSError:
            matched = False
        if not matched:
            continue
        candidates.append((str(data.get("updated_at") or ""), data))
    candidates.sort(key=lambda item: item[0], reverse=True)
    for _, data in candidates:
        if data.get("inputs") != identity["inputs"] or data.get("metadata") != identity["metadata"]:
            continue
        found = _valid_seed(data.get("run_dir"), data.get("attempt_id"))
        if found[0]:
            return found
    return None, None


def _prepare_attempt(session, attempt, upload, plan, document, resume_from, files):
    from src.run_directories import create_run_directory, existing_run_directory
    from agent_b.plan_facts import _atomic_json
    from plan.confirmation import plan_fingerprint, verify_confirmation
    from web_frontend.backend.session_metadata import uploaded_metadata

    record = _load(session / "analysis_plan.json")
    from web_frontend.backend.metadata_editor import conversion_only
    metadata = "" if conversion_only(document) else uploaded_metadata(upload)
    if metadata and not Path(metadata).is_relative_to(upload):
        raise ValueError("样本表必须来自本会话")
    identity = dict(plan_path=str(plan), plan_fingerprint=plan_fingerprint(document),
                    plan_sha256=record["plan_sha256"], revision=record.get("session_revision"),
                    input_dir=str(upload), metadata=metadata, inputs=files)
    if resume_from:
        prior = interrupted_attempt(session)
        if not prior or prior["attempt_id"] != resume_from:
            raise ValueError("执行记录已经变化，请刷新会话，选择对应的任务")
        if any(prior.get(k) != v for k, v in identity.items() if k != "revision"):
            raise ValueError("原进度已保留。请恢复原计划、输入与样本表后继续，或确认新计划重新分析")
        run = existing_run_directory(session, prior["run_dir"])
        verify_confirmation(run, document)
    seed_fields = {}
    if not resume_from:
        seed_run, seed_att = _find_revision_seed(session, plan, record, identity)
        if seed_run:
            seed_fields = {"seed_from_run_dir": seed_run, "seed_from_attempt": seed_att}
    if not resume_from:
        run = create_run_directory(session)
    _save_attempt(session, attempt, "running", run_dir=str(run), resume_from=resume_from, **seed_fields, **identity)
    pointer = session / "agent_b_current.json"
    current = {"attempt_id": attempt["attempt_id"]}
    if pointer.exists():
        try:
            previous = _load(pointer)
            if previous.get("last_valid"):
                current["last_valid"] = previous["last_valid"]
        except (ValueError, OSError) as exc:
            logging.getLogger(__name__).warning("无法读取上一次执行指向：%s", exc)
    _atomic_json(pointer, current)
    return run


def _read_result(session, attempt, code):
    from agent_c.b_handoff import can_start_report, read_document
    from plan.retrieval import KNOWLEDGE_POLICY_GENERIC_ONLY
    from src.run_directories import existing_run_directory
    from plan.confirmation import validate_plan_lock, verify_confirmation

    run = existing_run_directory(session, attempt["run_dir"])
    path = run / "execution_receipt.json"
    if not path.is_file():
        raise ValueError(f"本次执行尚未写完，进度已保留（退出码 {code}）")
    execution = _load(path)
    if execution.get("attempt_id") != attempt["attempt_id"] or execution.get("run_dir") != str(run):
        raise ValueError("本次执行尚未更新核心回执，已保留原进度")
    status = execution.get("status")
    if status == "awaiting_confirmation" and code == 1 and execution.get("exit_code") == 3:
        from plan.schema import PlanDocument

        plan, document = validate_plan_lock(session)
        if str(plan) != attempt["plan_path"] or verify_confirmation(run, document) != attempt["plan_fingerprint"]:
            raise ValueError("原计划已经变更，请重新查看计划")
        name = execution["revision_file"]
        if Path(name).name != name or not name.startswith("plan_revision_") or not name.endswith(".json"):
            raise ValueError("本次修订文件不属于当前运行")
        from plan.confirmation import plan_fingerprint

        payload = _load(run / name)
        if plan_fingerprint(payload) != execution.get("revision_fingerprint"):
            raise ValueError("修订计划与本次回执不一致")
        draft = PlanDocument.model_validate(payload)
        if draft.plan_version != document.get("plan_version", 1) + 1:
            raise ValueError("修订版本与原计划不一致")
        return {"draft": draft, "path": run / name, "reason": execution.get("error", "")}
    partial = status == "partial"
    if (status not in {"completed", "partial"} or code != (1 if partial else 0)
            or execution.get("exit_code") != (3 if partial else 0)):
        raise ValueError(execution.get("error") or f"本次执行未完成（退出码 {code}）")
    plan, document = validate_plan_lock(session)
    if str(plan) != attempt["plan_path"] or verify_confirmation(run, document) != attempt["plan_fingerprint"]:
        raise ValueError("计划与执行记录不一致，请核对原计划")
    stats = execution.get("stats")
    stages = stats.get("total_stages") if isinstance(stats, dict) else None
    if type(stages) is not int or stages < 1:
        raise ValueError("缺少真实执行步数")
    final = read_document(run, "plan_final.json")
    if final.get("plan_fingerprint") != attempt["plan_fingerprint"]:
        raise ValueError("最终执行记录与确认计划不一致")
    read_document(run, "artifact_manifest.json")
    if not can_start_report(execution):
        raise ValueError(execution.get("report_error") or "没有可核验的分析结果")
    return dict(agent="B", backend="massomics", status="partial" if partial else "success",
                attempt_id=attempt["attempt_id"], had_tool_failure=partial,
                plan_path=str(plan), results_dir=str(run), run_dir=str(run), code_root=str(_EXECUTE_CLI.parents[3]),
                execution_receipt_path=str(path), plan_execution_path=str(run / "plan_confirmed.json"),
                plan_final_path=str(run / "plan_final.json"), run_summary_path=str(run / "run_summary.json"),
                knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY, error=execution.get("error"),
                n_stages=stages, execution=execution)


async def _publish(session, attempt, receipt):
    from agent_b.plan_facts import _atomic_json
    from datetime import datetime, timezone

    receipt["finished_at"] = datetime.now(timezone.utc).isoformat()
    # Writes are independent. C already has the verified run, even during a storage outage.
    warnings = {}
    for path, payload in (
        (_attempt_path(session, attempt["attempt_id"]), {**attempt, **receipt}),
        (session / "agent_b_receipt.json", receipt),
        (session / "agent_b_current.json", {
            "attempt_id": attempt["attempt_id"],
            "last_valid": {"attempt_id": attempt["attempt_id"], "run_dir": receipt["run_dir"]},
        }),
    ):
        for retry in range(3):
            try:
                _atomic_json(path, payload)
                break
            except OSError as exc:
                if retry == 2:
                    warnings[path.name] = f"{path.name} 未能保存（{exc}），本次分析结果已核实，继续交给 C"
                else:
                    await asyncio.sleep(0.1)
    return warnings


async def _reap_process(proc, session_id):
    try:
        return await proc.wait()
    finally:
        if proc.returncode is not None:
            unregister_process(session_id, proc.pid)


async def _stop_process(proc, waiter):
    # Drain unread pipe data even if the caller stopped consuming log lines.
    kill_process_group(proc.pid)

    async def finish():
        if proc.stdout is not None:
            while await proc.stdout.read(65536):
                pass
        await waiter

    cleanup = asyncio.create_task(finish())
    try:
        await asyncio.wait_for(asyncio.shield(cleanup), timeout=3.0)
    except asyncio.TimeoutError:
        # 子进程的后代也可能持有输出管道。超时后清理整个独立进程组。
        kill_process_group(proc.pid, force=True)
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await asyncio.shield(cleanup)


async def stream_massomics_b_execution(
    *,
    paths: dict[str, str],
    session_id: str,
    plan_path: str | Path | None = None,
    goal_text: str = "",
    resume_attempt: str | None = None,
    cancel_event: Optional[asyncio.Event] = None,
    should_stop: Optional[Callable[[], Awaitable[bool]]] = None,
) -> AsyncIterator[dict[str, Any]]:
    """按已确认的 ``plan_*.json`` 启动独立 B 进程，流式转发日志。"""
    from uuid import uuid4
    from web_frontend.backend.session_storage import analysis_workspace
    from web_frontend.backend.plan_lock import validate_plan_lock

    async def stop_requested():
        return is_cancelled(cancel_event) or (should_stop is not None and await should_stop())

    b_root = _EXECUTE_CLI.parents[3]
    outputspace = Path(paths["outputspace"]).absolute()
    attempt = {"attempt_id": uuid4().hex, "session": str(outputspace)}
    started = False
    finished = False
    try:
        from src.run_directories import existing_run_directory
        from src.runtime_paths import resolve_runtime_paths

        existing_run_directory(resolve_runtime_paths(b_root).outputspace, outputspace)
        history = _attempt_path(outputspace, attempt["attempt_id"]).parent
        history.mkdir(exist_ok=True)
        _save_attempt(outputspace, attempt, "preparing", resume_from=resume_attempt)
        started = True
        upload, session = await asyncio.to_thread(analysis_workspace, b_root, outputspace.name)
        if session != outputspace:
            raise ValueError("会话已切换，请刷新后继续")
        plan, document = validate_plan_lock(session)
        if plan_path and Path(plan_path).resolve() != plan:
            raise ValueError("执行路径与用户确认的计划不一致，请重新确认")

        yield {"delta": (
            "⚙️ **Agent B**：MassOmics 执行器（独立进程）\n"
            f"- 网页会话目录：`{session}`\n- 计划：`{plan.name}`\n"
            f"- 数据目录：`{upload}`\n- 正在核对本次输入…\n\n"
        )}
        stamps = {}
        cancelled, files = await run_bound_executor(
            lambda: input_snapshot(upload, cancel_event, stamps=stamps),
            session_id=session_id, cancel_event=cancel_event, should_stop=stop_requested,
        )
        if cancelled or await stop_requested():
            yield {"cancelled": True}
            return
        if not files:
            raise ValueError("当前会话尚无输入文件，进度已保留，请在本会话补传原始数据")
        attempt["input_stamps"] = stamps
        run = _prepare_attempt(session, attempt, upload, plan, document, resume_attempt, files)
        action = "继续上次" if resume_attempt else "新建"
        seed_note = (
            f"- 复用前置运行已完成步骤：`{attempt['seed_from_run_dir']}`\n"
            if attempt.get("seed_from_run_dir") else ""
        )
        yield {"delta": f"- {action} B 运行目录：`{run}`\n{seed_note}- 执行编号：`{attempt['attempt_id']}`\n\n"}
        if await stop_requested():
            yield {"cancelled": True}
            return

        env = os.environ.copy()
        env["PYTHONPATH"] = str(b_root)
        env["PATH"] = str(Path(sys.executable).resolve().parent) + os.pathsep + env.get("PATH", "")
        proc = await asyncio.create_subprocess_exec(
            sys.executable, str(_EXECUTE_CLI), "--plan", str(plan),
            "--outputspace", str(session), "--attempt", attempt["attempt_id"],
            cwd=str(b_root), env=env, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True,
        )
        register_process(session_id, proc.pid)
        waiter = asyncio.create_task(_reap_process(proc, session_id))
        if isinstance(cancel_event, JobEvent):
            cancel_event.hold_until_done(waiter)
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
                yield {"delta": line.decode("utf-8", errors="replace").rstrip("\n") + "\n"}
            while not cancelled and not waiter.done():
                await asyncio.wait((waiter,), timeout=0.4)
                cancelled = await stop_requested()
            if not cancelled:
                returncode = await asyncio.shield(waiter)
        finally:
            if not waiter.done():
                await _stop_process(proc, waiter)
        if cancelled or await stop_requested():
            yield {"delta": "\n\n⚠️ **已终止**：Agent B 子进程已停止。\n"}
            yield {"cancelled": True}
            return
        for retry in range(3):
            try:
                receipt = await asyncio.to_thread(_read_result, session, attempt, returncode)
                break
            except (OSError, ValueError):
                if retry == 2:
                    raise
                await asyncio.sleep(0.1)
        if await stop_requested():
            yield {"cancelled": True}
            return
        if "draft" in receipt:
            from web_frontend.backend.plan_lock import register_plan_candidate

            if validate_plan_lock(session) != (plan, document):
                raise ValueError("计划已更新，请查看最新版本")
            markdown = receipt["draft"].to_markdown()
            register_plan_candidate(
                session,
                receipt["path"],
                markdown=markdown,
                revision_source_run_dir=str(run),
                revision_source_attempt_id=attempt["attempt_id"],
            )
            _save_attempt(session, attempt, "awaiting_confirmation", revision_file=str(receipt["path"]))
            finished = True
            yield {"plan_ready": True, "delta": (receipt.get("reason") or "A 已调整未完成步骤，请重新确认。") + "\n" + markdown}
            return
        warnings = await _publish(session, attempt, receipt)
        finished = True
        for warning in warnings.values():
            yield {"delta": f"⚠️ {warning}\n"}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        if started:
            finished = True
            try:
                _save_attempt(outputspace, attempt, "failed", error=str(exc))
            except OSError as error:
                yield {"delta": f"本次执行记录未写入：{error}\n"}
        yield {"error": f"Agent B：{exc}"}
        return
    finally:
        if started and not finished:
            _save_attempt(outputspace, attempt, "cancelled")

    plot_root = run
    try:
        from web_frontend.backend.plot_edit_service import ensure_default_plot_configs

        counts = {}
        cancelled, plots = await run_bound_executor(
            lambda: ensure_default_plot_configs(
                plot_root, session_root=outputspace, counts=counts,
                upload_dir=upload if upload.is_dir() else None,
                goal_text=goal_text,
                use_literature=True,
            ),
            session_id=session_id, cancel_event=cancel_event, should_stop=stop_requested,
        )
        if cancelled:
            yield {"cancelled": True}
            return
        if any(counts.values()):
            yield {"delta": f"已新增 {len(plots)} 份配置、{counts['previews']} 份预览、{counts['images']} 张图片，"
                            f"{counts['failed']} 项未完成。\n"}
    except Exception as exc:
        yield {"delta": f"ℹ️ 未完成图件编辑资料准备：{exc}\n"}

    partial = receipt["status"] == "partial"
    if partial:
        reason = receipt.get("error") or "部分步骤未完成"
        message = f"⚠️ **Agent B 部分完成**：{reason}。仅交接已核验的结果。"
    else:
        message = f"🎉 **Agent B 执行完毕**（{receipt['n_stages']} 个步骤）。"
    yield {
        "delta": f"\n\n---\n{message}\n结果已写入 **{plot_root}/**。\n",
        "execute_done": True,
        "had_tool_failure": partial,
        "agent_b_status": receipt["status"],
        "run_dir": str(run),
        "attempt_id": attempt["attempt_id"],
        "agent_b_receipt": (None if "agent_b_receipt.json" in warnings
                            else str(session / "agent_b_receipt.json")),
        "knowledge_policy": receipt.get("knowledge_policy"),
    }
