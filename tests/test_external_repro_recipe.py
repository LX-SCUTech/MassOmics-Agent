import json

import pytest

from agent_c.paper_reproduction import list_repro_recipes, load_repro_recipe
from agent_c.plotting.plot_edit_registry import get_plot_spec


def test_reproduction_recipe_requires_explicit_external_directory(monkeypatch):
    monkeypatch.delenv("MOA_REPRO_RECIPES_DIR", raising=False)

    assert list_repro_recipes() == []
    with pytest.raises(FileNotFoundError, match="MOA_REPRO_RECIPES_DIR"):
        load_repro_recipe("any-paper")


def test_reproduction_recipe_loads_from_external_directory(monkeypatch, tmp_path):
    recipe = {
        "recipe_id": "external-paper",
        "paper": {"doi": "10.example/external", "short_title": "External paper"},
        "workflow_b": [],
        "figures": [],
    }
    (tmp_path / "external-paper.json").write_text(json.dumps(recipe), encoding="utf-8")
    monkeypatch.setenv("MOA_REPRO_RECIPES_DIR", str(tmp_path))

    assert list_repro_recipes()[0]["recipe_id"] == "external-paper"
    assert load_repro_recipe("external-paper")["paper"]["doi"] == "10.example/external"


def test_paper_specific_plot_types_are_not_registered_by_core_agent():
    assert get_plot_spec("constituent_bar") is None
