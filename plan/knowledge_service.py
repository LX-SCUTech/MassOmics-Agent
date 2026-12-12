"""Run-scoped, durable knowledge index and append-only evidence ledger."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any


INDEX_FILE = "knowledge_index.json"
LEDGER_FILE = "evidence_ledger.jsonl"
SKILL_KINDS = {"workflow_reference", "tool_documentation"}


def _skill_metadata(text: str) -> dict[str, Any]:
    """Read simple top-level/frontmatter metadata without adding a YAML dependency."""
    import re

    front = re.match(r"^\ufeff?---\s*\n(.*?)\n---", text, re.S)
    values: dict[str, Any] = {}
    if not front:
        return values
    current = ""
    for line in front.group(1).splitlines():
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*?)\s*$", line)
        if match:
            current, value = match.group(1).lower(), match.group(2).strip().strip("'\"")
            if value:
                values[current] = value
            continue
        item = re.match(r"^\s+-\s*(.*?)\s*$", line)
        if item and current in {"tools", "tool_names", "applicable_tools"}:
            values.setdefault(current, []).append(item.group(1).strip().strip("'\"`"))
    return values


def build_skill_index(roots: list[str | Path], references: str = "") -> dict[str, Any]:
    rows, manuals = [], {}
    for root_value in roots:
        root = Path(root_value).expanduser()
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("SKILL.md")):
            try:
                body = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                continue
            metadata = _skill_metadata(body)
            name = str(metadata.get("name") or path.parent.name)
            declared = str(metadata.get("kind") or metadata.get("category") or "").strip().lower()
            # Existing software-params entries are literature cases, not vendor manuals.
            kind = declared if declared in SKILL_KINDS else "workflow_reference"
            tools = metadata.get("tools") or metadata.get("tool_names") or metadata.get("applicable_tools") or []
            if isinstance(tools, str):
                tools = [part.strip() for part in tools.split(",") if part.strip()]
            digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
            row = {"name": name, "kind": kind, "path": str(path.resolve()), "sha256": digest,
                   "tools": sorted(set(map(str, tools)))}
            rows.append(row)
            if kind == "tool_documentation":
                for tool in row["tools"]:
                    manuals.setdefault(tool, []).append(name)
    reference_sources = []
    import re
    for raw in re.findall(r'(/[^\s,;，；]+)', references or ''):
        source = Path(raw.rstrip('.。),）')).expanduser()
        if source.suffix.lower() not in {'.md', '.markdown', '.txt'}:
            continue
        try:
            body = source.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        sections = []
        for line in body.splitlines():
            if line.startswith('#'):
                title = line.lstrip('#').strip()
                if title and title not in sections:
                    sections.append(title)
        reference_sources.append({"path": str(source.resolve()), "sha256": hashlib.sha256(body.encode()).hexdigest(),
                                  "sections": sections})
    return {"version": 1, "skills": rows, "tool_manuals": manuals,
            "user_reference_sources": reference_sources}


def prepare_run_knowledge(run_dir: str | Path, roots: list[str | Path], references: str = "") -> dict[str, Any]:
    root = Path(run_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / INDEX_FILE
    (root / LEDGER_FILE).touch(exist_ok=True)
    if path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("version") == 1 and existing.get("user_reference_sources") is not None:
                return existing
        except (OSError, ValueError, AttributeError):
            pass
    index = build_skill_index(roots, references)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return index


def load_skill_for_tool(run_dir: str | Path, tool_name: str) -> list[dict[str, Any]]:
    """Return only explicitly classified manuals mapped to the exact tool name."""
    path = Path(run_dir) / INDEX_FILE
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    by_name = {row.get("name"): row for row in index.get("skills", [])
               if row.get("kind") == "tool_documentation"}
    result = []
    for name in index.get("tool_manuals", {}).get(tool_name, []):
        row = by_name.get(name)
        if not row:
            continue
        try:
            body = Path(row["path"]).read_text(encoding="utf-8")
        except (OSError, KeyError, UnicodeError):
            continue
        if hashlib.sha256(body.encode("utf-8")).hexdigest() != row.get("sha256"):
            continue
        result.append({**row, "text": body})
        append_skill_evidence(run_dir, row, body, purpose="tool_documentation")
    return result


def append_skill_evidence(run_dir: str | Path, row: dict[str, Any], body: str, *, purpose: str) -> None:
    """Record the exact indexed Skill text that an agent actually read."""
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    name = str(row.get("name") or "")
    if not name:
        return
    append_evidence(run_dir, {
        "chunk_id": f"skill:{digest}:full",
        "source_id": name,
        "source_path": row.get("path"),
        "source_content_hash": digest,
        "source_span": "full document",
        "content_hash": digest,
        "text": body,
        "purpose": purpose,
    })


def append_evidence(run_dir: str | Path, record: dict[str, Any]) -> None:
    """Append one verified evidence record; duplicate IDs must be byte-equivalent."""
    root = Path(run_dir)
    root.mkdir(parents=True, exist_ok=True)
    ledger = root / LEDGER_FILE
    chunk_id = str(record.get("chunk_id") or "")
    if not chunk_id:
        raise ValueError("evidence record requires chunk_id")
    encoded = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    try:
        import fcntl
    except ImportError:
        fcntl = None
    with ledger.open("a+", encoding="utf-8") as handle:
        if fcntl is not None:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        else:
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        try:
            handle.seek(0)
            for line in handle:
                if not line.strip():
                    continue
                previous = json.loads(line)
                if previous.get("chunk_id") == chunk_id:
                    old_result = previous.get('result') or previous
                    new_result = record.get('result') or record
                    old_hash = old_result.get('content_hash')
                    new_hash = new_result.get('content_hash')
                    if old_hash and new_hash and old_hash == new_hash:
                        return
                    old = json.dumps(previous, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                    if old != encoded:
                        raise ValueError(f"conflicting evidence identity: {chunk_id}")
                    return
            handle.seek(0, os.SEEK_END)
            handle.write(encoded + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        finally:
            if fcntl is not None:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            else:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)


def read_evidence(run_dir: str | Path) -> list[dict[str, Any]]:
    path = Path(run_dir) / LEDGER_FILE
    if not path.is_file():
        return []
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            row = json.loads(line)
            rows[row["chunk_id"]] = row
    return list(rows.values())


def append_reference_passages(run_dir: str | Path, context: str, audit_rows: list[dict[str, Any]]) -> None:
    """Persist the exact user-reference slices selected for a planning prompt."""
    import re

    sources = {Path(str(row.get('source_path') or '')).name: row for row in audit_rows
               if isinstance(row, dict) and row.get('source_path')}
    pattern = re.compile(r'\[来源 ([^:\]]+):([^\]]+)\]\n\n(.*?)(?=\n\n\[来源 |\Z)', re.S)
    for source_name, locator, passage in pattern.findall(context or ''):
        audit = sources.get(source_name)
        if not audit:
            continue
        passage = passage.rstrip()
        block_id = locator.split()[0]
        digest = hashlib.sha256(passage.encode('utf-8')).hexdigest()
        append_evidence(run_dir, {
            'chunk_id': f"user-reference:{audit.get('source_hash', '')}:{block_id}",
            'source_id': source_name,
            'source_path': audit.get('source_path'),
            'source_content_hash': audit.get('source_hash'),
            'source_span': locator,
            'content_hash': digest,
            'text': passage,
            'purpose': 'workflow_reference',
        })
