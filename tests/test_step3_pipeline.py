"""step3 冗余特征过滤管线单元测试（任务 T3.4，离线，绝不引真实 R）。

覆盖：
1. 输出契约：pipeline 跑完（三子工具 engine="python"，subprocess 全部 mock 禁调）产出
   feature_table_redundancy_filtered.csv 及其配套（feature_table.csv / redundancy_filtering_summary.txt）。
   combined_redundant_report.csv 曾在 docstring 声明为输出但实现从未写入；经决策修正
   docstring 对齐实现，测试锁定"不产出"（见 test_pipeline_does_not_write_combined_redundant_report）。
2. kwargs 透传：camera_kwargs / mzannotation_kwargs / ramclust_kwargs 原样流入对应子工具调度器
   （含 engine 透传）；engine="python" 时 CAMERA 恒走 Python 回退（无 R 子进程、无 R 包探测）。
3. R 失败抛 RuntimeError：_resolve_engine("CAMERA", "r") 在 _r_pkg_available=False 时抛 RuntimeError；
   _run_rscript 在 R 进程非零退出时抛 RuntimeError（mock subprocess.run）。
4. 单工具引擎校验：engine 非法值抛 ValueError；engine="python" 恒走 Python。
"""

import os
import subprocess

import pandas as pd
import pytest

from src.tools.step3_redundant_feature_filtering import (
    _resolve_engine,
    _run_rscript,
    redundant_feature_filtering_camera_impl,
    redundant_feature_filtering_mzannotation_impl,
    redundant_feature_filtering_pipeline_impl,
    redundant_feature_filtering_ramclust_impl,
)

_IMG = "src.tools.step3_redundant_feature_filtering"


def _write_merged_feature_csv(csv_path) -> None:
    """合并特征表 CSV：feature_id/mz/rt/intensity + 2 个样本强度列。

    兼容三个子工具 python 实现（_load_peak_tables_from_dir 拆分为逐样本表）
    与 _build_redundancy_filtered_feature_table 的合并表识别（≥2 个非保留列）。
    """
    csv_path.write_text(
        "feature_id,mz,rt,intensity,sample1,sample2\n"
        "M1,100.05,1.0,1234,1100,1200\n"
        "M2,200.10,2.0,5678,5300,5400\n"
        "M3,300.15,3.0,9012,8800,8900\n",
        encoding="utf-8",
    )


def _assert_no_r_subprocess(monkeypatch: pytest.MonkeyPatch) -> None:
    """禁用 R 子进程与 R 包探测：一旦触发即抛 AssertionError 让测试失败。"""

    def _boom(*args, **kwargs):
        raise AssertionError("R 子进程被调用：engine='python' 下不应触发任何 subprocess")

    def _no_r_probe(pkg):
        raise AssertionError(f"不应探测 R 包 {pkg!r}")

    monkeypatch.setattr(subprocess, "run", _boom)
    monkeypatch.setattr(f"{_IMG}._r_pkg_available", _no_r_probe)


# ============================= 1. 输出契约 =============================


def test_pipeline_outputs_redundancy_filtered_feature_table(tmp_path, monkeypatch):
    """pipeline（三子工具 engine='python'，R 子进程/探测全部禁调）产出契约输出。

    验证 feature_table_redundancy_filtered.csv（L4312 写入点）及其配套文件，
    并证明全管线零 R 调用。
    """
    inp = tmp_path / "input"
    inp.mkdir()
    _write_merged_feature_csv(inp / "feature_table.csv")
    out = tmp_path / "out"
    _assert_no_r_subprocess(monkeypatch)

    redundant_feature_filtering_pipeline_impl(
        str(inp),
        str(out),
        camera_kwargs={"engine": "python"},
        mzannotation_kwargs={"engine": "python"},
        ramclust_kwargs={"engine": "python"},
    )

    filtered = out / "feature_table_redundancy_filtered.csv"
    assert filtered.is_file(), "管线必须产出去冗余特征表 feature_table_redundancy_filtered.csv"
    df = pd.read_csv(filtered)
    assert "feature_id" in df.columns
    assert len(df) >= 1
    # 配套输出
    assert (out / "feature_table.csv").is_file(), "兼容副本 (供下游工具) 应产出"
    assert (out / "redundancy_filtering_summary.txt").is_file(), "过滤摘要应产出"
    # 三个子工具输出目录
    assert (out / "camera" / "all_camera_annotated.csv").is_file()
    assert (out / "mzannotation" / "all_mzannotation_annotated.csv").is_file()
    assert (out / "ramclust" / "ramclust_clusters.csv").is_file()


def test_pipeline_does_not_write_combined_redundant_report(tmp_path, monkeypatch):
    """管线不产出 combined_redundant_report.csv（T3.4 已核实：docstring 已修正对齐实现）。

    该文件名曾出现在 pipeline docstring 但实现从未写入；经决策仅修 docstring 对齐实现，
    此处锁定"不产出"以保持文档与行为一致。实际去冗余输出为
    feature_table_redundancy_filtered.csv + redundancy_filtering_summary.txt（见前序用例）。
    """
    inp = tmp_path / "input"
    inp.mkdir()
    _write_merged_feature_csv(inp / "feature_table.csv")
    out = tmp_path / "out"
    _assert_no_r_subprocess(monkeypatch)

    redundant_feature_filtering_pipeline_impl(
        str(inp),
        str(out),
        camera_kwargs={"engine": "python"},
        mzannotation_kwargs={"engine": "python"},
        ramclust_kwargs={"engine": "python"},
    )
    assert not (out / "combined_redundant_report.csv").is_file()


# ============================= 2. kwargs / engine 透传 =============================


def test_pipeline_passes_kwargs_to_subtools(tmp_path, monkeypatch):
    """camera_kwargs / mzannotation_kwargs / ramclust_kwargs 原样流入对应子工具调度器。

    用探针替换三个调度器记录收到的 kwargs，断言各子工具收到合并后的基础参数 + 显式 kwargs。
    """
    inp = tmp_path / "input"
    inp.mkdir()
    _write_merged_feature_csv(inp / "feature_table.csv")
    out = tmp_path / "out"

    calls: dict[str, dict] = {}

    def make_probe(name: str):
        def probe(**kwargs):
            calls[name] = kwargs
            os.makedirs(kwargs["output_dir"], exist_ok=True)

        return probe

    monkeypatch.setattr(f"{_IMG}.redundant_feature_filtering_camera_impl", make_probe("camera"))
    monkeypatch.setattr(f"{_IMG}.redundant_feature_filtering_mzannotation_impl", make_probe("mzannotation"))
    monkeypatch.setattr(f"{_IMG}.redundant_feature_filtering_ramclust_impl", make_probe("ramclust"))
    _assert_no_r_subprocess(monkeypatch)

    redundant_feature_filtering_pipeline_impl(
        str(inp),
        str(out),
        file_pattern="*.csv",
        polarity="negative",
        camera_kwargs={"engine": "python", "ppm": 15.0, "mzabs": 0.005},
        mzannotation_kwargs={"engine": "r", "min_oidscore": 0.5},
        ramclust_kwargs={"engine": "auto", "st": 10.0},
    )

    cam = calls["camera"]
    assert cam["input_dir"] == str(inp)
    assert cam["output_dir"] == str(out / "camera")
    assert cam["file_pattern"] == "*.csv"
    assert cam["polarity"] == "negative"
    assert cam["engine"] == "python", "camera_kwargs 中的 engine 必须透传"
    assert cam["ppm"] == 15.0 and cam["mzabs"] == 0.005

    mz = calls["mzannotation"]
    assert mz["output_dir"] == str(out / "mzannotation")
    assert mz["polarity"] == "negative"
    assert mz["engine"] == "r" and mz["min_oidscore"] == 0.5

    rc = calls["ramclust"]
    assert rc["output_dir"] == str(out / "ramclust")
    assert rc["engine"] == "auto" and rc["st"] == 10.0

    # 管线随后仍产出去冗余特征表
    assert (out / "feature_table_redundancy_filtered.csv").is_file()


def test_pipeline_engine_python_no_r_subprocess(tmp_path, monkeypatch):
    """camera_kwargs={"engine":"python"} 透传进 pipeline 后 CAMERA 走 python（无 R 调用）。

    mzannotation/ramclust 用探针调度器（避免 auto 分支），CAMERA 走真实调度器；
    subprocess.run 与 _r_pkg_available 全部禁调，任何 R 探测即失败。
    """
    inp = tmp_path / "input"
    inp.mkdir()
    _write_merged_feature_csv(inp / "feature_table.csv")
    out = tmp_path / "out"

    monkeypatch.setattr(
        f"{_IMG}.redundant_feature_filtering_mzannotation_impl",
        lambda **kwargs: os.makedirs(kwargs["output_dir"], exist_ok=True),
    )
    monkeypatch.setattr(
        f"{_IMG}.redundant_feature_filtering_ramclust_impl",
        lambda **kwargs: os.makedirs(kwargs["output_dir"], exist_ok=True),
    )
    _assert_no_r_subprocess(monkeypatch)

    redundant_feature_filtering_pipeline_impl(
        str(inp), str(out), camera_kwargs={"engine": "python"}
    )
    # 探针未记录 CAMERA → 证明 CAMERA 走的是真实调度器且 engine="python" 无 R 调用；
    # 输出契约仍成立
    assert (out / "camera" / "camera_summary.txt").is_file()
    assert (out / "feature_table_redundancy_filtered.csv").is_file()


# ============================= 3. R 失败抛 RuntimeError =============================


def test_resolve_engine_r_unavailable_raises_runtimeerror(monkeypatch):
    """engine='r' 且 R 包不可用时 _resolve_engine 抛 RuntimeError（含错误消息）。"""
    monkeypatch.setattr(f"{_IMG}._r_pkg_available", lambda pkg: False)
    with pytest.raises(RuntimeError, match="engine='r'.*不可用"):
        _resolve_engine("CAMERA", "r")


def test_resolve_engine_r_available_returns_r(monkeypatch):
    """engine='r' 且 R 包可用时返回 'r'。"""
    monkeypatch.setattr(f"{_IMG}._r_pkg_available", lambda pkg: True)
    assert _resolve_engine("CAMERA", "r") == "r"


def test_resolve_engine_auto_resolves(monkeypatch):
    """engine='auto'：R 包可用 → 'r'，不可用 → 'python'。"""
    monkeypatch.setattr(f"{_IMG}._r_pkg_available", lambda pkg: True)
    assert _resolve_engine("RAMClustR", "auto") == "r"
    monkeypatch.setattr(f"{_IMG}._r_pkg_available", lambda pkg: False)
    assert _resolve_engine("RAMClustR", "auto") == "python"


def test_run_rscript_nonzero_exit_raises_runtimeerror(monkeypatch):
    """R 子进程非零退出时 _run_rscript 抛 RuntimeError（returncode + stderr 末尾进入消息）。"""

    def fake_run(cmd, *args, **kwargs):
        return subprocess.CompletedProcess(cmd, returncode=2, stdout="", stderr="boom line")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(f"{_IMG}._get_rscript", lambda: "Rscript")
    with pytest.raises(RuntimeError, match="returncode=2"):
        _run_rscript("cat(1)")


def test_run_rscript_zero_exit_returns_process(monkeypatch):
    """R 子进程零退出时 _run_rscript 返回 CompletedProcess。"""

    def fake_run(cmd, *args, **kwargs):
        return subprocess.CompletedProcess(cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(f"{_IMG}._get_rscript", lambda: "Rscript")
    proc = _run_rscript("cat(1)")
    assert proc.returncode == 0
    assert proc.stdout == "ok"


# ============================= 4. 单工具引擎校验（供 pipeline 复用） =============================


@pytest.mark.parametrize(
    "tool_impl",
    [
        redundant_feature_filtering_camera_impl,
        redundant_feature_filtering_mzannotation_impl,
        redundant_feature_filtering_ramclust_impl,
    ],
)
def test_subtool_invalid_engine_raises_valueerror(tmp_path, tool_impl):
    """engine 非法值抛 ValueError（三个单工具调度器一致）。"""
    with pytest.raises(ValueError, match="engine 参数非法"):
        tool_impl(str(tmp_path), str(tmp_path / "out"), engine="x")


@pytest.mark.parametrize(
    "tool_impl,summary_name",
    [
        (redundant_feature_filtering_camera_impl, "camera_summary.txt"),
        (redundant_feature_filtering_mzannotation_impl, "mzannotation_summary.txt"),
        (redundant_feature_filtering_ramclust_impl, "ramclust_summary.txt"),
    ],
)
def test_subtool_engine_python_runs_pure_python(tmp_path, monkeypatch, tool_impl, summary_name):
    """engine='python' 恒走 Python 回退：三个单工具调度器均无 R 子进程/探测。"""
    inp = tmp_path / "input"
    inp.mkdir()
    _write_merged_feature_csv(inp / "feature_table.csv")
    out = tmp_path / "out"
    _assert_no_r_subprocess(monkeypatch)
    tool_impl(str(inp), str(out), engine="python")
    assert (out / summary_name).is_file()
