"""P02(a) 回归：ArtifactRecord 追加字段、schema v3、参数偏好与 feature view 新 kind。

契约见 ``docs/plans/20261205-b-module-contracts.md`` §5.1/§5.2/§7 与 §9.3(14/15)。
测试全部使用 ``tmp_path``，不写 outputspace，不依赖真实样品或外部资源。
"""
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from src.artifact_manifest import ArtifactManifest, ArtifactRecord
from src.measurement_provenance import (
    AUDIT_FILE,
    FEATURE_VIEW_KINDS,
    PROVENANCE_DIR,
    build_feature_view,
    feature_view_counts,
    load_feature_views,
    write_measurement_provenance,
)

_LEGACY_KINDS = (
    "ms1_full",
    "ms2_paired",
    "statistics_input",
    "vip_selected",
    "joint_selected",
)
_NEW_KINDS = (
    "preprocessing_linear",
    "preprocessing_model",
    "statistics_full",
    "statistics_significant",
    "annotation_candidates",
    "statistics_annotation_join",
)
#: §5.1 追加的 ArtifactRecord 可选字段（顺序与契约一致）。
_RECORD_FIELDS = ("module", "submodule", "contrast_id", "attempt_id", "preprocessing_leakage")


def _write_csv(path: Path, text: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return str(path)


def _relative_file(name: str) -> dict:
    """现有 files_created 契约里“相对 output_dir”的字典形式。

    ``_extract_files`` 只对字典条目用 ``directory or output_dir`` 拼接相对路径；
    裸字符串保留历史 cwd 语义。参数偏好测试必须在 output_dir 中真实落盘，
    因此显式使用字典形式，不依赖 cwd、也不改生产路径解释。
    """
    return {"path": name}


def _feature_views(namespace: str = "n"):
    full = build_feature_view(view_id=f"{namespace}:ms1_full", kind="ms1_full",
                              feature_ids=[str(i) for i in range(100)], namespace=namespace)
    paired = build_feature_view(view_id=f"{namespace}:ms2_paired", kind="ms2_paired",
                                feature_ids=[str(i) for i in range(10)], namespace=namespace)
    return [full, paired]


# --------------------------------------------------------------------------- §5.2 kind 枚举


def test_feature_view_kinds_append_new_kinds_and_keep_legacy_enum():
    assert FEATURE_VIEW_KINDS[: len(_LEGACY_KINDS)] == _LEGACY_KINDS
    assert FEATURE_VIEW_KINDS == _LEGACY_KINDS + _NEW_KINDS
    assert len(set(FEATURE_VIEW_KINDS)) == len(FEATURE_VIEW_KINDS)


@pytest.mark.parametrize("kind", _NEW_KINDS)
def test_build_feature_view_accepts_new_kind_with_extra_fields(kind):
    view = build_feature_view(
        view_id=f"ns:{kind}", kind=kind, path="view.csv", feature_ids=["f1", "f2"],
        sample_ids=["S1"], namespace="ns",
        extra={"contrast_id": "grp_a_vs_b", "transform_history": ["total_area", "qc_rlsc", "log2", "uv"],
               "identity_key": "inchikey27"},
    )
    assert view["kind"] == kind
    assert view["contrast_id"] == "grp_a_vs_b"
    assert view["transform_history"] == ["total_area", "qc_rlsc", "log2", "uv"]
    assert view["identity_key"] == "inchikey27"
    # 新字段走 extra，不新增构造参数：基础键集合保持不变。
    assert set(view) == {
        "view_id", "path", "kind", "feature_namespace", "feature_ids", "feature_ids_path",
        "sample_ids", "quantity", "intensity_scale", "rt_unit", "measurement_state_path",
        "processing_audit_path", "parent_view_ids", "contrast_id", "transform_history",
        "identity_key",
    }


def test_build_feature_view_still_rejects_unknown_kind():
    with pytest.raises(ValueError, match="kind"):
        build_feature_view(view_id="x", kind="preprocessing_something", feature_ids=["f1"])


@pytest.mark.parametrize("kind", ["preprocessing_linear", "preprocessing_model",
                                  "statistics_full", "statistics_significant",
                                  "annotation_candidates", "statistics_annotation_join"])
def test_new_kinds_do_not_change_ms1_ms2_unique_counts(kind):
    legacy = _feature_views()
    baseline = feature_view_counts(legacy)
    assert baseline["unique_ms1_features"] == 100
    assert baseline["ms2_paired_features"] == 10
    extra = build_feature_view(view_id=f"n:{kind}", kind=kind,
                               feature_ids=[f"x{i}" for i in range(7)], namespace="n")
    counts = feature_view_counts([*legacy, extra])
    for key in ("status", "unique_ms1_features", "ms2_paired_features", "ms2_subset_of_full",
                "full_view_status", "ms2_view_status", "cross_namespace", "sum_forbidden"):
        assert counts[key] == baseline[key], key
    assert counts["unique_ms1_features"] != 107


def test_all_new_kinds_together_never_pollute_or_sum_counts():
    views = [*_feature_views()]
    for index, kind in enumerate(_NEW_KINDS):
        views.append(build_feature_view(view_id=f"n:{kind}", kind=kind,
                                        feature_ids=[str(i) for i in range(index + 1)],
                                        namespace="n"))
        counts = feature_view_counts(views)
        assert counts["unique_ms1_features"] == 100
        assert counts["ms2_paired_features"] == 10
        assert counts["ms2_subset_of_full"] is True
        assert counts["status"] == "observed"
    # 只有新 kind、没有 ms1_full 时仍是 unavailable，而不是把某个新视图当成 MS1 计数。
    only_new = [view for view in views if view["kind"] in _NEW_KINDS]
    counts = feature_view_counts(only_new)
    assert counts["unique_ms1_features"] is None
    assert counts["status"] == "unavailable"


def test_write_measurement_provenance_accepts_new_kind_and_legacy_default_is_unchanged(tmp_path):
    frame = pd.DataFrame({"feature_id": ["F1", "F2"], "S1": [1.0, 2.0], "S2": [3.0, 4.0]})
    legacy = write_measurement_provenance(frame, ["S1", "S2"], tmp_path / "legacy")
    assert legacy["view"]["kind"] == "statistics_input"
    audit = json.loads(Path(legacy["audit_path"]).read_text(encoding="utf-8"))
    assert audit["schema_version"] == 1

    model = write_measurement_provenance(
        frame, ["S1", "S2"], tmp_path / "model", kind="preprocessing_model",
        namespace="ns", extra={"contrast_id": "grp_a_vs_b",
                               "transform_history": ["total_area", "log2"]},
    )
    assert model["view"]["kind"] == "preprocessing_model"
    assert model["view"]["contrast_id"] == "grp_a_vs_b"
    assert model["view"]["transform_history"] == ["total_area", "log2"]
    loaded = load_feature_views(tmp_path / "model")
    assert loaded[0]["kind"] == "preprocessing_model"
    assert loaded[0]["contrast_id"] == "grp_a_vs_b"
    # 旧 sidecar 不会被强制升级版本。
    assert json.loads(Path(model["views_path"]).read_text(encoding="utf-8"))["schema_version"] == 1
    assert json.loads(Path(model["audit_path"]).read_text(encoding="utf-8"))["schema_version"] == 1
    assert (tmp_path / "model" / PROVENANCE_DIR / AUDIT_FILE).is_file()

    with pytest.raises(ValueError, match="kind"):
        write_measurement_provenance(frame, ["S1", "S2"], tmp_path / "bad", kind="not_a_kind")
    assert not (tmp_path / "bad").exists()


# --------------------------------------------------------------------------- §5.1 追加字段


def test_artifact_record_annotation_defaults_are_optional_and_omitted():
    record = ArtifactRecord(logical_name="x", producer_stage="s", tool_name="t", output_dir="/tmp")
    for name in _RECORD_FIELDS:
        assert getattr(record, name) == ""
    assert record.to_dict() == {
        "logical_name": "x", "producer_stage": "s", "tool_name": "t",
        "output_dir": "/tmp", "files": [],
    }


def test_publish_annotation_fields_raise_schema_to_v3_and_round_trip(tmp_path):
    table = _write_csv(tmp_path / "feature_table.csv", "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    manifest = ArtifactManifest()
    manifest.publish(
        ["model"], producer_stage="stage", tool_name="tool", output_dir=str(tmp_path),
        structured={"files_created": [table]},
        module="02", submodule="pre_statistics/qc_pipeline",
        contrast_id="grp_a_vs_b", attempt_id="attempt-1",
        preprocessing_leakage="qc_rlsc_upstream",
    )
    payload = manifest.to_dict()
    assert payload["schema_version"] == 3
    record = payload["artifacts"][0]
    assert {name: record[name] for name in _RECORD_FIELDS} == {
        "module": "02", "submodule": "pre_statistics/qc_pipeline",
        "contrast_id": "grp_a_vs_b", "attempt_id": "attempt-1",
        "preprocessing_leakage": "qc_rlsc_upstream",
    }
    # to_dict 结果可直接 JSON 序列化（回执/日志落盘）。
    assert json.loads(json.dumps(payload))["schema_version"] == 3
    # resolve / identity 行为不因标注字段变化。
    assert manifest.resolve("artifact://model", "feature_table") == table
    assert manifest.identity("artifact://model")["logical_name"] == "model"


def test_v1_and_v2_unchanged_when_no_annotation_is_given(tmp_path):
    plain = ArtifactManifest()
    plain.publish(["other"], producer_stage="stage", tool_name="tool", output_dir=str(tmp_path),
                  structured={"files_created": []})
    plain_payload = plain.to_dict()
    assert plain_payload["schema_version"] == 1
    assert set(plain_payload["artifacts"][0]) == {
        "logical_name", "producer_stage", "tool_name", "output_dir", "files",
    }

    view = build_feature_view(view_id="n:ms1_full", kind="ms1_full", feature_ids=["1"], namespace="n")
    views = ArtifactManifest()
    views.publish(["features"], producer_stage="stage", tool_name="tool", output_dir=str(tmp_path),
                  structured={"feature_views": [view]})
    views_payload = views.to_dict()
    assert views_payload["schema_version"] == 2
    assert [field for field in _RECORD_FIELDS if field in views_payload["artifacts"][0]] == []


def test_any_single_annotation_field_raises_v3(tmp_path):
    for field in _RECORD_FIELDS:
        manifest = ArtifactManifest()
        manifest.publish(["x"], producer_stage="s", tool_name="t", output_dir=str(tmp_path),
                         structured={}, **{field: "value"})
        payload = manifest.to_dict()
        assert payload["schema_version"] == 3, field
        assert payload["artifacts"][0][field] == "value"
        assert [name for name in _RECORD_FIELDS if name in payload["artifacts"][0]] == [field]


def test_views_with_annotations_are_v3_and_carry_no_summed_counts(tmp_path):
    manifest = ArtifactManifest()
    manifest.publish(["features"], producer_stage="statistics", tool_name="ropls",
                     output_dir=str(tmp_path), structured={"feature_views": _feature_views()},
                     module="03", submodule="statistics", contrast_id="a_vs_b", attempt_id="a1")
    views = manifest.feature_views()
    assert {view["logical_name"] for view in views} == {"features"}
    counts = manifest.feature_view_counts()
    assert counts["unique_ms1_features"] == 100
    assert counts["ms2_paired_features"] == 10
    payload = manifest.to_dict()
    assert payload["schema_version"] == 3
    assert len(payload["feature_views"]) == 2
    assert payload["artifacts"][0]["module"] == "03"


def test_same_contrast_and_attempt_can_be_republished_but_same_logical_name_cannot(tmp_path):
    first = ArtifactManifest()
    first.publish(["compare_a"], producer_stage="statistics", tool_name="ropls",
                  output_dir=str(tmp_path / "a"), structured={},
                  module="03", contrast_id="a_vs_b", attempt_id="attempt-1")
    first.publish(["compare_b"], producer_stage="statistics", tool_name="ropls",
                  output_dir=str(tmp_path / "b"), structured={},
                  module="03", contrast_id="a_vs_c", attempt_id="attempt-2")
    annotations = [a for a in first.to_dict()["artifacts"]]
    assert [(a["contrast_id"], a["attempt_id"]) for a in annotations] == [
        ("a_vs_b", "attempt-1"), ("a_vs_c", "attempt-2")
    ]
    with pytest.raises(ValueError, match="重复发布"):
        first.publish(["compare_a"], producer_stage="statistics", tool_name="ropls",
                      output_dir=str(tmp_path / "a2"), structured={}, attempt_id="attempt-3")


def test_invalidate_returns_annotations_and_keeps_other_records(tmp_path):
    manifest = ArtifactManifest()
    manifest.publish(["keep"], producer_stage="s", tool_name="t",
                     output_dir=str(tmp_path / "keep"), structured={}, module="01")
    manifest.publish(["drop"], producer_stage="s", tool_name="t",
                     output_dir=str(tmp_path / "drop"), structured={},
                     module="03", contrast_id="a_vs_b", attempt_id="attempt-1")
    removed = manifest.invalidate(logical_names=["drop"])
    assert removed[0]["contrast_id"] == "a_vs_b"
    assert removed[0]["attempt_id"] == "attempt-1"
    assert manifest.logical_names() == ["keep"]
    assert manifest.to_dict()["schema_version"] == 3
    assert manifest.invalidate(logical_names=["keep"])[0]["module"] == "01"
    assert manifest.to_dict()["schema_version"] == 1


# --------------------------------------------------------------------------- §5.1 参数偏好


@pytest.mark.parametrize("parameter,filename", [
    ("annotation_candidates_csv", "annotation_candidates.csv"),
    ("pathway_result_csv", "pathway_enrichment_result.csv"),
    ("linear_view_csv", "feature_table_linear.csv"),
    ("model_view_csv", "feature_table_model.csv"),
])
def test_new_parameter_preferences_choose_the_named_file(tmp_path, parameter, filename):
    preferred = _write_csv(tmp_path / filename, "a,b\n1,2\n")
    # 一个同后缀、名字更长（不是契约名字）的诱饵必须不被选中。
    decoy = _write_csv(tmp_path / f"other_{filename}", "a,b\n3,4\n")
    manifest = ArtifactManifest()
    manifest.publish(["artifact"], producer_stage="s", tool_name="t", output_dir=str(tmp_path),
                     structured={"files_created": [_relative_file(f"other_{filename}"),
                                                   _relative_file(filename)]})
    # 相对字典路径按 output_dir 落到真实文件，而不是 cwd。
    recorded = [item["path"] for item in manifest.identity("artifact://artifact")["files"]]
    assert recorded == [os.path.abspath(decoy), os.path.abspath(preferred)]
    assert all(os.path.isabs(path) and os.path.isfile(path) for path in recorded)
    assert manifest.resolve("artifact://artifact", parameter) == preferred


@pytest.mark.parametrize("parameter,filename", [
    ("annotation_candidates_csv", "annotation_candidates.csv"),
    ("pathway_result_csv", "pathway_enrichment_result.csv"),
    ("linear_view_csv", "feature_table_linear.csv"),
    ("model_view_csv", "feature_table_model.csv"),
])
def test_new_parameter_preferences_win_over_generic_feature_table(tmp_path, parameter, filename):
    preferred = _write_csv(tmp_path / filename, "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    generic = _write_csv(tmp_path / "feature_table.csv", "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    manifest = ArtifactManifest()
    manifest.publish(["artifact"], producer_stage="s", tool_name="t", output_dir=str(tmp_path),
                     structured={"files_created": [generic, preferred]})
    assert manifest.resolve("artifact://artifact", parameter) == preferred


def test_new_parameter_preference_missing_falls_back_and_resolves_through_parameters(tmp_path):
    generic = _write_csv(tmp_path / "feature_table.csv", "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    linear = _write_csv(tmp_path / "feature_table_linear.csv", "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    manifest = ArtifactManifest()
    manifest.publish(["artifact"], producer_stage="s", tool_name="t", output_dir=str(tmp_path),
                     structured={"files_created": [generic, linear]})
    resolved = manifest.resolve_parameters({
        "linear_view_csv": "artifact://artifact",
        "input_feature_table": "artifact://artifact",
        "plain": "/tmp/keep.csv",
    })
    assert resolved["linear_view_csv"] == linear
    # 既有参数解析不受新偏好影响：仍按 FEATURE_TABLE_CANDIDATES 选中 feature_table.csv。
    assert resolved["input_feature_table"] == generic
    assert resolved["plain"] == "/tmp/keep.csv"

    # 没有 feature_table_model.csv 时退回既有候选链；两张同优先级 mz/rt 表 → 歧义而非猜测。
    with pytest.raises(ValueError, match="无法唯一解析"):
        manifest.resolve("artifact://artifact", "model_view_csv")

    # 只发布契约名文件时正常命中。
    only_model = ArtifactManifest()
    model = _write_csv(tmp_path / "model_only" / "feature_table_model.csv",
                       "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    only_model.publish(["artifact"], producer_stage="s", tool_name="t",
                       output_dir=str(tmp_path / "model_only"),
                       structured={"files_created": [_relative_file("feature_table_model.csv")]})
    assert [item["path"] for item in only_model.identity("artifact://artifact")["files"]] == [
        os.path.abspath(model)
    ]
    assert only_model.resolve("artifact://artifact", "model_view_csv") == model


def test_new_parameter_preference_missing_from_manifest_errors(tmp_path):
    manifest = ArtifactManifest()
    manifest.publish(["artifact"], producer_stage="s", tool_name="t", output_dir=str(tmp_path),
                     structured={"files_created": []})
    with pytest.raises(ValueError, match="无法唯一解析"):
        manifest.resolve("artifact://artifact", "linear_view_csv")
    with pytest.raises(ValueError, match="尚未生成"):
        manifest.resolve("artifact://missing", "annotation_candidates_csv")


# --------------------------------------------------------------------------- §7 / §9.3(14) 旧读端兼容


def test_legacy_v1_v2_records_remain_resolvable_and_readable(tmp_path):
    table = _write_csv(tmp_path / "feature_table.csv", "feature_id,mz,rt_med,S1\nf1,100,1,10\n")
    v1 = {
        "schema_version": 1,
        "artifacts": [{"logical_name": "features", "producer_stage": "01", "tool_name": "xcms",
                       "output_dir": str(tmp_path), "files": [table]}],
    }
    v2 = json.loads(json.dumps(v1))
    v2["schema_version"] = 2
    v2["artifacts"][0]["feature_views"] = [{"view_id": "n:ms1_full", "kind": "ms1_full",
                                           "feature_namespace": "n", "feature_ids": ["f1"],
                                           "sample_ids": ["S1"], "path": table}]
    v2["feature_views"] = v2["artifacts"][0]["feature_views"]
    for payload in (v1, v2):
        # v1/v2 JSON 保持字段不变：追加字段缺失时读端视为“未标注”。
        record = payload["artifacts"][0]
        assert [field for field in _RECORD_FIELDS if field in record] == []
        manifest = ArtifactManifest()
        manifest.publish(["features"], producer_stage=record["producer_stage"],
                         tool_name=record["tool_name"], output_dir=record["output_dir"],
                         structured={"files_created": record["files"],
                                     "feature_views": record.get("feature_views", [])})
        assert manifest.resolve("artifact://features", "input_feature_table") == table
        # 未标注时重写仍是原版本；旧 payload 的其它键不因升级而丢失或改写。
        assert manifest.to_dict()["schema_version"] == payload["schema_version"]
        assert set(manifest.to_dict()) == set(payload)
    assert v2["schema_version"] == 2
    assert list(v2) == ["schema_version", "artifacts", "feature_views"]


def test_legacy_sidecar_without_feature_views_keeps_absent_semantics(tmp_path):
    from src.measurement_provenance import load_measurement_state

    # 旧产物目录：没有 _provenance/，读取端诚实返回 unknown/absent。
    loaded, meta = load_measurement_state(tmp_path, ["f1"], ["S1"])
    assert meta["status"] == "absent"
    assert set(loaded.to_numpy().ravel()) == {"unknown"}
    assert load_feature_views(tmp_path) == []

    # 旧 kind 的 sidecar 仍然可读。
    frame = pd.DataFrame({"feature_id": ["F1"], "S1": [1.0]})
    write_measurement_provenance(frame, ["S1"], tmp_path / "legacy", kind="ms1_full",
                                 namespace="n")
    assert [view["kind"] for view in load_feature_views(tmp_path / "legacy")] == ["ms1_full"]
    counts = feature_view_counts(load_feature_views(tmp_path / "legacy"))
    assert counts["unique_ms1_features"] == 1
    assert counts["ms2_paired_features"] is None
