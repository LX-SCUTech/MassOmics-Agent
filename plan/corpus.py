"""Normalize MOA knowledge sources into versioned, auditable RAG chunks."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
import hashlib
import re
from typing import Iterable

from src.tool_catalog import CATALOG_ENTRIES
from plan.corpus_records import _canonical_field_text, _has_multi_record_value, extract_explicit_identity
from plan.rag_index import PARSER_VERSION, REQUIRED_DOMAINS
from plan.source_review import contains_application_text


ENTRY_HEADER = re.compile(r"(?m)^={10,}\s*([^\n=]+?)\s*={10,}\s*$")
QUALITY_PATTERN = re.compile(
    r"quality_scores:\s*completeness=(\d+),\s*parameter_specificity=(\d+),\s*reproducibility=(\d+)",
    re.IGNORECASE,
)
RECIPE_SCORE_PATTERN = re.compile(r"overall_reproducibility_score:\s*(\d+)\s*/\s*100", re.IGNORECASE)

_TOOLS = {name.casefold(): (row["keyword"], row["stage"])
          for row in CATALOG_ENTRIES if row["support_status"] == "supported"
          for name in (row["keyword"], *row["aliases"])}
_STAGES = {stage for _, stage in _TOOLS.values()}

# Explicit declarations are classifications, never source-review approval.
_METADATA_VALUES = {
    "domain": set(REQUIRED_DOMAINS),
    "platform": {"lcms", "gcms", "nmr", "unspecified"},
    "data_stage": {"raw", "converted", "peak_table", "annotated_table", "differential_table",
                   "msms_spectra", "analysis_results", "unspecified"},
    "analysis_stage": _STAGES | {"unspecified"},
    "source_type": {"tool_reference", "method_general", "application_paper", "mixed", "unknown",
                    "guide", "paper_workflow", "figure_recipe", "reproduction_recipe",
                    "reproducibility_recipe"},
}

@dataclass(frozen=True)
class CorpusSource:
    relative_path: str
    text: str


@dataclass(frozen=True)
class CorpusChunk:
    chunk_id: str
    text: str
    source_path: str
    source_id: str
    title: str
    source_type: str
    domain: str
    platform: str
    data_stage: str
    analysis_stage: str
    tool: str
    quality_score: int
    quarantined: bool
    quarantine_reasons: tuple[str, ...]
    entry_index: int
    chunk_index: int
    content_hash: str
    entry_id: str = ""
    figure_id: str = ""
    parser_version: str = PARSER_VERSION
    evidence_kind: str = "text"
    source_identity_status: str = "unknown"
    source_line: int = 0
    source_span: str = ""
    source_content_hash: str = ""

    def metadata(self, *, index_version: str) -> dict[str, str | int | bool]:
        value = asdict(self)
        value.pop("text")
        value.pop("quarantine_reasons")
        value["quarantine_reasons"] = ",".join(self.quarantine_reasons)
        value["index_version"] = index_version
        return value


@dataclass(frozen=True)
class _ParsedEntry:
    index: int
    text: str
    raw_text: str
    start: int
    end: int
    line: int
    explicit_identity: str = ""
    identity_status: str = "unknown"
    quarantine_reasons: tuple[str, ...] = ()
    is_aggregate: bool = False


def normalize_source_path(path: str) -> str:
    """Return a stable relative identifier without leaking host filesystem paths."""
    normalized = path.replace("\\", "/")
    has_traversal = ".." in normalized.split("/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:/", normalized) or has_traversal:
        markers = ("cleaned_workflows/", "paper_workflows/", "repro_recipes/", "softwares_database/")
        for marker in markers:
            if marker in normalized.casefold():
                index = normalized.casefold().rfind(marker)
                normalized = normalized[index + len(marker):] if marker == "softwares_database/" else normalized[index:]
                break
        else:
            normalized = normalized.rsplit("/", 1)[-1]
    if has_traversal:
        normalized = normalized.rsplit("/", 1)[-1]
    return normalized.removeprefix("./")


def classify_domain(path: str) -> str:
    low = normalize_source_path(path).casefold()
    if "figure_catalog" in low or "figure_index" in low:
        return "figure_report"
    if "cleaned_workflows/" in low or "paper_workflows/" in low or "pipeline_overview" in low:
        return "workflow"
    return "method_param"


def classify_source_type(path: str) -> str:
    low = normalize_source_path(path).casefold()
    if classify_domain(path) == "figure_report":
        return "figure_recipe"
    if "repro_recipes/" in low:
        return "reproducibility_recipe"
    if "paper_workflows/" in low or "cleaned_workflows/" in low:
        return "paper_workflow"
    return "method_general"


def classify_entry_source_type(text: str, path: str = "") -> str:
    """Classify one entry after parsing; identity alone never grants generic access."""
    if contains_application_text(text):
        return "application_paper"
    if re.search(r"\b(?:patient[s]?|cohort)\b|样本组|结果计数", text, re.I):
        return "mixed"
    return classify_source_type(path)


def classify_platform(text: str) -> str:
    low = text.casefold()
    if re.search(r"\bgc[ -]?ms\b|gas chromatography", low):
        return "gcms"
    if re.search(r"\bnmr\b|nuclear magnetic resonance", low):
        return "nmr"
    if re.search(r"\blc[ -]?ms(?:/ms)?\b|liquid chromatography", low):
        return "lcms"
    return "unspecified"


def classify_data_stage(text: str) -> str:
    low = text.casefold()
    if re.search(r"differential (?:feature|metabolite)|fold change|adjusted p", low):
        return "differential_table"
    if re.search(r"annotated (?:feature|metabolite)|kegg id|hmdb id", low):
        return "annotated_table"
    if re.search(r"peak table|feature table|intensity matrix|abundance matrix", low):
        return "peak_table"
    if re.search(r"\bmzml\b|\bmzxml\b|netcdf", low):
        return "converted"
    if re.search(r"raw (?:mass spectrometry|spectra|files?|data)", low):
        return "raw"
    if re.search(r"\bmgf\b|ms/ms spectra|tandem mass", low):
        return "msms_spectra"
    return "unspecified"


_STAGE_MARKERS = {
    "data_conversion": ("data conversion", "format conversion", "数据转换"),
    "feature_detection": ("retention time alignment", "peak alignment", "peak detection",
                          "feature detection", "peak picking", "centwave", "峰提取", "峰对齐"),
    "differential_feature_extraction": ("differential feature selection", "差异特征筛选"),
    "library_matching": ("library matching", "spectral matching", "metabolite annotation", "谱库匹配"),
    "enrichment_analysis": ("pathway enrichment", "pathway analysis", "kegg enrichment", "通路富集"),
    "statistical_analysis": ("statistical analysis", "batch correction", "signal drift",
                             "missing value", "quality control", "pooled qc", "normalization", "统计分析"),
}


def classify_analysis_stage(text: str) -> str:
    low = text.casefold()
    for stage, markers in _STAGE_MARKERS.items():
        if stage in _STAGES and any(marker in low for marker in markers):
            return stage
    hits = {stage for name, (_, stage) in _TOOLS.items()
            if name in low and re.search(r"(?<![\w-])" + re.escape(name) + r"(?![\w-])", low)}
    return hits.pop() if len(hits) == 1 else "unspecified"


def extract_source_identity(text: str, fallback_path: str) -> str:
    # A DOI in prose can identify another paper or a software release.
    fields = {}
    for line in text.splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields.setdefault(key.strip().casefold(), []).append(value.strip())
    identity, _ = extract_explicit_identity(fields)
    if identity:
        return identity
    return f"FILE:{normalize_source_path(fallback_path)}"


def extract_quality_score(text: str, source_type: str) -> int:
    recipe = RECIPE_SCORE_PATTERN.search(text)
    if recipe:
        return max(0, min(100, int(recipe.group(1))))
    workflow = QUALITY_PATTERN.search(text)
    if workflow:
        return round(sum(int(value) for value in workflow.groups()) / 3 * 10)
    if source_type == "figure_recipe":
        return 65
    if source_type == "guide":
        return 85
    return 70


def _extract_field(text: str, field: str) -> str:
    match = re.search(rf"(?mi)^{re.escape(field)}:\s*(.+)$", text)
    return match.group(1).strip() if match else ""


def _explicit_metadata(text: str) -> tuple[dict[str, str], list[str]]:
    """Read scalar declarations, including indented frontmatter metadata.

    Invalid or contradictory declarations are quarantined instead of silently
    acquiring a different identity from a path or a keyword in the body.
    """
    fields: dict[str, str] = {}
    reasons: list[str] = []
    for name in (*_METADATA_VALUES, "source_id"):
        matches = re.findall(rf"(?mi)^[ \t]*{name}:[ \t]*([^\n]*)$", text)
        if not matches:
            continue
        values = [value.strip().strip("'\"") for value in matches]
        valid = len(set(values)) == 1
        value = values[0]
        if name in _METADATA_VALUES:
            value = value.casefold()
            valid = valid and value in _METADATA_VALUES[name]
        else:
            valid = valid and bool(re.fullmatch(
                r"(?:DOI:10\.\d+/\S+|PMID:\d+|(?:FILE|URL|OFFICIAL|CODE|RESOURCE|MOA):\S+)", value, re.I
            ))
            if value.upper().startswith("FILE:"):
                identity_path = value[5:]
                valid = valid and not (identity_path.startswith("/") or ".." in identity_path.split("/"))
        if valid:
            fields[name] = value
        else:
            reasons.append(f"invalid_metadata_{name}")
    return fields, reasons


def _is_cross_domain(text: str) -> bool:
    low = text.casefold()
    unrelated = re.search(r"\bmri\b|\beeg\b|rna-seq|x-ray|proteomics|peptidomics", low)
    metabolomics = re.search(r"metabolo|metabolite|lc[ -]?ms|gc[ -]?ms|mass spectrom|\bnmr\b", low)
    return bool(unrelated and not metabolomics)


def _classify_evidence_kind(text: str, domain: str, *, is_aggregate: bool = False) -> str:
    caption = bool(_extract_field(text, "figure_caption"))
    visual = bool(_extract_field(text, "visual_description"))
    if caption and visual:
        return "mixed_caption_and_generated"
    if visual:
        return "generated_visual_description"
    if caption:
        return "figure_caption"
    if is_aggregate:
        return "aggregate_field_text"
    if domain == "figure_report":
        return "figure_record"
    return "text"


def _header_entries(text: str, matches: list[re.Match]) -> list[_ParsedEntry]:
    entries: list[_ParsedEntry] = []
    for position, match in enumerate(matches):
        end = matches[position + 1].start() if position + 1 < len(matches) else len(text)
        raw = text[match.start():end]
        stripped = raw.strip()
        if not stripped:
            continue
        entries.append(_ParsedEntry(
            index=len(entries),
            text=stripped,
            raw_text=raw,
            start=match.start() + len(raw) - len(raw.lstrip()),
            end=end,
            line=text.count("\n", 0, match.start()) + 1,
        ))
    return entries


def _aggregate_entries(text: str) -> list[_ParsedEntry] | None:
    """Detect record-shaped data without treating Markdown links as lists."""
    lines = text.splitlines(keepends=True)
    if not any(re.match(r"\s*(?:\{|\[\s*\{)", line) for line in lines):
        return None
    entries: list[_ParsedEntry] = []
    offset = 0
    for line_number, raw_line in enumerate(lines, start=1):
        start = offset
        end = offset + len(raw_line)
        offset = end
        stripped = raw_line.strip()
        if not stripped:
            continue
        line_start = start + (len(raw_line) - len(raw_line.lstrip()))
        fields: dict | None = None
        reasons: list[str] = []
        if stripped.startswith(("{", "[")):
            try:
                value = ast.literal_eval(stripped)
            except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
                value = None
            if isinstance(value, dict):
                fields = value
            else:
                reasons.append("malformed_aggregate")
        else:
            reasons.append("unstructured_aggregate_line")
        if fields is not None:
            canonical = _canonical_field_text(fields) or stripped
            identity, status = extract_explicit_identity(fields)
            if status == "ambiguous":
                reasons.append("ambiguous_source_identity")
            if _has_multi_record_value(fields):
                reasons.append("multi_paper_aggregate")
            if reasons:
                identity, status = "", "quarantined"
        else:
            canonical = stripped
            identity, status = "", "quarantined"
        entries.append(_ParsedEntry(
            index=len(entries),
            text=canonical,
            raw_text=raw_line,
            start=line_start,
            end=end,
            line=line_number,
            explicit_identity=identity,
            identity_status=status,
            quarantine_reasons=tuple(dict.fromkeys(reasons)),
            is_aggregate=True,
        ))
    return entries


def _semantic_entries(text: str) -> list[_ParsedEntry]:
    matches = list(ENTRY_HEADER.finditer(text))
    if matches:
        return _header_entries(text, matches)
    aggregate = _aggregate_entries(text)
    if aggregate is not None:
        return aggregate
    stripped = text.strip()
    if not stripped:
        return []
    start = text.find(stripped)
    end = start + len(stripped)
    return [_ParsedEntry(
        index=0,
        text=stripped,
        raw_text=text,
        start=start,
        end=end,
        line=text.count("\n", 0, start) + 1,
    )]


def _split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    return [part for _, part in _parts(text, max_chars, overlap)]


def _parts(text: str, max_chars: int, overlap: int):
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap must satisfy 0 <= overlap < max_chars")
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            boundary = max(text.rfind("\n", start + max_chars // 2, end),
                           text.rfind(" ", start + max_chars // 2, end))
            if boundary > start:
                end = boundary
        part = text[start:end].strip()
        if part:
            yield text.index(part, start, end), part
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)


def build_chunks(source: CorpusSource, *, max_chars: int = 1800, overlap: int = 150) -> list[CorpusChunk]:
    source_path = normalize_source_path(source.relative_path)
    domain = classify_domain(source_path)
    source_hash = hashlib.sha256(source.text.encode()).hexdigest()
    chunks = []
    for entry in _semantic_entries(source.text):
        declared, metadata_reasons = _explicit_metadata(entry.text)
        entry_domain = declared.get("domain", domain)
        inferred = classify_entry_source_type(entry.text, source_path)
        effective_source_type = declared.get("source_type", inferred)
        quality = extract_quality_score(entry.text, effective_source_type)
        reasons = [*entry.quarantine_reasons, *metadata_reasons]
        if inferred in {"application_paper", "reproducibility_recipe", "mixed"}:
            reasons.append(f"source_{inferred}")
        if effective_source_type in {"application_paper", "reproduction_recipe", "reproducibility_recipe", "unknown", "mixed"}:
            reasons.append(f"source_{effective_source_type}")
        if quality < 50:
            reasons.append("quality_below_50")
        if _is_cross_domain(entry.text):
            reasons.append("cross_domain")
        if re.search(r"(?mi)^is_research_plot:\s*False\s*$", entry.text):
            reasons.append("non_research_figure")
        reasons = list(dict.fromkeys(reasons))
        entry_id = hashlib.sha256(
            f"{source_path}|{entry.index}|{entry.raw_text}".encode()
        ).hexdigest()
        if "source_id" in declared:
            source_id = declared["source_id"]
            identity_status = "explicit"
        elif entry.explicit_identity:
            source_id = entry.explicit_identity
            identity_status = "explicit"
        elif entry.is_aggregate:
            source_id = f"FILE:{source_path}#{entry_id[:16]}"
            identity_status = entry.identity_status
        else:
            source_id = extract_source_identity(entry.text, source_path)
            identity_status = "explicit" if not source_id.startswith("FILE:") else "unknown"
        title = (
            _extract_field(entry.text, "paper_title")
            or _extract_field(entry.text, "title")
            or ""
        )
        tool = _extract_field(entry.text, "related_tool") or _extract_field(entry.text, "tool")
        tool, stage = _TOOLS.get(tool.casefold(), ("unspecified", ""))
        if stage and declared.get("analysis_stage") not in (None, "unspecified", stage):
            reasons.append("tool_stage_conflict")
        figure_id = _extract_field(entry.text, "figure_id")
        evidence_kind = _classify_evidence_kind(entry.text, entry_domain, is_aggregate=entry.is_aggregate)
        for chunk_index, (offset, text) in enumerate(_parts(entry.text, max_chars, overlap)):
            start = entry.start if entry.is_aggregate else entry.start + offset
            end = entry.end if entry.is_aggregate else start + len(text)
            local_platform = classify_platform(text)
            local_data_stage = classify_data_stage(text)
            local_analysis_stage = stage or classify_analysis_stage(text)
            identity = f"{source_hash}|{source_path}|{entry.index}|{chunk_index}|{text}"
            chunk_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            chunks.append(CorpusChunk(
                chunk_id=chunk_id,
                text=text,
                source_path=source_path,
                source_id=source_id,
                title=title[:300],
                source_type=effective_source_type,
                domain=entry_domain,
                platform=declared.get("platform", local_platform if local_platform != "unspecified" else classify_platform(entry.text)),
                data_stage=declared.get("data_stage", local_data_stage if local_data_stage != "unspecified" else classify_data_stage(entry.text)),
                analysis_stage=declared.get("analysis_stage", local_analysis_stage if local_analysis_stage != "unspecified"
                                            else classify_analysis_stage(entry.text)),
                tool=tool[:100],
                quality_score=quality,
                quarantined=bool(reasons),
                quarantine_reasons=tuple(reasons),
                entry_index=entry.index,
                chunk_index=chunk_index,
                content_hash=content_hash,
                entry_id=entry_id,
                figure_id=figure_id,
                parser_version=PARSER_VERSION,
                evidence_kind=evidence_kind,
                source_identity_status=identity_status,
                source_line=entry.line + (0 if entry.is_aggregate else entry.text.count("\n", 0, offset)),
                source_span=f"{start}-{end}",
                source_content_hash=source_hash,
            ))
    return chunks


def deduplicate_chunks(chunks: Iterable[CorpusChunk]) -> list[CorpusChunk]:
    """Deduplicate repeated ingestion only. Equal passages may have distinct reviews."""
    return list({chunk.chunk_id: chunk for chunk in chunks}.values())
