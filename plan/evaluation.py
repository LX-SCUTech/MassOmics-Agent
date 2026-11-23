"""Deterministic retrieval evaluation independent of a vector-store backend.

Two annotation protocols are supported:

``legacy-source-path`` (``annotation_version`` 1)
    The historical metric set. Relevance is decided by case-insensitive
    substring matching of a case's ``relevant_sources`` against a hit's
    free-text ``source`` path. This protocol is weak: an aggregate filename
    such as ``figure_catalog`` matches any case whose marker shares that
    substring, and ``traceability_rate`` only asserts that ``source`` and
    ``source_id`` are non-empty. It is kept so the original 20 cases stay
    reproducible and must not be read as scientific performance gold.

``exact-evidence`` (``annotation_version`` 2)
    Relevance is decided by exact identifier equality against a case's
    ``relevant_chunk_ids`` (preferred) or ``relevant_source_ids`` (fallback
    when chunk ids are absent). V2 annotations must be explicit and are
    validated when a :class:`GoldenCase` is constructed.

Neither protocol proves that returned evidence *supports* an answer. The
``traceability_rate`` / ``metadata_completeness`` fields are metadata proxies
only. Evidence-backed support verification requires a per-evidence manual
audit, which is out of scope here and remains pending (see
``evaluation/README.md``).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
from statistics import fmean
from typing import Iterable


LEGACY_PROTOCOL = "legacy-source-path"
EXACT_PROTOCOL = "exact-evidence"
LEGACY_ANNOTATION_VERSION = 1
EXACT_ANNOTATION_VERSION = 2
SUPPORTED_ANNOTATION_VERSIONS = (LEGACY_ANNOTATION_VERSION, EXACT_ANNOTATION_VERSION)

# Successful retrieval statuses. An empty status is allowed for backwards
# compatibility and is inferred from whether hits were returned.
SUCCESS_RESPONSE_STATUSES = frozenset({"ok", "success", "answered", "hit"})
# Explicit refusals ("insufficient evidence" / "no answer").
REFUSAL_RESPONSE_STATUSES = frozenset({"no_answer", "insufficient", "refused"})
# Broken or unavailable backends. These are never scored as a successful
# refusal, so the case is excluded from quality aggregates and counted
# separately in ``excluded_by_status``.
UNSCORED_RESPONSE_STATUSES = frozenset(
    {"unavailable", "disabled", "error", "failed", "failure", "timeout", "broken"}
)
KNOWN_RESPONSE_STATUSES = (
    SUCCESS_RESPONSE_STATUSES | REFUSAL_RESPONSE_STATUSES | UNSCORED_RESPONSE_STATUSES
)

# Metric output key -> CaseResult field. ``mean_reciprocal_rank`` is the
# historical aggregate key and is preserved.
_METRIC_FIELDS = {
    "recall": "recall",
    "mean_reciprocal_rank": "reciprocal_rank",
    "irrelevant_rate": "irrelevant_rate",
    "traceability_rate": "traceability_rate",
    "precision_at_k": "precision_at_k",
    "returned_precision": "returned_precision",
    "returned_coverage": "returned_coverage",
    "no_answer_acceptance": "no_answer_acceptance",
    "no_answer_false_accept": "no_answer_false_accept",
    "answerable_rejection": "answerable_rejection",
    "retrieval_miss": "retrieval_miss",
    "metadata_completeness": "metadata_completeness",
}

# Protocol applicability.
_LEGACY_ONLY_METRICS = frozenset({"irrelevant_rate", "traceability_rate"})
_EXACT_ONLY_METRICS = frozenset(
    {
        "precision_at_k",
        "returned_precision",
        "returned_coverage",
        "no_answer_acceptance",
        "no_answer_false_accept",
        "answerable_rejection",
        "retrieval_miss",
        "metadata_completeness",
    }
)

# Subgroup denominators. A missing/zero answerable denominator would silently
# dilute rates, so each rate is averaged over its own population only.
_UNANSWERABLE_SCOPED_METRICS = frozenset({"no_answer_acceptance", "no_answer_false_accept"})
_ALL_CASE_SCOPED_METRICS = frozenset({"metadata_completeness"})


@dataclass(frozen=True)
class GoldenCase:
    id: str
    purpose: str
    query: str
    filters: dict[str, str] = field(default_factory=dict)
    relevant_sources: tuple[str, ...] = ()
    forbidden_terms: tuple[str, ...] = ()
    # Versioned v2 fields. Defaults keep the pre-existing constructor working.
    annotation_version: int = LEGACY_ANNOTATION_VERSION
    answerable: bool | None = None
    relevant_chunk_ids: tuple[str, ...] = ()
    relevant_source_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.relevant_chunk_ids:
            object.__setattr__(
                self, "relevant_chunk_ids", _normalize_ids(self.id, self.relevant_chunk_ids, "relevant_chunk_ids")
            )
        if self.relevant_source_ids:
            object.__setattr__(
                self, "relevant_source_ids", _normalize_ids(self.id, self.relevant_source_ids, "relevant_source_ids")
            )
        validate_golden_case(self)

    @property
    def is_v2(self) -> bool:
        return self.annotation_version == EXACT_ANNOTATION_VERSION

    @property
    def protocol(self) -> str:
        return EXACT_PROTOCOL if self.is_v2 else LEGACY_PROTOCOL


@dataclass(frozen=True)
class EvaluationHit:
    source: str
    text: str
    source_id: str = ""
    # v2 exact chunk identifier. Optional so old constructors keep working.
    chunk_id: str = ""


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    recall: float
    reciprocal_rank: float
    irrelevant_rate: float
    traceability_rate: float
    hit_count: int
    matched_sources: tuple[str, ...]
    # Versioned additions, appended so positional construction stays compatible.
    protocol: str = LEGACY_PROTOCOL
    answerable: bool | None = None
    precision_at_k: float = 0.0
    returned_precision: float = 0.0
    returned_coverage: float = 0.0
    no_answer_acceptance: float = 0.0
    no_answer_false_accept: float = 0.0
    answerable_rejection: float = 0.0
    retrieval_miss: float = 0.0
    metadata_completeness: float = 0.0
    duplicate_hit_count: int = 0
    matched_ids: tuple[str, ...] = ()
    response_status: str = ""
    counted_in_aggregate: bool = True
    excluded_reason: str = ""


def _normalize_ids(case_id: str, values: Iterable[str], field_name: str) -> tuple[str, ...]:
    cleaned: list[str] = []
    for value in values:
        text = str(value).strip()
        if not text:
            raise ValueError(f"case {case_id!r}: {field_name} contains an empty identifier")
        cleaned.append(text)
    if len(set(cleaned)) != len(cleaned):
        raise ValueError(f"case {case_id!r}: {field_name} contains duplicate identifiers")
    return tuple(cleaned)


def validate_golden_case(case: GoldenCase) -> None:
    """Reject missing or ambiguous annotations.

    Only annotation versions 1 and 2 are accepted. Legacy cases must not
    smuggle in v2 fields, and v2 answerable cases must carry exactly one
    non-empty, duplicate-free set of exact identifiers. Unanswerable cases
    must not declare relevant evidence.
    """

    if case.annotation_version not in SUPPORTED_ANNOTATION_VERSIONS:
        raise ValueError(
            f"case {case.id!r}: unsupported annotation_version {case.annotation_version!r}; "
            f"expected one of {list(SUPPORTED_ANNOTATION_VERSIONS)}"
        )

    if not case.is_v2:
        if (
            case.answerable is not None
            or case.relevant_chunk_ids
            or case.relevant_source_ids
        ):
            raise ValueError(
                f"case {case.id!r}: annotation_version {case.annotation_version} is legacy but declares v2 fields; "
                "set annotation_version 2 or remove the v2 fields"
            )
        return

    if not isinstance(case.answerable, bool):
        raise ValueError(
            f"case {case.id!r}: v2 annotation requires an explicit boolean 'answerable' field"
        )

    if case.answerable:
        if case.relevant_chunk_ids and case.relevant_source_ids:
            raise ValueError(
                f"case {case.id!r}: v2 annotation is ambiguous; provide relevant_chunk_ids or "
                "relevant_source_ids, not both"
            )
        if not case.relevant_chunk_ids and not case.relevant_source_ids:
            raise ValueError(
                f"case {case.id!r}: answerable v2 case requires exact relevant_chunk_ids or "
                "relevant_source_ids"
            )
    elif case.relevant_chunk_ids or case.relevant_source_ids:
        raise ValueError(f"case {case.id!r}: unanswerable v2 case must not declare relevant ids")


def _coerce_annotation_version(value: object) -> int:
    if isinstance(value, bool):
        raise ValueError(f"unsupported annotation_version {value!r}")
    if isinstance(value, int):
        version = value
    elif isinstance(value, str):
        text = value.strip().casefold().lstrip("v")
        try:
            version = int(text)
        except ValueError:
            raise ValueError(f"unsupported annotation_version {value!r}") from None
    else:
        raise ValueError(f"unsupported annotation_version {value!r}")
    if version not in SUPPORTED_ANNOTATION_VERSIONS:
        raise ValueError(
            f"unsupported annotation_version {value!r}; expected one of {list(SUPPORTED_ANNOTATION_VERSIONS)}"
        )
    return version


def _string_tuple(item: dict, key: str) -> tuple[str, ...]:
    value = item.get(key)
    if value is None:
        return ()
    if isinstance(value, str):
        raise ValueError(f"{key} must be a JSON list of strings, not a bare string")
    if not isinstance(value, (list, tuple)):
        raise ValueError(f"{key} must be a JSON list of strings")
    return tuple(str(entry) for entry in value)


def _case_from_mapping(item: dict) -> GoldenCase:
    if not isinstance(item, dict):
        raise ValueError("each golden case must be a JSON object")
    version = _coerce_annotation_version(item.get("annotation_version", LEGACY_ANNOTATION_VERSION))
    return GoldenCase(
        id=str(item["id"]),
        purpose=str(item["purpose"]),
        query=str(item["query"]),
        filters={str(k): str(v) for k, v in (item.get("filters") or {}).items()},
        relevant_sources=_string_tuple(item, "relevant_sources"),
        forbidden_terms=_string_tuple(item, "forbidden_terms"),
        annotation_version=version,
        answerable=item.get("answerable"),
        relevant_chunk_ids=_string_tuple(item, "relevant_chunk_ids"),
        relevant_source_ids=_string_tuple(item, "relevant_source_ids"),
    )


def load_golden_cases(path: str | Path) -> list[GoldenCase]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("golden retrieval file must contain a JSON list")
    cases: list[GoldenCase] = []
    seen_ids: set[str] = set()
    for item in raw:
        case = _case_from_mapping(item)
        if case.id in seen_ids:
            raise ValueError(f"duplicate golden case id {case.id!r}")
        seen_ids.add(case.id)
        cases.append(case)
    return cases


def _contains(text: str, marker: str) -> bool:
    return marker.casefold() in text.casefold()


def classify_response_status(status: str | None, has_hits: bool) -> str:
    """Normalize a response status and reject unknown values.

    An empty status is inferred from the returned hits for backwards
    compatibility: hits -> ``success``, no hits -> ``no_answer``. Any other
    unknown, non-empty status raises instead of being silently scored as a
    success.
    """

    normalized = str(status or "").strip().casefold()
    if not normalized:
        return "success" if has_hits else "no_answer"
    if normalized not in KNOWN_RESPONSE_STATUSES:
        raise ValueError(
            f"unknown response status {status!r}; expected an empty status or one of "
            f"{sorted(KNOWN_RESPONSE_STATUSES)}"
        )
    return normalized


def _exact_identity(case: GoldenCase) -> tuple[str, tuple[str, ...]]:
    if case.relevant_chunk_ids:
        return "chunk_id", case.relevant_chunk_ids
    return "source_id", case.relevant_source_ids


def _evaluate_legacy_case(
    case: GoldenCase,
    hits: list[EvaluationHit],
    top_k: int,
    status: str,
    scored: bool,
) -> CaseResult:
    selected = hits[:top_k]
    matched = tuple(
        marker for marker in case.relevant_sources
        if any(_contains(hit.source, marker) for hit in selected)
    )
    recall = len(matched) / len(case.relevant_sources) if case.relevant_sources else 0.0

    reciprocal_rank = 0.0
    for rank, hit in enumerate(selected, start=1):
        if any(_contains(hit.source, marker) for marker in case.relevant_sources):
            reciprocal_rank = 1.0 / rank
            break

    irrelevant = sum(
        1 for hit in selected
        if any(_contains(f"{hit.source}\n{hit.text}", marker) for marker in case.forbidden_terms)
    )
    traced = sum(1 for hit in selected if hit.source.strip() and hit.source_id.strip())
    denominator = len(selected) or 1
    traceability = traced / denominator
    return CaseResult(
        case_id=case.id,
        recall=recall,
        reciprocal_rank=reciprocal_rank,
        irrelevant_rate=irrelevant / denominator,
        traceability_rate=traceability,
        hit_count=len(selected),
        matched_sources=matched,
        protocol=LEGACY_PROTOCOL,
        answerable=None,
        metadata_completeness=traceability,
        response_status=status,
        counted_in_aggregate=scored,
        excluded_reason="" if scored else status,
    )


def _evaluate_exact_case(
    case: GoldenCase,
    hits: list[EvaluationHit],
    top_k: int,
    status: str,
    scored: bool,
    refused: bool,
) -> CaseResult:
    selected = hits[:top_k]
    id_field, relevant_values = _exact_identity(case)
    relevant = set(relevant_values)
    hit_count = len(selected)

    relevant_positions = 0
    matched_ids: list[str] = []
    seen_ids: set[str] = set()
    duplicate_hit_count = 0
    first_relevant_rank: int | None = None
    for rank, hit in enumerate(selected, start=1):
        key = getattr(hit, id_field).strip()
        if not key:
            continue
        # A backend returning the same exact id twice must not inflate
        # precision; only the first occurrence is scored.
        if key in seen_ids:
            duplicate_hit_count += 1
            continue
        seen_ids.add(key)
        if key in relevant:
            relevant_positions += 1
            matched_ids.append(key)
            if first_relevant_rank is None:
                first_relevant_rank = rank

    # precision@k uses a fixed denominator k: an empty return scores 0 and can
    # never inflate precision.
    precision_at_k = relevant_positions / top_k
    returned_precision = relevant_positions / hit_count if hit_count else 0.0
    recall = len(matched_ids) / len(relevant) if relevant else 0.0
    reciprocal_rank = 1.0 / first_relevant_rank if first_relevant_rank else 0.0
    returned_coverage = hit_count / top_k

    if id_field == "chunk_id":
        def complete(hit: EvaluationHit) -> bool:
            return bool(hit.source_id.strip() and hit.chunk_id.strip())
    else:
        def complete(hit: EvaluationHit) -> bool:
            return bool(hit.source_id.strip())

    metadata_completeness = (
        sum(1 for hit in selected if complete(hit)) / hit_count if hit_count else 0.0
    )

    no_answer_acceptance = 0.0
    no_answer_false_accept = 0.0
    answerable_rejection = 0.0
    retrieval_miss = 0.0
    if scored:
        if case.answerable is False:
            if hit_count == 0:
                no_answer_acceptance = 1.0
            else:
                no_answer_false_accept = 1.0
        elif case.answerable is True:
            # A retrieval miss (no gold evidence retrieved) is reported on its
            # own and does not by itself mean the system refused to answer.
            if recall == 0.0:
                retrieval_miss = 1.0
            # Rejection is only claimed when the system produced no evidence at
            # all or explicitly declared the evidence insufficient. Returning
            # wrong hits is a retrieval miss, not a refusal.
            if hit_count == 0 or refused:
                answerable_rejection = 1.0

    return CaseResult(
        case_id=case.id,
        recall=recall,
        reciprocal_rank=reciprocal_rank,
        irrelevant_rate=0.0,
        traceability_rate=0.0,
        hit_count=hit_count,
        matched_sources=(),
        protocol=EXACT_PROTOCOL,
        answerable=case.answerable,
        precision_at_k=precision_at_k,
        returned_precision=returned_precision,
        returned_coverage=returned_coverage,
        no_answer_acceptance=no_answer_acceptance,
        no_answer_false_accept=no_answer_false_accept,
        answerable_rejection=answerable_rejection,
        retrieval_miss=retrieval_miss,
        metadata_completeness=metadata_completeness,
        duplicate_hit_count=duplicate_hit_count,
        matched_ids=tuple(matched_ids),
        response_status=status,
        counted_in_aggregate=scored,
        excluded_reason="" if scored else status,
    )


def evaluate_case(
    case: GoldenCase,
    hits: Iterable[EvaluationHit],
    top_k: int = 10,
    *,
    response_status: str = "",
) -> CaseResult:
    """Evaluate one case.

    ``response_status`` is optional. An empty status is inferred from the
    returned hits (documented backwards-compatibility rule). Unknown non-empty
    statuses are rejected, and unavailable/disabled/error statuses are excluded
    from quality aggregates so a broken backend is never scored as a successful
    refusal.
    """

    if top_k < 1:
        raise ValueError("top_k must be >= 1")
    materialized = list(hits)
    status = classify_response_status(response_status, bool(materialized))
    scored = status not in UNSCORED_RESPONSE_STATUSES
    refused = status in REFUSAL_RESPONSE_STATUSES
    if case.is_v2:
        return _evaluate_exact_case(case, materialized, top_k, status, scored, refused)
    return _evaluate_legacy_case(case, materialized, top_k, status, scored)


def _rows_for_metric(metric: str, protocol: str, rows: list[CaseResult]) -> list[CaseResult]:
    selected = [row for row in rows if row.protocol == protocol]
    if not selected:
        return []
    if metric in _LEGACY_ONLY_METRICS:
        return selected if protocol == LEGACY_PROTOCOL else []
    if metric in _EXACT_ONLY_METRICS and protocol != EXACT_PROTOCOL:
        return []
    if protocol == LEGACY_PROTOCOL:
        return selected
    if metric in _UNANSWERABLE_SCOPED_METRICS:
        return [row for row in selected if row.answerable is False]
    if metric in _ALL_CASE_SCOPED_METRICS:
        return selected
    return [row for row in selected if row.answerable is True]


def summarize(results: Iterable[CaseResult], *, system: str) -> dict:
    rows = list(results)
    scored = [row for row in rows if row.counted_in_aggregate]
    excluded = [row for row in rows if not row.counted_in_aggregate]

    def metrics_for(subset: list[CaseResult]) -> dict[str, float]:
        protocols = sorted({row.protocol for row in subset})
        output: dict[str, float] = {}
        for key, field_name in _METRIC_FIELDS.items():
            values: list[float] = []
            for protocol in protocols:
                for row in _rows_for_metric(key, protocol, subset):
                    value = getattr(row, field_name)
                    if value is not None:
                        values.append(value)
            output[key] = fmean(values) if values else 0.0
        return output

    protocols = sorted({row.protocol for row in rows})
    excluded_by_status: dict[str, int] = {}
    for row in excluded:
        key = row.response_status or "unknown"
        excluded_by_status[key] = excluded_by_status.get(key, 0) + 1

    return {
        "system": system,
        "case_count": len(rows),
        "scored_case_count": len(scored),
        "excluded_case_count": len(excluded),
        "excluded_by_status": excluded_by_status,
        "answerable_case_count": sum(1 for row in scored if row.answerable is True),
        "unanswerable_case_count": sum(1 for row in scored if row.answerable is False),
        "protocols": protocols,
        "metrics": metrics_for(scored),
        "metrics_by_protocol": {
            protocol: metrics_for([row for row in scored if row.protocol == protocol])
            for protocol in protocols
        },
        "metric_labels": {
            "recall": "share of gold evidence retrieved; protocol-dependent definition",
            "mean_reciprocal_rank": "1 / rank of the first relevant hit, else 0",
            "irrelevant_rate": "legacy protocol only; forbidden-term hits / returned hits",
            "traceability_rate": "legacy metadata proxy (non-empty source/source_id); not evidence correctness",
            "precision_at_k": "relevant hits / fixed k; empty returns score 0 and cannot inflate precision",
            "returned_precision": "relevant hits / returned hits",
            "returned_coverage": "returned hits / k (response completeness, not recall)",
            "no_answer_acceptance": (
                "unanswerable scored cases that correctly returned no hits (denominator: unanswerable scored only)"
            ),
            "no_answer_false_accept": (
                "unanswerable scored cases that returned hits anyway (denominator: unanswerable scored only)"
            ),
            "answerable_rejection": (
                "answerable scored cases with no returned evidence or explicit insufficiency; "
                "wrong hits are not counted (denominator: answerable scored only)"
            ),
            "retrieval_miss": (
                "answerable scored cases where no gold evidence was retrieved, including wrong hits "
                "(denominator: answerable scored only)"
            ),
            "metadata_completeness": (
                "share of returned hits carrying the exact identifier fields; not evidence correctness"
            ),
        },
        "cases": [asdict(row) for row in rows],
    }
