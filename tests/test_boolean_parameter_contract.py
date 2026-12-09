"""A fractional presence threshold must not pass as a kNN boolean switch."""

import pytest

from plan import type_repair, validate_tools
from plan.param_domains import check_value_type
from plan.planner import Planner


@pytest.mark.parametrize("value", [True, False, 0, 1, 0.0, 1.0, "true", "FALSE", "yes", "off"])
def test_boolean_values_accepted_by_mcp_remain_accepted(value):
    assert check_value_type({"type": "boolean"}, value, param="presence_filter") is None


@pytest.mark.parametrize("value", [0.5, 2, "auto", [], {}, None])
def test_invalid_boolean_is_rejected_before_execution(value):
    error = check_value_type({"type": "boolean"}, value, param="presence_filter")
    assert error is not None and "presence_filter" in error


def test_nullable_boolean_keeps_null_and_rejects_fraction():
    schema = {"anyOf": [{"type": "boolean"}, {"type": "null"}]}
    assert check_value_type(schema, None) is None
    assert check_value_type(schema, 0.5) is not None


def test_fractional_switch_is_not_replaced_with_default_and_cannot_compile():
    tool = "pre_statistics_qc_pipeline"
    step = {"step_number": 4, "stage": "statistical_analysis", "description": "impute",
            "tools": [tool], "input_filename": "features", "output_filename": "imputed",
            "tool_parameters": {tool: {"presence_filter": 0.5, "min_presence": 0.8}}}
    changes = type_repair.sanitize_tool_parameters([step])
    assert step["tool_parameters"][tool]["presence_filter"] == 0.5
    assert not any(item["type"] == "coerce_parameter_types" for item in changes)
    with pytest.raises(validate_tools.UnsupportedToolParameterError, match="presence_filter"):
        validate_tools.to_mcp_plan({"goal": "impute missing values", "steps": [step]})


def test_planner_lists_boolean_type_alongside_switch_name(tmp_path):
    from plan.inspect_data import metadata_facts

    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group,SampleType\nS1,A,sample\nQ1,QC,qc\n")
    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "table", "kinds": ["table_peak"],
                             **metadata_facts(str(metadata))}
    context = planner._tool_catalog_ctx()
    assert "presence_filter（类型: boolean" in context
