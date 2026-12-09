"""M3 方案校验模块单元测试（T3.1~T3.11，FR-2.0~2.4）。"""

import os

import pytest

from src.plan_parser import Stage
from src.plan_validation import ValidatedStage, resolve_tool_name, validate_stage

# 测试用假注册表（不加载真实 FastMCP）
FAKE_REG = {
    "data_transformation_proteowizard": {
        "name": "data_transformation_proteowizard",
        "category": "data_conversion",
        "params": {"input_dir": {}, "output_dir": {}},
        "defaults": {},
    },
    "data_preprocessing_xcms": {
        "name": "data_preprocessing_xcms",
        "category": "data_preprocessing",
        "params": {"input_dir": {}, "output_dir": {}, "polarity": {}},
        "defaults": {},
    },
    "ms_preprocessing_xcms": {
        "name": "ms_preprocessing_xcms",
        "category": "data_preprocessing",
        "params": {"input_dir": {}, "output_dir": {}, "parameters": {}},
        "defaults": {},
    },
    "peak_alignment_xcms_loess": {
        "name": "peak_alignment_xcms_loess",
        "category": "peak_alignment",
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
            "use_fdr": {},
        },
        "defaults": {},
    },
    "spectral_annotation": {
        "name": "spectral_annotation",
        "category": "library_matching",
        "params": {"input_mgf": {}, "output_dir": {}, "min_cosine": {}},
        "defaults": {},
    },
    "no_category_tool": {
        "name": "no_category_tool",
        "category": "unknown",
        "params": {"output_dir": {}},
        "defaults": {},
    },
}


def _stage(**overrides):
    base = {
        "stage": "Stage 1: Format Conversion",
        "task": "Use data_transformation_proteowizard to convert raw files",
        "parameters": {},
        "expected_output": "mzML files",
        "quality_check": "contains ≥1 files",
    }
    base.update(overrides)
    return Stage.from_dict(base)


# ---------- FR-2.0 工具名解析 ----------


class TestToolResolution:
    def test_structured_field_priority(self):
        st = _stage(tool="data_preprocessing_xcms", task="irrelevant text")
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.tool_name == "data_preprocessing_xcms"
        assert vs.tool_source == "structured_field"

    def test_task_text_whole_word_match(self):
        vs = validate_stage(_stage(), registry=FAKE_REG)
        assert vs.tool_name == "data_transformation_proteowizard"
        assert vs.tool_source == "task_text"

    def test_task_text_longest_match_wins(self):
        st = _stage(task="Use peak_alignment_xcms_loess to align, not peak_alignment")
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.tool_name == "peak_alignment_xcms_loess"

    def test_use_prefix_token_alias(self):
        # "Use data_preprocessing" 无全词匹配，走 "Use <token>" 前缀匹配
        st = _stage(task="Use data_preprocessing to preprocess the raw spectra")
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.tool_name == "data_preprocessing_xcms"

    def test_case_insensitive(self):
        st = _stage(task="Use DATA_PREPROCESSING_XCMS to preprocess")
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.tool_name == "data_preprocessing_xcms"

    def test_task_path_embedded_tool_name_not_selected(self):
        # T1.8 回归：task 内嵌绝对路径含其他注册工具名，不得劫持工具选择
        # （路径 .../data_conversion/convert_raw_to_mzml_msconvert/ 中的工具名更长，
        #   旧逻辑按最长全词匹配会误选，正确应取 "Use" 指令主体）。
        st = _stage(
            task=(
                "Use data_preprocessing_xcms to perform peak picking on the mzML files in "
                "/data2/run/data_conversion/convert_raw_to_mzml_msconvert/, outputting to "
                "/data2/run/data_preprocessing/data_preprocessing_xcms/"
            )
        )
        tool_name, source = resolve_tool_name(st, FAKE_REG)
        assert tool_name == "data_preprocessing_xcms"
        assert source == "task_text"

    def test_no_match_needs_llm_fallback(self):
        st = _stage(task="Preprocess the spectra with an arbitrary method")
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.needs_llm_fallback is True
        assert vs.skipped is False

    def test_empty_task_no_tool(self):
        st = _stage(task="", tool=None)
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.needs_llm_fallback is True

    def test_resolve_chinese_description_no_hit(self):
        tool_name, source = resolve_tool_name(_stage(task="做峰检测与对齐"), FAKE_REG)
        assert tool_name is None
        assert source is None


# ---------- FR-2.1 存在性 ----------


class TestExistence:
    def test_unregistered_tool_skips(self):
        st = _stage(tool="ghost_tool")
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.skipped is True
        assert "未注册" in (vs.skip_reason or "")

    def test_registered_tool_not_skipped(self):
        vs = validate_stage(_stage(), registry=FAKE_REG)
        assert vs.skipped is False
        assert vs.needs_llm_fallback is False


# ---------- FR-2.2 参数合法性 ----------


class TestParams:
    @pytest.mark.parametrize("tool,params", [
        ("data_preprocessing_xcms", {"snthresh": 1000, "prefilter": [3, 10]}),
        ("statistical_analysis_simca", {"n_permutations": 7}),
    ])
    def test_reviewed_scientific_choice_not_replaced_by_template(self, tool, params):
        from src.tool_registry import get_tool_registry

        stage = _stage(tool=tool, parameters=params, tool_selection_version=1)
        result = validate_stage(stage, registry=get_tool_registry())
        for name, value in params.items():
            assert result.parameters[name] == value
        assert not any("回退" in warning for warning in result.warnings)

    def test_reviewed_invalid_type_fails_without_default_substitution(self):
        from src.tool_registry import get_tool_registry

        # Current B exposes metadata_csv as a top-level string argument on PLS-DA.
        # A wrong type must be rejected before any default or coercion is applied.
        stage = _stage(tool="statistics_supervised_pls_da",
                       parameters={"metadata_csv": 42}, tool_selection_version=1)
        with pytest.raises(ValueError, match="Reviewed tool parameter.*metadata_csv"):
            validate_stage(stage, registry=get_tool_registry())
        assert stage.parameters["metadata_csv"] == 42

    @pytest.mark.parametrize("tool", [
        "library_match_cosine", "library_match_jaccard", "library_match_spectral_entropy",
        "library_match_spec2vec", "library_match_ms2deepscore", "library_match_blink",
        "library_match_msbert",
    ])
    def test_library_top_k_is_not_replaced_by_networking_default(self, tool):
        stage = _stage(tool=tool, parameters={"top_k": 3})
        result = validate_stage(stage, registry={tool: {"category": "library_matching"}})
        assert result.parameters["top_k"] == 3
        assert not result.warnings

    def test_networking_preserves_valid_explicit_top_k(self):
        tool = "molecular_networking_fbmn"
        stage = _stage(tool=tool, parameters={"top_k": 3})
        result = validate_stage(stage, registry={tool: {"category": "networking"}})
        assert result.parameters["top_k"] == 3

    def test_out_of_range_clamped_to_template(self):
        st = _stage(
            tool="statistical_analysis_mixomics",
            parameters={"pvalue_threshold": 1.2, "log2fc_threshold": -5.0},
        )
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.parameters["pvalue_threshold"] == 0.05
        assert vs.parameters["log2fc_threshold"] == 1.0
        assert any("越界" in w for w in vs.warnings)

    def test_in_range_untouched(self):
        st = _stage(
            tool="statistical_analysis_mixomics",
            parameters={"pvalue_threshold": 0.05, "log2fc_threshold": 1.0},
        )
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.parameters["pvalue_threshold"] == 0.05
        assert not any("越界" in w for w in vs.warnings)

    def test_tool_override_priority(self):
        # spectral_annotation 的 min_cosine 区间是 [0.3, 0.9]（tool_overrides），
        # 全局约束是 [0.6, 0.8]。0.85 在 override 范围内、全局范围外。
        st = _stage(tool="spectral_annotation", parameters={"min_cosine": 0.85})
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.parameters["min_cosine"] == 0.85

    def test_allowed_values_violation(self):
        # Positive matched-peak counts are valid even outside former recommendation shortlist.
        st = _stage(
            tool="data_preprocessing_xcms",
            parameters={"min_matched_peaks": 9},
        )
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.parameters["min_matched_peaks"] == 9

    def test_fractional_value_clamped_to_integer_default(self):
        """run_20260917_144141：multiple=1.5 落在 [1,20] 内，min/max 抓不到，
        必须由 type=integer 分支回退默认值，否则 FastMCP 抛 int_from_float。"""
        tool = "batch_effect_correction_metnormalizer"
        st = _stage(tool=tool, parameters={"multiple": 1.5})
        vs = validate_stage(st, registry={tool: {"category": "batch_effect_correction"}})
        assert vs.parameters["multiple"] == 5
        assert any("越界" in w and "multiple" in w for w in vs.warnings)

    def test_integral_float_is_not_clamped(self):
        """5.0 / "5" 是 pydantic 能接受的形式，不能误判为非法。"""
        tool = "batch_effect_correction_metnormalizer"
        for value in (5, 5.0, "5"):
            st = _stage(tool=tool, parameters={"multiple": value})
            vs = validate_stage(st, registry={tool: {"category": "batch_effect_correction"}})
            assert vs.parameters["multiple"] == value
            assert not any("multiple" in w for w in vs.warnings)


# ---------- FR-2.3 依赖文件存在性 ----------


class TestDependency:
    def test_existing_input_ok(self, tmp_path):
        d = tmp_path / "in"
        d.mkdir()
        st = _stage(tool="data_preprocessing_xcms", parameters={"input_dir": str(d)})
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.skipped is False
        assert vs.parameters["input_dir"] == str(d)

    def test_missing_input_relocated(self, tmp_path):
        d = tmp_path / "out"
        d.mkdir()
        (d / "spectra.mgf").write_text("BEGIN IONS\nEND IONS\n", encoding="utf-8")
        stage_dirs = [{"stage": "S1", "tool": "t", "output_dir": str(d)}]
        st = _stage(
            tool="spectral_annotation",
            parameters={"input_mgf": str(tmp_path / "missing" / "spectra.mgf")},
        )
        vs = validate_stage(st, registry=FAKE_REG, stage_output_dirs=stage_dirs)
        assert vs.skipped is False
        assert vs.parameters["input_mgf"] == str(d / "spectra.mgf")

    def test_unlocatable_input_skips(self):
        st = _stage(
            tool="spectral_annotation",
            parameters={"input_mgf": "/nonexistent/ghost.mgf"},
        )
        vs = validate_stage(st, registry=FAKE_REG, stage_output_dirs=[])
        assert vs.skipped is True
        assert "FR-2.3" in (vs.skip_reason or "")


# ---------- FR-2.4 输出目录规范化 ----------


class TestOutputDir:
    def test_canonical_path(self):
        st = _stage(tool="ms_preprocessing_xcms", parameters={"output_dir": "/tmp/old"})
        vs = validate_stage(st, registry=FAKE_REG, run_output_dir="/run/123")
        assert vs.output_dir == os.path.join("/run/123", "ms_preprocessing_xcms", "结果")
        assert vs.parameters["output_dir"] == vs.output_dir
        assert any("规范化" in w for w in vs.warnings)

    def test_no_run_output_dir_keeps_unchanged(self):
        st = _stage(tool="data_preprocessing_xcms", parameters={"output_dir": "/tmp/old"})
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.parameters["output_dir"] == "/tmp/old"

    def test_unknown_category_warns(self):
        st = _stage(tool="no_category_tool", parameters={"output_dir": "/tmp/old"})
        vs = validate_stage(st, registry=FAKE_REG, run_output_dir="/run/123")
        assert vs.parameters["output_dir"] == "/tmp/old"
        assert any("类别未知" in w for w in vs.warnings)


# ---------- 接口组装 ----------


class TestInterface:
    def test_returns_validated_stage(self):
        vs = validate_stage(_stage(), registry=FAKE_REG)
        assert isinstance(vs, ValidatedStage)
        d = vs.to_dict()
        assert d["stage"] == "Stage 1: Format Conversion"
        assert d["tool_name"] == "data_transformation_proteowizard"
        assert d["skipped"] is False

    def test_skip_decision_shape(self):
        vs = validate_stage(_stage(tool="ghost_tool"), registry=FAKE_REG)
        d = vs.to_dict()
        assert d["skipped"] is True
        assert d["skip_reason"]

    def test_llm_fallback_flag_shape(self):
        vs = validate_stage(_stage(task="arbitrary text"), registry=FAKE_REG)
        d = vs.to_dict()
        assert d["needs_llm_fallback"] is True


# ---------- T3.11 失败注入 ----------


class TestFailureInjection:
    def test_fake_tool_name_skips(self):
        vs = validate_stage(_stage(tool="not_a_real_tool_xyz"), registry=FAKE_REG)
        assert vs.skipped is True

    def test_illegal_param_clamped(self):
        st = _stage(
            tool="statistical_analysis_mixomics",
            parameters={"pvalue_threshold": 5.0},
        )
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.parameters["pvalue_threshold"] == 0.05

    def test_missing_file_skips(self):
        st = _stage(
            tool="spectral_annotation",
            parameters={"input_mgf": "/no/such/file.mgf"},
        )
        vs = validate_stage(st, registry=FAKE_REG)
        assert vs.skipped is True
