"""CAMERA 冗余特征过滤工具单元测试：双引擎调度器 + R 脚本生成 + T1.3 死参数激活。

不运行真实 R（离线套件）：拦截 subprocess.run 捕获临时 R 脚本内容，monkeypatch
`_get_rscript` 与 `_r_pkg_available`（绕过模块级 `_R_PKG_CACHE` 保证确定性），
覆盖：
  - engine="python" 回退在合成特征表上产出契约文件
  - engine="r" 的 CAMERA annotate R 脚本生成（library(CAMERA)/groupFWHM/
    findIsotopes/groupCorr/findAdducts）
  - engine="auto" 按 R 包可用性切换 R/Python 分支
  - T1.3 死参数激活：cor_eic_th（跨样本峰强度相关代理）、maxcharge（电荷感知
    同位素匹配 1.003355/z）、filter_by_ips（源内产物冗余标记门控）
  - _validate_step3_params 参数校验
"""

import shutil
import subprocess
import types

import pandas as pd
import pytest

from src.tools.step3_redundant_feature_filtering import (
    _camera_r_script,
    _normalize_polarity,
    _validate_step3_params,
    redundant_feature_filtering_camera_impl,
)

_CONTRACT_FILES = ("all_camera_annotated.csv", "feature_table_filtered.csv", "camera_summary.txt")


def test_camera_filtered_rows_keep_upstream_measurement_identity_and_values(tmp_path):
    import time
    from src.measurement_provenance import load_feature_views, load_measurement_state, write_measurement_provenance
    from src.tools.step3_redundant_feature_filtering import _camera_build_outputs
    from src.mcp_server.server import _format_tool_result
    import json

    source = tmp_path / "input"
    output = tmp_path / "camera"
    source.mkdir()
    output.mkdir()
    frame = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [100., 101.], "rt_med": [30., 30.],
                          "S1": [1200., 300.], "S2": [1300., 350.]})
    frame.to_csv(source / "feature_table.csv", index=False)
    states = pd.DataFrame({"S1": ["detected", "detected"], "S2": ["gap_filled", "detected"]},
                          index=["F1", "F2"])
    write_measurement_provenance(frame, ["S1", "S2"], str(source),
                                 namespace="real_input_namespace", states=states, kind="ms1_full")
    annotated = pd.DataFrame({"feature_id": ["F1", "F2"], "is_redundant": [False, True],
                              "is_ips": [False, False], "isotopes": ["", ""]})
    _camera_build_outputs(str(output), str(source), [annotated], {
        "S1": {"total_features": 2, "redundant_features": 1, "pcgroups": 2},
    }, 1, "positive", 10., .01, .6, .75, 6., time.time())
    result = pd.read_csv(output / "feature_table_filtered.csv")
    pd.testing.assert_frame_equal(result, frame.iloc[:1].reset_index(drop=True))
    inherited, audit = load_measurement_state(output, ["F1"], ["S1", "S2"])
    assert audit["namespace"] == "real_input_namespace"
    assert inherited.loc["F1"].to_dict() == {"S1": "detected", "S2": "gap_filled"}
    views = load_feature_views(output)
    assert views[0]["feature_ids"] == ["F1"]
    payload = json.loads(_format_tool_result("redundant_feature_filtering_camera", [str(output)]))
    assert payload["feature_views"][0]["feature_namespace"] == "real_input_namespace"


def _guard_no_r(monkeypatch: pytest.MonkeyPatch) -> None:
    """断言绝不触发 R 子进程：一旦 subprocess.run 被调用即测试失败。"""

    def _boom(*args, **kwargs):
        raise AssertionError("subprocess.run 不应被调用（不应触发 R 分支）")

    monkeypatch.setattr(subprocess, "run", _boom)
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._get_rscript", lambda: "/fake/Rscript"
    )


def _read_all_annotated(out_dir) -> pd.DataFrame:
    return pd.read_csv(out_dir / "all_camera_annotated.csv")


@pytest.fixture
def synthetic_camera_input(tmp_workspace, synthetic_feature_csv):
    """把 conftest 的 synthetic 特征表放进独立 input 目录（含 feature_table.csv）。"""
    in_dir = tmp_workspace / "input"
    in_dir.mkdir()
    shutil.copy2(synthetic_feature_csv, in_dir / "feature_table.csv")
    return in_dir


@pytest.fixture
def camera_input_dir(tmp_workspace):
    """按给定行构造 2 样本宽表输入目录。rows 每项为 {fid,mz,rt,s1,s2}。"""

    def _make(rows) -> str:
        in_dir = tmp_workspace / "input"
        in_dir.mkdir(exist_ok=True)
        cols = ["feature_id", "mz", "rt_med", "sample1", "sample2"]
        lines = [",".join(cols)]
        for r in rows:
            lines.append(f"{r['fid']},{r['mz']},{r['rt']},{r['s1']},{r['s2']}")
        (in_dir / "feature_table.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(in_dir)

    return _make


@pytest.fixture
def camera_r_capture(monkeypatch: pytest.MonkeyPatch):
    """拦截 subprocess.run 捕获 CAMERA R 脚本，并写入 mock 的 _camera_raw.csv。"""

    def _install(raw_rows: list[dict]):
        captured: dict = {}

        class _FakeRun:
            def __call__(self, *args, **kwargs):
                r_file = args[0][1]
                with open(r_file, encoding="utf-8") as f:
                    captured["script"] = f.read()
                captured["cli_args"] = args[0][2:]
                out_csv = args[0][5]
                pd.DataFrame(raw_rows).to_csv(out_csv, index=False)
                return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        monkeypatch.setattr(subprocess, "run", _FakeRun())
        monkeypatch.setattr(
            "src.tools.step3_redundant_feature_filtering._get_rscript", lambda: "/fake/Rscript"
        )
        return captured

    return _install


# ═══════════════════════════════════════════════════════════════════════════════
# 1. Python 回退契约输出
# ═══════════════════════════════════════════════════════════════════════════════


def test_python_fallback_produces_contract_files(synthetic_camera_input, tmp_workspace, monkeypatch):
    """engine='python' 在 synthetic 特征表上产出三份契约文件。"""
    _guard_no_r(monkeypatch)
    out = tmp_workspace / "out"
    redundant_feature_filtering_camera_impl(
        input_dir=synthetic_camera_input, output_dir=str(out), engine="python"
    )
    for name in _CONTRACT_FILES:
        assert (out / name).exists(), f"缺少契约文件 {name}"

    df = _read_all_annotated(out)
    assert {"feature_id", "is_redundant", "isotopes", "adduct", "pcgroup"} <= set(df.columns)
    # synthetic 表 3 特征 m/z 相距过远，无假谱图/同位素/加合物 → 无冗余
    assert not df["is_redundant"].any()

    summary = (out / "camera_summary.txt").read_text(encoding="utf-8")
    assert "CAMERA Redundant Feature Filtering" in summary
    assert "样本数: 2" in summary


def test_python_fallback_filtered_table_keeps_all(synthetic_camera_input, tmp_workspace, monkeypatch):
    """synthetic 表无冗余特征 → feature_table_filtered.csv 保留全部 3 行。"""
    _guard_no_r(monkeypatch)
    out = tmp_workspace / "out"
    redundant_feature_filtering_camera_impl(
        input_dir=synthetic_camera_input, output_dir=str(out), engine="python"
    )
    ft = pd.read_csv(out / "feature_table_filtered.csv")
    assert set(ft["feature_id"]) == {"M1", "M2", "M3"}


def test_camera_merged_output_tracks_sample_and_preserves_real_xcms_ranges(
    tmp_workspace, monkeypatch
):
    """合并表必须可追溯样本；XCMS 范围字段仅在输入真实提供时原样透传。"""
    _guard_no_r(monkeypatch)
    in_dir = tmp_workspace / "input_with_ranges"
    in_dir.mkdir()
    pd.DataFrame(
        {
            "feature_id": ["F1", "F2"],
            "mz": [100.0, 200.0],
            "mzmin": [99.99, 199.99],
            "mzmax": [100.01, 200.01],
            "rt_med": [10.0, 20.0],
            "rtmin": [9.5, 19.5],
            "rtmax": [10.5, 20.5],
            "npeaks": [2, 2],
            "sample1": [1000, 2000],
            "sample2": [1100, 2100],
        }
    ).to_csv(in_dir / "feature_table.csv", index=False)

    out = tmp_workspace / "out_with_ranges"
    redundant_feature_filtering_camera_impl(
        input_dir=str(in_dir), output_dir=str(out), engine="python"
    )

    merged = _read_all_annotated(out)
    assert {"sample", "mzmin", "mzmax", "rtmin", "rtmax", "npeaks"} <= set(merged.columns)
    assert set(merged["sample"]) == {"sample1", "sample2"}
    f1 = merged[merged["feature_id"] == "F1"]
    assert set(f1["mzmin"]) == {99.99}
    assert set(f1["rtmax"]) == {10.5}


def test_camera_does_not_fabricate_missing_xcms_ranges(
    synthetic_camera_input, tmp_workspace, monkeypatch
):
    """输入没有真实峰边界时，输出不得用人工窗口冒充 XCMS 字段。"""
    _guard_no_r(monkeypatch)
    out = tmp_workspace / "out_without_ranges"
    redundant_feature_filtering_camera_impl(
        input_dir=synthetic_camera_input, output_dir=str(out), engine="python"
    )
    merged = _read_all_annotated(out)
    assert "sample" in merged.columns
    assert not {"mzmin", "mzmax", "rtmin", "rtmax", "npeaks"} & set(merged.columns)


# ═══════════════════════════════════════════════════════════════════════════════
# 2. R 脚本生成（engine='r'）
# ═══════════════════════════════════════════════════════════════════════════════

_RAW_ROWS = [
    {"mz": 100.05, "rt": 1.0, "isotopes": "", "adduct": "", "pcgroup": 1, "sample1": 1234, "sample2": 1100},
    {"mz": 200.10, "rt": 2.0, "isotopes": "[1][M+1]+", "adduct": "", "pcgroup": 1, "sample1": 5678, "sample2": 5300},
    {"mz": 300.15, "rt": 3.0, "isotopes": "", "adduct": "", "pcgroup": 1, "sample1": 9012, "sample2": 8800},
]


def test_r_script_has_camera_annotate_flow(synthetic_camera_input, tmp_workspace, camera_r_capture, monkeypatch):
    """engine='r' 生成的 R 脚本含完整 CAMERA annotate 流程。"""
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )
    captured = camera_r_capture(_RAW_ROWS)
    out = tmp_workspace / "out"
    redundant_feature_filtering_camera_impl(
        input_dir=synthetic_camera_input,
        output_dir=str(out),
        engine="r",
        ppm=12.5,
        mzabs=0.02,
    )
    s = captured["script"]
    assert "library(CAMERA)" in s
    assert "groupFWHM(" in s
    assert "findIsotopes(" in s
    assert "ppm = ppm, mzabs = mzabs" in s
    assert captured["cli_args"][-2:] == ["12.5", "0.02"]
    assert "groupCorr(" in s
    assert "findAdducts(" in s
    assert "xsAnnotate(" in s
    # R peaklist 回写契约输出，M2（同位素 [M+1]+）标冗余 → 对齐级过滤移除
    df = _read_all_annotated(out)
    assert bool(df[df["feature_id"] == "M2"]["is_redundant"].any())
    ft = pd.read_csv(out / "feature_table_filtered.csv")
    assert "M2" not in set(ft["feature_id"])
    assert (out / "camera_summary.txt").exists()


def test_camera_r_script_injects_params():
    """R 脚本把 CAMERA 参数注入对应的实际调用。"""
    s = _camera_r_script(
        sigma=6.0,
        perfwhm=0.6,
        maxcharge=3,
        maxiso=4,
        cor_eic_th=0.75,
        polarity="positive",
    )
    assert "groupFWHM(an, sigma = 6.0, perfwhm = 0.6)" in s
    assert "ppm <- as.numeric(args[5])" in s
    assert "mzabs <- as.numeric(args[6])" in s
    assert "findIsotopes(an, maxcharge = 3, maxiso = 4, ppm = ppm, mzabs = mzabs)" in s
    assert "findAdducts(an, ppm = ppm, mzabs = mzabs, polarity = 'positive')" in s
    assert "cor_eic_th = 0.75" in s


# ═══════════════════════════════════════════════════════════════════════════════
# 3. engine='auto' 切换
# ═══════════════════════════════════════════════════════════════════════════════


def test_auto_prefers_r_when_pkg_available(synthetic_camera_input, tmp_workspace, camera_r_capture, monkeypatch):
    """engine='auto' 且 R 包可用 → 走 R 分支（捕获到脚本）。"""
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )
    captured = camera_r_capture(_RAW_ROWS)
    out = tmp_workspace / "out"
    redundant_feature_filtering_camera_impl(
        input_dir=synthetic_camera_input, output_dir=str(out), engine="auto"
    )
    assert "script" in captured
    assert "groupFWHM(" in captured["script"]


def test_auto_falls_back_python_when_pkg_unavailable(synthetic_camera_input, tmp_workspace, monkeypatch):
    """engine='auto' 且 R 包不可用 → 回退 Python（产出 python 契约文件，不触 R）。"""
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: False
    )
    _guard_no_r(monkeypatch)
    out = tmp_workspace / "out"
    redundant_feature_filtering_camera_impl(
        input_dir=synthetic_camera_input, output_dir=str(out), engine="auto"
    )
    assert (out / "all_camera_annotated.csv").exists()
    df = _read_all_annotated(out)
    # synthetic 表 python 回退全部 pcgroup=-1（无假谱图）
    assert set(df["pcgroup"]) == {-1}


# ═══════════════════════════════════════════════════════════════════════════════
# 4. T1.3 死参数激活
# ═══════════════════════════════════════════════════════════════════════════════

_CORR_ROWS = [
    {"fid": "F1", "mz": 100.000, "rt": 1.0, "s1": 1000, "s2": 2000},
    {"fid": "F2", "mz": 100.008, "rt": 1.1, "s1": 2000, "s2": 4000},
]


def test_two_sample_intensity_correlation_does_not_mark_redundant(
    camera_input_dir, tmp_workspace, monkeypatch
):
    """两点 Pearson 相关恒为 +/-1，不能充当 EIC 证据直接删峰。"""
    _guard_no_r(monkeypatch)
    in_dir = camera_input_dir(_CORR_ROWS)

    out = tmp_workspace / "out"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir, output_dir=str(out), engine="python", cor_eic_th=0.5
    )
    df = _read_all_annotated(out)
    assert not df["is_redundant"].any()


_ADDUCT_IPS_ROWS = [
    {"fid": "main", "mz": 201.007276, "rt": 5.0, "s1": 2000, "s2": 2200},
    {"fid": "satellite", "mz": 182.991976, "rt": 5.1, "s1": 500, "s2": 550},
]


def test_adduct_ips_marks_only_satellite(camera_input_dir, tmp_workspace, monkeypatch):
    """加合物对含 IPS 时只标源内产物端，不能把主峰一起标冗余。"""
    _guard_no_r(monkeypatch)
    in_dir = camera_input_dir(_ADDUCT_IPS_ROWS)
    out = tmp_workspace / "out_ips_pair"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir, output_dir=str(out), engine="python"
    )

    df = _read_all_annotated(out).drop_duplicates("feature_id").set_index("feature_id")
    assert df.loc["main", "adduct"] == "[M+H]+"
    assert not bool(df.loc["main", "is_ips"])
    assert not bool(df.loc["main", "is_redundant"])
    assert df.loc["satellite", "adduct"] == "[M-H2O+H]+"
    assert bool(df.loc["satellite", "is_ips"])
    assert bool(df.loc["satellite", "is_redundant"])


def test_filter_by_ips_false_keeps_annotated_satellite(
    camera_input_dir, tmp_workspace, monkeypatch
):
    """filter_by_ips=False 保留 IPS 注释，但不因源内产物证据删除卫星峰。"""
    _guard_no_r(monkeypatch)
    in_dir = camera_input_dir(_ADDUCT_IPS_ROWS)
    out = tmp_workspace / "out_ips_disabled"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir,
        output_dir=str(out),
        engine="python",
        filter_by_ips=False,
    )

    df = _read_all_annotated(out).drop_duplicates("feature_id").set_index("feature_id")
    assert bool(df.loc["satellite", "is_ips"])
    assert not bool(df.loc["satellite", "is_redundant"])


@pytest.mark.parametrize("filter_by_ips, expected_satellite_redundant", [(True, True), (False, False)])
def test_r_adduct_ips_marks_only_satellite_and_honors_filter(
    camera_input_dir,
    tmp_workspace,
    camera_r_capture,
    monkeypatch,
    filter_by_ips,
    expected_satellite_redundant,
):
    """R peaklist 解析不能把 IPS 状态传播到主峰，且必须遵守公开开关。"""
    monkeypatch.setattr(
        "src.tools.step3_redundant_feature_filtering._r_pkg_available", lambda pkg: True
    )
    in_dir = camera_input_dir(_ADDUCT_IPS_ROWS)
    camera_r_capture([
        {
            "mz": 201.007276, "rt": 5.0, "isotopes": "",
            "adduct": "[M+H]+ 200.0", "pcgroup": 1,
            "sample1": 2000, "sample2": 2200,
        },
        {
            "mz": 182.991976, "rt": 5.1, "isotopes": "",
            "adduct": "[M-H2O+H]+ 200.0", "pcgroup": 1,
            "sample1": 500, "sample2": 550,
        },
    ])
    out = tmp_workspace / f"out_r_ips_{filter_by_ips}"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir,
        output_dir=str(out),
        engine="r",
        filter_by_ips=filter_by_ips,
    )

    df = _read_all_annotated(out).drop_duplicates("feature_id").set_index("feature_id")
    assert not bool(df.loc["main", "is_ips"])
    assert not bool(df.loc["main", "is_redundant"])
    assert bool(df.loc["satellite", "is_ips"])
    assert bool(df.loc["satellite", "is_redundant"]) is expected_satellite_redundant


def test_isolated_peak_without_observed_pair_is_not_redundant(
    camera_input_dir, tmp_workspace, monkeypatch
):
    """孤立峰虽可产生候选加合物假设，但无 observed pair 时不得标冗余。"""
    _guard_no_r(monkeypatch)
    in_dir = camera_input_dir([
        {"fid": "isolated", "mz": 182.991976, "rt": 5.0, "s1": 500, "s2": 550},
    ])
    out = tmp_workspace / "out_isolated"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir, output_dir=str(out), engine="python"
    )

    df = _read_all_annotated(out)
    assert not df["is_redundant"].any()
    assert not df["is_ips"].any()


_MAXCHARGE_ROWS = [
    {"fid": "F1", "mz": 500.5000, "rt": 5.0, "s1": 1000, "s2": 1000},
    {"fid": "F2", "mz": 501.0017, "rt": 5.1, "s1": 500, "s2": 500},
]


def test_maxcharge_controls_z_aware_isotope_matching(camera_input_dir, tmp_workspace, monkeypatch):
    """maxcharge：同位素匹配电荷感知 1.003355/z；z=2 场景 maxcharge=1 不匹配、=2 匹配标冗余。"""
    _guard_no_r(monkeypatch)
    in_dir = camera_input_dir(_MAXCHARGE_ROWS)

    out_mc1 = tmp_workspace / "out_mc1"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir, output_dir=str(out_mc1), engine="python", maxcharge=1
    )
    df_mc1 = _read_all_annotated(out_mc1)
    assert not bool(df_mc1[df_mc1["feature_id"] == "F2"]["is_redundant"].any())

    out_mc2 = tmp_workspace / "out_mc2"
    redundant_feature_filtering_camera_impl(
        input_dir=in_dir, output_dir=str(out_mc2), engine="python", maxcharge=2
    )
    df_mc2 = _read_all_annotated(out_mc2)
    assert bool(df_mc2[df_mc2["feature_id"] == "F2"]["is_redundant"].any())
    assert bool(df_mc2[df_mc2["feature_id"] == "F2"]["isotopes"].str.contains("[M+1]+").any())


# ═══════════════════════════════════════════════════════════════════════════════
# 5. 参数校验
# ═══════════════════════════════════════════════════════════════════════════════


def test_validate_step3_params_rejects_invalid_camera_values():
    """CAMERA 非法参数抛 ValueError。"""
    with pytest.raises(ValueError, match="ppm"):
        _validate_step3_params("CAMERA", {"ppm": 0})
    with pytest.raises(ValueError, match="ppm"):
        _validate_step3_params("CAMERA", {"ppm": -1})
    with pytest.raises(ValueError, match="cor_eic_th"):
        _validate_step3_params("CAMERA", {"cor_eic_th": 1.5})
    with pytest.raises(ValueError, match="cor_eic_th"):
        _validate_step3_params("CAMERA", {"cor_eic_th": -0.1})
    with pytest.raises(ValueError, match="maxcharge"):
        _validate_step3_params("CAMERA", {"maxcharge": 4})
    with pytest.raises(ValueError, match="maxcharge"):
        _validate_step3_params("CAMERA", {"maxcharge": 0})
    with pytest.raises(ValueError, match="maxiso"):
        _validate_step3_params("CAMERA", {"maxiso": 0})
    with pytest.raises(ValueError, match="filter_by_ips"):
        _validate_step3_params("CAMERA", {"filter_by_ips": 1})
    with pytest.raises(ValueError, match="mzabs"):
        _validate_step3_params("CAMERA", {"mzabs": -0.01})


def test_validate_step3_params_accepts_valid_camera_values():
    """CAMERA 合法参数与空参数不抛异常。"""
    _validate_step3_params(
        "CAMERA",
        {
            "ppm": 10.0,
            "mzabs": 0.01,
            "perfwhm": 0.6,
            "sigma": 6.0,
            "maxcharge": 2,
            "maxiso": 4,
            "cor_eic_th": 0.75,
            "max_peaks_per_pcgroup": 50,
            "filter_by_ips": True,
        },
    )
    _validate_step3_params("CAMERA", {})


def test_dispatcher_validates_params_before_execution(monkeypatch):
    """调度器在引擎解析后、执行前校验参数：ppm=0 直接抛 ValueError，无需输入目录。"""
    _guard_no_r(monkeypatch)
    with pytest.raises(ValueError, match="ppm"):
        redundant_feature_filtering_camera_impl(
            input_dir="/nonexistent", output_dir="/nonexistent", engine="python", ppm=0
        )


# ═══════════════════════════════════════════════════════════════════════════════
# 4. 电离模式归一化（run_20260916_161223 回归：polarity="POS" 曾导致 CAMERA 的
#    R 侧 findAdducts 报 "polarity mode unknown"，第 3 步失败、下游 4 步连锁跳过）
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "alias,expected",
    [
        ("positive", "positive"),
        ("Positive", "positive"),
        ("POSITIVE", "positive"),
        ("POS", "positive"),
        ("Pos", "positive"),
        ("pos", "positive"),
        ("+", "positive"),
        ("esi+", "positive"),
        ("ESI+", "positive"),
        ("正离子", "positive"),
        ("positive ", "positive"),
        ("  POS  ", "positive"),
        ("negative", "negative"),
        ("NEGATIVE", "negative"),
        ("NEG", "negative"),
        ("Neg", "negative"),
        ("neg", "negative"),
        ("-", "negative"),
        ("esi-", "negative"),
        ("负离子", "negative"),
    ],
)
def test_normalize_polarity_aliases(alias, expected):
    """常见别名（含 GNPS 风格的 POS/NEG）归一到规范值。"""
    assert _normalize_polarity(alias) == expected


@pytest.mark.parametrize("bad", ["POSS", "", "both", "pos and neg", "positive/negative", "1"])
def test_normalize_polarity_rejects_unknown_strings(bad):
    """无法归一的字符串抛 ValueError，不静默回退默认值。"""
    with pytest.raises(ValueError, match="polarity"):
        _normalize_polarity(bad)


@pytest.mark.parametrize("bad", [None, 1, 1.0, True, ["positive"], {"polarity": "positive"}])
def test_normalize_polarity_rejects_non_strings(bad):
    """非字符串（含 None）抛 ValueError——避免下游 `== "positive"` 静默走负离子分支。"""
    with pytest.raises(ValueError, match="polarity"):
        _normalize_polarity(bad)


def test_dispatcher_normalizes_polarity_before_deep_failure(monkeypatch, tmp_workspace):
    """polarity='POS' 归一化后继续执行，失败点是输入目录而非 polarity。

    旧行为下 'POS' 会一路拼进 R 脚本并触发 `polarity mode unknown`，
    把整条 artifact 链打断。
    """
    _guard_no_r(monkeypatch)
    in_dir = tmp_workspace / "empty_in"
    in_dir.mkdir()
    with pytest.raises(Exception) as exc_info:
        redundant_feature_filtering_camera_impl(
            input_dir=str(in_dir), output_dir=str(tmp_workspace / "out"),
            engine="python", polarity="POS",
        )
    assert "polarity" not in str(exc_info.value)


def test_dispatcher_rejects_illegal_polarity(monkeypatch):
    """真非法值（POSS）在引擎解析后、读输入前即被拒绝。"""
    _guard_no_r(monkeypatch)
    with pytest.raises(ValueError, match="polarity"):
        redundant_feature_filtering_camera_impl(
            input_dir="/nonexistent", output_dir="/nonexistent",
            engine="python", polarity="POSS",
        )


def test_validate_step3_params_rejects_non_canonical_polarity():
    """规则表本身也拒绝非规范值（纵深防御：绕过归一化入口直调时兜底）。"""
    _validate_step3_params("CAMERA", {"polarity": "positive"})
    _validate_step3_params("CAMERA", {"polarity": "negative"})
    with pytest.raises(ValueError, match="polarity"):
        _validate_step3_params("CAMERA", {"polarity": "POS"})
    with pytest.raises(ValueError, match="polarity"):
        _validate_step3_params("mzAnnotation", {"polarity": "POS"})


def test_r_script_never_receives_alias_token():
    """R 脚本只应出现规范值：别名不会出现在 findAdducts 的 polarity 实参里。"""
    s = _camera_r_script(
        sigma=6.0, perfwhm=0.6, maxcharge=3, maxiso=4,
        cor_eic_th=0.75, polarity=_normalize_polarity("POS"),
    )
    assert "findAdducts(an, ppm = ppm, mzabs = mzabs, polarity = 'positive')" in s
    assert "'POS'" not in s


def test_pipeline_normalizes_top_level_and_camera_kwargs(monkeypatch, tmp_workspace):
    """综合管线：顶层 polarity 与 camera_kwargs 内的 polarity 都会被归一化/拒绝。"""
    from src.tools.step3_redundant_feature_filtering import (
        redundant_feature_filtering_pipeline_impl,
    )

    _guard_no_r(monkeypatch)
    in_dir = tmp_workspace / "empty_in"
    in_dir.mkdir()
    # 合法别名：归一化后跑完（空输入下子阶段静默跳过，不因 polarity 报错）
    redundant_feature_filtering_pipeline_impl(
        input_dir=str(in_dir), output_dir=str(tmp_workspace / "pl_out"),
        polarity="POS", camera_kwargs={"polarity": "POS"},
    )

    # 真非法值：从 camera_kwargs 传入也必须上抛（该路径绕过 MCP 边界直调实现）
    with pytest.raises(ValueError, match="polarity"):
        redundant_feature_filtering_pipeline_impl(
            input_dir=str(in_dir), output_dir=str(tmp_workspace / "pl_out2"),
            polarity="positive", camera_kwargs={"polarity": "POSS"},
        )
