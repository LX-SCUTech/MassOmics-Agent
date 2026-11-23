# tests/test_mzmine_gridmass.py
# 覆盖 src/tools/MZmine.py 的 GridMass / 全流程 / JointAligner 非 ADAP 部分:
#   - _resolve_mzmine_binary 路径解析
#   - _build_gridmass_batch_xml XML 生成 (M/Z Tolerance=0.1, ignore_times, 无前置质量检测)
#   - _build_full_pipeline_batch_xml (含 ransac/join/gapfill, 不含 isotopefinder)
#   - peak_detection_mzmine_gridmass_impl 成功 / 认证 / 无输出 路径
# 注: ADAP 单测在 tests/test_mzmine.py (由他人维护), 本文件不重复。
import glob

import pytest

from src.tools.MZmine import (
    GRIDMASS_MZ_TOLERANCE,
    _build_full_pipeline_batch_xml,
    _build_gridmass_batch_xml,
    _effective_threads,
    _resolve_mzmine_binary,
    peak_detection_mzmine_gridmass_impl,
)


# ---------- _resolve_mzmine_binary ----------
class TestResolveMzmineBinary:
    def test_explicit_path(self):
        assert _resolve_mzmine_binary("/opt/MZmine/bin/mzmine") == "/opt/MZmine/bin/mzmine"

    def test_default_string_passthrough(self, monkeypatch):
        # 默认 "mzmine" 走 PATH -> env -> launcher glob -> 原值回退。
        # 显式屏蔽 PATH，保证该测试不依赖本机安装。
        monkeypatch.setattr("src.tools.MZmine.shutil.which", lambda _: None)
        monkeypatch.setattr(glob, "glob", lambda p: [])
        monkeypatch.delenv("MZMINE_PATH", raising=False)
        assert _resolve_mzmine_binary("mzmine") == "mzmine"

    def test_env_path_used(self, monkeypatch):
        monkeypatch.setenv("MZMINE_PATH", "/custom/mzmine")
        assert _resolve_mzmine_binary("mzmine") == "/custom/mzmine"

    def test_glob_fallback_prefers_executable_launcher(self, monkeypatch, tmp_path):
        fake_launcher = tmp_path / "bin" / "mzmine"
        fake_launcher.parent.mkdir()
        fake_launcher.write_text("#!/bin/sh\n")
        fake_launcher.chmod(0o755)
        monkeypatch.setattr(glob, "glob", lambda p: [str(fake_launcher)])
        monkeypatch.setattr("src.tools.MZmine.shutil.which", lambda _: None)
        monkeypatch.delenv("MZMINE_PATH", raising=False)
        assert _resolve_mzmine_binary("mzmine") == str(fake_launcher)

    def test_jar_env_is_mapped_to_sibling_launcher(self, monkeypatch, tmp_path):
        install_dir = tmp_path / "mzmine-4.7.30"
        jar = install_dir / "lib" / "app" / "mzmine.jar"
        launcher = install_dir / "bin" / "mzmine"
        jar.parent.mkdir(parents=True)
        launcher.parent.mkdir()
        jar.write_bytes(b"jar")
        launcher.write_text("#!/bin/sh\n")
        launcher.chmod(0o755)
        monkeypatch.setattr("src.tools.MZmine.shutil.which", lambda _: None)
        monkeypatch.setenv("MZMINE_PATH", str(jar))
        assert _resolve_mzmine_binary("mzmine") == str(launcher)

    def test_jar_glob_is_never_used_as_argv0(self, monkeypatch):
        monkeypatch.setattr("src.tools.MZmine.shutil.which", lambda _: None)
        monkeypatch.setattr(glob, "glob", lambda p: ["/tmp/MZmine.jar"]
                            if "lib/app" in p else [])
        monkeypatch.delenv("MZMINE_PATH", raising=False)
        assert _resolve_mzmine_binary("mzmine") == "mzmine"


# ---------- _effective_threads ----------
class TestEffectiveThreads:
    def test_v4_multi_file_none_forces_1(self, monkeypatch):
        # 用 print 拦截断言提示信息（避免与全套件中其他测试的 stdout 捕获互相干扰）
        msgs: list[str] = []
        monkeypatch.setattr(
            "builtins.print", lambda *a, **k: msgs.append(" ".join(str(x) for x in a)))
        assert _effective_threads("4", 2, None) == 1
        assert any("并发导入" in m for m in msgs)

    def test_v4_single_file_keeps_none(self):
        assert _effective_threads("4", 1, None) is None

    def test_v4_explicit_threads_respected(self):
        assert _effective_threads("4", 5, 4) == 4

    def test_v3_no_force(self):
        assert _effective_threads("3", 5, None) is None


# ---------- _build_gridmass_batch_xml ----------
class TestBuildGridmassBatchXml:
    def _xml(self, **kw):
        args = dict(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            min_height=1000.0,
            mz_tolerance=GRIDMASS_MZ_TOLERANCE,
            min_peak_width=0.05,
            max_peak_width=2.0,
            smoothing_time=0.0,
            smoothing_mz=0.0,
            false_positive_ratio=0.5,
            ignore_times=None,
            suffix="gridmass",
        )
        args.update(kw)
        return _build_gridmass_batch_xml(**args)

    def test_mz_tolerance_official_default(self):
        xml = self._xml()
        assert 'name="M/Z Tolerance">0.1<' in xml
        assert ">10.0<" not in xml

    def test_ignore_times_wired_when_set(self):
        xml = self._xml(ignore_times="2-3, 5-6")
        assert 'name="False+: Ignore times">2-3, 5-6<' in xml

    def test_ignore_times_absent_when_none(self):
        xml = self._xml(ignore_times=None)
        assert "False+: Ignore times" not in xml

    def test_no_mass_detection_step(self):
        # GridMass 直接读原始扫描，batch 无需前置质量检测
        xml = self._xml()
        assert "MassDetectionModule" not in xml

    def test_contains_gridmass_and_export(self):
        xml = self._xml()
        assert "featdet_gridmass.GridMassModule" in xml
        assert "CSVExportModularModule" in xml

    def test_scan_filter_ms1(self):
        # GridMass 官方校验 "only suitable for MS level 1 data"，显式锁定 MS1
        xml = self._xml()
        assert "<ms_level>1</ms_level>" in xml


# ---------- _build_full_pipeline_batch_xml ----------
class TestBuildFullPipelineBatchXml:
    def _xml(self):
        return _build_full_pipeline_batch_xml(
            mzml_files=["/data/a.mzML"],
            output_dir="/out",
            mass_detector="centroid",
            ms1_noise_level=1000.0,
            ms2_noise_level=100.0,
            min_height=1000.0,
            mz_tolerance=GRIDMASS_MZ_TOLERANCE,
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
        )

    def test_contains_pipeline_modules(self):
        xml = self._xml()
        assert "GridMassModule" in xml
        assert "RansacAlignerModule" in xml
        assert "JoinAlignerModule" in xml
        assert "PeakFinderModule" in xml
        assert "CSVExportModularModule" in xml

    def test_no_isotope_finder(self):
        # 同位素过滤声明与死参数已移除，XML 不应出现 isotopefinder
        assert "isotopefinder" not in self._xml().lower()


# ---------- peak_detection_mzmine_gridmass_impl ----------
class TestGridmassImpl:
    def test_no_input_files_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            peak_detection_mzmine_gridmass_impl(
                input_dir=str(tmp_path), output_dir=str(tmp_path / "out"),
                file_pattern="*.mzML", mzmine_path="/nonexistent/mzmine",
            )

    def test_auth_error_is_visible_to_caller(self, tmp_path, mock_subprocess_run):
        in_dir = tmp_path / "in"
        in_dir.mkdir()
        (in_dir / "a.mzML").write_text("fake", encoding="utf-8")
        out_dir = tmp_path / "out"
        mock_subprocess_run(
            returncode=1,
            stderr="Invalid user: You need to be logged in to continue.",
        )
        with pytest.raises(RuntimeError, match="Invalid user"):
            peak_detection_mzmine_gridmass_impl(
                input_dir=str(in_dir), output_dir=str(out_dir),
                mzmine_path="/nonexistent/mzmine",
            )
        assert "Invalid user" in (out_dir / "error.txt").read_text()

    def test_no_csv_output_raises(self, tmp_path, mock_subprocess_run):
        in_dir = tmp_path / "in"
        in_dir.mkdir()
        (in_dir / "a.mzML").write_text("fake", encoding="utf-8")
        out_dir = tmp_path / "out"
        mock_subprocess_run(returncode=0, stdout="ok", stderr="")
        with pytest.raises(RuntimeError, match="未生成任何特征表 CSV"):
            peak_detection_mzmine_gridmass_impl(
                input_dir=str(in_dir), output_dir=str(out_dir),
                mzmine_path="/nonexistent/mzmine",
            )

    def test_success_with_csv_no_raise(self, tmp_path, mock_subprocess_run):
        in_dir = tmp_path / "in"
        in_dir.mkdir()
        (in_dir / "a.mzML").write_text("fake", encoding="utf-8")
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        (out_dir / "feature_table_gridmass_a.csv").write_text(
            "feature_id,mz,rt,height\n1,100.0,1.0,1000\n", encoding="utf-8")
        mock_subprocess_run(returncode=0, stdout="done", stderr="")
        # 成功路径: 不应抛异常
        peak_detection_mzmine_gridmass_impl(
            input_dir=str(in_dir), output_dir=str(out_dir),
            mzmine_path="/nonexistent/mzmine",
        )
