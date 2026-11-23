"""Exercise the main.py dispatcher with fixed A/B, but real C rendering/export."""

import json
import shutil
from pathlib import Path
from types import SimpleNamespace


def test_main_dispatches_real_c_and_exports_default_publication(tmp_path, monkeypatch, capsys):
    import agent_a
    import main
    from agent_c import report_insights
    from agent_c.plotting import literature_plot_knowledge
    from plan import inspect_data

    source = tmp_path / "fixed_b"
    source.mkdir()
    (source / "pca_scores.csv").write_text("Sample,PC1,PC2\na1,-2,0\na2,-1,1\na3,-1,-1\nb1,1,0\nb2,2,1\nb3,2,-1\n")
    (source / "pca_explained_variance.csv").write_text("component,explained_variance\nPC1,0.5\nPC2,0.3\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text(
        "Sample,Group,SampleType\na1,A,sample\na2,A,sample\na3,A,sample\nb1,B,sample\nb2,B,sample\nb3,B,sample\n"
    )

    class FixedPlan:
        def __init__(self, **payload):
            self.payload = payload
            self.execution_strategy = ""
            self.exploration_phase = ""
            self.replanning_budget = 0
            self.group_design_policy = ""
            self.plan_version = 1
            self.replan_records = []
            self.steps = []

        def to_json(self):
            return json.dumps(self.payload)

    document = FixedPlan(objective="PCA", required_visualization=[{"figure_id": "PCA", "plot_type": "pca"}])
    monkeypatch.setattr(
        agent_a,
        "KnowledgeBase",
        lambda *a, **k: SimpleNamespace(
            rag_status=lambda: {"status": "unavailable", "message": "test fixed plan"}, available_skills=lambda: []
        ),
    )
    monkeypatch.setattr(agent_a, "Memory", lambda **kwargs: SimpleNamespace(records=[], isolated=kwargs.get("isolated", False), record_session=lambda **k: None))
    monkeypatch.setattr(agent_a, "Planner", lambda *a, **k: SimpleNamespace(reground=lambda doc, *a: doc))
    monkeypatch.setattr(agent_a, "review_loop", lambda planner, doc: (doc, []))
    monkeypatch.setattr(agent_a.validate_tools, "plan_with_tool_check", lambda *a, **k: (document, []))
    for name in ["compile_semantic_plan", "to_mcp_plan", "compile_registered_plot_specs", "enrich_plan_contracts"]:
        monkeypatch.setattr(agent_a.validate_tools, name, lambda payload: payload)
    for name in ["validate_plan", "validate_mcp_plan"]:
        monkeypatch.setattr(agent_a.validate_tools, name, lambda *a, **k: [])
    monkeypatch.setattr(inspect_data, "detect", lambda *a: ([], {}))
    monkeypatch.setattr(inspect_data, "recommend", lambda *a: [])
    monkeypatch.setattr(inspect_data, "render", lambda *a: "fixed B boundary")
    monkeypatch.setattr(report_insights, "should_enable_insights", lambda **k: False)
    monkeypatch.setattr(
        literature_plot_knowledge,
        "supplement_plot_literature_rag",
        lambda **k: {"text": "", "mode": "test_offline", "sources": [], "error": None},
    )
    monkeypatch.setattr(agent_a.cfg, "MOA_OUTPUTSPACE", str(tmp_path / "runs"))
    monkeypatch.delenv("MOA_PLANS_DIR", raising=False)

    def save_plan(doc, directory):
        path = Path(directory) / "plan.json"
        path.write_text(doc.to_json())
        return str(path)

    monkeypatch.setattr(agent_a, "save_plan", save_plan)
    called = []

    class FixedB:
        def __init__(self, *a, **kwargs):
            self.run_dir = Path(kwargs["run_output_dir"])

        def run(self):
            called.append(self.run_dir)
            for file in source.iterdir():
                shutil.copy2(file, self.run_dir / file.name)
            (self.run_dir / "run_summary.json").write_text('{"execution_status":"completed"}')
            return {"status": "completed", "exit_code": 0, "run_dir": str(self.run_dir)}

    monkeypatch.setattr(agent_a, "ActAgent", FixedB)
    answers = iter([str(source), str(metadata), "fixed synthetic data", "PCA figure", ""])
    monkeypatch.setattr("builtins.input", lambda *a: next(answers))
    assert main.main() == 0
    assert len(called) == 1
    output = called[0] / "agent_c_output"
    report = json.loads((output / "agent_c_manifest.json").read_text())
    assert report["publication"]["status"] == "ok"
    assert report["publication"]["composite"]["status"] in {"not_applicable", "skipped"}
    for field in ("index", "pdf", "zip"):
        assert Path(report["publication"][field]).is_file()
    figure = next(f for f in report["figures"] if f["plot_type"] == "pca")
    config = json.loads(Path(figure["png"]).with_suffix(".plot_config.json").read_text())
    assert config["publication_style"] is True and config["score_region"]["padding_points"] == 5
    text = capsys.readouterr().out
    assert "Scientific_figures.pdf" in text and "publication_figures.zip" in text
