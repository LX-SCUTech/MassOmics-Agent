"""Read a trusted, explicitly selected review list once per operation."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

SCHEMA_VERSION = "moa-source-review-v1"
DOCUMENT_SCHEMA = "moa-source-review-v2"
ALLOWED_SOURCE_TYPES = frozenset({"tool_reference", "method_general"})
_FORBIDDEN = {"application_paper", "application", "reproduction_recipe", "reproducibility_recipe", "mixed"}
_APPLICATION = re.compile(
    r"application paper|application study|patient (?:cohort|samples)|(?:specific|case-control) cohort|"
    r"paper-specific|reproduction recipe|we (?:collected|recruited) \d+|"
    r"(?:本研究|该研究|作者).{0,12}(?:采集|招募|结果|样本)|复现配方|按论文复现|论文专用参数|作者专用参数", re.I)


def contains_application_text(text: str) -> bool:
    return bool(_APPLICATION.search(text))


def content_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _source_path(value) -> str:
    if not isinstance(value, str):
        return ""
    path = value.replace("\\", "/")
    return "" if ".." in path.split("/") else path.removeprefix("./")


def review_template(source_hashes, chunks):
    """Produce an unsigned inventory. Only an external reviewer can grant admission."""
    entries = {path: {
        "source_path": path, "source_content_hash": digest, "review_status": "pending",
        "source_type": "", "original_source": "", "reviewer": "", "reviewed_at": "",
        "scope": "", "chunks": {},
    } for path, digest in source_hashes.items()}
    for chunk in chunks:
        entries[chunk.source_path]["chunks"][chunk.chunk_id] = {
            "content_hash": chunk.content_hash, "source_span": chunk.source_span,
            "source_line": chunk.source_line, "domain": chunk.domain, "source_type": chunk.source_type,
            "quarantined": chunk.quarantined,
        }
    return {"schema_version": DOCUMENT_SCHEMA, "entries": list(entries.values())}


class SourceReviews:
    def __init__(self, manifest_path=None):
        self._entries = {}
        self._documents = False
        name = os.environ.get("MOA_SOURCE_REVIEW_MANIFEST", "") if manifest_path is None else manifest_path
        if not name:
            return
        try:
            payload = json.loads(Path(name).expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return
        if not isinstance(payload, dict) or not isinstance(payload.get("entries"), list):
            return
        self._documents = payload.get("schema_version") == DOCUMENT_SCHEMA
        if not self._documents and payload.get("schema_version") != SCHEMA_VERSION:
            return
        for entry in payload["entries"]:
            if not isinstance(entry, dict):
                continue
            path = _source_path(entry.get("source_path"))
            digest = entry.get("source_content_hash" if self._documents else "content_hash")
            if not path or not isinstance(digest, str) or not re.fullmatch("[0-9a-f]{64}", digest):
                continue
            key = (path, digest)
            valid = (entry.get("review_status") == "approved"
                     and isinstance(entry.get("source_type"), str)
                     and entry["source_type"] in ALLOWED_SOURCE_TYPES
                     and all(isinstance(entry.get(k), str) and entry[k].strip()
                             for k in ("original_source", "reviewer", "reviewed_at", "scope")))
            self._entries[key] = entry if valid and key not in self._entries else None

    def match(self, metadata, text=None):
        """Match an exact reviewed passage. Only pre-verified index rows may omit text."""
        if any(str(metadata.get(k, "")).strip().lower() in _FORBIDDEN for k in ("source_type", "evidence_kind")):
            return None
        if metadata.get("contains_unclassified_citations") or (text and contains_application_text(text)):
            return None
        path = _source_path(metadata.get("source_path"))
        digest = metadata.get("content_hash")
        if text is not None:
            actual = content_fingerprint(text)
            if digest and digest != actual:
                return None
            digest = actual
        document = metadata.get("source_content_hash")
        if not isinstance(digest, str) or bool(document) != self._documents:
            return None
        if not self._documents:
            return self._entries.get((path, digest))
        if not isinstance(document, str) or not text:
            return None
        entry = self._entries.get((path, document))
        if not entry or not isinstance(entry.get("chunks"), dict):
            return None
        chunk = entry["chunks"].get(str(metadata.get("chunk_id", "")))
        if (not isinstance(chunk, dict) or chunk.get("quarantined") is not False
                or chunk.get("content_hash") != digest
                or chunk.get("source_type") != metadata.get("source_type")
                or (chunk.get("source_type") == "tool_reference" and entry["source_type"] != "tool_reference")
                or any(not chunk.get(k) or chunk[k] != metadata.get(k)
                       for k in ("source_span", "source_line", "domain"))):
            return None
        return entry


def is_reviewed_generic_source(metadata, text=None, *, manifest_path=None):
    return SourceReviews(manifest_path).match(metadata, text) is not None
