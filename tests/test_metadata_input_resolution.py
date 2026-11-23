"""任务 A：metadata 允许传目录（P0，验收阻塞）。

背景：用户验收命令第 2 个输入传的是目录（内含唯一 ``DY_project_metadata.csv``）。
修复前该目录被 ``agent_a.main`` 原样下传，``src/executor._assemble_parameters``
把它当 CSV 注入 ``metadata_csv``，直到第 6 步 ``step8_statistical_analysis`` 才
抛 ``FileNotFoundError``（exit 3、报告不生成）。

覆盖：
1. ``agent_a._resolve_metadata_path`` 的五种输入情形（目录含唯一 CSV / 目录含多个
   CSV / 目录无 CSV / 传文件 / 传空串）；
2. ``agent_a.main`` 把无法解析的 metadata 输入转成可读提示而不是崩栈；
3. ``src.executor._assemble_parameters`` 的 ``os.path.isfile`` 守卫：目录不会被
   注入 ``metadata_csv``，且“没传 metadata 时不注入”的既有行为不变。
"""

import pytest

import agent_a
from src.executor import _assemble_parameters

_METADATA_TOOL = "statistical_analysis_metax"


def _write_csv(directory, name):
    path = directory / name
    path.write_text("Sample,Group\nS1,QC\nS2,A\n", encoding="utf-8")
    return path


# ------------------------------------------------------- _resolve_metadata_path


def test_directory_with_single_csv_resolves_to_that_csv(tmp_path):
    """目录内恰有唯一 CSV → 解析成该 CSV（不递归）。"""
    expected = _write_csv(tmp_path, "DY_project_metadata.csv")

    assert agent_a._resolve_metadata_path(str(tmp_path)) == str(expected)


def test_directory_with_single_csv_ignores_nested_csv(tmp_path):
    """不递归：子目录里的 CSV 不算候选（避免把深层文件误当 metadata）。"""
    expected = _write_csv(tmp_path, "DY_project_metadata.csv")
    nested = tmp_path / "raw"
    nested.mkdir()
    _write_csv(nested, "other.csv")

    assert agent_a._resolve_metadata_path(str(tmp_path)) == str(expected)


def test_directory_with_multiple_csv_raises(tmp_path):
    """目录内多个 CSV → 抛可读异常，而不是随便挑一个。"""
    _write_csv(tmp_path, "a.csv")
    _write_csv(tmp_path, "b.csv")

    with pytest.raises(agent_a.MetadataPathError) as excinfo:
        agent_a._resolve_metadata_path(str(tmp_path))

    message = str(excinfo.value)
    assert "2 个 .csv" in message
    assert "a.csv" in message and "b.csv" in message


def test_directory_without_csv_raises(tmp_path):
    """目录内没有 CSV → 抛可读异常。"""
    (tmp_path / "readme.txt").write_text("no csv here\n", encoding="utf-8")

    with pytest.raises(agent_a.MetadataPathError) as excinfo:
        agent_a._resolve_metadata_path(str(tmp_path))

    assert "没有 .csv 文件" in str(excinfo.value)


def test_missing_path_raises(tmp_path):
    """路径不存在 → 抛可读异常（提前失败优于静默降级）。"""
    with pytest.raises(agent_a.MetadataPathError):
        agent_a._resolve_metadata_path(str(tmp_path / "nope.csv"))


def test_file_is_returned_unchanged(tmp_path):
    """传文件 → 原样返回（保持向后兼容）。"""
    path = _write_csv(tmp_path, "DY_project_metadata.csv")

    assert agent_a._resolve_metadata_path(str(path)) == str(path)


def test_relative_file_path_is_returned_unchanged(tmp_path, monkeypatch):
    """相对路径也原样返回，不被改写成绝对路径。"""
    _write_csv(tmp_path, "DY_project_metadata.csv")
    monkeypatch.chdir(tmp_path)

    assert agent_a._resolve_metadata_path("DY_project_metadata.csv") == "DY_project_metadata.csv"


def test_empty_string_returns_empty():
    """空串/纯空白 → 空串（未提供 metadata）。"""
    assert agent_a._resolve_metadata_path("") == ""
    assert agent_a._resolve_metadata_path("   ") == ""


# ------------------------------------------------------------- main() 集成


def test_main_reports_unresolvable_metadata_directory(monkeypatch, capsys, tmp_path):
    """main 把不可解析的 metadata 输入转成提示 + exit 2，不抛栈。"""
    _write_csv(tmp_path, "a.csv")
    _write_csv(tmp_path, "b.csv")
    answers = iter([str(tmp_path / "data"), str(tmp_path)])

    def fake_input(_prompt):
        try:
            return next(answers)
        except StopIteration:  # pragma: no cover - 走到这里说明没有提前返回
            raise AssertionError("metadata 无法解析时应立即返回，不应继续提问")

    monkeypatch.setattr("builtins.input", fake_input)

    assert agent_a.main() == 2
    captured = capsys.readouterr()
    assert "metadata CSV 无法解析" in captured.out + captured.err


# ------------------------------------------------- executor 注入守卫


def test_directory_metadata_is_not_injected(tmp_path, capsys):
    """给目录时不得把目录塞进 metadata_csv，并打印明确警告。"""
    _write_csv(tmp_path, "DY_project_metadata.csv")

    out = _assemble_parameters(_METADATA_TOOL, {}, {}, str(tmp_path))

    assert "metadata_csv" not in out
    assert "[警告]" in capsys.readouterr().out


def test_file_metadata_is_injected(tmp_path):
    """给文件时照旧注入（回归保护）。"""
    path = _write_csv(tmp_path, "DY_project_metadata.csv")

    out = _assemble_parameters(_METADATA_TOOL, {}, {}, str(path))

    assert out["metadata_csv"] == str(path)


def test_empty_metadata_path_still_injects_nothing():
    """没传 metadata 时不注入 —— 既有行为不变。"""
    out = _assemble_parameters(_METADATA_TOOL, {}, {}, "")

    assert "metadata_csv" not in out


def test_plan_supplied_metadata_wins(tmp_path):
    """方案已显式给出 metadata_csv 时不被覆盖（目录同样不覆盖）。"""
    _write_csv(tmp_path, "DY_project_metadata.csv")

    out = _assemble_parameters(_METADATA_TOOL, {"metadata_csv": "plan.csv"}, {}, str(tmp_path))

    assert out["metadata_csv"] == "plan.csv"
