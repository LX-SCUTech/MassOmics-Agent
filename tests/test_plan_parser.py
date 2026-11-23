"""M2 方案解析模块单元测试（T2.9 / T2.10 / T2.11）。"""

import json

import pytest

from src.plan_parser import (
    Stage,
    load_json_plan,
    parse_md_plan,
    parse_plan,
)


class TestLoadJsonPlan:
    def test_valid_list(self):
        plan = [{"stage": "Stage 1: Format", "task": "Use msconvert", "parameters": {"a": 1}}]
        stages = load_json_plan(plan)
        assert len(stages) == 1
        assert stages[0].stage == "Stage 1: Format"
        assert stages[0].mode == "standard"  # 缺省补齐
        assert stages[0].parameters == {"a": 1}

    def test_wrapped_plan(self):
        plan = {"plan": [{"stage": "Stage 1", "task": "x"}]}
        stages = load_json_plan(plan)
        assert len(stages) == 1

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="方案为空"):
            load_json_plan([])

    def test_not_list_raises(self):
        with pytest.raises(ValueError, match="阶段列表"):
            load_json_plan({"stage": "x"})

    def test_missing_stage_field_raises(self):
        with pytest.raises(ValueError, match="缺少 'stage'"):
            load_json_plan([{"task": "no stage"}])

    def test_bad_parameters_type_raises(self):
        with pytest.raises(ValueError, match="parameters 必须是 dict"):
            load_json_plan([{"stage": "S", "parameters": "oops"}])

    def test_literature_source_and_extra_preserved(self):
        plan = [{
            "stage": "Stage 1",
            "mode": "literature",
            "literature_source": "PMID: 123",
            "task": "Use msconvert",
            "custom_field": "keep me",
        }]
        st = load_json_plan(plan)[0]
        d = st.to_dict()
        assert d["literature_source"] == "PMID: 123"
        assert d["custom_field"] == "keep me"


class TestParseMdPlan:
    MD = """# 分析方案
- 目标: 非靶向代谢组学分析
- 输入数据: inputspace/raw
- 日期: 2026-08-06

## Stage 1: 格式转换
- 工具: msconvert (数据转换)
- 输入: inputspace/raw
- 输出: outputspace/run_1/data_conversion/msconvert
- 参数: {"polarity": "positive", "ppm": 10}
- 预期输出: 每个 raw 一个 mzML
- 质检: 所有 mzML 非空

## Stage 2: 峰检测
- 工具: data_preprocessing_xcms
- 参数: snthresh=10, bw=5, prefilter=[3, 100]
- 预期输出: feature_table.csv ≥100 行
- 质检: feature_table.csv 存在且 ≥100 行
"""

    def test_meta_and_two_stages(self):
        stages = parse_md_plan(self.MD)
        assert len(stages) == 2
        assert stages[0].stage.startswith("Stage 1")
        assert stages[0].tool == "msconvert"
        assert stages[0].parameters == {"polarity": "positive", "ppm": 10}
        assert stages[0].input == "inputspace/raw"
        assert stages[0].quality_check == "所有 mzML 非空"
        # 顶层元信息透传
        assert stages[0].extra.get("plan_meta", {}).get("目标") == "非靶向代谢组学分析"

    def test_loose_param_mode(self):
        stages = parse_md_plan(self.MD)
        p = stages[1].parameters
        assert p["snthresh"] == 10
        assert p["bw"] == 5
        assert p["prefilter"] == [3, 100]

    def test_missing_fields_tolerated(self):
        md = "## Stage 1: 空\n- 工具: convert_raw_to_mzml_msconvert\n"
        stages = parse_md_plan(md)
        assert len(stages) == 1
        assert stages[0].tool == "convert_raw_to_mzml_msconvert"
        assert stages[0].expected_output == ""
        assert stages[0].parameters == {}

    def test_invalid_param_falls_back_empty(self):
        md = "## Stage 1: X\n- 参数: {not valid json and no equals\n"
        stages = parse_md_plan(md)
        assert stages[0].parameters == {}

    def test_chinese_only_tool_empty(self):
        md = "## Stage 1: X\n- 工具: 数据转换\n"
        stages = parse_md_plan(md)
        assert stages[0].tool is None

    def test_empty_raises(self):
        with pytest.raises(ValueError, match="方案为空"):
            parse_md_plan("")

    def test_no_stage_section_raises(self):
        with pytest.raises(ValueError, match="没有 `## Stage"):
            parse_md_plan("# 分析方案\n- 目标: x\n")


class TestParsePlan:
    def test_dict_input(self):
        stages = parse_plan([{"stage": "Stage 1", "task": "x"}])
        assert len(stages) == 1

    def test_json_file(self, tmp_path):
        plan = [{"stage": "Stage 1", "task": "Use msconvert"}]
        f = tmp_path / "plan.json"
        f.write_text(json.dumps(plan), encoding="utf-8")
        stages = parse_plan(str(f))
        assert len(stages) == 1

    def test_md_file(self, tmp_path):
        f = tmp_path / "plan.md"
        f.write_text("## Stage 1: X\n- 工具: msconvert\n", encoding="utf-8")
        stages = parse_plan(str(f))
        assert stages[0].tool == "msconvert"

    def test_md_text(self):
        stages = parse_plan("## Stage 1: X\n- 工具: msconvert\n")
        assert stages[0].tool == "msconvert"

    def test_roundtrip_json(self):
        plan = [{
            "stage": "Stage 1: Format Conversion",
            "mode": "literature",
            "literature_source": "PMID: 1",
            "task": "Use convert_raw_to_mzml_msconvert to convert",
            "parameters": {"input_dir": "/x", "output_dir": "/y"},
            "expected_output": "mzML files",
            "quality_check": "non-empty",
        }]
        stages = load_json_plan(plan)
        assert [s.to_dict() for s in stages] == plan


class TestStage:
    def test_to_dict_excludes_empty(self):
        st = Stage(stage="Stage 1")
        d = st.to_dict()
        assert d == {"stage": "Stage 1", "mode": "standard", "task": "", "parameters": {}}
