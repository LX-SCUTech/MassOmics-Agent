"""Content-bound admission for generic knowledge.

The operator selects a reviewed source manifest explicitly with
``MOA_SOURCE_REVIEW_MANIFEST``.  Corpus/frontmatter labels are classifications,
not approval.  Missing, corrupt or incomplete review records fail closed.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "moa-source-review-v1"
ALLOWED_SOURCE_TYPES = frozenset({"tool_reference", "method_general"})


def content_fingerprint(text: str) -> str:
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


def _source_path(value: Any) -> str:
    # Normalize separators only; basename/extension/path hints cannot grant
    # admission and traversal cannot accidentally match another entry.
    path = str(value or "").strip().replace("\\", "/")
    if not path or ".." in path.split("/"):
        return ""
    return path.removeprefix("./")


def reviewed_source(metadata: dict[str, Any], text: str | None = None, *,
                    manifest_path: str | Path | None = None) -> dict[str, Any] | None:
    """Return the trusted review bound to this exact source and content.

    ``text`` is required at every ingestion/public retrieval boundary.  Internal
    compatibility checks may use a hash already recomputed during index load.
    Approval embedded in metadata/frontmatter is deliberately ignored.
    """
    forbidden = {"application_paper", "application", "reproduction_recipe", "reproducibility_recipe", "mixed"}
    labels = {str(metadata.get(key, "")).strip().lower() for key in ("source_type", "evidence_kind")}
    if labels & forbidden or metadata.get("contains_unclassified_citations"):
        return None
    if text is not None and re.search(
            r"application paper|application study|patient cohort|we (?:collected|recruited) \d+|"
            r"(?:本研究|该研究|作者).{0,12}(?:采集|招募|结果|样本)|复现配方|论文专用参数", text, re.I):
        return None
    manifest_value = (os.environ.get("MOA_SOURCE_REVIEW_MANIFEST", "")
                      if manifest_path is None else str(manifest_path)).strip()
    if not manifest_value:
        return None
    source_path = _source_path(metadata.get("source_path"))
    fingerprint = content_fingerprint(text) if text is not None else str(metadata.get("content_hash") or "")
    if not source_path or len(fingerprint) != 64:
        return None
    declared_hash = str(metadata.get("content_hash") or "")
    if text is not None and declared_hash and declared_hash != fingerprint:
        return None
    try:
        payload = json.loads(Path(manifest_value).expanduser().read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("schema_version") != SCHEMA_VERSION:
        return None
    entries = payload.get("entries")
    if not isinstance(entries, list):
        return None
    matching = [entry for entry in entries if isinstance(entry, dict)
                and _source_path(entry.get("source_path")) == source_path
                and entry.get("content_hash") == fingerprint]
    # Conflicting/duplicate records are not a trustworthy approval.
    if len(matching) != 1:
        return None
    entry = matching[0]
    if (entry.get("review_status") != "approved"
            or entry.get("source_type") not in ALLOWED_SOURCE_TYPES
            or not all(isinstance(entry.get(field), str) and entry[field].strip()
                       for field in ("original_source", "reviewer", "reviewed_at", "scope"))):
        return None
    return dict(entry)


def is_reviewed_generic_source(metadata: dict[str, Any], text: str | None = None, *,
                               manifest_path: str | Path | None = None) -> bool:
    return reviewed_source(metadata, text, manifest_path=manifest_path) is not None
