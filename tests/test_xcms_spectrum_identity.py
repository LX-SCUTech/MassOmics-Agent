"""XCMS MS2 稳定身份绑定回归测试（后端子集重排 / 重复 / 缺失身份）。

验证点：
  - 生成的 XCMS R 脚本使用 ``resolve_ms2_spectra`` 按稳定谱图身份
    （``featureNames``）绑定子集结果，而不再沿用请求位置的索引；
  - 后端返回的子集顺序被打乱时，每个特征的碎片、电荷、极性仍来自正确的
    来源谱图（用真实 Rscript 执行生产脚本里的同一段绑定代码）；
  - 重复或缺失的稳定身份在写 MGF 前以带上下文的错误拒绝。

真实的 XCMS 管线不在这里运行；R 脚本生成路径通过 monkeypatch 拦截。
R 绑定逻辑本身在 Rscript 可用时以最小 harness 执行。
"""

import json
import subprocess
import types

import pytest

from src.tools.XCMS import _MS2_IDENTITY_R_HELPERS, data_preprocessing_xcms_impl


def _rscript_or_none():
    """Return an executable Rscript path, or None when R is unavailable."""
    try:
        from src.tools._shared import _find_rscript

        return _find_rscript()
    except Exception:
        return None


# 请求身份顺序 = 特征顺序；后端返回顺序被刻意打乱（模拟 xcms/MSnbase 子集
# 按自身 acquisition 顺序返回），用来证明解析按身份而非按位置绑定。
_HARNESS = r"""
out_dir <- {out_dir}

{helpers}

requested <- c("run1.10", "run1.11", "run1.12")
returned  <- c("run1.12", "run1.10", "run1.11")

truth <- list(
    "run1.10" = list(mz = c(101, 102), int = c(11, 12), charge = 2L,
                     polarity = 1L, premz = 500.1, rt = 60.5),
    "run1.11" = list(mz = c(201), int = c(21), charge = 1L,
                     polarity = 1L, premz = 600.2, rt = 120.5),
    "run1.12" = list(mz = c(301, 302), int = c(31, 32), charge = 1L,
                     polarity = 0L, premz = 700.3, rt = 180.5)
)

returned_mz <- lapply(returned, function(nm) truth[[nm]]$mz)
returned_int <- lapply(returned, function(nm) truth[[nm]]$int)
returned_charge <- vapply(returned, function(nm) truth[[nm]]$charge, integer(1))
returned_polarity <- vapply(returned, function(nm) truth[[nm]]$polarity, integer(1))
returned_premz <- vapply(returned, function(nm) truth[[nm]]$premz, numeric(1))
returned_rt <- vapply(returned, function(nm) truth[[nm]]$rt, numeric(1))

resolved <- resolve_ms2_spectra(
    requested_names = requested,
    returned_names = returned,
    returned_mz = returned_mz,
    returned_intensity = returned_int,
    returned_charge = returned_charge,
    returned_polarity = returned_polarity,
    returned_precursor_mz = returned_premz,
    returned_rt = returned_rt
)

rows <- character(0)
for (nm in requested) {
    s <- resolved[[nm]]
    rows <- c(rows, sprintf(
        "%s,%s,%s,%d,%d,%.4f,%.4f",
        nm, s$spectrum_id, paste(s$mz, collapse = ";"),
        s$charge, s$polarity, s$precursor_mz, s$rt))
}
writeLines(rows, file.path(out_dir, "reordered.csv"))

# 重复身份 -> 必须报错（消息含 duplicate）。
dup <- tryCatch({
    resolve_ms2_spectra(
        requested_names = c("a", "b"), returned_names = c("a", "b", "b"),
        returned_mz = list(1, 2, 3), returned_intensity = list(1, 2, 3),
        returned_charge = c(1L, 1L, 1L), returned_polarity = c(1L, 1L, 1L),
        returned_precursor_mz = c(1, 2, 3), returned_rt = c(1, 2, 3))
    "NO_ERROR"
}, error = function(e) conditionMessage(e))
writeLines(dup, file.path(out_dir, "duplicate.txt"))

# 缺失身份 -> 必须报错（消息指出缺失的稳定身份名）。
miss <- tryCatch({
    resolve_ms2_spectra(
        requested_names = c("a", "z"), returned_names = c("a", "b"),
        returned_mz = list(1, 2), returned_intensity = list(1, 2),
        returned_charge = c(1L, 1L), returned_polarity = c(1L, 1L),
        returned_precursor_mz = c(1, 2), returned_rt = c(1, 2))
    "NO_ERROR"
}, error = function(e) conditionMessage(e))
writeLines(miss, file.path(out_dir, "missing.txt"))

# 前置/RT 不匹配 -> 必须报错（在写 MGF 前拦截错误谱图）。
mismatch <- tryCatch({
    assert_ms2_identity(
        feature_id = "F1", spectrum_id = "run1.10",
        actual_precursor_mz = 999.9, actual_rt = 60.5,
        expected_precursor_mz = 500.1, expected_rt = 60.5,
        precursor_tolerance = 0.01, rt_tolerance = 5)
    "NO_ERROR"
}, error = function(e) conditionMessage(e))
writeLines(mismatch, file.path(out_dir, "mismatch.txt"))
"""


def _render_harness(tmp_path) -> str:
    # 用 replace 而非 format：R harness 里大量花括号是代码，不是占位符。
    return (
        _HARNESS.replace("{out_dir}", json.dumps(str(tmp_path)))
        .replace("{helpers}", _MS2_IDENTITY_R_HELPERS)
    )


def _read_rows(path):
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        parts = line.split(",")
        rows[parts[0]] = parts[1:]
    return rows


def _capture_generated_script(monkeypatch, tmp_path) -> str:
    captured = {}

    class _FakeRun:
        def __call__(self, argv, **kwargs):
            with open(argv[1], encoding="utf-8") as f:
                captured["script"] = f.read()
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    # Rendering-only mock R publishes a handoff fixture; the real R identity
    # harness tests below remain unchanged and prove the spectrum binding.
    output = tmp_path / "out"
    (output / "_provenance").mkdir(parents=True, exist_ok=True)
    (output / "feature_table.csv").write_text("feature_id,mz,rt_med,S1,S2\nF1,100,10,1000,1100\n")
    (output / "_provenance" / "feature_measurement_state.csv").write_text(
        "feature_id,S1,S2\nF1,detected,detected\n")
    data_preprocessing_xcms_impl(
        input_dir=str(tmp_path / "in"),
        output_dir=str(tmp_path / "out"),
        extract_ms2=True,
    )
    assert "script" in captured, "subprocess.run 未被调用（未捕获到 R 脚本）"
    return captured["script"]


def test_generated_script_binds_by_stable_identity_not_position(monkeypatch, tmp_path):
    """生产脚本必须通过 featureNames 绑定子集结果，且不再按请求位置索引。"""
    script = _capture_generated_script(monkeypatch, tmp_path)
    assert "bind_ms2_spectrum_positions <- function" in script
    assert "resolve_ms2_spectra(" in script
    assert "assert_ms2_identity(" in script
    assert "requested_names = matched_source_names" in script
    assert "returned_names = featureNames(selected_spectra)" in script
    assert "featureNames(xdata)[scan_idx]" in script
    assert "scan_to_position" not in script
    assert "spectrum_id = selected_scan_names" in script
    assert "MS2 identity mismatch for feature" in script
    assert "MS2 backend returned duplicate spectrum identities" in script


def test_reordered_backend_keeps_fragments_with_source_identity(tmp_path):
    """真实 R 边界：子集顺序打乱时碎片/电荷/极性仍跟随正确的稳定身份。"""
    rscript = _rscript_or_none()
    if not rscript:
        pytest.skip("Rscript 不可用，无法执行 R 身份绑定边界")

    harness = tmp_path / "ms2_identity_harness.R"
    harness.write_text(_render_harness(tmp_path), encoding="utf-8")
    result = subprocess.run([rscript, str(harness)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr + result.stdout

    rows = _read_rows(tmp_path / "reordered.csv")
    # 每行: spectrum_id, frag m/z, charge, polarity, precursor, rt
    assert rows["run1.10"] == ["run1.10", "101;102", "2", "1", "500.1000", "60.5000"]
    assert rows["run1.11"] == ["run1.11", "201", "1", "1", "600.2000", "120.5000"]
    assert rows["run1.12"] == ["run1.12", "301;302", "1", "0", "700.3000", "180.5000"]

    duplicate = (tmp_path / "duplicate.txt").read_text(encoding="utf-8")
    assert "NO_ERROR" not in duplicate
    assert "duplicate" in duplicate

    missing = (tmp_path / "missing.txt").read_text(encoding="utf-8")
    assert "NO_ERROR" not in missing
    assert "z" in missing

    mismatch = (tmp_path / "mismatch.txt").read_text(encoding="utf-8")
    assert "NO_ERROR" not in mismatch
    assert "MS2 identity mismatch" in mismatch
