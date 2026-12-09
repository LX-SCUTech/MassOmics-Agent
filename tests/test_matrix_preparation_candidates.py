"""Host matrix observations are not executable normalization operations.

These tests exercise the private synthetic-candidate review algorithm in
``plan.type_repair`` (``normalize_quantitative_matrix`` candidate screening),
which is generic matrix-catalog logic. The retired public "Internal-standard
ratio" catalog entry is NOT restored: each test injects one synthetic
catalog entry purely as input data, and every scientific decision
(capability gate, source facts, schema resolution, input/downstream
compatibility) is still computed by the real ``choose_tool`` /
``evaluate_candidate`` / ``normalization_source_facts`` code.
"""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from plan.inspect_data import recommend, statistical_numeric_facts
from plan import type_repair


DISPLAY_NAME = "Internal-standard ratio"
MCP_TOOL = "normalize_quantitative_matrix"


def _catalog_entry():
    """Synthetic catalog row for the generic matrix-normalization algorithm.

    Fields mirror a real ``src/tool_catalog.json`` entry:
      stage matrix_normalization; mcp_tools contains the real private-candidate
      gate marker ``normalize_quantitative_matrix``; primary_input/output are
      ``quantitative_matrix``; required_parameters are the real call ports.
    """
    return {
        "keyword": DISPLAY_NAME,
        "stage": "matrix_normalization",
        "support_status": "supported",
        "mcp_tools": [MCP_TOOL],
        "aliases": [],
        "primary_input": {"parameter": "input_dir", "artifact_type": "quantitative_matrix"},
        "primary_output": {"parameter": "output_dir", "artifact_type": "quantitative_matrix"},
        "required_parameters": ["input_dir", "output_dir"],
    }


@pytest.fixture(autouse=True)
def synthetic_matrix_catalog(monkeypatch):
    """Inject only the directory lookup; the algorithm itself is untouched."""
    monkeypatch.setattr(type_repair, "catalog_entries", lambda: [_catalog_entry()])


def _source(tmp_path, *, standard=True, quantity="peak_area", scale="linear"):
    source = tmp_path / "source.csv"
    source.write_text("feature_id,S1,S2,S3,S4\nF1,1,2,3,4\nF2,2,4,6,8\n"
                      + ("IS,2,2,2,2\n" if standard else ""))
    roles = {"F1": "measurement", "F2": "measurement"}
    if standard:
        roles["IS"] = "internal_standard"
    schema = {"schema_version": 1, "orientation": "feature_by_sample",
              "feature_id_column": "feature_id", "sample_columns": ["S1", "S2", "S3", "S4"],
              "feature_roles": roles, "coordinates": None,
              "provenance": {"quantity": quantity, "intensity_scale": scale}}
    sidecar = tmp_path / "quantitative_matrix.schema.json"
    sidecar.write_text(json.dumps(schema))
    mapping = {"status": "declared", "source": str(sidecar), "matrix_schema": schema,
               "input_type": "quantitative_matrix"}
    binding = type_repair.bind_profile_source(str(source), {"quantitative_matrix"}, mapping)
    step = {"step_number": 1, "stage": "matrix_normalization",
            "tools": [DISPLAY_NAME], "input_filename": str(source),
            "output_filename": "ratios",
            "tool_parameters": {DISPLAY_NAME: {"method": "internal_standard_ratio"}}}
    return source, mapping, binding, step


def _choice(step, bindings, *, steps=None, position=0):
    return type_repair.choose_tool(steps or [step], position, [DISPLAY_NAME],
                                   source_bindings=bindings)


def test_no_standard_cannot_fill_an_identity_check_step(tmp_path):
    source, _mapping, bindings, step = _source(tmp_path, standard=False)
    step["description"] = "Only verify structure; do not change numerical values"
    before = deepcopy(step), source.read_bytes()
    choice = _choice(step, bindings)
    assert not choice["candidates"] and choice["tool"] is None
    assert "internal_standard" in " ".join(choice["rejected_reasons"])
    assert (step, source.read_bytes()) == before


def test_real_declared_linear_standard_remains_available(tmp_path):
    source, _mapping, bindings, step = _source(tmp_path)
    before = source.read_bytes()
    choice = _choice(step, bindings)
    assert choice["tool"] == DISPLAY_NAME
    assert not choice["requires_source_validation"]
    assert choice["source_facts"]["internal_standard_ids"] == ["IS"]
    assert choice["source_facts"]["quantity"] == "peak_area"
    assert source.read_bytes() == before


@pytest.mark.parametrize("quantity,scale", [("unknown", "unknown"),
                                           ("peak_area", "log10"),
                                           ("signal_ratio", "linear")])
def test_standard_presence_does_not_prove_suitable_measurement_scale(tmp_path, quantity, scale):
    _source_path, _mapping, bindings, step = _source(tmp_path, quantity=quantity, scale=scale)
    choice = _choice(step, bindings)
    assert not choice["candidates"]


@pytest.mark.parametrize("stale_exists", [False, True])
def test_future_producer_does_not_inherit_unrelated_original_absence_of_standard(tmp_path, stale_exists):
    _path, _mapping, bindings, step = _source(tmp_path, standard=False,
                                            quantity="unknown", scale="unknown")
    future = str(tmp_path / "future_matrix")
    if stale_exists:
        Path(future).mkdir()
        _source(Path(future))
    producer = {"step_number": 1, "stage": "matrix_normalization",
                "tools": [DISPLAY_NAME], "input_filename": step["input_filename"],
                "output_filename": future,
                "tool_parameters": {DISPLAY_NAME: {"method": "internal_standard_ratio"}}}
    consumer = {**step, "step_number": 2, "input_filename": future}
    choice = _choice(consumer, bindings, steps=[producer, consumer], position=1)
    assert choice["tool"] is None and choice["status"] == "unresolved"
    candidate = choice["candidates"][0]
    assert candidate["requires_source_validation"]
    assert candidate["source_facts"]["status"] == "unavailable"
    assert "internal_standard_ids" not in candidate["source_facts"]


def test_multiple_declared_standards_require_an_exact_explicit_choice(tmp_path):
    source, mapping, _bindings, step = _source(tmp_path)
    source.write_text(source.read_text() + "IS2,3,3,3,3\n")
    mapping["matrix_schema"]["feature_roles"]["IS2"] = "internal_standard"
    Path(mapping["source"]).write_text(json.dumps(mapping["matrix_schema"]))
    bindings = type_repair.bind_profile_source(str(source), {"quantitative_matrix"}, mapping)
    assert not _choice(step, bindings)["candidates"]
    step["tool_parameters"][DISPLAY_NAME] = {"method": "internal_standard_ratio",
                                             "internal_standard_id": "IS2"}
    choice = _choice(step, bindings)
    assert choice["tool"] == DISPLAY_NAME
    assert choice["params"]["internal_standard_id"] == "IS2"


def test_observed_producer_uses_its_own_schema(tmp_path):
    original_dir = tmp_path / "original"
    original_dir.mkdir()
    _raw, _mapping, bindings, original = _source(original_dir, standard=False)
    produced_dir = tmp_path / "produced"
    produced_dir.mkdir()
    actual, _mapping, produced_binding, step = _source(produced_dir)
    alias = str(tmp_path / "logical_matrix")
    binding = next(iter(produced_binding.values()))
    bindings[str(Path(alias).resolve())] = {
        **binding, "status": "observed", "source_path": str(actual)}
    producer = {**original, "output_filename": alias}
    consumer = {**step, "step_number": 2, "input_filename": alias}
    choice = _choice(consumer, bindings, steps=[producer, consumer], position=1)
    assert choice["tool"] == DISPLAY_NAME
    assert choice["source_facts"]["internal_standard_ids"] == ["IS"]


def test_unbound_existing_table_is_not_treated_as_inspected_source(tmp_path):
    _source_path, _mapping, _bindings, step = _source(tmp_path)
    choice = _choice(step, {})
    assert choice["tool"] is None
    assert not choice["candidates"]
    assert type_repair.normalization_source_facts(step, source_bindings={})["status"] == "unavailable"


def test_explicit_conflicting_schema_remains_rejected(tmp_path):
    _source_path, mapping, bindings, step = _source(tmp_path)
    conflicting = deepcopy(mapping["matrix_schema"])
    conflicting["feature_roles"]["IS"] = "measurement"
    step["tool_parameters"][DISPLAY_NAME] = {"method": "internal_standard_ratio",
                                             "matrix_schema": conflicting}
    choice = _choice(step, bindings)
    assert not choice["candidates"]
    assert "MatrixContractError" in " ".join(choice["rejected_reasons"])


def test_verified_host_checks_are_reused_without_mandatory_normalization(tmp_path):
    source, mapping, _bindings, _step = _source(tmp_path, standard=False)
    profile = statistical_numeric_facts(str(source), mapping=mapping)
    overall = {"stage": "table", "platform": "", "n_files": 1,
               "kinds": ["table_quantitative_matrix"], **profile}
    note = recommend(overall, "Compare groups and report")[0]["note"]
    assert "已完成只读" in note and "全有限" in note
    assert "无需另建结构验证执行步骤" in note
    assert "不是所有矩阵的必经步骤" in note and "不证明已检出" in note
    assert "检查结构缺失、归一化" not in note


@pytest.mark.parametrize("numeric", [{"status": "unavailable"},
                                     {"status": "invalid_matrix_contract"},
                                     {"status": "verified", "all_measurements": {"n_nonfinite": 2}}])
def test_unchecked_or_nonfinite_matrix_is_not_called_ready(numeric):
    overall = {"stage": "table", "platform": "", "n_files": 1, "kinds": ["table_quantitative_matrix"],
               "matrix_numeric_facts": numeric}
    note = recommend(overall, "Compare groups")[0]["note"]
    assert "全有限" not in note
    assert "无需为消除缺失" not in note


def test_raw_entry_is_still_acquisition_processing():
    overall = {"stage": "raw", "platform": "lcms", "n_files": 1, "kinds": ["lcms_vendor_file"]}
    first = recommend(overall, "Compare groups")[0]
    assert first["key"] == "转换/特征提取"
