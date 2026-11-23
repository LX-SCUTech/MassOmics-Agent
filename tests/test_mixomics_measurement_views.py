"""mixOmics 测量 provenance 桥接回归：真实 feature view 身份与 namespace。

被测对象是真实生产写入路径
``step8_statistical_analysis._write_mixomics_differential_table`` 及其桥接助手
``_write_mixomics_measurement_views``。这里不拟合、不修改任何 mixOmics R 模型
（算法未变，角色/数值行为仍由既有 ``tests/test_step8_statistical_analysis.py`` 覆盖），
只验证实际产出被登记成 ``statistics_input`` / ``vip_selected`` / ``joint_selected``
三个 feature view，且下游 C 的 ``collect_annotation_intersections`` 能按同 namespace
正确联表、对不匹配 namespace 明确阻断。
"""
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

import src.tools.step8_statistical_analysis as s8
from src.measurement_provenance import load_feature_views, load_measurement_state

FEATURES = ["F01", "F02", "F03", "F04", "F05", "Z01"]
# Z01 在所有样本上恒定 → 被零方差过滤，不得出现在统计/测量 view。
DEFAULT_VIP = [2.6, 2.1, 1.3, 0.9, 0.6, 1.0]

TWO_GROUP_RAW = np.array([
    [10.0, 11.0, 9.0, 90.0, 92.0, 88.0, 50.0, 5.0],       # F01 强上/下
    [100.0, 98.0, 102.0, 12.0, 10.0, 14.0, 50.0, 6.0],    # F02 反向
    [50.0, 52.0, 49.0, 51.0, 50.0, 53.0, 50.0, 7.0],      # F03 无差异
    [20.0, 22.0, 21.0, 24.0, 23.0, 25.0, 50.0, 8.0],      # F04 微差
    [5.0, 6.0, 4.0, 7.0, 6.0, 8.0, 50.0, 9.0],            # F05 微差
    [30.0] * 8,                                            # Z01 零方差
])
TWO_GROUP_ROLES = ["sample"] * 6 + ["qc", "blank"]
TWO_GROUP_GROUPS = ["A", "A", "A", "B", "B", "B", "QC", "Blank"]

MULTI_GROUP_RAW = np.array([
    [10.0, 11.0, 9.0, 90.0, 92.0, 88.0, 50.0, 52.0, 49.0, 50.0, 5.0],
    [100.0, 98.0, 102.0, 12.0, 10.0, 14.0, 55.0, 53.0, 57.0, 50.0, 6.0],
    [50.0, 52.0, 49.0, 51.0, 50.0, 53.0, 50.0, 51.0, 49.0, 50.0, 7.0],
    [20.0, 22.0, 21.0, 24.0, 23.0, 25.0, 22.0, 20.0, 23.0, 50.0, 8.0],
    [5.0, 6.0, 4.0, 7.0, 6.0, 8.0, 6.0, 5.0, 7.0, 50.0, 9.0],
    [30.0] * 11,
])
MULTI_GROUP_ROLES = ["sample"] * 9 + ["qc", "blank"]
MULTI_GROUP_GROUPS = ["A", "A", "A", "B", "B", "B", "C", "C", "C", "QC", "Blank"]


def _make_input(tmp_path, raw, groups, roles, *, namespace="run:native",
                parent_views=None, state_tokens=None, with_provenance=True):
    inp = tmp_path / "in"
    inp.mkdir(parents=True, exist_ok=True)
    sample_cols = [f"S{i + 1:02d}" for i in range(len(roles))]
    table = pd.DataFrame({
        "feature_id": FEATURES,
        "mz": [100.0 + i for i in range(len(FEATURES))],
        "rt_med": [5.0 + i for i in range(len(FEATURES))],
    })
    for j, sample in enumerate(sample_cols):
        table[sample] = raw[:, j]
    table.to_csv(inp / "feature_table_filtered_imputed.csv", index=False)
    pd.DataFrame({"Sample": sample_cols, "Group": groups, "sampletype": roles}).to_csv(
        inp / "metadata.csv", index=False)
    if not with_provenance:
        return str(inp), sample_cols
    prov = inp / "_provenance"
    prov.mkdir(parents=True, exist_ok=True)
    state = pd.DataFrame({"feature_id": FEATURES})
    for sample in sample_cols:
        state[sample] = "DETECTED"
    for (feature_id, sample), token in (state_tokens or {}).items():
        state.loc[state["feature_id"] == feature_id, sample] = token
    state.to_csv(prov / "feature_measurement_state.csv", index=False)
    (prov / "processing_audit.json").write_text(
        json.dumps({"namespace": namespace, "kind": "ms1_full"}), encoding="utf-8")
    if parent_views is not None:
        (prov / "feature_views.json").write_text(
            json.dumps({"schema_version": 1, "views": parent_views}), encoding="utf-8")
    return str(inp), sample_cols


def _run_writer(inp, out, *, vip_threshold=1.0, padj_threshold=0.05, use_fdr=True,
                log2fc_threshold=0.58, vip=None):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    metadata_csv = os.path.join(inp, "metadata.csv")
    # 生产流程中 canonical 视图先于差异表写出；这里保持同一顺序。
    s8._write_statistical_input_views(inp, metadata_csv, str(out))
    pd.DataFrame({"Feature": FEATURES, "VIP": vip or DEFAULT_VIP}).to_csv(
        out / "vip_scores.csv", index=False)
    return s8._write_mixomics_differential_table(
        inp, metadata_csv, str(out),
        float(vip_threshold), 0.05, float(padj_threshold), float(log2fc_threshold),
        bool(use_fdr), transform_method="log2p1", group_mapping=None, vip_strict=False,
    )


def _views_by_kind(out):
    views = load_feature_views(str(out))
    return {view["kind"]: view for view in views}


def test_real_mcp_result_manifest_and_report_keep_producer_views(tmp_path):
    from src.mcp_server.server import _format_tool_result
    from src.artifact_manifest import ArtifactManifest
    from agent_c.report_insights import _load_feature_views

    inp, sample_cols = _make_input(tmp_path, TWO_GROUP_RAW, TWO_GROUP_GROUPS, TWO_GROUP_ROLES)
    output = tmp_path / "run" / "mixomics"
    _run_writer(inp, output)
    result = json.loads(_format_tool_result("statistical_analysis_mixomics", [str(output)]))
    assert {view["kind"] for view in result["feature_views"]} == {
        "statistics_input", "vip_selected", "joint_selected"}
    manifest = ArtifactManifest()
    manifest.publish(["stats"], producer_stage="statistics", tool_name="statistical_analysis_mixomics",
                     output_dir=str(output), structured=result)
    (output.parent / "artifact_manifest.json").write_text(json.dumps(manifest.to_dict()))
    views, source = _load_feature_views(output.parent)
    assert source == "artifact_manifest.json"
    assert {view["feature_namespace"] for view in views} == {"run:native"}
    assert {view["kind"] for view in views} == {
        "statistics_input", "vip_selected", "joint_selected"}


def test_two_group_views_inherit_namespace_states_and_real_identity(tmp_path):
    inp, sample_cols = _make_input(
        tmp_path, TWO_GROUP_RAW, TWO_GROUP_GROUPS, TWO_GROUP_ROLES,
        state_tokens={("F01", "S01"): "ESTIMATED", ("F02", "S04"): "UNKNOWN"},
    )
    table_bytes = (Path(inp) / "feature_table_filtered_imputed.csv").read_bytes()
    out = tmp_path / "out"
    n_groups = _run_writer(inp, out)
    assert n_groups == 2
    bio_samples = ["S01", "S02", "S03", "S04", "S05", "S06"]

    views = _views_by_kind(out)
    assert set(views) == {"statistics_input", "vip_selected", "joint_selected"}
    assert {view["feature_namespace"] for view in views.values()} == {"run:native"}

    stats_view = views["statistics_input"]
    # 实际统计特征身份：去零方差后的原始顺序，Z01 不得出现。
    assert stats_view["feature_ids"] == ["F01", "F02", "F03", "F04", "F05"]
    assert stats_view["sample_ids"] == bio_samples
    assert "Z01" not in stats_view["feature_ids"]

    # 选择 view 指向真实产出文件，并以统计输入 view 为父身份。
    vip_view = views["vip_selected"]
    joint_view = views["joint_selected"]
    assert Path(vip_view["path"]).name == "vip_selected_features.csv"
    assert Path(joint_view["path"]).name == "differential_metabolites.csv"
    assert vip_view["parent_view_ids"] == [stats_view["view_id"]]
    assert joint_view["parent_view_ids"] == [stats_view["view_id"]]
    assert set(vip_view["feature_ids"]) == {"F01", "F02", "F03"}
    assert set(joint_view["feature_ids"]) == {"F01", "F02"}

    # 继承的测量状态按 feature/sample 身份绑定，不按数值或行序推断。
    states, meta = load_measurement_state(str(out), ["F01", "F02", "F03"], bio_samples)
    assert meta["status"] == "observed"
    assert meta["namespace"] == "run:native"
    assert states.loc["F01", "S01"] == "gap_filled"
    assert states.loc["F02", "S04"] == "missing"
    assert states.loc["F03", "S05"] == "detected"

    # 新的 provenance 矩阵是原始测量尺度（不是 log2(x+1)），且上游文件未被改动。
    provenance_matrix = pd.read_csv(
        Path(out) / "_provenance" / "statistical_input_features.csv", dtype={"feature_id": str})
    raw_f01_s04 = provenance_matrix.loc[
        provenance_matrix["feature_id"] == "F01", "S04"].iloc[0]
    assert raw_f01_s04 == pytest.approx(90.0)
    assert abs(raw_f01_s04 - np.log2(raw_f01_s04 + 1.0)) > 1.0  # 明显不是 log2(x+1)
    assert (Path(inp) / "feature_table_filtered_imputed.csv").read_bytes() == table_bytes

    # 既有 _canonical_inputs 契约（全样本、全特征）保持不变。
    canonical = pd.read_csv(
        Path(out) / "_canonical_inputs" / "statistical_input_features.csv",
        dtype={"feature_id": str})
    assert set(canonical["feature_id"]) == set(FEATURES)
    assert {"S07", "S08"} <= set(canonical.columns)


def test_multigroup_empty_joint_writes_empty_view(tmp_path):
    inp, _ = _make_input(tmp_path, MULTI_GROUP_RAW, MULTI_GROUP_GROUPS, MULTI_GROUP_ROLES)
    out = tmp_path / "out"
    n_groups = _run_writer(
        inp, out, vip_threshold=0.0, padj_threshold=0.0, use_fdr=True)
    assert n_groups == 3

    views = _views_by_kind(out)
    joint_view = views["joint_selected"]
    assert Path(joint_view["path"]).name == "statistical_analysis_mixomics_differential.csv"
    # 合法零命中：文件存在且只有表头，view 如实写空，不塞假行、不臆造特征。
    assert Path(joint_view["path"]).is_file()
    assert pd.read_csv(joint_view["path"]).empty
    assert joint_view["feature_ids"] == []
    # VIP-only 仍然非空，证明空 joint 不是「整条链路没产出」。
    assert set(views["vip_selected"]["feature_ids"]) == {"F01", "F02", "F03", "F04", "F05"}


def test_mixed_namespace_input_is_rejected_before_claim(tmp_path):
    parent_views = [
        {"view_id": "a:ms1_full", "kind": "ms1_full", "feature_namespace": "ns:one"},
        {"view_id": "b:statistics_input", "kind": "statistics_input",
         "feature_namespace": "ns:two"},
    ]
    inp, _ = _make_input(
        tmp_path, TWO_GROUP_RAW, TWO_GROUP_GROUPS, TWO_GROUP_ROLES,
        namespace="ns:one", parent_views=parent_views,
    )
    out = tmp_path / "out"
    out.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"Feature": FEATURES, "VIP": DEFAULT_VIP}).to_csv(
        out / "vip_scores.csv", index=False)
    with pytest.raises(ValueError, match="ambiguous"):
        s8._write_mixomics_differential_table(
            inp, os.path.join(inp, "metadata.csv"), str(out),
            1.0, 0.05, 0.05, 0.58, True)
    # 混合 namespace 输入不得写出一份「看似有身份」的 feature view。
    assert not (out / "_provenance" / "feature_views.json").is_file()


def test_duplicate_same_namespace_parent_views_inherit(tmp_path):
    parent_views = [
        {"view_id": "a:ms1_full", "kind": "ms1_full", "feature_namespace": "run:native"},
        {"view_id": "b:ms1_full", "kind": "ms1_full", "feature_namespace": "run:native"},
    ]
    inp, _ = _make_input(
        tmp_path, TWO_GROUP_RAW, TWO_GROUP_GROUPS, TWO_GROUP_ROLES,
        namespace="run:native", parent_views=parent_views,
    )
    out = tmp_path / "out"
    _run_writer(inp, out)
    views = _views_by_kind(out)
    assert {view["feature_namespace"] for view in views.values()} == {"run:native"}


def test_legacy_input_without_provenance_stays_unknown(tmp_path):
    inp, _ = _make_input(
        tmp_path, TWO_GROUP_RAW, TWO_GROUP_GROUPS, TWO_GROUP_ROLES,
        with_provenance=False,
    )
    out = tmp_path / "out"
    _run_writer(inp, out)

    views = _views_by_kind(out)
    namespaces = {view["feature_namespace"] for view in views.values()}
    assert len(namespaces) == 1
    # 旧输入没有可核验来源：生成诚实 namespace，绝不臆造 detected。
    assert next(iter(namespaces)).startswith("feature-space:")
    states, meta = load_measurement_state(
        str(out), ["F01"], ["S01", "S04"])
    assert meta["status"] == "observed"
    assert states.loc["F01", "S01"] == "unknown"
    assert states.loc["F01", "S04"] == "unknown"


# ---------------------------------------------------------------------------
# 下游 C：同 namespace 的候选审计按真实 feature/reference 联表，不匹配则阻断
# ---------------------------------------------------------------------------

def _write_annotation(directory, stem, namespace, ref_ids):
    directory.mkdir(parents=True, exist_ok=True)
    rows = []
    audit_rows = []
    for index, (feature_id, ref_id) in enumerate(ref_ids.items()):
        rows.append({
            "feature_id": feature_id,
            "ref_id": ref_id,
            "match": f"Compound{index}",
            "query_precursor_mz": 100.0 + index,
            "ref_precursor_mz": 100.0 + index,
            "ref_smiles": "CCO",
        })
        audit_rows.append({
            "feature_id": feature_id,
            "ref_id": ref_id,
            "feature_namespace": namespace,
            "quality_status": "theoretical_consistent",
            "mass_status": "within_threshold",
            "theoretical_delta_ppm": 1.0,
        })
    pd.DataFrame(rows).to_csv(directory / f"{stem}_result.csv", index=False)
    pd.DataFrame(audit_rows).to_csv(directory / f"{stem}_candidate_audit.csv", index=False)


def test_collect_annotation_intersections_joins_matching_namespace_only(tmp_path):
    from agent_c.report_insights import collect_annotation_intersections

    inp, _ = _make_input(tmp_path, MULTI_GROUP_RAW, MULTI_GROUP_GROUPS, MULTI_GROUP_ROLES)
    results = tmp_path / "run"
    _run_writer(inp, results, vip_threshold=1.0)
    selected = pd.read_csv(
        results / "statistical_analysis_mixomics_differential.csv", dtype=str)
    selected_ids = selected["feature_id"].tolist()
    assert selected_ids, "测试需要非空联合筛选结果"

    # 同 namespace 的注解：只对真实入选特征给候选。
    _write_annotation(results, "library_match_1", "run:native",
                      {feature_id: f"R{feature_id}" for feature_id in selected_ids})
    # 不匹配 namespace 的注解：故意用同一 feature_id，但身份不同，必须被阻断。
    _write_annotation(results / "other_ns", "library_match_2", "other:run",
                      {selected_ids[0]: "RX"})

    report = collect_annotation_intersections(results, output_dir=results)
    assert report["table"] is not None

    matched = [item for item in report["comparisons"]
               if item["namespace_status"] == "matched"]
    assert matched, report["comparisons"]
    assert {item["annotation_namespace"] for item in matched} == {"run:native"}
    assert {item["selection_namespace"] for item in matched} == {"run:native"}

    blocked = [item for item in report["namespace_boundary"]
               if item["status"] == "unavailable"]
    assert blocked and {item["reason"] for item in blocked} == {"namespace_mismatch"}
    assert {item["annotation_namespace"] for item in blocked} == {"other:run"}

    table = pd.read_csv(report["table"], dtype=str)
    joined = table[table["feature_id"] == selected_ids[0]]
    assert set(joined["ref_id"].dropna()) == {f"R{selected_ids[0]}"}
    # 若按 feature_id 直接联表，RX 会混入；按 namespace 阻断后不应出现。
    assert "RX" not in set(table["ref_id"].dropna())
