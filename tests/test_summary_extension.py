"""M7 运行总结扩展单元测试（T7.7，design §5.5 / FR-5.1~5.3）。

验证纯函数 build_run_summary 产出的扩展字段：
- qc_rule_hits：每阶段 R1–R7 命中明细 + 阈值来源（T7.3）
- restricted_tool_issues：受限/跳过工具缺失原因（T7.4）
- llm_fallback_records：LLM 兜底工具名 + 参数（T7.5）
- issues/qc_issues/qc_metrics：工具 errors 与 QC 诊断分离，缺失时为空（D4/AC09）
"""

import json

import pytest


@pytest.fixture
def build_run_summary():
    from src.agent import build_run_summary

    return build_run_summary


def _stage_results():
    return [
        {
            "stage": "S1",
            "tool": "data_preprocessing_xcms",
            "task": "Use data_preprocessing_xcms",
            "success": True,
            "status": "success",
            "output_dir": "/run/s1",
            "skip_reason": None,
            "issues": [],
            "warnings": [],
            "qc": {
                "passed": True,
                "rule_hits": {"R1": True, "R2": True, "R3": True, "R4": True,
                              "R5": True, "R6": True, "R7": True},
                "threshold_source": "quality_check 文本",
            },
            "result": {"total_files": 3, "errors": [], "warnings": []},
        },
        {
            "stage": "S2",
            "tool": "ghost_tool",
            "task": "Use ghost_tool",
            "success": False,
            "status": "skipped",
            "output_dir": None,
            "skip_reason": "工具 ghost_tool 未注册（FR-2.1）",
            "issues": [],
            "warnings": [],
            "qc": None,
            "result": None,
        },
    ]


def _history_summary():
    return [{"role": "tool", "content": "Step [S1] SUCCESS. Tool: x. Output: /o. Metrics: {\"features\": 1212}."}]


def _tasks():
    return [{"stage": "S1", "mode": "standard", "task": "Use data_preprocessing_xcms"},
            {"stage": "S2", "mode": "standard", "task": "Use ghost_tool"}]


class TestSummaryExtension:
    def test_basic_shape(self, build_run_summary):
        s = build_run_summary(_stage_results(), _history_summary(), _tasks(),
                              "goal", "/run/run_20260806_000001", [], "2026-08-06 10:00:00")
        assert s["run_id"] == "run_20260806_000001"
        assert s["statistics"]["total_stages"] == 2
        assert s["statistics"]["successful"] == 1
        assert s["statistics"]["failed"] == 0
        assert s["statistics"]["skipped"] == 1

    def test_failed_and_skipped_stages_keep_status_and_qc_values(self, build_run_summary):
        stages = [
            {"stage": f"success_{i}", "tool": f"tool_{i}", "status": "success", "success": True}
            for i in range(4)
        ]
        qc_results = {"R1": False, "R2": False, "R3": True}
        stages.append({"stage": "correction", "tool": "metnormalizer", "status": "failed",
                       "success": False, "qc": {"passed": False, "rule_hits": qc_results}})
        stages.extend(
            {"stage": tool, "tool": tool, "status": "skipped", "success": False,
             "skip_reason": "dependency failed"}
            for tool in ("knn", "mixomics", "fbmn")
        )

        summary = build_run_summary(stages, [], [], "goal", "/run/test")
        summary = json.loads(json.dumps(summary))

        assert summary["statistics"] == {
            "total_stages": 8, "successful": 4, "failed": 1, "skipped": 3,
            "tools_used": ["tool_0", "tool_1", "tool_2", "tool_3", "metnormalizer"],
        }
        assert [usage["status"] for usage in summary["tool_usage"]] == [
            "success", "success", "success", "success", "failed", "skipped", "skipped", "skipped",
        ]
        assert summary["tool_usage"][4]["qc_rule_results"] == qc_results
        assert summary["qc_rule_hits"]["correction"]["rule_results"] == qc_results

    def test_input_preparation_failure_is_not_reported_as_tool_invocation(self, build_run_summary):
        stages = [{"stage": "bad_input", "tool": "cosine", "status": "failed", "success": False,
                   "qc": None, "result": {"success": False, "errors": ["输入准备失败"]}}]
        summary = build_run_summary(stages, [], [], "goal", "/run/test")
        assert summary["statistics"]["failed"] == 1
        assert summary["statistics"]["tools_used"] == []

    def test_legacy_success_without_status_is_preserved(self, build_run_summary):
        summary = build_run_summary([{"stage": "legacy", "tool": "xcms", "success": True}],
                                    [], [], "goal", "/run/test")
        assert summary["tool_usage"][0]["status"] == "success"
        assert summary["statistics"]["tools_used"] == ["xcms"]

    def test_qc_rule_hits_present(self, build_run_summary):
        s = build_run_summary(_stage_results(), _history_summary(), _tasks(),
                              "g", "/r/x", [], "t")
        # T7.3：S1 命中 R1–R7，阈值来源为 quality_check 文本
        assert "S1" in s["qc_rule_hits"]
        assert s["qc_rule_hits"]["S1"]["rules_hit"] == ["R1", "R2", "R3", "R4", "R5", "R6", "R7"]
        assert s["qc_rule_hits"]["S1"]["threshold_source"] == "quality_check 文本"
        # tool_usage 中同样带 QC 明细
        s1_usage = [u for u in s["tool_usage"] if u["stage"] == "S1"][0]
        assert s1_usage["qc_passed"] is True
        assert s1_usage["qc_threshold_source"] == "quality_check 文本"

    def test_restricted_tool_issues_present(self, build_run_summary):
        s = build_run_summary(_stage_results(), _history_summary(), _tasks(),
                              "g", "/r/x", [], "t")
        # T7.4：S2 未注册工具显式记录原因，不得静默
        assert len(s["restricted_tool_issues"]) == 1
        issue = s["restricted_tool_issues"][0]
        assert issue["stage"] == "S2"
        assert issue["tool"] == "ghost_tool"
        assert "未注册" in issue["reason"]

    def test_llm_fallback_records_present(self, build_run_summary):
        records = [{"stage": "S3", "tool_name": "data_preprocessing_xcms",
                    "parameters": {"polarity": "positive"}}]
        s = build_run_summary(_stage_results(), _history_summary(), _tasks(),
                              "g", "/r/x", records, "t")
        # T7.5：兜底记录落盘
        assert s["llm_fallback_records"] == records

    def test_no_fallback_empty_list(self, build_run_summary):
        s = build_run_summary(_stage_results(), _history_summary(), _tasks(),
                              "g", "/r/x", None, "t")
        assert s["llm_fallback_records"] == []

    def test_serialization_roundtrip(self, tmp_path, build_run_summary):
        s = build_run_summary(_stage_results(), _history_summary(), _tasks(),
                              "g", "/r/x", [{"stage": "S3", "tool_name": "t"}], "t")
        p = tmp_path / "summary.json"
        p.write_text(json.dumps(s, ensure_ascii=False, indent=2), encoding="utf-8")
        loaded = json.loads(p.read_text(encoding="utf-8"))
        assert loaded["qc_rule_hits"]["S1"]["rules_hit"] == [
            "R1", "R2", "R3", "R4", "R5", "R6", "R7"]
        assert len(loaded["restricted_tool_issues"]) == 1
        assert loaded["llm_fallback_records"][0]["tool_name"] == "t"


class TestDiagnosticFields:
    """D4/AC09：tool_usage 区分工具 errors 与 QC issues/metrics，缺失写空值。"""

    def _usage(self, build_run_summary, stage):
        summary = build_run_summary([stage], [], [], "goal", "/run/test")
        return summary["tool_usage"][0]

    def test_qc_failure_keeps_qc_issues_and_empty_tool_errors(self, build_run_summary):
        # 工具"成功返回"但 QC 失败：errors 为空，QC 原因在 issues/qc_issues 中可见
        stage = {
            "stage": "S1",
            "tool": "statistical_analysis_mixomics",
            "status": "failed",
            "success": False,
            "issues": ["R3: 缺少 differential_feature_table.csv"],
            "result": {"total_files": 0, "errors": [], "warnings": []},
            "qc": {
                "passed": False,
                "rule_hits": {"R3": False},
                "threshold_source": "quality_check 文本",
                "issues": ["R3: 缺少 differential_feature_table.csv"],
                "metrics": {"rows": 0, "features": 1368},
            },
        }
        usage = self._usage(build_run_summary, stage)
        assert usage["errors"] == []
        assert usage["issues"] == ["R3: 缺少 differential_feature_table.csv"]
        assert usage["qc_issues"] == ["R3: 缺少 differential_feature_table.csv"]
        assert usage["qc_metrics"] == {"rows": 0, "features": 1368}
        assert usage["qc_passed"] is False
        # 规则命中摘要保持既有字段，不被本轮扩展破坏
        summary = build_run_summary([stage], [], [], "goal", "/run/test")
        assert summary["qc_rule_hits"]["S1"]["rule_results"] == {"R3": False}

    def test_tool_error_separated_from_qc_issues(self, build_run_summary):
        # 工具自身异常：errors 记录工具错误，qc_issues 记录 QC 判定，互不混淆
        stage = {
            "stage": "S2",
            "tool": "metnormalizer",
            "status": "failed",
            "success": False,
            "issues": ["R2: 输出为空"],
            "result": {"errors": ["MCP 调用异常: connection reset"], "warnings": []},
            "qc": {"passed": False, "rule_hits": {"R2": False}, "issues": ["R2: 输出为空"]},
        }
        usage = self._usage(build_run_summary, stage)
        assert usage["errors"] == ["MCP 调用异常: connection reset"]
        assert usage["qc_issues"] == ["R2: 输出为空"]
        # 缺失 metrics 时写空字典
        assert usage["qc_metrics"] == {}

    def test_skipped_stage_has_reason_and_empty_diagnostics(self, build_run_summary):
        stage = {
            "stage": "S3",
            "tool": "molecular_networking_fbmn",
            "status": "skipped",
            "success": False,
            "skip_reason": "上游阶段未登记依赖 __step_6_tool_1",
            "result": None,
            "qc": None,
        }
        usage = self._usage(build_run_summary, stage)
        assert usage["skip_reason"] == "上游阶段未登记依赖 __step_6_tool_1"
        assert usage["errors"] == []
        assert usage["issues"] == []
        assert usage["qc_issues"] == []
        assert usage["qc_metrics"] == {}
        assert "qc_passed" not in usage

    def test_legacy_stage_without_qc_fields_gets_empty_diagnostics(self, build_run_summary):
        summary = build_run_summary(
            [{"stage": "legacy", "tool": "xcms", "success": True}], [], [], "goal", "/run/test")
        usage = summary["tool_usage"][0]
        assert usage["status"] == "success"
        assert usage["errors"] == []
        assert usage["issues"] == []
        assert usage["qc_issues"] == []
        assert usage["qc_metrics"] == {}

    def test_stage_issues_fall_back_to_qc_issues(self, build_run_summary):
        # 老调用方只传 qc.issues、不传 stage issues 时仍可见
        stage = {
            "stage": "S4",
            "tool": "t",
            "status": "failed",
            "success": False,
            "qc": {"passed": False, "rule_hits": {}, "issues": ["R5: 阈值越界"]},
        }
        usage = self._usage(build_run_summary, stage)
        assert usage["issues"] == ["R5: 阈值越界"]
        assert usage["qc_issues"] == ["R5: 阈值越界"]
