"""Explicit internal-standard ratios preserve source identity and reject invalid scales."""
import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from src.quantitative_matrix import MatrixContractError, resolve_quantitative_matrix
from src.tools.matrix_normalization import normalize_quantitative_matrix_impl


def _input(tmp_path, standards=("IS",), quantity="peak_area", scale="linear"):
    path = tmp_path / "source.csv"
    frame = pd.DataFrame({"patient": ["001", "002", "003"], "Age": [30, 40, 50],
                          "M1": [12., 20., 42.], "M2": [2., 10., 0.]})
    for i, standard in enumerate(standards):
        frame[standard] = np.array([2., 5., 7.]) + i
    frame.to_csv(path, index=False)
    schema = {"schema_version": 1, "orientation": "sample_by_feature", "sample_id_column": "patient",
              "feature_columns": ["M1", "M2", *standards], "metadata_columns": ["Age"],
              "feature_roles": {"M1": "measurement", "M2": "measurement", **dict.fromkeys(standards, "internal_standard")},
              "coordinates": None, "provenance": {"quantity": quantity, "intensity_scale": scale}}
    return path, frame, schema


def test_explicit_ratio_algebra_source_and_provenance(tmp_path):
    path, source, schema = _input(tmp_path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    output = tmp_path / "out"
    result = normalize_quantitative_matrix_impl(str(path), str(output), matrix_schema=schema)
    matrix, samples, details = resolve_quantitative_matrix(output)
    assert samples == ["001", "002", "003"]
    assert list(matrix.feature_id) == ["M1", "M2"]
    np.testing.assert_allclose(matrix[samples], [[6., 4., 6.], [1., 2., 0.]])
    assert "mz" not in matrix and "rt_med" not in matrix
    assert details["quantity"] == "signal_ratio"
    assert details["internal_standard_ids"] == []
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert result["status"] == "success"
    audit = json.loads((output / "method_audit.json").read_text())
    assert audit["effective_internal_standard_id"] == "IS"
    denominator = pd.read_csv(output / "_provenance/internal_standard_denominator.csv", dtype={"sample_id": str})
    assert list(denominator.sample_id) == samples
    np.testing.assert_array_equal(denominator.value, source.IS)
    assert (output / "_provenance/source_matrix.csv").read_bytes() == path.read_bytes()
    assert "Age" in pd.read_csv(output / "_provenance/source_sample_metadata.csv")
    states = pd.read_csv(output / "_provenance/feature_measurement_state.csv")
    assert set(states[samples].to_numpy().ravel()) == {"unknown"}
    with pytest.raises(MatrixContractError):
        normalize_quantitative_matrix_impl(str(output), str(tmp_path / "repeat"))


@pytest.mark.parametrize("standards,selected", [(("A", "B"), None), ((), None), (("IS",), "M1"), (("IS",), "absent")])
def test_only_declared_unambiguous_standard(tmp_path, standards, selected):
    path, _, schema = _input(tmp_path, standards)
    with pytest.raises(MatrixContractError):
        normalize_quantitative_matrix_impl(str(path), str(tmp_path / "out"), matrix_schema=schema, internal_standard_id=selected)


def test_multiple_standards_explicit_binding(tmp_path):
    path, source, schema = _input(tmp_path, ("A", "B"))
    output = tmp_path / "out"
    normalize_quantitative_matrix_impl(str(path), str(output), matrix_schema=json.dumps(schema), internal_standard_id="B")
    matrix, samples, _ = resolve_quantitative_matrix(output)
    np.testing.assert_allclose(matrix[samples], source[["M1", "M2"]].to_numpy().T / source.B.to_numpy())


@pytest.mark.parametrize("column,value", [("IS", 0), ("IS", -1), ("IS", np.inf), ("IS", np.nan), ("M1", -1), ("M1", np.nan), ("M1", np.inf)])
def test_invalid_values_never_imputed(tmp_path, column, value):
    path, source, schema = _input(tmp_path)
    source.loc[1, column] = value
    source.to_csv(path, index=False)
    with pytest.raises(ValueError):
        normalize_quantitative_matrix_impl(str(path), str(tmp_path / "out"), matrix_schema=schema)
    assert not (tmp_path / "out/feature_table.csv").exists()


@pytest.mark.parametrize("quantity,scale", [("unknown", "linear"), ("peak_area", "unknown"), ("peak_area", "log2"), ("area_ratio", "linear"), ("concentration", "linear")])
def test_ambiguous_or_already_normalized_scale_rejected(tmp_path, quantity, scale):
    path, _, schema = _input(tmp_path, quantity=quantity, scale=scale)
    with pytest.raises(MatrixContractError):
        normalize_quantitative_matrix_impl(str(path), str(tmp_path / "out"), matrix_schema=schema)


def test_reader_exposes_standards_without_applying_them(tmp_path):
    path, source, schema = _input(tmp_path)
    matrix, samples, details = resolve_quantitative_matrix(path, schema)
    np.testing.assert_array_equal(matrix[samples], source[["M1", "M2"]].to_numpy().T)
    assert list(details["internal_standard_matrix"].feature_id) == ["IS"]
    np.testing.assert_array_equal(details["internal_standard_matrix"][samples], [source.IS.to_numpy()])


def test_real_coordinates_preserved_and_minutes_converted_once(tmp_path):
    path = tmp_path / "source.csv"
    pd.DataFrame({"id": ["M1", "IS"], "mass": [101.25, 301.75], "time": [1.5, 2.],
                  "s1": [12., 2.], "s2": [20., 5.]}).to_csv(path, index=False)
    schema = {"schema_version": 1, "orientation": "feature_by_sample", "feature_id_column": "id",
              "sample_columns": ["s1", "s2"], "metadata_columns": [],
              "feature_roles": {"M1": "measurement", "IS": "internal_standard"},
              "coordinates": {"mz": "mass", "rt": "time", "rt_unit": "minutes"},
              "provenance": {"quantity": "peak_area", "intensity_scale": "linear"}}
    mapping = tmp_path / "schema.json"
    mapping.write_text(json.dumps(schema))
    output = tmp_path / "out"
    normalize_quantitative_matrix_impl(str(path), str(output), matrix_schema=str(mapping))
    frame, _, _ = resolve_quantitative_matrix(output)
    assert frame.mz.tolist() == [101.25]
    assert frame.rt_med.tolist() == [90.]
    np.testing.assert_array_equal(frame[["s1", "s2"]], [[6., 4.]])


def test_namespace_entity_and_actual_states_inherited(tmp_path):
    from src.measurement_provenance import load_feature_views, write_measurement_provenance
    path, _, schema = _input(tmp_path)
    entity = {"type": "small_molecule", "source": "declared", "evidence_ref": "author mapping"}
    schema["provenance"]["feature_entity"] = entity
    frame, samples, _ = resolve_quantitative_matrix(path, schema)
    states = pd.DataFrame([["detected", "missing", "unknown"], ["gap_filled"] * 3],
                          index=pd.Index(["M1", "M2"], name="feature_id"), columns=samples)
    write_measurement_provenance(frame, samples, str(tmp_path), source_path=str(path), states=states,
                                 namespace="original:features", operations=schema["provenance"],
                                 extra={"feature_entity": entity})
    output = tmp_path / "out"
    normalize_quantitative_matrix_impl(str(path), str(output), matrix_schema=schema)
    view = load_feature_views(output)[0]
    assert view["feature_namespace"] == "original:features"
    assert view["feature_entity"] == entity
    actual = pd.read_csv(output / "_provenance/feature_measurement_state.csv").set_index("feature_id")
    assert actual.loc["M1", samples].tolist() == ["detected", "missing", "unknown"]


def test_invalid_method_and_source_overwrite_rejected(tmp_path):
    path, _, schema = _input(tmp_path)
    with pytest.raises(MatrixContractError, match="method"):
        normalize_quantitative_matrix_impl(str(path), str(tmp_path / "out"), matrix_schema=schema, method="ccmn")
    with pytest.raises(MatrixContractError, match="output_dir"):
        normalize_quantitative_matrix_impl(str(path), str(tmp_path), matrix_schema=schema)


def test_small_ratios_round_trip_without_absolute_decimal_truncation(tmp_path):
    path, source, schema = _input(tmp_path)
    source["M1"] = 1.
    source["IS"] = 10003.
    source.to_csv(path, index=False)
    output = tmp_path / "out"
    normalize_quantitative_matrix_impl(str(path), str(output), matrix_schema=schema)
    matrix, samples, _ = resolve_quantitative_matrix(output)
    np.testing.assert_array_equal(matrix.loc[matrix.feature_id == "M1", samples], [[1. / 10003.] * 3])


@pytest.mark.parametrize("quantity", ["peak_area", "peak_height", "intensity"])
def test_dimensionless_signal_ratio_for_all_supported_source_signals(tmp_path, quantity):
    from src.measurement_provenance import load_feature_views
    from src.tools._artifact_resolve import materialize_stats_dir
    path, source, schema = _input(tmp_path, quantity=quantity)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    output = tmp_path / "out"
    normalize_quantitative_matrix_impl(str(path), str(output), matrix_schema=schema)
    matrix, samples, details = resolve_quantitative_matrix(output)
    assert details["quantity"] == "signal_ratio"
    canonical = json.loads((output / "quantitative_matrix.schema.json").read_text())
    assert canonical["provenance"]["units"]["intensity"] == "dimensionless"
    audit = json.loads((output / "method_audit.json").read_text())
    assert audit["quantity"] == "signal_ratio" and audit["source_quantity"] == quantity
    assert audit["units"]["intensity"] == "dimensionless"
    view = load_feature_views(output)[0]
    assert view["quantity"] == "signal_ratio" and view["units"]["intensity"] == "dimensionless"
    processing = json.loads((output / "_provenance/processing_audit.json").read_text())
    assert processing["units"]["intensity"] == "dimensionless"
    bridge = materialize_stats_dir(output, tmp_path / "bridge", input_type="quantitative_matrix")
    bridged, bridge_samples, bridge_details = resolve_quantitative_matrix(bridge)
    assert bridge_details["quantity"] == "signal_ratio" and bridge_samples == samples
    np.testing.assert_array_equal(bridged[samples], matrix[samples])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
