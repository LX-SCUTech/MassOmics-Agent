"""报告事实库、写作前核查和成稿复核。不调用模型。"""
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import json

from web_frontend.backend.agent_c.bio_interpretation import compact_pack
from web_frontend.backend.agent_c.report_audit import (
    audit_report_facts, format_execution_markdown, format_annotation_markdown,
    format_pathway_markdown, format_validation_markdown, format_quality_markdown,
)
from web_frontend.backend.agent_c.report_builder import build_report_markdown
from web_frontend.backend.agent_c.report_data_collector import collect_report_facts, write_report_facts
from web_frontend.backend.agent_c.report_insights import collect_execution_method_facts, collect_report_context
from web_frontend.backend.agent_c.report_reviewer import (
    append_matched_reading,
    apply_review_to_markdown,
    redact_formal_claims,
    review_report,
)


class ReportFactsTest(unittest.TestCase):
    def _session(self, root: Path) -> None:
        (root / "metadata.csv").write_text(
            "Sample,Group\nBK-1,BK\nDY-1,DY-1\nDY-2,DY-2\nQC-1,QC\n",
            encoding="utf-8",
        )
        summary = root / "mixOmics" / "结果"
        summary.mkdir(parents=True)
        (summary / "statistical_analysis_mixomics_summary.txt").write_text(
            "\n".join([
                "n_features: 993",
                "n_samples: 2",
                "groups: DY-1|DY-2",
                "original_groups: BK|DY-1|DY-2|QC",
                "use_fdr: True",
                "padj_threshold: 0.05",
                "vip_only features: 487",
                "vip_only_rule: finite(vip) AND vip >= 1.0",
                "significant features: 641",
                "selected features: 469",
                "selection_rule: significant AND finite(vip) AND vip >= 1.0",
                "supervised_scope: Role=='sample' only; QC/blank excluded",
            ]),
            encoding="utf-8",
        )

    def test_facts_keep_model_groups_and_rules(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._session(root)
            figures = [{
                "figure_id": "Figure 1",
                "plot_type": "pca_scores",
                "png": str(root / "pca.png"),
                "status": "copied_existing",
                "source": "existing",
            }]
            (root / "pca.png").write_bytes(b"png")
            facts = collect_report_facts(
                results_dir=root,
                metadata_csv=root / "metadata.csv",
                figures=figures,
                incomplete_figures=[{"plot_type": "volcano", "missing_reason": "没有差异表"}],
            )
            self.assertTrue(facts["experiment"]["grouping_conflict"])
            self.assertEqual(facts["experiment"]["comparison"], "DY-1、DY-2")
            selected = next(item for item in facts["statistics"] if item["name"] == "final_selected_features")
            self.assertEqual(selected["value"], "469")
            self.assertEqual(selected["filter"], "significant AND finite(vip) AND vip >= 1.0")
            self.assertEqual(selected["status"], "verified")
            self.assertEqual(facts["figures"][0]["figure_id"], "Figure 1")
            self.assertEqual(facts["incomplete_figures"][0]["status"], "failed")
            facts["audit"] = audit_report_facts(facts)
            self.assertTrue(facts["audit"]["blocking"])
            codes = {item["code"] for item in facts["audit"]["issues"]}
            self.assertIn("grouping_conflict", codes)
            self.assertIn("figure_not_completed", codes)
            path = write_report_facts(facts, root / "agent_c_output")
            self.assertTrue(path.is_file())

    def test_reviewer_flags_recast_count_and_figure(self) -> None:
        facts = {
            "experiment": {"grouping_conflict": True, "supervised_groups": ["DY-1", "DY-2"]},
            "statistics": [
                {"name": "final_selected_features", "value": "469", "status": "verified"},
            ],
            "figures": [{"figure_id": "Figure 1", "plot_type": "pca_scores", "status": "completed"}],
            "audit": {"issues": [{"severity": "critical", "code": "grouping_conflict", "message": "冲突"}], "blocking": True},
        }
        draft = "\n".join([
            "# 分析报告",
            "",
            "## 实验设计与比较关系",
            "",
            "监督统计实际使用的分组是：DY-1、DY-2。",
            "",
            "## 结果解读与科研意义",
            "",
            "BK vs DY 的比较得到 376 个显著差异特征。",
            "",
            "### Figure 9",
            "",
            "火山图已完成。",
        ])
        review = review_report(draft, facts)
        codes = {item["code"] for item in review["issues"]}
        self.assertIn("wrong_comparison", codes)
        self.assertIn("untraceable_count", codes)
        self.assertIn("unknown_figure", codes)
        marked = apply_review_to_markdown(draft, review)
        self.assertTrue(marked.startswith("# 分析报告（待审查）"))
        self.assertIn("## 报告核查", marked)

    def test_insights_and_bio_receive_the_fact_store(self) -> None:
        facts = {
            "experiment": {"grouping_conflict": True, "comparison": "DY-1、DY-2"},
            "statistics": [{"name": "total_features", "value": "993"}],
            "figures": [{"figure_id": "Figure 1", "plot_type": "pca_scores", "status": "completed"}],
            "incomplete_figures": [],
            "audit": {"issues": []},
        }
        with TemporaryDirectory() as tmp:
            context = collect_report_context(
                plan={"objective": "Observed result audit"},
                inventory={"results_dir": tmp,
                           "result_summary": json.dumps(facts, ensure_ascii=False), "files": []},
                figures=facts.get("figures", []), use_literature=False,
            )
        prompt = json.dumps(context, ensure_ascii=False)
        self.assertIn("993", prompt)
        self.assertIn("Figure 1", prompt)
        packed = compact_pack({"grouping_conflict": True, "comparison": "DY-1、DY-2"})
        self.assertTrue(packed["grouping_conflict"])
        self.assertEqual(packed["comparison"], "DY-1、DY-2")
        self.assertIn("source_facts", context)
        self.assertIn("result_facts", context)

    def test_recorded_methods_keep_missing_fields_unverified(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._session(root)
            summary = root / "mixOmics" / "结果" / "statistical_analysis_mixomics_summary.txt"
            summary.write_text(
                summary.read_text(encoding="utf-8") + "\nR_version=R version 4.4.3\nmixOmics_version=6.3.2\nlog2fc_threshold: 0.58\n",
                encoding="utf-8",
            )
            roles = root / "mixOmics" / "结果" / "_canonical_inputs"
            roles.mkdir(parents=True)
            (roles / "statistical_input_metadata_roles.csv").write_text(
                "Sample,Group,Role\nBK-1,BK,blank\nDY-1,DY-1,sample\nQC-1,QC,qc\n",
                encoding="utf-8",
            )
            knn = root / "kNN" / "结果"
            knn.mkdir(parents=True)
            (knn / "feature_filtering_and_missing_value_imputation_summary.txt").write_text(
                "\n".join([
                    "Input features: 9425",
                    "Final features after all selected filters: 993",
                    "min_presence: 0.8",
                    "min_intensity: 1000",
                    "KNN neighbors: 5",
                    "KNN metric: nan_euclidean",
                    "KNN weights: uniform",
                    "Standardized before imputation: False",
                    "Missing values imputed: 2220",
                    "Input features: 9425",
                    "After presence filtering: 993",
                    "Missing rate before imputation: 0.0721",
                    "Exclusion reasons:",
                    "  - presence_below_0.8: 8432 feature(s)",
                ]),
                encoding="utf-8",
            )
            (knn / "processing_audit.json").write_text(
                json.dumps({"parameters": {"qc_rsd_max": None}}),
                encoding="utf-8",
            )
            xcms = root / "XCMS-Centwave" / "结果"
            xcms.mkdir(parents=True)
            (xcms / "grouping_audit.json").write_text(
                json.dumps({"mass_grouping": {"centwave_ppm": 10.0, "resolved": {"group_ppm": 10.0}}}),
                encoding="utf-8",
            )
            (xcms / "xcms_process_history.txt").write_text(
                "type: Retention time correction\nParameter class: ObiwarpParam\n",
                encoding="utf-8",
            )
            (xcms / "data_preprocessing_xcms_quality_summary.txt").write_text(
                "\n".join([
                    "Peak width (rtmax-rtmin, s) quantiles: 50%=7.91",
                    "RT correction: median abs shift = 30.337s, max = 123.415s (n=10)",
                    "MS2 association skipped (extract_ms2=FALSE)",
                    "WARNING: unusually low peak count in file(s): BK-1.mzML",
                ]),
                encoding="utf-8",
            )
            mix = root / "mixOmics" / "结果"
            (mix / "statistical_analysis_mixomics_differential.csv").write_text(
                "feature_id,log2fc,significant\nFT1,,True\n",
                encoding="utf-8",
            )
            (mix / "plsda_validation_audit.txt").write_text(
                "\n".join([
                    "cv_folds=3; cv_repeats=10; seed=123",
                    "n_permutations=0",
                    "n_components=2",
                    "n_bio_samples=15",
                    "pca_sample_scope=sample",
                    "n_qc_samples=5",
                    "scale_method=autoscale",
                    "supervised_scope=Role=='sample' only; QC/blank excluded",
                ]),
                encoding="utf-8",
            )
            (mix / "plsda_metrics.csv").write_text(
                '"component","R2Y","Q2","cv_overall_error","cv_BER"\n"comp2",0.49794,0.48457,0.20667,0.20667\n',
                encoding="utf-8",
            )
            (root / "agent_b_receipt.json").write_text(
                json.dumps({
                    "stages": [
                        {
                            "stage": "statistical_analysis:4:mixOmics",
                            "status": "failed",
                            "issues": ["存在跳过标记"],
                        },
                        {
                            "stage": "differential_feature_extraction:5:extract_differential_features",
                            "status": "skipped",
                            "skip_reason": "逻辑产物尚未生成",
                        },
                        {
                            "stage": "network_analysis:8:FBMN",
                            "status": "skipped",
                            "skip_reason": "没有 MGF",
                        },
                    ]
                }),
                encoding="utf-8",
            )
            facts = collect_report_facts(
                results_dir=root,
                metadata_csv=root / "metadata.csv",
                figures=[{
                    "figure_id": "Figure 1",
                    "plot_type": "pca_scores",
                    "png": str(root / "pca.png"),
                    "status": "copied_existing",
                    "caption": "PCA 得分",
                    "input_file": "mixOmics/结果/pca_scores.csv",
                }],
            )
            (root / "pca.png").write_bytes(b"png")
            by_name = {item["name"]: item for item in facts["recorded_methods"]}
            self.assertEqual(by_name["centwave_ppm"]["value"], "10.0")
            self.assertEqual(by_name["centwave_ppm"]["status"], "verified")
            self.assertEqual(by_name["peakwidth"]["status"], "unverified")
            self.assertEqual(by_name["retention_time_correction"]["value"], "Obiwarp")
            self.assertEqual(by_name["retention_time_correction"]["status"], "verified")
            self.assertIn("30.337", by_name["retention_time_correction"]["notes"])
            self.assertEqual(by_name["ms2_extraction"]["value"], "FALSE")
            self.assertIn("log2fc 列均为空", by_name["log2fc_direction"]["notes"])
            self.assertEqual(by_name["peakwidth"]["value"], "结果文件未记录")
            self.assertEqual(by_name["xcms_version"]["status"], "unverified")
            self.assertEqual(by_name["knn_neighbors"]["value"], "5")
            self.assertEqual(by_name["r_version"]["value"], "R version 4.4.3")
            self.assertEqual(by_name["log2fc_direction"]["status"], "unverified")
            self.assertEqual(by_name["qc_rsd_threshold"]["value"], "未设置")
            self.assertEqual(by_name["tic"]["status"], "unverified")
            blank = next(item for item in facts["roles"]["by_role"] if item["role"] == "blank")
            self.assertEqual(blank["n"], 1)
            self.assertEqual(blank["groups"], ["BK"])
            self.assertEqual(facts["experiment"]["comparison"], "DY-1、DY-2")
            self.assertEqual(facts["validation"]["cv_folds"], "3")
            self.assertEqual(facts["validation"]["n_permutations"], "0")
            self.assertFalse(facts["validation"]["permutation_performed"])
            self.assertEqual(facts["validation"]["q2"], "0.48457")
            self.assertFalse(facts["quality"]["qc_clustering_supported"])
            self.assertIn("不能据此判断 QC 是否聚集", facts["quality"]["note"])
            self.assertEqual(facts["quality"]["missing_rate"], "0.0721")
            self.assertEqual(facts["quality"]["presence_excluded"], "8432")
            self.assertEqual(facts["validation"]["n_components"], "2")
            self.assertEqual(facts["validation"]["cv_ber"], "0.20667")
            self.assertFalse(facts["validation"]["model_fully_validated"])
            self.assertEqual(facts["boundaries"]["annotation"]["status"], "absent")
            self.assertEqual(facts["boundaries"]["annotation"]["n_annotated"], 0)
            self.assertEqual(facts["boundaries"]["pathway"]["status"], "absent")
            self.assertFalse(facts["boundaries"]["differential"]["volcano_present"])
            self.assertEqual(facts["boundaries"]["differential"]["stage_status"], "skipped")
            self.assertEqual(facts["figures"][0]["comparison"], "DY-1、DY-2")
            self.assertEqual(facts["figures"][0]["caption"], "PCA 得分")
            self.assertEqual(facts["figures"][0]["input_file"], "mixOmics/结果/pca_scores.csv")
            execution = format_execution_markdown(results_dir=root, incomplete_figures=[], zh=True)
            self.assertIn("没有 MGF", execution)
            self.assertIn("回执为 failed，但统计摘要文件存在", execution)

            context = collect_report_context(plan={'objective': 'Observed result audit'},
                inventory={'results_dir': str(root), 'result_summary': json.dumps(facts, ensure_ascii=False), 'files': []},
                figures=facts.get('figures', []), use_literature=False)
            prompt = json.dumps(context, ensure_ascii=False)
            self.assertIn("n_permutations", prompt)
            self.assertIn("blank", prompt)

            audit_dir = root / "identification_gnps" / "结果"
            audit_dir.mkdir(parents=True)
            (audit_dir / "method_audit.json").write_text(
                json.dumps({"tool": "identification_gnps", "parameters": {"ppm_tolerance": 10}}),
                encoding="utf-8",
            )
            actual_methods = collect_execution_method_facts(root)
            self.assertEqual(actual_methods["actual"]["ppm_tolerance"]["value"], 10)
            md = build_report_markdown(
                plan={
                    "objective": "比较",
                    "tools_required": "DO_NOT_COPY_THIS",
                    "workflow": [{"stage": "计划", "task": "PLAN_ONLY_STEP"}],
                    "interpretations": ["PLAN_FIGURE_9 是火山图"],
                },
                inventory={"results_dir": str(root), "metadata_csv": str(root / "metadata.csv"), "files": []},
                figures=[],
                language="zh",
                results_dir=root,
                method_facts=actual_methods,
            )
            methods = md.split("## 方法", 1)[1].split("\n## ", 1)[0]
            self.assertNotIn("DO_NOT_COPY_THIS", methods)
            self.assertIn("前体质量容差", methods)
            self.assertIn("method_audit.json", methods)
            self.assertIn("unavailable", methods)
            science = md.split("## 科学解读", 1)[1].split("\n## ", 1)[0]
            self.assertNotIn("PLAN_FIGURE_9", science)
            appendix = md.split("## 附录", 1)[1]
            self.assertIn("计划，未证明已执行", appendix)
            self.assertIn("PLAN_ONLY_STEP", appendix)
            self.assertIn("PLAN_FIGURE_9", appendix)
            self.assertIn("未执行谱库注释", format_annotation_markdown(facts))
            self.assertIn("未找到通路分析结果", format_pathway_markdown(facts))
            self.assertIn("不能写成模型已经充分验证", format_validation_markdown(facts))
            self.assertIn("填补前缺失率", format_quality_markdown(facts))

            bad = md.replace(
                "## 附录",
                "差异代谢物显示通路受到调控。模型已经充分验证。见方案 Figure 8。\n\n## 附录",
            )
            bad += "\n置换检验显著。QC 聚集良好。log2FC 为 DY 相对于 BK。\n"
            review = review_report(bad, facts)
            codes = {item["code"] for item in review["issues"]}
            self.assertIn("permutation_not_run", codes)
            self.assertIn("qc_clustering_unsupported", codes)
            self.assertIn("log2fc_direction_unrecorded", codes)
            self.assertIn("identity_overclaim", codes)
            self.assertIn("pathway_overclaim", codes)
            self.assertIn("model_not_validated", codes)
            self.assertIn("plan_figure_number", codes)
            clean = review_report(md, facts)
            clean_codes = {item["code"] for item in clean["issues"]}
            self.assertNotIn("permutation_not_run", clean_codes)
            self.assertNotIn("qc_clustering_unsupported", clean_codes)
            self.assertNotIn("log2fc_direction_unrecorded", clean_codes)
            self.assertNotIn("identity_overclaim", clean_codes)
            self.assertNotIn("pathway_overclaim", clean_codes)
            self.assertNotIn("model_not_validated", clean_codes)
            self.assertNotIn("plan_figure_number", clean_codes)


    def test_critical_sentences_do_not_stay_in_the_formal_section(self) -> None:
        facts = {
            "experiment": {"grouping_conflict": True},
            "boundaries": {
                "annotation": {"status": "absent"},
                "pathway": {"status": "absent"},
            },
        }
        draft = "\n".join([
            "## 结果解读与科研意义",
            "",
            "本研究比较都匀毛尖与对照（BK）。",
            "- 差异代谢物显示通路受到调控。",
            "- 该模型证明了加工阶段导致代谢变化。",
            "- 本次变化方向与文献一致。",
            "- 它证实了不同批次之间存在显著的代谢谱异质性。",
            "- PLS-DA 模型解释了约 49.3% 的方差。",
            "- 这些特征构成明确的候选目标库，可直接进入靶向代谢组。",
            "- 监督模型使用 DY-1 至 DY-5。",
            "",
            "## 科学解读",
            "",
            "方案里仍可出现对照（BK）。",
        ])
        cleaned, removed = redact_formal_claims(draft, facts)
        formal = cleaned.split("## 科学解读", 1)[0]
        self.assertNotIn("对照（BK）", formal)
        self.assertNotIn("通路受到调控", formal)
        self.assertNotIn("导致", formal)
        self.assertNotIn("与文献一致", formal)
        self.assertNotIn("证实了", formal)
        self.assertNotIn("49.3%", formal)
        self.assertNotIn("候选目标库", formal)
        self.assertIn("DY-1 至 DY-5", formal)
        kept = append_matched_reading(cleaned, {
            **facts,
            "validation": {"r2y": "0.498", "q2": "0.485", "n_permutations": "0"},
            "score_variance": {"pca": [{"component": "PC1", "explained_variance": "0.267"}]},
            "statistics": [{"name": "vip_only", "value": "487"}],
        })
        self.assertIn("不是 PCA 主成分的方差解释率", kept)
        self.assertIn("PC1 26.7%", kept)
        self.assertIn("对照（BK）", cleaned.split("## 科学解读", 1)[1])
        self.assertTrue(removed)


if __name__ == "__main__":
    unittest.main()
