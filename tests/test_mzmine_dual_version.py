# tests/test_mzmine_dual_version.py
# MZmine 3.9.0（无认证）/ 4.7.30（认证门控）双版本行为离线单测。
# 聚焦 v3/v4 差异 + helper 单测；不重复 test_mzmine.py（ADAP v4 行为）
# 与 test_mzmine_gridmass.py（GridMass / 二进制解析 / 全流程模块存在性）。
# 所有 subprocess 均 mock（monkeypatch），离线可跑，不调用真实 MZmine。
import os
import subprocess
import xml.etree.ElementTree as ET

import pytest

from src.tools.MZmine import (
    _DEFAULT_MZMINE_VERSION,
    _build_adap_batch_xml,
    _build_full_pipeline_batch_xml,
    _build_gridmass_batch_xml,
    _build_joint_aligner_batch_xml,
    _build_mzmine_cmd,
    _build_official_pipeline_batch_xml,
    _detect_mzmine_version,
    _mass_detection_steps,
    _MZmineAuthError,
    _run_mzmine_batch,
)


# ---------- _detect_mzmine_version: 显式版本 ----------
class TestDetectVersionExplicit:
    @pytest.mark.parametrize("requested,expected", [
        ("3", "3"), ("3.9", "3"), ("3.9.0", "3"),
        ("4", "4"), ("4.7", "4"), ("4.7.30", "4"),
    ])
    def test_explicit_major_version(self, requested, expected):
        assert _detect_mzmine_version("mzmine", requested=requested) == expected

    @pytest.mark.parametrize("bad", ["2", "5", "1.0", "x"])
    def test_explicit_unknown_raises_value_error(self, bad):
        with pytest.raises(ValueError):
            _detect_mzmine_version("mzmine", requested=bad)


# ---------- _detect_mzmine_version: auto 路径正则 ----------
class TestDetectVersionAutoPath:
    @pytest.mark.parametrize("path,expected", [
        ("/home/u/mzmine-3.9.0/bin/mzmine", "3"),
        ("/opt/mzmine_3.9.0/mzmine", "3"),
        ("/opt/MZmine-4.7.30/mzmine", "4"),
        ("/opt/MZmine_4.7.30/bin/mzmine", "4"),
    ])
    def test_path_marker(self, path, expected):
        # 路径含 mzmine-X.Y 标记时不再探测子进程
        assert _detect_mzmine_version(path) == expected


# ---------- _detect_mzmine_version: auto --version 探测 ----------
class TestDetectVersionAutoProbe:
    def test_probe_detects_v4(self, monkeypatch):
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return subprocess.CompletedProcess(cmd, 0, "MZmine 4.7.30 (build 2025)", "")

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _detect_mzmine_version("/opt/mzmine/bin/mzmine") == "4"
        assert captured["cmd"] == ["/opt/mzmine/bin/mzmine", "--version"]

    def test_probe_detects_v3(self, monkeypatch):
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, "", "MZmine 3.9.0\n")

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _detect_mzmine_version("mzmine") == "3"

    def test_probe_timeout_falls_back_to_default(self, monkeypatch):
        def fake_run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=8)

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _detect_mzmine_version("mzmine") == _DEFAULT_MZMINE_VERSION

    def test_probe_no_version_falls_back_to_default(self, monkeypatch):
        def fake_run(cmd, **kwargs):
            return subprocess.CompletedProcess(cmd, 0, "MZmine\n", "")

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _detect_mzmine_version("mzmine") == _DEFAULT_MZMINE_VERSION


# ---------- _mass_detection_steps ----------
class TestMassDetectionSteps:
    def test_both_versions_two_steps_ms1_ms2(self):
        # 2026-08-18 字节码实证: 3.9.0 同样有 Scan filters/MS level filter，
        # 双版本统一 MS1/MS2 两步拆分（旧 3.x 单步使 ms2_noise 静默失效）
        for version in ("3", "4"):
            xml = _mass_detection_steps(version, "Centroid", 1000.0, 100.0, 2)
            assert xml.count("MassDetectionModule") == 2
            assert xml.count("Scan filters") == 2
            assert "<ms_level>1</ms_level>" in xml
            assert "<ms_level>2</ms_level>" in xml
            assert ">1000.0<" in xml
            assert ">100.0<" in xml

    def test_wavelet_detector_extra_params(self):
        # G5: wavelet 官方参数还有 Scale level / Wavelet window size (%)，缺写必 NPE
        xml = _mass_detection_steps("4", "Wavelet transform", 1000.0, 100.0, 2)
        assert xml.count("Scale level") == 2
        assert xml.count("Wavelet window size (%)") == 2
        xml_c = _mass_detection_steps("4", "Centroid", 1000.0, 100.0, 2)
        assert "Scale level" not in xml_c


# ---------- _build_mzmine_cmd ----------
class TestBuildMzmineCmd:
    @pytest.mark.parametrize("version", ["3", "4"])
    def test_ignore_parameter_warnings_only_v4(self, version):
        cmd = _build_mzmine_cmd("mzmine", "b.mzbatch", version)
        assert ("--ignore-parameter-warnings" in cmd) is (version == "4")
        assert cmd[0] == "mzmine"
        assert cmd[1:3] == ["-batch", "b.mzbatch"]

    def test_v4_appends_user(self, tmp_path):
        user = tmp_path / "u.mzuser"
        user.write_text("x")
        cmd = _build_mzmine_cmd("mzmine", "b", "4", mzmine_user=str(user))
        assert cmd == ["mzmine", "-batch", "b", "--ignore-parameter-warnings",
                       "-m", "none", "-user", os.path.abspath(str(user))]

    def test_v3_ignores_user_with_warning(self, capsys):
        cmd = _build_mzmine_cmd("mzmine", "b", "3", mzmine_user="/u/.mzuser", threads=4)
        assert cmd == ["mzmine", "-batch", "b", "-m", "none", "--threads", "4"]
        assert "忽略 mzmine_user" in capsys.readouterr().err

    def test_v4_full_options(self, tmp_path):
        user = tmp_path / "u.mzuser"
        user.write_text("x")
        tmp = tmp_path / "tmp"
        cmd = _build_mzmine_cmd("mzmine", "b", "4", mzmine_memory="all",
                                mzmine_temp=str(tmp), mzmine_user=str(user), threads=8)
        assert cmd == ["mzmine", "-batch", "b", "--ignore-parameter-warnings",
                       "-m", "all", "-t", os.path.abspath(str(tmp)),
                       "-user", os.path.abspath(str(user)), "--threads", "8"]

    def test_v4_can_enforce_parameter_warnings(self):
        cmd = _build_mzmine_cmd("mzmine", "b", "4", ignore_parameter_warnings=False)
        assert "--ignore-parameter-warnings" not in cmd


# ---------- _run_mzmine_batch ----------
class TestRunMzmineBatch:
    def test_success_returns_sorted_csvs_and_writes_summary(self, tmp_path, mock_subprocess_run):
        out = tmp_path / "out"
        out.mkdir()
        (out / "feature_table_ft_b.csv").write_text(
            "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
        (out / "feature_table_ft_a.csv").write_text(
            "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
        mock_subprocess_run(returncode=0, stdout="ok", stderr="")
        csvs = _run_mzmine_batch("mzmine", "b.mzbatch", "4", "T", str(out), "ft")
        assert [os.path.basename(c) for c in csvs] == [
            "feature_table_ft_a.csv", "feature_table_ft_b.csv"]
        assert (out / "T_quality_summary.txt").exists()

    def test_rc1_auth_keyword_raises_auth_error_and_writes_error(self, tmp_path, mock_subprocess_run):
        out = tmp_path / "out"
        out.mkdir()
        mock_subprocess_run(returncode=1, stderr="Invalid user: You need to be logged in.")
        with pytest.raises(_MZmineAuthError):
            _run_mzmine_batch("mzmine", "b.mzbatch", "4", "T", str(out), "ft")
        assert (out / "error.txt").exists()

    def test_rc1_non_auth_raises_runtime_error_and_writes_error(self, tmp_path, mock_subprocess_run):
        out = tmp_path / "out"
        out.mkdir()
        mock_subprocess_run(returncode=1, stderr="boom", stdout="")
        with pytest.raises(RuntimeError, match="MZmine T 失败"):
            _run_mzmine_batch("mzmine", "b.mzbatch", "4", "T", str(out), "ft")
        assert (out / "error.txt").exists()

    def test_rc0_no_csv_raises(self, tmp_path, mock_subprocess_run):
        out = tmp_path / "out"
        out.mkdir()
        mock_subprocess_run(returncode=0, stdout="ok", stderr="")
        with pytest.raises(RuntimeError, match="未生成任何特征表 CSV"):
            _run_mzmine_batch("mzmine", "b.mzbatch", "4", "T", str(out), "ft")

    def test_cmd_passed_to_subprocess_reflects_version(self, tmp_path, monkeypatch):
        out = tmp_path / "out"
        out.mkdir()
        (out / "feature_table_ft_a.csv").write_text(
            "feature_id,mz,rt\n1,100.0,1.0\n", encoding="utf-8")
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            return subprocess.CompletedProcess(cmd, 0, "", "")

        monkeypatch.setattr(subprocess, "run", fake_run)
        _run_mzmine_batch("mzmine", "b.mzbatch", "3", "T", str(out), "ft")
        assert "--ignore-parameter-warnings" not in captured["cmd"]
        _run_mzmine_batch("mzmine", "b.mzbatch", "4", "T", str(out), "ft")
        assert "--ignore-parameter-warnings" in captured["cmd"]


# ---------- _build_full_pipeline_batch_xml: v3/v4 差异 ----------
def _full_xml(version: str) -> str:
    return _build_full_pipeline_batch_xml(
        mzml_files=["/data/a.mzML"],
        output_dir="/out",
        mass_detector="centroid",
        ms1_noise_level=1000.0,
        ms2_noise_level=100.0,
        min_height=1000.0,
        mz_tolerance=0.1,
        min_peak_width=0.05,
        max_peak_width=2.0,
        rt_tolerance=0.2,
        mz_tol_align=0.01,
        group_mz_tol=0.01,
        group_rt_tol=0.2,
        gapfill_intensity_tol=0.2,
        gapfill_mz_tol=0.01,
        gapfill_rt_tol=0.2,
        suffix="mzmine",
        mzmine_version=version,
    )


class TestFullPipelineXmlDualVersion:
    @pytest.mark.parametrize("version", ["3", "4"])
    def test_scan_filters_difference(self, version):
        # 双版本统一 MS1/MS2 拆分（2026-08-18 字节码实证 3.9.0 亦支持）
        xml = _full_xml(version)
        assert xml.count("Scan filters") == 3

    @pytest.mark.parametrize("version", ["3", "4"])
    def test_mz_tolerance_param_name(self, version):
        # 官方规范名双版本均为 "m/z tolerance (sample-to-sample)"
        xml = _full_xml(version)
        assert xml.count('name="m/z tolerance (sample-to-sample)"') == 3
        assert 'name="m/z tolerance"' not in xml

    @pytest.mark.parametrize("version", ["3", "4"])
    def test_rt_tolerance_difference(self, version):
        # "Retention time tolerance" 双版本均有（3.9.0 缺写会导致校验失败/NPE，G1 修复）
        xml = _full_xml(version)
        assert xml.count('name="Retention time tolerance"') == 2  # join + gapfill
        assert 'name="RT tolerance"' in xml  # RANSAC 双版本均有

    def test_gridmass_scan_filter_ms1(self):
        # GridMass 官方校验仅适用 MS1，显式锁定
        xml = _full_xml("4")
        # 质量检测 MS1 + GridMass 步骤 MS1（legacy ms_level 数字格式）
        assert xml.count("<ms_level>1</ms_level>") >= 2

    def test_gridmass_smoothing_params_wired(self):
        # G3 修复: 全流程不再硬编码 0.0/0.5，取值透传
        xml = _build_full_pipeline_batch_xml(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            mass_detector="centroid",
            ms1_noise_level=1000.0,
            ms2_noise_level=100.0,
            min_height=1000.0,
            mz_tolerance=0.1,
            min_peak_width=0.05,
            max_peak_width=2.0,
            rt_tolerance=0.2,
            mz_tol_align=0.01,
            group_mz_tol=0.01,
            group_rt_tol=0.2,
            gapfill_intensity_tol=0.2,
            gapfill_mz_tol=0.01,
            gapfill_rt_tol=0.2,
            suffix="mzmine",
            mzmine_version="4",
            smoothing_time=0.07,
            smoothing_mz=0.03,
            false_positive_ratio=0.6,
            ignore_times="2-3, 5-6",
        )
        assert "Smoothing time (min)\">0.07" in xml
        assert "Smoothing m/z\">0.03" in xml
        assert "Intensity similarity ratio\">0.6" in xml
        assert 'name="False+: Ignore times">2-3, 5-6<' in xml

    def test_single_file_skips_ransac(self):
        xml = _build_full_pipeline_batch_xml(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            mass_detector="centroid",
            ms1_noise_level=1000.0,
            ms2_noise_level=100.0,
            min_height=1000.0,
            mz_tolerance=0.1,
            min_peak_width=0.05,
            max_peak_width=2.0,
            rt_tolerance=0.2,
            mz_tol_align=0.01,
            group_mz_tol=0.01,
            group_rt_tol=0.2,
            gapfill_intensity_tol=0.2,
            gapfill_mz_tol=0.01,
            gapfill_rt_tol=0.2,
            suffix="mzmine",
            mzmine_version="4",
            include_ransac=False,
        )
        assert "RansacAlignerModule" not in xml
        assert "JoinAlignerModule" in xml


# ---------- _build_adap_batch_xml: v3/v4 差异 ----------
def _adap_xml(version: str, **overrides) -> str:
    args = dict(
        mzml_files=["/data/a.mzML"],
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
        mzmine_version=version,
    )
    args.update(overrides)
    return _build_adap_batch_xml(**args)


class TestAdapXmlDualVersion:
    @pytest.mark.parametrize("version", ["3", "4"])
    def test_scan_filters_difference(self, version):
        # 双版本统一 MS1/MS2 拆分
        xml = _adap_xml(version)
        assert xml.count("Scan filters") == 3

    @pytest.mark.parametrize("version", ["3", "4"])
    def test_mz_tolerance_param_name(self, version):
        # 官方参数名双版本均为 "Scan to scan accuracy (m/z)"（G1 修复）
        xml = _adap_xml(version)
        assert 'name="Scan to scan accuracy (m/z)"' in xml
        assert "m/z tolerance (scan-to-scan)" not in xml

    @pytest.mark.parametrize("version", ["3", "4"])
    def test_resolver_dimension_difference(self, version):
        # "Dimension" 双版本均有（3.9.0 旧注释错误）
        xml = _adap_xml(version, skip_resolver=False)
        assert 'name="Dimension"' in xml


# ---------- _build_joint_aligner_batch_xml: v3/v4 差异 ----------
def _joint_xml(version: str) -> str:
    return _build_joint_aligner_batch_xml(
        mzml_files=["/data/a.mzML"],
        output_dir="/out",
        ms1_noise_level=1000.0,
        ms2_noise_level=100.0,
        min_height=1000.0,
        mz_tolerance=0.1,
        min_peak_width=0.05,
        max_peak_width=2.0,
        align_mz_tol=0.01,
        align_rt_tol=0.5,
        weight_mz=5.0,
        weight_rt=1.0,
        require_same_charge=False,
        require_same_id=False,
        compare_isotope_pattern=False,
        compare_spectra_similarity=False,
        suffix="joint",
        mzmine_version=version,
    )


class TestJointAlignerXmlDualVersion:
    @pytest.mark.parametrize("version", ["3", "4"])
    def test_scan_filters_difference(self, version):
        xml = _joint_xml(version)
        assert xml.count("Scan filters") == 3

    @pytest.mark.parametrize("version", ["3", "4"])
    def test_rt_and_mz_tolerance(self, version):
        # 双版本统一: "Retention time tolerance" + 官方规范名 m/z 容差
        xml = _joint_xml(version)
        assert 'name="Retention time tolerance"' in xml
        assert xml.count('name="m/z tolerance (sample-to-sample)"') == 1
        assert 'name="m/z tolerance"' not in xml

    def test_compare_serialization_optional_module(self):
        # G4 修复: Compare isotope/spectra 是 OptionalModuleParameter，
        # 必须用 selected 属性（旧实现写纯文本布尔值会被 loader 静默忽略）
        xml = _joint_xml("4")
        assert 'name="Compare isotope pattern" selected="false"' in xml
        assert 'name="Compare spectra similarity" selected="false"' in xml

    def test_compare_enabled_uses_selected_true(self):
        xml = _build_joint_aligner_batch_xml(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            ms1_noise_level=1000.0,
            ms2_noise_level=100.0,
            min_height=1000.0,
            mz_tolerance=0.1,
            min_peak_width=0.05,
            max_peak_width=2.0,
            align_mz_tol=0.01,
            align_rt_tol=0.5,
            weight_mz=5.0,
            weight_rt=1.0,
            require_same_charge=False,
            require_same_id=False,
            compare_isotope_pattern=True,
            compare_spectra_similarity=True,
            suffix="joint",
            mzmine_version="4",
        )
        assert 'name="Compare isotope pattern" selected="true"' in xml
        assert 'name="Compare spectra similarity" selected="true"' in xml
        assert "Isotope m/z tolerance" in xml
        assert "Spectral m/z tolerance" in xml

    def test_ppm_tol_param_wired(self):
        xml = _build_joint_aligner_batch_xml(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            ms1_noise_level=1000.0,
            ms2_noise_level=100.0,
            min_height=1000.0,
            mz_tolerance=0.1,
            min_peak_width=0.05,
            max_peak_width=2.0,
            align_mz_tol=0.01,
            align_rt_tol=0.5,
            weight_mz=5.0,
            weight_rt=1.0,
            require_same_charge=False,
            require_same_id=False,
            compare_isotope_pattern=False,
            compare_spectra_similarity=False,
            suffix="joint",
            mzmine_version="4",
            align_mz_ppm_tol=5.0,
        )
        assert "<ppmtolerance>5.0</ppmtolerance>" in xml

    def test_gridmass_scan_filter_and_smoothing(self):
        xml = _build_joint_aligner_batch_xml(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            ms1_noise_level=1000.0,
            ms2_noise_level=100.0,
            min_height=1000.0,
            mz_tolerance=0.1,
            min_peak_width=0.05,
            max_peak_width=2.0,
            align_mz_tol=0.01,
            align_rt_tol=0.5,
            weight_mz=5.0,
            weight_rt=1.0,
            require_same_charge=False,
            require_same_id=False,
            compare_isotope_pattern=False,
            compare_spectra_similarity=False,
            suffix="joint",
            mzmine_version="4",
            smoothing_time=0.08,
            false_positive_ratio=0.7,
        )
        assert "<ms_level>1</ms_level>" in xml
        assert "Smoothing time (min)\">0.08" in xml
        assert "Intensity similarity ratio\">0.7" in xml


# ---------- _build_gridmass_batch_xml: 版本无关 ----------
class TestGridmassXmlVersionIndependent:
    def test_no_version_param_in_signature(self):
        import inspect

        sig = inspect.signature(_build_gridmass_batch_xml)
        assert "mzmine_version" not in sig.parameters


# ---------- T2: 所有共享序列化模板的 DoubleRange 范围（同因缺陷回归） ----------
def _assert_range_structured(xml: str, name: str, min_value: str, max_value: str) -> None:
    root = ET.fromstring(xml)
    param = root.find(f".//parameter[@name='{name}']")
    assert param is not None, f"缺少范围参数 {name}"
    assert param.findtext("min") == min_value
    assert param.findtext("max") == max_value
    assert f"{min_value} - {max_value}" not in xml


class TestDoubleRangeSerializationAllEntryPoints:
    def test_gridmass_builder_range_structured(self):
        xml = _build_gridmass_batch_xml(
            mzml_files=["/data/a.mzML"], output_dir="/out",
            min_height=1000.0, mz_tolerance=0.1,
            min_peak_width=0.05, max_peak_width=2.0,
            smoothing_time=0.0, smoothing_mz=0.0,
            false_positive_ratio=0.5, ignore_times=None, suffix="gm",
        )
        _assert_range_structured(xml, "Min-max width time (min)", "0.05", "2.0")

    def test_full_pipeline_range_structured(self):
        _assert_range_structured(_full_xml("4"), "Min-max width time (min)", "0.05", "2.0")

    def test_joint_aligner_range_structured(self):
        _assert_range_structured(_joint_xml("4"), "Min-max width time (min)", "0.05", "2.0")

    def test_official_and_adap_peak_duration_structured(self):
        official = _build_official_pipeline_batch_xml(
            mzml_files=["/data/a.mzML"], output_dir="/out", mass_detector="Centroid",
            ms1_noise_level=1000.0, ms2_noise_level=100.0,
            peak_duration_min=0.0, peak_duration_max=1.0,
        )
        _assert_range_structured(official, "Peak duration range (min/mobility)", "0.0", "1.0")
        adap = _build_adap_batch_xml(
            mzml_files=["/data/a.mzML"], output_dir="/out",
            ms1_noise_level=1000.0, ms2_noise_level=100.0,
            min_consecutive_scans=5, min_intensity_consecutive=3000.0,
            min_absolute_height=10000.0, mz_tolerance_scan_to_scan=0.003,
            min_feature_height=10000.0, min_relative_height=0.0,
            peak_duration_min=0.0, peak_duration_max=1.0, suffix="adap",
            skip_resolver=False,
        )
        _assert_range_structured(adap, "Peak duration range (min/mobility)", "0.0", "1.0")


class TestFullPipelineGapFillingSwitch:
    def _xml(self, **overrides) -> str:
        args = dict(
            mzml_files=["/data/a.mzML"], output_dir="/out", mass_detector="centroid",
            ms1_noise_level=1000.0, ms2_noise_level=100.0,
            min_height=1000.0, mz_tolerance=0.1,
            min_peak_width=0.05, max_peak_width=2.0,
            rt_tolerance=0.2, mz_tol_align=0.01,
            group_mz_tol=0.01, group_rt_tol=0.2,
            gapfill_intensity_tol=0.2, gapfill_mz_tol=0.01, gapfill_rt_tol=0.2,
            suffix="mzmine", mzmine_version="4",
        )
        args.update(overrides)
        return _build_full_pipeline_batch_xml(**args)

    def test_default_keeps_peakfinder_and_gapfilled_export(self):
        xml = self._xml()
        assert "PeakFinderModule" in xml
        assert "<name_pattern>*gapfilled</name_pattern>" in xml

    def test_off_omits_peakfinder_and_exports_grouped_table(self):
        xml = self._xml(gap_filling=False)
        root = ET.fromstring(xml)
        assert [s for s in root.findall("batchstep")
                if (s.get("method") or "").endswith("PeakFinderModule")] == []
        assert "gapfilled" not in xml
        assert "<name_pattern>*mzmine_grouped</name_pattern>" in xml

