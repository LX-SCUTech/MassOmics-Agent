"""RAMClustR 双引擎调度器单元测试（T3.2）。

覆盖 src.tools.step3_redundant_feature_filtering 的 RAMClustR 路径：
  - R 脚本生成（_ramclust_r_script / _ramclust_r_impl）
  - blocksize 透传
  - ms CSV 输入转置（行=样本、首列样本名、特征列 "<mz>_<rt>"）
  - Python 回退端到端契约输出
  - _validate_step3_params 参数校验

不运行真实 R（离线套件）：拦截 subprocess.run 捕获临时 R 脚本、伪造 raw 输出；
monkeypatch _r_pkg_available 保证引擎解析确定性，规避模块级 _R_PKG_CACHE。
"""

import io
import subprocess
import time
import types

import pandas as pd
import pytest

from src.tools import step3_redundant_feature_filtering as step3
from src.tools.step3_redundant_feature_filtering import (
    _ramclust_build_outputs,
    _ramclust_r_script,
    _validate_step3_params,
    redundant_feature_filtering_ramclust_impl,
)

_MOD = "src.tools.step3_redundant_feature_filtering"


def _capture_r_script(monkeypatch: pytest.MonkeyPatch) -> dict:
    """拦截 subprocess.run，读走临时 R 脚本内容并伪造 RAMClustR raw 输出。

    仿 tests/test_xcms.py::_capture_r_script 模式。_run_rscript 的 argv 为
    [Rscript, tmp.R, ms_csv, raw_clusters_csv, specabund_csv, st, sr, maxt,
     deep_split, blocksize, min_module_size, linkage, cor_method, normalize]。
    在临时 R 文件被删除前读走内容，并按 ms CSV 布局伪造两份 raw 输出，
    使 _ramclust_r_impl 可端到端跑通（解析 → 映射 → 契约输出）。
    """

    captured = {
        "script": "",
        "argv": [],
        "ms_csv": "",
        "ms_csv_text": "",
        "raw_csv": "",
        "specabund_csv": "",
    }

    def _write_fake_raw_outputs(argv) -> None:
        ms_csv, raw_csv, specabund_csv = argv[2], argv[3], argv[4]
        captured["ms_csv"] = ms_csv
        captured["raw_csv"] = raw_csv
        captured["specabund_csv"] = specabund_csv
        # ms CSV 存内容：tmpdir 在 _ramclust_r_impl finally 中被删除，事后不可读
        with open(ms_csv, encoding="utf-8") as f:
            captured["ms_csv_text"] = f.read()
        ms = pd.read_csv(ms_csv)
        feat_cols = [c for c in ms.columns if c != "sample"]
        sample_cols = ms["sample"].astype(str).tolist()
        rows = []
        for fc in feat_cols:
            mz_s, rt_s = fc.split("_")
            rows.append(
                {
                    "feature_name": fc,
                    "mz": float(mz_s),
                    "rt": float(rt_s),
                    "featclus": 1,
                    "clrt": float(rt_s),
                    "clrtsd": 0.0,
                    "nfeat": len(feat_cols),
                }
            )
        cl = pd.DataFrame(rows)
        vals = ms[feat_cols].to_numpy(dtype=float).T  # 特征 × 样本
        for j, sc in enumerate(sample_cols):
            cl[sc] = vals[:, j]
        cl.to_csv(raw_csv, index=False)
        spec = pd.DataFrame({"compound": [f"C{k:04d}" for k in range(1, len(feat_cols) + 1)]})
        for j, sc in enumerate(sample_cols):
            spec[sc] = [float(v) for v in vals[:, j]]
        spec.to_csv(specabund_csv, index=False)

    class _FakeRun:
        def __call__(self, *args, **kwargs):
            argv = list(args[0])
            captured["argv"] = argv
            with open(argv[1], encoding="utf-8") as f:
                captured["script"] = f.read()
            _write_fake_raw_outputs(argv)
            return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr(f"{_MOD}._get_rscript", lambda: "/fake/Rscript")
    return captured


@pytest.fixture
def ramclust_feature_csv(tmp_path):
    """合成 RAMClust 宽表（3 特征 × 3 样本）。

    M1/M2 同 RT 且强度向量一致 → Python 回退必聚类为一个化合物（保证
    ramclust_compound_intensities.csv 非空写出）；M3 反相强度 + 远离 RT。
    """
    csv_path = tmp_path / "feature_table.csv"
    rows = [
        "feature_id,mz,rt_med,sample1,sample2,sample3",
        "M1,100.05,1.0,100,200,300",
        "M2,100.08,1.0,100,200,300",
        "M3,200.00,5.0,300,200,100",
    ]
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return csv_path


@pytest.fixture
def ramclust_r(ramclust_feature_csv, monkeypatch):
    """mock R 环境（Rscript + RAMClustR 可用性 + subprocess.run），返回捕获器。"""
    monkeypatch.setattr(f"{_MOD}._r_pkg_available", lambda pkg: True)
    return _capture_r_script(monkeypatch)


def _run_r_engine(ramclust_r, tmp_path, **overrides):
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path),
        output_dir=str(tmp_path / "out"),
        engine="r",
        **overrides,
    )
    assert "script" in ramclust_r and ramclust_r["script"], "subprocess.run 未被调用（未捕获到 R 脚本）"
    return ramclust_r


def _write_wide_feature_table(tmp_path, intensities, rts=None):
    """写入特征 × 样本宽表；RT 统一使用秒。"""
    n_features = len(intensities)
    n_samples = len(intensities[0])
    assert all(len(row) == n_samples for row in intensities)
    frame = pd.DataFrame(
        {
            "feature_id": [f"M{i + 1}" for i in range(n_features)],
            "mz": [100.0 + i for i in range(n_features)],
            "rt_med": rts or [10.0] * n_features,
            **{
                f"sample{j + 1}": [row[j] for row in intensities]
                for j in range(n_samples)
            },
        }
    )
    frame.to_csv(tmp_path / "feature_table.csv", index=False)


# ═══════════════════════════════════════════════════════════════════════════
# 1. R 脚本生成
# ═══════════════════════════════════════════════════════════════════════════


def test_r_script_contains_core_ramclust_calls(ramclust_r, tmp_path):
    _run_r_engine(ramclust_r, tmp_path)
    s = ramclust_r["script"]
    assert "library(RAMClustR)" in s
    assert "ramclustR(" in s
    assert "ms = ms_csv" in s
    assert "defineExperiment(force.skip = TRUE)" in s


def test_r_script_pins_low_n_and_correlation_options():
    s = _ramclust_r_script(
        st=5.0, sr=0.5, maxt=2.0, deep_split=True, blocksize=2000,
        min_module_size=2, linkage_method="average", cor_method="pearson",
        normalize_method="none",
    )
    assert 'cor.use = "pairwise.complete.obs"' in s
    assert "rt.only.low.n = TRUE" in s
    assert "replace.zeros = TRUE" in s


def test_r_script_render_standalone_structure():
    """直接调用 _ramclust_r_script：核心结构 + 参数占位布局。"""
    s = _ramclust_r_script(
        st=5.0,
        sr=0.5,
        maxt=2.0,
        deep_split=True,
        blocksize=1000,
        min_module_size=2,
        linkage_method="average",
        cor_method="pearson",
        normalize_method="none",
    )
    assert "library(RAMClustR)" in s
    assert "ramclustR(" in s
    assert "ms = ms_csv," in s
    assert "defineExperiment(force.skip = TRUE)" in s
    assert "st <- as.numeric(args[4])" in s
    assert "deepSplit = deep_split," in s
    assert "blocksize = blocksize," in s


def test_r_script_maxt_na_maps_to_null():
    s = _ramclust_r_script(
        st=5.0, sr=0.5, maxt=None, deep_split=False, blocksize=2000,
        min_module_size=2, linkage_method="average", cor_method="pearson",
        normalize_method="none",
    )
    assert "maxt = if (identical(maxt_arg, \"NA\")) NULL else as.numeric(maxt_arg)" in s


# ═══════════════════════════════════════════════════════════════════════════
# 2. blocksize 透传
# ═══════════════════════════════════════════════════════════════════════════


def test_blocksize_passthrough_to_r_script_structure():
    s = _ramclust_r_script(
        st=5.0, sr=0.5, maxt=2.0, deep_split=True, blocksize=5000,
        min_module_size=2, linkage_method="average", cor_method="pearson",
        normalize_method="none",
    )
    # blocksize 经 CLI 参数注入：脚本内为 as.integer(args[8]) 结构
    assert "blocksize <- as.integer(args[8])" in s
    assert "blocksize = blocksize," in s


def test_blocksize_value_reaches_subprocess_argv(ramclust_r, tmp_path):
    _run_r_engine(ramclust_r, tmp_path, blocksize=5000)
    # argv 索引: 0=Rscript, 1=tmp.R, 2=ms_csv, 3=raw, 4=specabund,
    #           5=st, 6=sr, 7=maxt, 8=deep_split, 9=blocksize
    assert ramclust_r["argv"][9] == "5000"
    assert "blocksize <- as.integer(args[8])" in ramclust_r["script"]


def test_deep_split_one_maps_to_r_true(ramclust_r, tmp_path):
    _run_r_engine(ramclust_r, tmp_path, deep_split=1)
    assert ramclust_r["argv"][8] == "TRUE"


# ═══════════════════════════════════════════════════════════════════════════
# 3. 输入转置（ms CSV 构造：行=样本、首列样本名、特征列 "<mz>_<rt>"）
# ═══════════════════════════════════════════════════════════════════════════


def test_ms_csv_layout_samples_rows_features_cols(ramclust_r, tmp_path):
    _run_r_engine(ramclust_r, tmp_path)
    ms = pd.read_csv(io.StringIO(ramclust_r["ms_csv_text"]))
    # 首列是样本名列
    assert ms.columns[0] == "sample"
    assert ms["sample"].astype(str).tolist() == ["sample1", "sample2", "sample3"]
    # 其余列为 mz_rt 两段式特征列（mz 6 位 / rt 4 位小数）
    feat_cols = list(ms.columns[1:])
    assert len(feat_cols) == 3
    assert feat_cols == ["100.050000_1.0000", "100.080000_1.0000", "200.000000_5.0000"]
    assert all("_" in c and len(c.split("_")) == 2 for c in feat_cols)
    # 行=样本：3 行（样本）× 4 列（sample + 3 特征）
    assert ms.shape == (3, 4)
    # 转置正确：M1 在 sample1 的强度 100 落在 (sample1, 100.050000_1.0000)
    assert ms.loc[0, "100.050000_1.0000"] == 100
    assert ms.loc[2, "100.050000_1.0000"] == 300


# ═══════════════════════════════════════════════════════════════════════════
# 4. Python 回退契约输出
# ═══════════════════════════════════════════════════════════════════════════


def test_python_fallback_produces_contract_outputs(ramclust_feature_csv, tmp_path):
    output_dir = tmp_path / "out"
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path), output_dir=str(output_dir), engine="python"
    )
    # 3 个 RAMClust 契约文件
    assert (output_dir / "ramclust_clusters.csv").is_file()
    assert (output_dir / "ramclust_compound_intensities.csv").is_file()
    assert (output_dir / "ramclust_compounds.csv").is_file()
    assert (output_dir / "ramclust_summary.txt").is_file()
    # feature_table_filtered.csv 仅属 CAMERA 契约，RAMClust 不产出
    assert not (output_dir / "feature_table_filtered.csv").exists()

    # 契约列结构
    cl = pd.read_csv(output_dir / "ramclust_clusters.csv")
    assert {
        "feature_id", "xcmsOrd", "fmz", "frt", "featclus",
        "mz", "rt", "cluster", "is_main_peak",
    } <= set(cl.columns)
    assert cl["xcmsOrd"].tolist() == [1, 2, 3]
    assert cl["fmz"].tolist() == cl["mz"].tolist()
    assert cl["featclus"].tolist() == [max(x, 0) for x in cl["cluster"]]
    # M1/M2 同 RT 聚类（cluster >= 1），cluster 列为 -1 表示未聚类
    assert cl["cluster"].nunique() >= 1
    assert set(cl["cluster"]) <= {-1, 1}
    # 化合物强度矩阵非空（首列 compound）
    comp = pd.read_csv(output_dir / "ramclust_compound_intensities.csv")
    assert comp.columns[0] == "compound"
    compounds = pd.read_csv(output_dir / "ramclust_compounds.csv")
    assert list(compounds.columns) == ["cmpd", "ann", "clrt", "clrtsd", "nfeat"]
    assert compounds["ann"].tolist() == compounds["cmpd"].tolist()


def test_r_output_preserves_official_ramclust_fields(ramclust_r, tmp_path):
    """R 适配器正式输出官方特征字段及 cluster 元数据。"""
    _run_r_engine(ramclust_r, tmp_path)
    out = tmp_path / "out"
    clusters = pd.read_csv(out / "ramclust_clusters.csv")
    assert {"xcmsOrd", "fmz", "frt", "featclus"} <= set(clusters.columns)
    compounds = pd.read_csv(out / "ramclust_compounds.csv")
    assert list(compounds.columns) == ["cmpd", "ann", "clrt", "clrtsd", "nfeat"]


@pytest.mark.parametrize("n_samples", [2, 4])
def test_python_low_sample_path_does_not_calculate_correlation(
    monkeypatch, tmp_path, n_samples
):
    increasing = list(range(1, n_samples + 1))
    decreasing = list(reversed(increasing))
    _write_wide_feature_table(tmp_path, [increasing, decreasing])

    def _correlation_must_not_run(*args, **kwargs):
        raise AssertionError("n_samples < 5 时不应计算跨样本相关性")

    monkeypatch.setattr(step3.np, "dot", _correlation_must_not_run)
    output_dir = tmp_path / "out"
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path), output_dir=str(output_dir), engine="python"
    )

    clusters = pd.read_csv(output_dir / "ramclust_clusters.csv")
    assert clusters["cluster"].tolist() == [1, 1]


def test_python_five_samples_uses_signed_correlation(monkeypatch, tmp_path):
    _write_wide_feature_table(
        tmp_path,
        [[1, 2, 3, 4, 5], [5, 4, 3, 2, 1]],
    )
    original_dot = step3.np.dot
    calls = []

    def _record_dot(*args, **kwargs):
        calls.append(True)
        return original_dot(*args, **kwargs)

    monkeypatch.setattr(step3.np, "dot", _record_dot)
    output_dir = tmp_path / "out"
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path), output_dir=str(output_dir), engine="python"
    )

    clusters = pd.read_csv(output_dir / "ramclust_clusters.csv")
    assert calls, "n_samples >= 5 时应使用跨样本相关性"
    assert clusters["cluster"].tolist() == [-1, -1]


def test_python_deep_split_zero_does_not_force_one_cluster(tmp_path):
    _write_wide_feature_table(
        tmp_path,
        [[1, 2, 3, 4, 5], [5, 4, 3, 2, 1]],
        rts=[10.0, 30.0],
    )
    output_dir = tmp_path / "out"
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path), output_dir=str(output_dir), engine="python",
        deep_split=0,
    )

    clusters = pd.read_csv(output_dir / "ramclust_clusters.csv")
    assert clusters["cluster"].tolist() == [-1, -1]


def test_python_rt_parameters_are_seconds(tmp_path):
    _write_wide_feature_table(
        tmp_path,
        [[1, 2, 3, 4], [1, 2, 3, 4]],
        rts=[10.0, 13.0],
    )
    output_dir = tmp_path / "out"
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path), output_dir=str(output_dir), engine="python",
        st=5.0, maxt=2.0,
    )

    clusters = pd.read_csv(output_dir / "ramclust_clusters.csv")
    assert clusters["cluster"].tolist() == [-1, -1]


def test_python_summary_discloses_heuristic_implementation(tmp_path):
    _write_wide_feature_table(tmp_path, [[1, 2, 3, 4], [1, 2, 3, 4]])
    output_dir = tmp_path / "out"
    redundant_feature_filtering_ramclust_impl(
        input_dir=str(tmp_path), output_dir=str(output_dir), engine="python"
    )
    summary = (output_dir / "ramclust_summary.txt").read_text(encoding="utf-8")
    assert "python-heuristic" in summary
    assert "非官方 RAMClustR 等价实现" in summary
    assert "rt-only" in summary


def test_build_outputs_writer_shared_contract(tmp_path):
    """_ramclust_build_outputs 直接单测：共享契约 writer 产出 3 文件。"""
    out = tmp_path / "out"
    out.mkdir()
    cluster_df = pd.DataFrame(
        {
            "feature_id": ["M1", "M2"],
            "mz": [100.05, 100.08],
            "rt": [1.0, 1.0],
            "cluster": [1, 1],
            "is_main_peak": [True, False],
        }
    )
    comp_int = pd.DataFrame({"s1": [100.0], "s2": [200.0]}, index=pd.Index(["C0001"], name="compound"))
    _ramclust_build_outputs(
        output_dir=str(out),
        input_dir="/fake/in",
        cluster_df=cluster_df,
        compound_intensities=comp_int,
        n_features_input=3,
        kept_n=2,
        n_clusters=1,
        n_unclustered=1,
        n_regular=2,
        n_qc=0,
        n_blank=0,
        st=5.0,
        sr=0.5,
        maxt=2.0,
        deep_split=2,
        min_module_size=2,
        cor_method="pearson",
        linkage_method="average",
        t_start=time.time(),
    )
    assert (out / "ramclust_clusters.csv").is_file()
    assert (out / "ramclust_compound_intensities.csv").is_file()
    assert (out / "ramclust_summary.txt").is_file()
    assert not (out / "feature_table_filtered.csv").exists()
    summary = (out / "ramclust_summary.txt").read_text(encoding="utf-8")
    assert "RAMClust Feature Clustering" in summary
    assert "聚类数: 1" in summary


# ═══════════════════════════════════════════════════════════════════════════
# 5. 参数校验
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "kwargs",
    [
        {"st": 0},
        {"st": -1.0},
        {"sr": 1.5},
        {"sr": -0.1},
        {"maxt": -1.0},
        {"deep_split": 5},
        {"deep_split": -1},
        {"min_module_size": 1},
        {"min_module_size": 2.5},
        {"blocksize": 0},
        {"blocksize": 2.5},
        {"collapse_method": "avg"},
        {"cor_method": "kendall"},
        {"linkage_method": "centroid"},
        {"normalize_method": "log"},
    ],
)
def test_validate_step3_params_rejects_invalid(kwargs):
    with pytest.raises(ValueError):
        _validate_step3_params("RAMClustR", kwargs)


def test_validate_step3_params_accepts_valid():
    _validate_step3_params(
        "RAMClustR",
        {
            "st": 5.0,
            "sr": 0.5,
            "maxt": 2.0,
            "deep_split": 2,
            "min_module_size": 2,
            "blocksize": 2000,
            "collapse_method": "max",
            "cor_method": "pearson",
            "linkage_method": "average",
            "normalize_method": "none",
        },
    )
    # 未显式给出的 key 不校验
    _validate_step3_params("RAMClustR", {})


def test_validate_step3_params_unknown_tool():
    with pytest.raises(ValueError, match="未知工具"):
        _validate_step3_params("NoSuchTool", {})


def test_python_engine_still_validates_params(ramclust_feature_csv, tmp_path):
    """非法参数在调度器入口即抛，与引擎无关。"""
    with pytest.raises(ValueError):
        redundant_feature_filtering_ramclust_impl(
            input_dir=str(tmp_path),
            output_dir=str(tmp_path / "out"),
            engine="python",
            st=0,
        )


# ═══════════════════════════════════════════════════════════════════════════
# 引擎解析守卫
# ═══════════════════════════════════════════════════════════════════════════


def test_engine_r_raises_when_pkg_unavailable(monkeypatch, tmp_path):
    monkeypatch.setattr(f"{_MOD}._r_pkg_available", lambda pkg: False)
    with pytest.raises(RuntimeError, match="不可用"):
        redundant_feature_filtering_ramclust_impl(
            input_dir=str(tmp_path), output_dir=str(tmp_path / "out"), engine="r"
        )


def test_invalid_engine_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(f"{_MOD}._r_pkg_available", lambda pkg: True)
    with pytest.raises(ValueError, match="engine 参数非法"):
        redundant_feature_filtering_ramclust_impl(
            input_dir=str(tmp_path), output_dir=str(tmp_path / "out"), engine="bogus"
        )
