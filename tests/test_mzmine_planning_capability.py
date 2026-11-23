# tests/test_mzmine_planning_capability.py
# 规划期 MZmine 条件能力回归（离线，不启动 Java/不建输出）。
#
# 覆盖设计 §4.2：
#   - legacy-only 默认值兼容、非默认值被共享检查拒绝；
#   - 原工具私有入口委托同一规则，且在无输出/无 Java 时即可拒绝；
#   - capability_contract("data_preprocessing_mzmine") 展示 official/legacy 算法差异、
#     MGF 条件、official 实际参数名/语义/单位，不复制另一套数值默认、不捏造参数；
#   - mzmine_capability_facts 提供 effective_workflow / inactive_parameters / issues。
import inspect

import pytest

from src import tool_capabilities
from src.tools import MZmine


def _official_defaults() -> dict:
    """显式传入全部 legacy 参数的默认值（等价于注册签名默认）。"""
    return dict(tool_capabilities.MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS)


# ---------- 共享 inactive 判定：默认兼容、非默认拒绝 ----------
def test_shared_check_accepts_defaults_and_rejects_nondefaults():
    defaults = _official_defaults()
    assert tool_capabilities.inactive_legacy_parameters("official", defaults) == []
    changed = {**defaults, "min_height": 5000.0, "wavelet_window_pct": 25.0}
    assert tool_capabilities.inactive_legacy_parameters("official", changed) == [
        "min_height", "wavelet_window_pct"]


def test_shared_check_is_inert_for_legacy_workflow():
    changed = {"min_height": 5000.0, "rt_tolerance": 0.9}
    assert tool_capabilities.inactive_legacy_parameters("legacy", changed) == []
    assert tool_capabilities.inactive_legacy_parameters("moa_legacy", changed) == []


def test_shared_check_ignores_unknown_workflow_but_normalizer_rejects_it():
    # 原工具入口的宽松行为保留：未知 selector 本身由入口校验报错，inactive 判定返回空。
    assert tool_capabilities.inactive_legacy_parameters("bogus", {"min_height": 1.0}) == []
    with pytest.raises(ValueError, match="workflow"):
        tool_capabilities.mzmine_normalize_workflow("bogus")


def test_shared_legacy_defaults_match_tool_signature_defaults():
    """共享默认表必须与 MZmine 注册签名保持一致，避免判据漂移。"""
    signature = inspect.signature(MZmine.data_preprocessing_mzmine_impl)
    for name, default in tool_capabilities.MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS.items():
        assert signature.parameters[name].default == default
    assert (tool_capabilities.MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS["mz_tolerance"]
            == MZmine.GRIDMASS_MZ_TOLERANCE)


# ---------- 原工具私有入口委托同一规则 ----------
def test_tool_private_entry_delegates_to_shared_check():
    values = {"min_height": 5000.0, "mz_tolerance": 0.1, "ignore_times": None}
    assert (MZmine._inactive_legacy_parameters("official", values)
            == tool_capabilities.inactive_legacy_parameters("official", values)
            == ["min_height"])
    assert MZmine._LEGACY_ONLY_PARAMETER_DEFAULTS is (
        tool_capabilities.MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS)


def test_tool_rejects_nondefault_legacy_before_any_output_or_java(tmp_path):
    out = tmp_path / "out"
    # 输入目录不存在、无法解析 MZmine 二进制；仍必须在 pre-execution 报错且不建输出。
    with pytest.raises(ValueError, match="wavelet_window_pct"):
        MZmine.data_preprocessing_mzmine_impl(
            str(tmp_path / "missing"), str(out), workflow="official",
            wavelet_window_pct=25.0)
    assert not out.exists()


def test_tool_accepts_default_legacy_values_without_raising(tmp_path, monkeypatch):
    in_dir = tmp_path / "in"
    in_dir.mkdir()
    (in_dir / "sample1.mzML").write_bytes(b"fake")
    out = tmp_path / "out"
    captured = {}

    def _fake_run(_binary, batch_file, *_args, **_kwargs):
        captured["xml"] = batch_file
        return []

    monkeypatch.setattr(MZmine, "_resolve_mzmine_binary", lambda _p: "mzmine")
    monkeypatch.setattr(MZmine, "_detect_mzmine_version", lambda *_a: "4")
    monkeypatch.setattr(MZmine, "_effective_threads", lambda *_a: 1)
    monkeypatch.setattr(MZmine, "_run_mzmine_batch", _fake_run)

    MZmine.data_preprocessing_mzmine_impl(
        str(in_dir), str(out), workflow="official", mass_detector="centroid",
        **_official_defaults())
    assert (out / "DataPreprocessingOfficial_batch.mzbatch").is_file()


# ---------- 共享能力事实（Planner 读取入口） ----------
def test_facts_expose_effective_workflow_inactive_parameters_and_issues():
    facts = tool_capabilities.mzmine_capability_facts({
        "workflow": "official", "min_height": 5000.0, "mz_tolerance": 0.1,
        "export_ms2": True, "gapfill_mz_tol": 0.005,
    })
    assert facts["workflow"] == "official"
    assert facts["effective_workflow"] == "official"
    assert "ADAP" in facts["effective_branch"]["peak_detection"]
    assert facts["inactive_parameters"] == ["min_height"]
    assert facts["active_parameters"] == [
        "export_ms2", "gapfill_mz_tol", "mz_tolerance"]
    assert facts["mgf_export"] is True
    issues = {issue["parameter"]: issue for issue in facts["issues"]}
    assert issues["workflow"]["status"] == "unsupported_capability"
    assert issues["workflow"]["inactive_parameters"] == ["min_height"]


def test_facts_legacy_branch_and_mgf_condition():
    facts = tool_capabilities.mzmine_capability_facts({"workflow": "legacy", "export_ms2": True})
    assert "GridMass" in facts["effective_branch"]["peak_detection"]
    assert facts["mgf_export"] is False
    issues = {issue["parameter"]: issue for issue in facts["issues"]}
    assert "export_ms2" in issues
    # official + export_ms2 才是 MGF 可用组合
    official = tool_capabilities.mzmine_capability_facts({"workflow": "official", "export_ms2": True})
    assert official["mgf_export"] is True
    assert official["issues"] == []


def test_facts_unknown_workflow_is_reported_without_raising():
    facts = tool_capabilities.mzmine_capability_facts({"workflow": "bogus", "min_height": 1.0})
    assert facts["workflow"] is None
    assert facts["effective_workflow"] is None
    assert facts["inactive_parameters"] == []
    assert [issue["parameter"] for issue in facts["issues"]] == ["workflow"]


# ---------- 契约内容：分支、MGF 条件、official 参数名/语义/单位 ----------
def test_contract_documents_branches_and_mgf_condition():
    contract = tool_capabilities.capability_contract("data_preprocessing_mzmine")
    assert set(contract["workflows"]) == {"legacy", "official"}
    assert "GridMass" in contract["workflows"]["legacy"]["peak_detection"]
    assert "ADAP" in contract["workflows"]["official"]["peak_detection"]
    assert "MinimumSearch" in contract["workflows"]["official"]["peak_detection"]
    assert contract["mgf_export"]["requires"] == "workflow='official' and export_ms2=True"
    assert contract["mgf_export"]["format"] == "mgf"
    assert set(contract["legacy_only_parameters"]) == set(
        tool_capabilities.MZMINE_LEGACY_ONLY_PARAMETER_DEFAULTS)


def test_contract_official_parameters_carry_meaning_and_unit():
    contract = tool_capabilities.capability_contract("data_preprocessing_mzmine")
    parameters = contract["official_parameters"]
    for name in ("min_absolute_height", "peak_duration_min", "peak_duration_max",
                 "rt_start", "rt_end", "group_mz_tol", "gapfill_mz_tol",
                 "ms2_pairing_mz_tol", "export_ms2"):
        assert name in parameters
        entry = parameters[name]
        assert entry["meaning"]
        assert "unit" in entry
    assert parameters["peak_duration_min"]["unit"] == "minutes"
    assert parameters["group_mz_tol"]["unit"] == "Da"
    assert parameters["mz_tolerance_scan_to_scan_ppm"]["unit"] == "ppm"


def test_contract_official_parameter_names_exist_in_public_signature():
    """不得捏造参数：official 契约名必须是真实公开签名的子集。"""
    signature = inspect.signature(MZmine.data_preprocessing_mzmine_impl)
    parameters = tool_capabilities.capability_contract(
        "data_preprocessing_mzmine")["official_parameters"]
    unknown = sorted(set(parameters) - set(signature.parameters))
    assert unknown == []
    # 前分析确认公开签名没有 gapfill m/z ppm 参数
    assert "gapfill_mz_ppm_tol" not in parameters


def test_contract_does_not_restate_numeric_defaults():
    contract = tool_capabilities.capability_contract("data_preprocessing_mzmine")
    for entry in contract["official_parameters"].values():
        assert set(entry) == {"meaning", "unit"}


def test_contract_ignores_legacy_only_parameters_under_legacy_note():
    notes = tool_capabilities.capability_contract("data_preprocessing_mzmine")["notes"]
    assert any("legacy-only" in note or "legacy_only" in note
               for note in notes) or any("legacy" in note for note in notes)
    assert any("min_absolute_height" in note for note in notes)


def test_capability_contract_copy_is_isolated():
    first = tool_capabilities.capability_contract("data_preprocessing_mzmine")
    first["official_parameters"]["group_mz_tol"]["meaning"] = "tampered"
    second = tool_capabilities.capability_contract("data_preprocessing_mzmine")
    assert second["official_parameters"]["group_mz_tol"]["meaning"] != "tampered"
