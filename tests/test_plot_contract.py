"""Synthetic-catalog tests for the retired dual-producer (mixOmics + DL) plot templates.

These three tests pin the *historical* two-producer template/publishing algorithm of
``compile_registered_plot_specs`` / ``adapt_plot_specs`` / ``adapt_massomics_plan``.
The producers ``statistical_analysis_mixomics`` and ``statistical_analysis_dl`` are
retired and intentionally absent from the real catalog, so the failures they used to
report ("tool not in catalog") were catalog-drift failures, not template-algorithm
failures.  A minimal synthetic catalog (local to this module, exposing no public tool)
restores only the catalog lookup and keeps every original assertion unchanged.

Only the catalog entry points imported by the modules under test are patched
(``src.plot_contract.get_catalog_entry`` and ``src.massomics_adapter.get_catalog_entry``,
plus the ``plan.type_repair.find_entry`` fallback used by the adapter).  The real
compiler, adapter and plan-spec adapters always run.  Current standalone tools are
covered by ``test_full_chain_contract``; do not read these tests as support for the
retired tools.
"""

import pytest

from plan.schema import PlanDocument
from src import massomics_adapter, plot_contract
from src.massomics_adapter import adapt_massomics_plan, adapt_plot_specs
from src.plot_contract import compile_registered_plot_specs

STAGE = "statistical_analysis"
MIXOMICS = "statistical_analysis_mixomics"
DL = "statistical_analysis_dl"


def _synthetic_entry(keyword, mcp_tool):
    """Historical catalog shape for one retired producer (no public capability)."""
    return {
        "keyword": keyword,
        "stage": STAGE,
        "module": "03_statistics",
        "submodule": "supervised",
        "entry_kind": "module_method",
        "support_status": "supported",
        "mcp_tools": [mcp_tool],
        "primary_input": {"parameter": "input_dir", "artifact_type": "feature_table_directory"},
        "primary_output": {"parameter": "output_dir", "artifact_type": "statistics_directory"},
        "required_parameters": ["input_dir", "output_dir"],
    }


_SYNTHETIC_CATALOG = {
    (STAGE, MIXOMICS): _synthetic_entry(MIXOMICS, MIXOMICS),
    (STAGE, DL): _synthetic_entry(DL, DL),
}


def _synthetic_get_catalog_entry(stage, keyword):
    try:
        return _SYNTHETIC_CATALOG[(str(stage), str(keyword))]
    except KeyError:
        raise KeyError(f"synthetic catalog has no entry: {stage}/{keyword}") from None


def _patch_synthetic_catalog(monkeypatch):
    monkeypatch.setattr(plot_contract, "get_catalog_entry", _synthetic_get_catalog_entry)
    monkeypatch.setattr(massomics_adapter, "get_catalog_entry", _synthetic_get_catalog_entry)
    # The adapter's fallback path imports find_entry from plan.type_repair.
    import plan.type_repair

    monkeypatch.setattr(
        plan.type_repair, "find_entry",
        lambda stage, keyword: _SYNTHETIC_CATALOG.get((str(stage), str(keyword))),
    )


@pytest.fixture
def synthetic_dual_producer_catalog(monkeypatch):
    _patch_synthetic_catalog(monkeypatch)


def _statistics_plan():
    return {
        "goal": "PCA and random forest",
        "steps": [{
            "step_number": 1,
            "stage": "statistical_analysis",
            "description": "statistics",
            "input_filename": "features",
            "output_filename": "statistics",
            "tools": ["statistical_analysis_mixomics", "statistical_analysis_dl"],
            "mode": "comparison",
            "selected_output_tool": "statistical_analysis_mixomics",
            "tool_parameters": {
                "statistical_analysis_mixomics": {},
                "statistical_analysis_dl": {"model_type": "rf"},
            },
        }],
        "plot_specs": [{
            "plot_id": "rf_importance_bar",
            "chart_type": "bar",
            "source_step": 1,
            "source_artifact": "feature_importance",
            "field_mapping": {"x": "Importance", "y": "Feature"},
            "transforms": ["top_n:20", "sort_desc:Importance"],
            "output_file": "rf_importance_bar.png",
        }],
    }


def test_compiler_replaces_llm_plot_specs_with_registered_templates(synthetic_dual_producer_catalog):
    compiled = compile_registered_plot_specs(_statistics_plan())

    specs = adapt_plot_specs(compiled)
    assert {spec["plot_id"] for spec in specs} == {
        "step_1_mixomics_pca",
        "step_1_dl_feature_importance",
    }
    rf = next(spec for spec in specs if spec["plot_id"].endswith("feature_importance"))
    assert rf["source_artifact"] == "statistics#statistical_analysis_dl"
    assert rf["source_file"] == "statistical_analysis_dl_result.csv"
    assert rf["field_mapping"] == {"x": "feature_id", "y": "importance"}
    assert rf["transforms"] == []
    assert rf["sort_by"] == "importance"
    assert rf["sort_order"] == "desc"
    assert rf["limit"] == 20


def test_compiled_plot_contract_survives_plan_document_serialization(synthetic_dual_producer_catalog):
    payload = compile_registered_plot_specs(_statistics_plan())

    serialized = PlanDocument(**payload).model_dump()
    rf = next(
        spec for spec in serialized["plot_specs"]
        if spec["plot_id"].endswith("feature_importance")
    )
    assert rf["source_file"] == "statistical_analysis_dl_result.csv"
    assert rf["sort_by"] == "importance"
    assert rf["limit"] == 20


def test_compiled_sources_are_published_by_execution_adapter(synthetic_dual_producer_catalog):
    compiled = compile_registered_plot_specs(_statistics_plan())
    registry = {
        name: {
            "params": {
                "input_dir": {}, "output_dir": {}, "metadata_csv": {},
                "model_type": {},
            },
            "required": ["input_dir", "metadata_csv", "output_dir"],
        }
        for name in ("statistical_analysis_mixomics", "statistical_analysis_dl")
    }

    stages = adapt_massomics_plan(
        compiled, data_path="/input", metadata_path="/metadata.csv", registry=registry
    )

    published = {
        name
        for stage in stages
        for name in stage.extra["publish_artifacts"]
    }
    assert {
        spec["source_artifact"] for spec in compiled["plot_specs"]
    } <= published
