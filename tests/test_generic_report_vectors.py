import json
from pathlib import Path

from agent_c.runner import run_agent_c


def test_unprovided_grade_order_is_removed_without_changing_group_findings():
    from agent_c.report_insights import remove_unsupported_grade_order
    context = {"scientific_feedback": {"scientific_diagnostic.json": {"data_inventory": {
        "biological_groups": {"value": {"G1": 3, "G2": 3, "G3": 3}},
        "sample_design": {"value": [{"Sample": "S1", "Group": "G1"}]}}}}}
    value = {"scientific_value": "低等级（G1/G2）更相似，高等级（G3）偏离。"}
    assert remove_unsupported_grade_order(value, context)
    assert value["scientific_value"] == "G1/G2更相似，G3偏离。"
    context["scientific_feedback"]["scientific_diagnostic.json"]["data_inventory"]["sample_design"]["value"][0]["Grade"] = "low"
    explicit = {"summary": "低等级（G1）"}
    assert not remove_unsupported_grade_order(explicit, context)


def test_generic_report_renders_vector_even_when_b_png_exists(tmp_path, monkeypatch):
    import agent_c.figure_vision
    import agent_c.report_insights
    monkeypatch.setattr(agent_c.figure_vision, "attach_vision_to_figures", lambda *a, **k: None)
    monkeypatch.setattr(agent_c.report_insights, "generate_report_insights", lambda **k: {})
    data = tmp_path / "mixOmics" / "结果"
    data.mkdir(parents=True)
    (data / "pca_scores.csv").write_text(
        ",PC1,PC2\nS1,0.12,-0.3\nS2,-0.2,0.15\nS3,0.05,0.4\nS4,-0.11,-0.2\n")
    (data / "pca_explained_variance.csv").write_text(
        "component,explained_variance,cumulative\nPC1,0.6,0.6\nPC2,0.2,0.8\n")
    # Existing B image must never replace a fresh vector figure in a blind run.
    from PIL import Image
    Image.new("RGB", (20, 20), "white").save(data / "pca_plot.png")
    (tmp_path / "metadata.csv").write_text("Sample,Group\nS1,A\nS2,A\nS3,B\nS4,B\n")
    (tmp_path / "knowledge_policy.json").write_text(json.dumps({"knowledge_policy": "generic_only"}))
    result = run_agent_c(plan={"goal": "Compare groups", "steps": [{"step_number": 1,
        "description": "statistics", "tools": ["statistical_analysis_mixomics"],
        "output_filename": "pca_scores.csv"}], "visualizations": [{"name": "PCA",
        "chart_type": "pca", "source_step": 1}]}, results_dir=tmp_path,
        metadata_csv=tmp_path / "metadata.csv", use_llm=True, use_literature=True)
    figure = next(item for item in result["figures"] if item["plot_type"] == "pca")
    assert figure["status"] == "rendered"
    assert Path(figure["png"]).with_suffix(".pdf").is_file()
    assert result["report"]["pdf"]
