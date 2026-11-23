import importlib
import sqlite3
import sys
from pathlib import Path

import pytest


def test_web_import_chain_has_valid_future_imports():
    backend = Path(__file__).resolve().parents[1] / "web_frontend/backend"
    for name in (
        "plot_edit_service", "raw_converter", "mixomics_runner", "pipeline_utils",
        "image_merge_service", "session_file_resolver", "plan_utils", "tool_args_normalizer",
        "xcms_preprocess_runner", "session_metadata", "generic_plot_edit", "tool_registry",
    ):
        source = backend / f"{name}.py"
        compile(source.read_text(), str(source), "exec")


@pytest.fixture
def webapp(tmp_path, monkeypatch):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path))
    monkeypatch.setenv("MOA_WEB_RAG_WARMUP", "0")
    monkeypatch.delitem(sys.modules, "web_frontend.backend.webapp", raising=False)
    module = importlib.import_module("web_frontend.backend.webapp")
    yield module
    monkeypatch.delitem(sys.modules, "web_frontend.backend.webapp", raising=False)


def test_web_import_does_not_open_database(tmp_path, monkeypatch):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path))
    monkeypatch.delitem(sys.modules, "web_frontend.backend.webapp", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("Web import must not connect to SQLite")

    monkeypatch.setattr(sqlite3, "connect", forbidden)
    importlib.import_module("web_frontend.backend.webapp")
    monkeypatch.delitem(sys.modules, "web_frontend.backend.webapp", raising=False)
    assert not (tmp_path / "web/sessions.sqlite3").exists()


def test_session_crud_keeps_storage_slug_and_files(webapp, tmp_path):
    from fastapi.testclient import TestClient

    with TestClient(webapp.app) as client:
        session_id = webapp.db_create_session("Initial", None, 0.0)
        original = webapp.db_get_session(session_id)
        slug = original["storage_slug"]
        output = tmp_path / "outputspace" / slug
        marker = output / "synthetic.txt"
        marker.write_text("keep")
        webapp.db_append_message(session_id, "user", "synthetic message")
        response = client.put(f"/api/sessions/{session_id}", json={"title": "Renamed"})
        assert response.status_code == 200
        assert response.json()["storage_slug"] == slug
        assert webapp.resolve_storage_slug(session_id) == slug
        assert webapp.db_get_session(session_id)["title"] == "Renamed"
        assert webapp.db_get_messages(session_id)[0]["content"] == "synthetic message"
        assert marker.read_text() == "keep"
    assert (tmp_path / "web/sessions.sqlite3").is_file()


def test_opening_legacy_session_does_not_move_files(webapp, tmp_path):
    webapp.init_db()
    session_id = webapp.db_create_session("Legacy", None, 0.0)
    slug = webapp.db_get_session(session_id)["storage_slug"]
    legacy = tmp_path / "workspace/uploads" / session_id
    legacy.mkdir(parents=True)
    marker = legacy / "synthetic.csv"
    marker.write_text("value\n1")
    assert webapp.resolve_storage_slug(session_id) == slug
    assert marker.is_file()
