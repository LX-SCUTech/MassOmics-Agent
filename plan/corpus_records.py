"""Canonical fields and explicit paper identities for aggregate corpus records."""

import re

# Explicit identity fields for aggregate (dict-per-line) records. Free-prose DOIs
# are deliberately excluded: a DOI inside a process description usually points at
# a software release, not at the paper that produced the record.
_AGGREGATE_DOI_KEYS = ("doi", "paper_doi", "source_doi", "publication_doi")
_AGGREGATE_PMID_KEYS = ("pmid", "pubmed_id", "pubmed")
_AGGREGATE_SOURCE_PAPER_KEYS = ("source_paper", "source_paper_reference", "paper_reference")
_DOI_START = re.compile(r"(?<![\w.])10\.([0-9]+)/")
_DOI_RE = re.compile(r"10\.[0-9]+/[-._;()/:A-Z0-9]+", re.I | re.ASCII)


def _doi_value(text: str) -> str:
    value = re.split(r"[\s,，。；！？、<>\]}\"'`]|;(?=10\.\d+/)", text, 1)[0].rstrip(".;:")
    while value.endswith(")") and value.count(")") > value.count("("):
        value = value[:-1]
    if (not _DOI_RE.fullmatch(value) or value.count("(") != value.count(")")
            or not re.search(r"[A-Za-z0-9]", value.split("/", 1)[1])):
        return ""
    return value


def extract_doi(text: str) -> str:
    """只从单一来源字段读取 DOI。遇到多个来源或不完整的标识时留空。"""
    if not isinstance(text, str) or len(text.strip().splitlines()) != 1:
        return ""
    starts = list(_DOI_START.finditer(text))
    if len(starts) != 1 or not 4 <= len(starts[0][1]) <= 9:
        return ""
    return _doi_value(text[starts[0].start():])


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


def dois_in_text(text: str, *, explicit_field: bool = False) -> list[str]:
    """Return structurally valid DOIs (``10.<digits>/<suffix>``) found in text.

    Comparison is case-insensitive so ``10.1/ABC`` and ``10.1/abc`` collapse to a
    single identifier; the first spelling encountered is kept for display.
    """
    found: list[str] = []
    canonical: set[str] = set()
    for match in _DOI_START.finditer(text):
        if not explicit_field and not 4 <= len(match[1]) <= 9:
            continue
        value = _doi_value(text[match.start():])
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
            for doi in dois_in_text(value, explicit_field=True):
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
