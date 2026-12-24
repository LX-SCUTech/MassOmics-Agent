"""Read figures bound to this run's indexed Markdown or PDF papers."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

import yaml

from agent_c.plotting.literature_plot_knowledge import _plot_document
from plan.corpus_records import dois_in_text
from plan.knowledge_service import INDEX_FILE, read_reference, read_skill_index

_LABEL = re.compile(r"(?:Fig(?:ure)?\.?|图)\s*([Ss]?\d+)(?!\d)", re.I)
_IMAGE = re.compile(r"!\[([^\]\n]*)\]\(([^)\n]+)\)")
_LIMIT = 8 * 1024 * 1024
_ERRORS = (ValueError, KeyError, TypeError, OSError, RuntimeError, AttributeError, yaml.YAMLError)


def _read_image(source, row):
    raw = Path(row["image_reference"])
    path = source.parent / raw
    if (raw.is_absolute() or ".." in raw.parts or path.suffix.lower() not in {".jpg", ".jpeg", ".png"}
            or path.resolve(strict=True) != path or str(path) != row["image_path"]
            or not path.is_file() or path.stat().st_size > _LIMIT):
        raise ValueError("Invalid local image")
    with path.open("rb") as handle:
        data = handle.read(_LIMIT + 1)
    if (len(data) > _LIMIT or not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))
            or hashlib.sha256(data).hexdigest() != row["image_hash"]):
        raise ValueError("Unverified local image")
    return data


def _page_has_visual(page) -> bool:
    """Require embedded raster content or non-empty vector drawing content."""
    try:
        if page.get_images(full=True):
            return True
    except (AttributeError, TypeError, RuntimeError):
        pass
    try:
        drawings = page.get_drawings()
    except (AttributeError, TypeError, RuntimeError):
        drawings = []
    for drawing in drawings or []:
        if not isinstance(drawing, dict) or not drawing.get("items"):
            continue
        rect = drawing.get("rect")
        if rect is None:
            return True
        try:
            if float(rect.width) > 0 and float(rect.height) > 0:
                return True
        except (AttributeError, TypeError, ValueError):
            try:
                if len(rect) == 4 and float(rect[2]) > float(rect[0]) and float(rect[3]) > float(rect[1]):
                    return True
            except (TypeError, ValueError):
                continue
    try:
        blocks = page.get_text("dict").get("blocks", [])
        return any(block.get("type") == 1 for block in blocks if isinstance(block, dict))
    except (AttributeError, TypeError, RuntimeError, ValueError):
        return False


def _caption_for_image(lines, line_number, alt_text, image_lines, used_caption_lines):
    """Bind one nearby caption without reusing a caption for adjacent images."""
    caption = alt_text.strip()
    alt_label = _LABEL.search(caption)
    candidates = []
    for distance, direction in ((1, -1), (2, -1), (1, 1), (2, 1)):
        candidate_line = line_number + direction * distance
        if not 0 <= candidate_line < len(lines) or candidate_line in used_caption_lines:
            continue
        if any(min(line_number, candidate_line) < image < max(line_number, candidate_line)
               for image in image_lines):
            continue
        if distance == 2 and lines[line_number + direction].strip():
            continue
        text = lines[candidate_line].strip(" *")
        if _LABEL.match(text):
            candidates.append((distance, 0 if direction > 0 else 1, candidate_line, text))
    if candidates:
        _, _, candidate_line, text = min(candidates)
        nearby_label = _LABEL.match(text)
        if alt_label and nearby_label and alt_label[1].casefold() != nearby_label[1].casefold():
            return None
        used_caption_lines.add(candidate_line)
        return f"{text} {caption}".strip()
    return caption


def supplied_visual(root: Path, terms: tuple[str, ...], query: str, warnings: list[str]) -> tuple[dict, bytes] | None:
    """Use document text for labels, never OCR or unverified audit captions."""
    audit = root / "reference_processing_audit.json"
    try:
        if root.is_symlink() or (audit.is_symlink() if audit.exists() else False) or (root / INDEX_FILE).is_symlink():
            raise ValueError("Unexpected link")
        if not (root / INDEX_FILE).exists() and not audit.exists():
            return None
        index = read_skill_index(root)
        skills = {row["sha256"] for row in index["skills"]}
        registered = {}
        for row in index["user_reference_sources"]:
            if registered.setdefault(row["path"], row["sha256"]) != row["sha256"]:
                registered[row["path"]] = None
        documents = json.loads(audit.read_text(encoding="utf-8")) if audit.exists() else []
        if not isinstance(documents, list):
            raise ValueError("Invalid audit")
    except _ERRORS:
        warnings.append("用户参考图片索引或审计记录无效，已跳过原图。")
        return None

    normalized_query = re.sub(r"(?<!\s)(10\.\d{4,9}/)", r" \1", query)
    normalized_query = re.sub(
        r"(10\.\d{4,9}/[-._;()/:A-Z0-9]+)(?=[\u3400-\u9fff])",
        r"\1 ", normalized_query, flags=re.I)
    dois = {doi.casefold() for doi in dois_in_text(normalized_query)}
    numbers = {n.casefold() for n in _LABEL.findall(query)}
    for doc in documents:
        try:
            if not doc.get("images") or doc.get("status") != "ok":
                continue
            source = Path(doc["source_path"])
            digest = registered.get(str(source))
            if (not digest or digest in skills or digest != doc["source_hash"]
                    or not source.is_absolute() or source.name.casefold() == "skill.md"
                    or source.suffix.lower() not in {".md", ".markdown"}
                    or source.resolve(strict=True) != source or not source.is_file()):
                raise ValueError("Unverified document")
            body, actual = read_reference(source, digest)
            if actual != digest:
                raise ValueError("Changed document")
            name, doi, start, end, _ = _plot_document(body)
            if dois and doi.casefold() not in dois:
                continue
            lines = body.splitlines()[start:end]
            title = name or next((line[2:].strip() for line in lines if line.startswith("# ")), "用户提供的论文")
            images = {row["image_reference"]: row for row in doc["images"] if row.get("image_reference")}
            image_lines = {i for i, line in enumerate(lines) if _IMAGE.search(line)}
            used_caption_lines = set()
            for i, line in enumerate(lines):
                for match in _IMAGE.finditer(line):
                    row = images.get(match[2])
                    if not row:
                        continue
                    caption = _caption_for_image(lines, i, match[1], image_lines, used_caption_lines)
                    if caption is None:
                        continue
                    labels = list(_LABEL.finditer(caption))
                    label = next((item for item in labels if item[1].casefold() in numbers), None) if numbers else (labels[0] if labels else None)
                    if numbers and label is None:
                        continue
                    if not numbers and not any(t and t.casefold() in caption.casefold() for t in terms):
                        continue
                    try:
                        data = _read_image(source, row)
                    except _ERRORS:
                        warnings.append("参考图路径、格式、大小或内容哈希未通过核验，已跳过该图。")
                        continue
                    key = f"{digest}:{start+i+1}:{match.start()}:{row['image_hash']}"
                    return dict(title=title[:250], doi=doi, label=label[0] if label else f"L{start+i+1}",
                                caption=caption[:900], source_id="user-figure:" + key, origin="user",
                                document_hash=digest), data
        except _ERRORS:
            warnings.append("参考文档与本次登记不符或格式无效，已跳过该文档的原图。")
    for row in index["user_reference_sources"]:
        source = Path(row.get("path", ""))
        if source.suffix.lower() in {".png", ".jpg", ".jpeg"}:
            if dois or numbers:
                continue
            if not re.search(r"(?:上传|提供|附上|这张|该张|参考图|user[- ]supplied|uploaded|attached|this image)",
                             query, re.I):
                continue
            try:
                with source.open("rb") as handle:
                    raw = handle.read(_LIMIT + 1)
                if (not source.is_absolute() or source.resolve(strict=True) != source
                        or hashlib.sha256(raw).hexdigest() != row["sha256"] or len(raw) > _LIMIT
                        or not raw.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff"))):
                    raise ValueError("Invalid supplied image")
                return dict(title=source.name, doi="", label="用户提供的参考图",
                            caption="用户单独上传的参考图", source_id=f"user-image:{row['sha256']}",
                            origin="user", document_hash=row["sha256"]), raw
            except _ERRORS:
                warnings.append("用户单独上传的参考图无法核验，已跳过。")
            continue
        if source.suffix.lower() != ".pdf":
            continue
        try:
            body, digest = read_reference(source, row["sha256"])
            if not source.is_absolute() or source.resolve(strict=True) != source:
                raise ValueError("Invalid PDF source")
            name, doi, _, _, _ = _plot_document(body)
            if dois and doi.casefold() not in dois:
                continue
            import pymupdf

            with pymupdf.open(source) as document:
                for page_number, page in enumerate(document, 1):
                    caption = page.get_text("text")
                    label = None
                    if numbers:
                        for line in caption.splitlines():
                            match = re.match(r"\s*(?:Fig(?:ure)?\.?|图)\s*([Ss]?\d+)\b", line, re.I)
                            if match and match[1].casefold() in numbers:
                                label = match
                                break
                        if label is None:
                            continue
                    else:
                        label = _LABEL.search(caption)
                    if not numbers and not any(term and term.casefold() in caption.casefold() for term in terms):
                        continue
                    if not _page_has_visual(page):
                        continue
                    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5), alpha=False)
                    data = pixmap.tobytes("png")
                    if len(data) > _LIMIT:
                        warnings.append("用户 PDF 参考页超过大小限制，已跳过。")
                        continue
                    source_id = f"user-pdf-figure:{digest}:{page_number}"
                    return dict(title=name or source.stem, doi=doi, label=label[0] if label else f"PDF 第 {page_number} 页",
                                caption=" ".join(caption.split())[:900], source_id=source_id,
                                origin="user", document_hash=digest, page_number=page_number), data
        except _ERRORS:
            warnings.append("用户 PDF 参考页无法核验或渲染，已跳过。")
    return None
