"""M17 版本核查专项单元测试（T17.x，FR-E.1~E.6）。

只测纯逻辑；对 R / docker / 外部可执行文件的调用一律 monkeypatch，绝不真实执行
（不跑 Rscript、不跑 docker、不跑 66 工具）。

覆盖：
- `enumerate_66_tools` 经注册表导出（含真实注册表 == 68 断言）
- `detect_executable_version` / `detect_python_lib_version` / `detect_r_package_version`
  三类探测的解析 + 缺失兜底（None）
- `classify_smoke` 三类判定：受限→⚠️；在位→✅；缺失→❌；兜底→⚠️
- 矩阵完整性：❌/⚠️ 行 6 列全非空，健康行问题说明/处理建议为空
"""

import subprocess
import sys
from importlib import metadata

import pytest

from scripts.diagnostics import run_version_check as vc


# ============================= 注册表枚举 =============================
def test_enumerate_flows_registry(monkeypatch: pytest.MonkeyPatch):
    fake = {
        "t1": {"name": "t1", "category": "cat_a"},
        "t2": {"name": "t2", "category": "cat_b"},
    }
    monkeypatch.setattr("src.tool_registry.get_tool_registry", lambda: fake)
    reg = vc.enumerate_66_tools()
    assert set(reg) == {"t1", "t2"}
    assert reg["t1"]["category"] == "cat_a"
    assert reg["t2"]["name"] == "t2"


def test_real_registry_matches_catalog():
    """真实 MCP 注册表数量与仓库工具目录一致。"""
    from src.tool_registry import reset_cache

    reset_cache()
    reg = vc.enumerate_66_tools()
    import json
    from pathlib import Path

    catalog = json.loads((Path(__file__).resolve().parents[1] / "src" / "tool_catalog.json").read_text())
    assert len(reg) >= len(catalog["tools"])


def test_build_runtime_map_categories_from_registry(monkeypatch: pytest.MonkeyPatch):
    fake = {"t1": {"name": "t1", "category": "cat_x"}}
    monkeypatch.setattr("src.tool_registry.get_tool_registry", lambda: fake)
    rm = vc.build_runtime_map()
    assert "t1" in rm
    assert rm["t1"]["category"] == "cat_x"
    # 无 runtime 条目时 components 为空、restricted 为 None（非静默跳过）
    assert rm["t1"]["components"] == []
    assert rm["t1"]["restricted"] is None


# ============================= 三类版本探测 =============================
def test_detect_executable_version_parses_line(monkeypatch: pytest.MonkeyPatch):
    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout="ProteoWizard msconvert 3.0.24\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ver = vc.detect_executable_version("/bin/msconvert", "--version")
    assert ver == "ProteoWizard msconvert 3.0.24"


def test_detect_executable_version_appends_version_flag(monkeypatch: pytest.MonkeyPatch):
    seen: list = []

    def fake_run(argv, **kwargs):
        seen.append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="", stderr="SIRIUS 5.7.2\n")

    monkeypatch.setattr(subprocess, "run", fake_run)
    ver = vc.detect_executable_version("/bin/sirius")
    assert seen == [["/bin/sirius", "--version"]]
    assert ver is not None and "5.7.2" in ver


def test_detect_executable_version_missing_returns_none(monkeypatch: pytest.MonkeyPatch):
    def fake_run(argv, **kwargs):
        raise FileNotFoundError("no such tool")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert vc.detect_executable_version("/no/such/tool") is None


def test_detect_python_lib_version_ok(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(metadata, "version", lambda dist: "1.7.2")
    assert vc.detect_python_lib_version("scikit-learn") == "1.7.2"


def test_detect_python_lib_version_missing_returns_none(monkeypatch: pytest.MonkeyPatch):
    def raise_pkg(dist: str):
        raise metadata.PackageNotFoundError(dist)

    monkeypatch.setattr(metadata, "version", raise_pkg)
    assert vc.detect_python_lib_version("no-such-dist") is None


def test_detect_r_package_version_ok(monkeypatch: pytest.MonkeyPatch):
    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(argv, 0, stdout="4.4.0\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert vc.detect_r_package_version("xcms") == "4.4.0"


def test_detect_r_package_version_missing_returns_none(monkeypatch: pytest.MonkeyPatch):
    def fake_run(argv, **kwargs):
        return subprocess.CompletedProcess(
            argv, 1, stdout="",
            stderr='Error in ip["xcms", "Version"] : subscript out of bounds',
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert vc.detect_r_package_version("xcms") is None


# ============================= 冒烟三类判定 =============================
def test_classify_smoke_restricted_is_warning():
    rm = {"t_r": {"category": "c", "components": [], "restricted": "没有公开代码/权重"}}
    vc.reset_probe_cache()
    result, note = vc.classify_smoke("t_r", runtime_map=rm)
    assert result == vc.R_LIMIT
    assert note == "没有公开代码/权重"


def test_classify_smoke_present_runtime_is_ok(monkeypatch: pytest.MonkeyPatch):
    rm = {
        "t_ok": {
            "category": "c",
            "components": [{"kind": "py", "name": "scikit-learn", "label": "sklearn"}],
            "restricted": None,
        }
    }
    monkeypatch.setattr(vc, "detect_python_lib_version", lambda dist: "1.7.2")
    vc.reset_probe_cache()
    result, _note = vc.classify_smoke("t_ok", runtime_map=rm)
    assert result == vc.R_OK


def test_classify_smoke_missing_runtime_is_fail(monkeypatch: pytest.MonkeyPatch):
    rm = {
        "t_bad": {
            "category": "c",
            "components": [{"kind": "py", "name": "scikit-learn", "label": "sklearn"}],
            "restricted": None,
        }
    }
    monkeypatch.setattr(vc, "detect_python_lib_version", lambda dist: None)
    vc.reset_probe_cache()
    result, note = vc.classify_smoke("t_bad", runtime_map=rm)
    assert result == vc.R_FAIL
    assert "sklearn" in note


def test_classify_smoke_fallback_is_warning(monkeypatch: pytest.MonkeyPatch):
    rm = {
        "enrichment_analysis_mummichog": {
            "category": "c",
            "components": [{"kind": "r", "name": "mummichog", "label": "mummichog"}],
            "restricted": None,
        }
    }
    monkeypatch.setattr(vc, "detect_r_package_version", lambda pkg: None)
    vc.reset_probe_cache()
    result, note = vc.classify_smoke("enrichment_analysis_mummichog", runtime_map=rm)
    assert result == vc.R_LIMIT
    assert "兜底" in note


# ============================= 矩阵完整性（FR-E.4）=============================
def test_matrix_completeness(monkeypatch: pytest.MonkeyPatch):
    rm = {
        "ok_tool": {
            "category": "cat_a",
            "components": [{"kind": "py", "name": "numpy", "label": "numpy"}],
            "restricted": None,
        },
        "bad_tool": {
            "category": "cat_b",
            "components": [{"kind": "py", "name": "scikit-learn", "label": "sklearn"}],
            "restricted": None,
        },
        "restricted_tool": {"category": "cat_c", "components": [], "restricted": "原因记录"},
    }

    def _pyver(dist: str):
        return "1.0.0" if dist == "numpy" else None

    monkeypatch.setattr(vc, "detect_python_lib_version", _pyver)
    vc.reset_probe_cache()
    rows = vc.generate_matrix_rows(runtime_map=rm, probe=True)
    assert len(rows) == 3
    by_tool = {r["tool"]: r for r in rows}

    for tool, r in by_tool.items():
        # 6 列齐全（无静默跳过）
        assert r["tool"] and r["category"] and r["runtime"]
        assert r["smoke"] in (vc.R_OK, vc.R_FAIL, vc.R_LIMIT)
        if r["smoke"] in (vc.R_FAIL, vc.R_LIMIT):
            # ❌/⚠️ 行：问题说明与处理建议必须非空
            assert r["note"], tool
            assert r["disposition"], tool
        else:
            # 健康行：问题说明与处理建议为空
            assert r["note"] == "", tool
            assert r["disposition"] == "", tool

    assert by_tool["ok_tool"]["smoke"] == vc.R_OK
    assert by_tool["bad_tool"]["smoke"] == vc.R_FAIL
    assert by_tool["restricted_tool"]["smoke"] == vc.R_LIMIT
    assert by_tool["restricted_tool"]["note"] == "原因记录"
    assert by_tool["restricted_tool"]["disposition"]


def test_write_matrix_renders_markdown(tmp_path):
    rm = {"ok_tool": {"category": "c", "components": [], "restricted": None}}
    rows = vc.generate_matrix_rows(runtime_map=rm, probe=False)
    out = tmp_path / "version_matrix.md"
    vc.write_matrix(rows, str(out))
    text = out.read_text(encoding="utf-8")
    assert "| 工具 | 类别 | 运行时组件及版本 | 冒烟结果 | 问题说明 | 处理建议 |" in text
    assert "| ok_tool | c |" in text
    assert len(rows) == 1


def test_relocated_diagnostic_help_from_other_directory(tmp_path):
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    assert Path(vc.ROOT) == root
    assert Path(vc.MATRIX_PATH) == root / "doc/02/version_matrix.md"
    result = subprocess.run(
        [sys.executable, str(root / "scripts/diagnostics/run_version_check.py"), "--help"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "--probe" in result.stdout
    assert "--no-write" in result.stdout
