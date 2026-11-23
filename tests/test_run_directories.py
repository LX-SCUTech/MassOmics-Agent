"""Timestamp allocation and complete run ownership, without models or real data."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src import run_directories

STAMP = re.compile(r"\d{8}_\d{6}_\d{6}\Z")


def test_timestamp_uses_beijing_time_and_never_reuses_directory(tmp_path, monkeypatch):
    class Clock:
        @staticmethod
        def now(tz):
            return datetime(2026, 9, 21, 0, 0, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(run_directories, "datetime", Clock)
    first = run_directories.create_run_directory(tmp_path)
    (first / "keep.txt").write_text("original")
    with ThreadPoolExecutor(max_workers=8) as pool:
        others = list(pool.map(lambda _: run_directories.create_run_directory(tmp_path), range(20)))
    assert first.name == "20260921_080000_000000"
    assert len(set(others + [first])) == 21
    assert all(STAMP.fullmatch(p.name) for p in others)
    assert (first / "keep.txt").read_text() == "original"


def test_allocation_does_not_follow_existing_timestamp_symlink(tmp_path, monkeypatch):
    class Clock:
        @staticmethod
        def now(tz):
            return datetime(2026, 9, 21, 8, 0, tzinfo=tz)

    monkeypatch.setattr(run_directories, "datetime", Clock)
    outside = tmp_path / "outside"
    outside.mkdir()
    root = tmp_path / "output"
    root.mkdir()
    (root / "20260921_080000_000000").symlink_to(outside, target_is_directory=True)
    actual = run_directories.create_run_directory(root)
    assert actual.name != "20260921_080000_000000"
    assert not list(outside.iterdir())


@pytest.mark.parametrize("valid_plan", [True, False])
def test_execution_receipt_and_results_share_one_timestamp_directory(tmp_path, monkeypatch, valid_plan):
    import run_executor
    from src.executor import RunResult, StageResult

    async def execute(stages, **kwargs):
        return RunResult(results=[StageResult(stage="S1", status="success", tool_name="xcms")],
                         stage_output_dirs=[], stats={"success": 1})

    monkeypatch.setattr(run_executor, "execute_plan", execute)
    plan = tmp_path / "plan.json"
    plan.write_text(json.dumps([{"stage": "S1", "task": "Use data_preprocessing_xcms"}])
                    if valid_plan else "[]")
    root = tmp_path / "outputspace"
    result = run_executor.run_execution(plan_path=str(plan), data_path=str(tmp_path), outputspace=str(root))
    children = list(root.iterdir())
    assert len(children) == 1
    assert STAMP.fullmatch(children[0].name)
    assert Path(result["receipt_path"]).parent == children[0]
    if valid_plan:
        assert Path(result["run_dir"]) == children[0]
        assert (children[0] / "analysis_plan.json").is_file()
        assert (children[0] / "run_summary.json").is_file()
        assert result["status"] == "completed"
    else:
        assert result["status"] == "invalid_plan"


def test_web_session_names_are_timestamps_and_survive_title_change(tmp_path, monkeypatch):
    from web_frontend.backend.session_repository import SessionRepository

    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path))
    repository = SessionRepository(tmp_path / "sessions.sqlite3", tmp_path)
    repository.init_db()
    first = repository.db_create_session("arbitrary name", None, 0.0)
    second = repository.db_create_session("arbitrary name", None, 0.0)
    slug = repository.db_get_session(first)["storage_slug"]
    assert STAMP.fullmatch(slug)
    assert slug != repository.db_get_session(second)["storage_slug"]
    repository.db_rename_session(first, "changed")
    assert repository.db_get_session(first)["storage_slug"] == slug
    assert (tmp_path / "outputspace" / slug).is_dir()


def test_reserved_directory_rejects_escape_and_symlink(tmp_path):
    root = tmp_path / "output"
    reserved = run_directories.create_run_directory(root)
    assert run_directories.existing_run_directory(root, reserved) == reserved
    outside = run_directories.create_run_directory(tmp_path / "outside")
    link = root / outside.name
    link.symlink_to(outside, target_is_directory=True)
    for invalid in (outside, link, root / "arbitrary"):
        with pytest.raises(ValueError):
            run_directories.existing_run_directory(root, invalid)
