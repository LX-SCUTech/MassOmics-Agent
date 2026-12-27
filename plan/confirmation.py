"""Shared checks for the reviewed session plan and its run-local snapshot."""
import hashlib
import json
import os
from copy import deepcopy
from pathlib import Path

from agent_b.plan_facts import _atomic_json
from plan.route_validation import validate_route


CONFIRMED_PLAN = "plan_confirmed.json"
PLAN_CONFIRMATION = "plan_confirmation.json"
LEGACY_PLAN_FILES = {"plan_execution.json", "plan_initial.json"}


def plan_fingerprint(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _plan_confirmation(document):
    return {"plan_version": document.get("plan_version", 1), "sha256": plan_fingerprint(document)}


def save_confirmed_document(root: Path, document: dict, *, session_plan=None) -> None:
    from agent_b.preflight import require_current_route

    require_current_route(document)
    if any(os.path.lexists(root / name) for name in (
            CONFIRMED_PLAN, PLAN_CONFIRMATION, "plan_final.json", *LEGACY_PLAN_FILES)):
        raise ValueError("运行目录已有计划，不能覆盖。续跑请使用原确认计划")
    record = _plan_confirmation(document)
    if session_plan is not None:
        record["session_plan"] = str(Path(session_plan).relative_to(root.parent))
    _atomic_json(root / CONFIRMED_PLAN, document)
    _atomic_json(root / PLAN_CONFIRMATION, record)


def validate_plan_lock(output_dir, *, require_confirmed=True):
    root = Path(output_dir).resolve()
    try:
        record = json.loads((root / "analysis_plan.json").read_text(encoding="utf-8"))
        if not isinstance(record, dict):
            raise ValueError("plan lock record must be an object")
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
        errors = validate_route(deepcopy(document)).errors
        if errors:
            raise ValueError(f"confirmed route is invalid: {errors}")
        return path, document
    except (OSError, TypeError, json.JSONDecodeError, ValueError) as error:
        raise ValueError(f"请重新确认分析计划：{error}") from error


def verify_confirmation(root, document):
    lock = root / PLAN_CONFIRMATION
    if lock.is_symlink() or not lock.is_file():
        raise ValueError("缺少计划确认记录，请重新确认")
    record = json.loads(lock.read_text(encoding="utf-8"))
    if not isinstance(record, dict):
        raise ValueError("计划确认记录格式无效")
    session_plan = record.pop("session_plan", None)
    if record != _plan_confirmation(document):
        raise ValueError("已确认计划的版本或内容指纹不一致，请重新确认")
    if session_plan is not None:
        if not isinstance(session_plan, str) or not session_plan:
            raise ValueError("网页确认计划路径无效")
        path, current = validate_plan_lock(root.parent)
        if path != root.parent / session_plan or current != document:
            raise ValueError("网页会话已更换确认计划，不能沿用原执行记录")
    return record["sha256"]


def execution_fingerprint(root, document, *, saved):
    if saved:
        return verify_confirmation(root, document)
    for step in document["steps"]:
        scope = step.get("supervised_scope") or {}
        if scope.get("group_mapping") or (scope.get("permission") or {}).get("mode") == "conditional":
            raise ValueError("分组调整需要已审阅的计划快照和确认指纹，请在 CLI 或 Web 中确认计划")
    return plan_fingerprint(document)
