import pytest
import importlib
import sys

from src.runtime_paths import resolve_runtime_paths


def test_default_paths_do_not_create_runtime_directories(tmp_path):
    paths = resolve_runtime_paths(tmp_path, environ={})
    assert paths.inputspace == tmp_path / "inputspace"
    assert paths.outputspace == tmp_path / "outputspace"
    assert paths.workspace == tmp_path / "workspace"
    assert paths.database == tmp_path / "runtime/web/sessions.sqlite3"
    assert not list(tmp_path.iterdir())


def test_runtime_root_and_individual_paths_are_project_relative(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path.parent)
    paths = resolve_runtime_paths(tmp_path, environ={
        "MOA_RUNTIME_ROOT": "isolated", "MOA_INPUTSPACE": "custom-input",
        "MOA_WEB_DB_PATH": "db/custom.sqlite3", "MOA_PLANS_DIR": "plans",
    })
    assert paths.inputspace == tmp_path / "custom-input"
    assert paths.outputspace == tmp_path / "isolated/outputspace"
    assert paths.workspace == tmp_path / "isolated/workspace"
    assert paths.database == tmp_path / "db/custom.sqlite3"
    assert paths.plans == tmp_path / "plans"


def test_legacy_database_preserved_only_without_explicit_override(tmp_path):
    legacy = tmp_path / "web_frontend/data/sessions.sqlite3"
    legacy.parent.mkdir(parents=True)
    legacy.touch()
    paths = resolve_runtime_paths(tmp_path, environ={})
    assert paths.database == legacy
    assert paths.legacy_database
    explicit = resolve_runtime_paths(tmp_path, environ={"MOA_RUNTIME_ROOT": "new"})
    assert explicit.database == tmp_path / "new/web/sessions.sqlite3"
    assert not explicit.legacy_database


def test_cli_and_web_use_the_same_configured_roots(tmp_path, monkeypatch):
    from web_frontend.backend import session_storage

    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "run"))
    monkeypatch.setenv("MOA_INPUTSPACE", str(tmp_path / "input"))
    paths = resolve_runtime_paths(tmp_path)
    assert session_storage.inputspace_root(tmp_path) == paths.inputspace
    assert session_storage.outputspace_root(tmp_path) == paths.outputspace
    assert session_storage.session_upload_dir(tmp_path, "demo") == paths.inputspace / "demo"


@pytest.mark.parametrize("slug", ["../escape", "/absolute", "a/b", "a\\b", ".", ".."])
def test_session_slug_cannot_escape_runtime_root(tmp_path, slug):
    from web_frontend.backend.session_storage import session_upload_dir, session_work_dir

    for resolver in (session_upload_dir, session_work_dir):
        with pytest.raises(ValueError):
            resolver(tmp_path, slug)


def test_legacy_session_is_located_without_moving_files(tmp_path):
    from web_frontend.backend.session_storage import session_work_dir

    legacy = tmp_path / "workspace/sessions/demo"
    legacy.mkdir(parents=True)
    (legacy / "synthetic.txt").write_text("synthetic")
    assert session_work_dir(tmp_path, "demo") == legacy
    assert not (tmp_path / "outputspace").exists()


def test_legacy_session_id_remains_visible_without_rewriting_slug(tmp_path):
    from web_frontend.backend.session_storage import existing_storage_slug, session_upload_dir

    legacy = tmp_path / "workspace/uploads/old-id"
    legacy.mkdir(parents=True)
    slug = existing_storage_slug(tmp_path, "old-id", "display-title-id")
    assert slug == "old-id"
    assert session_upload_dir(tmp_path, slug) == legacy
    assert not (tmp_path / "inputspace").exists()


def test_compatibility_web_config_uses_shared_paths_without_mkdir(tmp_path, monkeypatch):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    monkeypatch.delitem(sys.modules, "web_frontend.config", raising=False)
    module = importlib.import_module("web_frontend.config")
    assert module.INPUTSPACE_ROOT == tmp_path / "runtime/inputspace"
    assert module.OUTPUTSPACE_ROOT == tmp_path / "runtime/outputspace"
    assert module.DATABASE_PATH == tmp_path / "runtime/web/sessions.sqlite3"
    assert not list(tmp_path.iterdir())
