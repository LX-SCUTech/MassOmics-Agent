"""C-stage pathway handoff reads current module outputs and preserves their state."""
from __future__ import annotations

import json
from pathlib import Path

from web_frontend.backend.agent_c.bio_targets import _load_stats, build_bio_targets, load_enrichment
from web_frontend.backend.agent_c.report_audit import format_pathway_markdown, load_boundaries


_HEADER = "ID,Description,GeneRatio,BgRatio,pvalue,p.adjust,qvalue,geneID,Count\n"


def _manifest(root: Path, *records: dict) -> None:
    (root / "replan_trace.json").write_text("{}", encoding="utf-8")
    (root / "artifact_manifest.json").write_text(
        json.dumps({"artifacts": list(records)}), encoding="utf-8"
    )


def test_new_pathway_outputs_keep_comparisons_separate_and_exclude_old_attempt(tmp_path):
    first = tmp_path / "reactome" / "结果"
    second = tmp_path / "hmdb" / "结果"
    stale = tmp_path / "phase_attempts" / "old" / "结果"
    for directory in (first, second, stale):
        directory.mkdir(parents=True)
    (first / "pathway_analysis_reactome_result.csv").write_text(
        _HEADER + "R-HSA-1,First pathway,1/2,1/5,.01,.02,.02,C00001,1\n", encoding="utf-8"
    )
    (second / "pathway_analysis_hmdb_result.csv").write_text(
        _HEADER + "HMDB-P1,Second pathway,1/2,1/5,.02,.03,.03,C00002,1\n", encoding="utf-8"
    )
    (stale / "pathway_analysis_reactome_result.csv").write_text(
        _HEADER + "R-OLD-1,Obsolete pathway,1/2,1/5,.001,.001,.001,C00003,1\n", encoding="utf-8"
    )
    _manifest(
        tmp_path,
        {"output_dir": str(first), "contrast_id": "case_vs_control", "attempt_id": "new-a"},
        {"output_dir": str(second), "contrast_id": "followup_vs_control", "attempt_id": "new-b"},
    )

    rows, sources = load_enrichment(tmp_path)
    assert {row["pathway_id"] for row in rows} == {"R-HSA-1", "HMDB-P1"}
    assert {row["contrast_id"] for row in rows} == {"case_vs_control", "followup_vs_control"}
    assert all("old" not in source for source in sources)
    targets = build_bio_targets(tmp_path)
    assert {item["contrast_id"] for item in targets["pathways"]} == {
        "case_vs_control", "followup_vs_control"
    }
    assert {item["contrast_id"] for item in targets["pathway_comparisons"]} == {
        "case_vs_control", "followup_vs_control"
    }

    pathway = load_boundaries(tmp_path, {})["pathway"]
    assert pathway["status"] == "multiple"
    assert pathway["n_pathways"] is None
    assert {item["contrast_id"] for item in pathway["comparisons"]} == {
        "case_vs_control", "followup_vs_control"
    }
    assert "不合并" in format_pathway_markdown({"boundaries": {"pathway": pathway}})


def test_empty_pathway_outputs_distinguish_missing_resource_from_no_hits(tmp_path):
    for summary, expected in (
        ("# 状态: 富集表为空\n# 原因: 未找到 HMDB 通路映射文件\n", "blocked"),
        ("result_rows: 0\nnote: no significant pathways\n", "no_hits"),
    ):
        root = tmp_path / expected
        out = root / "pathway" / "结果"
        out.mkdir(parents=True)
        result = out / "pathway_analysis_hmdb_result.csv"
        result.write_text(_HEADER, encoding="utf-8")
        result.with_name("pathway_analysis_hmdb_summary.txt").write_text(summary, encoding="utf-8")
        _manifest(root, {"output_dir": str(out), "contrast_id": "one", "attempt_id": "current"})

        pathway = load_boundaries(root, {})["pathway"]
        assert pathway["status"] == expected
        assert pathway["reason"]


def test_metaboanalyst_output_is_read_with_its_raw_p_and_fdr_fields(tmp_path):
    out = tmp_path / "metaboanalyst" / "结果"
    out.mkdir(parents=True)
    result = out / "enrichment_analysis_metaboanalyst_result.csv"
    result.write_text(
        "pathway,total,expected,hits,raw_p,holm_p,fdr\nmap00010,5,1.2,2,.01,.03,.02\n",
        encoding="utf-8",
    )
    result.with_name("enrichment_analysis_metaboanalyst_summary.txt").write_text(
        "tool: enrichment_analysis_metaboanalyst\nresult_rows: 1\nnote: local ORA\n",
        encoding="utf-8",
    )
    _manifest(tmp_path, {"output_dir": str(out), "contrast_id": "group_a_vs_group_b"})

    rows, sources = load_enrichment(tmp_path)
    assert len(rows) == 1
    assert rows[0]["method"] == "metaboanalyst"
    assert rows[0]["pathway_id"] == "map00010"
    assert rows[0]["pvalue"] == 0.01
    assert rows[0]["padj"] == 0.02
    assert sources == [str(result.relative_to(tmp_path))]


def test_statistics_handoff_uses_full_table_only_and_rejects_ambiguity(tmp_path):
    root = tmp_path / "selected_only"
    root.mkdir()
    (root / "differential_metabolites.csv").write_text(
        "feature_id,pvalue,log2fc\nSUBSET,.01,2\n", encoding="utf-8"
    )
    (root / "volcano_results.csv").write_text(
        "feature_id,pvalue,log2fc\nVOLCANO,.02,1\n", encoding="utf-8"
    )
    stats, sources, status = _load_stats(root)
    assert stats == {}
    assert sources == []
    assert status["status"] == "absent"

    full = root / "current" / "结果"
    obsolete = root / "phase_attempts" / "old" / "结果"
    full.mkdir(parents=True)
    obsolete.mkdir(parents=True)
    (full / "differential_feature_table.csv").write_text(
        "feature_id,pvalue,log2fc\nFULL,.03,.5\n", encoding="utf-8"
    )
    (obsolete / "differential_feature_table.csv").write_text(
        "feature_id,pvalue,log2fc\nOLD,.001,3\n", encoding="utf-8"
    )
    _manifest(root, {"output_dir": str(full), "contrast_id": "one", "attempt_id": "current"})
    stats, sources, status = _load_stats(root)
    assert set(stats) == {"FULL"}
    assert status["status"] == "present"
    assert len(sources) == 1

    second = root / "second" / "结果"
    second.mkdir(parents=True)
    (second / "statistical_analysis_sklearn_result.csv").write_text(
        "feature_id,pvalue,log2fc\nOTHER,.04,.3\n", encoding="utf-8"
    )
    _manifest(
        root,
        {"output_dir": str(full), "contrast_id": "one", "attempt_id": "current"},
        {"output_dir": str(second), "contrast_id": "two", "attempt_id": "current"},
    )
    stats, sources, status = _load_stats(root)
    assert stats == {}
    assert sources == []
    assert status["status"] == "ambiguous"
