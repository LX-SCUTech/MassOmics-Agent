import json

import pytest
from PIL import Image

from agent_c.plan_adapter import normalize_massomics_plan
from agent_c.plotting.plot_theme import normalize_plot_config
from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec


def test_massomics_plot_specs_are_preferred_and_preserved():
    plan = normalize_massomics_plan({
        "goal": "compare groups",
        "steps": [],
        "visualizations": [{"name": "legacy", "chart_type": "bar"}],
        "plot_specs": [{
            "plot_id": "volcano-main",
            "chart_type": "volcano",
            "source_step": 4,
            "source_artifact": "differential_table",
            "field_mapping": {"x": "log2FC", "y": "padj"},
            "transforms": ["y=-log10(y)"],
            "thresholds": {"padj": 0.05},
            "statistical_method": "Welch t-test with BH-FDR",
            "output_file": "volcano-main.png",
            "evidence_refs": [{"source_id": "paper-1"}],
        }],
    })

    assert len(plan["required_visualization"]) == 1
    figure = plan["required_visualization"][0]
    assert figure["figure_id"] == "volcano-main"
    assert figure["plot_type"] == "volcano"
    assert figure["source_step"] == 4
    assert figure["source_files"] == ["differential_table"]
    assert figure["plot_config_hint"]["field_mapping"] == {"x": "log2FC", "y": "padj"}
    assert figure["plot_config_hint"]["evidence_refs"] == [{"source_id": "paper-1"}]


def test_registered_rf_plot_spec_maps_to_agent_c_renderer(tmp_path):
    result_csv = tmp_path / "statistical_analysis_dl_result.csv"
    result_csv.write_text(
        "feature_id,importance\nF1,0.1\nF2,0.9\nF3,0.5\n",
        encoding="utf-8",
    )
    plan = normalize_massomics_plan({
        "goal": "random forest",
        "steps": [],
        "plot_specs": [{
            "plot_id": "step_1_dl_feature_importance",
            "chart_type": "bar",
            "source_step": 1,
            "source_artifact": "statistics#DeepLearning-based",
            "source_file": result_csv.name,
            "field_mapping": {"x": "feature_id", "y": "importance"},
            "sort_by": "importance",
            "sort_order": "desc",
            "limit": 2,
            "output_file": "rf.png",
        }],
    })

    figure = plan["required_visualization"][0]
    assert figure["plot_type"] == "rf_importance"
    assert figure["source_files"] == [result_csv.name]
    assert figure["plot_config_hint"]["marks"] == {"top_n": 2}

    config = normalize_plot_config(
        figure["plot_config_hint"], plot_type="rf_importance", color_keys=[]
    )
    spec = build_vegalite_spec(
        plot_type="rf_importance",
        data_dir=tmp_path,
        metadata_csv=None,
        plot_config=config,
    )
    assert len(spec["data"]["values"]) == 2
    assert spec["data"]["values"][0]["feature"] == "F2"


@pytest.mark.parametrize("upstream", ["completed", "failed", "aborted"])
def test_rf_plot_spec_reaches_real_runner_and_preserves_evidence(tmp_path, monkeypatch, upstream):
    from agent_c import runner
    from agent_c.plotting import literature_plot_knowledge
    from agent_c.plotting import semantic_plot_renderer

    result_dir = tmp_path / "results"
    result_dir.mkdir()
    (result_dir / "run_summary.json").write_text(json.dumps({"execution_status": upstream}))
    (result_dir / "statistical_analysis_dl_result.csv").write_text(
        "feature_id,importance\nF1,0.1\nF2,0.9\nF3,0.5\n", encoding="utf-8"
    )
    # This test explicitly exercises the expert literature branch. A missing
    # task record now correctly disables application styles under generic-only.
    (result_dir / "knowledge_policy.json").write_text(json.dumps({
        "analysis_context": "expert", "knowledge_policy": "legacy",
        "curated_chroma_path": "", "source_review_manifest": "",
        "enabled_method_packages": [], "method_packages": [],
    }))
    evidence = {"text": "Label the axes.", "mode": "curated", "sources": [{"source_id": "figure-paper"}], "error": None}
    queries = []

    def retrieve(**kwargs):
        queries.append(kwargs)
        return evidence

    monkeypatch.setattr(literature_plot_knowledge, "supplement_plot_literature_rag", retrieve)
    monkeypatch.setattr(semantic_plot_renderer, "is_vl_convert_available", lambda: False)
    manifest = runner.run_agent_c(
        plan={"goal": "RF ranking", "steps": [], "plot_specs": [{
            "plot_id": "rf-ranking", "chart_type": "bar", "source_step": 1,
            "source_artifact": "statistics#DeepLearning-based",
            "source_file": "statistical_analysis_dl_result.csv",
            "field_mapping": {"x": "feature_id", "y": "importance"},
            "sort_by": "importance", "sort_order": "desc", "limit": 2,
            "output_file": "rf.png", "evidence_refs": [{"source_id": "plan-paper"}],
        }]},
        results_dir=result_dir, project_root=tmp_path, use_literature=True, use_llm=False,
    )
    assert queries[0]["plot_type"] == "rf_importance"
    assert queries[0]["knowledge_context"]["analysis_context"] == "expert"
    assert queries[0]["knowledge_context"]["knowledge_policy"] == "legacy"
    assert manifest["n_rendered"] == 1
    assert manifest["upstream_execution"] == upstream
    if upstream in {"failed", "aborted"}:
        assert manifest["status"] == "failed"
        report = (result_dir / "agent_c_output/final_report.md").read_text()
        assert f"Upstream execution: {upstream}" in report
    figure = manifest["figures"][0]
    assert figure["figure_id"] == "rf-ranking"
    assert figure["literature_evidence"] == evidence
    assert figure["png"].endswith("/rf.png")
    with Image.open(figure["png"]) as image:
        image.verify()
    config_path = result_dir / "agent_c_output" / "figures" / "rf.plot_config.json"
    config = json.loads(config_path.read_text())
    assert config["field_mapping"] == {"x": "feature_id", "y": "importance"}
    assert config["evidence_refs"] == [{"source_id": "plan-paper"}]


@pytest.mark.parametrize("filename", ["../escape.png", "/tmp/escape.png", "nested/escape.png", "..\\escape.png"])
def test_plot_spec_rejects_output_outside_figure_directory(filename):
    with pytest.raises(ValueError, match="output_file"):
        normalize_massomics_plan({"goal": "test", "steps": [], "plot_specs": [{
            "plot_id": "test", "chart_type": "bar", "output_file": filename,
        }]})


def test_plot_specs_reject_duplicate_output_files():
    with pytest.raises(ValueError, match="duplicate output_file"):
        normalize_massomics_plan({"goal": "test", "steps": [], "plot_specs": [
            {"plot_id": "first", "chart_type": "bar", "output_file": "same.png"},
            {"plot_id": "second", "chart_type": "bar", "output_file": "same.png"},
        ]})


def test_rf_renderer_rejects_escaping_source_file(tmp_path):
    with pytest.raises(ValueError, match="source_file"):
        build_vegalite_spec(plot_type="rf_importance", data_dir=tmp_path, metadata_csv=None,
                            plot_config={"source_file": "../data.csv"})


def test_generic_only_task_record_disables_application_plot_styles(tmp_path, monkeypatch):
    from agent_c import runner
    from agent_c.plotting import literature_plot_knowledge, semantic_plot_renderer

    (tmp_path / "statistical_analysis_dl_result.csv").write_text(
        "feature_id,importance\nF1,0.1\nF2,0.9\n", encoding="utf-8"
    )
    (tmp_path / "knowledge_policy.json").write_text(json.dumps({
        "analysis_context": "expert", "knowledge_policy": "generic_only",
        "curated_chroma_path": "", "source_review_manifest": "",
        "enabled_method_packages": [], "method_packages": [],
    }), encoding="utf-8")
    monkeypatch.setattr(
        literature_plot_knowledge, "supplement_plot_literature_rag",
        lambda **kwargs: pytest.fail("missing context must not load application styles"),
    )
    monkeypatch.setattr(semantic_plot_renderer, "is_vl_convert_available", lambda: False)
    manifest = runner.run_agent_c(
        plan={"goal": "RF ranking", "steps": [], "plot_specs": [{
            "plot_id": "rf-ranking", "chart_type": "bar", "source_step": 1,
            "source_artifact": "statistics#DeepLearning-based",
            "source_file": "statistical_analysis_dl_result.csv",
            "field_mapping": {"x": "feature_id", "y": "importance"},
            "output_file": "rf.png",
        }]},
        results_dir=tmp_path, use_literature=True, use_llm=False,
    )
    assert manifest["n_rendered"] == 1
    assert manifest["figures"][0]["literature_evidence"]["mode"] == "disabled"
    with Image.open(manifest["figures"][0]["png"]) as image:
        image.verify()
