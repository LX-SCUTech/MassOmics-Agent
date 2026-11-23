import importlib
import io
import os
from pathlib import Path

import dotenv
import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_formal_test_discovery_configuration(pytestconfig):
    assert pytestconfig.getini("testpaths") == [
        "tests",
        "agent_c/tests",
        "web_frontend/backend",
    ]
    assert pytestconfig.getoption("importmode") == "importlib"


def test_agent_c_namespaces_remain_distinct():
    standalone = importlib.import_module("agent_c.tests.test_agent_c")
    backend = importlib.import_module("web_frontend.backend.agent_c.test_agent_c")
    assert standalone is not backend
    assert Path(standalone.__file__).resolve() == ROOT / "agent_c/tests/test_agent_c.py"
    assert Path(backend.__file__).resolve() == ROOT / "web_frontend/backend/agent_c/test_agent_c.py"
    for name in ("agent_c", "web_frontend.backend.agent_c", "src"):
        module = importlib.import_module(name)
        assert Path(module.__file__).resolve() == ROOT.joinpath(*name.split("."), "__init__.py")


def test_environment_files_are_not_loaded(tmp_path):
    config = importlib.import_module("config")
    assert config._env == {}
    assert dotenv.find_dotenv() == ""
    assert dotenv.load_dotenv() is False
    assert not (ROOT / ".env").is_file()
    assert not (ROOT / ".env").exists()
    with pytest.raises(PermissionError, match="pytest must not access"):
        (tmp_path / ".env").read_text()
    with pytest.raises(PermissionError, match="pytest must not access"):
        open(tmp_path / ".env")


@pytest.mark.parametrize("mode", ["r", "rb"])
@pytest.mark.parametrize("opener", [open, io.open, Path.open])
def test_environment_open_is_blocked_before_filesystem_access(tmp_path, opener, mode):
    with pytest.raises(PermissionError, match="pytest must not access"):
        opener(tmp_path / "missing" / ".env", mode)


@pytest.mark.parametrize("opener", [open, io.open])
@pytest.mark.parametrize("path_type", [str, os.fsencode])
def test_environment_open_blocks_string_and_bytes_paths(tmp_path, opener, path_type):
    with pytest.raises(PermissionError, match="pytest must not access"):
        opener(path_type(tmp_path / "missing" / ".env"))


def test_regular_file_operations_remain_available(tmp_path):
    path = tmp_path / "example.txt"
    path.write_text("synthetic test data", encoding="utf-8")
    assert path.read_text(encoding="utf-8") == "synthetic test data"
    assert path.read_bytes() == b"synthetic test data"
    with io.open(path, "rb") as stream:
        assert stream.read() == b"synthetic test data"
    with open(path, "rb") as stream:
        with open(stream.fileno(), "rb", closefd=False) as descriptor_stream:
            assert descriptor_stream.read() == b"synthetic test data"
