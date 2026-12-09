"""M14 方案修订模块单元测试（T14.8~T14.10，FR-A.4/A.5，D-05）。

全部测试注入假 LLM 客户端（think 返回预置 JSON），不触达真实 API；
校验注入假注册表，不加载真实 FastMCP 注册表。
"""

import json
from types import SimpleNamespace

import pytest

from src.plan_renderer import render_tasks_to_md
from src.plan_revision import PlanRevisionError, revise_plan, validate_revised_plan

# 测试用假注册表（不加载真实 FastMCP）
FAKE_REG = {
    "convert_raw_to_mzml_msconvert": {
        "name": "convert_raw_to_mzml_msconvert",
        "category": "data_conversion",
        "params": {"input_dir": {}, "output_dir": {}},
        "defaults": {},
    },
    "data_transformation_proteowizard": {
        "name": "data_transformation_proteowizard",
        "category": "data_conversion",
        "params": {"input_dir": {}, "output_dir": {}},
        "defaults": {},
    },
    "statistical_analysis_mixomics": {
        "name": "statistical_analysis_mixomics",
        "category": "statistical_analysis",
        "params": {
            "input_dir": {},
            "output_dir": {},
            "pvalue_threshold": {},
            "log2fc_threshold": {},
        },
        "defaults": {},
    },
    "spectral_annotation": {
        "name": "spectral_annotation",
        "category": "library_matching",
        "params": {"input_mgf": {}, "output_dir": {}, "min_cosine": {}},
        "defaults": {},
    },
}


class FakeLLM:
    """可编程假 LLM 客户端：按序列返回预置响应，并记录每次调用消息。"""

    def __init__(self, outputs=None, default=None):
        self.outputs = list(outputs or [])
        self.default = default
        self.calls = []
        self._idx = 0

    def think(self, messages):
        self.calls.append(messages)
        if self._idx < len(self.outputs):
            out = self.outputs[self._idx]
            self._idx += 1
            return out
        if self.default is not None:
            return self.default
        return json.dumps({"plan": []}, ensure_ascii=False)

    @property
    def last_content(self) -> str:
        return str(self.calls[-1][0]["content"])


def _sample_plan():
    """原始方案：仅含 FAKE_REG 已注册工具、参数在模板范围内。"""
    return [
        {
            "stage": "Stage 1: Format Conversion",
            "mode": "standard",
            "task": "Use data_transformation_proteowizard to convert .raw files to .mzML",
            "parameters": {},
            "expected_output": "mzML files",
            "quality_check": "mzML files exist",
        },
        {
            "stage": "Stage 2: Statistical Analysis",
            "mode": "standard",
            "task": "Use statistical_analysis_mixomics to run PLS-DA on the feature table",
            "parameters": {"pvalue_threshold": 0.05, "log2fc_threshold": 1.0},
            "expected_output": "PLS-DA scores and VIP",
            "quality_check": "VIP.csv row count > 0",
        },
    ]


def _revised_plan():
    """修订后方案：格式转换改用 msconvert（与 _sample_plan 不同）。"""
    return {
        "plan": [
            {
                "stage": "Stage 1: Format Conversion",
                "mode": "standard",
                "task": "Use convert_raw_to_mzml_msconvert to convert .raw files to .mzML",
                "parameters": {},
                "expected_output": "mzML files",
                "quality_check": "mzML files exist",
            },
            {
                "stage": "Stage 2: Statistical Analysis",
                "mode": "standard",
                "task": "Use statistical_analysis_mixomics to run PLS-DA",
                "parameters": {"pvalue_threshold": 0.05},
                "expected_output": "PLS-DA results",
                "quality_check": "VIP.csv exists",
            },
        ]
    }


def _fake_pg(**overrides):
    pg = SimpleNamespace(goal_description="LC-MS metabolomics", outputspace="/tmp/out")
    for k, v in overrides.items():
        setattr(pg, k, v)
    return pg


# ---------- T14.8 修订调用参数：原方案 + 意见 + 上下文传入 LLM ----------


class TestRevisionCallArgs:
    def test_prompt_contains_original_plan_feedback_and_context(self):
        llm = FakeLLM([json.dumps(_revised_plan(), ensure_ascii=False)])
        original = _sample_plan()
        feedback = "请改用 msconvert 做格式转换，并把 pvalue_threshold 调到 0.01"
        skill = "SCENARIO SKILL CONTEXT"
        revise_plan(
            original,
            feedback,
            llm_client=llm,
            prompt_generator=_fake_pg(),
            skill_context=skill,
            registry=FAKE_REG,
        )
        content = llm.last_content
        assert feedback in content
        assert "data_transformation_proteowizard" in content  # 原方案内容
        assert "ORIGINAL PLAN" in content
        assert skill in content
        assert "min_cosine" in content  # 模板参数约束
        assert "LC-MS metabolomics" in content  # prompt_generator goal 上下文

    def test_metadata_context_injected(self):
        llm = FakeLLM([json.dumps(_revised_plan(), ensure_ascii=False)])
        meta = {"goal": "lipidomics", "data_list": "raw/*.raw", "metadata_csv": "/data/meta.csv"}
        revise_plan(
            _sample_plan(),
            "调整统计阶段",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            metadata=meta,
            registry=FAKE_REG,
        )
        content = llm.last_content
        assert "lipidomics" in content
        assert "raw/*.raw" in content
        assert "/data/meta.csv" in content


# ---------- 正常修订路径 ----------


class TestNormalRevision:
    def test_revision_applied_and_validation_passes(self):
        llm = FakeLLM([json.dumps(_revised_plan(), ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "改用 msconvert 做格式转换",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert result["tasks"] == _revised_plan()["plan"]
        assert result["validation"]["passed"] is True
        assert result["validation"]["issues"] == []
        assert result["llm_calls"] == 1  # D-05：单 LLM，无双 LLM 交叉验证

    def test_renumbering_applied(self):
        p = _revised_plan()
        e0 = dict(p["plan"][0])
        e0["stage"] = "Stage 5: Format Conversion"
        e1 = dict(p["plan"][1])
        e1["stage"] = "Stage 9: Statistical Analysis"
        p["plan"] = [e0, e1]
        llm = FakeLLM([json.dumps(p, ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "重排阶段",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        stages = [t["stage"] for t in result["tasks"]]
        assert stages == ["Stage 1: Format Conversion", "Stage 2: Statistical Analysis"]
        assert result["validation"]["passed"] is True

    def test_t1410_loop_path_rerender(self):
        # 意见 → 修订 → 校验 → M12 重渲染；校验通过后输出与预期一致
        llm = FakeLLM([json.dumps(_revised_plan(), ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "改用 msconvert",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert result["validation"]["passed"] is True
        md = render_tasks_to_md(result["tasks"], meta={"goal": "test", "data_list": "raw"})
        assert "## Stage 1: Format Conversion" in md
        assert "convert_raw_to_mzml_msconvert" in md


# ---------- T14.9 校验拦截：非法工具 / 越界参数 / 缺字段 → 问题清单 ----------


class TestValidationIntercept:
    def test_unregistered_tool_fails(self):
        bad = _revised_plan()
        bad["plan"][0]["task"] = "Use ghost_tool to convert raw files"
        bad["plan"][0]["tool"] = "ghost_tool"
        llm = FakeLLM([json.dumps(bad, ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "换一个工具",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert result["validation"]["passed"] is False
        assert any("未注册" in issue for issue in result["validation"]["issues"])
        assert result["tasks"]  # 修订方案仍保留，供用户查看

    def test_out_of_template_param_fails(self):
        bad = _revised_plan()
        # mixOmics accepts p-values across (0, 1); 1.1 violates its actual
        # tool-specific template bound. The global 0.10 recommendation does
        # not override that broader method domain.
        bad["plan"][1]["parameters"] = {"pvalue_threshold": 1.1, "log2fc_threshold": 5.0}
        llm = FakeLLM([json.dumps(bad, ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "调大阈值",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert result["validation"]["passed"] is False
        assert any("越界" in issue for issue in result["validation"]["issues"])

    def test_missing_field_reported_not_silent(self):
        bad = _revised_plan()
        del bad["plan"][1]["task"]
        llm = FakeLLM([json.dumps(bad, ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "删掉某步骤的任务描述",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert result["validation"]["passed"] is False
        assert any("task 为空" in issue for issue in result["validation"]["issues"])

    def test_validate_revised_plan_direct_missing_stage(self):
        tasks = [
            {
                "stage": "Stage 1: Format Conversion",
                "task": "Use convert_raw_to_mzml_msconvert to convert",
                "parameters": {},
                "expected_output": "mzML",
                "quality_check": "files exist",
            },
            {
                "task": "Use spectral_annotation to annotate",  # 缺 stage
                "parameters": {},
                "expected_output": "annotations",
                "quality_check": "csv exists",
            },
        ]
        v = validate_revised_plan(tasks, registry=FAKE_REG)
        assert v["passed"] is False
        assert any("缺少 'stage' 字段" in issue for issue in v["issues"])


# ---------- 输入校验与重试 ----------


class TestInputAndRetry:
    def test_empty_feedback_raises(self):
        with pytest.raises(PlanRevisionError):
            revise_plan(
                _sample_plan(),
                "   ",
                llm_client=FakeLLM(),
                prompt_generator=_fake_pg(),
                registry=FAKE_REG,
            )

    def test_empty_original_plan_raises(self):
        with pytest.raises(PlanRevisionError):
            revise_plan(
                [],
                "修改",
                llm_client=FakeLLM(),
                prompt_generator=_fake_pg(),
                registry=FAKE_REG,
            )

    def test_retry_then_success(self):
        llm = FakeLLM(
            ["not json at all", "still garbage"],
            default=json.dumps(_revised_plan(), ensure_ascii=False),
        )
        result = revise_plan(
            _sample_plan(),
            "修订",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert len(llm.calls) == 3  # 首次 + 2 次重试
        assert result["validation"]["passed"] is True
        assert result["tasks"]

    def test_unparseable_raises_after_retries(self):
        llm = FakeLLM(["garbage", "garbage", "garbage"])
        with pytest.raises(PlanRevisionError, match="方案修订失败"):
            revise_plan(
                _sample_plan(),
                "修订",
                llm_client=llm,
                prompt_generator=_fake_pg(),
                registry=FAKE_REG,
            )
        assert len(llm.calls) == 3

    def test_none_response_raises(self):
        llm = FakeLLM([None, None, None])
        with pytest.raises(PlanRevisionError):
            revise_plan(
                _sample_plan(),
                "修订",
                llm_client=llm,
                prompt_generator=_fake_pg(),
                registry=FAKE_REG,
            )

    def test_bare_list_output_accepted(self):
        llm = FakeLLM([json.dumps(_revised_plan()["plan"], ensure_ascii=False)])
        result = revise_plan(
            _sample_plan(),
            "修订",
            llm_client=llm,
            prompt_generator=_fake_pg(),
            registry=FAKE_REG,
        )
        assert result["validation"]["passed"] is True
        assert len(result["tasks"]) == 2
