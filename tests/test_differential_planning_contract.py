"""statistics_differential_selection：规划期复用真实生产者校验，不自动修正科学值。

真实故障：计划给出 ``fc_definition="log2"``（生产者只接受 ``FC_DEFINITIONS``
的两个值），semantic/MCP 两道检查都放行，执行期必失败。

本文件的可信边界（上一轮的错误已逐项修正）：
- ``validate_plan`` / ``validate_mcp_plan`` 是真实边界；新 helper 已被接入
  ``_dispatch_plan_errors``，所以语义边界经由 ``validate_plan`` 的完整报告断言。
- 只声明 MCP 必需科学字段（省略 selection_rule/vip_threshold/vip_strict）是合法的：
  helper 从真实入口 ``select_differential_features`` 的 ``inspect.signature``
  读取默认值，且不写回计划，更不崩溃（不能出现 TypeError）。
- 缺必需字段时 helper 报告生产者自己的消息，不再抛 TypeError。
"""
import ast
import inspect
from copy import deepcopy
from pathlib import Path

import pytest

from plan import validate_tools
from src.tools.statistics.differential import feature_selection as fs

TOOL = "statistics_differential_selection"
STAGE = "differential_feature_extraction"
CHECK = "_differential_selection_errors"
PRODUCER = fs.select_differential_features


def _mcp_entry():
    return next(item for item in validate_tools._catalog()["tools"] if item["keyword"] == TOOL)


def _required_scientific():
    """catalog 声明的必需顶层字段（不含执行器托管输入）；不另抄一份。"""
    entry = _mcp_entry()
    controlled = {entry["primary_input"]["parameter"], "output_dir",
                  *(item["parameter"] for item in entry.get("additional_inputs") or [])}
    return [name for name in entry["required_parameters"] if name not in controlled]


def _legal_values():
    # 合法取值直接取生产者常量/真实入口签名，不在测试里另抄科学取值表。
    values = {
        "contrast_id": "Treatment_vs_Control",
        "contrast": "Treatment vs Control (linear intensity)",
        "fc_definition": fs.FC_DEFINITIONS[0],
        "fdr_method": "benjamini_hochberg",
        "use_fdr": True,
        "use_fc_threshold": True,
        "pvalue_threshold": 0.05,
        "padj_threshold": 0.05,
        "log2fc_threshold": 1.0,
        # 两组比较不允许 one_way_anova（那是 >=3 组规则，由执行期组数检查负责）。
        "test_method": next(name for name in fs.TEST_METHODS if name != "one_way_anova"),
    }
    # 覆盖 catalog 声明的全部必需科学字段：清单漂移时测试直接失败而不是漏测。
    assert set(values) == set(_required_scientific()), (
        set(values) ^ set(_required_scientific()))
    return values


def _plan(**overrides):
    """只声明 MCP 必需科学字段 + 托管输入；可选字段默认省略（真实合法用法）。"""
    values = {
        "input_dir": "upstream_features",
        "output_dir": "output",
        "metadata_csv": "metadata.csv",
        **_legal_values(),
        **overrides,
    }
    return {"goal": "Check differential selection parameters", "steps": [{
        "step_number": 1, "stage": STAGE, "tools": [TOOL],
        "input_filename": ["upstream_features", "metadata.csv"], "output_filename": "output",
        "tool_parameters": {TOOL: values},
    }]}


def _notes(errors, step=1):
    return [row["note"] for row in errors if row.get("step") == step]


def _helper_notes(plan):
    return _notes(getattr(validate_tools, CHECK)(plan))


def _dispatch_notes(plan):
    # 语义边界：_dispatch_plan_errors 现在已接入新 helper。
    return _notes(validate_tools._dispatch_plan_errors(plan))


def _semantic_notes(plan):
    return _notes(validate_tools.validate_plan(deepcopy(plan)))


def _mcp_notes(plan):
    # to_mcp_plan 会做真实 MCP 绑定转换；这里直接喂已验证的编译计划形态。
    return _notes(validate_tools.validate_mcp_plan(deepcopy(plan)))


# ── AC-1：真实非法值在两道边界提前报错，合法请求不崩溃 ──────────────────────
def test_semantic_boundary_reports_invalid_fc_definition_and_keeps_plan():
    plan = _plan(fc_definition="log2")
    before = deepcopy(plan)
    expected = f"fc_definition must be one of {fs.FC_DEFINITIONS}; got 'log2'"
    # 语义边界 = validate_plan；它内部调用 _dispatch_plan_errors（已接入 helper）。
    assert expected in _semantic_notes(plan)
    assert expected in _dispatch_notes(plan)
    assert plan == before


def test_mcp_boundary_reports_invalid_fc_definition_and_keeps_plan():
    plan = _plan(fc_definition="log2")
    before = deepcopy(plan)
    expected = f"fc_definition must be one of {fs.FC_DEFINITIONS}; got 'log2'"
    assert expected in _mcp_notes(plan)
    assert plan == before


@pytest.mark.parametrize("fc_definition", list(fs.FC_DEFINITIONS))
def test_both_legal_fc_definitions_do_not_trigger_this_check(fc_definition):
    plan = _plan(fc_definition=fc_definition)
    assert _helper_notes(deepcopy(plan)) == []
    for notes in (_dispatch_notes(deepcopy(plan)), _semantic_notes(deepcopy(plan)),
                  _mcp_notes(deepcopy(plan))):
        # 其他检查可能报别的 plan 错误；本检查不得拒绝合法 fc_definition。
        assert not any("fc_definition must be one of" in note for note in notes), notes


def test_omitted_optional_fields_use_real_entry_defaults_without_type_error():
    """AC-1/AC-2：只给必需科学字段是真实合法用法；不得抛 TypeError，也不得写回。"""
    plan = _plan()  # 未给 selection_rule / vip_threshold / vip_strict
    assert not {"selection_rule", "vip_threshold", "vip_strict"} & set(
        plan["steps"][0]["tool_parameters"][TOOL])
    before = deepcopy(plan)
    # 历史上这里抛 TypeError: missing selection_rule/vip_threshold/vip_strict。
    assert _helper_notes(plan) == []
    defaults = {name: inspect.signature(PRODUCER).parameters[name].default
                for name in ("selection_rule", "vip_threshold", "vip_strict")}
    assert defaults == {"selection_rule": "statistics", "vip_threshold": 1.0, "vip_strict": False}
    assert plan == before  # 默认值只用于临时调用，不写回计划


def test_real_entry_defaults_are_what_makes_the_call_legal(monkeypatch):
    """证明 helper 用真实入口默认值补齐临时调用；去掉默认应立即暴露。"""
    seen = {}
    from functools import wraps
    original = fs._validate_request
    monkeypatch.setattr(fs, "_validate_request", wraps(original)(lambda **kwargs: seen.update(kwargs)))
    assert _helper_notes(_plan()) == []
    assert seen["selection_rule"] == "statistics"
    assert seen["vip_threshold"] == 1.0 and seen["vip_strict"] is False
    # 计划中显式给出的值永远优先于默认。
    seen.clear()
    assert _helper_notes(_plan(selection_rule="statistics_and_vip")) == []
    assert seen["selection_rule"] == "statistics_and_vip"


# ── AC-2：缺必需字段由既有 required 检查报告，helper 不崩溃也不重复 ─────────
@pytest.mark.parametrize("field", _required_scientific())
def test_missing_required_field_is_reported_by_existing_check_not_crashing(field):
    values = _legal_values()
    del values[field]
    plan = _plan()
    del plan["steps"][0]["tool_parameters"][TOOL][field]
    before = deepcopy(plan)
    required_word = "explicit scientific parameters required"
    # 既有 required 检查（_dispatch_plan_errors）负责该错误。
    dispatch = [row for row in validate_tools._dispatch_plan_errors(deepcopy(plan))
                if required_word in row["note"]]
    assert dispatch and field in dispatch[0]["note"], [row["note"] for row in dispatch]
    # helper 不重复报告、不抛 TypeError（历史故障点）。
    assert any(required_word in note for note in _helper_notes(plan))
    # 真实边界只报错、不崩溃。
    semantic = _semantic_notes(plan)
    assert semantic and all("TypeError" not in note for note in semantic)
    same = [row for row in validate_tools.validate_plan(deepcopy(plan))
            if required_word in row["note"]]
    assert len(same) == 1, [row["note"] for row in same]  # 恰好一条，不重复
    assert plan == before


def test_callable_fields_are_completed_from_real_entry_defaults():
    """临时调用用真实入口默认补齐（不硬编码），显式值优先，计划不被写回。"""
    source = Path(validate_tools.__file__).read_text(encoding="utf-8")
    functions = {node.name: node for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.FunctionDef)}
    body = ast.unparse(functions[CHECK])
    assert "inspect.signature(producer)" in body
    defaults = inspect.signature(PRODUCER).parameters
    assert defaults["selection_rule"].default == "statistics"
    assert defaults["vip_threshold"].default == 1.0
    assert defaults["vip_strict"].default is False
    # 没有硬编码这些默认值：只出现常量引用，不出现字面量。
    literals = [node.value for node in ast.walk(functions[CHECK])
                if isinstance(node, ast.Constant)]
    assert not any(type(value) is str and value == "statistics" for value in literals)
    assert not any(type(value) is float and value == 1.0 for value in literals)
    assert not any(type(value) is bool and value is False for value in literals)


def test_missing_optional_field_never_requires_explicit_value():
    """可选字段缺失不是错误：真实入口有默认值。"""
    for field in ("selection_rule", "vip_threshold", "vip_strict"):
        values = _legal_values()
        assert field not in values
        assert _helper_notes(_plan(**values)) == []


def test_validator_is_not_called_for_absent_required_fields(monkeypatch):
    """缺失必需字段时直接交既有检查，不调用纯 validator（因此不会 TypeError）。"""
    calls = []
    # 记录调用，但不转调真实 validator：转调会在测试自身复现 TypeError 假象。
    from functools import wraps
    original = fs._validate_request
    monkeypatch.setattr(fs, "_validate_request", wraps(original)(lambda **kwargs: calls.append(dict(kwargs))))
    values = _legal_values()
    del values["fc_definition"]
    plan = _plan()
    del plan["steps"][0]["tool_parameters"][TOOL]["fc_definition"]
    assert any("required" in note for note in _helper_notes(plan))
    assert calls == []
    # 字段齐全时才调用，且用真实入口默认补齐可选字段、显式值优先。
    calls.clear()
    assert _helper_notes(_plan()) == []
    assert calls and calls[0]["selection_rule"] == "statistics"
    calls.clear()
    assert _helper_notes(_plan(selection_rule="statistics_and_vip")) == []
    assert calls[0]["selection_rule"] == "statistics_and_vip"


def test_only_value_error_is_caught(monkeypatch):
    """只捕获 ValueError：TypeError 说明接线错误，必须暴露而不是伪装成计划错误。"""
    def broken(**kwargs):
        raise TypeError("wiring")

    from functools import wraps
    monkeypatch.setattr(fs, "_validate_request", wraps(fs._validate_request)(broken))
    with pytest.raises(TypeError):
        getattr(validate_tools, CHECK)(_plan())


# ── AC-3：非法科学值报告、合法请求通过 ─────────────────────────────────────
@pytest.mark.parametrize("overrides,needle", [
    ({"use_fdr": True, "fdr_method": "none"}, "use_fdr and fdr_method disagree"),
    ({"use_fdr": False, "fdr_method": "benjamini_hochberg"}, "use_fdr and fdr_method disagree"),
    ({"test_method": "t"}, "test_method must be one of"),
    ({"selection_rule": "statistics_and_vip_or_nothing"}, "selection_rule must be one of"),
    ({"fdr_method": "bonferroni"}, "fdr_method must be one of"),
    ({"pvalue_threshold": 1.5}, "pvalue_threshold must be an explicit threshold in (0, 1]"),
    ({"padj_threshold": 0}, "padj_threshold must be an explicit threshold in (0, 1]"),
    ({"log2fc_threshold": -0.5}, "log2fc_threshold must be an explicit non-negative threshold"),
    ({"use_fc_threshold": "yes"}, "use_fc_threshold must be an explicit True/False"),
    ({"selection_rule": "statistics_and_vip", "vip_strict": "false"}, "vip_strict must be a bool"),
    ({"selection_rule": "statistics_and_vip", "vip_threshold": "1.0"}, "vip_threshold must be numeric"),
])
def test_invalid_scientific_values_are_reported_not_rewritten(overrides, needle):
    plan = _plan(**overrides)
    before = deepcopy(plan)
    assert any(needle in note for note in _helper_notes(plan)), _helper_notes(plan)
    assert any(needle in note for note in _semantic_notes(plan)), _semantic_notes(plan)
    assert plan == before


@pytest.mark.parametrize("overrides", [
    {},
    {"fc_definition": "difference_of_transformed_means"},
    {"use_fdr": False, "fdr_method": "none"},
    {"selection_rule": "statistics_and_vip", "vip_threshold": 1.2, "vip_strict": True},
    {"test_method": "mannwhitney_u"},
])
def test_legal_requests_pass_this_check(overrides):
    plan = _plan(**overrides)
    before = deepcopy(plan)
    assert _helper_notes(plan) == []
    assert not [row for row in validate_tools._dispatch_plan_errors(plan)
                if row.get("type") == "dispatch_contract"]
    assert plan == before


# ── AC-2/AC-4：复用方式、不改计划、无新入口 ────────────────────────────────
def test_constants_and_pure_validator_are_the_single_source():
    source = Path(validate_tools.__file__).read_text(encoding="utf-8")
    functions = {node.name: node for node in ast.walk(ast.parse(source))
                 if isinstance(node, ast.FunctionDef)}
    body = ast.unparse(functions[CHECK])
    assert "from src.tools.statistics.differential import feature_selection" in body
    assert "feature_selection._validate_request" in body
    # 规划层不复制科学取值，也不硬编码可选字段默认值。
    for literal in (*fs.FC_DEFINITIONS, *fs.TEST_METHODS, *fs.SELECTION_RULES):
        constants = [n.value for n in ast.walk(functions[CHECK]) if isinstance(n, ast.Constant)]
        assert literal not in constants
    assert "inspect.signature(producer)" in body
    assert "import pandas" not in body and "import numpy" not in body


def test_no_mcp_entry_or_parameters_contract_added():
    entry = _mcp_entry()
    assert entry["mcp_tools"] == [TOOL]
    assert "dispatch" not in entry
    assert "parameters" not in (entry.get("required_parameters") or [])
    assert "parameters" not in inspect.signature(PRODUCER).parameters


# ── A 提示：扁平工具的权威枚举必须真实出现在目录上下文里 ───────────────────
def _catalog_text(monkeypatch, tmp_path):
    from plan import runtime_capabilities
    from plan.planner import Planner

    monkeypatch.setattr(runtime_capabilities, "inspect_candidates", lambda _names: {})
    monkeypatch.setattr(Planner, "_reference_library_ctx", lambda self: "")
    planner = Planner.__new__(Planner)
    from plan.inspect_data import metadata_facts
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\nS1,A,sample\nQ1,QC,qc\n")
    planner._data_profile = {"stage": "converted", "kinds": ["converted_mzml"], **metadata_facts(str(metadata))}
    return planner._tool_catalog_ctx()


def test_planner_shows_enums_for_flat_producer(monkeypatch, tmp_path):
    text = _catalog_text(monkeypatch, tmp_path)
    hint_lines = [line for line in text.splitlines()
                  if "statistics_differential_selection 顶层参数取值" in line]
    assert hint_lines, "扁平签名的统计筛选工具必须在提示中展示权威枚举"
    hint = hint_lines[0]
    for value in fs.FC_DEFINITIONS:
        assert value in hint
    for value in fs.FDR_METHODS:
        assert value in hint
    for value in fs.TEST_METHODS:
        assert value in hint
    for value in fs.SELECTION_RULES:
        assert value in hint
    assert "use_fdr=true 时必须 fdr_method=benjamini_hochberg" in hint
    # 不能宣称所有字段都必须显式（真实入口对可选字段有默认值）。
    assert "全部字段必须显式" not in hint
    assert "省略即用该默认" in hint


def test_planner_hint_is_empty_for_other_producers():
    from plan.planner import _producer_enum_hint

    assert _producer_enum_hint("identification_cfmid") == ""
    assert _producer_enum_hint("ms_preprocessing_xcms") == ""
    assert _producer_enum_hint(TOOL) != ""


@pytest.mark.parametrize("defect", ["missing", "future", "wrong_tool", "wrong_contrast"])
def test_explicit_vip_input_requires_matching_preceding_model(defect):
    plan = _plan(selection_rule="statistics_and_vip", vip_input_dir="artifact://model")
    selection = plan["steps"][0]
    selection["step_number"] = 2
    model = {"step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
             "input_filename": "upstream_features", "output_filename": "model",
             "tool_parameters": {"statistics_supervised_pls_da": {"parameters": {"contrast_id": "Treatment_vs_Control"}}}}
    if defect == "missing":
        selection["tool_parameters"][TOOL].pop("vip_input_dir")
    elif defect == "wrong_tool":
        model["tools"] = ["statistics_unsupervised_pca"]
    elif defect == "wrong_contrast":
        model["tool_parameters"][model["tools"][0]]["parameters"]["contrast_id"] = "Other"
    plan["steps"] = [selection, model] if defect == "future" else [model, selection]
    assert any("VIP" in row["note"] for row in validate_tools._auxiliary_input_errors(plan))


def test_explicit_vip_input_accepts_matching_model_and_keeps_parameters():
    from copy import deepcopy
    plan = _plan(selection_rule="statistics_and_vip", vip_input_dir="artifact://model")
    selection = plan["steps"][0]
    selection["step_number"] = 2
    model = {"step_number": 1, "tools": ["statistics_supervised_pls_da"], "output_filename": "model",
             "tool_parameters": {"statistics_supervised_pls_da": {"parameters": {"contrast_id": "Treatment_vs_Control"}}}}
    plan["steps"] = [model, selection]
    before = deepcopy(plan)
    assert validate_tools._auxiliary_input_errors(plan) == []
    assert before == plan


def test_explicit_vip_default_output_alias_is_not_counted_twice():
    plan = _plan(selection_rule="statistics_and_vip", vip_input_dir="artifact://__step_1_tool_1")
    selection = plan["steps"][0]
    selection["step_number"] = 2
    model = {"step_number": 1, "tools": ["statistics_supervised_pls_da"],
        "output_filename": "__step_1_tool_1", "tool_parameters": {
        "statistics_supervised_pls_da": {"parameters": {"contrast_id": "Treatment_vs_Control"}}}}
    plan["steps"] = [model, selection]
    assert validate_tools._auxiliary_input_errors(plan) == []
