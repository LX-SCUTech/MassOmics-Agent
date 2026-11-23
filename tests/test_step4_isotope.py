"""step4 同位素鉴定工具单元测试（离线，无外部软件依赖）。

覆盖：
- IsoXpress：合成同位素特征表检出多峰簇；max_charge 遍历；check_ratio/monotonic 参数透传
- TarMet：Python 回退（特征表 mz/rt 窗口匹配）；R 缺包回退；R 失败优雅降级；max_iso 同位素窗口；
  _build_tarmet_r_script 标记（逗号拼接/Matrix/peakThr NULL/which.min/airPLS 保护）
- AssayR：Python 回退（全 isotopologue 聚合）；_build_assayr_config 15 列 tsv；
  _build_assayr_r_script 标记（无 pattern 参数）；A2 M0 样本名解析；R 缺包回退

不测真实 R 成功路径（离线约束，成功路径在 test_py 实测）。
"""

import numpy as np
import pandas as pd
import pytest

from src.tools.step4_isotope_identification import (
    _assayr_sample_name,
    _assign_clusters_best_charge,
    _build_assayr_config,
    _count_assayr_config_targets,
    _build_assayr_r_script,
    _build_tarmet_r_script,
    _finalize_assayr_r_result,
    _parse_assayr_r_output,
    isotope_identification_assayr_impl,
    isotope_identification_isoxpress_impl,
    isotope_identification_tarmet_impl,
    _resolve_tarmet_targets,
    _tarmet_rt_window,
)


def _write_isotope_feature_csv(path, mz: list[float], rt: list[float],
                               mats: list[list[float]]) -> None:
    """写含同位素簇的特征表 CSV（M0/M1/M2 同 RT、样本强度轮廓成比例）。"""
    names = [f"iso{i}" for i in range(len(mz))]
    n_sample = len(mats[0])
    header = "feature_id,mz,rt_med," + ",".join(f"s{j}" for j in range(n_sample))
    lines = [header]
    for name, m, r, vec in zip(names, mz, rt, mats):
        lines.append(f"{name},{m},{r}," + ",".join(str(v) for v in vec))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ============================= ISOXPRESS =============================
class TestIsoXpress:
    def test_detects_multi_peak_isotope_cluster(self, tmp_path):
        """Δm≈1.0033548378 的 M0/M1/M2 特征（同 RT、轮廓相关）应聚为一簇。"""
        csv = tmp_path / "feature_table.csv"
        _write_isotope_feature_csv(
            csv,
            mz=[100.0500, 101.0537, 102.0571, 150.0000],
            rt=[10.0, 10.0, 10.0, 20.0],
            mats=[[1000, 2000, 3000], [110, 220, 330], [12, 24, 36], [500, 100, 900]],
        )
        out = tmp_path / "out"
        isotope_identification_isoxpress_impl(str(tmp_path), str(out))
        df = pd.read_csv(out / "isotope_identification_isoxpress_result.csv")
        trio = df[df["feature_id"].isin(["iso0", "iso1", "iso2"])]
        assert trio["isotope_cluster_id"].nunique() == 1, "M0/M1/M2 应聚为同一簇"
        assert sorted(trio["isotopologue_offset"].tolist()) == [0, 1, 2]
        assert (trio["isotopologue_count"] == 3).all()
        assert (out / "isotope_identification_isoxpress_summary.txt").is_file()
        summary = (out / "isotope_identification_isoxpress_summary.txt").read_text(encoding="utf-8")
        assert "查无官方出处" in summary

    def test_max_charge_traversal_no_error(self, tmp_path):
        """max_charge 遍历（多电荷方案取最优）不应报错，结果仍可读。"""
        csv = tmp_path / "feature_table.csv"
        _write_isotope_feature_csv(
            csv,
            mz=[100.0500, 101.0537, 102.0571],
            rt=[10.0, 10.0, 10.0],
            mats=[[1000, 2000, 3000], [110, 220, 330], [12, 24, 36]],
        )
        out = tmp_path / "out"
        isotope_identification_isoxpress_impl(
            str(tmp_path), str(out), max_charge=2, charge=1,
        )
        df = pd.read_csv(out / "isotope_identification_isoxpress_result.csv")
        assert (df["isotopologue_count"] == 3).all()
        summary = (out / "isotope_identification_isoxpress_summary.txt").read_text(encoding="utf-8")
        assert "max_charge: 2" in summary

    def test_check_ratio_monotonic_params(self, tmp_path):
        """check_ratio/monotonic 开启后（M1/M0 比合理 + 强度递减）簇仍检出，参数透传不报错。"""
        csv = tmp_path / "feature_table.csv"
        _write_isotope_feature_csv(
            csv,
            mz=[100.0500, 101.0537, 102.0571],
            rt=[10.0, 10.0, 10.0],
            mats=[[1000, 2000, 3000], [110, 220, 330], [12, 24, 36]],
        )
        out = tmp_path / "out"
        isotope_identification_isoxpress_impl(
            str(tmp_path), str(out), check_ratio=True, ratio_tolerance=0.5, monotonic=True,
        )
        df = pd.read_csv(out / "isotope_identification_isoxpress_result.csv")
        assert (df["isotopologue_count"] == 3).all()
        summary = (out / "isotope_identification_isoxpress_summary.txt").read_text(encoding="utf-8")
        assert "check_ratio: True" in summary and "monotonic: True" in summary

    def test_assign_clusters_best_charge_picks_z1(self):
        """z=1（Δm≈1.00335）方案多峰簇特征数最多，应被选中。"""
        mz = np.array([100.0500, 101.0537, 102.0571, 150.0])
        rt = np.array([10.0, 10.0, 10.0, 20.0])
        mat = np.array([[1000, 2000, 3000], [110, 220, 330], [12, 24, 36], [500, 100, 900]])
        cid, off, best_z, multi, rej = _assign_clusters_best_charge(
            mz, rt, mat, charge=1, max_charge=3, mz_tol=0.001, rt_tol=30.0, corr_threshold=0.5,
        )
        assert best_z == 1
        assert multi == 3
        assert rej == {"ratio": 0, "monotonic": 0}


# ============================= TARMET =============================
class TestTarMet:
    def test_python_fallback_matches_targets(self, tmp_path, synthetic_feature_csv):
        """无原始 MS 文件 → Python 回退：按 mz/rt 窗口匹配目标，写 tarmet_target 列。"""
        out = tmp_path / "out"
        isotope_identification_tarmet_impl(
            str(tmp_path), str(out),
            targets=[{"name": "t1", "mz": 100.05, "rt": 1.0}],
        )
        df = pd.read_csv(out / "isotope_identification_tarmet_result.csv")
        assert "tarmet_target" in df.columns
        assert "tarmet_mz_error_ppm" in df.columns
        assert "tarmet_rt_error_s" in df.columns
        assert df["analysis_mode"].eq("python_fallback").all()
        assert df["python_degraded"].eq(True).all()
        row = df[df["feature_id"] == "M1"].iloc[0]
        assert row["tarmet_target"] == "t1"
        assert abs(row["tarmet_mz_error_ppm"]) < 1e-6
        summary = (out / "isotope_identification_tarmet_summary.txt").read_text(encoding="utf-8")
        assert "Python 回退" in summary
        assert "R attempted: False" in summary
        assert "raw MS files: 0" in summary

    def test_r_missing_package_falls_back_to_python(self, tmp_path, monkeypatch,
                                                    mock_subprocess_run):
        """R 脚本 quit(status=20)（缺 mzR/MassSpecWavelet/enviPat）→ 回退 Python 特征表匹配。"""
        synthetic = (
            "feature_id,mz,rt_med,sample1,sample2\n"
            "M1,100.05,1.0,1234,1100\n"
            "M2,200.10,2.0,5678,5300\n"
        )
        (tmp_path / "feature_table.csv").write_text(synthetic, encoding="utf-8")
        (tmp_path / "targets.csv").write_text("name,mz,rt\nt1,100.05,1.0\n", encoding="utf-8")
        (tmp_path / "dummy.mzML").write_text("not-real", encoding="utf-8")

        monkeypatch.setattr("src.tools.step4_isotope_identification._get_rscript",
                            lambda: "fakeRscript")
        mock_subprocess_run(returncode=20)
        out = tmp_path / "out"
        isotope_identification_tarmet_impl(str(tmp_path), str(out))
        df = pd.read_csv(out / "isotope_identification_tarmet_result.csv")
        assert df[df["feature_id"] == "M1"].iloc[0]["tarmet_target"] == "t1"
        summary = (out / "isotope_identification_tarmet_summary.txt").read_text(encoding="utf-8")
        assert "Python 回退" in summary
        assert "R 主路径失败后回退" in summary and "官方 R 包缺失" in summary
        assert "analysis mode: python_fallback" in summary
        assert "R returncode: 20" in summary
        assert "raw MS files: 1" in summary

    def test_r_failure_no_feature_table_graceful(self, tmp_path, monkeypatch,
                                                 mock_subprocess_run):
        """B6：R 脚本执行失败（code=1）且 input_dir 无特征表 → 产出失败原因 summary 而非抛异常。"""
        (tmp_path / "targets.csv").write_text("name,mz,rt\nt1,100.05,1.0\n", encoding="utf-8")
        (tmp_path / "dummy.mzML").write_text("not-real", encoding="utf-8")
        monkeypatch.setattr("src.tools.step4_isotope_identification._get_rscript",
                            lambda: "fakeRscript")
        mock_subprocess_run(returncode=1, stderr="boom")
        out = tmp_path / "out"
        isotope_identification_tarmet_impl(str(tmp_path), str(out))  # 不应抛异常
        assert (out / "isotope_identification_tarmet_result.csv").is_file()
        summary = (out / "isotope_identification_tarmet_summary.txt").read_text(encoding="utf-8")
        assert "R 主路径原因" in summary
        assert "Python 回退失败" in summary
        assert "boom" in summary
        df = pd.read_csv(out / "isotope_identification_tarmet_result.csv")
        assert df["analysis_mode"].eq("python_fallback_unavailable").all()

    def test_build_r_script_contains_official_markers(self):
        """R 脚本内嵌官方函数 + .libPaths 缺失包退出标记。"""
        s = _build_tarmet_r_script(
            ["/x/a.mzML"],
            [{"name": "t1", "mz": 100.05, "rt": 10.0}],
            {
                "output_dir": "/tmp/o", "mz_tol_ppm": 10.0, "rt_tol": 30.0, "charge": 1,
                "resolution": 50000.0, "snr": 4, "scale": 5, "height": 0,
                "fineness": "Medium", "shift": 20, "segment": 20,
            },
        )
        assert "LoadData" in s
        assert "getIsotopicPeaks" in s
        assert "getAlignedEICs" in s
        assert ".libPaths(c(Sys.getenv(\"R_LIBS_USER\"), .libPaths()))" in s
        assert "quit(status=20)" in s

    def test_build_r_script_max_iso_and_bugfixes(self):
        """B1/B2/B3/B6：targets 逗号拼接、library(Matrix)、peakThr 缺省 NULL、max_iso 同位素窗口。"""
        params = {
            "output_dir": "/tmp/o", "mz_tol_ppm": 10.0, "rt_tol": 30.0, "charge": 1,
            "resolution": 50000.0, "snr": 4, "scale": 5, "height": 0,
            "fineness": "Medium", "shift": 20, "segment": 20, "max_iso": 8,
        }
        s = _build_tarmet_r_script(
            ["/x/a.mzML"],
            [
                {"name": "t1", "mz": 100.05, "rt": 10.0},
                {"name": "t2", "mz": 200.10, "rt": 20.0},
            ],
            params,
        )
        # B1：targets 元素间以逗号分隔，R 语法合法
        assert "segment = 20),\n  list(name" in s
        # B2：加载 Matrix（airPLS 依赖）
        assert "library(Matrix)" in s
        # B3：height=0 时 peakThr 传 NULL，避开 MassSpecWavelet 的 signal 依赖
        assert "peakThr = if (tg$height > 0) tg$height else NULL" in s
        # B4：widthEstimationCWT 并列最小值改 which.min
        assert "minIndexLeft=useL[which.min(x[useL])]" in s
        assert "minIndexRight=useR[which.min(x[useR])]" in s
        assert "minbaselineIndexLeft=biLeft[which.min(x[biLeft])]" in s
        assert "minbaselineIndexRight=biRight[which.min(x[biRight])]" in s
        assert "which(min(x[biLeft])==x[biLeft])" not in s
        assert "which(min(x[biRight])==x[biRight])" not in s
        # B5：airPLS 零信号提前退出 + getMzEICs tryCatch
        assert "sum(abs(x)) == 0) return(rep(0,length(x)))" in s
        assert "tryCatch(airPLS(eic$intensity)" in s
        # B6：max_iso=8 → 同位素窗口 0:(7)；默认 4 → 0:(3)
        assert "0:(7)" in s
        s4 = _build_tarmet_r_script(
            ["/x/a.mzML"],
            [{"name": "t1", "mz": 100.05, "rt": 10.0}],
            {
                "output_dir": "/tmp/o", "mz_tol_ppm": 10.0, "rt_tol": 30.0, "charge": 1,
                "resolution": 50000.0, "snr": 4, "scale": 5, "height": 0,
                "fineness": "Medium", "shift": 20, "segment": 20,
            },
        )
        assert "0:(3)" in s4

    def test_build_r_script_formula_pattern_mode(self):
        """TarMet target 提供 formula/adduct 时必须生成理论模式并计算 similarity。"""
        s = _build_tarmet_r_script(
            ["/x/a.mzML"],
            [{"name": "glucose", "mz": 180.063, "rt": 10.0,
              "formula": "C6H12O6", "adduct": "M+H"}],
            {
                "output_dir": "/tmp/o", "mz_tol_ppm": 10.0, "rt_tol": 30.0, "charge": 1,
                "resolution": 50000.0, "snr": 4, "scale": 5, "height": 0,
                "fineness": "Medium", "shift": 20, "segment": 20,
            },
        )
        assert "getIsotopicPattern(tg$formula" in s
        assert "theoretical = if (!is.null(theoretical))" in s
        assert "pattern_mode = pattern_mode" in s
        assert "baseline = FALSE" in s

    def test_build_r_script_uses_per_target_official_fields(self):
        """targets.csv 官方字段必须贯通到 R target 列表和峰选择。"""
        s = _build_tarmet_r_script(
            ["/x/a.mzML"],
            [{"name": "glucose", "mz": 180.063, "rt": 10.0,
              "formula": "C6H12O6", "adduct": "M+H", "ppm": 3,
              "rtmin": 8.0, "rtmax": 12.0, "scale": 7, "height": 12,
              "snr": 6}],
            {"output_dir": "/tmp/o", "mz_tol_ppm": 10.0, "rt_tol": 30.0,
             "charge": 1, "resolution": 50000.0, "snr": 4, "scale": 5,
             "height": 0, "fineness": "Medium", "shift": 20, "segment": 20},
        )
        assert "ppm = 3.0" in s
        assert "rt_left = 8.0, rt_right = 12.0" in s
        assert "scale = 7.0, height = 12.0, snr = 6.0" in s
        assert "which.max(Similarity)" in s
        assert "which.max(PeakArea)" in s
        assert "selected_peak_index = selected_peak" in s
        assert "peak_selection = peak_selection" in s

    def test_resolve_targets_accepts_official_target_name_and_rt_bounds(self, tmp_path):
        cfg = tmp_path / "targets.csv"
        cfg.write_text(
            "target,mz,formula,adduct,ppm,rtmin,rtmax,scale,height,snr\n"
            "glucose,180.063,C6H12O6,M+H,3,8,12,7,12,6\n",
            encoding="utf-8",
        )
        targets = _resolve_tarmet_targets(str(tmp_path), None, "targets.csv")
        assert targets[0]["name"] == "glucose"
        assert targets[0]["ppm"] == 3
        assert _tarmet_rt_window(targets[0], 30) == (8.0, 12.0)

    def test_python_fallback_uses_target_rt_bounds_in_seconds(self, tmp_path):
        (tmp_path / "feature_table.csv").write_text(
            "feature_id,mz,rt_med,s1\n" "f1,100,9,10\n" "f2,100,20,10\n",
            encoding="utf-8",
        )
        out = tmp_path / "out"
        isotope_identification_tarmet_impl(
            str(tmp_path), str(out),
            targets=[{"name": "x", "mz": 100, "rt": 20, "rtmin": 8, "rtmax": 12}],
        )
        result = pd.read_csv(out / "isotope_identification_tarmet_result.csv")
        assert result.loc[result["feature_id"] == "f1", "tarmet_target"].iloc[0] == "x"
        assert pd.isna(result.loc[result["feature_id"] == "f2", "tarmet_target"].iloc[0])

    def test_rt_bounds_reject_mixed_or_reversed_units(self):
        with pytest.raises(ValueError, match="provided together"):
            _tarmet_rt_window({"name": "x", "rt": 10, "rtmin": 8}, 30)
        with pytest.raises(ValueError, match="rtmax must be >= rtmin"):
            _tarmet_rt_window({"name": "x", "rtmin": 12, "rtmax": 8}, 30)


# ============================= AssayR =============================
class TestAssayR:
    def test_python_fallback_computes_isotopologue_fractions(self, tmp_path):
        """Python 回退：对同位素簇计算 M0/M1/M2 占比、碳数估计 + 全 isotopologue 面积/丰度。"""
        csv = tmp_path / "feature_table.csv"
        _write_isotope_feature_csv(
            csv,
            mz=[200.1000, 201.1037, 202.1071],
            rt=[5.0, 5.0, 5.0],
            mats=[[1000, 2000], [110, 220], [12, 24]],
        )
        out = tmp_path / "out"
        isotope_identification_assayr_impl(str(tmp_path), str(out))
        df = pd.read_csv(out / "isotope_identification_assayr_result.csv")
        for col in ["isotopologue_area", "isotopologue_frac",
                    "isotopologue_frac_M0", "isotopologue_frac_M1", "isotopologue_frac_M2",
                    "theoretical_frac_M1", "theoretical_frac_M2", "est_carbon_count", "M1_excess_frac"]:
            assert col in df.columns
        m0 = df[df["feature_id"] == "iso0"].iloc[0]
        assert m0["isotopologue_frac_M1"] > 0.05
        # 全 isotopologue 丰度之和为 1（每个特征即一个 isotopologue）
        iso1 = df[df["feature_id"] == "iso1"].iloc[0]
        assert iso1["isotopologue_offset"] == 1
        assert 0.05 < iso1["isotopologue_frac"] < 0.15
        summary = (out / "isotope_identification_assayr_summary.txt").read_text(encoding="utf-8")
        assert "Python 回退" in summary
        assert "isotopologue_area" in summary

    def test_build_config_generates_15_column_tsv(self, tmp_path):
        """_build_assayr_config 生成 AssayR 15 列 tsv。"""
        targets = [{"name": "glc", "mz": 179.0561, "rt": 15.0}]
        params = {
            "output_dir": str(tmp_path), "mz_tol_ppm": 10.0, "rt_tol": 30.0,
            "c13_max": 3, "n15_max": 0, "h2_max": 0, "seconds": 14, "threshold": 0,
        }
        path = _build_assayr_config(str(tmp_path), targets, "", params)
        assert path is not None and __import__("os").path.isfile(path)
        df = pd.read_csv(path, sep="\t")
        assert list(df.columns) == [
            "target", "name", "mz", "ppm", "rt.min", "rt.max", "seconds", "threshold",
            "known.alternatives", "C13", "N15", "H2", "event", "interactive", "comment",
        ]
        assert int(df["C13"].iloc[0]) == 3
        assert str(df["interactive"].iloc[0]) == "no"

    def test_build_config_uses_given_csv(self, tmp_path):
        """config_csv 必须符合 AssayR 15 列契约。"""
        cfg = tmp_path / "custom.tsv"
        cfg.write_text("target\nx\n", encoding="utf-8")
        with pytest.raises(ValueError, match="missing columns"):
            _build_assayr_config(
                str(tmp_path), [{"name": "g", "mz": 100.0, "rt": 1.0}], str(cfg), {},
            )

    def test_build_r_script_contains_official_markers(self):
        """AssayR R 脚本含 .libPaths 缺失包退出标记 + 官方函数调用（A1：无 0.1.5 不存在的 pattern 参数）。"""
        s = _build_assayr_r_script("/tmp/cfg.tsv", "/tmp/mzml", "/tmp/out")
        assert "run.config.tics" in s
        assert "run.config.peaks" in s
        assert "Interactive = FALSE" in s
        assert ".libPaths(c(Sys.getenv(\"R_LIBS_USER\"), .libPaths()))" in s
        assert "quit(status=20)" in s
        # A1：安装版 AssayR 0.1.5 的 run.config.tics 无 pattern 形参
        assert "run.config.tics(path.to.config.tsv = \"/tmp/cfg.tsv\", path.to.mzMLs = \"/tmp/mzml\")" in s
        assert "pattern = \"\\\\.mzML\"" not in s

    def test_assayr_sample_name_parses_m0(self):
        """A2：M0 尾缀 0 与 m/z 范围残迹应剥离，同一样本 M0/M1..M6 收敛到同一 sample 值。"""
        # 多文件场景（full_r3）：M0 尾缀 0 粘连
        assert _assayr_sample_name("n02_n1-60minutepulse10") == "n02_n1-60minutepulse1"
        assert _assayr_sample_name("n02_n1-60minutepulse1-13C-1") == "n02_n1-60minutepulse1"
        assert _assayr_sample_name("n03_n1-5minutepulse20") == "n03_n1-5minutepulse2"
        assert _assayr_sample_name("n03_n1-5minutepulse2-13C-2") == "n03_n1-5minutepulse2"
        # 单文件场景：保留官方列主体，不能把不同列宽泛压缩成同一个 "n"
        m0 = _assayr_sample_name("n179_05-179_06_0")
        m1 = _assayr_sample_name("n180_06-180_06_-13C-1")
        assert m0 == "n179_05-179_06"
        assert m1 == "n180_06-180_06"
        assert m0 != m1

    def test_r_missing_package_falls_back_to_python(self, tmp_path, monkeypatch,
                                                    mock_subprocess_run):
        """R 脚本 quit(status=20)（缺 AssayR 包）→ 回退 Python 特征表簇计算。"""
        csv = tmp_path / "feature_table.csv"
        _write_isotope_feature_csv(
            csv,
            mz=[200.1000, 201.1037, 202.1071],
            rt=[5.0, 5.0, 5.0],
            mats=[[1000, 2000], [110, 220], [12, 24]],
        )
        (tmp_path / "targets.csv").write_text("name,mz,rt\nc0,200.1,5.0\n", encoding="utf-8")
        (tmp_path / "dummy.mzML").write_text("not-real", encoding="utf-8")

        monkeypatch.setattr("src.tools.step4_isotope_identification._get_rscript",
                            lambda: "fakeRscript")
        mock_subprocess_run(returncode=20)
        out = tmp_path / "out"
        isotope_identification_assayr_impl(str(tmp_path), str(out))
        df = pd.read_csv(out / "isotope_identification_assayr_result.csv")
        assert "isotopologue_frac_M1" in df.columns
        summary = (out / "isotope_identification_assayr_summary.txt").read_text(encoding="utf-8")
        assert "Python 回退" in summary
        assert "python_degraded: True" in summary
        assert "R returncode: 20" in summary

    def test_parse_and_finalize_assayr_r_output(self, tmp_path):
        """读回 AssayR result1.csv → 长表 + M0/M1 占比（不依赖真实 R）。"""
        out = tmp_path / "out"
        out.mkdir()
        result = (
            ",sample1-0,sample1-13C-1,sample2-0,sample2-13C-1\n"
            "glc peak1,1000,110,800,88\n"
            "glc peak2,200,22,400,44\n"
        )
        (out / "result1.csv").write_text(result, encoding="utf-8")
        targets = [{"name": "glc", "mz": 179.0561, "rt": 15.0}]
        area_long = _parse_assayr_r_output(str(out), targets)
        assert list(area_long.columns) == ["metabolite_peak", "sample_iso", "area",
                                           "metabolite", "peak", "isotopologue", "sample"]
        assert (out / "assayr_area_matrix.csv").is_file()
        assert set(area_long["peak"]) == {"peak1", "peak2"}
        params = {
            "output_dir": str(out), "charge": 1, "mz_tol_ppm": 10.0, "rt_tol": 30.0,
            "c13_max": 3, "n15_max": 0, "h2_max": 0,
        }
        _finalize_assayr_r_result(str(out), targets, area_long, params)
        df = pd.read_csv(out / "isotope_identification_assayr_result.csv")
        assert set(df["metabolite"].tolist()) == {"glc"}
        assert set(df["peak"].tolist()) == {"peak1", "peak2"}
        # 全 isotopologue 聚合：c13_max=3 → M0..M3 各同位素体面积与丰度都输出
        assert sorted(df["isotopologue_offset"].unique().tolist()) == [0, 1, 2, 3]
        assert all(sorted(g["isotopologue_offset"].tolist()) == [0, 1, 2, 3]
                   for _, g in df.groupby("peak"))
        assert {"isotopologue_area", "isotopologue_frac"}.issubset(df.columns)
        row0 = df[df["isotopologue_offset"] == 0].iloc[0]
        row1 = df[df["isotopologue_offset"] == 1].iloc[0]
        row2 = df[df["isotopologue_offset"] == 2].iloc[0]
        assert row0["isotopologue_area"] == pytest.approx(1800)  # peak1 sample1-0 + sample2-0
        assert row1["isotopologue_area"] == pytest.approx(198)  # peak1 sample1-13C-1 + sample2-13C-1
        assert row2["isotopologue_area"] == pytest.approx(0)  # M2 无数据 → 面积 0
        assert row0["isotopologue_frac"] == pytest.approx(1800 / 1998, rel=1e-6)
        assert row1["isotopologue_frac"] == pytest.approx(198 / 1998, rel=1e-6)
        assert df["isotopologue_frac_M1"].iloc[0] > 0.05

    def test_parse_empty_assayr_result_is_structured(self, tmp_path):
        """AssayR 无峰/空 result1.csv 应产出可读空长表而非抛异常。"""
        out = tmp_path / "out"
        out.mkdir()
        (out / "result1.csv").write_text("", encoding="utf-8")
        area_long = _parse_assayr_r_output(str(out), [])
        assert area_long.empty
        assert list(area_long.columns) == ["metabolite_peak", "sample_iso", "area",
                                           "metabolite", "peak", "isotopologue", "sample"]
        assert (out / "assayr_area_matrix.csv").read_text(encoding="utf-8").splitlines()[0].startswith(
            "metabolite_peak,sample_iso,area"
        )

    def test_finalize_preserves_zero_area_split_peak(self, tmp_path):
        """分峰结果即使面积全为 0，也应保留 peak 及完整 isotopologue 行。"""
        out = tmp_path / "out"
        out.mkdir()
        (out / "result1.csv").write_text(
            ",sample1-0,sample1-13C-1\n"
            "glc peak1,100,10\n"
            "glc peak2,0,0\n",
            encoding="utf-8",
        )
        area_long = _parse_assayr_r_output(str(out), [{"name": "glc", "mz": 100.0, "rt": 1.0}])
        _finalize_assayr_r_result(
            str(out), [{"name": "glc", "mz": 100.0, "rt": 1.0}], area_long,
            {"output_dir": str(out), "charge": 1, "mz_tol_ppm": 10.0, "rt_tol": 30.0,
             "c13_max": 1, "n15_max": 0, "h2_max": 0},
        )
        df = pd.read_csv(out / "isotope_identification_assayr_result.csv")
        zero_peak = df[df["peak"] == "peak2"]
        assert sorted(zero_peak["isotopologue_offset"].tolist()) == [0, 1]
        assert (zero_peak["isotopologue_area"] == 0).all()
        assert (zero_peak["isotopologue_frac"] == 0).all()

    def test_r_failure_provenance_is_written_to_fallback(self, tmp_path, monkeypatch,
                                                         mock_subprocess_run):
        """R 失败后回退结果应保留失败原因及当前执行模式。"""
        _write_isotope_feature_csv(
            tmp_path / "feature_table.csv",
            mz=[100.0, 101.0034], rt=[1.0, 1.0], mats=[[100, 10], [10, 1]],
        )
        (tmp_path / "targets.csv").write_text("name,mz,rt\nglc,100,1\n", encoding="utf-8")
        (tmp_path / "sample.mzML").write_text("not-real", encoding="utf-8")
        monkeypatch.setattr("src.tools.step4_isotope_identification._get_rscript", lambda: "fakeRscript")
        mock_subprocess_run(returncode=1, stderr="boom")
        out = tmp_path / "out"
        isotope_identification_assayr_impl(str(tmp_path), str(out))
        result = pd.read_csv(out / "isotope_identification_assayr_result.csv")
        assert (result["analysis_mode"] == "python_fallback").all()
        assert result["r_failure_reason"].str.contains("R process failed").all()
        assert result["r_failure_reason"].str.contains("boom").all()

    def test_config_target_count_uses_user_config(self, tmp_path):
        """配置行数以用户提供的 config 为准，而不是自动解析 targets 数量。"""
        cfg = tmp_path / "custom.tsv"
        cfg.write_text("target\tname\tmz\n" "a\tA\t100\n" "b\tB\t200\n", encoding="utf-8")
        assert _count_assayr_config_targets(str(cfg)) == 2
