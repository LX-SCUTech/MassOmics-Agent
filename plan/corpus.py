"""Normalize MOA knowledge sources into versioned, auditable RAG chunks."""

from __future__ import annotations

import ast
from dataclasses import asdict, dataclass
import hashlib
import re
from typing import Iterable


ENTRY_HEADER = re.compile(r"(?m)^={10,}\s*([^\n=]+?)\s*={10,}\s*$")
DOI_PATTERN = re.compile(r"\bDOI:\s*([^\s,;]+)", re.IGNORECASE)
PMID_PATTERN = re.compile(r"\bPMID:\s*(\d+)", re.IGNORECASE)
QUALITY_PATTERN = re.compile(
    r"quality_scores:\s*completeness=(\d+),\s*parameter_specificity=(\d+),\s*reproducibility=(\d+)",
    re.IGNORECASE,
)
RECIPE_SCORE_PATTERN = re.compile(r"overall_reproducibility_score:\s*(\d+)\s*/\s*100", re.IGNORECASE)

PARSER_VERSION = "rag-corpus-v2.4.0"

# Explicit declarations are classifications, never source-review approval.
_METADATA_VALUES = {
    "domain": {"workflow", "method_param", "figure_report"},
    "platform": {"lcms", "gcms", "nmr", "unspecified"},
    "data_stage": {"raw", "converted", "peak_table", "annotated_table", "differential_table",
                   "msms_spectra", "analysis_results", "unspecified"},
    "analysis_stage": {"data_conversion", "feature_detection", "redundant_filtering",
                       "isotope_analysis", "peak_alignment", "missing_value_imputation",
                       "batch_correction", "statistical_analysis", "network_analysis",
                       "library_matching", "pathway_analysis", "enrichment_analysis", "unknown_identification", "annotation",
                       "normalization", "quality_control", "reporting", "unspecified"},
    "source_type": {"tool_reference", "method_general", "application_paper", "mixed", "unknown",
                    "guide", "paper_workflow", "figure_recipe", "reproduction_recipe",
                    "reproducibility_recipe"},
}

# Explicit identity fields for aggregate (dict-per-line) records. Free-prose DOIs
# are deliberately excluded: a DOI inside a process description usually points at
# a software release, not at the paper that produced the record.
_AGGREGATE_DOI_KEYS = ("doi", "paper_doi", "source_doi", "publication_doi")
_AGGREGATE_PMID_KEYS = ("pmid", "pubmed_id", "pubmed")
_AGGREGATE_SOURCE_PAPER_KEYS = ("source_paper", "source_paper_reference", "paper_reference")
_DOI_VALUE_PATTERN = re.compile(r"\b10\.\d+/[^\s,;\"'\)\]\}]+")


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
    return normalized.lstrip("./")


def classify_domain(path: str) -> str:
    low = normalize_source_path(path).casefold()
    if "figure_catalog" in low or "figure_index" in low:
        return "figure_report"
    if "cleaned_workflows/" in low or "paper_workflows/" in low or "pipeline_overview" in low:
        return "workflow"
    return "method_param"


def classify_source_type(path: str) -> str:
    low = normalize_source_path(path).casefold()
    if "figure_" in low:
        return "figure_recipe"
    if "repro_recipes/" in low:
        return "reproducibility_recipe"
    if "workflow" in low:
        return "paper_workflow"
    if low.endswith(".md"):
        return "guide"
    return "tool_reference"


def classify_entry_source_type(text: str, path: str = "") -> str:
    """Classify one entry after parsing; identity alone never grants generic access."""
    body = str(text or "")
    low = body.casefold()
    if re.search(r"\b(reproduction recipe|复现配方|按论文复现|paper-specific|论文专用)", low):
        return "reproduction_recipe"
    if re.search(r"\b(application paper|application study|patient samples|作者专用参数|样本组|结果计数)\b", low):
        return "application_paper"
    if re.search(r"\b(method general|general method|通用方法|算法说明|benchmark method)\b", low):
        return "method_general"
    base = classify_source_type(path)
    if base == "tool_reference" and re.search(r"\b(samples?|patients?|cohort|differential metabolites?|fold change)\b", low):
        return "mixed"
    if base == "tool_reference":
        return "tool_reference"
    return "unknown"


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


_STAGE_MARKERS = (
    ("reporting", ("figure caption", "biological interpretation", "report writing", "reporting")),
    ("peak_alignment", ("retention time alignment", "rt alignment", "peak alignment", "obiwarp", "centersample")),
    ("feature_detection", ("peak detection", "feature detection", "centwave", "peak picking")),
    ("batch_correction", ("batch correction", "batch effect", "signal drift", "waveica")),
    ("missing_value_imputation", ("missing value", "imputation", "missforest")),
    ("quality_control", ("quality control", "pooled qc", "qc sample", "rsd threshold")),
    ("library_matching", ("library matching", "spectral matching", "cosine similarity", "spectral entropy")),
    ("network_analysis", ("molecular networking", "fbmn", "molnetenhancer")),
    ("pathway_analysis", ("pathway enrichment", "pathway analysis", "kegg enrichment", "mummichog")),
    ("statistical_analysis", ("statistical analysis", "pca", "pls-da", "opls-da")),
    ("annotation", ("metabolite annotation", "compound identification", "formula prediction")),
    ("normalization", ("normalization", "normalisation", "qc-rlsc")),
)


def classify_analysis_stage(text: str) -> str:
    low = text.casefold()
    for stage, markers in _STAGE_MARKERS:
        if any(marker in low for marker in markers):
            return stage
    return "unspecified"


def _path_contract(path: str) -> tuple[str, str]:
    low = path.casefold()
    if "biological_interpretation_guide" in low:
        return "analysis_results", "reporting"
    if "quality_control_standards" in low:
        return "peak_table", "quality_control"
    return "", ""


def extract_source_identity(text: str, fallback_path: str) -> str:
    doi = DOI_PATTERN.search(text)
    if doi:
        value = doi.group(1).rstrip(".,;:)]}")
        return f"DOI:{value}"
    pmid = PMID_PATTERN.search(text)
    if pmid:
        return f"PMID:{pmid.group(1)}"
    return f"FILE:{normalize_source_path(fallback_path)}"


def _coerce_field_value(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "True" if value else "False"
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        parts = [_coerce_field_value(item) for item in value]
        return "; ".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            rendered = _coerce_field_value(item)
            if rendered:
                parts.append(f"{key}={rendered}")
        return "; ".join(parts)
    return str(value).strip()


def _canonical_field_text(fields: dict) -> str:
    """Render a dict aggregate as deterministic ``key: value`` lines."""
    lines = []
    for key, value in fields.items():
        rendered = _coerce_field_value(value)
        if not rendered:
            continue
        lines.append(f"{str(key).strip()}: {rendered}")
    return "\n".join(lines)


def _dois_in(text: str) -> list[str]:
    """Return structurally valid DOIs (``10.<digits>/<suffix>``) found in text.

    Comparison is case-insensitive so ``10.1/ABC`` and ``10.1/abc`` collapse to a
    single identifier; the first spelling encountered is kept for display.
    """
    found: list[str] = []
    canonical: set[str] = set()
    for match in _DOI_VALUE_PATTERN.finditer(text):
        value = match.group(0).rstrip(".,;:)]}\"'")
        lowered = value.casefold()
        if value and lowered not in canonical:
            canonical.add(lowered)
            found.append(value)
    return found


_PMID_REFERENCE_PATTERN = re.compile(r"\bPMID[:\s]*(\d+)", re.IGNORECASE)
_PMID_BARE_NUMBERS_PATTERN = re.compile(r"^[\d\s,;/&+]+$")


def _pmids_in(text: str) -> list[str]:
    """Return numeric PMIDs explicitly present in an identifier field.

    Only ``PMID:<digits>`` tokens or a field that is entirely numeric (a bare
    number or a separator-delimited numeric list) qualify, so a year embedded in
    free text such as ``unknown 2020`` never becomes an identity.
    """
    found: list[str] = []
    for match in _PMID_REFERENCE_PATTERN.finditer(text):
        value = match.group(1)
        if value not in found:
            found.append(value)
    if found:
        return found
    stripped = text.strip()
    if stripped and _PMID_BARE_NUMBERS_PATTERN.match(stripped):
        return list(dict.fromkeys(re.findall(r"\d+", stripped)))
    return []


def extract_explicit_identity(fields: dict) -> tuple[str, str]:
    """Resolve an aggregate record identity from structurally valid explicit fields.

    Returns ``(identity, status)`` with status in ``explicit``, ``unknown`` or
    ``ambiguous``. Only DOIs matching ``10.<digits>/<suffix>`` and numeric PMIDs
    are trusted; arbitrary text such as ``unknown`` or ``not available`` is never
    promoted to an identity. Free-prose DOIs (e.g. software releases inside a
    process description) are ignored.

    DOI and PMID are two identifiers of one paper, not a conflict: co-identifiers
    are accepted (DOI preferred), and only multiple *distinct* values within the
    same namespace are ``ambiguous``. All explicit alias fields are scanned, and
    DOI comparison is case-insensitive.
    """
    dois: list[str] = []
    canonical_dois: set[str] = set()
    pmids: list[str] = []
    for key, raw_value in fields.items():
        lowered_key = str(key).strip().casefold()
        value = _coerce_field_value(raw_value)
        if not value:
            continue
        if lowered_key in _AGGREGATE_DOI_KEYS or lowered_key in _AGGREGATE_SOURCE_PAPER_KEYS:
            for doi in _dois_in(value):
                canonical = doi.casefold()
                if canonical not in canonical_dois:
                    canonical_dois.add(canonical)
                    dois.append(doi)
        if lowered_key in _AGGREGATE_PMID_KEYS or lowered_key in _AGGREGATE_SOURCE_PAPER_KEYS:
            for pmid in _pmids_in(value):
                if pmid not in pmids:
                    pmids.append(pmid)
    if len(dois) > 1 or len(pmids) > 1:
        return "", "ambiguous"
    if len(dois) == 1:
        return f"DOI:{dois[0]}", "explicit"
    if len(pmids) == 1:
        return f"PMID:{pmids[0]}", "explicit"
    return "", "unknown"


def _has_multi_record_value(fields: dict) -> bool:
    for value in fields.values():
        if isinstance(value, (list, tuple)):
            records = [item for item in value if isinstance(item, dict)]
            if len(records) > 1:
                return True
    return False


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
            start=match.start(),
            end=end,
            line=text.count("\n", 0, match.start()) + 1,
        ))
    return entries


def _aggregate_entries(text: str) -> list[_ParsedEntry] | None:
    """Parse dict-per-line aggregates; return None when the file is not aggregate-like.

    Detection is deliberately structural: any brace/list-shaped line marks the
    file as aggregate-like even when no line is a valid dict, so malformed
    records are quarantined instead of falling through to body-DOI extraction.
    """
    lines = text.splitlines(keepends=True)
    if not any(line.strip().startswith(("{", "[")) for line in lines):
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
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap must satisfy 0 <= overlap < max_chars")
    if len(text) <= max_chars:
        return [text]
    parts = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            boundary = max(text.rfind("\n", start + max_chars // 2, end),
                           text.rfind(" ", start + max_chars // 2, end))
            if boundary > start:
                end = boundary
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(start + 1, end - overlap)
    return [part for part in parts if part]


def _file_identity(source_path: str, entry_id: str, *, is_aggregate: bool) -> str:
    if is_aggregate:
        return f"FILE:{source_path}#{entry_id[:16]}"
    return f"FILE:{source_path}"


def build_chunks(source: CorpusSource, *, max_chars: int = 1800, overlap: int = 150) -> list[CorpusChunk]:
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap must satisfy 0 <= overlap < max_chars")
    source_path = normalize_source_path(source.relative_path)
    domain = classify_domain(source_path)
    source_type = classify_source_type(source_path)
    chunks = []
    for entry in _semantic_entries(source.text):
        declared, metadata_reasons = _explicit_metadata(entry.text)
        entry_domain = declared.get("domain", domain)
        entry_source_type = classify_entry_source_type(entry.text, source_path)
        # Path-derived workflow/recipe classes remain legacy-compatible; semantic
        # classification governs generic eligibility for otherwise generic files.
        effective_source_type = source_type if source_type not in {"tool_reference", "guide"} else entry_source_type
        effective_source_type = declared.get("source_type", effective_source_type)
        quality = extract_quality_score(entry.text, effective_source_type)
        reasons = [*entry.quarantine_reasons, *metadata_reasons]
        if effective_source_type in {"application_paper", "reproduction_recipe", "unknown", "mixed"}:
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
        elif entry.identity_status == "quarantined":
            source_id = _file_identity(source_path, entry_id, is_aggregate=entry.is_aggregate)
            identity_status = "quarantined"
        elif entry.is_aggregate:
            source_id = _file_identity(source_path, entry_id, is_aggregate=True)
            identity_status = "unknown"
        else:
            source_id = extract_source_identity(entry.text, source_path)
            identity_status = "explicit" if not source_id.startswith("FILE:") else "unknown"
        title = (
            _extract_field(entry.text, "paper_title")
            or _extract_field(entry.text, "title")
            or source_path.rsplit("/", 1)[-1]
        )
        tool = _extract_field(entry.text, "related_tool") or _extract_field(entry.text, "tool")
        if not tool:
            if effective_source_type in {"tool_reference", "method_general", "paper_workflow"}:
                tool = source_path.rsplit("/", 1)[-1].rsplit(".", 1)[0].removesuffix("_workflows")
            else:
                tool = "unspecified"
        figure_id = _extract_field(entry.text, "figure_id")
        evidence_kind = _classify_evidence_kind(entry.text, entry_domain, is_aggregate=entry.is_aggregate)
        for chunk_index, text in enumerate(_split_long(entry.text, max_chars, overlap)):
            path_data_stage, path_analysis_stage = _path_contract(source_path)
            local_platform = classify_platform(text)
            local_data_stage = path_data_stage or classify_data_stage(text)
            local_analysis_stage = path_analysis_stage or classify_analysis_stage(text)
            identity = f"{source_path}|{entry.index}|{chunk_index}|{text}"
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
                source_line=entry.line,
                source_span=f"{entry.start}-{entry.end}",
            ))
    return chunks


def deduplicate_chunks(chunks: Iterable[CorpusChunk]) -> list[CorpusChunk]:
    best: dict[str, CorpusChunk] = {}
    for chunk in chunks:
        content_key = chunk.content_hash
        current = best.get(content_key)
        if current is None or (current.quarantined, -current.quality_score) > (
            chunk.quarantined, -chunk.quality_score
        ):
            best[content_key] = chunk
    return list(best.values())
