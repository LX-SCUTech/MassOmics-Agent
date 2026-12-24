"""从用户已确认的网页计划继续联调 Agent B、C。"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from src.runtime_paths import load_project_environment

from web_frontend.backend.agent_b.massomics_executor import stream_massomics_b_execution
from agent_c.cli import main as agent_c_main
from web_frontend.backend.agent_jobs import JobAlreadyActive, session_write_access
from web_frontend.backend.plan_lock import validate_plan_lock
from web_frontend.backend.session_storage import current_workspace_dirs


def _check_inputs(project_root: Path, data: Path, output: Path):
    from web_frontend.backend.metadata_editor import analysis_metadata_state

    _, document = validate_plan_lock(output)
    record = json.loads((output / "analysis_plan.json").read_text(encoding="utf-8"))
    return analysis_metadata_state(project_root, data, output.name, document=document,
                                   signature=record.get("metadata_signature"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="从已确认的网页计划继续运行 B、C。新分析请在网页创建或运行 python main.py。"
    )
    parser.add_argument("--skip-a", action="store_true", required=True, help="明确从已确认的计划继续")
    parser.add_argument("--data", required=True, help="本次计划的输入目录")
    parser.add_argument("--outputspace", required=True, help="本次已确认的计划目录")
    parser.add_argument("--stop-after", choices=("b", "c"), default="c")
    parser.add_argument("--resume-attempt", help="明确续跑当前会话上一次中断的 B 执行编号")
    parser.add_argument("--project-root", help="仅接受当前项目根目录")
    args = parser.parse_args(argv)
    project_root = Path(__file__).resolve().parents[2]
    if args.project_root and Path(args.project_root).expanduser().resolve() != project_root:
        parser.error("只能使用当前项目根目录")
    load_project_environment(project_root)

    data = (project_root / Path(args.data).expanduser()).absolute()
    output = (project_root / Path(args.outputspace).expanduser()).absolute()
    try:
        inputs, session = current_workspace_dirs(project_root, output.name)
        if (not inputs.is_dir() or data.is_symlink() or output.is_symlink()
                or inputs != data.resolve() or session != output.resolve()):
            raise ValueError("输入和输出必须来自当前项目的同一个网页会话")
        with session_write_access(session, command=True):
            _check_inputs(project_root, inputs, session)
            return _run_confirmed(project_root, inputs, session, args.stop_after, resume_attempt=args.resume_attempt)
    except JobAlreadyActive:
        print("会话正在使用或清理中，请稍后重试", file=sys.stderr)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


def _run_confirmed(project_root, data, output, stop_after, *, resume_attempt=None):
    print("\n======== Agent B ========\n", flush=True)

    async def _run_b() -> tuple[int, str | None]:
        had_error = False
        run = None
        async for event in stream_massomics_b_execution(
            paths={"upload": str(data), "inputspace": str(data), "outputspace": str(output)},
            session_id=f"abc-cli-{output.name}",
            resume_attempt=resume_attempt,
        ):
            if "delta" in event:
                sys.stdout.write(str(event["delta"]))
                sys.stdout.flush()
            if event.get("execute_done"):
                run = event.get("run_dir")
            if event.get("error") and not run:
                had_error = True
                print(f"\n❌ {event['error']}", file=sys.stderr)
            if event.get("had_tool_failure"):
                had_error = True
        return (1 if had_error or not run else 0), run

    b_code, run = asyncio.run(_run_b())
    if stop_after == "b":
        return b_code
    if not run:
        return b_code if b_code != 0 else 1

    print("\n======== Agent C ========\n", flush=True)
    try:
        from src.run_directories import existing_run_directory
        results = existing_run_directory(output, run)
    except (ValueError, FileNotFoundError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    c_code = agent_c_main([
        "--results-dir", str(results),
        "--project-root", str(project_root),
    ])
    return b_code or c_code


if __name__ == "__main__":
    raise SystemExit(main())
