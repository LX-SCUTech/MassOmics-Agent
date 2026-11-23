"""Web 入口单元测试：隔离依赖，不导入 webapp 或启动服务。"""

import builtins
import importlib
import runpy
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest


ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINTS = ["run_web", "scripts/compat/run_web_port8001", "scripts/compat/run_web_simple"]


@pytest.fixture
def dependencies(monkeypatch):
    uvicorn = ModuleType("uvicorn")
    uvicorn.run = Mock()
    platform = ModuleType("src.platform_utils")
    platform.check_agent_runtime = Mock()
    monkeypatch.setitem(sys.modules, "uvicorn", uvicorn)
    monkeypatch.setitem(sys.modules, "fastapi", ModuleType("fastapi"))
    monkeypatch.setitem(sys.modules, "src.platform_utils", platform)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    imports = []
    original_import = builtins.__import__
    original_import_module = importlib.import_module

    def record_import(name):
        assert not name.startswith("web_frontend"), "入口不得导入 webapp"
        imports.append(name)

    def guarded_import(name, *args, **kwargs):
        record_import(name)
        return original_import(name, *args, **kwargs)

    def guarded_import_module(name, *args, **kwargs):
        record_import(name)
        return original_import_module(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    monkeypatch.setattr(importlib, "import_module", guarded_import_module)
    return SimpleNamespace(uvicorn=uvicorn, platform=platform, imports=imports)


def execute_entrypoint(monkeypatch, entrypoint, arguments):
    monkeypatch.setattr(sys, "argv", [f"{entrypoint}.py", *arguments])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(ROOT / f"{entrypoint}.py"), run_name="__main__")
    return exit_info.value.code


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_import_has_no_startup_side_effects(entrypoint, dependencies, capsys):
    runpy.run_path(str(ROOT / f"{entrypoint}.py"))

    dependencies.uvicorn.run.assert_not_called()
    assert not {"uvicorn", "fastapi", "src.platform_utils"}.intersection(dependencies.imports)
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("entrypoint, port", zip(ENTRYPOINTS, [8888, 8001, 8000]))
def test_default_address(monkeypatch, entrypoint, port, dependencies):
    assert execute_entrypoint(monkeypatch, entrypoint, []) == 0
    dependencies.uvicorn.run.assert_called_once_with(
        "web_frontend.backend.webapp:app", host="0.0.0.0", port=port, reload=False, log_level="info"
    )
    if entrypoint == "scripts/compat/run_web_simple":
        assert {"src.platform_utils", "fastapi", "uvicorn"}.issubset(dependencies.imports)
        dependencies.platform.check_agent_runtime.assert_not_called()
    else:
        assert not {"src.platform_utils", "fastapi"}.intersection(dependencies.imports)


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("port", [1, 8123, 65535])
def test_address_override(monkeypatch, entrypoint, port, dependencies):
    assert execute_entrypoint(monkeypatch, entrypoint, ["--host", "127.0.0.1", "--port", str(port)]) == 0
    dependencies.uvicorn.run.assert_called_once_with(
        "web_frontend.backend.webapp:app", host="127.0.0.1", port=port, reload=False, log_level="info"
    )


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("arguments", [["--port", "0"], ["--port", "65536"], ["--port", "-1"],
                                       ["--port", "abc"], ["--port"], ["--unknown"]])
def test_invalid_arguments_exit_before_startup(monkeypatch, entrypoint, arguments, dependencies, capsys):
    assert execute_entrypoint(monkeypatch, entrypoint, arguments) == 2
    dependencies.uvicorn.run.assert_not_called()
    assert not {"uvicorn", "fastapi", "src.platform_utils"}.intersection(dependencies.imports)
    assert "error:" in capsys.readouterr().err


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_check_only(monkeypatch, entrypoint, dependencies, capsys):
    assert execute_entrypoint(monkeypatch, entrypoint, ["--check"]) == 0
    dependencies.uvicorn.run.assert_not_called()
    assert {"src.platform_utils", "fastapi", "uvicorn"}.issubset(dependencies.imports)
    assert "webapp.py" in capsys.readouterr().out
    dependencies.platform.check_agent_runtime.assert_not_called()


@pytest.mark.parametrize("entrypoint, arguments", [(entrypoint, ["--check"]) for entrypoint in ENTRYPOINTS]
                         + [("scripts/compat/run_web_simple", [])])
@pytest.mark.parametrize("missing", ["src.platform_utils", "fastapi", "uvicorn"])
def test_preflight_dependency_failure(monkeypatch, entrypoint, arguments, missing, dependencies, capsys):
    monkeypatch.setitem(sys.modules, missing, None)
    assert execute_entrypoint(monkeypatch, entrypoint, arguments) == 1
    dependencies.uvicorn.run.assert_not_called()
    assert missing in capsys.readouterr().out


@pytest.mark.parametrize("entrypoint, arguments", [(entrypoint, ["--check"]) for entrypoint in ENTRYPOINTS]
                         + [("scripts/compat/run_web_simple", [])])
def test_missing_webapp_fails_preflight(monkeypatch, entrypoint, arguments, dependencies, capsys):
    original_exists = Path.exists
    webapp_path = ROOT / "web_frontend" / "backend" / "webapp.py"
    monkeypatch.setattr(Path, "exists", lambda path: False if path == webapp_path else original_exists(path))
    assert execute_entrypoint(monkeypatch, entrypoint, arguments) == 1
    dependencies.uvicorn.run.assert_not_called()
    assert "webapp.py 不存在" in capsys.readouterr().out


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_startup_error_is_nonzero(monkeypatch, entrypoint, dependencies, capsys):
    dependencies.uvicorn.run.side_effect = RuntimeError("address unavailable")
    assert execute_entrypoint(monkeypatch, entrypoint, []) == 1
    assert "address unavailable" in capsys.readouterr().out


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
def test_keyboard_interrupt_is_clean_exit(monkeypatch, entrypoint, dependencies, capsys):
    dependencies.uvicorn.run.side_effect = KeyboardInterrupt()
    assert execute_entrypoint(monkeypatch, entrypoint, []) == 0
    assert "服务已停止" in capsys.readouterr().out


def test_main_accepts_argv_and_default_port(dependencies):
    entrypoint = importlib.import_module("run_web")
    assert entrypoint.main([], default_port=8124) == 0
    assert dependencies.uvicorn.run.call_args.kwargs["port"] == 8124
    dependencies.uvicorn.run.reset_mock()
    assert entrypoint.main(["--port", "8125"], default_port=8124) == 0
    assert dependencies.uvicorn.run.call_args.kwargs["port"] == 8125


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS[1:])
def test_relocated_wrapper_help_from_other_directory(entrypoint, tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / f"{entrypoint}.py"), "--help"],
        cwd=tmp_path, capture_output=True, text=True, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "--port" in result.stdout
    assert "--host" in result.stdout
