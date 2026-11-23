"""M12 方案渲染模块单元测试（T12.7 / T12.8 + FR-C.1 / FR-C.3 round-trip）。

覆盖：全字段 round-trip 语义一致、字段完整性与顺序、多行任务保留、
可选字段边界（`- 文献:` / `- 输入:` / `- 输出:`）、阶段序号与 stage 名
前缀归一化、顶层元信息（日期默认/显式）、参数 JSON 序列化对称、空方案报错。
"""

import datetime
import re

import pytest

from src.plan_parser import parse_md_plan
from src.plan_renderer import render_tasks_to_md


def _strip_stage_prefix(raw: str) -> str:
    """模拟渲染器的 stage 名归一化：去掉 "Stage N:" 前缀。"""
    return re.sub(r"^Stage\s+\d+\s*[:.\-—–]\s*", "", str(raw), flags=re.IGNORECASE)


# 代表性 3 阶段全字段方案（T12.7）
FULL_TASKS = [
    {
        "stage": "Format Conversion",
        "mode": "standard",
        "literature_source": "PMID: 111",
        "task": (
            "Use convert_raw_to_mzml_msconvert to convert raw files\n"
            "保持 profile 质谱采集\n"
            "输出 mzML 文件"
        ),
        "parameters": {"peak_picking": True, "min_mz": 100.5},
        "expected_output": "每个 raw 对应一个 mzML 文件",
        "quality_check": "所有 mzML 非空且文件数匹配",
        "tool": "convert_raw_to_mzml_msconvert",
        "input": "inputspace/raw",
        "output": "outputspace/data_conversion/convert_raw_to_mzml_msconvert",
    },
    {
        "stage": "Stage 3: Peak Detection",
        "mode": "literature",
        "literature_source": "PMID: 222",
        "task": "Use data_preprocessing_xcms 做峰检测与分组",
        "parameters": {"snthresh": 10, "bw": 5, "prefilter": [3, 100]},
        "expected_output": "feature_table.csv ≥100 行",
        "quality_check": "feature_table.csv 存在且行数满足",
    },
    {
        "stage": "Statistical Analysis",
        "mode": "comparison",
        "task": "Use statistical_analysis_mixomics 比较两组差异",
        "parameters": {"seed": 123},
        "expected_output": "差异代谢物列表",
        "quality_check": "p<0.05 的化合物至少 5 个",
    },
]

EXPECTED_TOOLS = [
    "convert_raw_to_mzml_msconvert",
    "data_preprocessing_xcms",
    "statistical_analysis_mixomics",
]


class TestRenderTasksToMd:
    def test_empty_tasks_raises(self):
        """空方案列表必须报错（决策：ValueError("方案为空")）。"""
        with pytest.raises(ValueError, match="方案为空"):
            render_tasks_to_md([])

    def test_top_level_meta_lines(self):
        """顶层 `# 分析方案` + 目标/数据/日期 三行元信息。"""
        md = render_tasks_to_md(FULL_TASKS, meta={"goal": "非靶向代谢组学", "data_list": "inputspace/raw"})
        assert md.startswith("# 分析方案\n")
        assert "- 目标: 非靶向代谢组学\n" in md
        assert "- 数据: inputspace/raw\n" in md
        assert re.search(r"- 日期: \d{4}-\d{2}-\d{2}\n", md)

    def test_meta_default_date_is_today(self):
        """meta 未给日期时用当天 YYYY-MM-DD。"""
        md = render_tasks_to_md([FULL_TASKS[0]], meta={"goal": "g", "data_list": "d"})
        today = datetime.date.today().isoformat()
        assert f"- 日期: {today}" in md

    def test_meta_explicit_date_and_goal_description(self):
        """显式日期 / `goal_description` 键均被采用。"""
        md = render_tasks_to_md(
            [FULL_TASKS[0]],
            meta={"goal_description": "差异代谢物分析", "data_list": "data", "date": "2026-08-06"},
        )
        assert "- 目标: 差异代谢物分析" in md
        assert "- 日期: 2026-08-06" in md

    def test_meta_none_defaults(self):
        """meta=None 时目标/数据为空，日期为当天。"""
        md = render_tasks_to_md([FULL_TASKS[0]])
        assert "- 目标: " in md
        assert "- 数据: " in md
        assert f"- 日期: {datetime.date.today().isoformat()}" in md


class TestFieldCompleteness:
    def test_all_fr_c1_fields_present_in_order(self):
        """全字段任务的 md 必须含 FR-C.1 全部字段名且顺序一致。"""
        md = render_tasks_to_md([FULL_TASKS[0]])
        fields = [
            "- 任务:",
            "- 工具:",
            "- 参数:",
            "- 输入:",
            "- 输出:",
            "- 预期输出:",
            "- 质检:",
            "- 模式:",
            "- 文献:",
        ]
        for f in fields:
            assert f in md, f"缺失字段: {f}"
        idx = [md.index(f) for f in fields]
        assert idx == sorted(idx), "字段顺序与 FR-C.1 不一致"

    def test_literature_omitted_when_falsy(self):
        """`- 文献:` 在 literature_source 为空/缺失时不输出（T12.4 边界）。"""
        md = render_tasks_to_md([FULL_TASKS[2]])  # 无 literature_source
        assert "- 文献:" not in md
        md_none = render_tasks_to_md([{**FULL_TASKS[2], "literature_source": None}])
        assert "- 文献:" not in md_none

    def test_literature_present_when_truthy(self):
        """`- 文献:` 仅当 literature_source 为真时输出。"""
        md = render_tasks_to_md([FULL_TASKS[0]])
        assert "- 文献: PMID: 111" in md

    def test_input_output_omitted_when_missing(self):
        """JSON 方案缺 input/output 时不输出 `- 输入:` / `- 输出:`。"""
        md = render_tasks_to_md([FULL_TASKS[2]])  # 无 input/output
        assert "- 输入:" not in md
        assert "- 输出:" not in md

    def test_empty_parameters_still_emitted(self):
        """空 dict 参数仍输出 `- 参数: {}`。"""
        task = {"stage": "X", "task": "Use msconvert", "parameters": {}}
        md = render_tasks_to_md([task])
        assert "- 参数: {}" in md


class TestMultilineTask:
    def test_multiline_preserved_verbatim(self):
        """3+ 行任务文本在 md 与原任务中均逐字保留（T12.8）。"""
        task = FULL_TASKS[0]
        md = render_tasks_to_md([task])
        assert (
            "- 任务: Use convert_raw_to_mzml_msconvert to convert raw files\n"
            "保持 profile 质谱采集\n"
            "输出 mzML 文件"
        ) in md
        stages = parse_md_plan(md)
        assert stages[0].task == task["task"]

    def test_multiline_round_trip_via_parse(self):
        """多行任务经 parse_md_plan 回读不折损。"""
        tasks = [{"stage": "S1", "task": "line one\nline two\nline three", "parameters": {}}]
        md = render_tasks_to_md(tasks)
        stages = parse_md_plan(md)
        assert stages[0].task == "line one\nline two\nline three"


class TestStageNumbering:
    def test_numbering_from_1_and_prefix_normalization(self):
        """序号从 1 递增；stage 名含/不含 "Stage N:" 前缀均归一化。"""
        tasks = [
            {"stage": "Format Conversion", "task": "Use msconvert", "parameters": {}},
            {"stage": "Stage 1: Peak Detection", "task": "Use xcms", "parameters": {}},
            {"stage": "Stage 5: Statistical", "task": "Use mixomics", "parameters": {}},
        ]
        md = render_tasks_to_md(tasks)
        assert "## Stage 1: Format Conversion" in md
        assert "## Stage 2: Peak Detection" in md
        assert "## Stage 3: Statistical" in md
        stages = parse_md_plan(md)
        assert [s.stage for s in stages] == [
            "Stage 1: Format Conversion",
            "Stage 2: Peak Detection",
            "Stage 3: Statistical",
        ]


class TestToolExtraction:
    def test_explicit_tool_field_used(self):
        """显式 tool 字段优先，且经归一化后与 parse 回读一致。"""
        md = render_tasks_to_md([FULL_TASKS[0]])
        assert "- 工具: convert_raw_to_mzml_msconvert" in md
        stages = parse_md_plan(md)
        assert stages[0].tool == "convert_raw_to_mzml_msconvert"

    def test_explicit_tool_with_chinese_annotation_normalized(self):
        """显式 tool 含中文注解时归一化为规范工具名。"""
        task = {
            "stage": "X",
            "task": "转换格式",
            "tool": "msconvert (数据转换)",
            "parameters": {},
        }
        md = render_tasks_to_md([task])
        assert "- 工具: msconvert" in md
        assert parse_md_plan(md)[0].tool == "msconvert"

    def test_use_token_from_task(self):
        """无显式 tool 时从任务文本取 "Use <tool>" 后的 token。"""
        md = render_tasks_to_md([FULL_TASKS[1]])
        assert "- 工具: data_preprocessing_xcms" in md
        assert parse_md_plan(md)[0].tool == "data_preprocessing_xcms"

    def test_no_tool_emits_empty(self):
        """任务文本无英文标识符时 `- 工具:` 留空。"""
        task = {"stage": "X", "task": "对特征表执行统计检验", "parameters": {}}
        md = render_tasks_to_md([task])
        assert "- 工具: " in md
        assert parse_md_plan(md)[0].tool is None


class TestParameters:
    def test_json_serialization_round_trip(self):
        """嵌套参数经 JSON 序列化（ensure_ascii=False）可被解析端回读。"""
        params = {"min_cosine": 0.7, "nested": {"a": [1, 2], "b": "值"}, "flag": True}
        task = {"stage": "X", "task": "Use molecular_networking_gnps", "parameters": params}
        md = render_tasks_to_md([task])
        # 序列化段含中文原样（ensure_ascii=False）
        assert '"b": "值"' in md
        stages = parse_md_plan(md)
        assert stages[0].parameters == params

    def test_non_dict_parameters_default_empty(self):
        """非 dict 参数兜底为空 dict。"""
        task = {"stage": "X", "task": "Use msconvert", "parameters": "oops"}
        md = render_tasks_to_md([task])
        assert "- 参数: {}" in md


class TestRoundTrip:
    def test_full_round_trip_semantic_equivalence(self):
        """JSON tasks → md → parse_md_plan：全字段语义一致（FR-C.3）。"""
        md = render_tasks_to_md(FULL_TASKS, meta={"goal": "g", "data_list": "d"})
        stages = parse_md_plan(md)
        assert len(stages) == len(FULL_TASKS)
        for i, (inp, st, expected_tool) in enumerate(zip(FULL_TASKS, stages, EXPECTED_TOOLS), start=1):
            assert st.stage == f"Stage {i}: {_strip_stage_prefix(inp['stage'])}"
            assert st.task == inp["task"]
            assert st.tool == expected_tool
            assert st.parameters == inp["parameters"]
            assert st.expected_output == inp["expected_output"]
            assert st.quality_check == inp["quality_check"]
            assert st.mode == inp["mode"]
            assert st.literature_source == inp.get("literature_source")
            assert st.input == inp.get("input")
            assert st.output == inp.get("output")

    def test_stage_splits_on_blank_line_ok(self):
        """元信息与首个 `##` 小节间有空白行；各小节前有空白行。"""
        md = render_tasks_to_md(FULL_TASKS, meta={"goal": "g", "data_list": "d"})
        assert md.index("## Stage 1:") > md.index("- 日期:")
        assert "\n\n## Stage 1:" in md
        assert "\n\n## Stage 2:" in md
        assert "\n\n## Stage 3:" in md
