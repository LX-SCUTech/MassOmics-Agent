import sqlite3

import pytest

from src.runtime_migration import copy_runtime, main, plan_runtime_copy
from src.runtime_paths import resolve_runtime_paths


def test_preview_is_read_only_and_apply_copies_database_and_data(tmp_path):
    project = tmp_path / "project"
    source = resolve_runtime_paths(project, environ={})
    source.inputspace.mkdir(parents=True)
    (source.inputspace / "synthetic.csv").write_text("x\n1")
    source.database.parent.mkdir(parents=True)
    with sqlite3.connect(source.database) as connection:
        connection.execute("CREATE TABLE sample (value TEXT)")
        connection.execute("INSERT INTO sample VALUES ('synthetic')")
    destination = tmp_path / "external"
    assert len(plan_runtime_copy(source, destination)) == 2
    assert not destination.exists()
    copy_runtime(source, destination)
    assert (source.inputspace / "synthetic.csv").read_text() == "x\n1"
    assert (destination / "inputspace/synthetic.csv").read_text() == "x\n1"
    with sqlite3.connect(destination / "web/sessions.sqlite3") as connection:
        assert connection.execute("SELECT value FROM sample").fetchone() == ("synthetic",)
    with pytest.raises(FileExistsError):
        copy_runtime(source, destination)


def test_cli_defaults_to_preview(tmp_path, capsys):
    project = tmp_path / "project"
    (project / "outputspace").mkdir(parents=True)
    destination = tmp_path / "separate"
    assert main(["--project-root", str(project), "--destination", str(destination)]) == 0
    assert '"applied": false' in capsys.readouterr().out
    assert not destination.exists()


def test_copy_preflights_symlinks_and_conflicts_before_writing(tmp_path):
    source = resolve_runtime_paths(tmp_path / "project", environ={})
    source.inputspace.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.write_text("keep")
    (source.inputspace / "link").symlink_to(outside)
    destination = tmp_path / "external"
    with pytest.raises(ValueError, match="symlinks"):
        copy_runtime(source, destination)
    assert not destination.exists()
    with pytest.raises(ValueError, match="overlap"):
        plan_runtime_copy(source, source.inputspace / "nested")
