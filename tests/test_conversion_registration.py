"""Public conversion pre-step restored by explicit user request."""
import asyncio
import json

import pytest

NAMES = ("convert_raw_to_mzml_msconvert", "convert_raw_to_mzml_ThermoRawFileParser")


def test_conversion_tools_are_public_and_have_real_producers():
    from src.mcp_server.server import mcp, REGISTERED_TOOL_GROUPS
    from src.tool_catalog import get_catalog_entry
    tools = {tool.name: tool for tool in asyncio.run(mcp.list_tools())}
    assert set(NAMES) <= set(tools)
    assert set(REGISTERED_TOOL_GROUPS["data_conversion"]) == set(NAMES)
    for name in NAMES:
        entry = get_catalog_entry("data_conversion", name)
        assert entry["module"] == "00_data_conversion"
        assert entry["primary_output"]["artifact_type"] == "mzml_directory"
        assert set(tools[name].inputSchema["required"]) == {"input_dir", "output_dir"}
        assert tools[name].inputSchema["properties"]["peak_picking"]["default"] is True


def test_thermo_raw_has_conversion_paths_but_mzml_skips_them(monkeypatch):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner
    import src.type_planner as planner
    monkeypatch.setattr(planner, "runtime_available", lambda *a, **k: True)
    graph = TypePlanner(CATALOG_ENTRIES)
    raw = graph.available({"raw_mass_spectrometry_directory", "thermo_raw_directory"})
    assert {"msconvert", "ThermoRawFileParser"} <= raw
    assert "ms_preprocessing_xcms" not in raw
    assert "ms_preprocessing_openms" not in raw
    converted = graph.available({"mzml_directory"})
    assert not {"msconvert", "ThermoRawFileParser"} & converted
    assert {"ms_preprocessing_xcms", "ms_preprocessing_mzmine", "ms_preprocessing_openms"} <= converted
    assert "ThermoRawFileParser" not in graph.available({"raw_mass_spectrometry_directory"})


def test_conversion_is_separate_from_single_preprocessing_choice():
    from plan.schema import PlanStep
    from plan.validate_tools import compile_semantic_plan, _module_selection_errors
    steps = [
        {"step_number": 1, "stage": "data_conversion", "description": "convert",
         "tools": [NAMES[0]], "input_filename": "raw", "output_filename": "converted",
         "tool_parameters": {NAMES[0]: {"input_dir": "raw", "output_dir": "converted", "peak_picking": False}}},
        {"step_number": 2, "stage": "feature_detection", "description": "preprocess",
         "tools": ["ms_preprocessing_openms"], "input_filename": "converted", "output_filename": "features"},
    ]
    compiled = compile_semantic_plan({"goal": "convert then preprocess", "steps": steps})
    assert compiled["steps"][0]["module"] == "00_data_conversion"
    assert compiled["steps"][1]["module"] == "01_ms_preprocessing"
    assert not _module_selection_errors(compiled)
    assert PlanStep.model_validate(compiled["steps"][0]).module == "00_data_conversion"


@pytest.mark.parametrize("name", NAMES)
def test_public_conversion_forwards_profile_choice_and_failure(name, monkeypatch, tmp_path):
    from src.mcp_server.server import mcp
    from src.mcp_server.registrations import compatibility
    seen = []
    def producer(*args, **kwargs):
        seen.append((args, kwargs))
        raise RuntimeError("conversion incomplete")
    monkeypatch.setattr(compatibility, name + "_impl", producer)
    with pytest.raises(RuntimeError, match="conversion incomplete"):
        asyncio.run(mcp._tool_manager._tools[name].fn(input_dir="RAW", output_dir=str(tmp_path), peak_picking=False))
    assert len(seen) == 1
    assert seen[0][1]["peak_picking"] is False
