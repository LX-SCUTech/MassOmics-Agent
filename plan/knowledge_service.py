"""Run-scoped, durable knowledge index and append-only evidence ledger."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

import yaml


INDEX_FILE = "knowledge_index.json"
LEDGER_FILE = "evidence_ledger.jsonl"
CONTEXT_FILE = "knowledge_policy.json"
SKILL_KINDS = {"workflow_reference", "tool_documentation"}


def skill_roots() -> list[Path]:
    override = os.environ.get("MOA_SKILLS_DIR", "").strip()
    return [Path(override).expanduser() if override else Path(__file__).resolve().parents[1] / "skills"]


def _skill_metadata(text: str) -> dict[str, Any]:
    front = re.match(r"^\ufeff?---[^\S\n]*\n(.*?)\n---[^\S\n]*(?:\n|$)", text, re.S)
    if not front:
        return {}
    values = yaml.safe_load(front.group(1))
    if values is None:
        return {}
    if not isinstance(values, dict):
        raise ValueError("Skill frontmatter must contain a mapping")
    return values


@dataclass(frozen=True)
class ReferenceInput:
    """Web notes are plain text. Only server-resolved session documents are readable."""
    notes: str
    files: tuple[Path, ...] = ()

    def __str__(self):
        return "\n".join(part for part in (self.notes, *map(str, self.files)) if part)


def reference_input(references: str | ReferenceInput) -> ReferenceInput:
    """Keep Web notes literal. Split CLI file arguments from optional notes."""
    if isinstance(references, ReferenceInput):
        return references
    text = (references or "").strip()
    extensions = {".md", ".markdown", ".txt", ".pdf", ".png", ".jpg", ".jpeg"}
    if text.startswith("/") and "\n" not in text:
        path = Path(text)
        try:
            if path.suffix.lower() in extensions and path.is_file():
                return ReferenceInput("", (path,))
        except (OSError, ValueError):
            pass
    paths, notes, start = {}, [], 0
    pattern = r""""(/[^"\n]+)"|'(/[^'\n]+)'|(?<![\w:/])(/[^\s,;，；"']+)"""
    for match in re.finditer(pattern, text):
        double, single, raw = match.groups()
        path = Path(double or single or raw.rstrip(".。),）"))
        try:
            if path.is_dir():
                main = next((path / f"main{suffix}" for suffix in (".md", ".markdown", ".txt", ".pdf")
                             if (path / f"main{suffix}").is_file()), None)
                candidates = [main] if main is not None else [
                    item for item in path.iterdir() if item.is_file()
                    and item.suffix.lower() in extensions
                ]
                if len(candidates) != 1:
                    continue
                path = candidates[0]
            if path.suffix.lower() in extensions:
                paths.setdefault(path.resolve(), path)
                notes.append(text[start:match.start()])
                start = match.end()
        except (OSError, RuntimeError, ValueError):
            continue
    if not paths:
        return ReferenceInput(text)
    notes.append(text[start:])
    return ReferenceInput("".join(notes).strip(" \t\n,;，；"), tuple(paths.values()))


def reference_paths(references: str | ReferenceInput) -> list[Path]:
    return list(dict.fromkeys(reference_input(references).files))


def read_reference(path: Path, expected_hash: str | None = None) -> tuple[str, str]:
    """Use the same bytes for the content check and the text handed to A or C."""
    raw = path.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    if path.suffix.lower() == ".pdf":
        if expected_hash is not None and digest != expected_hash:
            raise ValueError("Reference changed since indexing")
        try:
            import pymupdf
        except ImportError as exc:
            raise ValueError("PDF 文献解析依赖 PyMuPDF 不可用") from exc
        try:
            with pymupdf.open(stream=raw, filetype="pdf") as document:
                pages = []
                tessdata = Path(os.environ.get("TESSDATA_PREFIX") or Path.home() / ".local/share/moa/tessdata")
                languages = "+".join(lang for lang in ("eng", "chi_sim") if (tessdata / f"{lang}.traineddata").is_file())
                ocr_started = time.monotonic()
                ocr_count = 0
                for number, page in enumerate(document, 1):
                    page_text = page.get_text("text").strip()
                    marker = f"[PDF 第 {number} 页]"
                    remaining = 120 - (time.monotonic() - ocr_started)
                    if not page_text and languages and ocr_count < 8 and remaining > 0:
                        ocr_count += 1
                        try:
                            dpi = min(180, int(2400 * 72 / max(page.rect.width, page.rect.height, 1)))
                            if dpi < 1:
                                raise ValueError("Oversize OCR page")
                            layer = page.get_textpage_ocr(full=True, dpi=dpi, language=languages, tessdata=str(tessdata))
                            page_text = page.get_text("text", textpage=layer).strip()
                            marker += f" [OCR {languages}，需核对原图]"
                        except (OSError, RuntimeError, ValueError, TypeError) as exc:
                            logging.getLogger(__name__).warning("PDF OCR page %s: %s", number, type(exc).__name__)
                    if page_text:
                        pages.append(f"{marker}\n{page_text}")
                    else:
                        logging.getLogger(__name__).warning("PDF 第 %s 页无可读文字，跳过该页", number)
                text = "\n\n".join(pages).strip()
        except Exception as exc:
            raise ValueError("PDF 文献无法解析") from exc
        if not text:
            raise ValueError("PDF 没有可提取的文本")
    else:
        text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    if expected_hash is not None and digest != expected_hash:
        # Earlier text indexes normalized line endings before hashing.
        if hashlib.sha256(text.encode()).hexdigest() != expected_hash:
            raise ValueError("Reference changed since indexing")
    return text, digest


def _matched_windows(lines: list[str], query: str, *, width: int = 2, limit: int = 4) -> list[tuple[int, int]]:
    terms = [term.casefold() for term in re.findall(r"[\w-]{2,}", query, re.UNICODE)]
    terms.extend(query[i:i + 2].casefold() for i in range(len(query) - 1)
                 if re.fullmatch(r"[\u3400-\u9fff]{2}", query[i:i + 2]))
    terms = list(dict.fromkeys(terms))
    if not terms:
        return []
    scored = []
    for index, line in enumerate(lines):
        lowered = line.casefold()
        score = sum(term in lowered for term in terms)
        if score:
            scored.append((score, index))
    selected: list[tuple[int, int]] = []
    for _, index in sorted(scored, key=lambda item: (-item[0], item[1])):
        start, end = max(0, index - width), min(len(lines), index + width + 1)
        if any(start <= old_end and end >= old_start for old_start, old_end in selected):
            continue
        selected.append((start, end))
        if len(selected) >= limit:
            break
    return sorted(selected)


def query_run_knowledge(run_dir: str | Path, query: str, *, max_chars: int = 6000) -> dict[str, Any]:
    """Return relevant, source-bound excerpts from this run's user papers and workflow Skills."""
    root = Path(run_dir)
    if not query.strip():
        return {"status": "needs_query", "matches": [], "message": "请说明要查找的方法、工具或科学问题。"}
    index = read_skill_index(root)
    matches: list[dict[str, Any]] = []
    used = 0
    for source in index.get("user_reference_sources", []):
        try:
            if source.get("media_type") == "image":
                continue
            path = Path(source["path"])
            body, digest = read_reference(path, source["sha256"])
        except (OSError, KeyError, ValueError, RuntimeError):
            continue
        lines = body.splitlines()
        for start, end in _matched_windows(lines, query):
            excerpt = "\n".join(lines[start:end])
            if used + len(excerpt) > max_chars:
                break
            # Paragraph IDs belong to A. Query windows have their own namespace.
            block_id = f"q{start + 1}-{end}"
            append_reference_passages(root, path, digest, [{
                "block_id": block_id, "line_start": start + 1, "line_end": end, "text": excerpt,
            }], purpose="user_reference_query")
            location = next((line for line in reversed(lines[:start + 1]) if line.startswith("[PDF 第 ")), "")
            matches.append({"page_marker": location, "source_id": path.name, "source_path": str(path),
                            "source_content_hash": digest, "source_type": "user_reference",
                            "source_span": f"{block_id} lines:{start + 1}-{end}",
                            "content_hash": hashlib.sha256(excerpt.encode("utf-8")).hexdigest(),
                            "text": excerpt})
            used += len(excerpt)

    for row in skill_rows(index, "workflow_reference").values():
        try:
            body = read_indexed_skill(row)
        except (OSError, ValueError):
            continue
        lines = body.splitlines()
        for start, end in _matched_windows(lines, query):
            excerpt = "\n".join(lines[start:end])
            if used + len(excerpt) > max_chars:
                break
            digest = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()
            source_hash = row["sha256"]
            result = {"source_id": row["name"], "source_path": row["path"],
                      "source_content_hash": source_hash, "source_type": "workflow_reference",
                      "source_span": f"lines:{start + 1}-{end}", "content_hash": digest,
                      "text": excerpt}
            matches.append(result)
            append_evidence(root, {"chunk_id": f"skill-query:{source_hash}:{start + 1}:{end}",
                                   **result, "purpose": "workflow_skill_query"})
            used += len(excerpt)

    return {"status": "ok" if matches else "not_found", "matches": matches,
            "query": query, "message": f"找到 {len(matches)} 段可核验资料。" if matches else "本次登记资料中没有匹配段落。"}


def query_workflow_skill(run_dir: str | Path, name: str, query: str, *, max_chars: int = 6000) -> dict[str, Any]:
    """Read only matching passages from one indexed workflow Skill."""
    index = read_skill_index(run_dir)
    row = skill_rows(index, "workflow_reference").get(name)
    if row is None:
        return {"status": "missing", "matches": [], "message": "没有找到该流程参考技能。"}
    try:
        body = read_indexed_skill(row)
    except (OSError, ValueError) as exc:
        return {"status": "unavailable", "matches": [],
                "message": f"技能正文无法核验（{type(exc).__name__}）。"}
    lines = body.splitlines()
    matches = []
    used = 0
    for start, end in _matched_windows(lines, query):
        excerpt = "\n".join(lines[start:end])
        if used + len(excerpt) > max_chars:
            break
        digest = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()
        chunk_id = f"skill-query:{row['sha256']}:{start + 1}:{end}"
        record = {"chunk_id": chunk_id, "source_id": name, "source_path": row["path"],
                  "source_content_hash": row["sha256"], "source_span": f"lines:{start + 1}-{end}",
                  "content_hash": digest, "text": excerpt, "purpose": "workflow_skill_query"}
        append_evidence(run_dir, record)
        matches.append({key: record[key] for key in (
            "source_id", "source_path", "source_content_hash", "source_span", "content_hash", "text")})
        used += len(excerpt)
    return {"status": "ok" if matches else "not_found", "matches": matches, "query": query,
            "message": f"找到 {len(matches)} 段技能内容。" if matches else "技能中没有匹配段落。"}


def build_skill_index(roots: list[str | Path], references: str | ReferenceInput = "") -> dict[str, Any]:
    rows, manuals = [], {}
    seen_paths = set()
    for root_value in roots:
        root = Path(root_value).expanduser()
        if not root.is_dir():
            continue
        for path in sorted(root.rglob("SKILL.md")):
            try:
                resolved = path.resolve()
                if resolved in seen_paths:
                    continue
                seen_paths.add(resolved)
                body = path.read_text(encoding="utf-8")
                if not body.strip():
                    continue
                metadata = _skill_metadata(body)
                name = str(metadata.get("name") or path.parent.name).strip()
                declared = str(metadata.get("kind") or metadata.get("category") or "").strip().lower()
                if declared and declared not in SKILL_KINDS:
                    raise ValueError(f"Unknown Skill kind {declared}")
                kind = declared or "workflow_reference"
                tools = metadata.get("tools") or metadata.get("tool_names") or metadata.get("applicable_tools") or []
                if isinstance(tools, str):
                    tools = tools.split(",")
                if not isinstance(tools, list) or any(not isinstance(tool, str) for tool in tools):
                    raise ValueError("Tool names must be strings")
                rows.append({"name": name, "kind": kind, "path": str(resolved),
                             "sha256": hashlib.sha256(body.encode()).hexdigest(),
                             "tools": sorted({tool.strip() for tool in tools if tool.strip()})})
            except (OSError, ValueError, RuntimeError, yaml.YAMLError) as exc:
                logging.getLogger(__name__).warning("Skipping Skill %s (%s)", path, exc)
    for row in skill_rows({"skills": rows}, "tool_documentation").values():
        for tool in row["tools"]:
            manuals.setdefault(tool, []).append(row["name"])
    reference_sources = []
    for source in reference_paths(references):
        try:
            source = source.resolve()
            if source.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                raw = source.read_bytes()
                reference_sources.append({"path": str(source), "sha256": hashlib.sha256(raw).hexdigest(),
                                          "sections": [], "media_type": "image"})
                continue
            if source.suffix.lower() == ".pdf":
                # Index bytes once. Defer page extraction to the reader.
                body, digest = "", hashlib.sha256(source.read_bytes()).hexdigest()
            else:
                body, digest = read_reference(source)
        except (OSError, ValueError, RuntimeError):
            continue
        sections = []
        for line in body.splitlines():
            if line.startswith('#'):
                title = line.lstrip('#').strip()
                if title and title not in sections:
                    sections.append(title)
        reference_sources.append({"path": str(source), "sha256": digest,
                                  "sections": sections})
    return {"version": 1, "skills": rows, "tool_manuals": manuals,
            "user_reference_sources": reference_sources}


def prepare_run_knowledge(run_dir: str | Path, roots: list[str | Path] | None = None, references: str | ReferenceInput | None = None,
                          *, append_references: bool = False) -> dict[str, Any]:
    root = Path(run_dir)
    root.mkdir(parents=True, exist_ok=True)
    path = root / INDEX_FILE
    (root / LEDGER_FILE).touch(exist_ok=True)
    if path.is_file() and (references is None or append_references):
        index = read_skill_index(root)
        sources = index.get("user_reference_sources")
        if not isinstance(sources, list) or any(
                not isinstance(item, dict) or not isinstance(item.get("path"), str)
                or not isinstance(item.get("sha256"), str) for item in sources):
            raise ValueError("Invalid user reference index")
        if references is None or not reference_paths(references):
            return index
        known = {item["path"] for item in sources}
        # Never change an earlier hash or open paths supplied by the old index.
        added = build_skill_index([], references)["user_reference_sources"]
        sources.extend(item for item in added if item["path"] not in known)
    else:
        index = build_skill_index(skill_roots() if roots is None else roots, references or "")
    _write_index(root, index)
    return index


def _write_index(root, index):
    from tempfile import TemporaryDirectory

    with TemporaryDirectory(dir=root, prefix=".knowledge-") as stage:
        tmp = Path(stage) / INDEX_FILE
        tmp.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, root / INDEX_FILE)


def publish_knowledge_revision(root, previous, index, evidence):
    """Only add verified evidence after the revised plan has been saved."""
    path = root / INDEX_FILE
    if (path.read_bytes() if path.exists() else None) != previous:
        raise ValueError("会话文献索引已经变化")
    for row in evidence:
        append_evidence(root, row)
    _write_index(root, index)


def write_knowledge_context(run_dir: str | Path, context: dict) -> Path:
    path = Path(run_dir) / CONTEXT_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(context, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path


def copy_run_knowledge(source: Path, destination: Path) -> None:
    """Carry the confirmed Web session's knowledge into its new execution directory."""
    for name in (INDEX_FILE, LEDGER_FILE, CONTEXT_FILE):
        path = source / name
        if not path.is_file():
            continue
        if name != CONTEXT_FILE:
            shutil.copyfile(path, destination / name)
            continue
        context = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(context, dict):
            raise ValueError("Invalid task knowledge context")
        if (destination / INDEX_FILE).is_file():
            context["run_skill_index"] = str(destination / INDEX_FILE)
        else:
            context.pop("run_skill_index", None)
        write_knowledge_context(destination, context)


def read_skill_index(run_dir: str | Path) -> dict[str, Any]:
    index = json.loads((Path(run_dir) / INDEX_FILE).read_text(encoding="utf-8"))
    if (not isinstance(index, dict) or index.get("version") != 1
            or not isinstance(index.get("skills"), list) or not isinstance(index.get("tool_manuals"), dict)):
        raise ValueError("Invalid run Skill index")
    return index


def skill_rows(index: dict[str, Any], kind: str) -> dict[str, dict]:
    """A duplicate name within a category is ambiguous and cannot resolve to a file."""
    rows, ambiguous = {}, set()
    for row in index["skills"]:
        if not isinstance(row, dict) or row.get("kind") != kind:
            continue
        name = row.get("name")
        if not isinstance(name, str) or not name:
            continue
        if name in rows:
            ambiguous.add(name)
        rows[name] = row
    for name in ambiguous:
        logging.getLogger(__name__).warning("Skipping ambiguous %s Skill %s", kind, name)
        del rows[name]
    return rows


def read_indexed_skill(row: dict) -> str:
    path, digest = row.get("path"), row.get("sha256")
    if not isinstance(path, str) or not isinstance(digest, str):
        raise ValueError("Invalid indexed Skill source")
    body = Path(path).read_text(encoding="utf-8")
    if not body.strip() or hashlib.sha256(body.encode()).hexdigest() != digest:
        raise ValueError("Skill does not match the run index")
    return body


def load_skill_for_tool(run_dir: str | Path, tool_name: str) -> list[dict[str, Any]]:
    """Return only explicitly classified manuals mapped to the exact tool name."""
    index = read_skill_index(run_dir)
    rows = skill_rows(index, "tool_documentation")
    result = []
    for name in index["tool_manuals"].get(tool_name, []):
        row = rows.get(name)
        if not row or tool_name not in row.get("tools", []):
            continue
        try:
            body = read_indexed_skill(row)
            append_skill_evidence(run_dir, row, body, purpose="tool_documentation")
        except (OSError, ValueError) as exc:
            logging.getLogger(__name__).warning("Skipping tool manual %s (%s)", name, exc)
            continue
        result.append({**row, "text": body})
    return result


def query_tool_manual(
    run_dir: str | Path,
    tool_name: str,
    query: str = "",
    *,
    scope: str = "query",
    max_chars: int = 12000,
) -> dict[str, Any]:
    """Return a bounded, source-bound excerpt from the current tool manual.

    This function only searches the indexed manual for the selected tool. It
    never converts a reference value into an execution parameter.
    """
    manuals = load_skill_for_tool(run_dir, tool_name)
    if not manuals:
        return {"status": "missing", "tool_name": str(tool_name), "query": query, "scope": scope,
                "matches": [], "message": "当前运行没有找到该工具的已核验手册。"}
    manual = manuals[0]
    body = str(manual.get("text") or "")
    lines = body.splitlines()
    scope = str(scope or "query").strip().lower()
    if scope not in {"query", "section", "full"}:
        scope = "query"
    raw_query = str(query or "").strip()

    def block(start: int, end: int) -> dict[str, Any]:
        start = max(1, start)
        end = min(len(lines), end)
        return {"line_start": start, "line_end": end, "text": "\n".join(lines[start - 1:end])}

    blocks: list[dict[str, Any]] = []
    if scope == "full":
        blocks = [block(1, len(lines))]
    elif scope == "section":
        wanted = raw_query.casefold()
        heading = next((i for i, line in enumerate(lines)
                        if line.startswith("#") and wanted and wanted in line.casefold()), None)
        if heading is None:
            return {"status": "not_found", "tool_name": str(tool_name), "query": raw_query,
                    "scope": scope, "matches": [],
                    "message": "没有找到对应章节，可以改查参数或请求完整手册。"}
        level = len(lines[heading]) - len(lines[heading].lstrip("#"))
        end = len(lines)
        for i in range(heading + 1, len(lines)):
            if lines[i].startswith("#") and len(lines[i]) - len(lines[i].lstrip("#")) <= level:
                end = i
                break
        blocks = [block(heading + 1, end)]
    else:
        terms = [term.casefold() for term in re.split(r"[,，、;；\s]+", raw_query) if term.strip()]
        if not terms:
            return {"status": "needs_query", "tool_name": str(tool_name), "query": raw_query,
                    "scope": scope, "matches": [],
                    "message": "请提供参数名、限制条件或章节名，或者把 scope 设为 full。"}
        windows: list[tuple[int, int]] = []
        for index, line in enumerate(lines):
            lowered = line.casefold()
            if any(term in lowered for term in terms):
                start = max(0, index - 3)
                end = min(len(lines), index + 4)
                if line.lstrip().startswith("|"):
                    while start > 0 and lines[start - 1].lstrip().startswith("|"):
                        start -= 1
                    while end < len(lines) and lines[end].lstrip().startswith("|"):
                        end += 1
                windows.append((max(1, start + 1), min(len(lines), end)))
        for start, end in windows:
            if blocks and start <= blocks[-1]["line_end"] + 1:
                blocks[-1]["line_end"] = max(blocks[-1]["line_end"], end)
                blocks[-1]["text"] = "\n".join(lines[blocks[-1]["line_start"] - 1:blocks[-1]["line_end"]])
            else:
                blocks.append(block(start, end))
        if not blocks:
            return {"status": "not_found", "tool_name": str(tool_name), "query": raw_query,
                    "scope": scope, "matches": [],
                    "message": "手册中没有找到该关键词，可以改用实际参数名或请求完整章节。"}

    selected: list[dict[str, Any]] = []
    used = 0
    for item in blocks:
        text = item["text"]
        if selected and used + len(text) + 2 > max_chars:
            break
        if not selected and len(text) > max_chars:
            text = text[:max_chars] + "\n[查询结果已按限制截断]"
        row = {**item, "text": text, "source_id": manual.get("name"),
               "source_path": manual.get("path"), "source_content_hash": manual.get("sha256")}
        selected.append(row)
        used += len(text) + 2
        append_evidence(run_dir, {
            "chunk_id": "skill-query:" + hashlib.sha256(
                f"{manual.get('sha256')}:{tool_name}:{scope}:{raw_query}:{item['line_start']}:{item['line_end']}".encode()
            ).hexdigest(),
            "source_id": manual.get("name"), "source_path": manual.get("path"),
            "source_content_hash": manual.get("sha256"),
            "source_span": f"lines:{item['line_start']}-{item['line_end']}",
            "content_hash": hashlib.sha256(text.encode()).hexdigest(), "text": text,
            "purpose": "tool_documentation_query",
        })
    return {"status": "ok", "tool_name": str(tool_name), "query": raw_query, "scope": scope,
            "manual_name": manual.get("name"), "matches": selected,
            "message": f"已从 {manual.get('name')} 返回 {len(selected)} 段手册原文。"}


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
                if not isinstance(previous, dict) or not isinstance(previous.get("chunk_id"), str):
                    raise ValueError("Invalid evidence record")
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
            if not isinstance(row, dict) or not isinstance(row.get("chunk_id"), str):
                raise ValueError("Invalid evidence record")
            rows[row["chunk_id"]] = row
    return list(rows.values())


def append_reference_passages(run_dir, source: Path, digest: str, blocks: list[dict], *,
                              purpose: str = "workflow_reference") -> None:
    """Bind selected blocks to the file that was actually read, before rendering."""
    path = str(source.resolve())
    identity = hashlib.sha256(path.encode()).hexdigest()
    for block in blocks:
        text = block["text"]
        span = f"{block['block_id']} lines:{block['line_start']}-{block['line_end']}"
        append_evidence(run_dir, {
            "chunk_id": f"user-reference:{digest}:{identity}:{block['block_id']}",
            "source_id": source.name, "source_path": path, "source_content_hash": digest,
            "source_span": span, "content_hash": hashlib.sha256(text.encode()).hexdigest(),
            "text": text, "purpose": purpose,
        })


def record_background(run_dir: Path, path: Path, digest: str, title: str, passage: str, span: str) -> None:
    """Store C's excerpt independently of the number assigned in a particular report."""
    content_hash = hashlib.sha256(passage.encode()).hexdigest()
    append_evidence(run_dir, {
        "chunk_id": f"user-supplied:{digest}:{content_hash}",
        "source_id": digest, "source_path": str(path.resolve()), "title": title,
        "source_content_hash": digest, "source_span": span, "content_hash": content_hash,
        "text": passage, "purpose": "user_supplied_reference",
    })


def verified_passages(root: Path, warnings: list[str], documents: dict[Path, dict], *, indexed=None, for_plot=False):
    """Yield checked user passages and approved method literature, never tool manuals."""
    from plan.source_review import SourceReviews

    if not (root / LEDGER_FILE).is_file():
        warnings.append("本次运行没有文献证据账本")
        return
    problems = (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError, ImportError)
    try:
        rows = read_evidence(root)
    except problems as exc:
        warnings.append(f"无法读取本次文献账本（{type(exc).__name__}）")
        return
    reviews = None
    seen = set()
    lines = {}
    originals = {}
    for row in rows:
        key = row["chunk_id"]
        if not isinstance(key, str) or key.startswith("skill:"):
            continue
        supplied = (row.get("purpose") in {"user_supplied_reference", "user_reference_query"} or
                    (key.startswith("user-reference:") and row.get("purpose") == "workflow_reference"))
        if for_plot:
            # 绘图只接收有原文行号的用户文献或绘图专用检索结果。
            # C 登记的背景摘录、规划技能、工具手册及查询片段均不作绘图依据。
            if key.startswith("skill-query:"):
                continue
            if supplied:
                if not key.startswith("user-reference:") or indexed is None or "result" in row:
                    continue
            elif row.get("purpose") != "figure" and not ("result" in row and "purpose" not in row):
                continue
        elif not supplied and "result" not in row and row.get("purpose") != "interpretation":
            continue
        try:
            source = row.get("result", row)
            text = source["text"]
            kind = source.get("evidence_kind") or "unknown"
            if not for_plot and (kind in ("generated_visual_description", "mixed_caption_and_generated")
                                 or source.get("domain") == "figure_report"):
                continue
            digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if not text.strip() or digest != source["content_hash"] or source.get("chunk_id", key) != key:
                raise ValueError("Invalid passage identity")
            if for_plot and (not key or not isinstance(source.get("source_span"), str)
                             or not source["source_span"].strip()):
                raise ValueError("Missing figure passage location")
            if supplied:
                source_hash = source.get("source_content_hash")
                if not isinstance(source_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", source_hash):
                    raise ValueError("Missing source identity")
                if not source.get("source_span"):
                    raise ValueError("Missing source location")
                path = Path(source["source_path"]).resolve()
                if indexed is not None and indexed.get(str(path)) != source_hash:
                    raise ValueError("Source not registered for this plan")
                if key.startswith("user-reference:"):
                    match = re.fullmatch(r"(?:b[0-9]+|q[0-9]+-[0-9]+) lines:([0-9]+)-([0-9]+)", source["source_span"])
                    if not match:
                        raise ValueError("Unverifiable source span")
                    if path not in lines:
                        try:
                            body = read_reference(path, source_hash)[0]
                            lines[path] = body.splitlines()
                            if for_plot:
                                originals[path] = body
                        except OSError:
                            lines[path] = None
                    first, last = map(int, match.groups())
                    original = lines[path]
                    if original and path.suffix.lower() == ".pdf":
                        marker = next((line for line in reversed(original[:first]) if line.startswith("[PDF 第 ")), "")
                        if "[OCR " in marker or "[OCR " in text:
                            warnings.append("扫描页 OCR 仅供参考，未经原图核对的文字不作报告引文。")
                            continue
                    if for_plot:
                        identity = hashlib.sha256(str(path).encode()).hexdigest()
                        block = source["source_span"].split()[0]
                        if (original is None or key != f"user-reference:{source_hash}:{identity}:{block}"
                                or source.get("source_id") != path.name):
                            raise ValueError("Cannot verify figure against original")
                    if original is None:
                        # Older A records were reconstructed from combined prompts.
                        identity = hashlib.sha256(str(path).encode()).hexdigest()
                        block = source["source_span"].split()[0]
                        if key != f"user-reference:{source_hash}:{identity}:{block}" or not 1 <= first <= last:
                            raise ValueError("Missing original for unverified legacy passage")
                    elif not 1 <= first <= last <= len(original) or "\n".join(original[first-1:last]) != text:
                        raise ValueError("Passage differs from source lines")
                if for_plot:
                    title, document_id = path.name, source_hash
                elif path not in documents:
                    title = source.get("title") or source.get("source_id") or "用户提供的参考资料"
                    document_id = source_hash
                    try:
                        _, document_id = read_reference(path, source_hash)
                    except OSError:
                        warnings.append("参考资料原件当前不可读取，沿用本次账本已登记的摘录（已核对摘录校验值）")
                else:
                    doc = documents[path]
                    if source_hash not in (doc["digest"], doc["indexed_hash"]):
                        raise ValueError("Changed source")
                    title = doc["title"]
                    document_id = doc["digest"]
            else:
                if for_plot and (source.get("domain") != "figure_report"
                                 or source.get("source_type") not in {"method_general", "figure_recipe", "guide"}):
                    continue
                if reviews is None:
                    from config import read_run_knowledge_context
                    context = read_run_knowledge_context(root)
                    review_path = ((context.get("source_review_manifest") or "")
                                   if context["context_status"] == "recorded" else "")
                    reviews = SourceReviews(review_path)
                approved = reviews.match(source, text)
                if not approved or approved["source_type"] != "method_general":
                    warnings.append("有知识库资料未经方法文献审核，已跳过" if for_plot else "有知识库资料未经方法文献审核，未用于报告引用")
                    continue
                title = approved["original_source"]
                document_id = "reviewed:" + title.strip()
            identity = (document_id, digest)
            if identity in seen:
                continue
            seen.add(identity)
            passage = {"document_id": document_id, "title": title, "chunk_id": key,
                       "content_hash": digest, "source_span": source.get("source_span"), "excerpt": text[:2000]}
            if for_plot:
                passage.update(excerpt=text, source_content_hash=source.get("source_content_hash"),
                               origin="user_reference" if supplied else "reviewed_figure",
                               evidence_kind="user_reference" if supplied else kind,
                               document=originals[path] if supplied else "",
                               first_line=first if supplied else None)
            yield passage
        except problems as exc:
            warnings.append(f"有文献记录无法核验（{type(exc).__name__}），已跳过")
