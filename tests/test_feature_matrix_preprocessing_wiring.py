"""Registry → A validation → B handoff → real statistical consumer boundary."""
import asyncio
from copy import deepcopy
import json

import numpy as np
import pandas as pd
import pytest

from agent_b.artifact_bridge import prepare_tool_args
from agent_b.preflight import prepare_execution_plan
from plan.planner import Planner
from plan.validate_tools import to_mcp_plan, validate_plan, validate_mcp_plan
from src.tool_catalog import CATALOG_ENTRIES
from src.artifact_manifest import ArtifactManifest
from src.table_contracts import matrix_numeric_facts, normalize_feature_table, read_table
from src.tool_registry import get_tool_registry
from src.type_planner import TypePlanner


TOOL = "preprocess_feature_matrix"
PARAMETERS = dict(intensity_scale="linear", missing_value_policy="zero_as_missing",
                  missing_value_basis="assumption: finite zeros treated as computational missing, not detected evidence",
                  min_presence=.8, presence_scope="any_group", presence_basis="declared",
                  imputation_method="min_fraction", min_fraction=.2,
                  imputation_reference_scope="biological_only", no_positive_policy="error",
                  normalization_method="total_area")


def source(tmp_path):
    rng = np.random.default_rng(987)
    samples = [f"S{i:02}" for i in range(18)] + ["QC1", "QC2"]
    values = rng.lognormal(5, .6, (12, len(samples)))
    values[:4, 9:18] *= 2.8
    values[0, 0] = 0
    values[1, 10] = np.nan
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, "rt_med", np.arange(12) + 30.)
    frame.insert(0, "mz", np.arange(12) + 100.)
    frame.insert(0, "feature_id", [f"F{i:03}" for i in range(12)])
    path = tmp_path / "source.csv"
    frame.to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": samples, "Group": ["A"] * 9 + ["B"] * 9 + ["QC"] * 2,
                  "SampleType": ["sample"] * 18 + ["qc"] * 2}).to_csv(metadata, index=False)
    return path, metadata, frame, samples


def chain(path, output):
    return {"goal": "Explicit evidence-bound conditional preprocessing and OPLS", "steps": [
        {"step_number": 1, "stage": "missing_value_imputation", "tools": [TOOL],
         "description": "Declared conditional interpretation; not original detection",
         "input_filename": str(path), "output_filename": str(output),
         "tool_parameters": {TOOL: deepcopy(PARAMETERS)}},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["statistical_analysis_simca"],
         "description": "Read processed linear output once", "input_filename": str(output),
         "output_filename": "statistics", "tool_parameters": {"statistical_analysis_simca": {
             "model_type": "oplsda", "ortho_components": 1, "transform_method": "log10",
             "scale_method": "pareto", "test_method": "mannwhitney_u", "use_fdr": True,
             "vip_strict": True, "use_fc_threshold": False, "n_permutations": 0,
             "pca_sample_scope": "sample_qc", "ncomp_pca": 3}}}]}


def test_registry_type_graph_defaults_and_source_bound_planner(tmp_path):
    path, meta, _, _ = source(tmp_path)
    registry = get_tool_registry()
    assert registry[TOOL]["category"] == "missing_value_imputation"
    assert registry[TOOL]["defaults"]["min_presence"] is None
    assert registry[TOOL]["defaults"]["imputation_method"] == "none"
    assert registry[TOOL]["defaults"]["normalization_method"] == "none"
    assert registry["feature_filtering_and_missing_value_imputation_knn"]["defaults"]["min_intensity"] == 1000.
    assert registry["normalize_quantitative_matrix"]["defaults"]["method"] == "internal_standard_ratio"
    assert registry["statistical_analysis_simca"]["defaults"]["transform_method"] == "log2p1"
    graph = TypePlanner(CATALOG_ENTRIES)
    assert "Explicit matrix preprocessing" in graph.available({"feature_table_directory"})
    assert "Explicit matrix preprocessing" not in graph.available({"quantitative_matrix"})
    assert "SIMCA" in graph.available({"preprocessed_feature_table_directory"})
    planner = object.__new__(Planner)
    planner._data_profile = {"kinds": ["table_peak"], "biological_groups": ["A", "B"]}
    facts = planner._tool_capability_facts(TOOL, PARAMETERS)
    assert not facts["issues"]
    assert "min_fraction" in facts["conditional_capability"]["imputation_methods"]
    assert "preprocess_feature_matrix" in planner._tool_catalog_ctx()
    from src.executor import _assemble_parameters
    bound = _assemble_parameters(TOOL, {"input_dir": str(path), **PARAMETERS}, registry, str(meta))
    assert bound["metadata_csv"] == str(meta)


def test_planner_receives_distinct_presence_fill_and_missing_reference_semantics():
    planner = object.__new__(Planner)
    planner._data_profile = {}
    facts = planner._tool_capability_facts(TOOL, PARAMETERS)["conditional_capability"]
    semantics = facts["parameter_semantics"]
    assert "positive minimum multiplier" in semantics["min_fraction"]
    assert "presence fraction" in semantics["min_presence"]
    assert "disabled" in semantics["min_presence"]
    assert "later KNN" in semantics["normalization_method=total_area"]
    assert "finite before normalization" in semantics["normalization_method=total_area"]
    assert facts["no_positive_policies"] == {
        "error": "Default: fail when a retained feature has no positive prefill reference",
        "exclude": "Only when explicitly selected by A: exclude and audit those feature IDs",
    }


def test_a_rejects_normalization_before_deferred_knn_without_finite_input(tmp_path):
    from src.tool_capabilities import feature_matrix_chain_issues

    path, meta, _, _ = source(tmp_path)
    knn = "feature_filtering_and_missing_value_imputation_knn"
    plan = chain(path, tmp_path / "processed")
    step = plan["steps"][0]
    step.update(tools=[TOOL, knn], mode="sequential", selected_output_tool=knn)
    step["tool_parameters"] = {TOOL: {"intensity_scale": "linear",
        "normalization_method": "total_area", "imputation_method": "none"},
        knn: {"impute_missing": True}}
    profile = {"biological_groups": ["A", "B"],
        "matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    before = deepcopy(plan)
    assert any("precedes KNN" in issue.get("note", "")
               for issue in validate_plan(plan, profile))
    assert any("precedes KNN" in issue.get("note", "")
               for issue in validate_mcp_plan(to_mcp_plan(plan), profile))
    assert plan == before
    # Unmaterialized peak-extraction output is not evidence of a finite matrix.
    step["input_filename"] = "not_materialized_mzmine_output"
    assert feature_matrix_chain_issues([step], {})
    step["tools"] = [knn, TOOL]
    assert not feature_matrix_chain_issues([step], {})
    step["tools"] = [TOOL, knn]
    step["tool_parameters"][TOOL]["imputation_method"] = "min_fraction"
    assert not feature_matrix_chain_issues([step], {})
    # A genuinely finite inspected source may be normalized before optional KNN.
    frame = pd.read_csv(path).fillna(1.)
    frame.to_csv(path, index=False)
    step["input_filename"] = str(path)
    step["tool_parameters"][TOOL]["imputation_method"] = "none"
    profile["matrix_numeric_facts"] = matrix_numeric_facts(path, metadata_path=meta)
    assert not feature_matrix_chain_issues([step], profile)


@pytest.mark.parametrize("name", [TOOL, "Explicit matrix preprocessing", "Feature matrix preprocessing", "min-fraction/TIC"])
def test_compiled_planstep_uses_new_basis_domain_and_keeps_knn_domain(name):
    from plan.schema import PlanStep
    from plan.param_domains import check_param

    parsed = PlanStep.model_validate({"step_number": 1, "stage": "missing_value_imputation",
        "description": "independent declared computational presence", "tools": [name],
        "input_filename": "source.csv", "output_filename": "processed",
        "tool_parameters": {name: deepcopy(PARAMETERS)}})
    assert parsed.tool_parameters[name]["presence_basis"] == "declared"
    assert check_param("feature_filtering_and_missing_value_imputation_knn", "presence_basis", "declared")
    assert check_param(name, "presence_basis", "legacy_finite")


def test_semantic_mcp_and_b_preflight_preserve_valid_chain_and_reject_invalid_policy(tmp_path):
    path, meta, _, _ = source(tmp_path)
    output = tmp_path / "processed"
    plan = chain(path, output)
    profile = {"stage": "table", "kinds": ["table_peak"], "biological_groups": ["A", "B"],
               "matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    before = deepcopy(plan)
    assert not [i for i in validate_plan(plan, profile) if i.get("status") == "error"]
    mcp = to_mcp_plan(plan)
    assert mcp["steps"][0]["tools"] == [TOOL]
    assert not [i for i in validate_mcp_plan(mcp, profile) if i.get("status") == "error"]
    execution, changes = prepare_execution_plan(mcp, data_path=str(path), metadata_path=str(meta), data_profile=profile)
    assert execution["steps"][0]["tool_parameters"][TOOL] == PARAMETERS
    assert any(change["type"] == "defer_boundary_check" for change in changes)
    assert plan == before
    invalid = deepcopy(plan)
    invalid["steps"][0]["tool_parameters"][TOOL]["missing_value_basis"] = None
    assert any(i.get("type") == "data_precondition" for i in validate_plan(invalid, profile))
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan(invalid, data_path=str(path), metadata_path=str(meta), data_profile=profile)
    impossible = deepcopy(plan)
    impossible["steps"][0]["tool_parameters"][TOOL]["missing_value_policy"] = "preserve_zero"
    assert any("positivity" in i.get("note", "") for i in validate_mcp_plan(impossible, profile))
    with pytest.raises(ValueError, match="positivity"):
        prepare_execution_plan(impossible, data_path=str(path), metadata_path=str(meta), data_profile=profile)


def processed_handoff(tmp_path):
    from src.mcp_server.server import preprocess_feature_matrix_tool
    path, meta, original, samples = source(tmp_path)
    out = tmp_path / "processed"
    args = prepare_tool_args(TOOL, {"input_dir": str(path), "output_dir": str(out),
                             "metadata_csv": str(meta), **PARAMETERS}, run_output_dir=str(tmp_path / "run"))
    structured = json.loads(asyncio.run(preprocess_feature_matrix_tool(**args)))
    assert structured["success"] and not structured["errors"]
    manifest = ArtifactManifest()
    manifest.publish(["processed"], producer_stage="missing_value_imputation", tool_name=TOOL,
                     output_dir=str(out), structured=structured)
    assert manifest.to_dict()["artifacts"][0]["primary_artifact"] == str(out / "feature_table.csv")
    assert manifest.resolve("artifact://processed", "input_feature_table") == str(out / "feature_table.csv")
    actual = manifest.resolve_parameters({"input_dir": "artifact://processed"})
    actual.update(metadata_csv=str(meta), input_type="feature_table")
    stats = prepare_tool_args("statistical_analysis_simca", actual, run_output_dir=str(tmp_path / "run"))
    frame, _ = normalize_feature_table(read_table(stats["input_dir"] + "/feature_table.csv"))
    processed = pd.read_csv(out / "feature_table.csv")
    pd.testing.assert_frame_equal(frame, processed, check_dtype=False)
    np.testing.assert_allclose(frame[samples].sum(), 1., atol=1e-12)
    assert list(frame.feature_id) == list(original.feature_id)
    np.testing.assert_array_equal(frame[["mz", "rt_med"]], original[["mz", "rt_med"]])
    audit = json.loads((out / "method_audit.json").read_text())
    for key, value in PARAMETERS.items():
        assert audit["effective_parameters"][key] == value
    return stats, frame, samples, meta


def test_mcp_manifest_bridge_reads_actual_processed_output(tmp_path):
    processed_handoff(tmp_path)


def test_unknown_detected_is_rejected_in_a_b_without_changing_legacy_basis(tmp_path):
    from src.tool_capabilities import capability_contract

    path, meta, _, _ = source(tmp_path)
    plan = chain(path, tmp_path / "processed")
    plan["steps"][0]["tool_parameters"][TOOL]["presence_basis"] = "detected"
    profile = {"kinds": ["table_peak"], "biological_groups": ["A", "B"],
               "matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    assert any("known biological measurement states" in i.get("note", "")
               for i in validate_plan(plan, profile))
    assert any("known biological measurement states" in i.get("note", "")
               for i in validate_mcp_plan(plan, profile))
    with pytest.raises(ValueError, match="known biological measurement states"):
        prepare_execution_plan(plan, data_path=str(path), metadata_path=str(meta), data_profile=profile)
    legacy = capability_contract("feature_filtering_and_missing_value_imputation_knn")
    assert legacy["presence_basis"] == ["legacy_finite", "detected", "detected_or_gapfilled"]


def test_existing_method_requirements_bind_new_entry_without_inventing_unknown_or_protocol_defaults():
    from plan.planner_extension import inject_skill_parameters

    def requirement(value, source_id="main-paper", kind="literature_example", relation="direct_method"):
        return {"value": value, "requirement": "required", "evidence_kind": kind,
                "method_relation": relation, "source_id": source_id, "source_locator": "methods"}

    declarations = {TOOL: {
        "min_presence": requirement(.8), "imputation_method": requirement("min_fraction"),
        "min_fraction": requirement(.2), "normalization_method": requirement("total_area"),
        "imputation_reference_scope": requirement("not_reported", kind="not_reported"),
        "qc_rsd_max": requirement(.3, "later-protocol", "protocol_start", "related_method"),
        "author_peak_identity_map": requirement("unavailable", kind="inferred"),
    }}
    evidence = "```json\n" + json.dumps(declarations) + "\n```"
    plan = chain("source.csv", "processed")
    before = deepcopy(plan["steps"])
    result = inject_skill_parameters(plan, "external-method-evidence", evidence)
    assert len(result["steps"]) == len(before)
    assert result["steps"][0]["tool_parameters"] == before[0]["tool_parameters"]
    records = {r["parameter"]: r for r in result["method_trace"]["method_requirements"]}
    for name in ("min_presence", "imputation_method", "min_fraction", "normalization_method"):
        assert records[name]["status"] == "planned" and records[name]["step_number"] == 1
        assert records[name]["source_id"] == "main-paper"
    assert records["imputation_reference_scope"]["status"] == "not_reported"
    assert records["qc_rsd_max"]["status"] == "reference_only"
    assert records["qc_rsd_max"]["source_id"] == "later-protocol"
    assert records["author_peak_identity_map"]["status"] == "unsupported"
    assert "qc_rsd_max" not in result["steps"][0]["tool_parameters"][TOOL]
    absent = chain("source.csv", "processed")
    absent["steps"] = absent["steps"][1:]
    omitted = inject_skill_parameters(absent, "external-method-evidence", evidence)
    assert len(omitted["steps"]) == 1
    assert any(r["status"] == "not_planned" for r in omitted["method_trace"]["method_requirements"])


@pytest.mark.integration
def test_real_ropls_consumes_preprocessing_once_without_mock_or_skip(tmp_path):
    from src.tools.step8_statistical_analysis import statistical_analysis_simca_impl
    args, frame, samples, meta = processed_handoff(tmp_path)
    out = tmp_path / "statistics"
    params = chain("source", "processed")["steps"][1]["tool_parameters"]["statistical_analysis_simca"]
    statistical_analysis_simca_impl(**args, output_dir=str(out), **params)
    assert (out / "ropls_model.rds").stat().st_size > 0
    canonical = pd.read_csv(out / "_canonical_inputs" / "opls_pca_input.csv").set_index("feature_id")
    expected = np.log10(frame.set_index("feature_id")[samples].to_numpy(float))
    np.testing.assert_allclose(canonical.loc[frame.feature_id, samples].to_numpy(), expected, atol=1e-12)
    audit = json.loads((out / "method_audit.json").read_text())
    assert audit["transform_method"] == "log10"
    assert audit["scale_method"] == "pareto"
    assert audit["differential_statistics"]["effective_test_method"] == "mannwhitney_u"
    assert len(pd.read_csv(out / "pca_scores.csv")) == 20
    assert len(pd.read_csv(out / "oplsda_scores.csv")) == 18
