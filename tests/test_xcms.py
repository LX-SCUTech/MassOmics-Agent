"""XCMS CentWave 工具单元测试：R 脚本生成逻辑 + 质量摘要 + refineChromPeaks + 模板约束。

不运行真实 R（离线套件）：拦截 subprocess.run，在临时 R 脚本被删除前读走内容，
断言生成的 R 代码符合官方 XCMS 管线（CentWave / Obiwarp / PeakDensity / gap fill）
且质量摘要统计与可选 refineChromPeaks 后处理正确注入。

M15 补充覆盖两个 mzML 级 RT 对齐专用工具：
  - peak_alignment_xcms_obiwarp_impl（ObiwarpParam 曲线法）
  - peak_alignment_xcms_loess_peakgroups_impl（PeakGroupsParam LOESS 法）
"""

import os
from pathlib import Path
import re
import subprocess
import types

import pytest

from src.pipeline_template import validate_params_against_template
from src.tools.XCMS import (
    data_preprocessing_xcms_impl,
    peak_alignment_xcms_loess_impl,
    peak_alignment_xcms_loess_peakgroups_impl,
    peak_alignment_xcms_obiwarp_impl,
)

_QUALITY_SUMMARY = "data_preprocessing_xcms_quality_summary.txt"


@pytest.mark.parametrize("pattern", ["*.mzml", "*.MZML", "*.MzML", ".mzml", "mzml", ".MzML"])
def test_xcms_default_glob_case_matches_converter_output(pattern):
    import re

    from src.tools.XCMS import _xcms_file_pattern

    translated = _xcms_file_pattern(pattern)
    assert re.search(translated, "DY-1-1.mzML")
    assert not re.search(translated, "DY-1-1.raw")
    assert _xcms_file_pattern(r"^sample_[0-9]+\.mzML$") == r"^sample_[0-9]+\.mzML$"


def _capture_r_script(monkeypatch: pytest.MonkeyPatch) -> dict:
    """拦截 subprocess.run，在临时 R 文件被删除前读走其内容。"""
    captured: dict = {}

    class _FakeRun:
        def __call__(self, *args, **kwargs):
            r_file = args[0][1]
            with open(r_file, encoding="utf-8") as f:
                captured["script"] = f.read()
            # Script-rendering tests emulate the required producer handoff;
            # they make no claim that these fixture peaks were extracted by R.
            root = Path(re.search(r'^output_dir <- "([^"]+)"', captured["script"], re.M).group(1))
            (root / "_provenance").mkdir(parents=True, exist_ok=True)
            (root / "feature_table.csv").write_text("feature_id,mz,rt_med,S1,S2\nF1,100,10,1000,1100\n")
            (root / "_provenance" / "feature_measurement_state.csv").write_text(
                "feature_id,S1,S2\nF1,detected,detected\n")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    return captured


@pytest.fixture
def r_script(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """运行 data_preprocessing_xcms_impl（R 被 mock），返回捕获的 R 脚本字符串。"""

    def _run(**overrides) -> str:
        captured = _capture_r_script(monkeypatch)
        params = {
            "input_dir": str(tmp_path / "input"),
            "output_dir": str(tmp_path / "out"),
        }
        params.update(overrides)
        data_preprocessing_xcms_impl(**params)
        assert "script" in captured, "subprocess.run 未被调用（未捕获到 R 脚本）"
        return captured["script"]

    return _run


@pytest.fixture
def obiwarp_script(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """运行 peak_alignment_xcms_obiwarp_impl（R 被 mock），返回捕获的 R 脚本字符串。"""

    def _run(**overrides) -> str:
        captured = _capture_r_script(monkeypatch)
        params = {
            "input_dir": str(tmp_path / "input"),
            "output_dir": str(tmp_path / "out"),
        }
        params.update(overrides)
        peak_alignment_xcms_obiwarp_impl(**params)
        assert "script" in captured, "subprocess.run 未被调用（未捕获到 R 脚本）"
        return captured["script"]

    return _run


@pytest.fixture
def loess_peakgroups_script(tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """运行 peak_alignment_xcms_loess_peakgroups_impl（R 被 mock），返回捕获的 R 脚本字符串。"""

    def _run(**overrides) -> str:
        captured = _capture_r_script(monkeypatch)
        params = {
            "input_dir": str(tmp_path / "input"),
            "output_dir": str(tmp_path / "out"),
        }
        params.update(overrides)
        peak_alignment_xcms_loess_peakgroups_impl(**params)
        assert "script" in captured, "subprocess.run 未被调用（未捕获到 R 脚本）"
        return captured["script"]

    return _run


def test_default_script_has_core_pipeline_and_no_refine(r_script):
    s = r_script()
    assert "CentWaveParam(" in s
    assert "ObiwarpParam(" in s
    assert "PeakDensityParam(" in s
    assert "fillChromPeaks(xdata, param = ChromPeakAreaParam())" in s
    assert "refine_peaks <- FALSE" in s
    # refine 块是 R 运行时条件：代码文本总在，但默认值保证运行时跳过
    assert "if (refine_peaks) {" in s


def test_refine_peaks_adds_merge_neighboring(r_script):
    s = r_script(refine_peaks=True, refine_expand_rt=4.0, refine_expand_mz=0.05, refine_min_prop=0.5)
    assert "refine_peaks <- TRUE" in s
    assert "refineChromPeaks(" in s
    assert "MergeNeighboringPeaksParam(" in s
    # 参数经 R 变量注入，值通过变量赋值流入
    assert "refine_expand_rt <- 4.0" in s
    assert "refine_expand_mz <- 0.05" in s
    assert "refine_min_prop <- 0.5" in s


def test_params_flow_into_script(r_script):
    s = r_script(ppm=15, peakwidth=(3, 8), snthresh=8, prefilter=(2, 200))
    assert "ppm <- 15" in s
    assert "peakwidth <- c(3, 8)" in s
    assert "snthresh <- 8" in s
    assert "prefilter <- c(2, 200)" in s


def test_quality_summary_stats_are_emitted(r_script):
    s = r_script()
    assert _QUALITY_SUMMARY in s
    assert "writeLines(qs_lines, quality_summary_path)" in s
    assert "Peak width (rtmax-rtmin, s) quantiles" in s
    assert "WARNING: unusually low peak count" in s
    assert "RT correction: median abs shift" in s
    assert "Gap-filling:" in s
    assert "Features passing official blank flag:" in s
    assert "Features with matched MS2:" in s


def test_quality_summary_filename_convention(r_script):
    r_script()
    assert "summary" in _QUALITY_SUMMARY
    assert _QUALITY_SUMMARY.endswith(".txt")


def test_preprocessing_keeps_ms2_in_aligned_object_and_uses_indexed_matching(r_script):
    s = r_script(noise=1234, extract_ms2=True)
    assert "extract_ms2 <- TRUE" in s
    assert "noise <- 1234" in s
    assert "noise = noise" in s
    assert "findChromPeaks(raw_data, param = cwp, msLevel = 1L)" in s
    assert "ms2_order <- order(ms2_premz)" in s
    assert "findInterval(target_mz - mz_error, sorted_premz)" in s
    assert "selected_spectra <- xdata[matched_scan_idx]" in s
    assert "filterMsLevel(raw_data, 2)" not in s
    assert "if (!hasChromPeaks(xdata))" in s


def test_preprocessing_skips_ms2_association_by_default(r_script):
    s = r_script()
    assert "extract_ms2 <- FALSE" in s
    assert "if (extract_ms2) {" in s
    assert "MS2 association skipped (extract_ms2=FALSE)" in s


def test_mgf_charge_comes_from_precursor_metadata(r_script):
    s = r_script()
    assert "precursorCharge(selected_spectra)" in s
    assert "polarity(selected_spectra)" in s
    assert 'sprintf("CHARGE=%d%s"' in s
    assert '"CHARGE=1+"' not in s


def test_default_mzml_pattern_is_r_regex(r_script):
    s = r_script()
    assert 'file_pattern <- "\\\\.mzML$"' in s
    assert 'pattern = file_pattern' in s
    assert 'pattern = "*.mzML"' not in s


def test_blank_filter_uses_official_grouping_and_flag(r_script):
    s = r_script()
    assert 'sample_groups[blank_idx] <- NA_integer_' in s
    assert 'sampleGroups = sample_groups' in s
    assert 'sample_means <- rowMeans(feature_matrix[, sample_idx' in s
    assert 'sample_means < blank_ratio_threshold * blank_means' in s
    assert 'feature_def$possible_contaminants <- possible_contaminants' in s


def test_canonical_xcms_artifacts_are_exported(r_script):
    s = r_script()
    assert 'saveRDS(xdata, file.path(output_dir, "xcms_object.rds"))' in s
    assert 'feature_definitions.csv' in s
    assert 'feature_values_into.csv' in s
    assert 'xcms_process_history.txt' in s


def test_template_validates_xcms_params():
    res = validate_params_against_template("", "data_preprocessing_xcms", {"ppm": 100, "snthresh": 50})
    assert not res["is_valid"]
    ppm_violation = next(v for v in res["violations"] if v["param"] == "ppm")
    assert ppm_violation["suggested"] == 15
    sn_violation = next(v for v in res["violations"] if v["param"] == "snthresh")
    assert sn_violation["suggested"] == 10


def test_template_accepts_default_xcms_params():
    res = validate_params_against_template("", "data_preprocessing_xcms", {"ppm": 15})
    assert res["is_valid"]


# ============================= peak_alignment_xcms_obiwarp_impl =============================


def test_obiwarp_script_has_core_pipeline(obiwarp_script):
    """验证点：Obiwarp 对齐专用脚本含完整核心管线（峰检测→对齐→分组→补峰→特征表），
    且不含预处理全家桶的 blank 过滤 / MS2 提取标志（区别于 data_preprocessing_xcms_impl）。"""
    s = obiwarp_script()
    assert "findChromPeaks(ms1_data, param = cwp)" in s
    assert "ObiwarpParam" in s
    assert "adjustRtime(xdata, param = do.call(ObiwarpParam, obiwarp_args))" in s
    assert "groupChromPeaks(xdata, param = pdp)" in s
    assert "fillChromPeaks(xdata, param = ChromPeakAreaParam())" in s
    assert 'featureValues(xdata, value = "into")' in s
    # 对齐专用工具：无 blank 过滤与 MS2 提取标志
    assert "blank_ratio_threshold" not in s
    assert "filterMsLevel(raw_data, 2)" not in s
    assert "match_ms2" not in s
    assert "sample_groups[blank_idx] <- NA_integer_" in s
    assert "sampleGroups = sample_groups" in s


def test_obiwarp_params_flow_into_script(obiwarp_script):
    """验证点：bin_size/dist_fun/local_alignment/rtime_difference_threshold/bw/min_fraction/
    min_samples 经 R 变量赋值流入脚本，且 local_alignment 布尔值正确渲染为 TRUE/FALSE。"""
    s = obiwarp_script(
        bin_size=0.5,
        dist_fun="cor",
        local_alignment=True,
        rtime_difference_threshold=10.0,
        bw=3,
        min_fraction=0.3,
        min_samples=1,
    )
    assert "binSize <- 0.5" in s
    assert 'distFun <- "cor"' in s
    assert "localAlignment <- TRUE" in s
    assert "rtimeDifferenceThreshold <- 10.0" in s
    assert "bw <- 3" in s
    assert "minFraction <- 0.3" in s
    assert "minSamples <- 1" in s

    s_false = obiwarp_script(local_alignment=False)
    assert "localAlignment <- FALSE" in s_false


def test_obiwarp_blank_pattern_flows_into_r_script(obiwarp_script):
    s = obiwarp_script(blank_pattern="^blank_")
    assert 'blank_pattern <- "^blank_"' in s
    assert 'file_pattern <- "\\\\.mzML$"' in s


def test_obiwarp_center_sample_none_omits_param(obiwarp_script):
    """验证点：center_sample=None 时脚本不含 centerSample（交由 xcms 官方默认自动选参考）；
    center_sample=3 时渲染为 as.integer(3) 注入 obiwarp_args。"""
    s_none = obiwarp_script(center_sample=None)
    # 脚本注释会提及 centerSample，故断言的是不含参数赋值语句（真正决定是否传给 ObiwarpParam）
    assert "obiwarp_args$centerSample" not in s_none

    s_three = obiwarp_script(center_sample=3)
    assert "obiwarp_args$centerSample <- as.integer(3)" in s_three


# ============================= peak_alignment_xcms_loess_peakgroups_impl =============================


def test_loess_peakgroups_has_core_pipeline(loess_peakgroups_script):
    """验证点：LOESS 对齐专用脚本含官方 PeakGroups 工作流要素：峰检测、PeakGroupsParam、
    adjustRtime、两次 groupChromPeaks（hook 分组 + 最终分组）、fillChromPeaks。"""
    s = loess_peakgroups_script()
    assert "findChromPeaks(ms1_data, param = cwp)" in s
    assert "PeakGroupsParam(" in s
    assert "adjustRtime(" in s
    assert "PeakDensityParam(" in s
    assert s.count("groupChromPeaks(") == 2
    assert "fillChromPeaks(xdata, param = ChromPeakAreaParam())" in s
    assert "sample_groups[blank_idx] <- NA_integer_" in s
    assert "sampleGroups = sample_groups" in s
    assert 'file_pattern <- "\\\\.mzML$"' in s


def test_loess_peakgroups_workflow_order(loess_peakgroups_script):
    """验证点：官方 PeakGroups 流程顺序——初始 groupChromPeaks（hook 峰）必须在
    adjustRtime(PeakGroupsParam) 之前，最终 groupChromPeaks 必须在其之后。"""
    s = loess_peakgroups_script()
    hook_idx = s.index("groupChromPeaks(xdata, param = pdp_hook)")
    adjust_idx = s.index("adjustRtime(")
    peakgroups_idx = s.index("PeakGroupsParam(")
    final_idx = s.index("groupChromPeaks(xdata, param = pdp_final)")
    assert hook_idx < adjust_idx < final_idx
    assert hook_idx < peakgroups_idx < final_idx


def test_loess_peakgroups_params_flow(loess_peakgroups_script):
    """验证点：span/peakgroups_min_fraction/extra_peaks/family 流入 PeakGroupsParam；
    family 经 smoothFamily 变量注入，且默认 gaussian 渲染正确。"""
    s = loess_peakgroups_script(
        span=0.4,
        peakgroups_min_fraction=0.8,
        extra_peaks=2,
        family="symmetric",
    )
    assert "span <- 0.4" in s
    assert "peakgroupsMinFraction <- 0.8" in s
    assert "extraPeaks <- 2" in s
    assert 'smoothFamily <- "symmetric"' in s
    # PeakGroupsParam 显式引用这些变量
    assert "span = span" in s
    assert "minFraction = peakgroupsMinFraction" in s
    assert "extraPeaks = extraPeaks" in s
    assert "family = smoothFamily" in s

    s_gaussian = loess_peakgroups_script(family="gaussian")
    assert 'smoothFamily <- "gaussian"' in s_gaussian


def test_loess_peakgroups_quality_summary_has_peak_groups(loess_peakgroups_script):
    """验证点：质量摘要新增 Peak groups used 指标（只读 processHistory 提取实际峰组数，
    即官方 message "using N peak groups" 的 N）。"""
    s = loess_peakgroups_script()
    assert "processHistory(xdata)" in s
    assert "peakGroupsMatrix" in s
    assert 'sprintf("Peak groups used: %d", pg_groups_n)' in s


def _fake_run_failure(captured: dict):
    """构造 subprocess.run mock：returncode=1 且 stderr 含 R 报错，捕获 argv 与 R 脚本。"""
    class _FailRun:
        def __call__(self, *args, **kwargs):
            with open(args[0][1], encoding="utf-8") as f:
                captured["script"] = f.read()
            return types.SimpleNamespace(
                returncode=1,
                stdout="",
                stderr="Error in .obiwarp(object_sub, param = param) :\n"
                       "  Can not perform a retention time correction on less than two files.",
            )
    return _FailRun()


def test_obiwarp_r_error_includes_stderr(monkeypatch, tmp_path):
    """验证点：R 失败时抛 RuntimeError，消息须含 R 侧 stderr 尾部
    （调用方写 error.txt 时可直接呈现具体报错，而非仅 exit status 1）。"""
    captured: dict = {}
    monkeypatch.setattr(subprocess, "run", _fake_run_failure(captured))
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    with pytest.raises(RuntimeError, match="Can not perform a retention time correction"):
        peak_alignment_xcms_obiwarp_impl(
            input_dir=str(tmp_path / "input"),
            output_dir=str(tmp_path / "out"),
        )


def _write_feature_table(path, sample: float) -> None:
    """写一张运行级特征表 CSV（20 特征）。"""
    lines = ["feature_id,mz,rt_med,SAMPLE"]
    for i in range(20):
        lines.append(f"F{i},{100.0 + i},{10.0 + i * 0.1},{sample}")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def test_loess_rt_outlier_k_flows_and_guard_present(tmp_path, monkeypatch):
    """验证点：rt_outlier_k 参数流入特征表 loess R 脚本——guard 段存在
    （残差超 k×MAD 剔除后重拟合），且作为第 7 个 R 参数传入 subprocess。"""
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    out_dir = tmp_path / "out"
    _write_feature_table(os.path.join(in_dir, "A.csv"), sample=1.0)
    _write_feature_table(os.path.join(in_dir, "B.csv"), sample=2.0)

    captured: dict = {}

    class _FakeRun:
        def __call__(self, argv, **kwargs):
            captured["argv"] = argv
            with open(argv[1], encoding="utf-8") as f:
                captured["script"] = f.read()
            for nm in ("A", "B"):
                with open(os.path.join(argv[4], f"{nm}_rt_corrected.csv"), "w",
                          encoding="utf-8") as fh:
                    fh.write("feature_id,mz,rt_med,SAMPLE,rt_corrected,run_id\n")
                    fh.write(f"F0,100.0,10.0,1.0,10.0,{nm}.csv\n")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")

    peak_alignment_xcms_loess_impl(
        input_dir=str(in_dir), output_dir=str(out_dir), rt_outlier_k=5.0,
    )
    assert captured["argv"][-1] == "5.0"
    s = captured["script"]
    assert "rt_outlier_k <- as.numeric(args[7])" in s
    assert "stats::mad(resid, na.rm = TRUE)" in s
    assert "剔除异常对" in s
