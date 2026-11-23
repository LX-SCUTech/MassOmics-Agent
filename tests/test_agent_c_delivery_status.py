"""A completed renderer must not conceal failed QA or failed interpretation."""
import json

import pytest


@pytest.mark.parametrize("failure", ["collision", "interpretation"])
def test_real_report_exports_propagate_delivery_failure(tmp_path, monkeypatch, failure):
    from agent_c import runner

    source = tmp_path / "results"
    source.mkdir()
    (source / "pca_scores.csv").write_text(
        "Sample,PC1,PC2\na1,-2,0\na2,-1,1\na3,-1,-1\nb1,1,0\nb2,2,1\nb3,2,-1\n")
    (source / "pca_explained_variance.csv").write_text("component,explained_variance\nPC1,0.5\nPC2,0.3\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\na1,A,sample\na2,A,sample\na3,A,sample\nb1,B,sample\nb2,B,sample\nb3,B,sample\n")
    original_render = runner.render_jobs

    def render_with_observed_failure(*args, **kwargs):
        figures = original_render(*args, **kwargs)
        assert figures and figures[0]["status"] == "rendered", figures
        if failure == "collision":
            figures[0]["quality"]["collision"].update(verdict="FIX BEFORE DELIVERY", fail_count=1)
        return figures

    monkeypatch.setattr(runner, "render_jobs", render_with_observed_failure)
    if failure == "interpretation":
        from agent_c import report_insights, figure_vision
        monkeypatch.setattr(figure_vision, "attach_vision_to_figures", lambda *a, **k: None)
        monkeypatch.setattr(report_insights, "generate_report_insights",
                            lambda **kwargs: {"error": "observed transport failure", "markdown": ""})
    output = runner.run_agent_c(
        plan={"objective": "PCA", "required_visualization": [{"figure_id": "PCA", "plot_type": "pca"}]},
        results_dir=source, output_dir=tmp_path / "report", metadata_csv=metadata,
        use_llm=failure == "interpretation", use_literature=False, export_publication=False,
    )
    assert output["status"] == "partial"
    assert output["delivery_failures"]
    if failure == "interpretation":
        evidence = json.loads((tmp_path / "report" / "report_insights.json").read_text())
        assert evidence["error"] == "observed transport failure"
