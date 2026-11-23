"""The CLI must preserve C's source-proven inapplicability and real failures."""
import hashlib

import pytest


def report_with_one_axis(tmp_path):
    source = tmp_path / "plsda_scores.csv"
    source.write_text("Sample,comp1\ns1,1\ns2,2\n")
    figure = {"figure_id": "PLS", "plot_type": "plsda", "status": "not_applicable",
              "data_dir": str(tmp_path), "missing_reason": "Only one real score axis.",
              "semantic_audit": {"n_score_components": 1, "available_score_axes": ["comp1"],
                                 "score_source": str(source),
                                 "score_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest()}}
    return {"status": "ok", "n_rendered": 1, "n_incomplete": 0, "n_not_applicable": 1,
            "figures": [figure], "incomplete_figures": [], "publication": {"status": "ok"}}


def finish(monkeypatch, tmp_path, report):
    import agent_a

    monkeypatch.setattr(agent_a, "run_agent_c", lambda **kwargs: report)
    outcome = {"status": "completed", "exit_code": 0, "run_dir": str(tmp_path)}
    agent_a._finish_reporting(outcome, str(tmp_path / "plan.json"), "")
    return outcome


def test_cli_accepts_source_verified_inapplicability_without_claiming_a_generated_plot(tmp_path, monkeypatch, capsys):
    report = report_with_one_axis(tmp_path)
    outcome = finish(monkeypatch, tmp_path, report)
    assert outcome["status"] == "completed"
    assert outcome["exit_code"] == 0
    assert outcome["agent_c"]["n_rendered"] == 1
    assert outcome["agent_c"]["n_not_applicable"] == 1
    output = capsys.readouterr().out
    assert "渲染诊断" not in output
    assert "不适用" in output


@pytest.mark.parametrize("defect", ["two_axes", "missing_source", "unsupported_kind", "render_failed",
                                    "report_partial", "publication_partial"])
def test_cli_does_not_use_inapplicability_to_hide_real_failures(tmp_path, monkeypatch, defect):
    report = report_with_one_axis(tmp_path)
    figure = report["figures"][0]
    source = tmp_path / "plsda_scores.csv"
    if defect == "two_axes":
        source.write_text("Sample,comp1,comp2\ns1,1,2\n")
        figure["semantic_audit"]["score_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    elif defect == "missing_source":
        figure["semantic_audit"]["score_source"] = str(tmp_path / "missing.csv")
    elif defect == "unsupported_kind":
        figure["plot_type"] = "heatmap_vip"
    elif defect == "render_failed":
        figure["status"] = "render_failed"
    elif defect == "report_partial":
        report["status"] = "partial"
    elif defect == "publication_partial":
        report["publication"]["status"] = "partial"
    outcome = finish(monkeypatch, tmp_path, report)
    assert outcome["status"] == "report_failed"
    assert outcome["exit_code"] == 3
