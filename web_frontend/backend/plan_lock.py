"""Persist and verify the exact user-confirmed route document."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

from plan.confirmation import validate_plan_lock
from plan.route_validation import validate_route


class ReviewedPlanError(ValueError):
    """A plan preview or confirmation no longer matches its saved plan."""


def _write(path, document):
    with TemporaryDirectory(dir=path.parent, prefix=".plan-") as staging:
        temporary = Path(staging) / path.name
        temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)


def _read(path):
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("plan lock record must be an object")
    return document


def register_plan_candidate(output_dir, plan_path, *, markdown=None, revision_source_run_dir=None, revision_source_attempt_id=None):
    root = Path(output_dir).resolve()
    candidate = Path(plan_path).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError("plan must belong to the session output directory")
    content = candidate.read_bytes()
    document = json.loads(content)
    if not isinstance(document, dict):
        raise ValueError("plan candidate must be an object")
    errors = validate_route(document).errors
    if errors:
        raise ValueError(f"invalid route: {errors}")
    boundaries = (document.get("method_trace") or {}).get("input_provenance", [])
    facts = [item["text"] for item in boundaries
             if item.get("kind") == "data_fact" and item.get("text")]
    record = {
        "objective": document.get("goal", ""),
        "data_understanding": "\n".join(facts),
        "user_figure_intent": document.get("user_figure_intent", []),
        "figure_hints": document.get("figure_hints", []),
        "plan_version": document.get("plan_version", 1),
        "locked_plan_file": str(candidate),
        "locked_plan_version": document.get("plan_version", 1),
        "plan_sha256": hashlib.sha256(content).hexdigest(),
        "confirmed": False,
    }
    if revision_source_run_dir:
        record["revision_source_run_dir"] = str(revision_source_run_dir)
    if revision_source_attempt_id:
        record["revision_source_attempt_id"] = str(revision_source_attempt_id)
    index = root / "analysis_plan.json"
    if markdown is None:
        _write(index, record)
        return record

    preview = root / "analysis_plan.md"
    with TemporaryDirectory(dir=root, prefix=".preview-") as staging:
        pending = Path(staging) / preview.name
        pending.write_text(markdown + "\n请审阅本计划，确认后再执行分析。\n", encoding="utf-8")
        previous = Path(staging) / "previous.md"
        if preview.exists():
            previous.write_bytes(preview.read_bytes())
        os.replace(pending, preview)
        try:
            _write(index, record)
        except Exception:
            if previous.exists():
                os.replace(previous, preview)
            else:
                os.replace(preview, pending)
            raise
    return record


def session_revision(record):
    # Old grouped previews stored the session revision in plan_version.
    if "session_revision" in record:
        return record["session_revision"]
    if record.get("metadata_signature"):
        return record.get("plan_version")
    return None


def _identity(record, session):
    from web_frontend.backend.request_models import PlanReview

    revision = session["plan_version"]
    if session_revision(record) != revision:
        raise ReviewedPlanError("计划已变更，请查看最新计划后重新确认")
    return PlanReview(
        session_id=session["id"], storage_slug=session["storage_slug"], revision=revision,
        plan_version=record["locked_plan_version"], sha256=record["plan_sha256"],
        candidate=Path(record["locked_plan_file"]).name,
    )


def review_for_display(output_dir, session):
    """Return the actual reviewed text and identity together, never a pointer to the last reply."""
    from plan.schema import PlanDocument

    root = Path(output_dir)
    index = root / "analysis_plan.json"
    record = _read(index)
    path, document = validate_plan_lock(root, require_confirmed=False)
    if record != _read(index) or path.name != Path(record["locked_plan_file"]).name:
        raise ReviewedPlanError("计划正在更新，请刷新后查看")
    identity = _identity(record, session)
    from web_frontend.backend.agent_runner import _plan_preview_for_chat

    markdown = PlanDocument.model_validate(document).to_markdown()
    return {"identity": identity.model_dump(), "markdown": markdown, "chat_text": _plan_preview_for_chat(markdown)}


def finish_plan_preview(output_dir, revision, input_signature):
    path = Path(output_dir) / "analysis_plan.json"
    record = _read(path)
    if session_revision(record) != revision or record.get("metadata_signature") != input_signature:
        record["confirmed"] = False
    record["session_revision"] = revision
    record["plan_version"] = record["locked_plan_version"]
    if input_signature:
        record["metadata_signature"] = input_signature
    else:
        record.pop("metadata_signature", None)
    _write(path, record)


def check_review(output_dir, session, expected):
    if not session or not output_dir or not expected or not (
            session.get("workflow_status") in {"AWAITING_APPROVAL", "COMPLETED", "PARTIAL"}
            or (session.get("workflow_status") == "FAILED" and session.get("plan_locked_at"))):
        raise ReviewedPlanError("请先查看当前会话的最新计划，再由您确认执行")
    try:
        record = _read(Path(output_dir) / "analysis_plan.json")
        validate_plan_lock(output_dir, require_confirmed=False)
        if record != _read(Path(output_dir) / "analysis_plan.json"):
            raise ReviewedPlanError("计划正在更新，请刷新后查看")
        actual = _identity(record, session)
        if actual != expected:
            raise ReviewedPlanError("计划已变更，请查看最新计划后重新确认")
        return record
    except (KeyError, OSError, TypeError, ValueError) as exc:
        raise ReviewedPlanError("计划已变化或无法核对，请查看最新计划后重新确认") from exc


def confirm_plan(output_dir, *, session, expected):
    root = Path(output_dir)
    record_path = root / "analysis_plan.json"
    record = check_review(root, session, expected)
    if record != _read(record_path):
        raise ReviewedPlanError("计划正在更新，请查看最新计划后重新确认")
    record["confirmed"] = True
    _write(record_path, record)
    return record


def revoke_plan_confirmation(output_dir):
    path = Path(output_dir) / "analysis_plan.json"
    if path.exists():
        record = _read(path)
        record["confirmed"] = False
        _write(path, record)
