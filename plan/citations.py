"""Host-owned citation registration and source-free planning persistence."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import re
from pathlib import Path


def _digest(text):
    return hashlib.sha256(str(text).encode("utf-8")).hexdigest()


class CitationRegistry:
    """Register only host-supplied material; model reference strings are never admitted."""

    def __init__(self):
        self._citations = []
        self._passages = {}

    @property
    def citations(self):
        return list(self._citations)

    def _register(self, citation, text=""):
        if citation not in self._citations:
            self._citations.append(citation)
        if text:
            self._passages[str(text)] = citation
            for paragraph in re.split(r'\n\s*\n', str(text)):
                paragraph = paragraph.strip()
                if len(paragraph) >= 80:
                    self._passages[paragraph] = citation
        return citation

    def add_user_reference(self, text, *, source_path="", content_hash="", metadata=None):
        metadata = metadata or {}
        digest = content_hash or _digest(text)
        title = str(metadata.get("title") or "").strip()
        authors = metadata.get("authors") or metadata.get("author") or ""
        if isinstance(authors, (list, tuple)):
            authors = ", ".join(str(item) for item in authors)
        if title:
            parts = [str(authors).strip(), str(metadata.get("year") or "").strip(), title,
                     str(metadata.get("journal") or "").strip()]
            label = ". ".join(part for part in parts if part) + "."
        else:
            label = "User supplied reference. [unpublished material]."
        locator = str(metadata.get("doi") or metadata.get("url") or source_path or "").strip()
        return self._register(f"{label} {locator + '; ' if locator else ''}SHA-256 {digest}.", text)

    def add_reference_audit(self, rows):
        for row in rows or []:
            if isinstance(row, dict) and row.get("source_hash"):
                self.add_user_reference("", source_path=row.get("source_path", ""),
                                        content_hash=row["source_hash"], metadata=row)
        return self.citations

    def add_retrieval_result(self, result):
        from plan.retrieval import RetrievalResult
        if not isinstance(result, RetrievalResult):
            raise TypeError("citation registration requires a host RetrievalResult")
        title = result.title or Path(result.source_path).name or "Retrieved method reference"
        citation = (f"[{result.source_id}] {title}. {result.source_path}; "
                    f"chunk {result.chunk_id}; SHA-256 {result.content_hash or _digest(result.text)}.")
        return self._register(citation, result.text)

    def add_skill(self, skill_id, text):
        return self._register(f"{skill_id}. [method Skill]. SHA-256 {_digest(text)}.", text)

    def replace_passages(self, value):
        if isinstance(value, str):
            for passage, citation in sorted(self._passages.items(), key=lambda item: -len(item[0])):
                value = value.replace(passage, citation)
        return value


def _citation_list(citations):
    rows = (citations.citations if isinstance(citations, CitationRegistry) else
            [citations] if isinstance(citations, str) else list(citations or []))
    return list(dict.fromkeys(str(row) for row in rows if str(row)))


def sanitize_plan_references(payload, citations):
    """Deep-copy a plan and replace reference-bearing fields with host citations.

    Actual user input and model scientific reasoning are retained. Explicit
    reference provenance and source passages are cleaned by structure.
    """
    result = deepcopy(payload)
    allowed = _citation_list(citations)

    def clean(value, key=""):
        if isinstance(value, dict):
            value.pop("_reference_audit", None)
            if value.get("kind") in {"reference_content", "user_reference"}:
                for field in ("text", "content", "raw_text", "excerpt", "quote", "reference_text"):
                    value.pop(field, None)
                value["citation"] = "; ".join(allowed)
            if value.get("source_kind") in {"skill", "literature"}:
                value["source"] = "; ".join(allowed)
                # These fields describe evidence text, not parameter values.
                for field in ("quote", "excerpt", "source_text", "raw_text"):
                    value.pop(field, None)
            for field, child in list(value.items()):
                if field == "evidence_refs" and isinstance(child, list):
                    for row in child:
                        if isinstance(row, dict):
                            row["quote"] = ""
                if field in {"reference_content", "reference_text", "raw_reference", "source_text"}:
                    value[field] = "; ".join(allowed)
                else:
                    if isinstance(child, str) and isinstance(citations, CitationRegistry):
                        value[field] = citations.replace_passages(child)
                    else:
                        clean(child, field)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                if isinstance(child, str) and isinstance(citations, CitationRegistry):
                    value[index] = citations.replace_passages(child)
                else:
                    clean(child, key)

    clean(result)
    result["references"] = allowed
    if isinstance(result.get("report"), dict):
        result["report"]["references"] = list(allowed)
    return result


def sanitize_audit_messages(messages, citations=()):
    """Keep role/goal fields while replacing explicit source payloads with citations."""
    allowed = _citation_list(citations)
    reference_keys = {"references", "reference_content", "reference_text", "raw_reference",
                      "skill_text", "skill_context", "source_text"}
    source_containers = {"retrieval_results", "action_results", "results", "sources", "visualization_skills"}

    def clean(value, source=False):
        if isinstance(value, dict):
            result = {}
            for key, child in value.items():
                if key in {"_reference_audit", "reference_processing"}:
                    continue
                if key == "visualization_skills" and isinstance(child, dict):
                    result[key] = {name: "; ".join(allowed) for name in child}
                    continue
                if key in reference_keys or (source and key in {"text", "content", "raw_text", "quote", "excerpt"}):
                    result[key] = "; ".join(allowed)
                else:
                    result[key] = clean(child, source or key in source_containers)
            return result
        if isinstance(value, list):
            return [clean(child, source) for child in value]
        return citations.replace_passages(value) if isinstance(citations, CitationRegistry) else value

    result = []
    for message in messages:
        row = deepcopy(message)
        body = row.get("content")
        if isinstance(body, str):
            try:
                parsed = json.loads(body)
            except (TypeError, ValueError):
                row["content"] = clean(body)
            else:
                row["content"] = json.dumps(clean(parsed), ensure_ascii=False)
        else:
            row["content"] = clean(body)
        result.append(row)
    return result
