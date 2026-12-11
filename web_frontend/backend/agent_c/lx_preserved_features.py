"""把部署版替换之后仍然要保留的本地功能接回去。

部署版的 Web Agent C 入口改走顶层 ``agent_c``。生物学解释、图表事实核查、
热图以外的失败回退、正文已嵌图时不再另画 PDF 图卡，以及更完整的发表图注，
都从这里调用，避免写回已经被替换的模块。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

def index_run_tables(inv: dict[str, Any], results: Path, metadata_csv: str | Path | None) -> None:
    """把 metadata 同目录里的外部表登记进清单，供缺图说明使用。"""
    from web_frontend.backend.agent_c.figure_gap import index_external_tables

    meta_hint = metadata_csv or inv.get("metadata_csv")
    if not meta_hint:
        return
    index_external_tables(inv, [Path(meta_hint).parent, Path(results)], metadata_csv=meta_hint)


def should_draw_separate_figure_cards(markdown: str) -> bool:
    """正文已经嵌了图片时，不再拆掉图表节、另画一套图卡。"""
    return "![" not in (markdown or "")


def reuse_existing_png_on_failure(item: dict[str, Any], png_path: Path, plot_type: str, exc: Exception) -> bool:
    """火山图和热图的数据校验失败必须显式报告，避免以旧图片掩盖无效数据。"""
    existing = item.get("existing_png")
    if plot_type in {"heatmap_vip", "volcano"} or not existing or not Path(existing).is_file():
        return False
    png_path.write_bytes(Path(existing).read_bytes())
    item["status"] = "copied_existing"
    item["missing_reason"] = f"语义渲染失败，沿用 B 已有 PNG: {exc}"
    item["png"] = str(png_path)
    return True


def apply_preserved_report(
    *,
    markdown: str,
    parsed: dict[str, Any],
    results: Path,
    out: Path,
    metadata_csv: str | Path | None,
    report_figures: list[dict[str, Any]],
    incomplete_figures: list[dict[str, Any]],
    language: str | None,
    insights_enabled: bool,
    goal: str,
    warnings: list[str],
) -> tuple[str, dict[str, Any]]:
    """在部署版写报告之前，补上生物学解释、图表事实和报告核查。"""
    zh_report = (language or "zh").lower().startswith("zh")
    extras: dict[str, Any] = {"summary": [], "report": {}}
    try:
        from web_frontend.backend.agent_c.figure_engine.figure_registry import (
            collect_figure_facts,
            compact_figure_facts,
            write_figure_facts,
        )

        figure_records = collect_figure_facts(results, report_figures)
        write_figure_facts(report_figures, results, out)
        report_figure_records = compact_figure_facts(figure_records)
        extras["summary"].append("figure_facts")
    except Exception as exc:
        warnings.append(f"图表事实未写出: {exc}")
        figure_records = []
        report_figure_records = []

    from web_frontend.backend.agent_c.report_audit import audit_report_facts
    from web_frontend.backend.agent_c.report_data_collector import collect_report_facts, write_report_facts

    report_facts = collect_report_facts(
        results_dir=results,
        metadata_csv=metadata_csv,
        figures=report_figures,
        incomplete_figures=incomplete_figures,
    )
    report_facts["audit"] = audit_report_facts(report_facts)
    report_facts["figure_fact_records"] = report_figure_records
    write_report_facts(report_facts, out)
    extras["summary"].append("report_facts")

    bio_pack = None
    bio_payload = None
    if insights_enabled:
        try:
            from web_frontend.backend.agent_c.bio_interpretation import generate_bio_interpretation
            from web_frontend.backend.agent_c.bio_literature import build_bio_evidence

            bio_pack = build_bio_evidence(
                results, out, plan=parsed, goal_text=goal, metadata_csv=metadata_csv,
            )
            experiment = report_facts.get("experiment") or {}
            bio_pack["grouping_conflict"] = bool(experiment.get("grouping_conflict"))
            bio_pack["comparison"] = experiment.get("comparison") or ""
            bio_pack["figure_facts"] = report_figure_records
            warnings.extend(bio_pack.get("warnings") or [])
            bio_payload = generate_bio_interpretation(bio_pack, out, use_llm=True, language=language)
            if bio_payload.get("error"):
                warnings.append(f"生物学解释改用规则回退: {bio_payload['error']}")
            extras["summary"].append("bio_interpretation")
        except Exception as exc:
            warnings.append(f"生物学解释失败: {exc}")
    if bio_payload and bio_payload.get("markdown"):
        from web_frontend.backend.agent_c.bio_interpretation import merge_bio_section

        markdown = merge_bio_section(markdown, str(bio_payload["markdown"]), zh=zh_report)
        if bio_pack:
            from web_frontend.backend.agent_c.bio_interpretation import build_evidence_matrix

            (out / "evidence_matrix.json").write_text(
                json.dumps(build_evidence_matrix(bio_pack), ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        extras["report"] = {
            "bio_evidence_json": bio_pack.get("path") if bio_pack else None,
            "bio_interpretation_json": bio_payload.get("path"),
            "bio_interpretation": {
                "mode": (bio_pack or {}).get("mode"),
                "identity_status": (bio_pack or {}).get("identity_status"),
                "source": bio_payload.get("source"),
                "n_findings": len(bio_payload.get("findings") or []),
                "n_literature": len((bio_pack or {}).get("literature") or []),
                "n_corrections": len(bio_payload.get("corrections") or []),
            },
        }

    from web_frontend.backend.agent_c.report_reviewer import (
        apply_review_to_markdown,
        append_matched_reading,
        redact_formal_claims,
        review_report,
        write_report_review,
    )

    markdown, redactions = redact_formal_claims(markdown, report_facts)
    markdown = append_matched_reading(markdown, report_facts)
    from web_frontend.backend.agent_c.figure_engine.interpretation_rules import (
        check_figure_percentages,
        remove_blocked_figure_claims,
        review_figure_interpretations,
    )

    figure_facts = figure_records or []
    figure_rule_issues = review_figure_interpretations(figure_facts, markdown)
    markdown = remove_blocked_figure_claims(markdown, figure_rule_issues)
    from web_frontend.backend.agent_c.figure_engine.figure_relations import (
        compare_figure_facts,
        format_relations_markdown,
        write_figure_relations,
    )

    relation_rows = compare_figure_facts(figure_facts)
    write_figure_relations(figure_facts, out)
    relation_md = format_relations_markdown(relation_rows)
    if relation_md:
        markdown = markdown.rstrip() + "\n\n" + relation_md
    review = review_report(markdown, report_facts)
    review["redactions"] = redactions
    review["figure_rule_issues"] = figure_rule_issues
    for item in figure_rule_issues:
        review["issues"].append({
            "severity": "major",
            "code": item["code"],
            "message": (
                f"{item['figure_id'] or item['figure_type']} 的 {item['fact_id'] or '无事实编号'}："
                f"{item['message']}原句：{item['sentence']}"
            ),
        })
    for item in check_figure_percentages(markdown, figure_facts):
        review["issues"].append({
            "severity": "major",
            "code": item["code"],
            "message": f"{item['fact_id']}: {item['message']} 上下文：{item['sentence']}",
        })
    write_report_review(review, out)
    markdown = apply_review_to_markdown(markdown, review, zh=zh_report)
    extras["summary"].append("report_review")
    return markdown, extras
