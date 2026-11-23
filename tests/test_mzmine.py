# tests/test_mzmine.py
# MZmine 4 ADAP 实现离线单测（全 mock subprocess，无外部依赖）。
# 覆盖 2026-08-12 修复项：A1 嵌套 m/z 容差、B1 MinimumSearch 描述、
# C 删除死参数、D min_relative_height 显式化、E MS/MS 导出（AdapMgf/AdapMsp）。
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from src.tools.MZmine import (
    _build_adap_batch_xml,
    _build_official_pipeline_batch_xml,
    _coerce_mass_detector_to_data,
    _double_range_xml,
    _resolve_adap_mass_detector,
    _validate_ms2_exports,
    align_features_mzmine_joint_aligner_impl,
    data_preprocessing_mzmine_impl,
    peak_detection_mzmine_adap_impl,
    peak_detection_mzmine_gridmass_impl,
)

MZMINE_TOOLS = "src.tools.MZmine"


def _adap_xml(**overrides) -> str:
    args = dict(
        mzml_files=["/in/a.mzML"],
        output_dir="/out",
        ms1_noise_level=1000.0,
        ms2_noise_level=100.0,
        min_consecutive_scans=5,
        min_intensity_consecutive=3000.0,
        min_absolute_height=10000.0,
        mz_tolerance_scan_to_scan=0.003,
        min_feature_height=10000.0,
        min_relative_height=0.0,
        peak_duration_min=0.01,
        peak_duration_max=10.0,
        suffix="adap",
        skip_resolver=True,  # 与 impl 默认一致（工具默认无解卷积）
    )
    args.update(overrides)
    return _build_adap_batch_xml(**args)


# ---------- A1: m/z 容差嵌套序列化 ----------
def test_adap_batch_xml_mz_tolerance_nested():
    xml = _adap_xml()
    assert "<absolutetolerance>0.003</absolutetolerance>" in xml
    assert "<ppmtolerance>0.0</ppmtolerance>" in xml
    # 官方参数名（3.9.0 / 4.7.30 jar 字节码实证）；"m/z tolerance (scan-to-scan)"
    # 在全库不存在，旧 4.x 分支会被静默忽略（G1 修复）
    assert 'name="Scan to scan accuracy (m/z)"' in xml
    assert "m/z tolerance (scan-to-scan)" not in xml


def test_adap_batch_xml_supports_relative_mz_tolerance():
    xml = _adap_xml(mz_tolerance_scan_to_scan_ppm=10.0)
    assert "<ppmtolerance>10.0</ppmtolerance>" in xml


# ---------- A2: ADAP 构建器显式锁定 MS1 ----------
def test_adap_batch_xml_scan_filter_ms1():
    xml = _adap_xml()
    # 质量检测 MS1/MS2 两步 + ADAP 构建器显式 MS1（legacy ms_level 数字格式）
    assert xml.count("<ms_level>1</ms_level>") == 2  # 质量检测 MS1 + ADAP 构建器 MS1
    assert xml.count("<ms_level>2</ms_level>") == 1  # 质量检测 MS2


# ---------- B1: MZmine 4 无 ADAP 小波解卷积，用 MinimumSearch ----------
def test_adap_batch_xml_resolver_is_minimumsearch():
    xml = _adap_xml(skip_resolver=False)
    assert "MinimumSearchFeatureResolverModule" in xml
    assert "ADAPResolverModule" not in xml
    # MZmine 4.7.30 jar 中不存在小波/CWT 解卷积模块（GitHub issue #1817）
    assert "wavelet" not in xml.lower()


def test_adap_batch_xml_resolver_omitted_by_default():
    xml = _adap_xml()  # 默认 skip_resolver=True
    assert "MinimumSearchFeatureResolverModule" not in xml


# ---------- C: 删除死参数 ----------
def test_adap_impl_signature_has_no_legacy_params():
    import inspect

    sig = inspect.signature(peak_detection_mzmine_adap_impl)
    for legacy in ("sn_threshold", "sn_estimator", "coefficient_area_threshold",
                   "rt_wavelet_min", "rt_wavelet_max"):
        assert legacy not in sig.parameters, f"{legacy} 不应存在（MZmine 4 无对应算法）"
    # 新参数必须存在
    assert "min_relative_height" in sig.parameters
    assert "export_ms2" in sig.parameters
    assert "export_ms2_format" in sig.parameters


# ---------- D: min_relative_height 显式化，无拍脑袋公式 ----------
def test_adap_xml_uses_explicit_min_relative_height():
    xml = _adap_xml(skip_resolver=False, min_relative_height=0.05)
    assert "Minimum relative height\">0.05" in xml


def test_adap_xml_has_no_magic_formula():
    xml = _adap_xml()
    assert "/100000" not in xml
    assert "min_feature_height / 100000" not in xml


def test_adap_auto_uses_exact_mass_for_profile_mzml(tmp_path):
    profile = tmp_path / "profile.mzML"
    profile.write_text(
        '<mzML><run><spectrum id="scan=1">'
        '<cvParam accession="MS:1000128" name="profile spectrum"/>'
        '</spectrum></run></mzML>', encoding="utf-8")
    assert _resolve_adap_mass_detector([str(profile)], "auto") == "Exact mass"
    xml = _adap_xml(mass_detector="Exact mass")
    assert 'selected_item="Exact mass"' in xml


def test_adap_allows_exact_mass_for_profile_mzml(tmp_path):
    profile = tmp_path / "profile.mzML"
    profile.write_text(
        '<mzML><run><spectrum id="scan=1">'
        '<cvParam accession="MS:1000128" name="profile spectrum"/>'
        '</spectrum></run></mzML>', encoding="utf-8")
    assert _resolve_adap_mass_detector([str(profile)], "exact_mass") == "Exact mass"


def test_adap_rejects_profile_with_centroid_detector(tmp_path):
    profile = tmp_path / "profile.mzML"
    profile.write_text(
        '<mzML><run><spectrum id="scan=1">'
        '<cvParam accession="MS:1000128" name="profile spectrum"/>'
        '</spectrum></run></mzML>', encoding="utf-8")
    with pytest.raises(ValueError, match="profile mzML"):
        _resolve_adap_mass_detector([str(profile)], "centroid")


def test_centroided_input_downgrades_exact_mass_detector(tmp_path, capsys):
    """run_20260917_154008：centroid mzML + mass_detector='exact_mass' 会被 MZmine 批处理
    拒绝（"profile mode mass detector on centroided scans" 确认框在无头模式下自动拒绝，
    报 Invalid parameter settings for module Mass detection: []），第 2 步失败、下游 5 步
    连锁跳过。按 MZmine Auto 规则回退 Centroid，并把回退写进日志。"""
    centroid = tmp_path / "centroid.mzML"
    centroid.write_text(
        '<mzML><run><spectrum id="scan=1">'
        '<cvParam accession="MS:1000127" name="centroid spectrum"/>'
        '</spectrum></run></mzML>', encoding="utf-8")

    assert _resolve_adap_mass_detector([str(centroid)], "exact_mass") == "Centroid"
    assert "已按 MZmine Auto 规则改用 Centroid" in capsys.readouterr().out
    # profile 输入不受影响：Exact mass 本就是它的正确检测器
    assert _resolve_adap_mass_detector([str(centroid)], "auto") == "Centroid"
    assert _coerce_mass_detector_to_data("Centroid", [str(centroid)]) == "Centroid"


def test_coerce_mass_detector_keeps_exact_mass_for_profile_input(tmp_path):
    profile = tmp_path / "profile.mzML"
    profile.write_text(
        '<mzML><run><spectrum id="scan=1">'
        '<cvParam accession="MS:1000128" name="profile spectrum"/>'
        '</spectrum></run></mzML>', encoding="utf-8")
    assert _coerce_mass_detector_to_data("Exact mass", [str(profile)]) == "Exact mass"
    assert _coerce_mass_detector_to_data("Wavelet transform", ["/nonexistent.mzML"]) == (
        "Wavelet transform"
    )


def test_official_pipeline_contains_recommended_modules():
    xml = _build_official_pipeline_batch_xml(
        mzml_files=["/data/a.mzML"], output_dir="/out",
        mass_detector="Exact mass", ms1_noise_level=1000.0, ms2_noise_level=100.0,
    )
    assert "ModularADAPChromatogramBuilderModule" in xml
    assert "MinimumSearchFeatureResolverModule" in xml
    assert "IsotopeFinderModule" in xml
    assert "IsotopeGrouperModule" in xml
    assert "JoinAlignerModule" in xml
    assert "PeakFinderModule" in xml
    assert "GridMassModule" not in xml
    assert "9999999" not in xml


def test_official_pipeline_exposes_resolver_minimum_scans():
    xml = _build_official_pipeline_batch_xml(
        mzml_files=["/data/a.mzML"], output_dir="/out",
        mass_detector="Centroid", ms1_noise_level=1000.0, ms2_noise_level=100.0,
        min_scans_per_peak=5,
    )
    assert 'Minimum scans (data points)">5<' in xml


def test_official_pipeline_rejects_zero_resolver_minimum_scans():
    with pytest.raises(ValueError, match="min_scans_per_peak"):
        _build_official_pipeline_batch_xml(
            mzml_files=["/data/a.mzML"], output_dir="/out",
            mass_detector="Centroid", ms1_noise_level=1000.0, ms2_noise_level=100.0,
            min_scans_per_peak=0,
        )


def test_feature_csv_validation_rejects_empty_or_missing_columns(tmp_path, monkeypatch):
    from src.tools import MZmine as mzmine_mod

    in_dir = _make_input(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "feature_table_adap_sample1.csv").write_text(
        "feature_id,mz,rt\n", encoding="utf-8")

    class _FakeRun:
        def __call__(self, *args, **kwargs):
            return subprocess.CompletedProcess(args[0], 0, "", "")

    monkeypatch.setattr(mzmine_mod, "_resolve_mzmine_binary", lambda p: "mzmine")
    monkeypatch.setattr(subprocess, "run", _FakeRun())
    with pytest.raises(RuntimeError, match="没有数据行"):
        peak_detection_mzmine_adap_impl(
            input_dir=str(in_dir), output_dir=str(out_dir), mzmine_path="mzmine")


# ---------- D2: resolver 参数显式化（官方默认 0.85/0.05/1.7，工程默认 0.95/0.0/0.0） ----------
def test_adap_xml_resolver_params_wired():
    xml = _adap_xml(skip_resolver=False)
    assert "Chromatographic threshold\">0.95" in xml
    # msr 默认已修正为官方 0.05（0.0 = 搜索窗口零宽，实测必空表）
    assert "Minimum search range RT/Mobility (absolute)\">0.050" in xml
    assert "Min ratio of peak top/edge\">0.00" in xml


def test_adap_xml_resolver_params_overridable():
    xml = _adap_xml(skip_resolver=False, chromatographic_threshold=0.85,
                    min_search_range_rt=0.05, min_ratio_peak_top_edge=1.7)
    assert "Chromatographic threshold\">0.85" in xml
    assert "Minimum search range RT/Mobility (absolute)\">0.050" in xml
    assert "Min ratio of peak top/edge\">1.70" in xml


def test_adap_xml_ms2_export_disabled_by_default():
    xml = _adap_xml()
    assert "AdapMgfExportModule" not in xml
    assert "AdapMspExportModule" not in xml
    assert "GnpsFbmnExportAndSubmitModule" not in xml


def test_adap_xml_ms2_export_mgf():
    xml = _adap_xml(export_ms2=True, export_ms2_format="mgf", skip_resolver=False)
    root = ET.fromstring(xml)
    exporter = root[-1]
    assert exporter.get("method").endswith("GnpsFbmnExportAndSubmitModule")
    assert exporter.get("parameter_version") == "2"
    assert exporter.findtext("parameter[@name='CSV export']") == "COMPREHENSIVE"
    assert exporter.findtext("parameter[@name='Filter rows']") == "ONLY WITH MS2"
    assert exporter.find("parameter[@name='Submit to GNPS']").get("selected") == "false"
    assert exporter.find("parameter[@name='Merge MS/MS (experimental)']").get("selected") == "false"
    assert root[-2].find("parameter[@name='MS/MS scan pairing']").get("selected") == "true"
    assert "feature_table_adap_{}.mgf" in xml
    assert "AdapMgfExportModule" not in xml
    assert "AdapMspExportModule" not in xml


def test_adap_xml_ms2_export_msp():
    with pytest.raises(ValueError, match="mgf"):
        _adap_xml(export_ms2=True, export_ms2_format="msp", skip_resolver=False)


def test_adap_xml_ms2_export_requires_pairing():
    with pytest.raises(ValueError, match="skip_resolver=False"):
        _adap_xml(export_ms2=True)


def test_adap_xml_ms2_export_rejects_bad_format():
    with pytest.raises(ValueError):
        _adap_xml(export_ms2=True, export_ms2_format="xml")


# ---------- impl 层：mock subprocess ----------
def _make_input(tmp_path: Path) -> Path:
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    (in_dir / "sample1.mzML").write_bytes(b"fake")
    return in_dir


def test_adap_impl_success_produces_csv(tmp_path, monkeypatch):
    from src.tools import MZmine as mzmine_mod

    in_dir = _make_input(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    (out_dir / "feature_table_adap_sample1.csv").write_text(
        "feature_id,mz,rt,height\n1,100.0,1.0,1000\n", encoding="utf-8")

    captured = {}

    class _FakeRun:
        def __call__(self, *args, **kwargs):
            captured["cmd"] = args[0]
            return subprocess.CompletedProcess(args[0], 0, "", "")

    # G8 修复后 "mzmine" 默认值会命中本机 3.9.0 jar → 版本 "3"（无 --ignore-parameter-warnings）。
    # 此处固定解析为 "mzmine" 并让 --version 探测回退默认 "4"，验证 v4 命令面。
    monkeypatch.setattr(mzmine_mod, "_resolve_mzmine_binary", lambda p: "mzmine")
    monkeypatch.setattr(subprocess, "run", _FakeRun())
    peak_detection_mzmine_adap_impl(
        input_dir=str(in_dir), output_dir=str(out_dir),
        mzmine_path="mzmine", threads=1,
    )
    # 命令应含 -batch 与 --ignore-parameter-warnings
    assert "-batch" in captured["cmd"]
    assert "--ignore-parameter-warnings" in captured["cmd"]


def test_official_impl_wires_public_adap_parameters(tmp_path, monkeypatch):
    from src.tools import MZmine as mzmine_mod

    in_dir = _make_input(tmp_path)
    out_dir = tmp_path / "out"
    captured = {}

    def fake_run(binary, batch_file, *_args, **_kwargs):
        captured["xml"] = Path(batch_file).read_text(encoding="utf-8")
        return []

    monkeypatch.setattr(mzmine_mod, "_resolve_mzmine_binary", lambda _path: "mzmine")
    monkeypatch.setattr(mzmine_mod, "_detect_mzmine_version", lambda *_args: "4")
    monkeypatch.setattr(mzmine_mod, "_effective_threads", lambda *_args: 1)
    monkeypatch.setattr(mzmine_mod, "_run_mzmine_batch", fake_run)

    data_preprocessing_mzmine_impl(
        str(in_dir), str(out_dir), mass_detector="centroid", workflow="official",
        min_consecutive_scans=5, min_intensity_consecutive=30000.0,
        min_absolute_height=70000.0, mz_tolerance_scan_to_scan=0.02,
        mz_tolerance_scan_to_scan_ppm=0.0, chromatographic_threshold=0.9,
        min_search_range_rt=0.1, min_feature_height=70000.0,
        min_ratio_peak_top_edge=1.7, min_scans_per_peak=5,
        peak_duration_min=0.0, peak_duration_max=1.0,
        isotope_mz_tol=0.02, isotope_mz_ppm_tol=0.0,
        isotope_max_charge=1, group_mz_ppm_tol=0.0,
        group_mz_tol=0.02, group_rt_tol=0.1, weight_mz=3.0, weight_rt=1.0,
    )

    xml = captured["xml"]
    assert 'Minimum consecutive scans">5' in xml
    assert 'Minimum intensity for consecutive scans">30000.0' in xml
    assert 'Minimum absolute height">70000.0' in xml
    assert 'Chromatographic threshold">0.9' in xml
    assert 'Minimum scans (data points)">5' in xml
    assert '<absolutetolerance>0.02</absolutetolerance><ppmtolerance>0.0</ppmtolerance>' in xml
    assert 'Weight for m/z">3.0' in xml


def test_mcp_exposes_official_workflow_parameters():
    import inspect

    from src.mcp_server.server import data_preprocessing_mzmine_tool

    parameters = inspect.signature(data_preprocessing_mzmine_tool).parameters
    required = {
        "min_consecutive_scans", "min_intensity_consecutive", "min_absolute_height",
        "mz_tolerance_scan_to_scan", "mz_tolerance_scan_to_scan_ppm",
        "chromatographic_threshold", "min_search_range_rt", "min_relative_height",
        "min_feature_height", "min_ratio_peak_top_edge", "min_scans_per_peak",
        "peak_duration_min", "peak_duration_max", "isotope_mz_tol",
        "isotope_mz_ppm_tol", "isotope_max_charge", "group_mz_ppm_tol",
        "weight_mz", "weight_rt", "gap_filling",
    }
    assert required <= set(parameters)
    assert parameters["gap_filling"].default is True


@pytest.mark.parametrize("implementation", [
    peak_detection_mzmine_adap_impl,
    peak_detection_mzmine_gridmass_impl,
    data_preprocessing_mzmine_impl,
    align_features_mzmine_joint_aligner_impl,
])
def test_mzmine_auth_error_reaches_caller(tmp_path, monkeypatch, implementation):
    in_dir = _make_input(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    class _FakeRun:
        def __call__(self, *args, **kwargs):
            return subprocess.CompletedProcess(
                args[0], 1, "",
                "Invalid user: You need to be logged in to continue.",
            )

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    with pytest.raises(RuntimeError, match="Invalid user"):
        implementation(
            input_dir=str(in_dir), output_dir=str(out_dir),
            mzmine_path="mzmine",
        )
    assert "Invalid user" in (out_dir / "error.txt").read_text()


def test_adap_impl_rc0_but_no_csv_raises(tmp_path, monkeypatch):
    in_dir = _make_input(tmp_path)
    out_dir = tmp_path / "out"
    out_dir.mkdir()

    class _FakeRun:
        def __call__(self, *args, **kwargs):
            return subprocess.CompletedProcess(args[0], 0, "", "")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    with pytest.raises(RuntimeError, match="未生成任何特征表 CSV"):
        peak_detection_mzmine_adap_impl(
            input_dir=str(in_dir), output_dir=str(out_dir),
            mzmine_path="mzmine",
        )


def test_adap_impl_no_input_files_raises(tmp_path):
    in_dir = tmp_path / "empty"
    in_dir.mkdir()
    with pytest.raises(FileNotFoundError):
        peak_detection_mzmine_adap_impl(
            input_dir=str(in_dir), output_dir=str(tmp_path / "out"),
            mzmine_path="mzmine",
        )


# ---------- T2: DoubleRange 序列化结构（同因缺陷回归） ----------
def test_double_range_xml_serializes_min_max_children():
    xml = _double_range_xml("Peak duration range (min/mobility)", 0.0, 1.0)
    root = ET.fromstring(f"<root>{xml}</root>")
    param = root.find("parameter")
    assert param.get("name") == "Peak duration range (min/mobility)"
    # DoubleRangeParameter.loadValueFromXML 要求唯一 min/max 子节点
    assert param.findtext("min") == "0.0"
    assert param.findtext("max") == "1.0"
    # 旧缺陷：写成 "0.0 - 1.0" 文本会被 loader 静默忽略
    assert "0.0 - 1.0" not in xml


def _official_range_xml(**overrides) -> str:
    args = dict(
        mzml_files=["/in/a.mzML"], output_dir="/out",
        mass_detector="Centroid", ms1_noise_level=1000.0, ms2_noise_level=100.0,
        suffix="mzmine_official",
    )
    args.update(overrides)
    return _build_official_pipeline_batch_xml(**args)


def test_official_pipeline_peak_duration_range_is_structured():
    xml = _official_range_xml(peak_duration_min=0.0, peak_duration_max=1.0)
    root = ET.fromstring(xml)
    param = root.find(".//parameter[@name='Peak duration range (min/mobility)']")
    assert param is not None
    assert param.findtext("min") == "0.0"
    assert param.findtext("max") == "1.0"
    assert "0.0 - 1.0" not in xml


def test_official_pipeline_peak_duration_range_non_paper_values():
    xml = _official_range_xml(peak_duration_min=0.0, peak_duration_max=10.0)
    root = ET.fromstring(xml)
    param = root.find(".//parameter[@name='Peak duration range (min/mobility)']")
    assert param.findtext("min") == "0.0"
    assert param.findtext("max") == "10.0"


def test_adap_xml_peak_duration_range_is_structured():
    xml = _adap_xml(skip_resolver=False, peak_duration_min=0.0, peak_duration_max=1.0)
    root = ET.fromstring(xml)
    param = root.find(".//parameter[@name='Peak duration range (min/mobility)']")
    assert param is not None
    assert param.findtext("min") == "0.0"
    assert param.findtext("max") == "1.0"


# ---------- T3: gap filling 开关（默认兼容，导出选表贯通） ----------
def test_legacy_ms2_export_rejected_before_running_or_creating_output(tmp_path):
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="MS2 export requires workflow='official'"):
        data_preprocessing_mzmine_impl(str(tmp_path / "missing"), str(out), export_ms2=True)
    assert not out.exists()


def test_official_gap_filling_true_keeps_peakfinder_and_gapfilled():
    xml = _official_range_xml(gap_filling=True)
    assert "PeakFinderModule" in xml
    assert "<name_pattern>*gapfilled</name_pattern>" in xml


def test_official_gap_filling_false_omits_peakfinder_and_exports_grouped():
    xml = _official_range_xml(gap_filling=False, suffix="mzmine_official")
    assert "PeakFinderModule" not in xml
    assert "gapfilled" not in xml
    assert "<name_pattern>*mzmine_official_grouped</name_pattern>" in xml


def test_official_gap_filling_false_keeps_rt_and_ms2_filters():
    """开关只影响补峰与导出选表，不删除 RT 限制与 ONLY WITH MS2。"""
    xml = _official_range_xml(gap_filling=False, rt_start=0.0, rt_end=12.0,
                              export_ms2=True)
    root = ET.fromstring(xml)
    assert root.findall(".//retention_time")
    assert "ONLY WITH MS2" in xml
    assert "PeakFinderModule" not in xml
    assert "<name_pattern>*mzmine_official_grouped</name_pattern>" in xml


def test_data_preprocessing_impl_forwards_gap_filling_switch(tmp_path, monkeypatch):
    from src.tools import MZmine as mzmine_mod

    in_dir = _make_input(tmp_path)
    out = tmp_path / "out"
    captured = {}

    def _fake_run(_binary, batch_file, *_args, **kwargs):
        captured["xml"] = Path(batch_file).read_text(encoding="utf-8")
        captured["params"] = kwargs.get("run_parameters")
        return []

    monkeypatch.setattr(mzmine_mod, "_resolve_mzmine_binary", lambda _p: "mzmine")
    monkeypatch.setattr(mzmine_mod, "_detect_mzmine_version", lambda *_a: "4")
    monkeypatch.setattr(mzmine_mod, "_effective_threads", lambda *_a: 1)
    monkeypatch.setattr(mzmine_mod, "_run_mzmine_batch", _fake_run)

    data_preprocessing_mzmine_impl(
        str(in_dir), str(out), workflow="official", mass_detector="centroid",
        gap_filling=False,
    )
    assert "PeakFinderModule" not in captured["xml"]
    assert captured["params"]["gap_filling"] is False


# ---------- 双视图导出：完整 MS1 表 + 配对 MS2 表/MGF ----------
def _export_steps(xml: str):
    root = ET.fromstring(xml)
    return [
        step for step in root.findall("batchstep")
        if (step.get("method") or "").endswith(
            ("CSVExportModularModule", "GnpsFbmnExportAndSubmitModule"))
    ]


def _method_name(step) -> str:
    return step.get("method").rsplit(".", 1)[-1]


def test_official_ms2_default_emits_full_ms1_and_paired_views():
    xml = _official_range_xml(export_ms2=True)
    steps = _export_steps(xml)
    assert [_method_name(step) for step in steps] == [
        "CSVExportModularModule", "GnpsFbmnExportAndSubmitModule"]
    csv_step, fbmn_step = steps
    # 完整 MS1 表：沿用既有文件名，且不带 ONLY WITH MS2 过滤（导出全部行）
    assert csv_step.findtext("parameter[@name='Filename']/current_file").endswith(
        "feature_table_mzmine_official_{}.csv")
    assert csv_step.find("parameter[@name='Filter rows']") is None
    # 配对 MS2 视图：MGF + comprehensive CSV，只保留有 MS2 的行
    assert fbmn_step.findtext("parameter[@name='Filename']/current_file").endswith(
        "feature_table_mzmine_official_{}.mgf")
    assert fbmn_step.findtext("parameter[@name='Filter rows']") == "ONLY WITH MS2"
    # 两个视图来自同一特征列表，共享 row ID 空间
    assert csv_step.findtext(".//name_pattern") == fbmn_step.findtext(".//name_pattern")


def test_official_ms2_paired_only_scope_omits_full_table():
    xml = _official_range_xml(export_ms2=True, export_ms1_full=False)
    steps = _export_steps(xml)
    assert [_method_name(step) for step in steps] == ["GnpsFbmnExportAndSubmitModule"]
    assert "ONLY WITH MS2" in xml
    assert "CSVExportModularModule" not in xml


def test_official_paired_only_requires_ms2_export():
    with pytest.raises(ValueError, match="export_ms1_full"):
        _official_range_xml(export_ms2=False, export_ms1_full=False)


def test_official_default_export_keeps_full_csv_contract():
    xml = _official_range_xml()
    steps = _export_steps(xml)
    assert [_method_name(step) for step in steps] == ["CSVExportModularModule"]
    assert "<name_pattern>*gapfilled</name_pattern>" in xml
    assert "feature_table_mzmine_official_{}.csv" in xml
    assert "GnpsFbmnExportAndSubmitModule" not in xml


# ---------- official 工作流拒绝 inactive legacy 参数（执行前） ----------
def test_official_rejects_nondefault_legacy_parameters_before_output(tmp_path):
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="min_height"):
        data_preprocessing_mzmine_impl(
            str(tmp_path / "missing"), str(out), workflow="official", min_height=5000.0)
    # pre-execution：不应创建输出目录，也不应触碰 MZmine
    assert not out.exists()


def test_official_rejects_multiple_inactive_legacy_parameters(tmp_path):
    with pytest.raises(ValueError) as excinfo:
        data_preprocessing_mzmine_impl(
            str(tmp_path / "missing"), str(tmp_path / "out"), workflow="official",
            rt_tolerance=0.9, wavelet_window_pct=25.0)
    message = str(excinfo.value)
    assert "rt_tolerance" in message
    assert "wavelet_window_pct" in message


def test_official_accepts_default_legacy_parameter_values(tmp_path, monkeypatch):
    from src.tools import MZmine as mzmine_mod

    in_dir = _make_input(tmp_path)
    out = tmp_path / "out"
    captured = {}

    def fake_run(_binary, batch_file, *_args, **_kwargs):
        captured["xml"] = Path(batch_file).read_text(encoding="utf-8")
        return []

    monkeypatch.setattr(mzmine_mod, "_resolve_mzmine_binary", lambda _p: "mzmine")
    monkeypatch.setattr(mzmine_mod, "_detect_mzmine_version", lambda *_a: "4")
    monkeypatch.setattr(mzmine_mod, "_effective_threads", lambda *_a: 1)
    monkeypatch.setattr(mzmine_mod, "_run_mzmine_batch", fake_run)

    data_preprocessing_mzmine_impl(
        str(in_dir), str(out), workflow="official", mass_detector="centroid",
        min_height=1000.0, mz_tolerance=0.1, min_peak_width=0.05, max_peak_width=2.0,
        smoothing_time=0.0, smoothing_mz=0.0, false_positive_ratio=0.5,
        ignore_times=None, rt_tolerance=0.2, mz_tol_align=0.01,
        wavelet_scale_level=30, wavelet_window_pct=50.0,
    )
    assert "ModularADAPChromatogramBuilderModule" in captured["xml"]


# ---------- 完整 MS1 与配对 MS2 分别校验 ----------
class _FakeSpectrum:
    def __init__(self, feature_id):
        self.feature_id = str(feature_id)
        self.precursor_mz = 150.0
        self.peaks = [(80.0, 500.0)]


def _install_fake_mgf(monkeypatch, spectra_by_mgf):
    import sys
    import types

    fake = types.ModuleType("src.tools.step10_library_matching")
    fake._parse_mgf = lambda path: [
        _FakeSpectrum(fid) for fid in spectra_by_mgf[str(path)]
    ]
    monkeypatch.setitem(sys.modules, "src.tools.step10_library_matching", fake)


def _write_csv(path: Path, header, rows) -> Path:
    text = "\n".join([",".join(header)] + [",".join(str(v) for v in row) for row in rows])
    path.write_text(text + "\n", encoding="utf-8")
    return path


def test_validate_ms2_exports_requires_full_table_by_default(tmp_path, monkeypatch):
    paired = _write_csv(
        tmp_path / "feature_table_mzmine_official_gapfilled_quant_full.csv",
        ["row ID", "mz", "rt"], [[1, 100.0, 1.0]])
    mgf = paired.parent / "feature_table_mzmine_official_gapfilled.mgf"
    mgf.write_text("", encoding="utf-8")
    _install_fake_mgf(monkeypatch, {str(mgf): [1]})
    with pytest.raises(RuntimeError, match="完整 MS1"):
        _validate_ms2_exports([str(paired)], require_full_ms1=True)
    # deliberate paired-only scope：只校验配对视图，不要求完整表
    _validate_ms2_exports([str(paired)], require_full_ms1=False)


def test_validate_ms2_exports_accepts_paired_subset_of_full(tmp_path, monkeypatch):
    full = _write_csv(
        tmp_path / "feature_table_mzmine_official_gapfilled.csv",
        ["id", "mz", "rt"], [[1, 100.0, 1.0], [2, 200.0, 2.0], [3, 300.0, 3.0]])
    paired = _write_csv(
        tmp_path / "feature_table_mzmine_official_gapfilled_quant_full.csv",
        ["row ID", "mz", "rt"], [[1, 100.0, 1.0], [2, 200.0, 2.0]])
    mgf = paired.parent / "feature_table_mzmine_official_gapfilled.mgf"
    mgf.write_text("", encoding="utf-8")
    _install_fake_mgf(monkeypatch, {str(mgf): [1, 2]})
    _validate_ms2_exports([str(full), str(paired)], require_full_ms1=True)


def test_validate_ms2_exports_rejects_paired_id_outside_full(tmp_path, monkeypatch):
    full = _write_csv(
        tmp_path / "feature_table_mzmine_official_gapfilled.csv",
        ["id", "mz", "rt"], [[1, 100.0, 1.0], [2, 200.0, 2.0]])
    paired = _write_csv(
        tmp_path / "feature_table_mzmine_official_gapfilled_quant_full.csv",
        ["row ID", "mz", "rt"], [[1, 100.0, 1.0], [9, 900.0, 9.0]])
    mgf = paired.parent / "feature_table_mzmine_official_gapfilled.mgf"
    mgf.write_text("", encoding="utf-8")
    _install_fake_mgf(monkeypatch, {str(mgf): [1, 9]})
    with pytest.raises(RuntimeError, match="不在完整 MS1"):
        _validate_ms2_exports([str(full), str(paired)], require_full_ms1=True)


def test_validate_ms2_exports_rejects_csv_mgf_id_mismatch(tmp_path, monkeypatch):
    paired = _write_csv(
        tmp_path / "feature_table_mzmine_official_gapfilled_quant_full.csv",
        ["row ID", "mz", "rt"], [[1, 100.0, 1.0], [2, 200.0, 2.0]])
    mgf = paired.parent / "feature_table_mzmine_official_gapfilled.mgf"
    mgf.write_text("", encoding="utf-8")
    _install_fake_mgf(monkeypatch, {str(mgf): [1, 3]})
    with pytest.raises(RuntimeError, match="ID 不匹配"):
        _validate_ms2_exports([str(paired)], require_full_ms1=False)
