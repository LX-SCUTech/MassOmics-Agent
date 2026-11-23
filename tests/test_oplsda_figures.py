"""True R/ropls scores and permutation data stay OPLS through C exports."""
import io
import json
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest


@pytest.mark.parametrize("text,kind", [
    ("OPLS-DA scores", "oplsda"), ("OPLSDA得分图", "oplsda"),
    ("正交偏最小二乘判别分析得分图", "oplsda"),
    ("OPLS-DA permutation test", "oplsda_permutation"),
    ("正交偏最小二乘置换检验", "oplsda_permutation"),
    ("PLS-DA scores", "plsda"),
])
def test_method_names_do_not_alias_opls_to_pls(text, kind):
    from agent_c.plan_parser import resolve_plot_type, resolve_all_plot_types

    assert resolve_plot_type(text) == kind
    if kind.startswith("opls"):
        assert not {"plsda", "plsda_permutation"} & set(resolve_all_plot_types(text))


def test_opls_combined_request_becomes_two_real_views():
    from agent_c.plan_parser import parse_plan

    plan = parse_plan({"goal": "binary classification", "steps": [], "visualizations": [
        {"name": "OPLS-DA scores and permutation test", "chart_type": "scatter", "source_step": 1}]})
    assert {f["plot_type"] for f in plan["required_visualization"]} == {"oplsda", "oplsda_permutation"}
    only_permutation = parse_plan({"goal": "binary classification", "steps": [], "visualizations": [
        {"name": "OPLS-DA permutation test", "chart_type": "scatter", "source_step": 1}]})
    assert [f["plot_type"] for f in only_permutation["required_visualization"]] == ["oplsda_permutation"]


def test_missing_orthogonal_or_permutations_is_not_applicable(tmp_path):
    from agent_c.figure_pipeline import render_jobs

    pd.DataFrame({"sample": ["S1", "S2"], "t1": [1., -1.]}).to_csv(tmp_path / "oplsda_scores.csv", index=False)
    pd.DataFrame({"sim": [1.], "R2Y(cum)": [.8], "Q2(cum)": [.4]}).to_csv(
        tmp_path / "statistical_analysis_simca_permutation.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nS1,A\nS2,B\n")
    jobs = [{"figure_id": kind, "plot_type": kind, "data_dir": str(tmp_path), "status": "ready"}
            for kind in ("oplsda", "oplsda_permutation")]
    result = render_jobs(jobs, output_dir=tmp_path / "c", metadata_csv=metadata, use_literature=False)
    assert [r["status"] for r in result] == ["not_applicable", "not_applicable"]
    assert not list((tmp_path / "c/figures").glob("*.png"))


@pytest.mark.integration
def test_real_ropls_to_inventory_parser_figures_and_report_facts(tmp_path):
    from src.tools import step8_statistical_analysis as s8
    from src.tools._shared import _get_rscript
    from agent_c.plan_parser import parse_plan
    from agent_c.results_inventory import inventory_results
    from agent_c.figure_pipeline import match_figures, render_jobs
    from agent_c.figure_data_narrative import enrich_figures_data_narrative

    rng = np.random.default_rng(987)
    samples = [f"S{i:02}" for i in range(18)]
    values = rng.lognormal(5, .6, (12, len(samples)))
    values[:4, 9:] *= 2.8
    ids = [f"F{i:03}" for i in range(12)]
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, "feature_id", ids)
    path = tmp_path / "matrix.csv"
    frame.to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["A"] * 9 + ["B"] * 9,
                  "Role": ["sample"] * 18}).to_csv(metadata, index=False)
    schema = {"schema_version": 1, "orientation": "feature_by_sample",
              "feature_id_column": "feature_id", "sample_columns": samples,
              "feature_roles": dict.fromkeys(ids, "measurement"), "metadata_columns": [],
              "coordinates": None, "provenance": {"intensity_scale": "linear peak area"}}
    output = tmp_path / "statistics"
    result = s8.statistical_analysis_simca_impl(
        str(path), str(output), str(metadata), model_type="oplsda", ortho_components=1,
        input_type="quantitative_matrix", matrix_schema=schema,
        transform_method="log10", scale_method="pareto", test_method="mannwhitney_u",
        use_fc_threshold=False, effect_size_method="log2_mean_ratio", n_permutations=10)
    assert result["backend"] == "R/ropls"
    scores = pd.read_csv(output / "oplsda_scores.csv")
    assert list(scores) == ["sample", "t1", "to1"]
    # Independently read the actual R model, rather than comparing copied CSVs.
    code = ('suppressPackageStartupMessages(library(ropls)); m <- readRDS(' +
            json.dumps(str(output / "ropls_model.rds")) + '); ' +
            'write.table(data.frame(sample=rownames(m@scoreMN),t1=m@scoreMN[,1],'
            'to1=m@orthoScoreMN[match(rownames(m@scoreMN),rownames(m@orthoScoreMN)),1]),'
            'stdout(),sep=",",row.names=FALSE,quote=FALSE)')
    actual = subprocess.run([_get_rscript(), "--vanilla", "-e", code], check=True, capture_output=True, text=True)
    r_scores = pd.read_csv(io.StringIO(actual.stdout))
    assert scores["sample"].tolist() == r_scores["sample"].tolist() == samples
    np.testing.assert_allclose(scores[["t1", "to1"]], r_scores[["t1", "to1"]], rtol=1e-10)
    permutations = pd.read_csv(output / "statistical_analysis_simca_permutation.csv")
    assert len(permutations) == 11 and permutations.iloc[0]["sim"] == 1
    plan = parse_plan({"goal": "binary classification", "steps": [], "visualizations": [
        {"name": "OPLS-DA scores", "chart_type": "OPLS-DA", "source_step": 1},
        {"name": "OPLS-DA permutation test", "chart_type": "OPLS-DA permutation", "source_step": 1}]})
    inventory = inventory_results(output, metadata_csv=metadata)
    assert {"oplsda", "oplsda_permutation"} <= {p["plot_type"] for p in inventory["plottable"]}
    jobs = match_figures(plan, inventory)
    assert len(jobs) == 2 and all(j["status"] == "ready" for j in jobs)
    rendered = render_jobs(jobs, output_dir=tmp_path / "agent_c", metadata_csv=metadata,
                           use_literature=False, enable_quality_gates=True)
    assert all(f["status"] == "rendered" for f in rendered), rendered
    for figure in rendered:
        png = Path(figure["png"])
        assert all(png.with_suffix(ext).is_file() for ext in (".png", ".svg", ".pdf"))
        assert "<image" not in png.with_suffix(".svg").read_text()
    score_plot = next(f for f in rendered if f["plot_type"] == "oplsda")
    score_spec = json.loads(Path(score_plot["png"]).with_suffix(".vl.json").read_text())
    assert score_spec["usermeta"]["axis_names"] == ["t1 (predictive)", "to1 (orthogonal)"]
    np.testing.assert_allclose([[r["x"], r["y"]] for r in score_spec["data"]["values"]], scores[["t1", "to1"]])
    perm_plot = next(f for f in rendered if f["plot_type"] == "oplsda_permutation")
    perm_spec = json.loads(Path(perm_plot["png"]).with_suffix(".vl.json").read_text())
    assert perm_spec["usermeta"]["n_permutations"] == 10
    assert [r["similarity"] for r in perm_spec["data"]["values"]][::2] == permutations["sim"].tolist()
    enrich_figures_data_narrative(rendered, results_dir=output, metadata_csv=metadata)
    assert score_plot["data_narrative"]["stats"]["axis_columns"] == ["t1", "to1"]
    assert "OPLS-DA" in " ".join(perm_plot["data_narrative"]["bullets"])
    assert "10" in " ".join(perm_plot["data_narrative"]["bullets"])


def test_volcano_threshold_caption_uses_audited_raw_p(tmp_path, monkeypatch):
    from matplotlib.axes import Axes
    from agent_c.plotting.plot_renderer import render_volcano_plot_png

    table = tmp_path / "volcano_results.csv"
    pd.DataFrame({"feature_id": ["F1", "F2"], "log2FC": [1., -.5],
                  "pvalue": [.01, .2], "padj": [.02, .3], "Significant": [True, False]}).to_csv(table, index=False)
    (tmp_path / "method_audit.json").write_text(json.dumps({"differential_statistics": {
        "use_fdr": False, "pvalue_threshold": .03, "padj_threshold": .05,
        "log2fc_threshold": .58, "use_fc_threshold": False}}))
    texts = []
    original = Axes.text

    def capture(self, x, y, text, *args, **kwargs):
        texts.append(str(text))
        return original(self, x, y, text, *args, **kwargs)

    monkeypatch.setattr(Axes, "text", capture)
    png = tmp_path / "volcano.png"
    render_volcano_plot_png(table, {"thresholds": {"padj": .05}, "marks": {"top_n": 0}}, png)
    assert png.is_file() and png.stat().st_size > 1000
    assert any("p<0.03" in t for t in texts)
    assert not any("padj<" in t for t in texts)
