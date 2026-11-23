"""测量状态/范围契约（D1/D2）回归：真实来源、诚实降级、唯一计数不求和。"""
import json
from pathlib import Path

import pandas as pd
import pytest


def test_acquisition_carry_uses_only_declared_upstream_and_detects_conflict(tmp_path):
    from src.measurement_provenance import copy_acquisition_provenance, write_acquisition_samples

    source = tmp_path / "source"
    target = tmp_path / "target"
    path = write_acquisition_samples(source, [{"sample_id": "S1", "acquisition_order": 1,
                                             "order_status": "observed_from_timestamp"}])
    copied = copy_acquisition_provenance(source, target)
    assert Path(copied).read_bytes() == Path(path).read_bytes()
    Path(copied).write_text("conflicting evidence")
    with pytest.raises(ValueError, match="conflicts"):
        copy_acquisition_provenance(source, target)
    assert copy_acquisition_provenance(tmp_path / "unrelated", target) is None


def test_xcms_registers_ms1_and_paired_ms2_with_one_current_namespace(tmp_path):
    from src.tools.XCMS import _finalize_xcms_provenance
    from src.measurement_provenance import write_measurement_provenance, load_feature_views

    frame = pd.DataFrame({"feature_id": ["F1", "F2", "F3"], "mz": [100., 200., 300.],
                          "rt_med": [10., 20., 30.], "S1": [10., 20., 30.], "S2": [11., 21., 31.]})
    frame.to_csv(tmp_path / "feature_table.csv", index=False)
    frame.iloc[[0, 2]].to_csv(tmp_path / "feature_table_ms2.csv", index=False)
    states = pd.DataFrame("detected", index=frame.feature_id, columns=["S1", "S2"])
    write_measurement_provenance(frame, ["S1", "S2"], tmp_path, states=states, namespace="native")
    _finalize_xcms_provenance(str(tmp_path), "xcms:centwave")
    views = load_feature_views(tmp_path)
    assert {v["kind"] for v in views} == {"ms1_full", "ms2_paired", "statistics_input"}
    assert len({v["feature_namespace"] for v in views}) == 1
    counts = feature_view_counts(views)
    assert counts["unique_ms1_features"] == 3
    assert counts["ms2_paired_features"] == 2
    assert counts["ms2_subset_of_full"] is True


def test_xcms_refuses_nominal_backend_success_without_measurement_artifact(tmp_path):
    from src.tools.XCMS import _finalize_xcms_provenance

    (tmp_path / "feature_table.csv").write_text("feature_id,mz,rt_med,S1\nF1,100,10,1000\n")
    with pytest.raises(FileNotFoundError, match="measurement-state"):
        _finalize_xcms_provenance(str(tmp_path), "xcms:centwave")

from src.measurement_provenance import (
    AUDIT_FILE,
    DETECTED,
    EVENTS_FILE,
    GAP_FILLED,
    MISSING,
    PROVENANCE_DIR,
    STATE_FILE,
    UNKNOWN,
    build_feature_view,
    detected_support,
    feature_view_counts,
    load_feature_views,
    load_measurement_state,
    map_native_state,
    measurement_state_from_frame,
    state_counts,
    write_measurement_provenance,
)


def _native_frame():
    return pd.DataFrame({
        "feature_id": ["F1", "F2", "F3"],
        "mz": [100.0, 200.0, 300.0],
        "rt": [1.0, 2.0, 3.0],
        "datafile:S1.mzML:area": [0.0, 15.0, 0.0],
        "datafile:S1.mzML:feature_state": ["ESTIMATED", "DETECTED", "UNKNOWN"],
        "datafile:S2.mzML:area": [10.0, 0.0, 0.0],
        "datafile:S2.mzML:feature_state": ["DETECTED", "UNKNOWN", "PROBABLY_REAL"],
    })


def test_native_states_map_and_zero_does_not_decide():
    states = measurement_state_from_frame(_native_frame(), ["S1", "S2"])
    assert states.loc["F1", "S1"] == GAP_FILLED      # area == 0 不算 detected
    assert states.loc["F1", "S2"] == DETECTED        # 有有限值也不自动 detected，仍来自原生列
    assert states.loc["F2", "S2"] == MISSING         # 原生 UNKNOWN → missing
    assert states.loc["F3", "S2"] == UNKNOWN         # 未知 token 不冒充 detected
    assert "PROBABLY_REAL" in states.attrs["unmapped_state_tokens"]
    # 相同数值、不同原生状态 → 不同原始检出支持
    assert detected_support(states).tolist() == [1, 1, 0]


def test_absent_state_is_unknown_and_not_detected(tmp_path):
    frame = pd.DataFrame({"feature_id": ["F1"], "mz": [100.0], "rt_med": [60.0], "S1": [10.0]})
    states = measurement_state_from_frame(frame, ["S1"])
    assert states.loc["F1", "S1"] == UNKNOWN
    assert int(detected_support(states).iloc[0]) == 0

    loaded, meta = load_measurement_state(tmp_path, ["F1"], ["S1"])
    assert meta["status"] == "absent"
    assert loaded.loc["F1", "S1"] == UNKNOWN


def test_state_follows_identity_not_row_or_column_order(tmp_path):
    frame = _native_frame()
    states = measurement_state_from_frame(frame, ["S1", "S2"])
    write_measurement_provenance(
        frame, ["S1", "S2"], tmp_path, source_path="/tmp/matrix.csv",
        states=states, kind="ms1_full", namespace="run:1",
    )
    loaded, meta = load_measurement_state(tmp_path, ["F3", "F1", "F2"], ["S2", "S1"])
    assert meta["status"] == "observed"
    assert meta["namespace"] == "run:1"
    assert list(loaded.index) == ["F3", "F1", "F2"]
    assert list(loaded.columns) == ["S2", "S1"]
    assert loaded.loc["F1", "S1"] == GAP_FILLED
    assert loaded.loc["F1", "S2"] == DETECTED
    assert loaded.loc["F3", "S2"] == UNKNOWN


def test_load_state_rejects_identity_mismatch_and_bad_enum(tmp_path):
    frame = _native_frame()
    states = measurement_state_from_frame(frame, ["S1", "S2"])
    write_measurement_provenance(frame, ["S1", "S2"], tmp_path, states=states,
                                 kind="ms1_full", namespace="n")
    with pytest.raises(ValueError, match="feature|sample"):
        load_measurement_state(tmp_path, ["F1", "NOT_THERE"], ["S1", "S2"])
    with pytest.raises(ValueError, match="feature|sample"):
        load_measurement_state(tmp_path, ["F1"], ["S1", "S9"])

    state_path = tmp_path / PROVENANCE_DIR / STATE_FILE
    state_path.write_text("feature_id,S1\nF1,definitely_detected\n", encoding="utf-8")
    with pytest.raises(ValueError, match="枚举|invalid"):
        load_measurement_state(tmp_path, ["F1"], ["S1"])


def test_imputation_events_do_not_change_extraction_state(tmp_path):
    frame = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [100.0, 200.0],
                          "rt_med": [60.0, 120.0], "S1": [10.0, 0.0], "S2": [0.0, 20.0]})
    states = pd.DataFrame(
        [[DETECTED, MISSING], [MISSING, DETECTED]],
        index=pd.Index(["F1", "F2"], name="feature_id"), columns=["S1", "S2"], dtype=object,
    )
    mask = pd.DataFrame([[True, False], [False, True]],
                        index=["F1", "F2"], columns=["S1", "S2"])
    write_measurement_provenance(
        frame, ["S1", "S2"], tmp_path, states=states, kind="statistics_input",
        namespace="run:1", imputed_mask=mask,
        operations={"method": "kNN", "step_id": "imputation"},
    )
    written = pd.read_csv(tmp_path / PROVENANCE_DIR / STATE_FILE)
    observed = written.set_index("feature_id")
    assert observed.loc["F1", "S1"] == DETECTED      # 提取状态不被插补改写
    assert observed.loc["F2", "S2"] == DETECTED
    events = pd.read_csv(tmp_path / PROVENANCE_DIR / EVENTS_FILE)
    assert len(events) == 2
    assert set(events["method"]) == {"kNN"}
    assert set(events["previous_value_origin"]) == {DETECTED}
    audit = json.loads((tmp_path / PROVENANCE_DIR / AUDIT_FILE).read_text(encoding="utf-8"))
    assert audit["imputed_events"] == 2
    assert audit["state_counts"][DETECTED] == 2


def test_feature_view_counts_do_not_sum_full_and_paired():
    full = build_feature_view(view_id="n:ms1_full", kind="ms1_full",
                              feature_ids=[str(i) for i in range(100)], namespace="n")
    paired = build_feature_view(view_id="n:ms2_paired", kind="ms2_paired",
                                feature_ids=[str(i) for i in range(10)], namespace="n")
    counts = feature_view_counts([full, paired])
    assert counts["unique_ms1_features"] == 100
    assert counts["ms2_paired_features"] == 10
    assert counts["unique_ms1_features"] != 110
    assert counts["sum_forbidden"] is True
    assert counts["ms2_subset_of_full"] is True
    assert counts["sum_forbidden"] is True


def test_feature_view_counts_cross_namespace_is_unavailable():
    first = build_feature_view(view_id="run1:ms1_full", kind="ms1_full",
                               feature_ids=["1", "2"], namespace="run1")
    second = build_feature_view(view_id="run2:ms1_full", kind="ms1_full",
                                feature_ids=["1", "2", "3"], namespace="run2")
    counts = feature_view_counts([first, second])
    assert counts["unique_ms1_features"] is None
    assert counts["status"] == "unavailable"
    assert counts["cross_namespace"] is True


def test_paired_not_in_full_is_detected():
    full = build_feature_view(view_id="n:ms1_full", kind="ms1_full",
                              feature_ids=["1", "2"], namespace="n")
    paired = build_feature_view(view_id="n:ms2_paired", kind="ms2_paired",
                                feature_ids=["3"], namespace="n")
    counts = feature_view_counts([full, paired])
    assert counts["ms2_subset_of_full"] is False


def test_feature_views_round_trip(tmp_path):
    frame = _native_frame()
    states = measurement_state_from_frame(frame, ["S1", "S2"])
    write_measurement_provenance(frame, ["S1", "S2"], tmp_path, source_path="/tmp/x.csv",
                                 states=states, kind="ms1_full", namespace="run:1")
    views = load_feature_views(tmp_path)
    assert len(views) == 1
    view = views[0]
    assert view["kind"] == "ms1_full"
    assert view["feature_namespace"] == "run:1"
    assert view["sample_ids"] == ["S1", "S2"]
    assert view["measurement_state_path"].endswith(STATE_FILE)
    assert len(view["feature_ids"]) == 3


def test_numeric_ids_from_other_namespace_do_not_prove_ms2_subset():
    full = build_feature_view(view_id="a:ms1_full", kind="ms1_full",
                              feature_ids=["1", "2"], namespace="a")
    paired = build_feature_view(view_id="b:ms2_paired", kind="ms2_paired",
                                feature_ids=["1"], namespace="b")
    counts = feature_view_counts([full, paired])
    assert counts["cross_namespace"] is True
    assert counts["ms2_subset_of_full"] is None


def test_map_native_state_is_conservative():
    assert map_native_state("DETECTED") == DETECTED
    assert map_native_state("ESTIMATED") == GAP_FILLED
    assert map_native_state("UNKNOWN") == MISSING
    assert map_native_state("gap_filled") == GAP_FILLED
    assert map_native_state("true") == UNKNOWN
    assert map_native_state(None) == UNKNOWN


def test_state_counts_only_uses_canonical_enum():
    frame = _native_frame()
    states = measurement_state_from_frame(frame, ["S1", "S2"])
    counts = state_counts(states)
    assert counts[DETECTED] == 2
    assert counts[GAP_FILLED] == 1
    assert counts[MISSING] == 2
    assert counts[UNKNOWN] == 1
    assert sum(counts.values()) == 6


def test_feature_entity_survives_numeric_view_without_invented_identity(tmp_path):
    from src.measurement_provenance import load_feature_views, write_measurement_provenance
    frame = pd.DataFrame({'feature_id': ['P1'], 'S1': [2.], 'S2': [3.]})
    entity = {'type': 'protein', 'source': 'declared', 'evidence_ref': 'source-row-kind'}
    parent = tmp_path / 'parent'
    write_measurement_provenance(frame, ['S1', 'S2'], parent, extra={'feature_entity': entity})
    child = tmp_path / 'child'
    write_measurement_provenance(frame, ['S1', 'S2'], child, parent_dir=str(parent))
    assert load_feature_views(child)[0]['feature_entity'] == entity
    with pytest.raises(ValueError, match='conflicts'):
        write_measurement_provenance(frame, ['S1', 'S2'], tmp_path / 'conflict', parent_dir=str(parent),
                                     extra={'feature_entity': {'type': 'small_molecule', 'source': 'declared', 'evidence_ref': 'different'}})


def test_explicit_units_are_shared_by_audit_and_view_and_conflicts_fail(tmp_path):
    frame = pd.DataFrame({"feature_id": ["F1"], "S1": [2.]})
    for field in ("operations", "extra"):
        result = write_measurement_provenance(frame, ["S1"], tmp_path / field,
                                              **{field: {"units": {"intensity": "dimensionless"}}})
        assert result["view"]["units"]["intensity"] == "dimensionless"
        assert json.loads(Path(result["audit_path"]).read_text())["units"]["intensity"] == "dimensionless"
    conflict = tmp_path / "conflict"
    with pytest.raises(ValueError, match="conflicting intensity units"):
        write_measurement_provenance(frame, ["S1"], conflict,
            operations={"units": {"intensity": "dimensionless"}},
            extra={"units": {"intensity": "ng/mL"}})
    assert not conflict.exists()


def test_unit_inheritance_requires_identity_and_quantity_and_keeps_unknown(tmp_path):
    frame = pd.DataFrame({"feature_id": ["F1", "F2"], "S1": [2., 3.]})
    parent = tmp_path / "parent"
    write_measurement_provenance(frame, ["S1"], parent, namespace="same",
        operations={"quantity": "signal_ratio", "rt_unit": "minutes", "units": {"intensity": "dimensionless"}})
    for label, quantity, namespace, expected in (
        ("same", "signal_ratio", "same", "dimensionless"),
        ("changed", "concentration", "same", "unknown"),
        ("unknown", "unknown", "same", "unknown"),
        ("namespace", "signal_ratio", "other", "unknown"),
    ):
        result = write_measurement_provenance(frame.iloc[:1], ["S1"], tmp_path / label,
            parent_dir=str(parent), namespace=namespace, operations={"quantity": quantity})
        assert json.loads(Path(result["audit_path"]).read_text())["units"] == {"intensity": expected, "rt": "seconds"}
        assert result["view"]["rt_unit"] == "seconds"
        assert result["view"].get("units", {}).get("intensity", "unknown") == expected
        if expected == "unknown":
            assert "units" not in result["view"]
        assert set(result["states"].to_numpy().ravel()) == {UNKNOWN}
    old = write_measurement_provenance(frame, ["S1"], tmp_path / "legacy")
    assert "units" not in old["view"]
    assert json.loads(Path(old["audit_path"]).read_text())["units"]["intensity"] == "unknown"


def test_parent_unit_conflicts_and_unbound_features_are_not_silently_inherited(tmp_path):
    from src.measurement_provenance import write_feature_views
    parent = tmp_path / "parent"
    views = [build_feature_view(view_id=str(i), kind="statistics_input", feature_ids=["F1"],
        namespace="n", quantity="signal_ratio", extra={"units": {"intensity": unit}})
        for i, unit in enumerate(("dimensionless", "ng/mL"))]
    write_feature_views(parent, views)
    frame = pd.DataFrame({"feature_id": ["F1"], "S1": [2.]})
    with pytest.raises(ValueError, match="Parent views have conflicting intensity units"):
        write_measurement_provenance(frame, ["S1"], tmp_path / "conflict", parent_dir=str(parent),
                                     operations={"quantity": "signal_ratio"})
    explicit = write_measurement_provenance(frame, ["S1"], tmp_path / "explicit", parent_dir=str(parent),
        operations={"quantity": "signal_ratio", "units": {"intensity": "dimensionless"}})
    assert explicit["view"]["units"]["intensity"] == "dimensionless"
    frame["feature_id"] = "unbound"
    unbound = write_measurement_provenance(frame, ["S1"], tmp_path / "unbound", parent_dir=str(parent),
                                          operations={"quantity": "signal_ratio"})
    assert "units" not in unbound["view"]


def test_normalizer_resolver_b_bridge_and_statistical_provenance_keep_signal_ratio_units(tmp_path):
    from agent_b.artifact_bridge import prepare_tool_args
    from src.quantitative_matrix import resolve_quantitative_matrix
    from src.tools.matrix_normalization import normalize_quantitative_matrix_impl

    source = tmp_path / "source.csv"
    pd.DataFrame({"sample": ["001", "002"], "Age": [30, 40], "M": [12., 20.], "IS": [2., 5.]}).to_csv(source, index=False)
    schema = {"schema_version": 1, "orientation": "sample_by_feature", "sample_id_column": "sample",
        "feature_columns": ["M", "IS"], "metadata_columns": ["Age"], "coordinates": None,
        "feature_roles": {"M": "measurement", "IS": "internal_standard"},
        "provenance": {"quantity": "peak_area", "intensity_scale": "linear"}}
    normalized = tmp_path / "normalized"
    normalize_quantitative_matrix_impl(str(source), str(normalized), matrix_schema=schema)
    args = prepare_tool_args("statistical_analysis_simca", {"input_dir": str(normalized),
        "input_type": "quantitative_matrix"}, run_output_dir=str(tmp_path / "run"))
    matrix, samples, details = resolve_quantitative_matrix(args["input_dir"], matrix_schema=args["matrix_schema"])
    assert matrix[samples].values.tolist() == [[6., 4.]]
    # This is the same central writer/quantity contract used after the real R fit.
    stats = tmp_path / "statistics"
    result = write_measurement_provenance(matrix, samples, stats, parent_dir=args["input_dir"],
        operations={"quantity": details["quantity"], "intensity_scale": details["intensity_scale"],
                    "transform_method": "none", "scale_method": "pareto", "validation_scope": "fixed_matrix"},
        extra={"feature_entity": details["feature_entity"]})
    for directory in (normalized, Path(args["input_dir"]), stats):
        assert load_feature_views(directory)[0]["units"]["intensity"] == "dimensionless"
        assert json.loads((directory / PROVENANCE_DIR / AUDIT_FILE).read_text())["units"]["intensity"] == "dimensionless"
    assert result["view"]["quantity"] == "signal_ratio"
    assert result["view"]["feature_namespace"] == details["feature_namespace"]
    assert set(result["states"].to_numpy().ravel()) == {UNKNOWN}
