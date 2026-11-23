"""Isolate environment-file discovery before pytest imports application modules."""

import builtins
import io
import os
from pathlib import Path

import dotenv
import pytest


def pytest_configure(config):
    isolation = pytest.MonkeyPatch()
    config.add_cleanup(isolation.undo)

    for method_name in ("exists", "is_file"):
        original = getattr(Path, method_name)

        def without_env(path, *args, _original=original, **kwargs):
            return False if path.name == ".env" else _original(path, *args, **kwargs)

        isolation.setattr(Path, method_name, without_env)

    for module in (builtins, io, Path):
        original_open = module.open

        def open_without_env(file, *args, _original=original_open, **kwargs):
            if not isinstance(file, int) and os.path.basename(os.fsdecode(file)) == ".env":
                raise PermissionError("pytest must not access .env files; use monkeypatch.setenv")
            return _original(file, *args, **kwargs)

        isolation.setattr(module, "open", open_without_env)

    isolation.setattr(dotenv, "find_dotenv", lambda *args, **kwargs: "")
    isolation.setattr(dotenv, "load_dotenv", lambda *args, **kwargs: False)
    isolation.setattr(dotenv.main, "find_dotenv", lambda *args, **kwargs: "")
    isolation.setattr(dotenv.main, "load_dotenv", lambda *args, **kwargs: False)
