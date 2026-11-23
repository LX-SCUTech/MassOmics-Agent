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
        "task": "Use data_preprocessing_xcms to preprocess",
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
            tool="data_preprocessing_xcms", tool_selection_version=1,
            parameters={"snthresh": 1000, "prefilter": [3, 10]},
        )
        result = asyncio.run(execute_plan(
            [stage], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake,
        ))
        assert result.stats["success"] == 1
        assert state["n"] == 1
        assert state["last_args"]["snthresh"] == 1000
        assert state["last_args"]["prefilter"] == [3, 10]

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
            stage="feature_detection:2:MZMine-Pipeline", tool="data_preprocessing_mzmine",
            parameters={"workflow": "official", "export_ms2": True},
            quality_check="检查 output_dir 下是否存在 feature_table.csv 和 spectra.mgf。"
                          "检查特征数量是否在合理范围（通常数千至数万）。",
            publish_artifacts=["__step_2_tool_1"],
        )
        result = asyncio.run(execute_plan(
            [stage], config=RunConfig(run_output_dir=str(tmp_path / "run"), artifact_manifest=manifest),
            call_tool=export_native,
        ))
        assert calls == ["data_preprocessing_mzmine"]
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
        assert res.stage_output_dirs[0]["output_dir"].endswith("XCMS-Centwave/结果")

    def test_stage_loop_all_success(self, tmp_path):
        fake, state = make_fake_call()
        stages = [
            _stage(stage="S1", task="Use data_preprocessing_xcms to preprocess"),
            _stage(stage="S2", task="Use spectral_annotation to annotate"),
        ]
        res = asyncio.run(execute_plan(
            stages, config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert len(res.results) == 2
        assert all(r.status == "success" for r in res.results)

    def test_params_defaults_filled(self, tmp_path):
        # FR-3.1/3.2：缺参用 MCP 签名 / 模板默认值补全
        fake, state = make_fake_call()
        asyncio.run(execute_plan(
            [_stage()], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert state["last_args"]["file_pattern"] == "*.mzML"  # MCP 默认
        assert state["last_args"]["polarity"] == "positive"    # 模板 key_params 默认

    def test_metadata_csv_injected_for_required_tools(self, tmp_path):
        fake, state = make_fake_call()
        meta = str(tmp_path / "metadata.csv")
        open(meta, "w", encoding="utf-8").write("sample,group\ns1,g1\n")
        st = _stage(task="Use statistical_analysis_mixomics to analyze", stage="S1")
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
        assert state["last_args"]["output_dir"].endswith("XCMS-Centwave/结果")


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
            return {"tool_name": "data_preprocessing_xcms", "parameters": {}}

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
            task="Use data_preprocessing_xcms and spectral_annotation to compare approaches",
            stage="Compare",
        )
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")), call_tool=fake
        ))
        assert len(res.results) == 2
        assert all(r.status == "success" for r in res.results)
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
        assert res.results[1].tool_name == "data_preprocessing_xcms"

    def test_existing_conversion_no_insert(self, tmp_path):
        fake, state = make_fake_call()
        st = _stage(
            task="Use convert_raw_to_mzml_msconvert then data_preprocessing_xcms",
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
    """装配层值域归一化（run_20260916_161223 回归）。

    `run_executor.py` 直跑路径不构造 PlanDocument，因此不经过 plan/schema.py 的
    validator —— `_assemble_parameters` 是这条路径上唯一的参数值防线。
    """

    def test_alias_normalized_before_tool_call(self, tmp_path):
        """polarity='POS' 在调用工具前被归一化为 'positive'（走完整执行链）。"""
        in_dir = tmp_path / "camera_in"
        in_dir.mkdir()
        (in_dir / "feature_table.csv").write_text(
            "feature_id,mz,rt,S1,S2,S3,S4\n"
            "F1,100.1,1.0,1000,1100,900,1050\n"
            "F2,200.2,2.0,2000,2100,1900,2050\n"
            "F3,300.3,3.0,3000,3100,2900,3050\n",
            encoding="utf-8",
        )
        args_seen = {}

        async def capture(name, args):
            args_seen.update(args)
            from agent_b.artifact_bridge import scan_output_as_tool_result

            output_dir = args["output_dir"]
            os.makedirs(output_dir, exist_ok=True)
            with open(os.path.join(output_dir, "feature_table_filtered.csv"), "w", encoding="utf-8") as handle:
                handle.write((in_dir / "feature_table.csv").read_text(encoding="utf-8"))
            return _Result(json.dumps(scan_output_as_tool_result(name, output_dir)))

        st = _stage(
            tool="redundant_feature_filtering_camera",
            parameters={"polarity": "POS", "input_dir": str(in_dir)},
        )
        cfg = RunConfig(run_output_dir=str(tmp_path / "run"))
        res = asyncio.run(execute_plan([st], config=cfg, call_tool=capture))
        assert res.results[0].status == "success", res.results[0]
        assert args_seen.get("polarity") == "positive"

    def test_illegal_value_clamped_by_template_before_tool_call(self, tmp_path):
        """真非法值（POSS）在到达工具前被 FR-2.2 回退为模板建议值，并留下警告。

        分层防御的实际行为（比"直接报错"更好）：
          - validate_stage 的 FR-2.2 依 PIPELINE_TEMPLATE.tool_overrides 检测越界
            （第 8 步注册了 polarity 的 allowed），把值回退为默认 positive；
          - 若该约束不存在，则由 _assemble_parameters 的 normalize_param 抛
            ValueError（见 test_param_domains 与 test_step3_camera 覆盖）。
        """
        args_seen = {}

        async def capture(name, args):
            args_seen.update(args)
            return _success_result(name, args["output_dir"])

        in_dir = tmp_path / "camera_in"
        in_dir.mkdir()
        (in_dir / "feature_table.csv").write_text(
            "feature_id,mz,rt,S1,S2,S3,S4\n"
            "F1,100.1,1.0,1000,1100,900,1050\n"
            "F2,200.2,2.0,2000,2100,1900,2050\n",
            encoding="utf-8",
        )
        st = _stage(
            tool="redundant_feature_filtering_camera",
            parameters={"polarity": "POSS", "input_dir": str(in_dir)},
        )
        cfg = RunConfig(run_output_dir=str(tmp_path / "run"), max_retries=1)
        res = asyncio.run(execute_plan([st], config=cfg, call_tool=capture))
        assert args_seen.get("polarity") == "positive", "越界值必须被回退后才交给工具"

    def test_illegal_value_without_template_constraint_is_rejected(self, tmp_path):
        """无模板约束的工具：装配层 normalize_param 直接拒绝，不触达工具调用。"""
        called = []

        async def fake(name, args):
            called.append(args)
            return _success_result(name, args["output_dir"])

        # data_preprocessing_pitracer 的值域只在 plan/param_domains，未注册到
        # PIPELINE_TEMPLATE，因此不会被 FR-2.2 回退 —— 走装配层拒绝路径。
        st = _stage(
            tool="data_preprocessing_pitracer",
            parameters={"tolerance_mode": "auto", "input_dir": str(tmp_path)},
        )
        cfg = RunConfig(run_output_dir=str(tmp_path / "run"), max_retries=1)
        res = asyncio.run(execute_plan([st], config=cfg, call_tool=fake))
        assert res.results[0].status == "failed"
        assert called == [], "非法参数值不应触达工具调用"
        issues = " ".join(res.results[0].issues or [])
        assert "tolerance_mode" in issues

    def test_unconstrained_params_untouched(self, tmp_path):
        """未入值域表的参数原样透传，避免误伤同名不同义的参数。"""
        from src.executor import _assemble_parameters
        from src.tool_registry import get_tool_registry

        reg = get_tool_registry()
        assembled = _assemble_parameters(
            "redundant_feature_filtering_camera",
            {"ppm": 12.5, "cor_eic_th": 0.8, "filter_by_ips": False},
            reg, "",
        )
        assert assembled["ppm"] == 12.5
        assert assembled["cor_eic_th"] == 0.8
        assert assembled["filter_by_ips"] is False

    def test_case_sensitive_values_preserved(self):
        """大写敏感值（BH / TIC）不被小写化。"""
        from src.executor import _assemble_parameters
        from src.tool_registry import get_tool_registry

        reg = get_tool_registry()
        assert _assemble_parameters(
            "kegg_compound_enrichment", {"padj_method": "BH"}, reg, ""
        )["padj_method"] == "BH"
        assert _assemble_parameters(
            "redundant_feature_filtering_ramclust", {"normalize_method": "TIC"}, reg, ""
        )["normalize_method"] == "TIC"

    def test_path_params_not_normalized(self, tmp_path):
        """执行器托管/路径类参数不参与值域归一化。"""
        from src.executor import _assemble_parameters
        from src.tool_registry import get_tool_registry

        reg = get_tool_registry()
        assembled = _assemble_parameters(
            "redundant_feature_filtering_camera",
            {"input_dir": "/some/where", "output_dir": "/out/here"},
            reg, "",
        )
        assert assembled["input_dir"] == "/some/where"
        assert assembled["output_dir"] == "/out/here"
