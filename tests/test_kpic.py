# tests/test_kpic.py
# 覆盖 src/tools/step2_peak_detection.py 的 KPIC（data_preprocessing_kpic_impl）：
#   - _parse_mzml_to_scans XML 回退解析（手工构造最小 mzML，rt 分钟→秒）
#   - _extract_rois_from_scans 最小长度 / 强度过滤 / 单扫描缺失即断（G4 分块行为）
#   - _detect_peaks_in_chromatogram 合成色谱出峰 / SNR / 峰宽边界
#   - _write_peak_table 列与合并表一致（10 列）
#   - data_preprocessing_kpic_impl 端到端产物齐全
#   - 模板集成：data_preprocessing_kpic 进 valid_tools + 参数越界回退
import base64
import struct
import sys

import numpy as np
import pandas as pd
import pytest

from src.tools.step2_peak_detection import (
    _detect_peaks_in_chromatogram,
    _collect_base_ions,
    _extract_rois_from_scans,
    _parse_mzml_to_scans,
    _run_kpic_r,
    _write_peak_table,
    data_preprocessing_kpic_impl,
)

# ============================= 合成 mzML 工具 =============================
_NS = "http://psi.hupo.org/ms/mzml"


def _b64(arr) -> str:
    return base64.b64encode(struct.pack("<" + "d" * len(arr), *arr)).decode()


def _spectrum(idx: int, rt_min: float, mz: list[float], ints: list[float]) -> str:
    mz_b, i_b = _b64(mz), _b64(ints)
    return (
        f'<spectrum index="{idx}" id="scan={idx + 1}" defaultArrayLength="{len(mz)}">'
        '<cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>'
        f'<cvParam cvRef="MS" accession="MS:1000016" name="scan start time" value="{rt_min}" '
        'unitName="minute" unitCvRef="UO"/>'
        f'<binaryDataArray encodedLength="{len(mz_b)}">'
        '<cvParam cvRef="MS" accession="MS:1000523" name="64-bit float"/>'
        '<cvParam cvRef="MS" accession="MS:1000514" name="m/z array"/>'
        f"<binary>{mz_b}</binary></binaryDataArray>"
        f'<binaryDataArray encodedLength="{len(i_b)}">'
        '<cvParam cvRef="MS" accession="MS:1000523" name="64-bit float"/>'
        '<cvParam cvRef="MS" accession="MS:1000515" name="intensity array"/>'
        f"<binary>{i_b}</binary></binaryDataArray></spectrum>"
    )


def write_minimal_mzml(path, ints: list[float], rt_min_start: float = 0.10,
                       rt_step_min: float = 1 / 60, n_ions: int = 1) -> None:
    """写一个 n_ions 个离子的最小 mzML；默认 7 扫描、1s 间隔、峰形 ints。"""
    specs = []
    for i, intens in enumerate(ints):
        specs.append(_spectrum(i, rt_min_start + i * rt_step_min,
                               [100.0 + j for j in range(n_ions)],
                               [intens * (1.0 + j) for j in range(n_ions)]))
    mzml = (
        f'<?xml version="1.0" encoding="UTF-8"?>'
        f'<mzML xmlns="{_NS}" version="1.1.0"><run count="1"/>'
        f'<spectrumList count="{len(specs)}">{"".join(specs)}</spectrumList></mzML>'
    )
    path.write_text(mzml, encoding="utf-8")


@pytest.fixture
def force_xml_fallback(monkeypatch):
    """强制 _parse_mzml_to_scans 走 XML 回退（mock pymzml 抛 ImportError）。"""
    import pymzml

    def _boom(*a, **k):  # noqa: ANN002, ANN003
        raise ImportError("forced XML fallback for tests")

    monkeypatch.setattr(pymzml.run, "Reader", _boom)


@pytest.fixture
def force_kpic_r_fallback(monkeypatch):
    """强制 data_preprocessing_kpic_impl 走纯 Python 回退（mock 掉 R 优先路径）。

    impl 现为 R 优先；测试环境不应触发真实 R/KPIC，统一在此 mock 掉。
    """

    def _no_r(*a, **k):  # noqa: ANN002, ANN003
        return None, False

    monkeypatch.setattr("src.tools.step2_peak_detection._run_kpic_r", _no_r)


# ============================= _parse_mzml_to_scans =============================
class TestParseMzmlToScans:
    def test_fallback_parses_scans_rt_seconds(self, tmp_path, force_xml_fallback):
        p = tmp_path / "syn.mzML"
        write_minimal_mzml(p, [1000, 1000, 1000, 5000, 1000, 1000, 1000])
        scans = _parse_mzml_to_scans(str(p), ms_level=1)
        assert len(scans) == 7
        # rt 分钟→秒: 0.10 min = 6.0 s, 1s 步进
        assert np.allclose([s["rt"] for s in scans], [6.0 + i for i in range(7)])
        assert scans[0]["mz_array"].tolist() == [100.0]
        assert scans[3]["intensity_array"].tolist() == [5000.0]
        assert all(s["ms_level"] == 1 for s in scans)

    def test_fallback_filters_ms_level(self, tmp_path, force_xml_fallback):
        p = tmp_path / "syn.mzML"
        write_minimal_mzml(p, [1000] * 7)
        scans = _parse_mzml_to_scans(str(p), ms_level=2)
        assert scans == []

    def test_base_ion_collection_uses_xml_fallback_without_pymzml(self, tmp_path, monkeypatch):
        p = tmp_path / "syn.mzML"
        write_minimal_mzml(p, [1000, 2000, 3000])
        monkeypatch.setitem(sys.modules, "pymzml", None)
        base_ions = _collect_base_ions(str(p), ms_level=1)
        assert base_ions.tolist() == [100.0, 100.0, 100.0]


# ============================= _extract_rois_from_scans =============================
def _scan(rt: float, mz: list[float], ints: list[float], scan_num: int) -> dict:
    return {
        "scan_num": scan_num, "rt": rt,
        "mz_array": np.array(mz, dtype=np.float64),
        "intensity_array": np.array(ints, dtype=np.float64),
        "ms_level": 1, "precursor_mz": None,
    }


class TestExtractRois:
    def test_continuous_trace_single_roi(self):
        scans = [_scan(rt, [100.0], [5000.0], i) for i, rt in enumerate([6.0 + i for i in range(6)])]
        rois = _extract_rois_from_scans(scans, mz_tol=0.01, min_length=5, min_intensity=1000.0)
        assert len(rois) == 1
        assert rois[0]["scan_nums"] == [0, 1, 2, 3, 4, 5]

    def test_min_length_filters_short_roi(self):
        scans = [_scan(rt, [100.0], [5000.0], i) for i, rt in enumerate([6.0 + i for i in range(3)])]
        rois = _extract_rois_from_scans(scans, mz_tol=0.01, min_length=5, min_intensity=1000.0)
        assert rois == []  # 3 点 < min_length=5

    def test_min_intensity_filters_seed(self):
        scans = [_scan(rt, [100.0], [100.0], i) for i, rt in enumerate([6.0 + i for i in range(6)])]
        rois = _extract_rois_from_scans(scans, mz_tol=0.01, min_length=3, min_intensity=1000.0)
        assert rois == []  # 强度 100 < min_intensity=1000，不产生种子

    def test_missing_scan_splits_trace(self):
        # 离子在 scan 0-4 出现 → scan 5 缺失 → scan 6-9 复现：被切成两段（G4 观测）
        scans = [_scan(rt, [100.0], [5000.0], i) for i, rt in enumerate([6.0 + i for i in range(5)])]
        scans.append(_scan(11.0, [200.0], [5000.0], 5))          # scan 5: 离子缺失
        scans += [_scan(rt, [100.0], [5000.0], i)
                  for i, rt in zip(range(6, 10), [12.0 + i for i in range(4)])]
        rois = _extract_rois_from_scans(scans, mz_tol=0.01, min_length=5, min_intensity=1000.0)
        # 第一段 5 点被保存（len>=min_length），第二段 4 点被丢弃
        assert len(rois) == 1
        assert rois[0]["scan_nums"] == [0, 1, 2, 3, 4]


# ============================= _detect_peaks_in_chromatogram =============================
class TestDetectPeaks:
    def test_clear_peak_detected(self):
        rt = np.array([1.0 + i for i in range(7)])
        ints = np.array([1000.0, 1000, 1000, 5000, 1000, 1000, 1000])
        peaks = _detect_peaks_in_chromatogram(rt, ints, sn_threshold=3.0,
                                              min_peak_width=2.0, max_peak_width=30.0)
        assert len(peaks) == 1
        p = peaks[0]
        assert set(["rt", "rt_start", "rt_end", "intensity", "area", "sn", "peak_width"]) <= set(p)
        assert p["sn"] >= 3.0

    def test_snr_filter_rejects_low_snr(self):
        # 高基线噪声（MAD 估计噪声大）→ 峰 SNR<10 → 无峰
        rt = np.arange(1.0, 6.0)
        ints = np.array([2000.0, 1000.0, 5000.0, 3000.0, 1500.0])
        peaks = _detect_peaks_in_chromatogram(rt, ints, sn_threshold=10.0,
                                              min_peak_width=2.0, max_peak_width=30.0)
        assert peaks == []

    def test_peak_width_upper_bound_rejects(self):
        # 6s 间隔梯形峰，峰宽 48s > max 30s → 拒绝
        rt = np.array([6.0, 18.0, 30.0, 42.0, 54.0])
        ints = np.array([1000.0, 3000.0, 5000.0, 3000.0, 1000.0])
        peaks = _detect_peaks_in_chromatogram(rt, ints, sn_threshold=3.0,
                                              min_peak_width=2.0, max_peak_width=30.0)
        assert peaks == []


# ============================= _write_peak_table =============================
class TestWritePeakTable:
    def test_columns_consistent_with_merged(self, tmp_path):
        feats = [{
            "mz": 100.1, "rt": 10.0, "rt_start": 9.0, "rt_end": 11.0,
            "intensity": 5000.0, "area": 10000.0, "peak_width": 2.0, "sn": 8.0,
        }]
        out = tmp_path / "s.csv"
        _write_peak_table(feats, str(out), "S1")
        df = pd.read_csv(out)
        assert list(df.columns) == ["feature_id", "mz", "rt", "rt_start", "rt_end",
                                    "intensity", "area", "peak_width", "sn", "sample"]
        assert df.iloc[0]["sample"] == "S1"

    def test_empty_features_still_columns(self, tmp_path):
        out = tmp_path / "e.csv"
        _write_peak_table([], str(out), "S1")
        df = pd.read_csv(out)
        assert len(df) == 0
        assert "peak_width" in df.columns


# ============================= data_preprocessing_kpic_impl 端到端 =============================
class TestKpicImpl:
    def test_end_to_end_outputs(self, tmp_path, force_xml_fallback, force_kpic_r_fallback):
        write_minimal_mzml(tmp_path / "syn.mzML", [1000, 1000, 1000, 5000, 1000, 1000, 1000])
        out_dir = tmp_path / "out"
        data_preprocessing_kpic_impl(
            input_dir=str(tmp_path), output_dir=str(out_dir), file_pattern="syn.mzML",
            level=500.0, mztol=0.1, gap=3, width=5.0, min_snr=3.0,
        )
        assert (out_dir / "syn_peak_table.csv").is_file()
        assert (out_dir / "all_peak_table.csv").is_file()
        assert (out_dir / "all_peaks.csv").is_file()
        summary = (out_dir / "kpic_summary.txt").read_text(encoding="utf-8")
        assert "总峰数: 1" in summary
        assert "非官方 KPIC2" in summary
        # 单样本峰表与合并表列一致（10 列）
        cols = list(pd.read_csv(out_dir / "syn_peak_table.csv").columns)
        assert "peak_width" in cols and "rt_start" in cols and "rt_end" in cols

    def test_no_input_raises(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            data_preprocessing_kpic_impl(
                input_dir=str(tmp_path / "nope"), output_dir=str(tmp_path / "out"),
            )


# ============================= KPIC2 官方 R 包装（R 优先路径）=============================
_PEAKINFO_CSV = (
    "rt,rtmin,rtmax,mz,mzmin,mzmax,mzrsd,maxo,area,snr\n"
    "10.0,9.0,11.0,100.1,100.05,100.15,1.0,5000.0,10000.0,8.5\n"
    "20.0,19.0,22.0,200.2,200.1,200.3,2.0,6000.0,12000.0,9.0\n"
)


class TestKpicRPath:
    """官方 KPIC2 R 包装：成功读回 peakinfo + 缺包回退（subprocess/Rscript 全 mock）。"""

    def _install(self, monkeypatch, mock_subprocess_run, returncode):
        monkeypatch.setattr("src.tools.step2_peak_detection._get_rscript",
                            lambda: "fakeRscript")
        return mock_subprocess_run(returncode=returncode)

    def test_r_success_reads_peakinfo_contract(self, tmp_path, monkeypatch,
                                               mock_subprocess_run, force_xml_fallback):
        write_minimal_mzml(tmp_path / "syn.mzML", [1000] * 7)
        out_dir = tmp_path / "out"
        out_dir.mkdir()
        # 模拟官方 R 侧写出的 peakinfo 表
        (out_dir / "syn_kpic_peakinfo.csv").write_text(_PEAKINFO_CSV, encoding="utf-8")
        self._install(monkeypatch, mock_subprocess_run, returncode=0)

        data_preprocessing_kpic_impl(
            input_dir=str(tmp_path), output_dir=str(out_dir), file_pattern="syn.mzML",
            level=1000.0, mztol=0.1, gap=3, width=5.0, min_snr=4.0,
        )
        df = pd.read_csv(out_dir / "syn_peak_table.csv")
        assert list(df.columns) == ["feature_id", "mz", "rt", "rt_start", "rt_end",
                                    "intensity", "area", "peak_width", "sn", "sample"]
        assert len(df) == 2
        row = df.iloc[0]
        assert row["mz"] == 100.1 and row["rt"] == 10.0
        assert row["rt_start"] == 9.0 and row["rt_end"] == 11.0
        assert row["peak_width"] == 2.0 and row["sn"] == 8.5
        assert row["sample"] == "syn"
        summary = (out_dir / "kpic_summary.txt").read_text(encoding="utf-8")
        assert "总峰数: 2" in summary

    def test_r_missing_package_falls_back_to_python(self, tmp_path, monkeypatch,
                                                    mock_subprocess_run, force_xml_fallback):
        write_minimal_mzml(tmp_path / "syn.mzML", [1000, 1000, 1000, 5000, 1000, 1000, 1000])
        out_dir = tmp_path / "out"
        # R 脚本以 quit(status=20) 表示缺 KPIC 包 → 应回退纯 Python
        self._install(monkeypatch, mock_subprocess_run, returncode=20)

        data_preprocessing_kpic_impl(
            input_dir=str(tmp_path), output_dir=str(out_dir), file_pattern="syn.mzML",
            level=500.0, mztol=0.1, gap=3, width=5.0, min_snr=3.0,
        )
        assert (out_dir / "syn_peak_table.csv").is_file()
        summary = (out_dir / "kpic_summary.txt").read_text(encoding="utf-8")
        assert "总峰数: 1" in summary  # Python 回退检出 1 峰
        assert "非官方 KPIC2" in summary

    def test_run_kpic_r_maps_columns(self, tmp_path, monkeypatch, mock_subprocess_run):
        (tmp_path / "syn_kpic_peakinfo.csv").write_text(_PEAKINFO_CSV, encoding="utf-8")
        self._install(monkeypatch, mock_subprocess_run, returncode=0)

        peaks, used = _run_kpic_r(str(tmp_path), ["/x/syn.mzML"], 1000.0, 0.1, 3, 5.0, 4.0)
        assert used is True
        assert len(peaks) == 2
        p = peaks[0]
        assert p["mz"] == 100.1 and p["rt"] == 10.0
        assert p["rt_start"] == 9.0 and p["rt_end"] == 11.0
        assert p["intensity"] == 5000.0 and p["area"] == 10000.0
        assert p["peak_width"] == 2.0 and p["sn"] == 8.5
        assert p["sample"] == "syn"

    def test_run_kpic_r_missing_package_returns_false(self, monkeypatch, mock_subprocess_run):
        self._install(monkeypatch, mock_subprocess_run, returncode=20)
        peaks, used = _run_kpic_r("/tmp/x", ["/x/syn.mzML"], 1000.0, 0.1, 3, 5.0, 4.0)
        assert used is False and peaks is None


# ============================= 模板集成 =============================
class TestTemplateIntegration:
    def test_kpic_in_valid_tools_injects_polarity(self):
        from src.executor import _assemble_parameters
        out = _assemble_parameters("data_preprocessing_kpic", {}, {}, "")
        assert out.get("polarity") == "positive"  # 阶段2 key_params 默认注入

    def test_out_of_range_param_rolls_back_to_default(self):
        from src.pipeline_template import validate_params_against_template
        res = validate_params_against_template(
            "Peak Detection & Alignment", "data_preprocessing_kpic", {"level": 5.0}
        )
        assert res["violations"]
        assert res["violations"][0]["param"] == "level"
        assert res["violations"][0]["suggested"] == 1000  # 回退默认 1000

    def test_in_range_param_no_violation(self):
        from src.pipeline_template import validate_params_against_template
        res = validate_params_against_template(
            "Peak Detection & Alignment", "data_preprocessing_kpic",
            {"level": 1000.0, "mztol": 0.1, "gap": 3, "width": 5.0, "min_snr": 4.0},
        )
        assert res["violations"] == []
