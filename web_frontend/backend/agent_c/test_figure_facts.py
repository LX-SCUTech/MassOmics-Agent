"""FigureFacts 只核对结果文件里的数字。"""
from __future__ import annotations

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from web_frontend.backend.agent_c.figure_engine.figure_registry import extract_figure_facts


SESSION = Path("/data3/chenyihang/MOA_complete_lx/outputspace/20261023_123428_584834")


class FigureFactsTest(unittest.TestCase):
    def test_pca_variance_matches_the_result_file(self) -> None:
        if not (SESSION / "mixOmics/结果/pca_explained_variance.csv").is_file():
            self.skipTest("当前会话没有 PCA 方差文件")
        facts = extract_figure_facts(SESSION, {"figure_id": "Figure 2", "plot_type": "pca"})
        self.assertIsNotNone(facts)
        variance = next(item for item in facts["facts"] if item["fact_type"] == "variance_explained")
        self.assertAlmostEqual(variance["value"]["PC1"], 0.267261701544449)
        self.assertEqual(variance["level"], "computed")
        self.assertIn("pca_explained_variance.csv", variance["source"])
        self.assertNotEqual(facts["validation"]["status"], "passed")

    def test_missing_variance_file_does_not_invent_a_percentage(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pca_scores.csv").write_text("sample,PC1,PC2\nA,0.1,0.2\n", encoding="utf-8")
            facts = extract_figure_facts(root, {"figure_id": "Figure 1", "plot_type": "pca"})
            self.assertTrue(any("不写主成分解释比例" in item for item in facts["limitations"]))
            blob = json.dumps(facts, ensure_ascii=False)
            self.assertNotIn("variance_explained", blob)
            self.assertNotIn("%", blob)

    def test_plsda_keeps_coordinate_variance_apart_from_r2y(self) -> None:
        if not (SESSION / "mixOmics/结果/plsda_metrics.csv").is_file():
            self.skipTest("当前会话没有 PLS-DA 指标")
        facts = extract_figure_facts(SESSION, {"figure_id": "Figure 1", "plot_type": "plsda"})
        kinds = {item["fact_type"]: item for item in facts["facts"]}
        self.assertIn("component_coordinate_variance", kinds)
        self.assertIn("model_fit", kinds)
        self.assertNotEqual(kinds["component_coordinate_variance"]["source"], kinds["model_fit"]["source"])
        self.assertEqual(kinds["model_fit"]["level"], "statistical")
        self.assertEqual(kinds["n_permutations"]["value"], 0)

    def test_narrative_for_the_four_figures_only_restates_facts(self) -> None:
        from web_frontend.backend.agent_c.figure_data_narrative import build_figure_data_narrative

        if not (SESSION / "mixOmics/结果/pca_explained_variance.csv").is_file():
            self.skipTest("当前会话没有 PCA 方差文件")
        narr = build_figure_data_narrative("pca", SESSION, results_root=SESSION)
        text = "\n".join(narr["bullets"])
        self.assertIn("26.7%", text)
        self.assertIn("不证明生物标志物", text)
        self.assertEqual(narr["figure_facts"]["figure_type"], "pca")
        vip = build_figure_data_narrative("vip_bar", SESSION, results_root=SESSION)
        vip_text = "\n".join(vip["bullets"])
        self.assertIn("FT4234", vip_text)
        self.assertIn("不等于统计显著性", vip_text)

    def test_rules_name_the_sentence_and_fact_without_a_score(self) -> None:
        from web_frontend.backend.agent_c.figure_engine.interpretation_rules import (
            review_figure_interpretations,
        )

        figure_facts = [
            {
                "figure_id": "Figure 2",
                "figure_type": "pca",
                "facts": [{"fact_id": "F003", "fact_type": "variance_explained", "value": {"PC1": 0.27}}],
            },
            {
                "figure_id": "Figure 3",
                "figure_type": "vip_bar",
                "facts": [{"fact_id": "F002", "fact_type": "vip_gt_1_count", "value": 10}],
            },
            {
                "figure_id": "Figure 4",
                "figure_type": "heatmap_vip",
                "facts": [{"fact_id": "F001", "fact_type": "matrix_shape", "value": {"rows": 5, "columns": 4}}],
            },
        ]
        text = "\n".join([
            "## 结果解读与科研意义",
            "",
            "PCA 显示两组存在显著差异。",
            "VIP 高说明显著。",
            "热图呈现显著上调。",
            "PCA 只描述分布，不是组间差异的显著性。",
            "",
            "## 科学解读",
            "",
            "这里的显著差异不在正式解读范围内。",
        ])
        issues = review_figure_interpretations(figure_facts, text)
        self.assertNotIn("score", issues[0])
        codes = {item["code"]: item for item in issues}
        self.assertEqual(codes["pca_group_significance"]["fact_id"], "F003")
        self.assertIn("显著差异", codes["pca_group_significance"]["sentence"])
        self.assertEqual(codes["vip_as_significance"]["fact_id"], "F002")
        self.assertEqual(codes["heatmap_color_as_significance"]["fact_id"], "F001")
        self.assertNotIn("不是组间差异的显著性", {item["sentence"] for item in issues})

    def test_relations_only_when_both_figures_exist(self) -> None:
        from web_frontend.backend.agent_c.figure_engine.figure_relations import compare_figure_facts

        pca = {
            "figure_id": "Figure 2",
            "figure_type": "pca",
            "facts": [
                {"fact_type": "sample_count", "value": 15},
                {"fact_type": "sample_ids", "value": ["A", "B"]},
            ],
        }
        plsda = {
            "figure_id": "Figure 1",
            "figure_type": "plsda",
            "facts": [
                {"fact_type": "sample_count", "value": 14},
                {"fact_type": "sample_ids", "value": ["A", "C"]},
            ],
        }
        only_pca = compare_figure_facts([pca])
        self.assertEqual(only_pca, [])
        pair = compare_figure_facts([pca, plsda])[0]
        self.assertFalse(pair["consistent"])
        self.assertIn("不一致", "".join(pair["statements"]))
        self.assertIn("不表示 PCA 与 PLS-DA 互相证明", "".join(pair["statements"]))
        vip = {
            "figure_id": "Figure 3",
            "figure_type": "vip_bar",
            "facts": [{"fact_type": "top_vip", "value": [{"feature": "FT1", "vip": 1.2}]}],
        }
        heatmap = {
            "figure_id": "Figure 4",
            "figure_type": "heatmap_vip",
            "facts": [{"fact_type": "feature_ids", "value": ["FT9"]}],
        }
        feature_pair = compare_figure_facts([vip, heatmap])[0]
        self.assertFalse(feature_pair["consistent"])
        self.assertIn("FT1", "".join(feature_pair["statements"]))
        self.assertIn("不能写成 VIP 与热图互相证明", "".join(feature_pair["statements"]))

    def test_missing_volcano_file_is_only_a_limitation(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            facts = extract_figure_facts(root, {"figure_id": "Figure 9", "plot_type": "volcano"})
            self.assertIn("不补画火山图", "".join(facts["limitations"]))
            self.assertEqual(facts["facts"], [])
            self.assertEqual(list(root.glob("*.png")), [])

    def test_volcano_counts_come_from_the_csv(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "volcano_results.csv").write_text(
                "feature,log2FC,Significant\nA,1.2,True\nB,-0.4,False\nC,,True\n",
                encoding="utf-8",
            )
            facts = extract_figure_facts(root, {"figure_id": "Figure 2", "plot_type": "volcano"})
            kinds = {item["fact_type"]: item["value"] for item in facts["facts"]}
            self.assertEqual(kinds["row_count"], 3)
            self.assertEqual(kinds["significant_count"], 2)
            self.assertEqual(kinds["log2fc_direction_counts"]["positive"], 1)
            self.assertEqual(kinds["log2fc_direction_counts"]["negative"], 1)
            self.assertEqual(list(root.glob("*.png")), [])

    def test_color_edit_does_not_recompute_and_threshold_needs_a_column(self) -> None:
        from web_frontend.backend.agent_c.figure_engine.edit_scope import (
            classify_plot_patch,
            columns_allow_threshold,
            stale_threshold_mentions,
        )

        color = classify_plot_patch({"colors": {"upregulated": "#990000"}})
        self.assertEqual(color["kind"], "style")
        self.assertFalse(color["recompute"])
        threshold = classify_plot_patch({"thresholds": {"p": 0.01, "log2fc": 1.5}})
        self.assertEqual(threshold["kind"], "analysis")
        self.assertFalse(threshold["recompute"])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "volcano_results.csv").write_text(
                "feature,log2FC,padj\nA,1.2,0.01\n",
                encoding="utf-8",
            )
            ok, note = columns_allow_threshold(root, "volcano")
            self.assertTrue(ok)
            self.assertIn("不重算", note)
            (root / "vip_scores.csv").write_text("Feature,name\nFT1,x\n", encoding="utf-8")
            allowed, reason = columns_allow_threshold(root, "vip_bar")
            self.assertFalse(allowed)
            self.assertIn("不重算 VIP 或 P 值", reason)
        stale = stale_threshold_mentions(
            "显著性筛选使用 padj<0.05。\n图的颜色是红色。",
            {"p": 0.05},
            {"p": 0.01},
        )
        self.assertEqual(len(stale), 1)
        self.assertIn("0.05", stale[0])

    def test_report_percentage_must_match_figure_facts(self) -> None:
        from web_frontend.backend.agent_c.bio_interpretation import format_bio_markdown
        from web_frontend.backend.agent_c.figure_engine.interpretation_rules import check_figure_percentages

        figure_facts = [{
            "figure_id": "Figure 2",
            "figure_type": "pca",
            "facts": [{
                "fact_id": "F003",
                "fact_type": "variance_explained",
                "value": {"PC1": 0.267, "PC2": 0.226},
            }],
        }]
        issues = check_figure_percentages("PCA 的 PC1 解释了 80% 的方差。", figure_facts)
        self.assertEqual(issues[0]["fact_id"], "F003")
        self.assertIn("26.7%", issues[0]["message"])
        matched = check_figure_percentages("PCA 的 PC1 解释比例是 26.7%。", figure_facts)
        self.assertEqual(matched, [])
        bio = format_bio_markdown(
            {"identity_status": "no_identity", "cards": [], "literature": [], "entities": [], "features": []},
            {"findings": [], "summary": "这些代谢物升高了。"},
        )
        self.assertIn("不能把这些特征映射成具体代谢物", bio)
        self.assertNotIn("这些代谢物升高了", bio)


if __name__ == "__main__":
    unittest.main()
