"""Agent C 命令行：方案 + B 结果目录 → 图 + final_report.md。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from agent_c.report_language import normalize_language
from typing import Any

from agent_c.b_handoff import handoff_summary
from agent_c.plan_parser import parse_plan
from agent_c.results_inventory import find_metadata_csv, inventory_results
from agent_c.runner import run_agent_c


def default_project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def resolve_path(raw: str | Path, *, project_root: Path) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (project_root / path).resolve()
    else:
        path = path.resolve()
    return path


def find_plan_file(results_dir: Path, plan_hint: str | None, project_root: Path) -> Path | None:
    if plan_hint:
        return resolve_path(plan_hint, project_root=project_root)
    for name in ("plan_final.json", "analysis_plan.json", "analysis_plan.md"):
        cand = results_dir / name
        if cand.is_file():
            return cand
    plans = sorted(results_dir.glob("plan_*.json")) + sorted(results_dir.glob("plan_*.md"))
    return plans[-1] if plans else None


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m agent_c",
        description="运行 Agent C：按方案出图并写 final_report.md（不执行分析工具）",
    )
    parser.add_argument("--project-root", type=str, default="", help="MassOmics-Agent 根目录")
    parser.add_argument("--results-dir", type=str, default="", help="B 的会话输出根（含 <工具>/结果/）")
    parser.add_argument("--plan", type=str, default="", help="A 的 plan_*.json / .md；默认在 results-dir 查找")
    parser.add_argument("--metadata-csv", type=str, default="", help="样本表；默认在 results-dir 查找")
    parser.add_argument("--output-dir", type=str, default="", help="默认 <results-dir>/agent_c_output")
    parser.add_argument(
        "--figure-mode",
        choices=("plan", "available", "plan_then_available"),
        default="plan_then_available",
    )
    parser.add_argument("--language", type=normalize_language, default=None)
    parser.add_argument("--use-llm", action="store_true", help="启用 LLM 深度解读")
    parser.add_argument("--report-only", action="store_true", help="复用已有图件及 QA，重新生成完整正文与 PDF")
    parser.add_argument("--no-literature", action="store_true")
    parser.add_argument("--goal-text", type=str, default="")
    parser.add_argument("--repro-recipe-id", type=str, default="")
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--parse-plan-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def _print_summary(paths: dict[str, Any], inv: dict[str, Any] | None = None) -> None:
    print("Agent C 路径")
    for key in ("project_root", "results_dir", "plan", "metadata_csv", "output_dir"):
        print(f"  {key:12}: {paths.get(key) or '(空)'}")
    if inv is not None:
        plottable = inv.get("plottable") or []
        print(f"  plottable   : {len(plottable)} 条")
        for item in plottable[:12]:
            print(f"    - {item.get('plot_type')}: {item.get('data_dir')}")
        for w in (inv.get("warnings") or [])[:5]:
            print(f"    ! {w}")


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    root = Path(args.project_root).expanduser().resolve() if args.project_root else default_project_root()

    if not args.results_dir:
        build_arg_parser().error("必须指定 --results-dir（B 的输出根目录）")

    results_dir = resolve_path(args.results_dir, project_root=root)
    plan_path = find_plan_file(results_dir, args.plan or None, root)
    if not args.repro_recipe_id and plan_path is None:
        build_arg_parser().error("未找到方案：请传 --plan 或把 plan_*.json 放在 results-dir")

    meta_path: Path | None = None
    if args.metadata_csv:
        meta_path = resolve_path(args.metadata_csv, project_root=root)
    else:
        found = find_metadata_csv(results_dir)
        meta_path = Path(found) if found else None

    output_dir = (
        resolve_path(args.output_dir, project_root=root)
        if args.output_dir
        else results_dir / "agent_c_output"
    )
    paths: dict[str, Any] = {
        "project_root": root,
        "results_dir": results_dir,
        "plan": plan_path,
        "metadata_csv": meta_path,
        "output_dir": output_dir,
    }

    inv = inventory_results(results_dir, metadata_csv=str(meta_path) if meta_path else None)

    if args.parse_plan_only:
        if args.repro_recipe_id:
            from agent_c.paper_reproduction import load_repro_recipe, recipe_to_canonical_plan

            parsed = recipe_to_canonical_plan(load_repro_recipe(args.repro_recipe_id))
        else:
            from agent_c.figure_pipeline import supervised_producer_facts
            parsed = parse_plan(plan_path, producer_facts=supervised_producer_facts(inv))
        print(json.dumps(parsed, ensure_ascii=False, indent=2))
        return 0

    if args.dry_run or args.inventory_only:
        payload = {
            "paths": {k: str(v) if v else None for k, v in paths.items()},
            "handoff": handoff_summary(results_dir),
            "inventory": inv,
        }
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _print_summary(paths, inv)
            tools = payload["handoff"].get("tool_result_dirs") or []
            print(f"  tool/结果   : {len(tools)} 个")
            for d in tools[:12]:
                print(f"    - {d}")
        return 0

    if args.repro_recipe_id:
        manifest = run_agent_c(
            repro_recipe_id=args.repro_recipe_id,
            results_dir=results_dir,
            output_dir=output_dir,
            metadata_csv=str(meta_path) if meta_path else None,
            figure_mode=args.figure_mode,
            language=args.language,
            use_llm=args.use_llm,
            report_only=args.report_only,
            goal_text=args.goal_text,
            project_root=root,
            use_literature=not args.no_literature,
        )
    else:
        manifest = run_agent_c(
            plan=plan_path,
            results_dir=results_dir,
            output_dir=output_dir,
            metadata_csv=str(meta_path) if meta_path else None,
            figure_mode=args.figure_mode,
            language=args.language,
            use_llm=args.use_llm,
            report_only=args.report_only,
            goal_text=args.goal_text,
            project_root=root,
            use_literature=not args.no_literature,
        )

    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        _print_summary(paths, inv)
        print()
        print(f"status      : {manifest.get('status')}")
        print(f"n_rendered  : {manifest.get('n_rendered')}")
        print(f"n_incomplete: {manifest.get('n_incomplete')}")
        report = (manifest.get("report") or {}).get("markdown")
        if report:
            print(f"report      : {report}")
        print(f"manifest    : {manifest.get('manifest')}")
        for w in (manifest.get("warnings") or [])[:8]:
            print(f"warning     : {w}")
    return 0 if manifest.get("status") == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
