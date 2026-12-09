"""Agent C 报告深度解读单测（不调用真实 LLM）。"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from web_frontend.backend.agent_c.report_builder import (
    _format_file_size,
    build_report_markdown,
    merge_supplement_figures,
    prepare_report_figures,
)
from web_frontend.backend.agent_c.report_insights import (
    collect_report_context,
    format_insights_markdown,
    generate_report_insights,
    merge_insights_into_report,
    should_enable_insights,
)
from web_frontend.backend.agent_c.session_chat import _use_report_insights, _wants_deep_report


def _complete_report_fixture() -> tuple[dict, dict]:
    """Synthetic supplied figure facts and a complete manuscript; no model call."""
    observation = "合成图件提供样本概览记录。"
    figure = {
        "figure_id": "Figure 1", "plot_type": "pca", "status": "copied_existing",
        "data_narrative": {"bullets": [observation]},
    }
    response = {
        "summary": "Mock 总结：" + observation,
        "key_findings": [observation],
        "figure_interpretations": [{"figure_id": "Figure 1", "what_it_shows": observation,
                                    "caveats": "仅用于内容合同测试。"}],
        "manuscript_sections": {
            "abstract": "本例核对提供的合成样本概览记录。",
            "introduction": "背景证据未提供。",
            "methods": "依据提供的合成图件记录整理样本概览。",
            "results": [{"title": "合成样本概览", "text": observation,
                         "figure_ids": ["Figure 1"],
                         "evidence_refs": ["figure:Figure 1/data_narrative"]}],
            "discussion": "该记录仅用于内容合同测试，未验证科学推论。",
            "conclusion": "当前内容覆盖提供的合成样本概览记录。",
        },
        "analysis_role": "整理已提供的记录。", "scientific_value": "本例不评价科学准确性。",
        "application_value": "仅用于合同测试。", "limitations": ["仅提供合成图件记录。"],
        "next_steps": ["另行核验真实样本。"],
    }
    return figure, response


class ReportInsightsTest(unittest.TestCase):
    def test_should_enable_insights(self) -> None:
        self.assertTrue(should_enable_insights(use_llm=True, repro_recipe_id=None))
        self.assertTrue(should_enable_insights(use_llm=True, repro_recipe_id="duyun_maojian_fochx_2026"))
        self.assertFalse(should_enable_insights(use_llm=False, repro_recipe_id="duyun_maojian_fochx_2026"))
        self.assertFalse(should_enable_insights(use_llm=False, repro_recipe_id=None))

    def test_wants_deep_report_trigger(self) -> None:
        self.assertTrue(_wants_deep_report("请写深度报告并分析科研意义"))
        self.assertFalse(_wants_deep_report("按方案出图"))

    def test_use_report_insights_on_c_report(self) -> None:
        self.assertTrue(_use_report_insights("写报告", "c_report"))
        self.assertFalse(_use_report_insights("按方案出图", "c_from_results"))

    def test_format_file_size(self) -> None:
        self.assertEqual(_format_file_size(500), "500 B")
        self.assertEqual(_format_file_size(12710), "12.4 KB")
        self.assertEqual(_format_file_size(1024**2), "1.0 MB")

    def test_merge_supplement_figures_unified_numbering(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stat = root / "statistical_results"
            stat.mkdir()
            (stat / "pca_plot.png").write_bytes(b"1")
            (stat / "volcano_plot.png").write_bytes(b"2")
            figures = [
                {
                    "figure_id": "Figure 1",
                    "png": str(stat / "pca_plot.png"),
                    "status": "copied_existing",
                    "caption": "PCA",
                }
            ]
            extra = [{"rel": "statistical_results/volcano_plot.png", "title": "volcano plot"}]
            merged = merge_supplement_figures(figures, extra, results_dir=root)
            self.assertEqual(len(merged), 2)
            self.assertEqual(merged[1]["figure_id"], "Figure 2")

    def test_prepare_report_figures_renumbers_and_splits_incomplete(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stat = root / "statistical_results"
            stat.mkdir()
            (stat / "pca_plot.png").write_bytes(b"1")
            (stat / "volcano_plot.png").write_bytes(b"2")
            figures = [
                {
                    "figure_id": "Figure 1",
                    "plot_type": "pca",
                    "png": str(stat / "pca_plot.png"),
                    "status": "copied_existing",
                },
                {
                    "figure_id": "Figure 2",
                    "plot_type": "annotation_propagation",
                    "status": "missing_data",
                    "missing_reason": "缺少 enhanced_nodes.csv",
                },
                {
                    "figure_id": "Figure 3",
                    "plot_type": "volcano",
                    "png": str(stat / "volcano_plot.png"),
                    "status": "copied_existing",
                },
            ]
            extra = [{"rel": "statistical_results/volcano_plot.png", "title": "volcano plot"}]
            complete, incomplete = prepare_report_figures(
                figures,
                supplement_existing=extra,
                results_dir=root,
                supplement_mode="none",
            )
            self.assertEqual(len(complete), 2)
            self.assertEqual(complete[0]["figure_id"], "Figure 1")
            self.assertEqual(complete[1]["figure_id"], "Figure 2")
            self.assertEqual(len(incomplete), 1)
            self.assertEqual(incomplete[0].get("plan_figure_id"), "Figure 2")

            md = build_report_markdown(
                plan={"objective": "test", "workflow": []},
                inventory={"results_dir": str(root), "files": []},
                figures=complete,
                incomplete_figures=incomplete,
                language="zh",
            )
            self.assertIn("### 未完成图表（方案）", md)
            self.assertIn("enhanced_nodes.csv", md)
            fig_section = md.split("\n## 图表\n", 1)[1].split("\n## ", 1)[0]
            self.assertEqual(fig_section.count("### Figure"), 2)
            self.assertNotIn("enhanced_nodes", fig_section)

    def test_missing_data_not_promoted_by_orphan_png(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stat = root / "molecular_network_results" / "fbmn"
            stat.mkdir(parents=True)
            (stat / "fbmn_group_intensity.png").write_bytes(b"orphan")
            kegg_png = root / "kegg.png"
            kegg_png.write_bytes(b"1")
            figures = [
                {
                    "figure_id": "Figure 2",
                    "plot_type": "fbmn_group_intensity",
                    "status": "missing_data",
                    "missing_reason": "缺少 fbmn_group_intensity.csv",
                },
                {
                    "figure_id": "Figure 3",
                    "plot_type": "kegg_bubble",
                    "png": str(kegg_png),
                    "status": "copied_existing",
                },
            ]
            complete, incomplete = prepare_report_figures(figures, results_dir=root)
            self.assertEqual(len(complete), 1)
            self.assertEqual(complete[0]["figure_id"], "Figure 1")
            self.assertEqual(len(incomplete), 1)
            self.assertEqual(incomplete[0].get("plan_figure_id"), "Figure 2")

    def test_report_appendix_file_size_units(self) -> None:
        md = build_report_markdown(
            plan={"objective": "test", "workflow": []},
            inventory={
                "results_dir": "/x",
                "files": [{"rel": "analysis_plan.json", "size": 12710}],
            },
            figures=[],
            language="zh",
        )
        self.assertIn("12.4 KB", md)
        self.assertNotIn("| 12710 |", md)

    def test_collect_report_context(self) -> None:
        plan = {
            "objective": "比较两组差异代谢物",
            "workflow": [{"stage": "统计", "task": "mixOmics"}],
        }
        inventory = {
            "results_dir": "/tmp/out",
            "files": [{"name": "volcano_results.csv", "rel": "volcano_results.csv", "size": 100}],
            "plottable": [{"plot_type": "volcano"}],
            "standard_files": {"statistics.csv": "volcano_results.csv"},
        }
        figures = [
            {
                "figure_id": "Figure 1",
                "plot_type": "volcano",
                "status": "rendered",
                "facts": ["火山表 120 行"],
            }
        ]
        ctx = collect_report_context(plan=plan, inventory=inventory, figures=figures)
        self.assertIn("差异代谢物", ctx["objective"])
        self.assertEqual(ctx["figures"][0]["plot_type"], "volcano")

    def test_format_and_merge_insights(self) -> None:
        insights = {
            "summary": "总体概述。",
            "key_findings": ["发现 A", "发现 B"],
            "analysis_role": "用于验证分组差异。",
            "scientific_value": "提示潜在标志物。",
            "application_value": "暂无临床转化。",
            "limitations": ["样本量小"],
            "next_steps": ["扩大队列"],
        }
        md = format_insights_markdown(insights, zh=True)
        self.assertIn("结果解读与科研意义", md)
        self.assertNotIn("Demo", md)
        self.assertIn("主要发现", md)

        base = build_report_markdown(
            plan={"objective": "test", "workflow": []},
            inventory={"results_dir": "/x", "files": []},
            figures=[],
            language="zh",
        )
        merged = merge_insights_into_report(base, md, zh=True)
        self.assertIn("结果解读与科研意义", merged)
        self.assertIn("## 科学解读", merged)

    def test_generate_with_mock_llm(self) -> None:
        figure, response = _complete_report_fixture()
        mock = MagicMock()
        mock.think_complete.return_value = json.dumps(response, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as tmp:
            out = generate_report_insights(
                plan={"objective": "合成记录合同测试"},
                inventory={"results_dir": tmp, "files": []},
                figures=[figure], llm_client=mock, use_literature=False,
            )
        self.assertIn("Mock 总结", out.get("markdown") or "")
        self.assertNotIn("error", out)
        self.assertEqual(out["content_review"]["status"], "pass")
        self.assertEqual(out["manuscript_sections"], response["manuscript_sections"])
        self.assertEqual(out["figure_interpretations"], response["figure_interpretations"])
        self.assertEqual(mock.think_complete.call_count, 1)

    def test_invalid_manuscript_preserves_audit_without_publishing_model_prose(self) -> None:
        from web_frontend.backend.agent_c.report_insights import figure_interpretations_index

        figure, response = _complete_report_fixture()
        response["manuscript_sections"]["results"][0]["evidence_refs"] = ["unknown.fact"]
        response.update(error=None, content_review={"status": "pass"}, markdown="未经校验稿件")
        mock = MagicMock()
        mock.think_complete.return_value = json.dumps(response, ensure_ascii=False)
        with tempfile.TemporaryDirectory() as tmp:
            out = generate_report_insights(
                plan={"objective": "合成记录合同测试"},
                inventory={"results_dir": tmp, "files": []},
                figures=[figure], llm_client=mock, use_literature=False,
            )
            base = build_report_markdown(
                plan={"objective": "合成记录合同测试"},
                inventory={"results_dir": tmp, "files": []}, figures=[], language="zh",
            )
        self.assertIn("unknown evidence", out["error"])
        self.assertEqual(out["markdown"], "")
        for key in ("summary", "key_findings", "figure_interpretations", "manuscript_sections",
                    "analysis_role", "scientific_value", "application_value"):
            self.assertNotIn(key, out)
        self.assertEqual(out["content_review"]["status"], "partial")
        self.assertTrue(out["content_review"]["errors"])
        self.assertIn("context_snapshot", out)
        self.assertEqual(len(out["model_calls"]), 2)
        self.assertEqual(len(out["manuscript_reviews"]), 2)
        self.assertEqual(mock.think_complete.call_count, 2)
        self.assertEqual(figure_interpretations_index(out), {})
        self.assertEqual(merge_insights_into_report(base, out["markdown"], zh=True), base)

    def test_invalid_first_draft_can_retry_to_complete_valid_manuscript(self) -> None:
        figure, response = _complete_report_fixture()
        mock = MagicMock()
        mock.think_complete.side_effect = [
            json.dumps({"summary": "不完整初稿", "key_findings": ["初稿记录"]}, ensure_ascii=False),
            json.dumps(response, ensure_ascii=False),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out = generate_report_insights(
                plan={"objective": "合成记录合同测试"},
                inventory={"results_dir": tmp, "files": []},
                figures=[figure], llm_client=mock, use_literature=False,
            )
        self.assertNotIn("error", out)
        self.assertEqual(out["summary"], response["summary"])
        self.assertEqual(out["content_review"]["status"], "pass")
        self.assertIn("Mock 总结", out["markdown"])
        self.assertNotIn("不完整初稿", out["markdown"])
        self.assertEqual(mock.think_complete.call_count, 2)
        self.assertEqual(len(out["model_calls"]), 2)


if __name__ == "__main__":
    unittest.main()
