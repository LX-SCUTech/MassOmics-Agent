import builtins
import importlib
import io
import sys
from pathlib import Path

import pytest


def test_registry_import_preserves_print(capsys):
    original = builtins.print
    importlib.import_module("src.mcp_server.server")
    assert builtins.print is original
    print("cli output")
    assert capsys.readouterr().out == "cli output\n"


@pytest.mark.parametrize("raises", [False, True])
def test_stdio_redirects_and_restores_print(monkeypatch, capsys, raises):
    from src.mcp_server import server

    original = builtins.print
    explicit_stream = io.StringIO()

    def run(*, transport):
        assert transport == "stdio"
        print("tool log")
        print("explicit", file=explicit_stream)
        if raises:
            raise RuntimeError("server failed")

    monkeypatch.setattr(server.mcp, "run", run)
    if raises:
        with pytest.raises(RuntimeError, match="server failed"):
            server._run_stdio_server()
    else:
        server._run_stdio_server()
    assert builtins.print is original
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == "tool log\n"
    assert explicit_stream.getvalue() == "explicit\n"


def test_stdio_launch_uses_current_environment_and_existing_bootstrap(monkeypatch):
    from src.platform_utils import mcp_stdio_parameters

    monkeypatch.setattr('shutil.which', lambda name: '/different/environment/bin/python')
    params = mcp_stdio_parameters('verification', debug=True)
    assert params['command'] == sys.executable
    assert Path(params['args'][0]).is_file()
    assert params['args'][1:] == ['--label', 'verification', '--verbose']


def test_mcp_tool_environment_is_allowlisted(monkeypatch):
    from src.platform_utils import TOOL_ENV_ALLOWLIST, mcp_stdio_parameters

    monkeypatch.setenv('PATH', '/tools/bin')
    monkeypatch.setenv('R_B_SCRIPT', '/tools/run.R')
    monkeypatch.setenv('MOA_TEST_UNRELATED_SECRET', 'must-not-cross-process-boundary')

    env = mcp_stdio_parameters()['env']

    assert env['PATH'] == '/tools/bin'
    assert env['R_B_SCRIPT'] == '/tools/run.R'
    assert 'MOA_TEST_UNRELATED_SECRET' not in env
    assert set(env).issubset(set(TOOL_ENV_ALLOWLIST) | {
        'PYTHONUNBUFFERED', 'PYTHONIOENCODING'
    })


def test_bootstrap_import_logs_stay_off_protocol_stdout(monkeypatch, capsys):
    from src import mcp_stdio_bootstrap
    from types import SimpleNamespace

    calls = []

    def import_server(name):
        assert name == 'src.mcp_server.server'
        print('dependency import log')
        return SimpleNamespace(_run_stdio_server=lambda: calls.append(sys.stdout))

    monkeypatch.setattr(mcp_stdio_bootstrap.importlib, 'import_module', import_server)
    original = sys.stdout
    assert mcp_stdio_bootstrap.main(['--label', 'verification', '--verbose']) == 0
    assert calls == [original]
    captured = capsys.readouterr()
    assert captured.out == ''
    assert 'dependency import log' in captured.err


def test_stdio_redirects_low_level_stdout_to_stderr(monkeypatch, capfd):
    import os
    from src.mcp_server import server

    monkeypatch.setattr(server.mcp, "run", lambda *, transport: os.write(1, b"native log\n"))
    server._run_stdio_server()

    captured = capfd.readouterr()
    assert captured.out == ""
    assert captured.err == "native log\n"
