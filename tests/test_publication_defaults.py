"""The ordinary C path supplies publication defaults without LLM-supplied flags."""

from copy import deepcopy


def test_empty_hints_get_new_styles_and_input_is_not_mutated():
    from agent_c.publication_defaults import publication_plan

    plan = {
        "required_visualization": [
            {"plot_type": kind, "figure_id": kind}
            for kind in ["pca", "plsda", "annotated_heatmap", "annotated_network", "chemical_class_bar"]
        ]
    }
    baseline = deepcopy(plan)
    result = publication_plan(plan)
    configs = {f["plot_type"]: f["plot_config_hint"] for f in result["required_visualization"]}
    assert configs["pca"]["publication_style"] is True
    assert configs["pca"]["score_region"]["padding_points"] == 5
    assert configs["plsda"]["score_aspect"] == 1.5
    assert configs["pca"]["sample_label_mode"] == "auto"
    assert configs["annotated_heatmap"]["annotation_scope"] == "all_selected"
    assert configs["annotated_heatmap"]["row_label"] == "feature_id"
    assert configs["annotated_heatmap"]["page_size"] == 35
    assert configs["annotated_network"]["publication_style"] is True
    assert configs["annotated_network"]["classification_level"] == configs["chemical_class_bar"]["classification_level"]
    assert plan == baseline


def test_explicit_scientific_and_style_choices_win_and_normalization_is_idempotent():
    from agent_c.publication_defaults import publication_plan

    plan = {
        "required_visualization": [
            {
                "figure_id": "P",
                "plot_type": "pca",
                "plot_config_hint": {
                    "publication_style": False,
                    "score_region": {"global": "none"},
                    "font_size": {"axis": 13},
                    "palette": {"A": "#123456"},
                },
            },
            {
                "figure_id": "H",
                "plot_type": "annotated_heatmap",
                "plot_config_hint": {
                    "annotation_scope": "annotated_only",
                    "selection": "joint",
                    "row_label": "annotated",
                    "page_size": 12,
                },
            },
            {"figure_id": "V", "plot_type": "volcano", "plot_config_hint": {"thresholds": {"p": 0.01}}},
        ]
    }
    result = publication_plan(plan)
    p, h, v = result["required_visualization"]
    assert p["plot_config_hint"]["publication_style"] is False
    assert p["plot_config_hint"]["score_region"]["global"] == "none"
    assert p["plot_config_hint"]["font_size"]["axis"] == 13
    assert p["plot_config_hint"]["palette"] == {"A": "#123456"}
    assert h["plot_config_hint"]["selection"] == "joint"
    assert h["plot_config_hint"]["annotation_scope"] == "annotated_only"
    assert h["plot_config_hint"]["page_size"] == 12
    assert v == plan["required_visualization"][2]
    assert publication_plan(result) == result


def test_continuous_color_keeps_its_existing_renderer():
    from agent_c.publication_defaults import publication_config

    config = publication_config("pca", {"color_type": "quantitative", "color_by": "Age"})
    assert config["publication_style"] is False
    assert config["color_by"] == "Age"


def test_explicit_score_label_boolean_overrides_only_automatic_default():
    from agent_c.publication_defaults import publication_config
    from agent_c.plotting.plot_theme import normalize_plot_config

    for flag, mode in ((True, "all"), (False, "none")):
        config = normalize_plot_config(publication_config("pca", {"show_sample_labels": flag}), plot_type="pca")
        assert config["show_sample_labels"] is flag
        assert config["sample_label_mode"] == mode
    config = publication_config("oplsda", {"show_sample_labels": True, "sample_label_mode": "group_summary"})
    assert config["sample_label_mode"] == "group_summary"


def test_cli_prints_publication_paths_and_export_failure_is_not_success(monkeypatch, capsys, tmp_path):
    import agent_a

    publication = {
        "status": "ok",
        "index": str(tmp_path / "index.html"),
        "pdf": str(tmp_path / "Scientific_figures.pdf"),
        "zip": str(tmp_path / "publication_figures.zip"),
    }
    report = {"status": "ok", "n_rendered": 1, "n_incomplete": 0, "publication": publication}
    monkeypatch.setattr(agent_a, "run_agent_c", lambda **kwargs: report)
    outcome = {"status": "completed", "exit_code": 0, "run_dir": str(tmp_path)}
    agent_a._finish_reporting(outcome, "plan.json", "metadata.csv")
    output = capsys.readouterr().out
    assert "index.html" in output and "Scientific_figures.pdf" in output and "publication_figures.zip" in output
    publication.update(status="failed", error="zip write failed")
    agent_a._finish_reporting(outcome, "plan.json", "metadata.csv")
    assert outcome["exit_code"] == 3
    assert "zip write failed" in capsys.readouterr().out
