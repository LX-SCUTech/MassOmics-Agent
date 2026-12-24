"""Agent C 报告在线查看：Markdown → HTML，图片路径转 workspace URL。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import quote
from typing import Any

from src.active_artifacts import is_invalidated_artifact
from agent_c.delivery_history import (
    active_results_root, checked_facts, current_delivery, delivery_record,
    latest_pdf, list_deliveries, prepare_reexport,
)


def _rel_to_session(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return path.name


def _flat_report(root: Path, parent: Path) -> Path | None:
    report = parent / "agent_c_output" / "final_report.md"
    if (report.is_file() and report.resolve() == report and report.is_relative_to(root)
            and not is_invalidated_artifact(report)):
        return report.parent
    return None


def find_agent_c_output_dir(results_dir: Path) -> Path | None:
    root = results_dir.resolve()
    active = active_results_root(root).resolve()
    base = active / "agent_c_output"
    if base.resolve() != base:
        raise ValueError("报告目录指向其他位置")
    out = current_delivery(base)
    if out:
        report = out / "final_report.md"
        if report.resolve() != report or is_invalidated_artifact(report):
            raise ValueError("当前报告已失效或路径异常")
        return out
    if not (root / "agent_b_receipt.json").exists():
        return _flat_report(root, active)
    return None


def load_report_facts(results_dir: Path) -> dict[str, Any]:
    """Load the current, verified scientific snapshot for a session or report directory."""
    root = Path(results_dir).resolve()
    out = root if root.parent.name == "agent_c_output" else find_agent_c_output_dir(root)
    if out and out.name != "agent_c_output":
        out, manifest = delivery_record(out.parent, out.name)
        return checked_facts(out, manifest)
    if not out and ((root / "agent_b_receipt.json").exists()
                    or (root / "agent_b_current.json").exists()):
        raise FileNotFoundError("本次 B 运行没有已交付的科学事实文件")
    path = (out or root) / "report_facts.json"
    if not path.is_file() or path.is_symlink():
        raise FileNotFoundError("没有可查看的 Agent C 报告")
    facts = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(facts, dict) or facts.get("schema_version") != 2:
        raise ValueError("Expected Agent C scientific snapshot v2")
    return facts


def historical_report_dir(results_dir: Path) -> Path | None:
    """Only explicit history requests may consult the old session-level manuscript."""
    root = results_dir.resolve()
    try:
        active = active_results_root(root).resolve()
    except (ValueError, FileNotFoundError):
        active = root
    return _flat_report(root, active) or _flat_report(root, root)


def _rewrite_markdown_images(md: str, *, session_id: str, prefix="agent_c_output") -> str:
    """把报告内图片路径改成 workspace-file API URL。"""

    def _repl(match: re.Match) -> str:
        alt = match.group(1)
        src = match.group(2).strip()
        if src.startswith(("http://", "https://", "/api/")):
            return match.group(0)
        if src.startswith("figures/"):
            rel = f"{prefix}/{src}"
        else:
            rel = src.lstrip("/")
        url = f"/api/sessions/{session_id}/workspace-file?rel={rel}"
        return f"![{alt}]({url})"

    return re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _repl, md)


def markdown_to_html(md: str) -> str:
    try:
        from markdown_it import MarkdownIt

        md_parser = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable(
            "table",
            "strikethrough",
        )
        return md_parser.render(md)
    except Exception:
        escaped = md.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        return f"<pre>{escaped}</pre>"


def split_markdown_figure_section(md: str) -> tuple[str, str]:
    """拆分 Markdown：返回 (不含图表章节的正文, 图表章节)。"""
    pattern = re.compile(r"^## (图表|Figures)\s*$", re.MULTILINE)
    match = pattern.search(md)
    if not match:
        return md, ""
    start = match.start()
    tail = md[match.end() :]
    next_heading = re.search(r"^## [^\n]+", tail, re.MULTILINE)
    if next_heading:
        end = match.end() + next_heading.start()
        prose = (md[:start].rstrip() + "\n\n" + md[end:].lstrip()).strip() + "\n"
        figures_section = md[start:end].strip() + "\n"
        return prose, figures_section
    prose = md[:start].rstrip() + "\n"
    figures_section = md[start:].strip() + "\n"
    return prose, figures_section


def _attach_figure_card_urls(cards: list[dict[str, Any]], *, session_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for card in cards:
        item = dict(card)
        rel = str(item.get("rel") or "").strip()
        if rel:
            item["image_url"] = f"/api/sessions/{session_id}/workspace-file?rel={quote(rel)}"
        out.append(item)
    return out


def figure_interpretations_index(insights: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """figure_id → 逐图解读条目。"""
    out: dict[str, dict[str, Any]] = {}
    for item in insights.get("figure_interpretations") or []:
        if not isinstance(item, dict):
            continue
        fid = str(item.get("figure_id") or "").strip()
        if fid:
            out[fid] = item
    return out


def _load_figure_cards_bundle(
    *,
    out_dir: Path,
    results_root: Path,
    manifest: dict[str, Any],
    insights: dict[str, Any],
    zh: bool = True,
) -> tuple[str, list[dict[str, Any]]]:
    from agent_c.figure_cards import _png_rel, build_figure_cards
    from agent_c.figure_ecb import ECB_LAYOUT_VERSION

    if manifest.get("report_layout") == "manuscript":
        return "manuscript", []
    cards_path = out_dir / "figure_cards.json"
    if cards_path.is_file():
        try:
            raw = json.loads(cards_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("Invalid historical figure cards")
            layout = str(raw.get("layout") or "figure_first")
            version = int(raw.get("ecb_layout_version") or 0)
            cached = list(raw.get("figure_cards") or [])
            if cached and (version >= ECB_LAYOUT_VERSION or not manifest.get("report_figures")):
                cards = []
                for card in cached:
                    if isinstance(card, dict):
                        card.pop("image_url", None)
                        card["rel"] = _png_rel(card, results_root, out_dir)
                        cards.append(card)
                if cards:
                    return layout, cards
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pass

    report_figures = manifest.get("report_figures") or []
    if not report_figures:
        return "classic", []

    insights_enabled = bool((manifest.get("report") or {}).get("insights_enabled"))
    figure_interp = figure_interpretations_index(insights)

    cards = build_figure_cards(
        report_figures, figure_interp, results_root=results_root, out_dir=out_dir,
        zh=zh, insights_enabled=insights_enabled,
    )
    return "figure_first", cards


def load_report_bundle(*, session_id: str, results_dir: Path, history: bool = False,
                       version: str = "", snapshot_id: str = "") -> dict[str, Any]:
    root = Path(results_dir).resolve()
    if history and (version or snapshot_id):
        raise ValueError("旧版报告不能指定新版快照")
    if bool(version) != bool(snapshot_id):
        raise ValueError("请选择完整的报告版本")
    current = None
    if version:
        base = active_results_root(root) / "agent_c_output"
        out_dir, selected = delivery_record(base, version)
        if selected["snapshot_id"] != snapshot_id:
            raise ValueError("所选报告与快照编号不一致")
        try:
            current = current_delivery(base)
        except (OSError, ValueError):
            # An explicit historical selection remains readable without a valid current pointer.
            current = None
    else:
        out_dir = historical_report_dir(root) if history else find_agent_c_output_dir(root)
        if not history:
            current = out_dir
    if not out_dir:
        raise FileNotFoundError("未找到 agent_c_output/final_report.md")

    md_path = out_dir / "final_report.md"
    md_raw = md_path.read_text(encoding="utf-8")
    md_for_api = _rewrite_markdown_images(md_raw, session_id=session_id, prefix=_rel_to_session(root, out_dir))
    for attachment in ("audit_report.md", "report_model.json"):
        if (out_dir / attachment).is_file():
            rel = _rel_to_session(root, out_dir / attachment)
            url = f"/api/sessions/{session_id}/workspace-file?rel={rel}"
            md_for_api = md_for_api.replace(f"]({attachment})", f"]({url})")

    original_pdf = out_dir / "final_report.pdf"
    pdf_path = original_pdf
    flat = out_dir.name == "agent_c_output"
    historical = flat or out_dir != current
    versions = [] if flat else list_deliveries(out_dir.parent)
    for item in versions:
        item["current"] = current is not None and item["version"] == current.name
    insights_path = out_dir / "report_insights.json"
    manifest_path = out_dir / "agent_c_manifest.json"
    insights: dict[str, Any] = {}
    manifest: dict[str, Any] = {}
    if insights_path.is_file():
        try:
            insights = json.loads(insights_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            insights = {}
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = {}

    c_figures: list[dict[str, Any]] = []
    page_errors = []
    figures_dir = (out_dir / "figures").resolve()
    manifest_figures = manifest.get("figures")
    if isinstance(manifest_figures, list):
        for figure in manifest_figures:
            if not isinstance(figure, dict) or figure.get("status") not in {
                "rendered", "incomplete", "copied_existing"
            }:
                continue
            raw_png = figure.get("png")
            if not raw_png:
                continue
            png = Path(raw_png)
            if not png.is_absolute():
                png = root / png
            try:
                png.resolve().relative_to(figures_dir)
            except ValueError:
                continue
            if png.is_file():
                c_figures.append({
                    "rel": _rel_to_session(root, png.resolve()),
                    "name": png.name,
                    "source": "agent_c",
                    "status": figure.get("status"),
                })
                if figure.get("plot_type") in ("heatmap_differential", "heatmap_vip_complete") and (
                        figure.get("pages") or isinstance(figure.get("transform"), dict)
                        and figure["transform"].get("page_count")):
                    from agent_c.runtime_publication import checked_pages

                    try:
                        pages = checked_pages(figure, out_dir)
                        c_figures[-1]["pages"] = [
                            {"page": p["page"], "n_rows": p["n_rows"],
                             "rel": _rel_to_session(root, Path(p["formats"]["png"]))} for p in pages]
                    except (ValueError, KeyError, TypeError, OSError, AttributeError) as exc:
                        page_errors.append(f"{figure.get('figure_id')} 分页不可用，{exc}")
            elif figure.get("pages"):
                page_errors.append(f"{figure.get('figure_id')} 分页主图缺失")
    elif figures_dir.is_dir():
        # Legacy reports without a figure manifest retain their historical view.
        for png in sorted(figures_dir.glob("*.png")):
            c_figures.append(
                {
                    "rel": _rel_to_session(root, png),
                    "name": png.name,
                    "source": "agent_c",
                }
            )

    facts = {}
    facts_error = regenerate_error = copy_error = ""
    facts_path = out_dir / "report_facts.json"
    if flat:
        if facts_path.is_file() and not facts_path.is_symlink():
            try:
                legacy = json.loads(facts_path.read_text(encoding="utf-8"))
                if isinstance(legacy, dict):
                    facts = legacy
            except (OSError, ValueError):
                facts_error = "旧版事实文件无法读取"
    else:
        try:
            facts = checked_facts(out_dir, manifest)
        except ValueError as exc:
            facts_error = str(exc)
        try:
            pdf_path = latest_pdf(out_dir, manifest["snapshot_id"]) or original_pdf
        except (OSError, ValueError) as exc:
            copy_error = str(exc)
        if not historical:
            try:
                prepare_reexport(out_dir.parent.parent, manifest["snapshot_id"])
            except ValueError as exc:
                regenerate_error = str(exc)

    from agent_c.report_language import detect_language, normalize_language

    try:
        stored_language = normalize_language((manifest.get("report") or {}).get("language"))
    except ValueError:
        stored_language = None
    layout, figure_cards = _load_figure_cards_bundle(
        out_dir=out_dir,
        results_root=root,
        manifest=manifest,
        insights=insights,
        zh=(stored_language or detect_language(md_raw)) != "en",
    )
    figure_cards = _attach_figure_card_urls(figure_cards, session_id=session_id)
    if manifest.get("report_layout") == "question_first":
        layout = "question_first"
    elif manifest.get("report_layout") == "manuscript":
        layout = "manuscript"

    prose_md = md_for_api
    prose_html: str | None = None
    if layout == "figure_first" and figure_cards:
        prose_md, _ = split_markdown_figure_section(md_for_api)
        prose_html = markdown_to_html(prose_md)

    downloads = {}
    publication = manifest.get("publication") or {}
    for kind, name in (("pdf", "Scientific_figures.pdf"), ("zip", "publication_figures.zip"),
                       ("manifest", "publication_manifest.json")):
        path = out_dir / "publication" / name
        if publication.get(kind) and path.is_file() and path.resolve().is_relative_to(out_dir):
            downloads[kind] = _rel_to_session(root, path)
    return {
        "session_id": session_id,
        "historical": historical,
        "version": None if flat else out_dir.name,
        "versions": versions,
        "facts_error": facts_error,
        "regenerate_error": regenerate_error,
        "copy_error": " · ".join(filter(None, [copy_error, *page_errors])),
        "original_pdf_rel": (_rel_to_session(root, original_pdf)
                             if original_pdf.is_file() and not original_pdf.is_symlink() else None),
        "snapshot_id": manifest.get("snapshot_id"),
        "publication": downloads,
        "warnings": manifest.get("warnings", []),
        "can_regenerate": not historical and not regenerate_error,
        "markdown": md_for_api,
        "html": markdown_to_html(md_for_api),
        "prose_html": prose_html,
        "layout": layout,
        "figure_cards": figure_cards,
        "pdf_rel": _rel_to_session(root, pdf_path) if pdf_path.is_file() and not pdf_path.is_symlink() else None,
        "insights_rel": _rel_to_session(root, insights_path) if insights_path.is_file() else None,
        "insights_summary": str(insights.get("summary") or "").strip(),
        "insights": {
            k: insights.get(k)
            for k in (
                "summary",
                "key_findings",
                "analysis_role",
                "scientific_value",
                "application_value",
                "limitations",
                "next_steps",
                "deterministic_corrections",
            )
            if insights.get(k)
        },
        "manifest_status": manifest.get("status"),
        "report_facts": facts,
        "n_rendered": manifest.get("n_rendered"),
        "figures": c_figures,
        "existing_figures": [],
        "report_rel": _rel_to_session(root, md_path),
        "output_dir_rel": _rel_to_session(root, out_dir),
    }


__all__ = [
    "find_agent_c_output_dir",
    "load_report_bundle",
    "markdown_to_html",
    "split_markdown_figure_section",
]
