"""Regression: massomics_tool_map must not rewrite requested tool identity.

Scope (owned file): ``web_frontend/backend/agent_a/massomics_tool_map.py``.

P09 audit found the map silently rewrote non-equivalent platforms
(MS-DIAL→MZmine, SIMCA/MetaboAnalyst/ropls/OPLS→MixOmics) and guessed tools by
substring. These tests pin the corrected contract:

1. requested platforms without an equivalent implementation are rejected
   explicitly (``NonEquivalentToolError``), never silently substituted;
2. valid same-implementation aliases still resolve;
3. unknown names are not guessed by substring, and an explicit unavailable
   tool is rejected instead of being discarded in favour of a description guess;
4. rejection happens at plan level instead of producing a different tool task.

No real analysis tool or MCP server is invoked.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from web_frontend.backend.agent_a import massomics_tool_map as tm  # noqa: E402

REGISTERED = {
    "data_preprocessing_xcms",
    "data_preprocessing_mzmine",
    "data_preprocessing_openms",
    "feature_detection_openms",
    "peak_picking_openms",
    "statistical_analysis_mixomics",
    "feature_filtering_and_missing_value_imputation_knn",
    "molecular_networking_gnps",
    "molecular_networking_fbmn",
    "molecular_networking_ms2lda",
    "kegg_compound_enrichment",
    "deepmass_annotation",
    "convert_raw_to_mzml_ThermoRawFileParser",
    "convert_raw_to_mzml_msconvert",
    "convert_raw_to_mzml_OpenMS_FileConverter",
    "redundant_feature_filtering_camera",
}

PATHS = {"upload": "/data/in", "outputspace": "/data/out"}


def _step(tools, description="analysis step", **extra):
    step = {
        "step_number": 1,
        "description": description,
        "tools": tools,
        **extra,
    }
    return step


# ------------------------------------------------------ misleading aliases


@pytest.mark.parametrize(
    "name",
    [
        "ms-dial",
        "msdial",
        "MS-DIAL",
        "MS DIAL",
        "ms-dial 5.1",
        "ropls",
        "ropls 1.38.0",
        "OPLS",
        "opls-da",
        "simca",
        "SIMCA 14.1",
        "metaboanalyst",
        "MetaboAnalyst",
        "Statistical Analysis (MetaboAnalyst)",
    ],
)
def test_non_equivalent_platforms_are_rejected_not_replaced(name):
    with pytest.raises(tm.NonEquivalentToolError) as raised:
        tm.resolve_web_mcp_tool(name, REGISTERED)
    err = raised.value
    assert err.requested == name
    # The error states the identity is not substituted and points at supported tools.
    assert "not substituted automatically" in str(err)
    assert re.search(r"(data_preprocessing|statistical_analysis)_", str(err))
    if "simca" in name.lower():
        # This repository has no active SIMCA tool registration.
        assert "statistical_analysis_simca" not in str(err)


@pytest.mark.parametrize(
    ("name", "forbidden"),
    [
        ("ms-dial", "data_preprocessing_mzmine"),
        ("msdial", "data_preprocessing_mzmine"),
        ("ropls", "statistical_analysis_mixomics"),
        ("opls", "statistical_analysis_mixomics"),
        ("simca", "statistical_analysis_mixomics"),
        ("metaboanalyst", "statistical_analysis_mixomics"),
        ("opls-da", "statistical_analysis_mixomics"),
    ],
)
def test_rejected_names_never_map_to_previous_wrong_tool(name, forbidden):
    # The alternative hint may mention the target tool, but resolution itself
    # must never yield it, and the name must not be an equivalence-map key.
    with pytest.raises(tm.NonEquivalentToolError):
        tm.resolve_web_mcp_tool(name, REGISTERED)
    assert tm.MASSOMICS_TO_WEB.get(name) is None
    # Static guard mirroring the audit finding: none of these names may appear
    # as keys of the equivalence map in any spelling.
    source = Path(tm.__file__).read_text(encoding="utf-8")
    table = source.split("MASSOMICS_TO_WEB: dict[str, str] = {", 1)[1].split("\n}", 1)[0]
    assert name.lower() not in table.lower()
    # The old wrong target is at most a hint for manual choice, never auto-applied.
    key = re.sub(r"[^a-z0-9]", "", name)
    assert key in tm.NON_EQUIVALENT_TOOLS
    if forbidden in tm.NON_EQUIVALENT_TOOLS[key]:
        assert (
            "not substituted automatically"
            in str(tm.NonEquivalentToolError(name, tm.NON_EQUIVALENT_TOOLS[key]))
        )


def test_rejected_even_when_no_alternatives_registered():
    # Rejection does not depend on what happens to be registered.
    with pytest.raises(tm.NonEquivalentToolError) as raised:
        tm.resolve_web_mcp_tool("SIMCA", set())
    assert raised.value.alternatives  # static guidance hints, never auto-applied


# --------------------------------------------------------- valid mappings


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("xcms", "data_preprocessing_xcms"),
        ("Xcms", "data_preprocessing_xcms"),
        ("xcms_cli", "data_preprocessing_xcms"),
        ("XCMS-CLI", "data_preprocessing_xcms"),
        ("mzmine", "data_preprocessing_mzmine"),
        ("MZmine 3.0", "data_preprocessing_mzmine"),
        ("openms", "data_preprocessing_openms"),
        ("openms fileconverter", "convert_raw_to_mzml_OpenMS_FileConverter"),
        ("mixOmics", "statistical_analysis_mixomics"),
        ("mixomics", "statistical_analysis_mixomics"),
        ("knn", "feature_filtering_and_missing_value_imputation_knn"),
        ("gnps", "molecular_networking_gnps"),
        ("fbmn", "molecular_networking_fbmn"),
        ("ms2lda", "molecular_networking_ms2lda"),
        ("kegg", "kegg_compound_enrichment"),
        ("deepmass", "deepmass_annotation"),
        ("thermorawfileparser", "convert_raw_to_mzml_ThermoRawFileParser"),
        ("msconvert", "convert_raw_to_mzml_msconvert"),
        ("camera", "redundant_feature_filtering_camera"),
    ],
)
def test_equivalent_aliases_still_resolve(name, expected):
    assert tm.resolve_web_mcp_tool(name, REGISTERED) == expected


def test_registered_identity_is_preserved_verbatim():
    # Directly registered tools keep their own identity.
    assert (
        tm.resolve_web_mcp_tool("statistical_analysis_mixomics", REGISTERED)
        == "statistical_analysis_mixomics"
    )
    assert (
        tm.resolve_web_mcp_tool("redundant_feature_filtering_camera", REGISTERED)
        == "redundant_feature_filtering_camera"
    )


def test_equivalent_alias_requires_registered_target():
    assert tm.resolve_web_mcp_tool("mzmine", {"data_preprocessing_xcms"}) is None


# ------------------------------------------------------- no substring guess


def test_unknown_name_is_not_guessed_by_substring():
    # Previously '"mix" in "statistical_analysis_mixomics"' mapped this.
    assert tm.resolve_web_mcp_tool("mix", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("data_preprocessing", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("statistical_analysis", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("unheard_of_platform", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("proteowizard", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("imputation", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("feature_filter", REGISTERED) is None


def test_empty_name_returns_none():
    assert tm.resolve_web_mcp_tool("", REGISTERED) is None
    assert tm.resolve_web_mcp_tool("   ", REGISTERED) is None


# --------------------------------------------------- step / plan level guards


def test_step_with_msdial_is_rejected_not_turned_into_mzmine():
    step = _step(["MS-DIAL"], description="峰检测与对齐", input_filename="raw",
                 output_filename="features")
    with pytest.raises(tm.NonEquivalentToolError):
        tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)


def test_step_with_simca_does_not_silently_use_mixomics():
    step = _step(["SIMCA"], description="OPLS-DA 建模")
    with pytest.raises(tm.NonEquivalentToolError):
        tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)


def test_step_with_ropls_is_rejected():
    step = _step(["ropls"], description="PLS-DA 建模")
    with pytest.raises(tm.NonEquivalentToolError):
        tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)


def test_step_with_metaboanalyst_is_rejected():
    step = _step(["MetaboAnalyst"], description="统计分析")
    with pytest.raises(tm.NonEquivalentToolError):
        tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)


def test_explicit_unknown_tool_not_replaced_by_description_guess():
    # Description mentions XCMS but the step declares MZmine, which is
    # unregistered here: refuse instead of quietly running XCMS.
    step = _step(["mzmine"], description="Process mzML with xcms")
    with pytest.raises(tm.UnsupportedToolError) as raised:
        tm.step_to_executable_task(
            step, paths=PATHS, registered={"data_preprocessing_xcms"})
    assert raised.value.requested == "mzmine"


def test_explicit_unknown_tool_is_rejected_at_plan_level():
    plan = {"steps": [_step(["proteowizard"], description="convert raw files")]}
    with pytest.raises(tm.UnsupportedToolError):
        tm.plan_document_to_tasks(plan, paths=PATHS, registered=REGISTERED)


def test_description_only_mentioning_non_equivalent_platform_is_rejected():
    step = _step([], description="Run MS-DIAL style deconvolution and align features")
    with pytest.raises(tm.NonEquivalentToolError):
        tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)


def test_description_only_equivalent_hint_still_works():
    step = _step([], description="MZmine complete preprocessing pipeline on mzML",
                 input_filename="raw", output_filename="features")
    task = tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)
    assert task is not None
    assert task.startswith("Use data_preprocessing_mzmine to ")


def test_description_matching_prefers_specific_implemented_method():
    step = _step([], description="Use OpenMS FileConverter to convert mzML files to MGF")
    task = tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)
    assert task is not None
    assert task.startswith("Use convert_raw_to_mzml_OpenMS_FileConverter to ")
    assert "convert .raw files" not in task

    step = _step([], description="OpenMS FeatureFinderMetabo feature detection")
    task = tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)
    assert task is not None
    assert task.startswith("Use feature_detection_openms to ")


def test_description_does_not_infer_generic_imputation_method():
    step = _step([], description="Perform imputation on the feature table")
    assert tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED) is None


def test_description_does_not_turn_mzmine_peak_picking_into_full_preprocessing():
    step = _step([], description="MZmine peak picking on mzML")
    assert tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED) is None


def test_multiple_explicit_tools_are_not_silently_reduced_to_one():
    step = _step(["xcms", "mixomics"], description="analysis")
    with pytest.raises(tm.UnsupportedToolError):
        tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)


def test_valid_step_task_text_unchanged_for_mixomics():
    step = _step(["mixOmics"], description="PCA and VIP with vip_threshold=1.5",
                 input_filename="features", output_filename="stats")
    task = tm.step_to_executable_task(step, paths=PATHS, registered=REGISTERED)
    assert task == (
        "Use statistical_analysis_mixomics to perform PCA and differential analysis using "
        "metadata.csv from /data/in/metadata.csv, input_dir=/data/in/features, "
        "output_dir=/data/out/stats, group_column=Group, vip_threshold=1.5"
    )


def test_plan_mapping_fails_instead_of_swapping_tool():
    plan = {
        "goal": "compare groups",
        "steps": [
            _step(["xcms"], description="feature detection"),
            _step(["MS-DIAL"], description="alignment"),
        ],
    }
    with pytest.raises(tm.NonEquivalentToolError):
        tm.plan_document_to_tasks(plan, paths=PATHS, registered=REGISTERED)


def test_plan_mapping_with_supported_tools_is_unchanged():
    plan = {
        "goal": "compare groups",
        "steps": [
            _step(["xcms"], description="feature detection",
                  input_filename="mzml", output_filename="features"),
            _step(["mixOmics"], description="statistics",
                  input_filename="features", output_filename="stats"),
        ],
    }
    tasks = tm.plan_document_to_tasks(plan, paths=PATHS, registered=REGISTERED)
    assert len(tasks) == 2
    assert tasks[0].startswith("Use data_preprocessing_xcms to ")
    assert tasks[1].startswith("Use statistical_analysis_mixomics to ")


def test_error_is_value_error_subclass_for_callers():
    assert issubclass(tm.NonEquivalentToolError, ValueError)
