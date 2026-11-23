# tests/test_lcms_mzmine_method.py
# LC-MS MZmine 方法学回归测试（离线，mock subprocess）。
#
# 覆盖已核实证据（本机 MZmine 4.3）：
#   - ScanSelectionParameter 读取 <retention_time><min>..</min><max>..</max></retention_time>；
#     旧实现写 `rt_range` 字符串会被静默忽略；
#   - MS1 检测/ADAP 构建受 RT 约束，MS2 全 RT 兼容；
#   - IsotopeGrouper "Monotonic shape"、JoinAligner "Require same charge state" 可配置；
#   - MS/MS scan pairing 的 "MS1 to MS2 precursor tolerance (m/z)" 与 RT 过滤模式
#     （"Use tolerance" 读数值 / "Use feature edges" 忽略数值）；
#   - 运行证据：batch XML、完整日志、请求参数与日志版本始终落盘，退出码 0 不单独判成功。
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from src.tools import MZmine
from src.tools.MZmine import (
    _build_adap_batch_xml,
    _build_official_pipeline_batch_xml,
    _extract_mzmine_version_from_log,
    _ms2_pairing_parameters,
    _scan_filter_xml,
    _validate_rt_range,
    data_preprocessing_mzmine_impl,
)


def _official_xml(**overrides) -> str:
    args = dict(
        mzml_files=["/in/a.mzML"],
        output_dir="/out",
        mass_detector="Centroid",
        ms1_noise_level=1000.0,
        ms2_noise_level=100.0,
    )
    args.update(overrides)
    return _build_official_pipeline_batch_xml(**args)


def _steps(root, method_suffix: str):
    return [step for step in root.findall("batchstep")
            if (step.get("method") or "").endswith(method_suffix)]


def _make_input(tmp_path: Path) -> Path:
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    (in_dir / "sample1.mzML").write_bytes(b"fake")
    return in_dir


# ---------- RT：已核实的 retention_time 序列化 ----------
def test_scan_filter_xml_uses_retention_time_min_max():
    xml = _scan_filter_xml(1, 0.0, 12.0)
    assert "<parameter name=\"Scan filters\">" in xml
    assert "<ms_level>1</ms_level>" in xml
    assert "<retention_time>" in xml
    assert "<min>0.0</min>" in xml
    assert "<max>12.0</max>" in xml
    # 旧实现的缺陷：rt_range 字符串会被 4.3 loader 静默忽略
    assert "rt_range" not in xml


def test_scan_filter_xml_omits_retention_time_when_unbounded():
    xml = _scan_filter_xml(2)
    assert "<ms_level>2</ms_level>" in xml
    assert "retention_time" not in xml


def test_official_rt_range_constrains_ms1_and_builder_but_not_ms2():
    xml = _official_xml(rt_start=0.0, rt_end=12.0)
    root = ET.fromstring(xml)
    # 旧实现的缺陷：rt_range 不是真实节点，只会被 4.3 loader 静默忽略。
    # 必须按真实 XML 节点断言，注释中出现的 rt_range 字样不算生效标签。
    assert root.findall(".//rt_range") == []

    ms_steps = _steps(root, "MassDetectionModule")
    assert len(ms_steps) == 2
    ms1_filters = ms_steps[0].find("parameter[@name='Scan filters']")
    ms2_filters = ms_steps[1].find("parameter[@name='Scan filters']")
    assert ms1_filters.findtext("retention_time/min") == "0.0"
    assert ms1_filters.findtext("retention_time/max") == "12.0"
    # MS2 全 RT 兼容：不得带 retention_time
    assert ms2_filters.find("retention_time") is None

    builder = _steps(root, "ModularADAPChromatogramBuilderModule")[0]
    builder_filters = builder.find("parameter[@name='Scan filters']")
    assert builder_filters.findtext("retention_time/min") == "0.0"
    assert builder_filters.findtext("retention_time/max") == "12.0"
    # 最终导出列表来自被约束的构建链（非事后截断）
    assert "*gapfilled" in xml


def test_official_rt_range_absent_by_default():
    xml = _official_xml()
    root = ET.fromstring(xml)
    # 默认不加 RT 限制：断言真实节点缺席（不把注释中的 retention_time/rt_range 当标签）
    assert root.findall(".//retention_time") == []
    assert root.findall(".//rt_range") == []


def test_validate_rt_range_rejects_single_sided_range():
    with pytest.raises(ValueError, match="rt_end"):
        _validate_rt_range(0.0, None)
    with pytest.raises(ValueError, match="rt_start"):
        _validate_rt_range(None, 12.0)


def test_validate_rt_range_rejects_inverted_or_non_finite():
    with pytest.raises(ValueError, match="不能大于"):
        _validate_rt_range(12.0, 0.0)
    with pytest.raises(ValueError, match="有限"):
        _validate_rt_range(0.0, float("inf"))
    with pytest.raises(ValueError, match="不能为负"):
        _validate_rt_range(-1.0, 12.0)


def test_official_builder_rejects_bad_rt_range():
    with pytest.raises(ValueError, match="rt_end"):
        _official_xml(rt_start=0.0)
    with pytest.raises(ValueError, match="不能大于"):
        _official_xml(rt_start=12.0, rt_end=0.0)


# ---------- isotope / same charge / 对齐参数可配置且默认不变 ----------
def test_isotope_and_charge_parameters_default_preserved():
    xml = _official_xml()
    assert '<parameter name="Monotonic shape">false</parameter>' in xml
    assert '<parameter name="Require same charge state">false</parameter>' in xml


def test_isotope_and_charge_parameters_configurable():
    xml = _official_xml(isotope_monotonic_shape=True, require_same_charge=True,
                        isotope_rt_tol=0.1)
    assert '<parameter name="Monotonic shape">true</parameter>' in xml
    assert '<parameter name="Require same charge state">true</parameter>' in xml
    # isotope_rt_tol 只改 IsotopeGrouper，不影响 JoinAligner/gapfill 的 group_rt_tol
    assert 'unit="MINUTES">0.1</parameter>' in xml


# ---------- MS2 pairing：字段名与 RT 过滤模式 ----------
def test_ms2_pairing_defaults_to_feature_edges():
    block = _ms2_pairing_parameters()
    assert 'name="MS1 to MS2 precursor tolerance (m/z)"' in block
    assert 'selected="Use feature edges"' in block
    assert "<absolutetolerance>0.01</absolutetolerance>" in block


def test_ms2_pairing_tolerance_mode_reads_numeric_value():
    block = _ms2_pairing_parameters(mz_tol=0.02, mz_ppm_tol=0.0, rt_tol=0.1,
                                    rt_filter_mode="tolerance")
    assert 'selected="Use tolerance"' in block
    assert 'selected="Use tolerance" unit="MINUTES">0.1<' in block
    assert "<absolutetolerance>0.02</absolutetolerance>" in block
    assert "<ppmtolerance>0.0</ppmtolerance>" in block


def test_ms2_pairing_rejects_unknown_mode():
    with pytest.raises(ValueError, match="ms2_pairing_rt_filter_mode"):
        _ms2_pairing_parameters(rt_filter_mode="bogus")


def test_official_ms2_export_uses_configurable_pairing():
    xml = _official_xml(export_ms2=True, ms2_pairing_rt_filter_mode="tolerance",
                        ms2_pairing_rt_tol=0.1, ms2_pairing_mz_tol=0.02,
                        ms2_pairing_mz_ppm_tol=0.0)
    assert "MS1 to MS2 precursor tolerance (m/z)" in xml
    assert 'selected="Use tolerance"' in xml
    assert "<absolutetolerance>0.02</absolutetolerance>" in xml


def test_adap_builder_rt_range_and_pairing():
    xml = _build_adap_batch_xml(
        mzml_files=["/in/a.mzML"], output_dir="/out",
        ms1_noise_level=1000.0, ms2_noise_level=100.0,
        min_consecutive_scans=5, min_intensity_consecutive=3000.0,
        min_absolute_height=10000.0, mz_tolerance_scan_to_scan=0.003,
        min_feature_height=10000.0, min_relative_height=0.0,
        peak_duration_min=0.01, peak_duration_max=10.0, suffix="adap",
        skip_resolver=False, export_ms2=True, rt_start=0.0, rt_end=12.0,
        ms2_pairing_rt_filter_mode="tolerance", ms2_pairing_rt_tol=0.1,
    )
    root = ET.fromstring(xml)
    builder = _steps(root, "ModularADAPChromatogramBuilderModule")[0]
    filters = builder.find("parameter[@name='Scan filters']")
    assert filters.findtext("retention_time/min") == "0.0"
    assert filters.findtext("retention_time/max") == "12.0"
    assert 'selected="Use tolerance"' in xml


# ---------- 软件版本：从日志提取，缺失 unknown ----------
def test_extract_mzmine_version_from_log_patterns():
    assert _extract_mzmine_version_from_log("mzmine version:4.3.0\n") == "4.3.0"
    assert _extract_mzmine_version_from_log("Starting mzmine 4.3.0\n") == "4.3.0"
    assert _extract_mzmine_version_from_log("x -Djpackage.app-version=4.3.0 y") == "4.3.0"
    assert _extract_mzmine_version_from_log("no version here") == "unknown"
    assert _extract_mzmine_version_from_log("") == "unknown"


# ---------- 运行证据：XML / 完整日志 / 请求参数 vs 回读 ----------
def test_run_batch_writes_log_and_parameters_evidence(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    (out / "feature_table_idx_a.csv").write_text("feature_id,mz,rt\n1,100.0,1.0\n",
                                                 encoding="utf-8")
    log = "Starting mzmine 4.3.0\nmzmine version:4.3.0\n"
    monkeypatch.setattr(
        MZmine.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, log, ""),
    )
    result = MZmine._run_mzmine_batch(
        "mzmine", "batch.mzbatch", "4", "Evidence", str(out), "idx",
        run_parameters={"rt_start": 0.0, "rt_end": 12.0},
    )
    assert result

    log_path = out / "Evidence_mzmine_log.txt"
    assert "4.3.0" in log_path.read_text(encoding="utf-8")

    payload = json.loads((out / "Evidence_parameters.json").read_text(encoding="utf-8"))
    assert payload["requested_parameters"]["rt_end"] == 12.0
    assert payload["mzmine_version_requested"] == "4"
    assert payload["mzmine_version_from_run_log"] == "4.3.0"
    assert payload["version_source"] == "run_log"
    # 未从软件回读，不能伪装为已确认生效
    assert payload["software_readback"] is False


def test_run_batch_zero_exit_with_fatal_log_is_not_success(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    (out / "feature_table_idx_a.csv").write_text("feature_id,mz,rt\n1,100.0,1.0\n",
                                                 encoding="utf-8")
    monkeypatch.setattr(
        MZmine.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, "SEVERE boom", ""),
    )
    with pytest.raises(RuntimeError):
        MZmine._run_mzmine_batch("mzmine", "batch.mzbatch", "4", "Evidence",
                                 str(out), "idx")
    assert (out / "Evidence_mzmine_log.txt").is_file()
    assert (out / "Evidence_parameters.json").is_file()


def test_official_impl_keeps_xml_and_log_on_startup_failure(tmp_path, monkeypatch):
    in_dir = _make_input(tmp_path)
    out = tmp_path / "out"
    monkeypatch.setattr(MZmine, "_resolve_mzmine_binary", lambda _p: "mzmine")
    monkeypatch.setattr(MZmine, "_detect_mzmine_version", lambda *_a: "4")
    monkeypatch.setattr(MZmine, "_effective_threads", lambda *_a: 1)

    def _boom(*_args, **_kwargs):
        raise FileNotFoundError("mzmine launcher missing")

    monkeypatch.setattr(MZmine.subprocess, "run", _boom)
    with pytest.raises(FileNotFoundError):
        data_preprocessing_mzmine_impl(
            str(in_dir), str(out), workflow="official", mass_detector="centroid",
        )
    xml = out / "DataPreprocessingOfficial_batch.mzbatch"
    assert xml.is_file()
    root = ET.fromstring(xml.read_text(encoding="utf-8"))
    # 无 RT 参数时不写 retention_time 真实节点（注释文字不算标签）
    assert root.findall(".//retention_time") == []
    assert (out / "DataPreprocessingOfficial_mzmine_log.txt").is_file()
    assert (out / "DataPreprocessingOfficial_parameters.json").is_file()


def test_official_impl_passes_rt_and_pairing_without_silent_loss(tmp_path, monkeypatch):
    in_dir = _make_input(tmp_path)
    out = tmp_path / "out"
    captured = {}

    def _fake_run(_binary, batch_file, *_args, **kwargs):
        captured["xml"] = Path(batch_file).read_text(encoding="utf-8")
        captured["params"] = kwargs.get("run_parameters")
        full = out / "feature_table_mzmine_official_gapfilled.csv"
        paired = out / "feature_table_mzmine_official_gapfilled_quant_full.csv"
        for table in (full, paired):
            table.write_text("feature_id,mz,rt,sample1 Peak area\n1,100.0,1.0,1000.0\n", encoding="utf-8")
        paired.with_name("feature_table_mzmine_official_gapfilled.mgf").write_text(
            "BEGIN IONS\nFEATURE_ID=1\nPEPMASS=100.0\n50.0 100.0\n75.0 50.0\nEND IONS\n", encoding="utf-8")
        return [str(full), str(paired)]

    monkeypatch.setattr(MZmine, "_resolve_mzmine_binary", lambda _p: "mzmine")
    monkeypatch.setattr(MZmine, "_detect_mzmine_version", lambda *_a: "4")
    monkeypatch.setattr(MZmine, "_effective_threads", lambda *_a: 1)
    monkeypatch.setattr(MZmine, "_run_mzmine_batch", _fake_run)

    data_preprocessing_mzmine_impl(
        str(in_dir), str(out), workflow="official", mass_detector="centroid",
        rt_start=0.0, rt_end=12.0, isotope_monotonic_shape=True,
        require_same_charge=True, isotope_rt_tol=0.1, min_scans_per_peak=5,
        min_feature_height=70000.0, peak_duration_min=0.0, peak_duration_max=1.0,
        weight_mz=3.0, weight_rt=1.0, export_ms2=True,
        ms2_pairing_rt_filter_mode="tolerance", ms2_pairing_rt_tol=0.1,
        ms2_pairing_mz_tol=0.02, ms2_pairing_mz_ppm_tol=0.0,
    )

    xml = captured["xml"]
    root = ET.fromstring(xml)
    assert root.findall(".//retention_time")
    assert root.findall(".//rt_range") == []
    assert "<min>0.0</min>" in xml and "<max>12.0</max>" in xml
    assert '<parameter name="Monotonic shape">true</parameter>' in xml
    assert '<parameter name="Require same charge state">true</parameter>' in xml
    assert 'selected="Use tolerance"' in xml
    assert captured["params"]["rt_end"] == 12.0
    assert captured["params"]["ms2_pairing_rt_filter_mode"] == "tolerance"


def test_official_impl_legacy_defaults_do_not_gain_rt_filter(tmp_path, monkeypatch):
    """保留通用默认：不传 rt_start/rt_end 时批处理 XML 不含 retention_time。"""
    in_dir = _make_input(tmp_path)
    out = tmp_path / "out"
    captured = {}

    def _fake_run(_binary, batch_file, *_args, **_kwargs):
        captured["xml"] = Path(batch_file).read_text(encoding="utf-8")
        return []

    monkeypatch.setattr(MZmine, "_resolve_mzmine_binary", lambda _p: "mzmine")
    monkeypatch.setattr(MZmine, "_detect_mzmine_version", lambda *_a: "4")
    monkeypatch.setattr(MZmine, "_effective_threads", lambda *_a: 1)
    monkeypatch.setattr(MZmine, "_run_mzmine_batch", _fake_run)

    data_preprocessing_mzmine_impl(str(in_dir), str(out), workflow="official")
    root = ET.fromstring(captured["xml"])
    assert root.findall(".//retention_time") == []
    assert root.findall(".//rt_range") == []


# ---------- T3: 补峰开关与导出选表 ----------
def test_official_gap_filling_default_keeps_existing_contract():
    xml = _official_xml()
    assert "PeakFinderModule" in xml
    assert "<name_pattern>*gapfilled</name_pattern>" in xml


def test_official_gap_filling_off_omits_peakfinder_and_exports_grouped():
    xml = _official_xml(gap_filling=False, suffix="mzmine_official")
    root = ET.fromstring(xml)
    assert _steps(root, "PeakFinderModule") == []
    exporter = _steps(root, "CSVExportModularModule")[0]
    assert exporter.findtext("parameter[@name='Feature lists']/name_pattern") == (
        "*mzmine_official_grouped")
    assert "gapfilled" not in xml


def test_official_gap_filling_off_keeps_ms2_export_and_rt_filter():
    """关闭补峰不放宽 RT 过滤，也不移除 ONLY WITH MS2 的 MS2 特征导出。"""
    xml = _official_xml(gap_filling=False, rt_start=0.0, rt_end=12.0,
                        export_ms2=True, suffix="mzmine_official")
    root = ET.fromstring(xml)
    assert root.findall(".//retention_time")
    assert root.findall(".//rt_range") == []
    exporter = _steps(root, "GnpsFbmnExportAndSubmitModule")[0]
    assert exporter.findtext("parameter[@name='Filter rows']") == "ONLY WITH MS2"
    assert exporter.findtext("parameter[@name='Feature lists']/name_pattern") == (
        "*mzmine_official_grouped")
    assert _steps(root, "PeakFinderModule") == []


# ---------- 参数审计：requested / serialized / observed ----------
def _write_batch(out: Path, structure: str) -> str:
    batch_file = out / "b.mzbatch"
    batch_file.write_text(
        "<batch><batchstep>"
        f'<parameter name="Peak duration range (min/mobility)">{structure}</parameter>'
        "</batchstep></batch>", encoding="utf-8")
    return str(batch_file)


def _run_with_log(out: Path, monkeypatch, log: str, batch_file: str):
    monkeypatch.setattr(
        MZmine.subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args[0], 0, log, ""),
    )
    return MZmine._run_mzmine_batch(
        "mzmine", batch_file, "4", "Evidence", str(out), "idx",
        run_parameters={"peak_duration_min": 0.0, "peak_duration_max": 1.0})


def test_run_batch_observed_mismatch_blocks_downstream(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    (out / "feature_table_idx_a.csv").write_text(
        "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
    batch_file = _write_batch(out, "<min>0.0</min><max>1.0</max>")
    # 真实日志回读到的仍是模块默认 0..10（模拟序列化未生效）
    log = ("Starting mzmine 4.3.0\n"
           "Peak duration range (min/mobility): [0.0..10.0]\n")
    with pytest.raises(RuntimeError, match="参数审计失败"):
        _run_with_log(out, monkeypatch, log, batch_file)
    payload = json.loads((out / "Evidence_parameters.json").read_text(encoding="utf-8"))
    assert payload["critical_mismatches"]
    assert payload["parameter_audit"][0]["observed"] == [[0.0, 10.0]]
    assert (out / "error.txt").is_file()


def test_run_batch_missing_min_max_structure_is_mismatch(tmp_path, monkeypatch):
    """旧缺陷回归：文本 "0.0 - 1.0" 缺 min/max 子节点，即使退出码 0 也必须失败。"""
    out = tmp_path / "out"
    out.mkdir()
    (out / "feature_table_idx_a.csv").write_text(
        "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
    batch_file = _write_batch(out, "0.0 - 1.0")
    with pytest.raises(RuntimeError, match="参数审计失败"):
        _run_with_log(out, monkeypatch, "Starting mzmine 4.3.0\n", batch_file)
    payload = json.loads((out / "Evidence_parameters.json").read_text(encoding="utf-8"))
    assert payload["parameter_audit"][0]["status"] == "mismatch"
    assert payload["serialized_parameters"]["Peak duration range (min/mobility)"][
        "structure"] == "missing_min_max"


def test_run_batch_observed_consistent_passes_with_readback(tmp_path, monkeypatch):
    out = tmp_path / "out"
    out.mkdir()
    (out / "feature_table_idx_a.csv").write_text(
        "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
    batch_file = _write_batch(out, "<min>0.0</min><max>1.0</max>")
    log = ("Starting mzmine 4.3.0\n"
           "Peak duration range (min/mobility): [0.0..1.0]\n")
    result = _run_with_log(out, monkeypatch, log, batch_file)
    assert result
    payload = json.loads((out / "Evidence_parameters.json").read_text(encoding="utf-8"))
    assert payload["parameter_audit"][0]["status"] == "consistent"
    assert payload["critical_mismatches"] == []
    assert payload["software_readback"] is True


def test_run_batch_unobserved_parameter_is_unverified_not_failure(tmp_path, monkeypatch):
    """日志未打印该参数时标 unverified，不能仅凭退出码 0 报告已生效，也不误判失败。"""
    out = tmp_path / "out"
    out.mkdir()
    (out / "feature_table_idx_a.csv").write_text(
        "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
    batch_file = _write_batch(out, "<min>0.0</min><max>1.0</max>")
    result = _run_with_log(out, monkeypatch, "Starting mzmine 4.3.0\n", batch_file)
    assert result
    payload = json.loads((out / "Evidence_parameters.json").read_text(encoding="utf-8"))
    assert payload["parameter_audit"][0]["status"] == "unverified"
    assert payload["critical_mismatches"] == []
    assert payload["software_readback"] is False
