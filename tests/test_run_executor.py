"""M1 独立入口 run_executor.py 单元测试（T1.3/T1.4/T1.7，FR-1.3 / D11）。

只测 CLI 骨架与方案装载/存档的错误路径与纯逻辑；真实执行走回归（T1.9）。
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import run_executor  # noqa: E402
from src.executor import RunResult, StageResult  # noqa: E402
from src.plan_parser import Stage  # noqa: E402


def test_step_decision_client_uses_opencode_gateway_session(monkeypatch, tmp_path):
    from types import SimpleNamespace

    import config

    calls = []
    monkeypatch.setattr(config, "MOA_PLANNING_BASE_URL", "https://opencode.ai/zen/go/v1")
    monkeypatch.setattr(config, "MOA_PLANNING_API_KEY", "fixture-key")
    monkeypatch.setattr(config, "planning_role_config", lambda _role: {
        "model": "fixture-model", "max_tokens": 100, "temperature": 0, "request_options": {},
    })
    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: calls.append(kwargs) or SimpleNamespace())

    run_executor._build_step_decision_callback(str(tmp_path), enabled=True)

    assert calls[0]["default_headers"]["x-opencode-session"]


def test_standalone_executor_reuses_a_timestamp_plan_run_directory(tmp_path):
    from src.run_directories import create_run_directory

    output = tmp_path / 'outputspace'
    run_dir = create_run_directory(output)
    plan = run_dir / 'plan_initial.json'
    plan.write_text('{}', encoding='utf-8')

    assert run_executor._select_run_directory(output, plan) == run_dir


def test_standalone_executor_allocates_for_external_plan(tmp_path):
    output = tmp_path / 'outputspace'
    source = tmp_path / 'plan.json'
    source.write_text('{}', encoding='utf-8')

    run_dir = run_executor._select_run_directory(output, source)

    assert run_dir.parent == output
    assert run_dir.is_dir()


def test_resume_prefers_persisted_execution_plan_without_replacing_final_facts(tmp_path):
    run_dir = tmp_path / "20261210_000000_000000"
    run_dir.mkdir()
    initial = run_dir / "plan_initial.json"
    initial.write_text("{}", encoding="utf-8")
    (run_dir / "plan_execution.json").write_text('{"steps": []}', encoding="utf-8")
    (run_dir / "plan_final.json").write_text(
        '{"steps": [{"step_number": 1, "execution": {"status": "success"}}]}',
        encoding="utf-8",
    )

    selected, resumed = run_executor._select_resume_plan(run_dir, initial)

    assert selected == run_dir / "plan_execution.json"
    assert resumed is True
    assert json.loads((run_dir / "plan_final.json").read_text(encoding="utf-8"))["steps"][0]["execution"]["status"] == "success"


def test_resume_overlays_final_route_and_marks_successful_steps_complete(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "plan_final.json").write_text(json.dumps({"steps": [
        {"step_number": 1, "selected_tool": "convert_raw_to_mzml_ThermoRawFileParser",
         "execution": {"status": "success"}},
        {"step_number": 2, "selected_tool": "ms_preprocessing_mzmine",
         "execution": {"status": "failed"}, "route_changes": [{
             "action": "switch_tool", "reason": "XCMS failed"}]},
    ]}), encoding="utf-8")
    document = {"goal": "g", "steps": [
        {"step_number": 1, "tools": ["convert_raw_to_mzml_ThermoRawFileParser", "convert_raw_to_mzml_msconvert"]},
        {"step_number": 2, "tools": ["ms_preprocessing_xcms"]},
    ]}

    resolved, completed = run_executor._apply_final_plan_routes(document, run_dir)

    assert resolved["steps"][0]["tools"] == ["convert_raw_to_mzml_ThermoRawFileParser"]
    assert resolved["steps"][1]["tools"] == ["ms_preprocessing_mzmine"]
    assert resolved["steps"][1]["resume_error"] == "XCMS failed"
    assert completed == {1}


def test_resume_keeps_requested_plan_when_execution_document_is_missing(tmp_path):
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    requested = run_dir / "plan_final.json"
    requested.write_text('{"steps": []}', encoding="utf-8")

    selected, resumed = run_executor._select_resume_plan(run_dir, requested)

    assert selected == requested.resolve()
    assert resumed is False


def test_resume_restores_inserted_route_order_and_scientific_options(tmp_path):
    final = {"steps": [
        {"step_number": 2, "selected_tool": "statistics_unsupervised_pca",
         "execution": {"status": "success", "tool_name": "statistics_unsupervised_pca",
                       "effective_parameters": {"view": "scaled", "n_components": 2}}},
        {"step_number": 3, "tool_candidates": ["ms_preprocessing_mzmine"],
         "parameters": {"input_dir": "/inserted/input", "output_dir": "/inserted/output",
                        "parameters": {"noise_level": 100}}, "depends_on": [],
         "execution": {"status": "pending"}},
        {"step_number": 1, "selected_tool": "ms_preprocessing_mzmine",
         "execution": {"status": "failed", "tool_name": "ms_preprocessing_mzmine",
                       "effective_parameters": {"input_dir": "/old/input", "output_dir": "/old/output",
                                                "parameters": {"noise_level": 42}}}},
    ]}
    (tmp_path / "plan_final.json").write_text(json.dumps(final), encoding="utf-8")
    document = {"goal": "restore", "steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_xcms"]},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["statistics_unsupervised_pca"]},
    ]}
    restored, completed = run_executor._apply_final_plan_routes(document, tmp_path)
    assert [item["step_number"] for item in restored["steps"]] == [2, 3, 1]
    assert restored["steps"][1]["stage"] == "feature_detection"
    assert restored["steps"][1]["input_filename"] == "/inserted/input"
    assert restored["steps"][1]["tool_parameters"] == {
        "ms_preprocessing_mzmine": {"parameters": {"noise_level": 100}}}
    assert restored["steps"][2]["tool_parameters"] == {
        "ms_preprocessing_mzmine": {"parameters": {"noise_level": 42}}}
    assert completed == {2}


def test_plan_snapshots_drop_inline_matrix_payloads():
    document = {
        "goal": "fit",
        "steps": [{"tool_parameters": {
            "statistics_unsupervised_pca": {
                "table": {"columns": ["f1"], "rows": [[1.0]]},
                "view": "linear",
            },
        }}],
    }

    saved = run_executor._without_inline_matrices(document)

    assert saved == {"goal": "fit", "steps": [{"tool_parameters": {
        "statistics_unsupervised_pca": {"view": "linear"}}}]}


def test_decision_probe_resolves_selected_published_view_without_materializing_matrix(tmp_path):
    from types import SimpleNamespace

    from src.artifact_manifest import ARTIFACT_URI_PREFIX

    linear = tmp_path / "feature_table_linear.csv"
    model = tmp_path / "feature_table_model.csv"
    linear.write_text("feature_id,S1\nf1,1\n", encoding="utf-8")
    model.write_text("feature_id,S1\nf1,2\n", encoding="utf-8")
    record = SimpleNamespace(feature_views=[
        {"kind": "preprocessing_linear", "path": str(linear)},
        {"kind": "preprocessing_model", "path": str(model)},
    ])
    manifest = SimpleNamespace(_records={"prepared": record})

    assert run_executor._decision_probe_path(
        ARTIFACT_URI_PREFIX + "prepared", "table", "scaled", manifest
    ) == str(model)
    assert run_executor._decision_probe_path(
        ARTIFACT_URI_PREFIX + "prepared", "table", "linear", manifest
    ) == str(linear)


class TestCliErrors:
    def test_missing_plan_file_returns_2(self):
        rc = run_executor.main(["--plan", "/nonexistent/plan.json", "--data", "/tmp"])
        assert rc == 2

    def test_empty_plan_returns_2(self, tmp_path):
        empty = tmp_path / "empty.json"
        empty.write_text("[]", encoding="utf-8")
        rc = run_executor.main(["--plan", str(empty), "--data", str(tmp_path)])
        assert rc == 2

    def test_malformed_plan_returns_error(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        rc = run_executor.main(["--plan", str(bad), "--data", str(tmp_path)])
        assert rc == 2


class TestPlanSerialization:
    def test_json_compatible_stage_list(self):
        stages = [Stage(stage="S1", task="Use data_preprocessing_xcms",
                        parameters={"polarity": "positive"})]
        out = run_executor._json_compatible(stages)
        assert isinstance(out, list)
        assert out[0]["stage"] == "S1"
        assert out[0]["parameters"]["polarity"] == "positive"

    def test_save_plan_roundtrip(self, tmp_path):
        stages = [Stage(stage="S1", task="Use data_preprocessing_xcms")]
        path = run_executor._save_plan(str(tmp_path), stages)
        assert os.path.isfile(path)
        loaded = json.loads(open(path, encoding="utf-8").read())
        assert loaded[0]["stage"] == "S1"

    def test_plan_md_and_json_parse(self, tmp_path):
        # T1.4：md 与 json 均产出统一阶段列表
        md = tmp_path / "p.md"
        md.write_text(
            "## Stage 1: 数据预处理\n"
            "- 工具: data_preprocessing_xcms\n"
            '- 参数: {"polarity": "positive"}\n',
            encoding="utf-8",
        )
        md_stages = run_executor.parse_plan(str(md))
        assert len(md_stages) == 1
        assert md_stages[0].tool == "data_preprocessing_xcms"
        assert md_stages[0].parameters["polarity"] == "positive"

        js = tmp_path / "p.json"
        js.write_text(json.dumps([
            {"stage": "S1", "task": "Use data_preprocessing_xcms", "parameters": {}},
        ]), encoding="utf-8")
        json_stages = run_executor.parse_plan(str(js))
        assert len(json_stages) == 1

    def test_executor_does_not_own_visualization_report(self):
        assert not hasattr(run_executor, "_save_visualization_report")


class TestTee:
    def test_tee_fileno_delegates_to_real_stderr(self, tmp_path):
        # MCP stdio_client 把父进程 stderr 传给服务器子进程，Popen 需 fileno
        log = tmp_path / "run.log"
        tee = run_executor.Tee(str(log))
        assert tee.fileno() >= 0  # 真实 stderr 的 fd
        tee.write("hello\n")
        tee.flush()
        assert "hello" in log.read_text(encoding="utf-8")


class TestDiagnosticCli:
    """D4/AC09：CLI 打印实际失败原因/skip 原因/最终状态计数，退出码保持。"""

    @staticmethod
    def _write_plan(tmp_path):
        plan = tmp_path / "p.md"
        plan.write_text(
            "## Stage 1: 数据预处理\n"
            "- 工具: data_preprocessing_xcms\n"
            "- 参数: {}\n",
            encoding="utf-8",
        )
        return plan

    @staticmethod
    def _summary(tmp_path):
        import glob

        matches = glob.glob(str(tmp_path / "out" / "[0-9]*" / "run_summary.json"))
        assert matches, "run_summary.json not found"
        with open(matches[0], encoding="utf-8") as fh:
            return json.load(fh)

    @staticmethod
    def _invoke(monkeypatch, tmp_path, run_result):
        async def _fake_execute_plan(stages, *, config=None, call_tool=None, llm_fallback=None):
            return run_result

        monkeypatch.setattr(run_executor, "execute_plan", _fake_execute_plan)
        plan = TestDiagnosticCli._write_plan(tmp_path)
        return run_executor.main([
            "--plan", str(plan),
            "--data", str(tmp_path / "data"),
            "--outputspace", str(tmp_path / "out"),
            "--max-retries", "1",
        ])

    def test_failed_and_skipped_diagnostics_with_status(self, tmp_path, monkeypatch, capsys):
        results = [
            StageResult(stage="S1", status="success", tool_name="xcms", output_dir="/o/s1",
                        qc={"passed": True, "rule_hits": {"R1": True}, "threshold_source": "txt",
                            "issues": [], "metrics": {"rows": 10}}),
            StageResult(stage="S2", status="failed", tool_name="metnormalizer", output_dir="/o/s2",
                        issues=["R3: 缺少 differential_feature_table.csv"],
                        qc={"passed": False, "rule_hits": {"R3": False},
                            "issues": ["R3: 缺少 differential_feature_table.csv"],
                            "metrics": {"rows": 0}}),
            StageResult(stage="S3", status="skipped", tool_name=None,
                        skip_reason="上游阶段失败，依赖未登记"),
        ]
        run_result = RunResult(
            results=results, stage_output_dirs=[],
            stats={"total_stages": 3, "success": 1, "failed": 1, "skipped": 1},
        )
        rc = self._invoke(monkeypatch, tmp_path, run_result)
        out = capsys.readouterr().out
        assert rc == 3
        assert "❌ issue: R3: 缺少 differential_feature_table.csv" in out
        assert "⏭️  skip_reason: 上游阶段失败，依赖未登记" in out
        assert "🏁 执行状态: failed（成功 1 / 失败 1 / 跳过 1）" in out

        summary = self._summary(tmp_path)
        assert summary["execution_status"] == "failed"
        usage = {u["stage"]: u for u in summary["tool_usage"]}
        # 工具 errors 为空时 QC 失败原因仍完整保留
        assert usage["S2"]["errors"] == []
        assert usage["S2"]["issues"] == ["R3: 缺少 differential_feature_table.csv"]
        assert usage["S2"]["qc_issues"] == ["R3: 缺少 differential_feature_table.csv"]
        assert usage["S2"]["qc_metrics"] == {"rows": 0}
        assert usage["S3"]["qc_issues"] == []
        assert usage["S3"]["qc_metrics"] == {}
        assert usage["S3"]["skip_reason"] == "上游阶段失败，依赖未登记"

    def test_qc_issue_printed_when_stage_issues_empty(self, tmp_path, monkeypatch, capsys):
        results = [
            StageResult(stage="S1", status="failed", tool_name="mixomics", output_dir="/o/s1",
                        issues=[],
                        qc={"passed": False, "rule_hits": {"R4": False},
                            "issues": ["R4: 空主表"], "metrics": {"rows": 0}}),
        ]
        run_result = RunResult(
            results=results, stage_output_dirs=[],
            stats={"total_stages": 1, "success": 0, "failed": 1, "skipped": 0},
        )
        rc = self._invoke(monkeypatch, tmp_path, run_result)
        out = capsys.readouterr().out
        assert rc == 3
        assert "QC issue: R4: 空主表" in out
        assert "🏁 执行状态: failed（成功 0 / 失败 1 / 跳过 0）" in out

    def test_tool_error_printed_separately_from_qc_issue(self, tmp_path, monkeypatch, capsys):
        results = [
            StageResult(stage="S1", status="failed", tool_name="mixomics",
                        issues=["R1: 工具报错"],
                        structured={"errors": ["MCP 调用异常: boom"], "warnings": []},
                        qc={"passed": False, "rule_hits": {"R1": False}, "issues": ["R1: 工具报错"]}),
        ]
        run_result = RunResult(
            results=results, stage_output_dirs=[],
            stats={"total_stages": 1, "success": 0, "failed": 1, "skipped": 0},
        )
        rc = self._invoke(monkeypatch, tmp_path, run_result)
        out = capsys.readouterr().out
        assert rc == 3
        assert "❌ issue: R1: 工具报错" in out
        assert "⚠️ tool error: MCP 调用异常: boom" in out

    def test_aborted_status_and_exit_code(self, tmp_path, monkeypatch, capsys):
        results = [
            StageResult(stage="S1", status="failed", tool_name="xcms",
                        issues=["R1: 无输出"],
                        qc={"passed": False, "rule_hits": {"R1": False}, "issues": ["R1: 无输出"]}),
        ]
        run_result = RunResult(
            results=results, stage_output_dirs=[],
            stats={"total_stages": 1, "success": 0, "failed": 1, "skipped": 0},
            aborted=True, abort_reason="所有执行阶段均失败，管线中止（FR-7.2）",
        )
        rc = self._invoke(monkeypatch, tmp_path, run_result)
        out = capsys.readouterr().out
        assert rc == 3
        assert "🏁 执行状态: aborted（成功 0 / 失败 1 / 跳过 0）" in out
        assert "中止原因: 所有执行阶段均失败，管线中止（FR-7.2）" in out
        assert self._summary(tmp_path)["execution_status"] == "aborted"

    def test_completed_status_exit_zero(self, tmp_path, monkeypatch, capsys):
        results = [
            StageResult(stage="S1", status="success", tool_name="xcms", output_dir="/o/s1",
                        qc={"passed": True, "rule_hits": {"R1": True}, "issues": [],
                            "metrics": {"rows": 5}}),
        ]
        run_result = RunResult(
            results=results, stage_output_dirs=[],
            stats={"total_stages": 1, "success": 1, "failed": 0, "skipped": 0},
        )
        rc = self._invoke(monkeypatch, tmp_path, run_result)
        out = capsys.readouterr().out
        assert rc == 0
        assert "🏁 执行状态: completed（成功 1 / 失败 0 / 跳过 0）" in out
        assert self._summary(tmp_path)["execution_status"] == "completed"

    def test_save_summary_propagates_qc_diagnostics(self, tmp_path):
        # _save_summary 不再裁剪 qc.issues/metrics
        results = [
            StageResult(stage="S1", status="failed", tool_name="mixomics",
                        issues=["R3: 缺子集"],
                        structured={"errors": [], "warnings": []},
                        qc={"passed": False, "rule_hits": {"R3": False},
                            "issues": ["R3: 缺子集"], "metrics": {"filtered": 0}}),
        ]
        res = RunResult(
            results=results, stage_output_dirs=[],
            stats={"total_stages": 1, "success": 0, "failed": 1, "skipped": 0},
        )
        path = run_executor._save_summary(str(tmp_path), res, [])
        summary = json.loads(open(path, encoding="utf-8").read())
        usage = summary["tool_usage"][0]
        assert usage["issues"] == ["R3: 缺子集"]
        assert usage["errors"] == []
        assert usage["qc_issues"] == ["R3: 缺子集"]
        assert usage["qc_metrics"] == {"filtered": 0}
