"""Agent C 核心接口：方案解析、B 结果清点、出图（不依赖网页会话）。"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent_c.b_handoff import RESULTS_LEAF, handoff_summary
from agent_c.figure_pipeline import match_figures
from agent_c.plan_parser import parse_plan, resolve_plot_type
from agent_c.report_builder import build_report_markdown
from agent_c.results_inventory import inventory_results
from agent_c.runner import run_agent_c


SAMPLE_MD = """# Objective
比较 Control 与 Treatment 的差异代谢物。

# Data understanding
10 个 mzML 样本，两组各 5 重复。

# Workflow
1. 预处理
2. 统计

# Required visualization

| 图号 | 图型 | 用途 | 预期观察 |
|------|------|------|----------|
| Figure 1 | PCA | 样本分离 | 两组在 PC1 上分开 |
| Figure 2 | 火山图 | 差异显著性 | 显著上调/下调点分布 |

# Interpretation guideline
PCA 分离只说明组间方差结构，不单独等于生物标志物。

# Reporting plan
中文；结论必须引用图号。
"""


class AgentCInterfaceTests(unittest.TestCase):
    def test_resolve_plot_type(self):
        self.assertEqual(resolve_plot_type("PCA 得分图"), "pca")
        self.assertEqual(resolve_plot_type("火山图"), "volcano")
        self.assertEqual(resolve_plot_type("volcano_plot"), "volcano")

    def test_parse_markdown_plan(self):
        plan = parse_plan(SAMPLE_MD)
        self.assertIn("差异代谢物", plan["objective"])
        figs = plan["required_visualization"]
        self.assertEqual(len(figs), 2)
        self.assertEqual(figs[0]["plot_type"], "pca")
        self.assertEqual(figs[1]["plot_type"], "volcano")

    def test_parse_massomics_plan_document(self):
        plan = parse_plan(
            {
                "goal": "比较两组差异代谢物",
                "steps": [
                    {
                        "step_number": 1,
                        "description": "XCMS 预处理",
                        "tools": ["data_preprocessing_xcms"],
                    },
                    {
                        "step_number": 2,
                        "description": "mixOmics 统计",
                        "output_filename": "pca_scores.csv volcano_results.csv",
                        "tools": ["statistical_analysis_mixomics"],
                    },
                ],
                "visualizations": [
                    {
                        "name": "PCA 分组",
                        "chart_type": "PCA得分图",
                        "source_step": 2,
                    },
                    {
                        "name": "火山图",
                        "chart_type": "火山图",
                        "source_step": 2,
                    },
                ],
                "interpretations": [
                    {"target": "pca_scores.csv", "criteria": "同组聚集", "note": "不等于生物标志物"}
                ],
                "report": {"audience": "课题组", "sections": ["结果"]},
            }
        )
        self.assertEqual(plan["plan_format"], "massomics")
        types = {f["plot_type"] for f in plan["required_visualization"]}
        self.assertIn("pca", types)
        self.assertIn("volcano", types)

    def test_inventory_prefers_tool_result_leaf(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            preferred = root / "mixOmics" / RESULTS_LEAF
            preferred.mkdir(parents=True)
            (preferred / "pca_scores.csv").write_text(
                "sample,PC1,PC2\nS1,0.1,0.2\nS2,-0.1,0.3\n",
                encoding="utf-8",
            )
            legacy = root / "statistical_analysis" / "statistical_analysis_mixomics"
            legacy.mkdir(parents=True)
            (legacy / "pca_scores.csv").write_text(
                "sample,PC1,PC2\nOLD,1,1\n",
                encoding="utf-8",
            )
            inv = inventory_results(root)
            pca_items = [p for p in inv["plottable"] if p["plot_type"] == "pca"]
            self.assertGreaterEqual(len(pca_items), 1)
            self.assertEqual(Path(pca_items[0]["data_dir"]).name, RESULTS_LEAF)
            summary = handoff_summary(root)
            self.assertEqual(len(summary["tool_result_dirs"]), 1)
            self.assertIn("pca_scores", summary["canonical_files"])

    def test_run_agent_c_renders_pca_from_b_layout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "mixOmics" / RESULTS_LEAF
            data_dir.mkdir(parents=True)
            (data_dir / "pca_scores.csv").write_text(
                ",PC1,PC2\nS1,0.12,-0.3\nS2,-0.2,0.15\nS3,0.05,0.4\nS4,-0.11,-0.2\n",
                encoding="utf-8",
            )
            (root / "metadata.csv").write_text(
                "Sample,Group\nS1,A\nS2,A\nS3,B\nS4,B\n",
                encoding="utf-8",
            )
            plan = {
                "goal": "看两组在 PCA 上是否分离",
                "steps": [
                    {
                        "step_number": 1,
                        "description": "mixOmics 统计",
                        "output_filename": "pca_scores.csv",
                        "tools": ["statistical_analysis_mixomics"],
                    }
                ],
                "visualizations": [
                    {
                        "name": "PCA",
                        "chart_type": "PCA得分图",
                        "source_step": 1,
                    }
                ],
                "report": {"audience": "test", "sections": ["结果"]},
            }
            out = run_agent_c(
                plan=plan,
                results_dir=root,
                metadata_csv=root / "metadata.csv",
                figure_mode="plan",
                use_llm=False,
                use_literature=False,
            )
            self.assertIn(out.get("status"), {"ok", "partial"})
            figures = out.get("figures") or []
            pca = next((f for f in figures if f.get("plot_type") == "pca"), None)
            self.assertIsNotNone(pca)
            self.assertEqual(pca.get("status"), "rendered")
            self.assertTrue(Path(pca["png"]).is_file())
            report = (out.get("report") or {}).get("markdown")
            self.assertTrue(report and Path(report).is_file())

    def test_match_figures_missing_volcano_stays_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "mixOmics" / RESULTS_LEAF
            data_dir.mkdir(parents=True)
            (data_dir / "pca_scores.csv").write_text(
                ",PC1,PC2\nS1,0.1,0.2\nS2,-0.1,0.1\n",
                encoding="utf-8",
            )
            plan = parse_plan(SAMPLE_MD)
            inv = inventory_results(root)
            jobs = match_figures(plan, inv, figure_mode="plan")
            types = {j.get("plot_type"): j.get("status") for j in jobs}
            self.assertEqual(types.get("pca"), "ready")
            self.assertNotEqual(types.get("volcano"), "ready")
            md = build_report_markdown(plan=plan, inventory=inv, figures=jobs, language="zh")
            self.assertIn("PCA", md)


if __name__ == "__main__":
    unittest.main()
