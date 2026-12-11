"""Agent B 独立入口：必须在 MassOmics-Agent-B 的 PYTHONPATH 下运行。

网页编排器通过子进程调用本文件，避免与本仓库 ``src/`` 以及 Agent A/C 抢同一解释器路径。
不调用 ``src.agent.Agent.run()``（那会重做规划并写报告）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

DEFAULT_KNOWLEDGE_POLICY = "generic_only"
KNOWLEDGE_POLICY_ENV = "MOA_KNOWLEDGE_POLICY"
STAGED_EXECUTION_STRATEGY = "staged_autonomous_replanning"


def knowledge_policy() -> str:
    """Same knowledge policy as the CLI/Web Agent A (generic-only by default)."""
    raw = (os.environ.get(KNOWLEDGE_POLICY_ENV) or "").strip()
    if not raw:
        return DEFAULT_KNOWLEDGE_POLICY
    try:
        from plan.retrieval import normalize_knowledge_policy

        return normalize_knowledge_policy(raw)
    except Exception:
        return raw.casefold()


def _b_root() -> Path:
    env = (os.environ.get("MASSOMICS_B_ROOT") or os.environ.get("WEB_MASSOMICS_B_ROOT") or "").strip()
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parents[3]


def _bind_b_src(b_root: Path) -> None:
    root = str(b_root)
    if root in sys.path:
        sys.path.remove(root)
    sys.path.insert(0, root)
    _stub_optional_b_rag()


def _stub_optional_b_rag() -> None:
    """B 的 src.prompt 在 import 时拉 llama_index；缺依赖时跳过 RAG，不挡住执行。"""
    try:
        import llama_index.core  # noqa: F401
        return
    except ImportError:
        pass
    if "src.build_RAG_private" in sys.modules:
        return
    import types

    stub = types.ModuleType("src.build_RAG_private")
    stub.preload_retriever = lambda *args, **kwargs: None
    stub.retrive = lambda *args, **kwargs: []
    sys.modules["src.build_RAG_private"] = stub
    print("[Agent B] ⚠️ 当前解释器没有 llama_index，已跳过 B 侧 RAG 导入", flush=True)


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _json_receipt_value(value: Any) -> Any:
    """Keep JSON data while excluding process-local objects from receipts."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {
            str(key): safe_value
            for key, item in value.items()
            if key != "artifact_manifest_object"
            and (safe_value := _json_receipt_value(item)) is not _OMIT
        }
    if isinstance(value, (list, tuple)):
        return [safe for item in value if (safe := _json_receipt_value(item)) is not _OMIT]
    return _OMIT


_OMIT = object()


def _receipt_status(run: Any) -> str:
    if getattr(run, "aborted", False):
        return "aborted"
    results = list(getattr(run, "results", None) or [])
    if any(getattr(r, "status", "") == "failed" for r in results):
        return "failed"
    if not results:
        return "failed"
    return "success"


def is_staged_plan(document: Any) -> bool:
    """True only for an explicit staged plan with at least one phased step."""
    if not isinstance(document, dict):
        return False
    if str(document.get("execution_strategy") or "") != STAGED_EXECUTION_STRATEGY:
        return False
    return any(
        str((step or {}).get("phase") or "").strip()
        for step in (document.get("steps") or [])
        if isinstance(step, dict)
    )


def staged_receipt(
    *,
    outcome: dict[str, Any],
    plan_path: str | Path,
    outputspace: str | Path,
    b_root: str | Path,
    knowledge_policy_value: str | None = None,
) -> dict[str, Any]:
    """Map the shared ActAgent outcome onto the legacy Web B receipt contract."""
    status = {"completed": "success", "partial": "partial"}.get(
        str(outcome.get("status") or ""), "failed"
    )
    phases = [item for item in (outcome.get("phases") or []) if isinstance(item, dict)]
    run_dir = str(outcome.get("run_dir") or outputspace)
    return {
        "agent": "B",
        "backend": "massomics",
        "status": status,
        "had_tool_failure": status != "success",
        "plan_path": str(plan_path),
        # Staged artifacts live in a timestamp run dir under the session outputspace,
        # so C reads the real artifact root while the legacy keys stay present.
        "results_dir": run_dir,
        "outputspace": str(outputspace),
        "run_dir": run_dir,
        "b_root": str(b_root),
        "code_root": str(b_root),
        "plan_initial_path": str(Path(run_dir) / "plan_initial.json"),
        "plan_execution_path": str(Path(run_dir) / "plan_execution.json"),
        "plan_final_path": str(Path(run_dir) / "plan_final.json"),
        "run_summary_path": str(Path(run_dir) / "run_summary.json"),
        "execution_receipt_path": str(Path(run_dir) / "execution_receipt.json"),
        "n_stages": len(phases),
        "stats": {},
        "aborted": False,
        "abort_reason": outcome.get("replan_error") or None,
        "stages": phases,
        "stage_output_dirs": [],
        "execution_strategy": STAGED_EXECUTION_STRATEGY,
        "knowledge_policy": knowledge_policy_value or knowledge_policy(),
        "diagnostic_path": str(outcome.get("diagnostic_path") or ""),
        "revised_plan_path": str(outcome.get("revised_plan_path") or ""),
        "replan_trace_path": str(outcome.get("replan_trace_path") or ""),
        "degraded_reasons": list(outcome.get("degraded_reasons") or []),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }


def _execute_staged_plan(
    *,
    document: dict[str, Any],
    plan_path: Path,
    data_path: Path,
    metadata: str,
    outputspace: Path,
    receipt_path: Path,
    b_root: Path,
) -> int:
    """Run the staged plan through the shared ActAgent + Planner (no user prompts)."""
    policy = knowledge_policy()
    print(f"[Agent B] 分阶段自主执行（共享 ActAgent，知识策略 {policy}）", flush=True)
    try:
        from web_frontend.backend.agent_a.massomics_planner import run_staged_massomics_plan

        outcome = run_staged_massomics_plan(
            plan_doc=document,
            plan_path=plan_path,
            data_path=data_path,
            metadata_path=metadata,
            outputspace=outputspace,
            run_output_dir=outputspace,
            project_root=b_root,
        )
    except Exception as exc:  # noqa: BLE001 - report, never silently fall back to one-shot
        payload = {
            "agent": "B",
            "backend": "massomics",
            "status": "failed",
            "had_tool_failure": True,
            "error": str(exc),
            "traceback": traceback.format_exc(),
            "plan_path": str(plan_path),
            "results_dir": str(outputspace),
            "b_root": str(b_root),
            "execution_strategy": STAGED_EXECUTION_STRATEGY,
            "knowledge_policy": policy,
            "n_stages": 0,
            "stages": [],
            "finished_at": datetime.now().isoformat(timespec="seconds"),
        }
        _write_json(receipt_path, payload)
        print(f"[Agent B] ❌ 分阶段执行失败: {exc}", flush=True)
        return 2

    payload = staged_receipt(
        outcome=outcome, plan_path=plan_path, outputspace=outputspace,
        b_root=b_root, knowledge_policy_value=policy,
    )
    _write_json(receipt_path, payload)
    print(
        f"[Agent B] 分阶段回执: status={payload['status']} "
        f"phases={payload['n_stages']} → {receipt_path}",
        flush=True,
    )
    return 0 if payload["status"] == "success" else 1


def _execute_one_shot_plan(*, document: dict[str, Any], plan_path: Path,
                           data_path: Path, metadata: str, outputspace: Path,
                           receipt_path: Path, code_root: Path) -> int:
    """Use the repository CLI execution core for every non-staged Web plan."""
    from src.run_directories import create_run_directory

    run_dir = create_run_directory(outputspace)
    initial_plan_path = run_dir / "plan_initial.json"
    execution_plan_path = run_dir / "plan_execution.json"
    _write_json(initial_plan_path, document)
    _write_json(execution_plan_path, document)
    try:
        from run_executor import run_execution

        outcome = run_execution(
            plan_path=str(plan_path), data_path=str(data_path),
            metadata_path=metadata, outputspace=str(outputspace),
            goal=str(document.get("goal") or "Execute the confirmed analysis plan"),
            run_output_dir=str(run_dir),
        )
    except Exception as exc:  # noqa: BLE001 - persist the shared runner failure
        outcome = {"status": "failed", "error": str(exc), "exit_code": 2,
                   "run_dir": str(run_dir)}
    actual_run_dir = Path(str(outcome.get("run_dir") or run_dir))
    actual_run_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "agent": "B", "backend": "massomics",
        "status": {"completed": "success", "partial": "partial"}.get(
            str(outcome.get("status") or ""), "failed"),
        "had_tool_failure": outcome.get("status") not in {"completed", "success"},
        "plan_path": str(plan_path), "results_dir": str(actual_run_dir),
        "run_dir": str(actual_run_dir), "code_root": str(code_root),
        "execution_receipt_path": outcome.get("receipt_path"),
        "plan_initial_path": str(actual_run_dir / "plan_initial.json"),
        "plan_execution_path": str(actual_run_dir / "plan_execution.json"),
        "plan_final_path": str(actual_run_dir / "plan_final.json"),
        "run_summary_path": str(actual_run_dir / "run_summary.json"),
        "knowledge_policy": knowledge_policy(), "error": outcome.get("error"),
        "execution": _json_receipt_value(outcome),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    _write_json(receipt_path, _json_receipt_value(payload))
    print(f"[Agent B] 共享 run_executor 回执: status={payload['status']} → {receipt_path}", flush=True)
    return 0 if payload["status"] == "success" else 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Agent B：执行已确认的 MassOmics PlanDocument")
    parser.add_argument("--plan", required=True, help="A 产出的 plan_*.json")
    parser.add_argument("--data", required=True, help="会话 inputspace")
    parser.add_argument("--outputspace", required=True, help="会话 outputspace（即 C 的 results_dir）")
    parser.add_argument("--receipt", required=True, help="回执 JSON 路径")
    parser.add_argument("--metadata", default="", help="可选 metadata.csv")
    parser.add_argument("--adapted-plan", default="", help="规范化后的计划落盘路径")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    b_root = _b_root()
    _bind_b_src(b_root)

    plan_path = Path(args.plan).expanduser().resolve()
    data_path = Path(args.data).expanduser().resolve()
    outputspace = Path(args.outputspace).expanduser().resolve()
    receipt_path = Path(args.receipt).expanduser().resolve()
    adapted_path = (
        Path(args.adapted_plan).expanduser().resolve()
        if str(args.adapted_plan).strip()
        else outputspace / "agent_b_adapted_plan.json"
    )
    metadata = str(Path(args.metadata).expanduser().resolve()) if str(args.metadata).strip() else ""
    if not metadata:
        fallback_meta = data_path / "metadata.csv"
        if fallback_meta.is_file():
            metadata = str(fallback_meta)

    outputspace.mkdir(parents=True, exist_ok=True)
    print(f"[Agent B] MassOmics 执行器: {b_root}", flush=True)
    print(f"[Agent B] 计划: {plan_path}", flush=True)
    print(f"[Agent B] 数据: {data_path}", flush=True)
    print(f"[Agent B] 结果目录: {outputspace}", flush=True)

    if not metadata:
        print("[Agent B] ⚠️ 未找到 metadata.csv；需要分组的步骤可能会失败", flush=True)
    else:
        print(f"[Agent B] metadata: {metadata}", flush=True)

    from plan_locate import load_plan_document
    from plan_normalize import load_tool_catalog, normalize_plan_for_b

    try:
        document = load_plan_document(plan_path)
        if is_staged_plan(document):
            # Legacy one-shot plans keep the path below unchanged; staged plans are
            # executed by the shared ActAgent so A replans from B's diagnostic facts.
            return _execute_staged_plan(
                document=document, plan_path=plan_path, data_path=data_path,
                metadata=metadata, outputspace=outputspace,
                receipt_path=receipt_path, b_root=b_root,
            )
        return _execute_one_shot_plan(
            document=document, plan_path=plan_path, data_path=data_path,
            metadata=metadata, outputspace=outputspace,
            receipt_path=receipt_path, code_root=b_root,
        )

        # Retained legacy implementation for historical source compatibility.
        catalog = load_tool_catalog(b_root / "src" / "tool_catalog.json")
        normalized, warnings = normalize_plan_for_b(document, catalog)
        _write_json(adapted_path, normalized)
        for warn in warnings:
            print(f"[Agent B] ⚠️ {warn}", flush=True)
        print(f"[Agent B] 已写入规范化计划: {adapted_path}", flush=True)

        from src.executor import RunConfig, execute_plan
        from src.massomics_adapter import adapt_massomics_plan
        from src.artifact_manifest import ArtifactManifest
        from artifact_bridge import (
            adopt_legacy_output_dir,
            inspect_metadata_csv,
            prepare_tool_args,
            scan_output_as_tool_result,
            stage_output_reusable,
            wrap_mcp_text_result,
        )

        if metadata:
            design = inspect_metadata_csv(metadata)
            if design:
                print(f"[Agent B] {design}", flush=True)

        try:
            stages = adapt_massomics_plan(
                normalized,
                data_path=str(data_path),
                metadata_path=metadata,
            )
        except ValueError as exc:
            msg = str(exc)
            if "metadata_csv" in msg:
                raise ValueError(
                    f"{msg}。请在会话 inputspace 放置 metadata.csv（含 Sample、Group 列）。"
                ) from exc
            raise
        print(f"[Agent B] 适配为 {len(stages)} 个执行阶段，开始调用 B 侧 MCP …", flush=True)
        for stage in stages:
            tool = getattr(stage, "tool", None) or ""
            print(f"[Agent B]  - {getattr(stage, 'stage', '')}  tool={tool}", flush=True)

        manifest = ArtifactManifest()

        async def _run() -> Any:
            from mcp import ClientSession, StdioServerParameters, stdio_client

            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "src.mcp_server.server"],
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()

                    async def _call(name: str, args: dict[str, Any]) -> Any:
                        out_dir = adopt_legacy_output_dir(
                            name,
                            str(args.get("output_dir") or ""),
                            str(outputspace),
                        )
                        args["output_dir"] = out_dir
                        # 执行器在调用前已经做过一次交接。这里再整理会把
                        # input_dir 指回刚写出的规范视图，第二次写入同一文件被拒绝。
                        handoff_root = (Path(outputspace) / "_abc_handoff" / name).resolve()
                        incoming = Path(str(args.get("input_dir") or ""))
                        already_prepared = False
                        if incoming.as_posix():
                            try:
                                already_prepared = incoming.resolve().is_relative_to(handoff_root)
                            except (OSError, ValueError):
                                already_prepared = False
                        prepared = (
                            dict(args)
                            if already_prepared
                            else prepare_tool_args(
                                name, dict(args), run_output_dir=str(outputspace)
                            )
                        )
                        prepared["output_dir"] = out_dir
                        needs_mgf = bool(prepared.get("extract_ms2"))
                        mgf_ready = (Path(out_dir) / "spectra.mgf").is_file()
                        if stage_output_reusable(name, out_dir) and not (needs_mgf and not mgf_ready):
                            payload = scan_output_as_tool_result(name, out_dir)
                            print(
                                f"[Agent B] ⏭ 复用已有产物 {name}: {out_dir}",
                                flush=True,
                            )
                            return wrap_mcp_text_result(payload)
                        return await session.call_tool(name, prepared)

                    return await execute_plan(
                        stages,
                        config=RunConfig(
                            run_output_dir=str(outputspace),
                            metadata_csv_path=metadata,
                            artifact_manifest=manifest,
                        ),
                        call_tool=_call,
                    )

        run = asyncio.run(_run())
    except Exception as exc:
        payload = {
            "agent": "B",
            "backend": "massomics",
            "status": "failed",
            "had_tool_failure": True,
            "error": str(exc),
            "traceback": traceback.format_exc(),
            "plan_path": str(plan_path),
            "results_dir": str(outputspace),
            "b_root": str(b_root),
            "knowledge_policy": knowledge_policy(),
            "finished_at": datetime.now().isoformat(timespec="seconds"),
        }
        _write_json(receipt_path, payload)
        print(f"[Agent B] ❌ 执行失败: {exc}", flush=True)
        traceback.print_exc()
        return 2

    status = _receipt_status(run)
    results = [r.to_dict() if hasattr(r, "to_dict") else dict(r) for r in (run.results or [])]
    payload = {
        "agent": "B",
        "backend": "massomics",
        "status": status,
        "had_tool_failure": status != "success",
        "plan_path": str(plan_path),
        "adapted_plan_path": str(adapted_path),
        "results_dir": str(outputspace),
        "b_root": str(b_root),
        "code_root": str(b_root),
        "n_stages": len(results),
        "stats": getattr(run, "stats", None) or {},
        "aborted": bool(getattr(run, "aborted", False)),
        "abort_reason": getattr(run, "abort_reason", None),
        "stages": results,
        "stage_output_dirs": getattr(run, "stage_output_dirs", None) or [],
        "knowledge_policy": knowledge_policy(),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    _write_json(receipt_path, payload)
    print(
        f"[Agent B] 回执: status={status} stages={len(results)} → {receipt_path}",
        flush=True,
    )
    return 0 if status == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
