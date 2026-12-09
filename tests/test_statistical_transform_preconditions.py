"""Observable source/producer and transform-domain contracts, without API or R."""
import numpy as np
import pandas as pd
import pytest

from src.table_contracts import matrix_numeric_facts, bound_statistical_numeric_facts
from src.tool_capabilities import (statistical_data_precondition_issues,
    explicit_transform_constraints, statistical_capability_issues)


def table(tmp_path, values=((0, 0), (2, 3))):
    path = tmp_path / "matrix.csv"
    pd.DataFrame({"feature_id": ["f1", "f2"], "mz": [100, 200], "rt_med": [1, 2],
                  "S1": [values[0][0], values[1][0]], "S2": [values[0][1], values[1][1]]}).to_csv(path, index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["S1", "S2"], "Group": ["A", "B"], "Role": ["sample", "qc"]}).to_csv(metadata, index=False)
    return path, metadata


def issues(facts, transform="log10", model="oplsda"):
    return statistical_data_precondition_issues({"model_type": model, "transform_method": transform}, numeric_facts=facts)


def test_global_constant_scope_matches_runtime_and_includes_qc(tmp_path):
    path, meta = table(tmp_path)
    facts = matrix_numeric_facts(path, metadata_path=meta)
    assert facts["status"] == "verified"
    assert facts["all_measurements"]["n_zero"] == 2
    assert facts["globally_variable_measurements"]["n_zero"] == 0
    assert issues(facts)
    assert not issues(facts, model="plsda")
    assert not issues(facts, model="auto")  # unresolved auto must not falsely reject feasible PLS
    path, meta = table(tmp_path, ((1, 0), (2, 3)))
    assert issues(matrix_numeric_facts(path, metadata_path=meta), model="plsda")


@pytest.mark.parametrize("value,transform,reject", [(1, "log10", False), (0, "log10", True),
    (-0.5, "log2p1", False), (-1, "log2p1", True), (-2, "log2p1", True), (-2, "none", False),
    (np.nan, "none", True), (np.inf, "none", True)])
def test_numeric_domains(tmp_path, value, transform, reject):
    path, meta = table(tmp_path, ((value, 1), (2, 3)))
    facts = matrix_numeric_facts(path, metadata_path=meta)
    assert bool(issues(facts, transform)) == reject
    assert bool(issues(bound_statistical_numeric_facts({"input_filename": str(path)}, {},
        {"matrix_numeric_facts": facts}), transform)) == reject


def test_source_hash_schema_samples_and_producer_binding(tmp_path):
    path, meta = table(tmp_path)
    original = matrix_numeric_facts(path, metadata_path=meta)
    profile = {"matrix_numeric_facts": original}
    step = {"input_filename": str(path)}
    assert bound_statistical_numeric_facts(step, {}, profile)["status"] == "verified"
    assert bound_statistical_numeric_facts({"input_filename": [str(path), str(meta)]}, {}, profile)["status"] == "verified"
    assert bound_statistical_numeric_facts({"input_filename": [str(path), "unknown.csv"]}, {}, profile)["status"] == "unavailable"
    path.write_text(path.read_text().replace("2,3", "4,3"))
    assert bound_statistical_numeric_facts(step, {}, profile)["status"] == "binding_conflict"
    output = tmp_path / "produced.csv"
    deferred = bound_statistical_numeric_facts({"input_filename": str(output)}, {}, profile, prior_outputs=[str(output)])
    assert deferred["status"] == "unavailable"
    assert not issues(deferred)
    deferred_list = bound_statistical_numeric_facts({"input_filename": [str(output), str(meta)]}, {}, profile,
                                                   prior_outputs=[str(output)])
    assert deferred_list["reason"] == "producer input not materialized"
    # Existing producer is read itself and never borrows raw zeros/hash facts.
    frame = pd.read_csv(path).replace({0: 1})
    frame.to_csv(output, index=False)
    assert not issues(bound_statistical_numeric_facts({"input_filename": str(output)}, {}, profile,
                                                     prior_outputs=[str(output)]))
    # Even exact source-name collision follows producer, not stale source facts.
    assert bound_statistical_numeric_facts(step, {}, profile, prior_outputs=[str(path)])["status"] == "verified"


def test_quantitative_roles_never_infer_clinical_or_standard(tmp_path):
    path = tmp_path / "matrix.csv"
    pd.DataFrame({"Sample": ["S1", "S2"], "Age": [-100, -200], "IS": [0, 0], "met": [2, 3]}).to_csv(path, index=False)
    schema = {"schema_version": 1, "orientation": "sample_by_feature", "sample_id_column": "Sample",
              "feature_columns": ["IS", "met"], "metadata_columns": ["Age"],
              "feature_roles": {"IS": "internal_standard", "met": "measurement"}}
    facts = matrix_numeric_facts(path, input_type="quantitative_matrix", matrix_schema=schema)
    assert facts["status"] == "verified"
    assert facts["feature_ids"] == ["met"]
    assert facts["all_measurements"]["minimum_finite"] == 2
    assert not issues(facts)
    assert matrix_numeric_facts(path, input_type="quantitative_matrix")["status"] == "unavailable"
    profile = {"matrix_numeric_facts": facts}
    changed = {**schema, "feature_roles": {"IS": "measurement", "met": "measurement"}}
    assert bound_statistical_numeric_facts({"input_filename": str(path)},
        {"input_type": "quantitative_matrix", "matrix_schema": changed}, profile)["status"] == "binding_conflict"
    # Materialized coordinate-free producer directories use their own sidecar;
    # strict peak-table resolution must not reject or bypass this input.
    import json
    produced = tmp_path / "produced"
    produced.mkdir()
    pd.read_csv(path).to_csv(produced / "feature_table.csv", index=False)
    (produced / "quantitative_matrix.schema.json").write_text(json.dumps(schema))
    actual = bound_statistical_numeric_facts({"input_filename": str(produced)},
        {"input_type": "quantitative_matrix"}, profile, prior_outputs=[str(produced)])
    assert actual["status"] == "verified"
    assert actual["all_measurements"]["minimum_finite"] == 2


def test_metadata_binding_rejects_duplicate_missing_and_changed_samples(tmp_path):
    path, meta = table(tmp_path)
    original = matrix_numeric_facts(path, metadata_path=meta)
    pd.DataFrame({"Sample": ["S1", "S1"], "Group": ["A", "B"]}).to_csv(meta, index=False)
    assert matrix_numeric_facts(path, metadata_path=meta)["status"] == "unavailable"
    path, meta = table(tmp_path)
    meta.write_text(meta.read_text().replace("sample", "blank"))
    assert bound_statistical_numeric_facts({"input_filename": str(path)}, {},
        {"matrix_numeric_facts": original})["status"] == "binding_conflict"


def test_raw_files_not_opened(tmp_path, monkeypatch):
    path = tmp_path / "sample.mzML"
    path.write_text("not a matrix")
    from pathlib import Path
    monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail("raw file read"))
    assert matrix_numeric_facts(path)["status"] == "unavailable"


@pytest.mark.parametrize("text,prohibited", [
    ("不重复默认log变换", ["log10", "log2p1"]), ("不要进行log10变换", ["log10"]),
    ("Do not log-transform the abundance matrix", ["log10", "log2p1"]),
    ("no log10 transformation", ["log10"]), ("比较log10与none；计算Log2FC", []),
    ("不要计算Log2FC效应量", []), ("原文使用log10变换", []),
])
def test_only_explicit_original_transform_prohibitions(text, prohibited):
    constraint = explicit_transform_constraints(text)
    assert constraint["prohibited_transform_methods"] == prohibited
    assert bool(statistical_data_precondition_issues({"transform_method": "log10"},
        transform_constraints=constraint)) == bool(prohibited)
    assert not statistical_data_precondition_issues({"transform_method": "none"}, transform_constraints=constraint)


def test_legacy_calls_and_unknown_facts_keep_prior_contract():
    parameters = {"model_type": "plsda", "ortho_components": 0}
    assert statistical_capability_issues(parameters) == statistical_capability_issues(parameters, numeric_facts=None)
    assert not issues({"status": "unavailable"})


# 当前公开监督入口契约：src/tool_catalog.json 的 statistics_supervised_opls_da 条目
# （注册于 src/mcp_server/registrations/statistics.py）：
#   * 模型身份由工具名 statistics_supervised_opls_da 固定（目录 mcp_tools 同名），
#     parameters 对象中不得再出现 model_type（validate_tools._statistical_parameter_errors）；
#   * 科学参数只放在注册的扁平 parameters 对象中，OPLS 要求显式 use_fc_threshold，
#     适用键为 transform_method 等真实转发字段（生产者为 src/tools/.../opls_da.py）；
#   * 输入形状 input_filename=[matrix, metadata]，metadata 是第二个（非矩阵）输入。
OPLS_TOOL = "statistics_supervised_opls_da"
# 当前 02 前置预处理只公开两个六步配方（目录 stage=statistical_analysis，字面 stage
# missing_value_imputation 经 _STAGE_ALIASES 归一；metadata 由第二路输入绑定，
# metadata_csv 属于执行器托管参数）。旧 kNN / SIMCA 综合入口已不再由 register_all 公开注册。
PREP_TOOL = "pre_statistics_qc_pipeline"


def opls_mcp_params(transform="log10"):
    # The registered tool identity determines OPLS; model_type is not a parameter.
    return {"parameters": {"transform_method": transform, "use_fc_threshold": False}}


def stats_step(step_number, input_filename, params, description="actual matrix", output="stats",
               tool=OPLS_TOOL, stage="statistical_analysis"):
    return {"step_number": step_number, "stage": stage, "description": description,
            "tools": [tool], "input_filename": input_filename, "output_filename": output,
            "tool_parameters": {tool: params}}


def qc_pipeline_step(step_number, matrix, meta, output, description="explicit selected preprocessing"):
    """真实 02 六步配方：metadata 由 input_filename 第二路绑定，而不是托管参数 metadata_csv。"""
    return stats_step(step_number, [str(matrix), str(meta)],
                      {"contrast_id": "A_vs_B", "presence_filter": False,
                       "missing_value_policy": "zero_as_missing",
                       "missing_value_basis": "explicit input_filename binding"},
                      description=description, output=output, tool=PREP_TOOL,
                      stage="statistical_analysis")


def test_current_supervised_boundary_rejects_model_type_and_accepts_registered_nested(tmp_path):
    """旧 SIMCA 扁平参数/wrapped model_type 不再是当前边界；正向参数必须可被生产者转发。"""
    from plan.validate_tools import _statistical_parameter_errors
    path, meta = table(tmp_path, ((1, 2), (2, 3)))
    inputs = [str(path), str(meta)]
    legacy_flat = stats_step(1, inputs, {"model_type": "oplsda", "transform_method": "log2p1",
                                         "use_fc_threshold": False})
    assert any(issue.get("type") == "statistical_parameter_contract" and issue.get("tool") == OPLS_TOOL
               for issue in _statistical_parameter_errors(legacy_flat, {}))
    nested_model_type = stats_step(1, inputs, {"parameters": {
        "model_type": "oplsda", "transform_method": "log2p1", "use_fc_threshold": False}})
    assert any(issue.get("type") == "statistical_parameter_contract"
               for issue in _statistical_parameter_errors(nested_model_type, {}))
    # 未声明 use_fc_threshold 的 OPLS 也被当前边界拒绝（不自动补写）。
    assert any(issue.get("parameter") == "use_fc_threshold"
               for issue in _statistical_parameter_errors(
                   stats_step(1, inputs, {"parameters": {"transform_method": "log2p1"}}), {}))
    # 正向：工具名决定 OPLS，parameters 只含真实转发字段。
    assert not _statistical_parameter_errors(stats_step(1, inputs, opls_mcp_params("log2p1")), {})
    assert not _statistical_parameter_errors(stats_step(1, inputs, opls_mcp_params("none")), {})


def test_semantic_mcp_planner_and_b_share_source_bound_rejection(tmp_path):
    from copy import deepcopy
    from plan.validate_tools import validate_plan, validate_mcp_plan, compile_semantic_plan
    from plan.planner import Planner
    from agent_b.preflight import prepare_execution_plan
    path, meta = table(tmp_path, ((1, 0), (2, 3)))
    # Group B is biological for model capability; QC scope was proven above.
    pd.DataFrame({
        "Sample": ["Q1", "S1", "S2", "Q2", "Q3"],
        "Group": ["QC", "A", "B", "QC", "QC"],
        "Role": ["qc", "sample", "sample", "qc", "qc"],
        "InjectionOrder": [1, 2, 3, 4, 5],
    }).to_csv(meta, index=False)
    profile = {"stage": "table", "kinds": ["table_peak"], "biological_groups": ["A", "B"],
               "matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    # The supported semantic alias compiles to the current public tool identity.
    semantic = {"goal": "Compare A/B", "steps": [stats_step(
        1, [str(path), str(meta)], opls_mcp_params("log10"), tool="OPLS-DA")]}
    compiled = compile_semantic_plan(semantic)
    assert compiled["steps"][0]["tools"] == [OPLS_TOOL]
    assert compiled["steps"][0]["tool_parameters"][OPLS_TOOL] == opls_mcp_params("log10")
    # 源绑定数值事实：显式 log10 遇到真实零值，必须被 A 拒绝（真实零值不可用未来回退推迟）。
    semantic_issues = validate_plan(semantic, profile)
    assert any(issue.get("type") == "data_precondition" for issue in semantic_issues)
    mcp_step = stats_step(1, [str(path), str(meta)], opls_mcp_params("log10"))
    mcp = {"goal": "Compare A/B", "steps": [mcp_step]}
    before = deepcopy(mcp)
    assert any(issue.get("type") == "data_precondition" for issue in validate_mcp_plan(mcp, profile))
    planner = object.__new__(Planner)
    planner._data_profile = profile
    handoff = planner._tool_capability_facts(OPLS_TOOL, opls_mcp_params("log10"), mcp_step, [mcp_step])
    assert any(issue["status"] == "data_precondition" for issue in handoff["issues"])
    assert handoff["numeric_facts"]["status"] == "verified"
    assert handoff["numeric_facts"]["all_measurements"]["n_nonpositive"] == 1
    assert "feature_ids" not in handoff["numeric_facts"]
    # B 独立重读实际矩阵（不借用 A 的 facts 也能拒绝），且不修改调用方的 MCP 请求。
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan(mcp, data_path=str(path), metadata_path=str(meta), data_profile=profile)
    with pytest.raises(ValueError, match="data_precondition"):
        prepare_execution_plan(mcp, data_path=str(path), metadata_path=str(meta))
    assert mcp == before
    # 同一矩阵改用 log2p1（真实域 >-1）时三方都不拒绝：拒绝来自源绑定数值事实而非工具/形状。
    for_log2p1 = {"goal": "Compare A/B",
                  "steps": [stats_step(1, [str(path), str(meta)], opls_mcp_params("log2p1"))]}
    assert not any(issue.get("type") == "data_precondition" for issue in validate_mcp_plan(for_log2p1, profile))
    execution, _ = prepare_execution_plan(for_log2p1, data_path=str(path), metadata_path=str(meta))
    assert execution["steps"][0]["tool_parameters"][OPLS_TOOL]["parameters"]["transform_method"] == "log2p1"


def test_b_original_constraints_dont_parse_enriched_or_model_goal(tmp_path):
    from agent_b.preflight import prepare_execution_plan
    path, meta = table(tmp_path, ((1, 2), (2, 3)))
    pd.DataFrame({
        "Sample": ["Q1", "S1", "S2", "Q2", "Q3"],
        "Group": ["QC", "A", "B", "QC", "QC"],
        "Role": ["qc", "sample", "sample", "qc", "qc"],
        "InjectionOrder": [1, 2, 3, 4, 5],
    }).to_csv(meta, index=False)
    # 矩阵本身 log2p1 合法（无零值）；只有 A/B 传来的显式原始用户约束能够拒绝。
    plan = {"goal": "Do not log-transform (model text)",
            "steps": [stats_step(1, [str(path), str(meta)], opls_mcp_params("log2p1"),
                                 description="model rationale")]}
    base = {"data_path": str(path), "metadata_path": str(meta)}
    # B 只信任调用方传入的 transform_constraints；goal/data_description/描述不是原始用户权威。
    prepare_execution_plan(plan, data_description="不要log变换(参考文字)", **base)
    goal_constraints = explicit_transform_constraints(plan["goal"])
    assert goal_constraints["prohibited_transform_methods"] == ["log10", "log2p1"]
    with pytest.raises(ValueError, match="original user constraint"):
        prepare_execution_plan(plan, data_profile={
            "transform_constraints": goal_constraints,
            "matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}, **base)
    with pytest.raises(ValueError, match="original user constraint"):
        prepare_execution_plan(plan, data_profile={
            "transform_constraints": explicit_transform_constraints("不重复默认log变换")}, **base)


def test_a_b_producer_list_defers_instead_of_reading_metadata_or_raw_zero(tmp_path):
    from plan.validate_tools import _statistical_parameter_errors, validate_mcp_plan
    from agent_b.preflight import prepare_execution_plan
    path, meta = table(tmp_path, ((1, 0), (2, 3)))
    pd.DataFrame({
        "Sample": ["Q1", "S1", "S2", "Q2", "Q3"],
        "Group": ["QC", "A", "B", "QC", "QC"],
        "Role": ["qc", "sample", "sample", "qc", "qc"],
        "InjectionOrder": [1, 2, 3, 4, 5],
    }).to_csv(meta, index=False)
    produced = str(tmp_path / "not_materialized")
    # 未来产物作为第一路矩阵输入，metadata 第二路；log10 对原始源本身非法。
    stats = stats_step(2, [produced, str(meta)], opls_mcp_params("log10"),
                       description="after explicit preprocessing")
    profile = {"matrix_numeric_facts": matrix_numeric_facts(path, metadata_path=meta)}
    assert profile["matrix_numeric_facts"]["all_measurements"]["n_zero"] == 1
    # A：producer 未物化 -> 数值事实 unavailable，不借用原始源的零值拒绝，也不把 metadata 当矩阵。
    deferred = bound_statistical_numeric_facts(stats, opls_mcp_params("log10"), profile,
                                               prior_outputs=[produced])
    assert deferred["status"] == "unavailable"
    assert deferred["reason"] == "producer input not materialized"
    assert not issues(deferred)
    assert not _statistical_parameter_errors(stats, profile, [produced])
    plan = {"goal": "real producer boundary",
            "steps": [qc_pipeline_step(1, path, meta, produced), stats]}
    assert not any(issue.get("type") in {"data_precondition", "statistical_parameter_contract"}
                   for issue in validate_mcp_plan(plan, profile))
    # 对照：同一 log10 直接绑定原始矩阵时确实被拒绝（拒绝源于实际数值，不是伪造的通过）。
    raw_bound = bound_statistical_numeric_facts(
        {**stats, "input_filename": [str(path), str(meta)]}, opls_mcp_params("log10"), profile)
    assert raw_bound["status"] == "verified"
    assert issues(raw_bound)
    assert any(issue.get("type") == "data_precondition"
               for issue in _statistical_parameter_errors({**stats, "input_filename": [str(path), str(meta)]},
                                                          profile))
    # B：真实 02 配方生产者，未来产物未物化 -> 显式推迟边界检查，不读原始零值、不改变换。
    execution, changes = prepare_execution_plan(plan, data_path=str(path), metadata_path=str(meta),
                                                data_profile=profile)
    assert any(change["type"] == "defer_boundary_check" and change.get("stage") == "statistical_analysis"
               for change in changes)
    assert execution["steps"][1]["tools"] == [OPLS_TOOL]
    assert execution["steps"][1]["tool_parameters"][OPLS_TOOL]["parameters"]["transform_method"] == "log10"
    assert "feature_table.csv" not in produced or not (tmp_path / "not_materialized").exists()


def test_sample_id_metadata_alias_is_supported(tmp_path):
    path, meta = table(tmp_path)
    pd.read_csv(meta).rename(columns={"Sample": "sample_id"}).to_csv(meta, index=False)
    assert matrix_numeric_facts(path, metadata_path=meta)["status"] == "verified"


def test_initial_raw_directory_cannot_borrow_unrelated_nested_csv(tmp_path, monkeypatch):
    from plan.inspect_data import statistical_numeric_facts
    raw = tmp_path / "raw"
    unrelated = raw / "other_dataset"
    unrelated.mkdir(parents=True)
    (raw / "S1.mzML").write_text("instrument acquisition")
    table(unrelated)
    def forbidden(*args, **kwargs):
        pytest.fail("initial raw directory must not invoke a numeric reader or table resolver")
    monkeypatch.setattr("src.table_contracts.matrix_numeric_facts", forbidden)
    monkeypatch.setattr("src.tools._artifact_resolve.resolve_feature_table_csv", forbidden)
    for profile in ({}, {"stage": "raw", "kinds": ["vendor_raw", "table_peak"]},
                    {"stage": "table", "kinds": ["converted_mzml", "table_peak"]},
                    {"stage": "table", "kinds": ["lcms_vendor_dir", "table_peak"]}):
        result = statistical_numeric_facts(str(raw), inspection=profile)
        assert result["matrix_numeric_facts"]["status"] == "unavailable"
