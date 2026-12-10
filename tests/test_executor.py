"""M4 确定性执行引擎单元测试（T4.2~T4.14，FR-3.1~3.7 / FR-4.4 / FR-7.1~7.2）。

用 fake call_tool 注入 MCP 调用，避免真实执行工具；校验走真实 M8 注册表
与 M3/M5 程序化引擎。
"""

import asyncio
import json
import os
from types import SimpleNamespace

import pytest

from src.artifact_manifest import ArtifactManifest
from src.executor import RunConfig, execute_plan
from src.plan_parser import Stage


class _Result:
    """模拟 MCP CallToolResult。"""

    def __init__(self, text: str, is_error: bool = False):
        self.content = [SimpleNamespace(type="text", text=text)]
        self.isError = is_error


def _success_result(tool_name: str, output_dir: str, rows: int = 1) -> _Result:
    os.makedirs(output_dir, exist_ok=True)
    p = os.path.join(output_dir, "result.csv")
    with open(p, "w", encoding="utf-8") as f:
        f.write("a,b\n")
        for i in range(rows):
            f.write(f"x{i},{i + 1}\n")
    files = [{"path": "result.csv", "size_bytes": os.path.getsize(p), "is_empty": False, "directory": output_dir}]
    return _Result(json.dumps({
        "tool": tool_name,
        "success": True,
        "files_created": files,
        "total_files": 1,
        "total_size_bytes": os.path.getsize(p),
        "csv_summaries": {"result.csv": {"columns": ["a", "b"], "column_count": 2, "row_count": rows}},
        "summary_contents": {},
        "metrics": {},
        "warnings": [],
        "errors": [],
    }))


def _error_result(tool_name: str) -> _Result:
    return _Result(json.dumps({
        "tool": tool_name, "success": False, "files_created": [],
        "total_files": 0, "total_size_bytes": 0, "csv_summaries": {},
        "summary_contents": {}, "metrics": {}, "warnings": [], "errors": ["boom"],
    }))


def make_fake_call(row_counts=None, errors_until=0):
    """构造可编程 fake call_tool。

    row_counts: 每次调用的数据行数（决定 QC R4 是否通过）；
    errors_until: 前 N 次调用返回工具错误（R1 失败 → no_fix）。
    """
    state = {"n": 0, "last_args": {}}

    async def fake_call(tool_name: str, args: dict):
        state["n"] += 1
        state["last_args"] = dict(args)
        n = state["n"]
        if errors_until and n <= errors_until:
            return _error_result(tool_name)
        rows = row_counts[n - 1] if row_counts else 1
        return _success_result(tool_name, str(args.get("output_dir", "")), rows)

    return fake_call, state


def _stage(**overrides):
    base = {
        "stage": "Stage 1",
        "mode": "standard",
        "task": "Use ms_preprocessing_xcms to preprocess",
        "parameters": {},
        "expected_output": "feature_table.csv",
        "quality_check": "",
    }
    base.update(overrides)
    return Stage.from_dict(base)


class TestBasicExecution:
    def test_reviewed_peak_parameters_reach_actual_mcp_call(self, tmp_path):
        fake, state = make_fake_call()
        stage = _stage(
            tool="ms_preprocessing_xcms", tool_selection_version=1,
            parameters={"parameters": {"snthresh": 1000, "prefilter": [3, 10]}},
        )
        result = asyncio.run(execute_plan(
            [stage], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake,
        ))
        assert result.stats["success"] == 1
        assert state["n"] == 1
        assert state["last_args"]["parameters"]["snthresh"] == 1000
        assert state["last_args"]["parameters"]["prefilter"] == [3, 10]

    def test_mzmine_native_export_passes_qc_and_publishes_artifact(self, tmp_path):
        from src.mcp_server.server import _format_tool_result
        from src.tools.MZmine import _validate_ms2_exports

        calls = []

        async def export_native(tool_name, args):
            calls.append(tool_name)
            output = args["output_dir"]
            os.makedirs(output, exist_ok=True)
            table = os.path.join(output, "feature_table_mzmine_Aligned gapfilled_quant_full.csv")
            with open(table, "w", encoding="utf-8") as handle:
                handle.write("id,mz,rt,datafile:sample.mzML:area\n17,123.45,1,1000\n")
            with open(table.removesuffix("_quant_full.csv") + ".mgf", "w", encoding="utf-8") as handle:
                handle.write("BEGIN IONS\nFEATURE_ID=17\nPEPMASS=123.45\n55.05 100\nEND IONS\n")
            _validate_ms2_exports([table])
            return _Result(_format_tool_result(tool_name, [output]))

        manifest = ArtifactManifest()
        stage = _stage(
            stage="feature_detection:2:MZMine-Pipeline", tool="ms_preprocessing_mzmine",
            parameters={"workflow": "official", "export_ms2": True},
            quality_check="output_dir 下存在至少一个 CSV 文件，且存在 MGF 文件。",
            publish_artifacts=["__step_2_tool_1"],
        )
        result = asyncio.run(execute_plan(
            [stage], config=RunConfig(run_output_dir=str(tmp_path / "run"), artifact_manifest=manifest),
            call_tool=export_native,
        ))
        assert calls and set(calls) == {"ms_preprocessing_mzmine"}
        assert result.results[0].status == "success", result.results[0].issues
        assert result.results[0].qc["rule_hits"]["R4"]
        assert os.path.isdir(manifest.resolve("artifact://__step_2_tool_1", "input_dir"))
        assert manifest.resolve("artifact://__step_2_tool_1", "input_mgf").endswith("gapfilled.mgf")

    def test_single_stage_success(self, tmp_path):
        run_dir = str(tmp_path / "run")
        fake, state = make_fake_call()
        res = asyncio.run(execute_plan(
            [_stage()], config=RunConfig(run_output_dir=run_dir), call_tool=fake
        ))
        assert res.results[0].status == "success"
        assert res.stats["success"] == 1
        assert res.stats["llm_fallback_calls"] == 0
        assert len(res.stage_output_dirs) == 1
        # FR-2.4 output_dir 规范化
        assert res.stage_output_dirs[0]["output_dir"].endswith("ms_preprocessing_xcms/结果")

    def test_successful_call_callback_receives_actual_tool_parameters_and_paths(self, tmp_path):
        fake, _ = make_fake_call()
        records = []
        stage = _stage(stage="feature_detection",
                       task="Use ms_preprocessing_xcms to preprocess",
                       massomics_step_number=4,
                       massomics_tool="ms_preprocessing_xcms")
        result = asyncio.run(execute_plan([stage], config=RunConfig(
            run_output_dir=str(tmp_path / "run"), successful_call_callback=records.append), call_tool=fake))

        assert result.results[0].status == "success", result.results[0].to_dict()
        assert records[0]["step_number"] == 4
        assert records[0]["tool_name"] == "ms_preprocessing_xcms"
        assert records[0]["method_identity"] == "ms_preprocessing_xcms"
        assert records[0]["effective_parameters"]["output_dir"] == result.results[0].output_dir
        assert records[0]["output_paths"][0] == os.path.realpath(result.results[0].output_dir)
        assert os.path.join(os.path.realpath(result.results[0].output_dir), "result.csv") in records[0]["output_paths"]

    def test_stage_loop_all_success(self, tmp_path):
        fake, state = make_fake_call()
        stages = [
            _stage(stage="S1", task="Use ms_preprocessing_xcms to preprocess"),
            _stage(stage="S2", task="Use ms_preprocessing_mzmine to preprocess"),
        ]
        res = asyncio.run(execute_plan(
            stages, config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert len(res.results) == 2
        assert all(r.status == "success" for r in res.results), [r.to_dict() for r in res.results]

    def test_params_defaults_filled(self, tmp_path):
        # The current frontdoor owns paths and forwards scientific options in
        # its nested parameters object.
        fake, state = make_fake_call()
        asyncio.run(execute_plan(
            [_stage()], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert state["last_args"]["output_dir"].endswith("ms_preprocessing_xcms/结果")

    def test_metadata_csv_injected_for_required_tools(self, tmp_path):
        fake, state = make_fake_call()
        meta = str(tmp_path / "metadata.csv")
        open(meta, "w", encoding="utf-8").write("sample,group\ns1,g1\n")
        table = tmp_path / "input" / "feature_table.csv"
        table.parent.mkdir()
        table.write_text("feature_id,mz,rt_med,S1,S2\nF1,100,1,10,20\nF2,200,2,30,40\n", encoding="utf-8")
        meta = str(tmp_path / "metadata.csv")
        open(meta, "w", encoding="utf-8").write("Sample,Group\nS1,A\nS2,B\n")
        st = _stage(task="Use statistics_supervised_pls_da to analyze", stage="S1",
                    parameters={"input_dir": str(table)})
        asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run"), metadata_csv_path=meta), call_tool=fake
        ))
        assert state["last_args"].get("metadata_csv") == meta

    def test_output_dir_canonicalized(self, tmp_path):
        fake, state = make_fake_call()
        st = _stage(parameters={"output_dir": str(tmp_path / "old_place")})
        asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert state["last_args"]["output_dir"].endswith("ms_preprocessing_xcms/结果")


class TestSkipAndFallback:
    def test_skip_marker(self):
        st = _stage(task="N/A — no processing needed")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir="/tmp/r"), call_tool=make_fake_call()[0]
        ))
        assert res.results[0].status == "skipped"
        assert res.results[0].skip_reason

    def test_no_tool_unresolved_skips_without_fallback(self):
        st = _stage(task="just process the spectra somehow")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir="/tmp/r"), call_tool=make_fake_call()[0]
        ))
        assert res.results[0].status == "skipped"
        assert "LLM 兜底" in (res.results[0].skip_reason or "")

    def test_llm_fallback_resolves_tool(self, tmp_path):
        fake, state = make_fake_call()
        st = _stage(task="just process the spectra somehow")

        def fallback(stage, stage_output_dirs):
            return {"tool_name": "ms_preprocessing_xcms", "parameters": {}}

        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake, llm_fallback=fallback
        ))
        assert res.stats["llm_fallback_calls"] == 1
        assert res.results[0].status == "success"

    def test_fallback_result_goes_through_validation(self, tmp_path):
        # 兜底返回未注册工具 → 仍被 M3 拦截跳过
        fake, state = make_fake_call()
        st = _stage(task="just process the spectra somehow")

        def fallback(stage, stage_output_dirs):
            return {"tool_name": "ghost_tool", "parameters": {}}

        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake, llm_fallback=fallback
        ))
        assert res.results[0].status == "skipped"


class TestRetryAndFailure:
    def test_retry_preserves_failed_output_without_deleting(self, tmp_path, monkeypatch):
        import shutil

        from src.executor import _clean_failed_output_dir

        run = tmp_path / "run"
        output = run / "mixOmics" / "结果"
        output.mkdir(parents=True)
        (output / "result.csv").write_text("a,b\nx,1\n")
        monkeypatch.setattr(shutil, "rmtree", lambda *a, **kw: pytest.fail("retry must retain evidence"))
        _clean_failed_output_dir(str(output), str(run), [])
        assert not output.exists()
        retained = list(run.parent.glob("[0-9]*/_failed_attempts/" + run.name + "/**/result.csv"))
        assert len(retained) == 1
        assert retained[0].read_text() == "a,b\nx,1\n"
        assert not list(run.rglob("result.csv"))
        archive = next(p for p in run.parent.iterdir() if p != run)
        from src.run_directories import TIMESTAMP_PATTERN
        assert TIMESTAMP_PATTERN.fullmatch(archive.name)
        assert json.loads((archive / "failed_attempt.json").read_text())["run_dir"] == str(run)

    def test_retry_recoverable_via_clean_output(self, tmp_path):
        # R4 行数不足（R1/R2 通过）→ clean_output 重跑 → 第二次行数达标成功
        fake, state = make_fake_call(row_counts=[1, 5])
        st = _stage(quality_check="result.csv ≥5 行")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert state["n"] == 2
        assert res.results[0].status == "success"

    def test_tool_error_no_fix(self, tmp_path):
        fake, state = make_fake_call(errors_until=99)
        res = asyncio.run(execute_plan(
            [_stage()], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert res.results[0].status == "failed"
        assert res.aborted is True  # FR-7.2：全部失败 → 中止
        assert res.abort_reason

    def test_all_failed_after_retries(self, tmp_path):
        fake, state = make_fake_call(row_counts=[1, 1, 1])
        st = _stage(quality_check="result.csv ≥5 行")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run"), max_retries=3), call_tool=fake
        ))
        assert state["n"] == 3
        assert res.results[0].status == "failed"
        # The final attempt is diagnostic evidence, not preparation for another retry.
        assert os.path.isfile(os.path.join(res.results[0].output_dir, "result.csv"))

    def test_empty_plan_raises(self):
        with pytest.raises(ValueError):
            asyncio.run(execute_plan([], config=RunConfig(run_output_dir="/tmp/r"), call_tool=make_fake_call()[0]))


class TestComparisonMode:
    def test_comparison_runs_multiple_tools(self, tmp_path):
        fake, state = make_fake_call()
        st = _stage(
            mode="comparison",
            task="Use ms_preprocessing_xcms and ms_preprocessing_mzmine to compare approaches",
            stage="Compare",
        )
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert len(res.results) == 2
        assert all(r.status == "success" for r in res.results), [r.to_dict() for r in res.results]
        # 输出目录互不覆盖
        dirs = [r.output_dir for r in res.results]
        assert len(set(dirs)) == 2


class TestInputConversion:
    def test_raw_input_auto_prepends_conversion(self, tmp_path):
        raw = tmp_path / "spectra.raw"
        raw.write_text("x", encoding="utf-8")
        fake, state = make_fake_call()
        st = _stage(parameters={"input_dir": str(raw)})
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert res.stats.get("input_conversion", "").startswith("自动补插转换阶段")
        assert len(res.results) == 2
        assert res.results[0].tool_name == "convert_raw_to_mzml_msconvert"
        assert res.results[1].tool_name == "ms_preprocessing_xcms"

    def test_existing_conversion_no_insert(self, tmp_path):
        fake, state = make_fake_call()
        st = _stage(
            task="Use convert_raw_to_mzml_msconvert then ms_preprocessing_xcms",
            parameters={"input_dir": str(tmp_path / "spectra.raw")},
        )
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert "input_conversion" not in res.stats


class TestPathRemap:
    def test_plan_paths_remapped(self, tmp_path):
        old_root = tmp_path / "old" / "run"
        new_root = tmp_path / "new" / "run"
        (new_root / "conv").mkdir(parents=True)
        fake, state = make_fake_call()
        st = _stage(parameters={"input_dir": str(old_root / "conv")})
        cfg = RunConfig(
            run_output_dir=str(new_root),
            path_remap={str(old_root): str(new_root)},
        )
        res = asyncio.run(execute_plan([st], config=cfg, call_tool=fake))
        assert res.results[0].status == "success"
        assert state["last_args"]["input_dir"] == str(new_root / "conv")


class TestParamDomainNormalization:
    def test_path_params_remain_explicit_for_current_tool(self):
        """当前接口继续保留调用方显式路径供工具适配层解析。"""
        from src.executor import _assemble_parameters
        from src.tool_registry import get_tool_registry

        reg = get_tool_registry()
        assembled = _assemble_parameters(
            "ms_preprocessing_xcms",
            {"input_dir": "/some/where", "output_dir": "/out/here"},
            reg, "",
        )
        assert assembled["input_dir"] == "/some/where"
        assert assembled["output_dir"] == "/out/here"
