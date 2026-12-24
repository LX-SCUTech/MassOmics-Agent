"""记录已保存的图件版本、实际修改和参考来源。"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .plot_theme import diff_plot_config


def _hash_obj(obj: Any) -> str:
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def journal_path_for_output(output_root: Path, subdir: str) -> Path:
    return Path(output_root) / subdir / "visual_edit_journal.jsonl"


def append_journal_event(
    *,
    output_root: Path,
    subdir: str,
    event_type: str,
    before: dict[str, Any],
    after: dict[str, Any],
    user_instruction: str = "",
    evidence_refs: list[dict[str, Any]] | None = None,
    validation: dict[str, Any] | None = None,
    input_files: list[str],
    output_files: list[str] | None = None,
) -> Path:
    path = journal_path_for_output(output_root, subdir)
    path.parent.mkdir(parents=True, exist_ok=True)
    event = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "type": event_type,
        "instruction": (user_instruction or "")[:2000],
        "before_hash": _hash_obj(before),
        "after_hash": _hash_obj(after),
        "input_files": input_files,
        "changes": diff_plot_config(before, after),
        "evidence_refs": evidence_refs or [],
        "validation": validation or {},
        "output_files": output_files or [],
    }
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return path


def record_edit(result, **details):
    """An optional audit failure must not undo a published revision."""
    warnings = result.setdefault("visual_warnings", [])
    try:
        path = append_journal_event(**details, evidence_refs=result.get("evidence_refs") or [],
                                    validation={"warnings":list(warnings)},
                                    output_files=[result["file"]["name"]])
        result["journal"] = str(path.relative_to(details["output_root"]))
    except (ValueError, TypeError, OSError) as exc:
        warnings.append(f"图片已保存，编辑日志写入失败（{type(exc).__name__}）")
