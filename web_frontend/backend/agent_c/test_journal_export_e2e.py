"""投稿导出端到端：PCA / 火山 / VIP / 热图必须产出 600dpi + 矢量 + sidecar。

合成数据始终跑；本机若有会话 60aca071 再对真实 mixOmics 结果跑一遍。
"""
from __future__ import annotations

import json
import os
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

from web_frontend.backend.agent_c.nature_distill.journal_export import (
    JOURNAL_DPI,
    JOURNAL_PLOT_TYPES,
)
from web_frontend.backend.agent_c.runner import run_agent_c

ROOT = Path(__file__).resolve().parents[3]
REAL_SESSION = ROOT / "outputspace" / "为当前的都匀毛尖数据进行非靶向代谢组分析_60aca071"
REAL_META = ROOT / "inputspace" / "为当前的都匀毛尖数据进行非靶向代谢组分析_60aca071" / "metadata.csv"

_FOUR = (
    ("pca", "pca_scores.csv"),
    ("volcano", "volcano_results.csv"),
    ("vip_bar", "vip_scores.csv"),
    ("heatmap_vip", "heatmap_top_vip_matrix.csv"),
)


def _four_plot_plan() -> dict:
    viz = []
    for i, (ptype, fname) in enumerate(_FOUR, start=1):
        viz.append(
            {
                "figure_id": f"Figure {i}",
                "plot_type": ptype,
                "title": ptype,
                "source_files": [fname],
                "purpose": f"投稿导出验收 {ptype}",
            }
        )
    return {
        "objective": "journal export e2e",
        "required_visualization": viz,
        "reporting_plan": {"language": "zh"},
    }


def _write_synthetic_results(root: Path) -> Path:
    results = root / "results"
    results.mkdir(parents=True)
    (results / "pca_scores.csv").write_text(
        ",PC1,PC2\nS1,1.2,0.3\nS2,0.9,-0.1\nS3,-1.1,0.4\nS4,-0.8,0.2\n",
        encoding="utf-8",
    )
    (results / "volcano_results.csv").write_text(
        "Feature,log2FC,pvalue,padj,neglog10p,Significant\n"
        "FT1,1.8,0.001,0.01,3.0,True\n"
        "FT2,-1.4,0.002,0.02,2.7,True\n"
        "FT3,0.2,0.4,0.8,0.4,False\n",
        encoding="utf-8",
    )
    (results / "vip_scores.csv").write_text(
        "Feature,VIP\nFT1,1.9\nFT2,1.3\nFT3,0.4\nFT4,2.2\n",
        encoding="utf-8",
    )
    (results / "heatmap_top_vip_matrix.csv").write_text(
        ",S1,S2,S3,S4\nFT1,0.1,0.2,-0.3,-0.1\nFT2,-0.4,-0.2,0.5,0.3\nFT3,0.0,0.1,0.2,-0.2\n",
        encoding="utf-8",
    )
    meta = root / "metadata.csv"
    meta.write_text("Sample,Group\nS1,A\nS2,A\nS3,B\nS4,B\n", encoding="utf-8")
    return results


def _assert_journal_bundle(figures: list[dict], captions: list[dict]) -> None:
    by_type = {str(f.get("plot_type")): f for f in figures}
    for ptype, source in _FOUR:
        item = by_type.get(ptype)
        self_msg = f"{ptype} 未出现在 C 产出中；有 {sorted(by_type)}"
        assert item is not None, self_msg
        assert item.get("status") == "rendered", f"{ptype} status={item.get('status')} {item.get('missing_reason')}"
        png = Path(str(item.get("png") or ""))
        assert png.is_file(), f"{ptype} 缺少 PNG"
        sidecar = png.with_name(png.stem + ".journal_export.json")
        assert sidecar.is_file(), f"{ptype} 缺少 {sidecar.name}"
        report = json.loads(sidecar.read_text(encoding="utf-8"))
        assert report.get("dpi") == JOURNAL_DPI, report
        from PIL import Image
        with Image.open(png) as image:
            assert abs(image.info.get("dpi", (0, 0))[0] - JOURNAL_DPI) < 1
            image.verify()
        assert report.get("pdf") and Path(str(report["pdf"])).is_file()
        assert report.get("svg") and Path(str(report["svg"])).is_file()
        assert "font_audit" in report
        assert report.get("collision_audit") == "skipped_until_matplotlib_geometry_gate"
        payload = item.get("journal_export") or {}
        cap_item = next((c for c in captions if c.get("plot_type") == ptype), {})
        cap_payload = cap_item.get("journal_export") or {}
        assert payload.get("dpi") == JOURNAL_DPI and cap_payload.get("dpi") == JOURNAL_DPI, (
            ptype,
            payload,
            cap_payload,
        )
        cap = next((c.get("caption") or "") for c in captions if c.get("plot_type") == ptype)
        assert source in cap, f"{ptype} 图注未写文件来源 {source!r}: {cap[:200]}"
        if ptype in {"volcano", "vip_bar"}:
            # Current producer contracts own their cutoffs; these fixtures have no
            # method audit and must not acquire a paper-specific default gate.
            assert "统计方法与阈值：" in cap
            if not (Path(item["data_dir"]) / "method_audit.json").is_file():
                assert "缺少生产者统计审计" in cap
                assert "VIP>1.2" not in cap
                assert "VIP > 1.2" not in cap


class JournalExportPipelineTest(unittest.TestCase):
    def setUp(self) -> None:
        env = patch.dict(os.environ, {"MASSAGENT_FIGURE_VISION": "0"})
        env.start()
        self.addCleanup(env.stop)

    def test_synthetic_four_matplotlib_journal_exports(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            results = _write_synthetic_results(root)
            out = root / "agent_c_output"
            with patch("agent_c.figure_vision.attach_vision_to_figures") as vision, patch(
                "agent_c.report_insights.generate_report_insights"
            ) as insights:
                manifest = run_agent_c(
                    plan=_four_plot_plan(),
                    results_dir=results,
                    output_dir=out,
                    metadata_csv=root / "metadata.csv",
                    figure_mode="plan",
                    language="zh",
                    use_llm=False,
                    use_literature=False,
                )
                vision.assert_not_called()
                insights.assert_not_called()
            figures = list(manifest.get("figures") or [])
            captions = json.loads((out / "captions.json").read_text(encoding="utf-8"))
            rendered_types = {str(f.get("plot_type")) for f in figures if f.get("status") == "rendered"}
            core = {ptype for ptype, _ in _FOUR}
            self.assertTrue(core.issubset(JOURNAL_PLOT_TYPES))
            self.assertTrue(core.issubset(rendered_types), rendered_types)
            _assert_journal_bundle(figures, captions)

    @unittest.skipUnless(
        REAL_SESSION.is_dir() and (REAL_SESSION / "mixOmics" / "结果" / "volcano_results.csv").is_file(),
        "本机没有会话 60aca071 的 mixOmics 结果",
    )
    def test_real_session_four_journal_exports(self) -> None:
        meta = REAL_META if REAL_META.is_file() else None
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "agent_c_output"
            manifest = run_agent_c(
                plan=_four_plot_plan(),
                results_dir=REAL_SESSION,
                output_dir=out,
                metadata_csv=meta,
                figure_mode="plan",
                language="zh",
                use_llm=False,
                use_literature=False,
            )
            figures = list(manifest.get("figures") or [])
            captions = json.loads((out / "captions.json").read_text(encoding="utf-8"))
            _assert_journal_bundle(figures, captions)


class JournalExportArtifactTests(unittest.TestCase):
    def assert_bundle(self, png: Path, renderer: str) -> dict:
        import fitz
        from PIL import Image
        from agent_c.plotting.journal_export import load_journal_export

        report = load_journal_export(png)
        self.assertIsNotNone(report)
        self.assertEqual(report["renderer"], renderer)
        with Image.open(png) as image:
            self.assertAlmostEqual(image.info["dpi"][0], report["dpi"], delta=1)
            self.assertGreater(image.width, 200)
        with fitz.open(report["pdf"]) as document:
            self.assertEqual(len(document), 1)
            self.assertGreater(len(document[0].get_text().strip()), 0)
        self.assertIn("<svg", Path(report["svg"]).read_text(encoding="utf-8"))
        return report

    def test_caption_reports_actual_source_and_producer_thresholds(self) -> None:
        from agent_c.figure_pipeline import _build_caption
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            actual = root / "actual_vip.csv"
            actual.write_text("Feature,VIP\na,1.8\n")
            job = {"figure_id": "Figure 1", "plot_type": "vip_bar", "data_dir": str(root),
                   "data_files": {"vip_scores.csv": str(actual)}, "source_files": ["unexecuted.csv"]}
            missing = _build_caption(job, [], "zh")
            self.assertIn("actual_vip.csv", missing)
            self.assertNotIn("unexecuted.csv", missing)
            self.assertIn("缺少生产者统计审计", missing)
            (root / "method_audit.json").write_text(json.dumps({"differential_statistics": {
                "effect_label": "log2 mean ratio", "use_fc_threshold": False,
                "use_fdr": True, "padj_threshold": 0.023,
                "vip_threshold": 1.7, "vip_operator": ">="}}))
            for language in ("zh", "en"):
                caption = _build_caption(job, [], language)
                self.assertIn("VIP >= 1.7", caption)
                self.assertIn("BH-FDR < 0.023", caption)
                self.assertNotIn("VIP>1.2", caption)

    def test_report_caption_rebuild_keeps_only_observed_source(self) -> None:
        from agent_c.report_execution_facts import bind_figure_execution_facts
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            actual = root / "actual_source.csv"
            actual.write_text("feature,value\na,1\n")
            for ptype in ("volcano", "heatmap_vip"):
                for zh in (True, False):
                    figure = {"figure_id": "Figure 1", "plot_type": ptype,
                              "data_dir": str(root), "data_files": {"source.csv": str(actual)},
                              "source_files": ["never_used.csv"],
                              "caption": "文件来源：invented.csv\nUnsupported mechanism p<0.001"}
                    bind_figure_execution_facts([figure], zh=zh)
                    self.assertIn("actual_source.csv", figure["caption"])
                    self.assertNotIn("invented.csv", figure["caption"])
                    self.assertNotIn("never_used.csv", figure["caption"])
                    self.assertNotIn("p<0.001", figure["caption"])
                    self.assertIn("unknown", figure["caption"])

    def test_shared_and_web_exporter_are_identical(self) -> None:
        from agent_c.plotting import journal_export as shared
        from web_frontend.backend.agent_c.nature_distill import journal_export as web
        self.assertIs(shared, web)

    def test_matplotlib_actual_dpi_and_font_warning(self) -> None:
        import matplotlib.pyplot as plt
        from agent_c.plotting.journal_export import export_matplotlib_figure
        with TemporaryDirectory() as tmp:
            png = Path(tmp) / "small.png"
            fig, ax = plt.subplots(figsize=(2, 1.5))
            ax.plot([0, 1], [0, 1])
            ax.set_title("Small label", fontsize=5)
            try:
                export_matplotlib_figure(fig, png, dpi=300)
            finally:
                plt.close(fig)
            report = self.assert_bundle(png, "matplotlib")
            self.assertEqual(report["dpi"], 300)
            self.assertFalse(report["font_audit"]["ok"])
            self.assertGreater(report["font_audit"]["n_below"], 0)

    def test_native_vega_bundle_uses_same_spec(self) -> None:
        from agent_c.plotting.journal_export import export_vegalite_figure
        spec = {"$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                "width": 120, "height": 90,
                "data": {"values": [{"group": "Actual A", "value": 2},
                                     {"group": "Actual B", "value": 5}]},
                "mark": "bar", "encoding": {"x": {"field": "group", "type": "nominal"},
                "y": {"field": "value", "type": "quantitative"}}}
        with TemporaryDirectory() as tmp:
            png = Path(tmp) / "native.png"
            export_vegalite_figure(spec, png)
            report = self.assert_bundle(png, "vega_lite")
            self.assertEqual(report["dpi"], JOURNAL_DPI)
            self.assertGreater(report["font_audit"]["n_checked"], 0)
            self.assertIn("Actual A", Path(report["svg"]).read_text())

    def test_matplotlib_fallback_still_exports_real_bundle(self) -> None:
        from agent_c.plotting.render_png import _render_and_build_echarts
        from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec, write_semantic_outputs
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = _write_synthetic_results(root)
            for ptype in ("vip_bar", "heatmap_vip"):
                with self.subTest(plot_type=ptype):
                    png = root / (ptype + ".png")
                    config = {"title": ptype, "figure_size": [3, 2]}
                    spec = build_vegalite_spec(plot_type=ptype, data_dir=data,
                                              metadata_csv=root / "metadata.csv", plot_config=config)
                    def fallback(target):
                        _render_and_build_echarts(plot_type=ptype, data_dir=data, upload_dir=root,
                                                 plot_config=config, output_path=target)
                    with patch("agent_c.plotting.journal_export.export_vegalite_figure",
                               side_effect=ImportError("native renderer unavailable")):
                        write_semantic_outputs(png_path=png, plot_config=config,
                                               vega_spec=spec, png_renderer=fallback)
                    report = self.assert_bundle(png, "matplotlib")
                    self.assertEqual(report["dpi"], JOURNAL_DPI)


if __name__ == "__main__":
    unittest.main()
