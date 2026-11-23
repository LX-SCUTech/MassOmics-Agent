import builtins
import importlib
import io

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
