"""Cleanup date boundaries and reversible moves, using synthetic records only."""

import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "outputspace" / "cleanup_old_records.py"


@pytest.fixture
def cleanup():
    spec = importlib.util.spec_from_file_location("output_cleanup", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(root, name):
    path = root / name
    path.mkdir(parents=True)
    (path / "data.bin").write_bytes(b"\x00\xffkeep original data")
    return path


def test_preview_keeps_all_files_and_does_not_create_trash(cleanup, tmp_path):
    root = tmp_path / "outputspace"
    old = record(root, "20260918_235959_999999")
    boundary = record(root, "20260919_000000_000000")
    trash = tmp_path / "trash"
    cleanup.clean(root, trash, now=datetime(2026, 9, 21, tzinfo=cleanup.BEIJING))
    assert old.is_dir() and boundary.is_dir()
    assert not trash.exists()


@pytest.mark.parametrize("now,old_name,keep_name", [
    (datetime(2026, 9, 20, 18, tzinfo=timezone.utc), "20260918_235959_999999", "20260919_000000_000000"),
    (datetime(2026, 1, 1, tzinfo=timezone.utc), "20251229_235959_999999", "20251230_000000_000000"),
    (datetime(2024, 3, 1, tzinfo=timezone.utc), "20240227_235959_999999", "20240228_000000_000000"),
])
def test_apply_moves_only_older_records_preserving_bytes(cleanup, tmp_path, now, old_name, keep_name):
    root = tmp_path / "outputspace"
    old = record(root, old_name)
    keep = record(root, keep_name)
    inode = (old / "data.bin").stat().st_ino
    invalid = record(root, "20260230_000000_000000")
    unrelated = record(root, "notes")
    outside = record(tmp_path, "external")
    link = root / "20000101_000000_000000"
    link.symlink_to(outside, target_is_directory=True)
    regular = root / "19990101_000000_000000"
    regular.write_text("file, not directory")
    trash = tmp_path / "trash"
    batch = cleanup.clean(root, trash, apply=True, now=now)
    assert not old.exists()
    assert keep.is_dir() and invalid.is_dir() and unrelated.is_dir()
    assert outside.is_dir() and link.is_symlink() and regular.is_file()
    assert (batch / old_name / "data.bin").read_bytes() == b"\x00\xffkeep original data"
    assert (batch / old_name / "data.bin").stat().st_ino == inode
    manifest = json.loads((batch / "cleanup_manifest.json").read_text())
    assert [item["status"] for item in manifest["records"]] == ["moved"]
    assert manifest["records"][0]["source"] == str(old)
    assert cleanup.clean(root, trash, apply=True, now=now) is None
    assert list(trash.iterdir()) == [batch]


def test_move_failure_is_reported_and_source_remains(cleanup, tmp_path, monkeypatch):
    old = record(tmp_path / "outputspace", "20000101_000000_000000")

    def fail(*args):
        raise OSError("simulated move failure")

    monkeypatch.setattr(cleanup.os, "rename", fail)
    with pytest.raises(OSError, match="simulated"):
        cleanup.clean(old.parent, tmp_path / "trash", apply=True,
                      now=datetime(2026, 9, 21, tzinfo=cleanup.BEIJING))
    assert old.is_dir()
    manifests = list((tmp_path / "trash").glob("*/cleanup_manifest.json"))
    assert json.loads(manifests[0].read_text())["records"][0]["status"] == "failed"


def test_cli_uses_script_location_from_another_working_directory(tmp_path):
    root = tmp_path / "outputspace"
    old = record(root, "20000101_000000_000000")
    script = root / SCRIPT.name
    script.write_bytes(SCRIPT.read_bytes())
    result = subprocess.run([sys.executable, str(script)], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert old.name in result.stdout
    assert old.is_dir()
