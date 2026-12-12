"""Persist and verify the exact user-confirmed route document."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from plan.route_validation import validate_route


def _write(path, document):
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def _read(path):
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("plan lock record must be an object")
    return document


def register_plan_candidate(output_dir, plan_path):
    root = Path(output_dir).resolve()
    candidate = Path(plan_path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("plan must belong to the session output directory")
    document = _read(candidate)
    errors = validate_route(document).errors
    if errors:
        raise ValueError(f"invalid route: {errors}")
    record_path = root / "analysis_plan.json"
    record = _read(record_path) if record_path.exists() else {}
    record.update(locked_plan_file=str(candidate), locked_plan_version=document.get("plan_version", 1),
                  plan_sha256=hashlib.sha256(candidate.read_bytes()).hexdigest(), confirmed=False)
    _write(record_path, record)
    return record


def confirm_plan(output_dir):
    root = Path(output_dir)
    record_path = root / "analysis_plan.json"
    record = _read(record_path)
    validate_plan_lock(root, require_confirmed=False)
    record["confirmed"] = True
    _write(record_path, record)
    return record


def revoke_plan_confirmation(output_dir):
    path = Path(output_dir) / "analysis_plan.json"
    if path.exists():
        record = _read(path)
        record["confirmed"] = False
        _write(path, record)


def validate_plan_lock(output_dir, *, require_confirmed=True):
    root = Path(output_dir).resolve()
    try:
        record = _read(root / "analysis_plan.json")
        if require_confirmed and record.get("confirmed") is not True:
            raise ValueError("plan is not confirmed")
        filename = record.get("locked_plan_file")
        if not isinstance(filename, str) or not filename:
            raise ValueError("locked plan path is missing")
        path = Path(filename)
        path = (path if path.is_absolute() else root / path).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError("locked plan file is unavailable")
        payload = path.read_bytes()
        if hashlib.sha256(payload).hexdigest() != record.get("plan_sha256"):
            raise ValueError("confirmed plan SHA-256 mismatch")
        document = json.loads(payload)
        if not isinstance(document, dict) or document.get("plan_version", 1) != record.get("locked_plan_version"):
            raise ValueError("confirmed plan version mismatch")
        errors = validate_route(document).errors
        if errors:
            raise ValueError(f"confirmed route is invalid: {errors}")
        return path, document
    except (OSError, TypeError, json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"请重新确认分析计划：{error}") from error
