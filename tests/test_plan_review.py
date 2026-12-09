"""M13 审核门模块单元测试（T13.13/T13.14 + FR-A.2/A.3/A.5/A.6/A.7/A.9）。

覆盖：
- 五条命令路径：同意/approve、任意修改意见、编辑/edit、取消/abort、帮助/help；
- 取消二次确认（确认生效 / 撤回后继续）；
- 留痕完整性：多轮修订后 plan_review_log.json 可完整回溯（rounds/action 序列/final.outcome）；
- 编辑提交后程序化校验拒绝路径（FR-A.5/A.9）：非法工具 / 越界参数 / 损坏 md → 明确错误。

全部 mock stdin（注入 input_fn）与 LLM（注入假 llm_client）与编辑函数（注入 edit_fn），
不触达真实 API / 终端。
"""

import json
import os
from types import SimpleNamespace

from src.plan_review import (
    ReviewLog,
    render_and_save_plan,
    run_review_gate,
    validate_edited_md,
)

# 测试用假注册表（不加载真实 FastMCP，仿 test_plan_revision.FAKE_REG）
FAKE_REG = {
    "data_transformation_proteowizard": {
        "name": "data_transformation_proteowizard",
        "category": "data_conversion",
        "params": {"input_dir": {}, "output_dir": {}},
        "defaults": {},
    },
    "convert_raw_to_mzml_msconvert": {
        "name": "convert_raw_to_mzml_msconvert",
        "category": "data_conversion",
        "params": {"input_dir": {}, "output_dir": {}},
        "defaults": {},
    },
    "statistical_analysis_mixomics": {
        "name": "statistical_analysis_mixomics",
        "category": "statistical_analysis",
        "params": {"input_dir": {}, "output_dir": {}, "pvalue_threshold": {}, "log2fc_threshold": {}},
        "defaults": {},
    },
}


def _sample_tasks():
    """原始方案：仅 FAKE_REG 已注册工具、参数在模板范围内、不含输入路径参数。"""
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
    """修订后方案：格式转换改用 msconvert。"""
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


class FakeInput:
    """可编程 stdin：按序列返回行，耗尽后抛 EOFError。"""

    def __init__(self, lines):
        self.lines = list(lines)
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if not self.lines:
            raise EOFError()
        return self.lines.pop(0)


class FakeLLM:
    """可编程假 LLM：think 返回预置 JSON（可序列出多次），记录调用。"""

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


def _fake_pg(run_dir):
    return SimpleNamespace(goal_description="LC-MS metabolomics", outputspace=run_dir)


def _read_log(run_dir) -> dict:
    with open(os.path.join(run_dir, "plan_review_log.json"), encoding="utf-8") as f:
        return json.load(f)


def _run_gate(tasks, run_dir, lines, **kwargs):
    """便捷封装：注入 FakeInput / 假注册表 / 非交互分页。"""
    kw = dict(registry=FAKE_REG, input_fn=FakeInput(lines), interactive=False)
    kw.update(kwargs)
    return run_review_gate(tasks, run_dir, **kw)


# ======================================================================
# 同意 / approve（T13.4，FR-A.10）
# ======================================================================


class TestApprove:
    def test_approve_updates_tasks_and_archives(self, tmp_path):
        out = _run_gate(_sample_tasks(), str(tmp_path), ["approve"])
        assert out.outcome == "approved"
        assert out.tasks is not None and len(out.tasks) == 2
        # 批准后方案来自 md 解析（md 为唯一方案来源）：tool 字段由任务文本提取
        assert out.tasks[0]["tool"] == "data_transformation_proteowizard"
        assert out.tasks[1]["parameters"]["pvalue_threshold"] == 0.05
        # 运行目录三件套
        assert (tmp_path / "analysis_plan.md").exists()
        assert (tmp_path / "analysis_plan.json").exists()
        assert (tmp_path / "plan_review_log.json").exists()
        saved = json.loads((tmp_path / "analysis_plan.json").read_text(encoding="utf-8"))
        assert saved == out.tasks  # 解析结果存档

    def test_approve_chinese_alias(self, tmp_path):
        out = _run_gate(_sample_tasks(), str(tmp_path), ["同意"])
        assert out.outcome == "approved"

    def test_approve_round_logged(self, tmp_path):
        _run_gate(_sample_tasks(), str(tmp_path), ["approve"])
        log = _read_log(str(tmp_path))
        assert len(log["rounds"]) == 1
        assert log["rounds"][0]["action"] == "approve"
        assert log["rounds"][0]["validation"] == {"passed": True, "issues": []}
        assert log["rounds"][0]["timestamp"]
        assert log["final"]["outcome"] == "approved"
        assert log["final"]["approved_plan_md"].endswith("analysis_plan.md")
        assert log["final"]["approved_plan_json"].endswith("analysis_plan.json")


# ======================================================================
# 任意修改意见 → M14 修订 → 重渲染 → 再展示（T13.5，FR-A.4）
# ======================================================================


class TestFeedback:
    def test_feedback_revises_then_approve(self, tmp_path):
        llm = FakeLLM([json.dumps(_revised_plan(), ensure_ascii=False)])
        out = _run_gate(
            _sample_tasks(),
            str(tmp_path),
            ["改用 msconvert 做格式转换", "approve"],
            llm_client=llm,
            prompt_generator=_fake_pg(str(tmp_path)),
        )
        assert out.outcome == "approved"
        assert "convert_raw_to_mzml_msconvert" in out.tasks[0]["task"]  # 修订生效
        log = _read_log(str(tmp_path))
        assert [r["action"] for r in log["rounds"]] == ["revise_request", "approve"]
        assert log["rounds"][0]["feedback"] == "改用 msconvert 做格式转换"
        assert log["rounds"][0]["revision_note"]
        assert log["rounds"][0]["validation"]["passed"] is True
        assert log["final"]["outcome"] == "approved"

    def test_feedback_validation_failed_keeps_original(self, tmp_path):
        bad = _revised_plan()
        bad["plan"][0]["task"] = "Use ghost_tool to convert raw files"
        bad["plan"][0]["tool"] = "ghost_tool"
        llm = FakeLLM([json.dumps(bad, ensure_ascii=False)])
        out = _run_gate(
            _sample_tasks(),
            str(tmp_path),
            ["换一个工具", "approve"],  # 修订失败展示问题后，批准原方案
            llm_client=llm,
            prompt_generator=_fake_pg(str(tmp_path)),
        )
        assert out.outcome == "approved"
        # 修订失败不静默丢弃：问题清单已展示，原方案保持不变
        assert "data_transformation_proteowizard" in out.tasks[0]["task"]
        log = _read_log(str(tmp_path))
        assert log["rounds"][0]["action"] == "revise_request"
        assert log["rounds"][0]["validation"]["passed"] is False
        assert any("未注册" in i for i in log["rounds"][0]["validation"]["issues"])

    def test_feedback_without_llm_flagged(self, tmp_path):
        # 未配置 LLM 客户端：修订不可用，明确提示且不崩溃
        out = _run_gate(_sample_tasks(), str(tmp_path), ["改一下", "approve"])
        assert out.outcome == "approved"
        log = _read_log(str(tmp_path))
        assert log["rounds"][0]["action"] == "revise_request"
        assert log["rounds"][0]["validation"]["passed"] is False


# ======================================================================
# 编辑 / edit（T13.6，FR-A.5/A.9）
# ======================================================================


class TestEdit:
    def test_edit_valid_passes_to_approved(self, tmp_path):
        def edit(md, path):
            return md.replace("data_transformation_proteowizard", "convert_raw_to_mzml_msconvert")

        out = _run_gate(_sample_tasks(), str(tmp_path), ["edit"], edit_fn=edit)
        assert out.outcome == "approved"
        assert out.tasks[0]["tool"] == "convert_raw_to_mzml_msconvert"
        log = _read_log(str(tmp_path))
        assert log["rounds"][0]["action"] == "edit_submit"
        assert log["rounds"][0]["validation"]["passed"] is True
        assert log["rounds"][0]["edit_diff"]  # 编辑 diff 留痕
        assert log["final"]["outcome"] == "approved"

    def test_edit_rejected_unregistered_tool(self, tmp_path):
        def edit(md, path):
            return md.replace("data_transformation_proteowizard", "ghost_tool")

        out = _run_gate(_sample_tasks(), str(tmp_path), ["edit", "abort", "y"], edit_fn=edit)
        assert out.outcome == "aborted"
        log = _read_log(str(tmp_path))
        assert log["rounds"][0]["action"] == "edit_submit"
        assert log["rounds"][0]["validation"]["passed"] is False
        assert any("ghost_tool" in i for i in log["rounds"][0]["validation"]["issues"])
        assert log["rounds"][1]["action"] == "abort"

    def test_edit_rejected_out_of_range_param(self, tmp_path):
        def edit(md, path):
            # mixOmics permits pvalue_threshold through 1.0; 1.1 exceeds its
            # tool-specific bound and must be rejected by the edit gate.
            return md.replace("0.05", "1.1")

        out = _run_gate(_sample_tasks(), str(tmp_path), ["edit", "abort", "y"], edit_fn=edit)
        assert out.outcome == "aborted"
        log = _read_log(str(tmp_path))
        assert log["rounds"][0]["validation"]["passed"] is False
        assert any("越界" in i for i in log["rounds"][0]["validation"]["issues"])

    def test_edit_rejected_corrupt_md(self, tmp_path):
        def edit(md, path):
            return "this is not a plan\n没有任何 ## Stage 小节"

        out = _run_gate(_sample_tasks(), str(tmp_path), ["edit", "abort", "y"], edit_fn=edit)
        assert out.outcome == "aborted"
        log = _read_log(str(tmp_path))
        assert log["rounds"][0]["validation"]["passed"] is False
        assert any("解析失败" in i for i in log["rounds"][0]["validation"]["issues"])

    def _ghost_stage_edit(self, md, path):
        """追加一个未注册工具的阶段 → 编辑校验必然失败（但 md 可解析）。"""
        return md + (
            "\n\n## Stage 3: Ghost Step\n"
            "- 任务: Use ghost_tool to run a made-up analysis\n"
            "- 工具: ghost_tool\n"
            "- 参数: {}\n"
            "- 预期输出: ghost result\n"
            "- 质检: ghost file exists\n"
            "- 模式: standard\n"
        )

    def test_edit_failed_then_feedback_revises_edited_plan(self, tmp_path):
        # 编辑校验失败后交 A 修订（FR-A.5）：后续修改意见基于编辑版方案修订
        llm = FakeLLM([json.dumps(_revised_plan(), ensure_ascii=False)])
        out = _run_gate(
            _sample_tasks(),
            str(tmp_path),
            ["edit", "调整统计阈值", "approve"],
            edit_fn=self._ghost_stage_edit,
            llm_client=llm,
            prompt_generator=_fake_pg(str(tmp_path)),
        )
        assert out.outcome == "approved"
        assert "convert_raw_to_mzml_msconvert" in out.tasks[0]["task"]  # 修订基于编辑版
        log = _read_log(str(tmp_path))
        assert [r["action"] for r in log["rounds"]] == ["edit_submit", "revise_request", "approve"]
        assert log["rounds"][0]["validation"]["passed"] is False


# ======================================================================
# 取消 / abort（T13.8，FR-A.6）：二次确认
# ======================================================================


class TestAbort:
    def test_abort_with_confirmation(self, tmp_path):
        out = _run_gate(_sample_tasks(), str(tmp_path), ["abort", "y"])
        assert out.outcome == "aborted"
        log = _read_log(str(tmp_path))
        assert [r["action"] for r in log["rounds"]] == ["abort"]
        assert log["final"]["outcome"] == "aborted"
        assert log["final"]["approved_plan_md"] is None  # 未批准
        # 方案文件保留（标记未批准：final.outcome=aborted）
        assert (tmp_path / "analysis_plan.md").exists()

    def test_abort_requires_second_confirmation(self, tmp_path):
        # 首次拒绝确认 → 撤回继续；随后批准
        out = _run_gate(_sample_tasks(), str(tmp_path), ["abort", "n", "approve"])
        assert out.outcome == "approved"
        log = _read_log(str(tmp_path))
        assert [r["action"] for r in log["rounds"]] == ["approve"]  # abort 未确认不记录
        assert log["final"]["outcome"] == "approved"


# ======================================================================
# 帮助 / help（T13.9）
# ======================================================================


class TestHelp:
    @staticmethod
    def _all_output(capsys) -> str:
        # server.py 把 builtins.print 全局重定向到 stderr，需合并两流断言
        captured = capsys.readouterr()
        return captured.out + captured.err

    def test_help_prints_command_table_then_approve(self, tmp_path, capsys):
        out = _run_gate(_sample_tasks(), str(tmp_path), ["help", "approve"])
        assert out.outcome == "approved"
        captured = self._all_output(capsys)
        for keyword in ("同意", "编辑", "取消", "帮助"):
            assert keyword in captured
        log = _read_log(str(tmp_path))
        assert [r["action"] for r in log["rounds"]] == ["approve"]  # help 不产生轮次

    def test_blank_line_redisplays_summary(self, tmp_path, capsys):
        out = _run_gate(_sample_tasks(), str(tmp_path), ["", "approve"])
        assert out.outcome == "approved"
        assert "方案摘要" in self._all_output(capsys)


# ======================================================================
# 留痕完整性（T13.14，FR-A.7）：多轮可回溯
# ======================================================================


class TestLogCompleteness:
    def test_multiround_revision_fully_traceable(self, tmp_path):
        # 三轮：意见 → 意见 → 同意
        llm = FakeLLM(
            [json.dumps(_revised_plan(), ensure_ascii=False),
             json.dumps(_revised_plan(), ensure_ascii=False)]
        )
        out = _run_gate(
            _sample_tasks(),
            str(tmp_path),
            ["第一轮：改用 msconvert", "第二轮：微调统计参数", "approve"],
            llm_client=llm,
            prompt_generator=_fake_pg(str(tmp_path)),
        )
        assert out.outcome == "approved"
        log = _read_log(str(tmp_path))
        assert len(log["rounds"]) == 3
        assert [r["action"] for r in log["rounds"]] == [
            "revise_request", "revise_request", "approve",
        ]
        assert [r["round"] for r in log["rounds"]] == [1, 2, 3]
        for r in log["rounds"]:
            assert r["plan_version"].endswith("analysis_plan.md")
            assert r["timestamp"]
            assert "validation" in r
        assert log["rounds"][0]["feedback"] == "第一轮：改用 msconvert"
        assert log["rounds"][1]["feedback"] == "第二轮：微调统计参数"
        assert log["final"]["outcome"] == "approved"
        assert log["run_id"]
        assert log["created"]

    def test_mixed_actions_traceable(self, tmp_path):
        # 意见 → 编辑(失败) → 意见 → 同意：四种 action 序列完整留痕
        def edit(md, path):
            return md + (
                "\n\n## Stage 3: Ghost Step\n"
                "- 任务: Use ghost_tool to run a made-up analysis\n"
                "- 工具: ghost_tool\n"
                "- 参数: {}\n"
                "- 预期输出: ghost result\n"
                "- 质检: ghost file exists\n"
                "- 模式: standard\n"
            )

        llm = FakeLLM(
            [json.dumps(_revised_plan(), ensure_ascii=False),
             json.dumps(_revised_plan(), ensure_ascii=False)]
        )
        out = _run_gate(
            _sample_tasks(),
            str(tmp_path),
            ["换工具", "edit", "改回 msconvert", "同意"],
            edit_fn=edit,
            llm_client=llm,
            prompt_generator=_fake_pg(str(tmp_path)),
        )
        assert out.outcome == "approved"
        log = _read_log(str(tmp_path))
        assert [r["action"] for r in log["rounds"]] == [
            "revise_request", "edit_submit", "revise_request", "approve",
        ]
        assert log["rounds"][1]["edit_diff"]


# ======================================================================
# 独立函数：渲染 + 程序化校验（T12.6 / FR-A.9）
# ======================================================================


class TestRenderAndValidate:
    def test_render_and_save_plan_writes_md(self, tmp_path):
        md = render_and_save_plan(_sample_tasks(), str(tmp_path), goal="g", data_list="d")
        assert (tmp_path / "analysis_plan.md").read_text(encoding="utf-8") == md
        assert "## Stage 1: Format Conversion" in md
        assert "- 目标: g" in md
        assert "- 数据: d" in md

    def test_validate_edited_md_ok(self, tmp_path):
        from src.plan_renderer import render_tasks_to_md

        md = render_tasks_to_md(_sample_tasks())
        v = validate_edited_md(md, registry=FAKE_REG)
        assert v["passed"] is True
        assert v["issues"] == []
        assert len(v["stages"]) == 2

    def test_validate_edited_md_empty_raises_issue(self):
        v = validate_edited_md("   ", registry=FAKE_REG)
        assert v["passed"] is False
        assert v["issues"]  # 空 md：解析失败

    def test_review_log_structure(self, tmp_path):
        log = ReviewLog("run_x", "2026-08-07 10:00:00", str(tmp_path / "plan_review_log.json"))
        log.add_round(action="revise_request", feedback="改", validation={"passed": False, "issues": ["x"]})
        log.add_round(action="approve")
        log.set_final("approved", approved_plan_md="a.md", approved_plan_json="a.json")
        log.save()
        data = json.loads((tmp_path / "plan_review_log.json").read_text(encoding="utf-8"))
        assert data["run_id"] == "run_x"
        assert len(data["rounds"]) == 2
        assert data["rounds"][0]["action"] == "revise_request"
        assert data["rounds"][1]["action"] == "approve"
        assert data["final"]["outcome"] == "approved"
