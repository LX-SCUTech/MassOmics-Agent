"""Run the exact session plan and attempt reserved by the Web orchestrator."""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))


def _execute_confirmed_plan(session, run, attempt, document, plan, data, metadata):
    from plan.confirmation import CONFIRMED_PLAN, save_confirmed_document, verify_confirmation
    from plan.knowledge_service import copy_run_knowledge
    from run_executor import run_execution
    from web_frontend.backend.session_metadata import metadata_candidates

    confirmed = run / CONFIRMED_PLAN
    if attempt["resume_from"]:
        verify_confirmation(run, document)
        # Preserve the previous run records before the core updates them in place.
        archive = run / ".attempt_history"
        if archive.is_symlink():
            raise ValueError("运行记录目录异常")
        snapshot = archive / attempt["attempt_id"]
        snapshot.mkdir(parents=True)
        for name in ("execution_receipt.json", "plan_final.json", "artifact_manifest.json", "run_summary.json"):
            path = run / name
            if path.is_symlink():
                raise ValueError("原执行记录不能是符号链接")
            if path.is_file():
                shutil.copy2(path, snapshot / name)
    else:
        save_confirmed_document(run, document, session_plan=plan)
        try:
            copy_run_knowledge(session, run)
        except (OSError, ValueError, TypeError) as exc:
            print(f"[Agent B] ⚠️ 规划知识交接不完整（{type(exc).__name__}）", flush=True)

    outcome = run_execution(
        plan_path=str(confirmed), data_path=str(data), metadata_path=metadata,
        metadata_sources=tuple(metadata_candidates(data).values()),
        outputspace=str(session), run_output_dir=str(run), attempt_id=attempt["attempt_id"],
        seed_from_run_dir=str(attempt.get("seed_from_run_dir") or ""),
    )
    if outcome.get("error"):
        print(f"[Agent B] {outcome['error']}", flush=True)
    return 0 if outcome["status"] == "completed" and outcome["exit_code"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    from src.run_directories import existing_run_directory
    from web_frontend.backend.agent_b.massomics_executor import current_attempt, input_files, input_snapshot, input_stamp
    from web_frontend.backend.session_storage import analysis_workspace
    from web_frontend.backend.plan_lock import validate_plan_lock
    from plan.confirmation import plan_fingerprint

    parser = argparse.ArgumentParser(description="执行网页已登记的本次 B 任务")
    parser.add_argument("--plan", required=True)
    parser.add_argument("--outputspace", required=True, help="网页会话目录")
    parser.add_argument("--attempt", required=True, help="本次执行编号")
    args = parser.parse_args(argv)
    try:
        output = Path(args.outputspace).expanduser().absolute()
        data, session = analysis_workspace(ROOT, output.name)
        if output != session:
            raise ValueError("网页会话目录已变化")
        attempt = current_attempt(session)
        if (not attempt or attempt["attempt_id"] != args.attempt or attempt["status"] != "running"
                or attempt["input_dir"] != str(data)):
            raise ValueError("请从当前网页会话启动本次执行")
        run = existing_run_directory(session, attempt["run_dir"])
        plan, document = validate_plan_lock(session)
        if (plan != Path(args.plan).resolve() or str(plan) != attempt["plan_path"]
                or plan_fingerprint(document) != attempt["plan_fingerprint"]):
            raise ValueError("执行路径或计划与本次确认不一致，请查看最新计划")
        # Detect removal, replacement or edits during process startup without
        # reading every RAW file twice. A later resume compares contents again.
        stamps = {p.relative_to(data).as_posix(): input_stamp(p) for p in input_files(data)}
        if stamps != attempt["input_stamps"] and input_snapshot(data, expected=attempt["inputs"]) != attempt["inputs"]:
            raise ValueError("启动时输入发生变化，请核对本会话原始文件后继续，原进度已保留")
        metadata = attempt["metadata"]
        if metadata and (not Path(metadata).is_file() or not Path(metadata).resolve().is_relative_to(data)):
            raise ValueError("请恢复当前会话的样本表")
        print(f"[Agent B] 数据目录：{data}", flush=True)
        print(f"[Agent B] 样本表：{metadata or '未提供'}", flush=True)
        return _execute_confirmed_plan(session, run, attempt, document, plan, data, metadata)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print(f"[Agent B] {exc}", file=sys.stderr, flush=True)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
