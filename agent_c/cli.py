"""根据 B 的最终执行记录和产物总清单运行 Agent C，或只读查看交接信息。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from agent_c.b_handoff import handoff_summary
from agent_c.report_language import normalize_language
from agent_c.results_inventory import inventory_results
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
    final = results_dir / "plan_final.json"
    return final if final.is_file() else None


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m agent_c",
        description="Agent C 核对 B 的实际结果后调用模型作图并撰写报告",
    )
    parser.add_argument("--project-root", type=str, default="", help="MassOmics-Agent 根目录")
    parser.add_argument("--results-dir", type=str, default="", help="本次运行目录，含 plan_final.json 和 artifact_manifest.json")
    parser.add_argument("--output-dir", type=str, default="", help="C 版本存放目录，默认 <results-dir>/agent_c_output")
    parser.add_argument("--language", type=normalize_language, default=None)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--regenerate-pdf", action="store_true", help="从当前定稿另存 PDF，不调用模型")
    parser.add_argument("--snapshot-id", help="仅重导指定的当前快照，版本变化时停止")
    mode.add_argument("--report-only", action="store_true", help="复用同一批数据已审核的图件，仅重写报告")
    parser.add_argument("--no-literature", action="store_true", help="本次报告不读取或引用文献")
    parser.add_argument("--goal-text", type=str, default="", help="补充本次作图或报告要求")
    parser.add_argument("--external-table-dir", action="append", default=[],
                        help="用户提供的成分、活性、感官或相关性表目录，可重复指定")
    parser.add_argument("--inventory-only", action="store_true")
    parser.add_argument("--parse-plan-only", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--json", action="store_true")
    return parser


def _print_summary(paths: dict[str, Any], inv: dict[str, Any] | None = None) -> None:
    print("Agent C 路径")
    for key in ("project_root", "results_dir", "plan", "output_dir"):
        print(f"  {key:12}: {paths.get(key) or '(空)'}")
    if inv is not None:
        tables = inv.get("tables") or []
        print(f"  tables      : {len(tables)} 张")
        for item in tables[:12]:
            print(f"    - {item['name']} ({', '.join(item['kinds'])})")
        for w in (inv.get("warnings") or [])[:5]:
            print(f"    ! {w}")


def print_figure_diagnostics(manifest):
    """Print the separate outcome lists that C delivers to both command-line entry points."""
    for item in manifest.get("not_applicable_figures", []):
        print(f"  不适用 · {item['request']} · {item['reason']}")
    for item in manifest.get("incomplete_figures", []):
        title = item.get("title") or item.get("request") or item.get("plan_figure_id") or "未命名图片"
        attempts = item.get("attempts")
        defect = attempts[-1].get("defect") if isinstance(attempts, list) and attempts else None
        reason = defect or item.get("missing_reason") or item.get("status") or "未记录原因"
        print(f"  未完成 · {title} · {reason}")
    for item in manifest.get("review_required", []):
        print(f"  排版待复核 · {item['title']} · {item['reason']} · {item['png']}")


def print_delivery(manifest):
    """Display C's published paths and diagnostics at both CLI entry points."""
    print(f"[C] 状态: {manifest.get('status')}；已生成 {manifest.get('n_rendered', 0)} 张图；"
          f"未完成 {manifest.get('n_incomplete', 0)} 张图。")
    print_figure_diagnostics(manifest)
    for key in ("markdown", "pdf"):
        if path := (manifest.get("report") or {}).get(key):
            print(f"  {key}: {path}")
    if path := manifest.get("manifest"):
        print(f"  图表与报告清单: {path}")
    publication = manifest.get("publication") or {}
    for key, label in (("index", "科研图浏览页"), ("pdf", "科研图册"), ("zip", "科研图下载包")):
        if path := publication.get(key):
            print(f"  {label}: {path}")
    if composition := manifest.get("composition") or publication.get("composite"):
        print(f"  组合图: {composition.get('status')}；{composition.get('reason') or ''}")
    warnings = list(manifest.get("warnings") or [])
    if publication.get("status") in {"failed", "partial"}:
        warnings.append(publication.get("error") or publication.get("reason") or "科研图册导出未完成")
    for warning in dict.fromkeys(warnings):
        print(f"  {warning}")


def run_from_args(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    root = Path(args.project_root).expanduser().resolve() if args.project_root else default_project_root()

    if not args.results_dir:
        parser.error("必须指定 --results-dir（B 的输出根目录）")

    results_dir = resolve_path(args.results_dir, project_root=root)
    if args.snapshot_id is not None and not args.regenerate_pdf:
        parser.error("--snapshot-id 仅用于 --regenerate-pdf")
    if args.regenerate_pdf:
        from agent_c.delivery_history import regenerate_pdf
        from agent_c.pdf_export import PdfExportError

        if args.dry_run or args.inventory_only or args.parse_plan_only or args.language or args.goal_text:
            parser.error("重导 PDF 只使用已定稿的内容，不能同时指定检查模式、语言或新要求")
        try:
            base = resolve_path(args.output_dir, project_root=root) if args.output_dir else None
            copy = regenerate_pdf(results_dir, args.snapshot_id, base=base)
        except (ValueError, OSError, PdfExportError) as exc:
            parser.error(str(exc))
        print(json.dumps({"pdf": str(copy)}, ensure_ascii=False) if args.json else f"PDF 副本  {copy}")
        return 0

    plan_path = find_plan_file(results_dir, None, root)
    if plan_path is None:
        parser.error("缺少新版 B 的 plan_final.json")

    output_dir = (
        resolve_path(args.output_dir, project_root=root)
        if args.output_dir
        else results_dir / "agent_c_output"
    )
    paths: dict[str, Any] = {
        "project_root": root,
        "results_dir": results_dir,
        "plan": plan_path,
        "output_dir": output_dir,
    }

    if args.parse_plan_only:
        from agent_c.runner import _load_final_execution_plan
        parsed = _load_final_execution_plan(results_dir)
        print(json.dumps(parsed, ensure_ascii=False, indent=2))
        return 0

    if args.dry_run or args.inventory_only:
        inv = inventory_results(results_dir)
        payload = {
            "paths": {k: str(v) if v else None for k, v in paths.items()},
            "handoff": handoff_summary(results_dir, inventory=inv),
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

    try:
        manifest = run_agent_c(
            results_dir=results_dir,
            output_dir=output_dir if args.output_dir else None,
            language=args.language,
            report_only=args.report_only,
            goal_text=args.goal_text,
            use_literature=not args.no_literature,
            external_table_dirs=[resolve_path(item, project_root=root)
                                 for item in args.external_table_dir],
        )
    except (ValueError, FileNotFoundError) as exc:
        parser.error(str(exc))

    if args.json:
        print(json.dumps(manifest, ensure_ascii=False, indent=2))
    else:
        _print_summary(paths)
        print()
        print_delivery(manifest)
    return 0 if manifest.get("status") == "ok" else 1


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    return run_from_args(parser.parse_args(argv), parser)


if __name__ == "__main__":
    sys.exit(main())
