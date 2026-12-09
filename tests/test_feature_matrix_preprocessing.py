"""Hand-computable explicit matrix preprocessing contract checks."""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.tools.feature_matrix_preprocessing import preprocess_feature_matrix_impl


def make_input(tmp_path, values=None, roles=None, groups=None):
    source = tmp_path / "input"
    source.mkdir()
    values = values or {"a": [10., 0.], "b": [np.nan, 20.], "q": [100., 40.], "blank": [999., 999.]}
    samples = list(values)
    count = len(next(iter(values.values())))
    frame = pd.DataFrame({"feature_id": [f"f{i+1}" for i in range(count)],
                          "mz": np.arange(count) + 100., "rt_med": np.arange(count) + 60., **values})
    frame.to_csv(source / "feature_table.csv", index=False)
    pd.DataFrame({"Sample": samples,
                  "Role": roles or ["sample", "sample", "qc", "blank"],
                  "Group": groups or ["A", "B", "QC", "blank"]}).to_csv(source / "metadata.csv", index=False)
    return source


def run(source, output, **kwargs):
    return preprocess_feature_matrix_impl(str(source), str(output), intensity_scale="linear", **kwargs)


def test_presence_boundary_two_of_three_is_not_point_67(tmp_path):
    source = make_input(tmp_path, values={'a': [10., 1.], 'b': [11., 2.],
                        'c': [np.nan, 3.], 'q': [10., 10.], 'blank': [0., 0.]},
                        roles=['sample', 'sample', 'sample', 'qc', 'blank'],
                        groups=['G', 'G', 'G', 'QC', 'blank'])
    assert run(source, tmp_path / 'point67', min_presence=.67, presence_scope='any_group')['n_features'] == 1
    assert run(source, tmp_path / 'point66', min_presence=.66, presence_scope='any_group')['n_features'] == 2


@pytest.mark.parametrize('threshold,rationale,observed,rejected', [
    (.67, '要求至少在某一等级组内3个重复中检出2个', True, True),
    (.66, '要求至少在某一等级组内3个重复中检出2个', True, False),
    (.67, '要求3/3；并不代表至少2/3', True, False),
    (.67, '要求至少在某一等级组内3个重复中检出2个', False, False),
])
@pytest.mark.parametrize("tool", ["pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline"])
@pytest.mark.parametrize("presence_filter", [True, False])
def test_presence_count_claim_matches_effective_filter(threshold, rationale, observed, rejected, tool, presence_filter):
    from copy import deepcopy
    from plan.validate_tools import validate_plan, validate_mcp_plan

    plan = {'goal': 'Preserve the declared presence decision', 'steps': [{
        'step_number': 1, 'stage': 'statistical_analysis', 'description': 'Matrix preparation',
        'tools': [tool], 'input_filename': ['matrix', 'metadata.csv'], 'output_filename': 'prepared',
        'tool_parameters': {tool: {'contrast_id': 'G',
                            'min_presence': threshold, 'presence_scope': 'any_group', 'presence_filter': presence_filter}},
        'parameter_evidence': [{'tool': 'Explicit matrix preprocessing', 'parameter': 'min_presence',
                               'value': threshold, 'source_kind': 'inferred', 'source': 'observed sample counts',
                               'rationale': rationale}],
    }]}
    if tool == "pre_statistics_batch_pipeline":
        plan['steps'][0]['tool_parameters'][tool].update(
            batch_column="Batch", group_column="Group", batch_effect_assumption="multiplicative",
            batch_effect_evidence="observed batch shift")
    before = deepcopy(plan)
    profile = {'stage': 'table', 'biological_groups': ['G'], 'replicates': {
        'status': 'observed' if observed else 'unavailable', 'value': {'G': 3}}}
    for validate in (validate_plan, validate_mcp_plan):
        failures = [row for row in validate(plan, data_profile=profile)
                    if row.get('type') == 'presence_count_claim']
        assert bool(failures) is (rejected and presence_filter)
    assert plan == before


def test_fixed_background_producer_name_needs_no_manual_rename(tmp_path):
    source = make_input(tmp_path, values={'a': [11., 12.], 'b': [21., 22.],
                                        'q': [31., 32.], 'blank': [999., 999.]})
    producer = pd.read_csv(source / 'feature_table.csv')
    producer['a'] = [101., 102.]
    producer.to_csv(source / 'feature_table_lcms_preprocessed.csv', index=False)
    output = tmp_path / 'processed'
    run(source, output, metadata_csv=str(source / 'metadata.csv'))
    result = pd.read_csv(output / 'feature_table.csv')
    assert result['a'].tolist() == [101., 102.]
    assert (source / 'feature_table_lcms_preprocessed.csv').is_file()


def test_hand_computable_fill_and_total_area_preserve_state(tmp_path):
    source = make_input(tmp_path)
    output = tmp_path / "processed"
    result = run(source, output, missing_value_policy="zero_as_missing",
                 missing_value_basis="assumption: zeros are missing", imputation_method="min_fraction",
                 imputation_reference_scope="biological_only", normalization_method="total_area")
    frame = pd.read_csv(result["feature_table"]).set_index("feature_id")
    np.testing.assert_allclose(frame[["a", "b", "q"]].to_numpy(),
                               [[10/14, 2/22, 100/140], [4/14, 20/22, 40/140]], atol=1e-12)
    assert "blank" not in frame.columns
    np.testing.assert_allclose(frame[["a", "b", "q"]].sum(), 1., atol=1e-12)
    events = pd.read_csv(output / "imputation_events.csv")
    assert {(r.feature_id, r.sample_id, r.replacement_value) for r in events.itertuples()} == {
        ("f1", "b", 2.), ("f2", "a", 4.)}
    assert set(events.original_state) == {"unknown"}
    states = pd.read_csv(output / "_provenance" / "feature_measurement_state.csv")
    assert states[["a", "b", "q"]].eq("unknown").all().all()
    denominators = pd.read_csv(output / "normalization_denominators.csv")
    assert dict(zip(denominators.sample_id, denominators.denominator)) == {"a": 14., "b": 22., "q": 140.}
    assert json.loads(denominators.feature_ids.iloc[0]) == ["f1", "f2"]
    audit = json.loads((output / "method_audit.json").read_text())
    assert len(audit["source_sha256"]) == 64
    assert audit["effective_parameters"]["missing_value_basis"] == "assumption: zeros are missing"
    assert [s["step"] for s in audit["steps"]] == [
        "input_and_roles", "missing_value_interpretation", "presence_filter", "qc_filter",
        "intensity_filter", "imputation", "normalization", "output"]
    assert result["n_features"] == 2 and result["n_samples"] == 3


def test_any_group_is_not_pooled_and_qc_is_not_group(tmp_path):
    source = make_input(tmp_path,
                        {"a": [10., 0., 3.], "b": [0., 0., 3.], "c": [0., 0., 3.], "q": [0., 10., 3.]},
                        ["sample", "sample", "sample", "qc"], ["A", "B", "B", "QC"])
    params = {"missing_value_policy": "zero_as_missing", "missing_value_basis": "assumption", "min_presence": .8}
    grouped = run(source, tmp_path / "grouped", presence_scope="any_group", **params)
    pooled = run(source, tmp_path / "pooled", presence_scope="all_samples", **params)
    assert pd.read_csv(grouped["feature_table"]).feature_id.tolist() == ["f1", "f3"]
    assert pd.read_csv(pooled["feature_table"]).feature_id.tolist() == ["f3"]
    decisions = pd.read_csv(tmp_path / "grouped" / "feature_decisions.csv").set_index("feature_id")
    assert json.loads(decisions.loc["f2", "exclusion_reasons"]) == ["below_min_presence"]


def test_preserve_zero_only_fills_missing_and_default_no_filters(tmp_path):
    source = make_input(tmp_path)
    result = run(source, tmp_path / "preserved", imputation_method="min_fraction", imputation_reference_scope="biological_only")
    frame = pd.read_csv(result["feature_table"]).set_index("feature_id")
    assert frame.at["f2", "a"] == 0.
    assert frame.at["f1", "b"] == 2.
    assert frame.at["f1", "q"] == 100.
    assert len(pd.read_csv(tmp_path / "preserved" / "imputation_events.csv")) == 1


def test_unknown_detection_rejected_declared_available(tmp_path):
    source = make_input(tmp_path)
    with pytest.raises(ValueError, match="known biological measurement state"):
        run(source, tmp_path / "detected", presence_basis="detected", min_presence=.5)
    assert run(source, tmp_path / "declared", min_presence=.5)["n_features"] == 2


def test_known_states_id_join_and_missing_not_detected(tmp_path):
    source = make_input(tmp_path)
    prov = source / "_provenance"
    prov.mkdir()
    pd.DataFrame({"feature_id": ["f2", "f1"], "a": ["missing", "detected"],
                  "b": ["missing", "missing"], "q": ["detected", "detected"],
                  "blank": ["unknown", "unknown"]}).to_csv(prov / "feature_measurement_state.csv", index=False)
    result = run(source, tmp_path / "known", presence_basis="detected", min_presence=.5)
    assert pd.read_csv(result["feature_table"]).feature_id.tolist() == ["f1"]


def test_minimum_reference_scope_is_explicit_and_feature_specific(tmp_path):
    source = make_input(tmp_path, {"a": [10., 0.], "b": [np.nan, 20.], "q": [1., 2.]},
                        ["sample", "sample", "qc"], ["A", "B", "QC"])
    with pytest.raises(ValueError, match="explicit imputation_reference_scope"):
        run(source, tmp_path / "missing_scope", imputation_method="min_fraction")
    result = run(source, tmp_path / "all_nonblank", imputation_method="min_fraction", imputation_reference_scope="all_nonblank")
    assert pd.read_csv(result["feature_table"]).set_index("feature_id").at["f1", "b"] == .2


def test_no_positive_error_and_explicit_exclusion(tmp_path):
    source = make_input(tmp_path, {"a": [0., 10.], "b": [np.nan, 20.]}, ["sample", "sample"], ["A", "B"])
    kwargs = {"imputation_method": "min_fraction", "imputation_reference_scope": "biological_only"}
    with pytest.raises(ValueError, match="f1"):
        run(source, tmp_path / "error", **kwargs)
    result = run(source, tmp_path / "exclude", no_positive_policy="exclude", **kwargs)
    assert pd.read_csv(result["feature_table"]).feature_id.tolist() == ["f2"]
    decisions = pd.read_csv(tmp_path / "exclude" / "feature_decisions.csv").set_index("feature_id")
    assert json.loads(decisions.at["f1", "exclusion_reasons"]) == ["no_positive_reference"]


@pytest.mark.parametrize("kwargs, match", [
    ({"intensity_scale": "unknown"}, "linear"),
    ({"missing_value_policy": "zero_as_missing"}, "missing_value_basis"),
    ({"min_presence": 1.1}, "min_presence"),
    ({"min_fraction": 0.}, "min_fraction"),
    ({"qc_rsd_max": .3}, "at least two"),
])
def test_invalid_parameters_fail_without_outputs(tmp_path, kwargs, match):
    source = make_input(tmp_path)
    params = {"intensity_scale": "linear", **kwargs}
    with pytest.raises(ValueError, match=match):
        preprocess_feature_matrix_impl(str(source), str(tmp_path / "bad"), **params)
    assert not (tmp_path / "bad").exists()


@pytest.mark.parametrize("value", [-1., np.inf])
def test_invalid_linear_values(tmp_path, value):
    source = make_input(tmp_path, {"a": [value]}, ["sample"], ["A"])
    with pytest.raises(ValueError, match="negative|Inf|含非数值或无限值"):
        run(source, tmp_path / "invalid")
    assert not (tmp_path / "invalid").exists()


def test_tic_zero_missing_and_repeated_rejected(tmp_path):
    source = make_input(tmp_path, {"a": [0., 0.], "b": [10., 20.]}, ["sample", "sample"], ["A", "B"])
    with pytest.raises(ValueError, match="denominator"):
        run(source, tmp_path / "zero", normalization_method="total_area")
    table = pd.read_csv(source / "feature_table.csv")
    table["a"] = [1., 2.]
    table.to_csv(source / "feature_table.csv", index=False)
    first = tmp_path / "first"
    run(source, first, normalization_method="total_area")
    with pytest.raises(ValueError, match="Repeated total_area"):
        run(first, tmp_path / "repeat", metadata_csv=str(source / "metadata.csv"), normalization_method="total_area")
    table.at[0, "a"] = np.nan
    table.to_csv(source / "feature_table.csv", index=False)
    with pytest.raises(ValueError, match="all retained measurements finite"):
        run(source, tmp_path / "missing", normalization_method="total_area")


def test_coordinate_free_duplicates_and_overwrite_rejected(tmp_path):
    source = make_input(tmp_path)
    path = source / "feature_table.csv"
    original = pd.read_csv(path)
    original.drop(columns="mz").to_csv(path, index=False)
    with pytest.raises(ValueError, match="mz"):
        run(source, tmp_path / "no_coordinates")
    original["feature_id"] = "duplicate"
    original.to_csv(path, index=False)
    with pytest.raises(ValueError, match="feature_id"):
        run(source, tmp_path / "duplicates")
    original["feature_id"] = ["f1", "f2"]
    original.to_csv(path, index=False)
    run(source, tmp_path / "once")
    with pytest.raises(ValueError, match="already contains"):
        run(source, tmp_path / "once")


def test_executor_carried_acquisition_is_preserved_without_overwriting_results(tmp_path):
    from src.measurement_provenance import copy_acquisition_provenance, write_acquisition_samples

    source = make_input(tmp_path)
    evidence = source / "_provenance" / "acquisition_samples.csv"
    write_acquisition_samples(source, [{"sample_id": name, "source": f"{name}.raw"}
                                       for name in ("a", "b", "q", "blank")])
    output = tmp_path / "processed"
    copy_acquisition_provenance(str(source), str(output))
    carried = output / "_provenance" / "acquisition_samples.csv"
    before = carried.read_bytes()
    result = run(source, output)
    assert Path(result["feature_table"]).is_file()
    assert carried.read_bytes() == evidence.read_bytes() == before
    with pytest.raises(ValueError, match="already contains"):
        run(source, output)


@pytest.mark.parametrize("prior", ["conflicting_acquisition", "processing_audit.json"])
def test_other_existing_provenance_remains_protected(tmp_path, prior):
    from src.measurement_provenance import copy_acquisition_provenance, write_acquisition_samples

    source = make_input(tmp_path)
    evidence = source / "_provenance" / "acquisition_samples.csv"
    write_acquisition_samples(source, [{"sample_id": "a", "source": "a.raw"}])
    output = tmp_path / "processed"
    copy_acquisition_provenance(str(source), str(output))
    if prior == "conflicting_acquisition":
        target = output / "_provenance" / "acquisition_samples.csv"
    else:
        target = output / "_provenance" / prior
    target.write_text("existing evidence")
    with pytest.raises(ValueError, match="already contains"):
        run(source, output)
    assert target.read_text() == "existing evidence"


def test_coordinate_collisions_remain_distinct_records(tmp_path):
    source = make_input(tmp_path)
    path = source / "feature_table.csv"
    table = pd.read_csv(path)
    table[["mz", "rt_med"]] = [100., 60.]
    table.to_csv(path, index=False)
    result = run(source, tmp_path / "collision")
    assert pd.read_csv(result["feature_table"]).feature_id.tolist() == ["f1", "f2"]
    audit = json.loads((tmp_path / "collision" / "method_audit.json").read_text())
    assert audit["coordinate_collision_feature_ids"] == ["f1", "f2"]


def test_metadata_join_requires_each_sample_role(tmp_path):
    source = make_input(tmp_path)
    metadata = pd.read_csv(source / "metadata.csv")
    metadata.loc[metadata.Sample == "b", "Sample"] = "different_sample"
    metadata.to_csv(source / "metadata.csv", index=False)
    with pytest.raises(ValueError, match="roles missing or invalid"):
        run(source, tmp_path / "bad_join")


def test_invalid_state_sidecar_not_silently_finite(tmp_path):
    source = make_input(tmp_path)
    prov = source / "_provenance"
    prov.mkdir()
    pd.DataFrame({"feature_id": ["f1", "f2"], "a": ["invalid", "missing"],
                  "b": ["missing", "missing"], "q": ["detected", "detected"],
                  "blank": ["unknown", "unknown"]}).to_csv(prov / "feature_measurement_state.csv", index=False)
    with pytest.raises(ValueError, match="枚举"):
        run(source, tmp_path / "invalid_state")


def test_repeated_tic_survives_real_artifact_bridge(tmp_path):
    from src.tools._artifact_resolve import materialize_peak_table_dir

    source = make_input(tmp_path, {"a": [1., 2.], "b": [10., 20.]}, ["sample", "sample"], ["A", "B"])
    first = tmp_path / "normalized"
    run(source, first, normalization_method="total_area")
    handoff = tmp_path / "handoff"
    materialize_peak_table_dir(first, handoff, require_samples=True)
    assert not (handoff / "method_audit.json").exists()
    with pytest.raises(ValueError, match="Repeated total_area"):
        run(handoff, tmp_path / "repeat_bridge", metadata_csv=str(source / "metadata.csv"), normalization_method="total_area")
    intermediate = tmp_path / "intermediate"
    run(handoff, intermediate, metadata_csv=str(source / "metadata.csv"))
    second_handoff = tmp_path / "second_handoff"
    materialize_peak_table_dir(intermediate, second_handoff, require_samples=True)
    with pytest.raises(ValueError, match="Repeated total_area"):
        run(second_handoff, tmp_path / "repeat_after_none", metadata_csv=str(source / "metadata.csv"), normalization_method="total_area")


def test_upstream_logged_view_cannot_be_redeclared_linear(tmp_path):
    from src.measurement_provenance import write_measurement_provenance

    source = make_input(tmp_path)
    frame = pd.read_csv(source / "feature_table.csv")
    write_measurement_provenance(frame, ["a", "b", "q", "blank"], source,
                                 source_path=str(source / "feature_table.csv"),
                                 operations={"intensity_scale": "log10"})
    with pytest.raises(ValueError, match="non-linear upstream"):
        run(source, tmp_path / "wrong_scale")


def test_quantitative_matrix_contract_not_accepted_as_peak_table(tmp_path):
    from src.quantitative_matrix import SCHEMA_FILE

    source = make_input(tmp_path)
    (source / SCHEMA_FILE).write_text('{}')
    with pytest.raises(ValueError, match="quantitative_matrix is unsupported"):
        run(source, tmp_path / "not_peak_table")


def test_explicit_qc_filter_does_not_invent_default_threshold(tmp_path):
    source = make_input(tmp_path, {"a": [10., 10.], "b": [20., 20.], "q1": [10., 0.], "q2": [10., 20.]},
                        ["sample", "sample", "qc", "qc"], ["A", "B", "QC", "QC"])
    assert run(source, tmp_path / "qc_off")["n_features"] == 2
    assert run(source, tmp_path / "qc_on", qc_rsd_max=.3)["n_features"] == 1
    decisions = pd.read_csv(tmp_path / "qc_on" / "feature_decisions.csv").set_index("feature_id")
    assert json.loads(decisions.at["f2", "exclusion_reasons"]) == ["qc_rsd_excluded"]
