# tests/test_step2_peakonly.py
# 覆盖 src/tools/step2_peak_detection.py 的 PeakOnly（data_preprocessing_peakonly_impl）：
#   - CNN 模式真正调用官方 ms_peakonly.PeakOnly.process()（mock sys.modules["ms_peakonly"]）
#   - 官方参数（mz_deviation/min_roi_length/max_zeros/min_peak_length）透传到 ctor
#   - process 收到完整 mzML 文件列表且只调用一次
#   - 输出契约：all_peak_table.csv 官方列（mz_mean/rt_min/rt_max/各样本 intensity）+ 按样本拆分
#   - 模型权重缺失 → 抛 PeakOnlyModelUnavailableError，message 含可执行下载指引
#   - 启发式模式端到端（最小 mzML）10 列峰表契约不变
#   - 启发式旧参数真实生效（min_intensity 驱动检出量）
# 风格仿 tests/test_step2_pitracer.py / test_kpic.py：模块级 test 函数 + 本地 helper，
# 不依赖 conftest fixtures，离线可跑。
import base64
import struct
import sys
import types

import pandas as pd
import pytest

from src.tools.step2_peak_detection import (
    PeakOnlyModelUnavailableError,
    PeakOnlyProcessingError,
    _resolve_peakonly_model_dir,
    data_preprocessing_peakonly_impl,
)

# ============================= 最小 mzML / XML 回退（同 test_kpic.py） =============================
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
    """强制 _parse_mzml_to_scans 走 XML 回退（mock pymzml 抛 ImportError），同 test_kpic.py。"""
    import pymzml

    def _boom(*a, **k):  # noqa: ANN002, ANN003
        raise ImportError("forced XML fallback for tests")

    monkeypatch.setattr(pymzml.run, "Reader", _boom)


# ============================= 官方 ms_peakonly mock =============================
class FakePeakOnly:
    """记录 ctor 参数 / process 收到的文件列表；返回官方格式合成 DataFrame。"""
    instances = []
    process_calls = 0

    def __init__(self, **kwargs):
        self.kwargs = kwargs
        FakePeakOnly.instances.append(self)

    def maybe_get_models(self):
        pass

    def process(self, mzml_files):
        self.processed_files = list(mzml_files)
        FakePeakOnly.process_calls += 1
        return pd.DataFrame({
            "mz_mean": [500.0, 600.0],
            "rt_min": [1.0, 2.0],       # 官方 rt 单位：分钟
            "rt_max": [1.2, 2.3],
            mzml_files[0]: [1000.0, 0.0],
            mzml_files[1]: [0.0, 2000.0],
        })


@pytest.fixture
def fake_ms_peakonly(monkeypatch):
    FakePeakOnly.instances = []
    FakePeakOnly.process_calls = 0
    mod = types.ModuleType("ms_peakonly")
    mod.PeakOnly = FakePeakOnly
    monkeypatch.setitem(sys.modules, "ms_peakonly", mod)
    return mod


def _touch_mzmls(tmp_path, names=("a.mzML", "b.mzML")):
    """CNN 模式不解析 mzML（官方 process 在 mock 中接手），空文件即可。"""
    paths = []
    for n in names:
        p = tmp_path / n
        p.write_bytes(b"")
        paths.append(str(p))
    return paths


# ============================= CNN 模式（官方管线） =============================
def test_cnn_mode_passes_official_params(tmp_path, fake_ms_peakonly):
    _touch_mzmls(tmp_path)
    out_dir = tmp_path / "out"
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(out_dir), file_pattern="*.mzML",
        model_dir="/m/models", mz_deviation=0.02, min_roi_length=17,
        max_zeros=4, min_peak_length=9, use_deep_learning=True,
    )
    po = FakePeakOnly.instances[-1]
    assert po.kwargs["mz_deviation"] == 0.02
    assert po.kwargs["min_roi_length"] == 17
    assert po.kwargs["max_zeros"] == 4
    assert po.kwargs["min_peak_length"] == 9
    assert po.kwargs["model_dir"] == "/m/models"


def test_cnn_mode_default_params(tmp_path, fake_ms_peakonly):
    _touch_mzmls(tmp_path)
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(tmp_path / "out"), use_deep_learning=True,
    )
    po = FakePeakOnly.instances[-1]
    assert po.kwargs["mz_deviation"] == 0.01
    assert po.kwargs["min_roi_length"] == 15
    assert po.kwargs["max_zeros"] == 3
    assert po.kwargs["min_peak_length"] == 8


def test_cnn_mode_process_called_once_with_all_files(tmp_path, fake_ms_peakonly):
    files = _touch_mzmls(tmp_path)
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(tmp_path / "out"), use_deep_learning=True,
    )
    po = FakePeakOnly.instances[-1]
    assert po.processed_files == files      # 官方批量管线一次接收全部文件
    assert FakePeakOnly.process_calls == 1  # 且只调用一次


def test_cnn_mode_output_contract(tmp_path, fake_ms_peakonly):
    files = _touch_mzmls(tmp_path)
    out_dir = tmp_path / "out"
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(out_dir), use_deep_learning=True,
    )
    # 合并表：官方列 + 各样本 intensity 列
    all_tbl = pd.read_csv(out_dir / "all_peak_table.csv")
    assert {"mz_mean", "rt_min", "rt_max"} <= set(all_tbl.columns)
    assert set(files) <= set(all_tbl.columns)
    assert len(all_tbl) == 2
    # 按样本拆分：a 只含该样本 intensity>0 的特征
    a_tbl = pd.read_csv(out_dir / "a_peakonly_peaks.csv")
    assert list(a_tbl.columns) == ["feature_id", "mz_mean", "rt_min", "rt_max",
                                   "intensity", "sample"]
    assert list(a_tbl["intensity"]) == [1000.0]
    assert (a_tbl["sample"] == "a").all()
    b_tbl = pd.read_csv(out_dir / "b_peakonly_peaks.csv")
    assert list(b_tbl["intensity"]) == [2000.0]
    # 摘要如实标注官方 CNN 模式与特征数
    summary = (out_dir / "peakonly_summary.txt").read_text(encoding="utf-8")
    assert "Official CNN" in summary
    assert "总特征数: 2" in summary


def test_cnn_mode_model_missing_raises_with_actionable_message(tmp_path, monkeypatch):
    _touch_mzmls(tmp_path)

    class _BrokenModels:
        def __init__(self, **kwargs):
            pass

        def maybe_get_models(self):
            raise OSError("network unreachable")

    mod = types.ModuleType("ms_peakonly")
    mod.PeakOnly = _BrokenModels
    monkeypatch.setitem(sys.modules, "ms_peakonly", mod)

    out_dir = tmp_path / "out"
    with pytest.raises(PeakOnlyModelUnavailableError) as ei:
        data_preprocessing_peakonly_impl(
            input_dir=str(tmp_path), output_dir=str(out_dir), use_deep_learning=True,
        )
    msg = str(ei.value)
    assert "Classifier.pt" in msg
    assert "Segmentator.pt" in msg
    assert "RecurrentCNN.pt" in msg
    assert "workspace/models/peakonly" in msg  # 预置目录可执行指引


def test_cnn_mode_process_failure_is_not_reported_as_missing_model(tmp_path, monkeypatch):
    _touch_mzmls(tmp_path)

    class _BrokenProcess:
        def __init__(self, **kwargs):
            pass

        def maybe_get_models(self):
            pass

        def process(self, mzml_files):
            raise ValueError("invalid mzML")

    mod = types.ModuleType("ms_peakonly")
    mod.PeakOnly = _BrokenProcess
    monkeypatch.setitem(sys.modules, "ms_peakonly", mod)

    with pytest.raises(PeakOnlyProcessingError, match="invalid mzML"):
        data_preprocessing_peakonly_impl(
            input_dir=str(tmp_path), output_dir=str(tmp_path / "out"),
            use_deep_learning=True,
        )


def test_resolve_model_dir_default_and_explicit():
    assert _resolve_peakonly_model_dir("/x/y") == "/x/y"
    default = _resolve_peakonly_model_dir(None)
    assert default.endswith("workspace/models/peakonly")


# ============================= 启发式后备模式（非官方，仅 use_deep_learning=False） =============================
def test_heuristic_mode_end_to_end_10col_contract(tmp_path, force_xml_fallback):
    write_minimal_mzml(tmp_path / "syn.mzML", [1000, 1000, 1000, 5000, 1000, 1000, 1000])
    out_dir = tmp_path / "out"
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(out_dir), file_pattern="syn.mzML",
        use_deep_learning=False, ppm=10.0, min_intensity=500.0, min_scans=3,
        sn_threshold=2.0, min_peak_width=1.0, max_peak_width=60.0,
    )
    assert (out_dir / "syn_peakonly_peaks.csv").is_file()
    assert (out_dir / "all_peak_table.csv").is_file()
    cols = list(pd.read_csv(out_dir / "syn_peakonly_peaks.csv").columns)
    assert cols == ["feature_id", "mz", "rt", "rt_start", "rt_end",
                    "intensity", "area", "peak_width", "sn", "sample"]
    summary = (out_dir / "peakonly_summary.txt").read_text(encoding="utf-8")
    assert "非官方" in summary


def test_heuristic_legacy_params_take_effect(tmp_path, force_xml_fallback):
    """旧参数真实生效：min_intensity 极高 → 无 ROI 无峰；正常 → 检出峰。"""
    write_minimal_mzml(tmp_path / "syn.mzML", [1000, 1000, 1000, 5000, 1000, 1000, 1000])
    out_hi = tmp_path / "out_hi"
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(out_hi), file_pattern="syn.mzML",
        use_deep_learning=False, ppm=10.0, min_intensity=1e9, min_scans=3,
        sn_threshold=2.0, min_peak_width=1.0, max_peak_width=60.0,
    )
    assert len(pd.read_csv(out_hi / "syn_peakonly_peaks.csv")) == 0

    out_lo = tmp_path / "out_lo"
    data_preprocessing_peakonly_impl(
        input_dir=str(tmp_path), output_dir=str(out_lo), file_pattern="syn.mzML",
        use_deep_learning=False, ppm=10.0, min_intensity=500.0, min_scans=3,
        sn_threshold=2.0, min_peak_width=1.0, max_peak_width=60.0,
    )
    assert len(pd.read_csv(out_lo / "syn_peakonly_peaks.csv")) == 1


def test_no_input_dir_raises(tmp_path, fake_ms_peakonly):
    with pytest.raises(FileNotFoundError):
        data_preprocessing_peakonly_impl(
            input_dir=str(tmp_path / "nope"), output_dir=str(tmp_path / "out"),
            use_deep_learning=True,
        )
