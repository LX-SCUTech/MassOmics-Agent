import importlib.util
import os
import sqlite3
from pathlib import Path

import pytest

from src.runtime_paths import resolve_runtime_paths


@pytest.fixture
def relocation():
    script = Path(__file__).resolve().parents[1] / "temporary_script/organization/move_runtime.py"
    spec = importlib.util.spec_from_file_location("runtime_relocation", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def source_project(tmp_path):
    project = tmp_path / "project"
    for relative in ("inputspace", "outputspace/run", "workspace", "web_frontend/data"):
        (project / relative).mkdir(parents=True)
    (project / "inputspace/input.csv").write_text("source\n1\n")
    (project / "outputspace/run/result.csv").write_text("result\n2\n")
    (project / "outputspace/run/absolute.csv").symlink_to(project / "outputspace/run/result.csv")
    with sqlite3.connect(project / "web_frontend/data/sessions.sqlite3") as connection:
        connection.execute("CREATE TABLE sample (value TEXT)")
        connection.execute("INSERT INTO sample VALUES ('synthetic')")
    return project


def test_move_preserves_inputs_inodes_links_database_and_default_paths(relocation, source_project, tmp_path):
    destination = tmp_path / "runtime"
    before_input = relocation.snapshot(source_project / "inputspace")
    before_output = relocation.snapshot(source_project / "outputspace")
    preview = relocation.plan_move(source_project, destination)
    assert len(preview) == 3
    assert not destination.exists()
    relocation.move_runtime(source_project, destination)
    assert relocation.snapshot(source_project / "inputspace") == before_input
    assert relocation.snapshot(destination / "outputspace") == before_output
    assert not (source_project / "inputspace").is_symlink()
    for entry in preview:
        assert Path(entry["source"]).is_symlink()
        assert Path(entry["source"]).resolve() == Path(entry["destination"])
    assert (destination / "outputspace/run/absolute.csv").read_text() == "result\n2\n"
    paths = resolve_runtime_paths(source_project, environ={})
    assert paths.inputspace == source_project / "inputspace"
    assert paths.outputspace == destination / "outputspace"
    assert paths.workspace == destination / "workspace"
    assert paths.plans == destination / "outputspace"
    assert paths.database == destination / "web/sessions.sqlite3"
    with sqlite3.connect(source_project / "web_frontend/data/sessions.sqlite3") as connection:
        assert connection.execute("SELECT value FROM sample").fetchone() == ("synthetic",)
        connection.execute("INSERT INTO sample VALUES ('after move')")
    with sqlite3.connect(paths.database) as connection:
        assert connection.execute("SELECT count(*) FROM sample").fetchone() == (2,)
    with pytest.raises(FileExistsError):
        relocation.move_runtime(source_project, destination)


@pytest.mark.parametrize("suffix", ["-wal", "-shm", "-journal"])
def test_sqlite_sidecars_block_all_moves(relocation, source_project, tmp_path, suffix):
    Path(str(source_project / "web_frontend/data/sessions.sqlite3") + suffix).touch()
    destination = tmp_path / "runtime"
    with pytest.raises(ValueError, match="sidecar"):
        relocation.move_runtime(source_project, destination)
    assert not destination.exists()
    assert not (source_project / "outputspace").is_symlink()


def test_existing_destination_and_overlap_do_not_move_sources(relocation, source_project, tmp_path):
    destination = tmp_path / "runtime"
    destination.mkdir()
    with pytest.raises(FileExistsError):
        relocation.move_runtime(source_project, destination)
    with pytest.raises(ValueError, match="outside"):
        relocation.move_runtime(source_project, source_project / "nested")
    assert not (source_project / "outputspace").is_symlink()


def test_source_symlink_is_rejected(relocation, source_project, tmp_path):
    original = source_project / "workspace"
    moved = tmp_path / "old-workspace"
    original.rename(moved)
    original.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ValueError, match="source"):
        relocation.move_runtime(source_project, tmp_path / "runtime")
    assert not (source_project / "outputspace").is_symlink()


def test_link_creation_failure_restores_current_source(relocation, source_project, tmp_path, monkeypatch):
    destination = tmp_path / "runtime"
    before = relocation.snapshot(source_project / "outputspace")

    def refuse_link(*args, **kwargs):
        raise OSError("synthetic link failure")

    monkeypatch.setattr(Path, "symlink_to", refuse_link)
    with pytest.raises(OSError, match="synthetic link failure"):
        relocation.move_runtime(source_project, destination)
    assert relocation.snapshot(source_project / "outputspace") == before
    assert not os.path.lexists(destination / "outputspace")
