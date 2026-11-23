"""Purpose-scoped hybrid retrieval over the versioned curated RAG."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, replace
import json
import hashlib
import math
from pathlib import Path
import re
from typing import Any

try:
    import chromadb
except ImportError:  # optional for template-only planning environments
    chromadb = None

from plan.embedding import STOP, NGramEmbedding
from agent_c.compat.source_review import content_fingerprint, is_reviewed_generic_source

PURPOSE_DOMAINS = {
    "workflow": "workflow",
    "method": "method_param",
    "parameter": "method_param",
    "figure": "figure_report",
    "interpretation": "method_param",
}

REQUIRED_DOMAINS = ("workflow", "method_param", "figure_report")
# Reciprocal-rank fusion over two channels caps each 1-based rank contribution at
# 1/(60 + 1); the fixed two-channel maximum keeps scores comparable across calls
# instead of rescaling every batch so its best candidate always reaches 1.0.
_RRF_THEORETICAL_MAX = 2.0 / 61.0
_QUARANTINE_TRUE_STRINGS = {"true", "1", "yes"}
_QUARANTINE_FALSE_STRINGS = {"false", "0", "no", ""}
_LEGACY_LLAMA_INDEX_FILES = {
    "docstore.json",
    "index_store.json",
    "default__vector_store.json",
    "vector_store.json",
}

# ---------------------------------------------------------------------------
# Knowledge provenance policy
# ---------------------------------------------------------------------------
# ``legacy`` keeps the historical behaviour: every non-quarantined, stage
# compatible entry is a candidate. ``generic_only`` is the application-paper
# isolation policy used for the autonomous benchmark: only entries whose
# declared provenance is generic tool/method knowledge may enter retrieval.
# Anything application-derived, mixed or unverifiable fails closed and is
# dropped before it can reach a prompt.
KNOWLEDGE_POLICY_LEGACY = "legacy"
KNOWLEDGE_POLICY_GENERIC_ONLY = "generic_only"

# Provenance tokens that unambiguously identify reusable generic knowledge:
# tool/software documentation and public libraries/data resources.
STRONG_GENERIC_SOURCE_TYPES = frozenset({
    "tool", "tool_doc", "tool_docs", "tool_documentation", "tool_manual",
    "software", "software_doc", "software_documentation", "package_doc",
    "api_doc", "tool_reference",
    "method_general", "general_method", "general_methods",
    "generic_method", "generic_methods", "generic_workflow",
    "public_library", "spectral_library", "spectral_libraries",
})

# Generic-looking class labels that are, on their own, ambiguous application
# metadata: a paper-derived recipe can be labelled ``workflow``/``method``.
# They are only trusted after source_path/source_id pass the identity screen.
AMBIGUOUS_GENERIC_SOURCE_TYPES = frozenset({
    "method", "methods", "method_reference", "methodology",
    "workflow", "workflows", "protocol", "protocols",
    "reference", "reference_doc", "manual", "guideline", "guidelines",
    "best_practice", "best_practices", "library", "libraries", "database",
})

GENERIC_SOURCE_TYPES = STRONG_GENERIC_SOURCE_TYPES | AMBIGUOUS_GENERIC_SOURCE_TYPES

# Provenance tokens that identify application-paper derived knowledge. The
# autonomous evaluation must not retrieve any application paper.
APPLICATION_SOURCE_TYPES = frozenset({
    "application", "applications", "app", "application_paper",
    "application_study", "applied_paper", "literature", "literature_paper",
    "paper", "papers", "publication", "publication_paper", "journal_article",
    "research_paper", "study", "studies", "case_study", "target",
    "target_paper", "target_doi", "doi", "repro", "repro_recipe", "reproduction_recipe",
    "repro_recipes", "repro_recipe", "reproduction_recipe",
    "paper_workflows", "paper_workflow", "literature_summary",
    "reproducibility_recipe", "reproduction_recipe",
})

# Provenance tokens that cannot be attributed to a single clean class.
MIXED_SOURCE_TYPES = frozenset({
    "mixed", "hybrid", "combined", "blended", "application+method",
    "method+application", "application_and_method", "method_and_application",
    "mixed_provenance", "mixed_source",
})

# Metadata keys that may carry provenance. Both the curated RAG metadata and
# parsed SKILL.md/workflow metadata are inspected so the same rule governs
# retrieval results, skills and templates.
_PROVENANCE_FIELDS = (
    "source_type",
    "evidence_kind",
    "knowledge_class",
    "knowledge_type",
    "source_class",
    "provenance",
)

# Identifier fields used to catch application rows that carry a generic-looking
# class label. These are identifiers (not prose), so substring matching is safe.
_IDENTITY_FIELDS = ("source_path", "source_id", "source_name", "entry_id", "name")

# Path/id fragments that always indicate an application-paper artefact.
_APPLICATION_IDENTITY_MARKERS = (
    "repro_recipes", "repro_recipe", "reproduction_recipe",
    "paper_workflows", "paper_workflow", "literature_summary",
)
_APPLICATION_TEXT_MARKERS = (
    "application paper", "application study", "paper-specific",
    "reproduction recipe", "按论文复现", "论文专用参数", "作者专用参数",
    "patient samples", "specific cohort", "case-control cohort",
)


def _provenance_tokens(value: Any) -> set[str]:
    """Return canonical-ish provenance labels from scalar or list metadata.

    Curated indexes written by older builders used scalar strings while newer
    manifests may preserve multiple review labels.  Treating both forms here
    keeps the admission gate fail closed without relying on filename/extension
    heuristics.
    """
    if value is None:
        return set()
    values = value if isinstance(value, (list, tuple, set)) else [value]
    tokens: set[str] = set()
    for item in values:
        text = str(item or "").strip().casefold()
        if not text:
            continue
        # Labels are occasionally serialized as ``tool_reference|reviewed`` or
        # a comma separated YAML scalar.  Keep only the class-like fragments.
        tokens.update(part.strip() for part in re.split(r"[,;|]+", text) if part.strip())
    return tokens


def normalize_knowledge_policy(value: Any) -> str:
    """Normalize an explicit policy, preserving the legacy default.

    Only the two documented values are accepted; an unrecognised policy is a
    programming error rather than a silent widening of retrieved knowledge.
    """
    text = str(value if value is not None else "").strip().casefold()
    if text in ("", KNOWLEDGE_POLICY_LEGACY):
        return KNOWLEDGE_POLICY_LEGACY
    if text == KNOWLEDGE_POLICY_GENERIC_ONLY:
        return KNOWLEDGE_POLICY_GENERIC_ONLY
    raise ValueError(f"unknown knowledge policy: {value!r}")


def _identity_text(metadata: dict[str, Any]) -> str:
    parts = []
    for field in _IDENTITY_FIELDS:
        value = metadata.get(field)
        if value is not None and str(value).strip():
            parts.append(str(value))
    return " ".join(parts).casefold()


def _has_application_identity(metadata: dict[str, Any]) -> bool:
    """True when source_path/source_id/name point at an application artefact."""
    text = _identity_text(metadata)
    if not text:
        return False
    # A path/id marker may prove that a row is an application artefact, but a
    # DOI alone is only an identity.  General method papers and tool releases
    # commonly carry DOIs and must remain eligible after review.
    return any(marker in text for marker in _APPLICATION_IDENTITY_MARKERS)


def classify_source_provenance(metadata: dict[str, Any]) -> str:
    """Classify a knowledge entry as ``generic``/``application``/``mixed``/``unknown``.

    The classifier is deliberately fail-closed. An application artefact hidden
    behind a generic-looking class label is caught by its identifier first.
    Explicit application or
    mixed class tokens then win over any generic token. Only strong generic
    tokens, or ambiguous generic tokens with a clean identifier, are accepted.
    """
    if not isinstance(metadata, dict):
        return "unknown"
    if _has_application_identity(metadata):
        return "application"
    tokens: set[str] = set()
    for field in _PROVENANCE_FIELDS:
        tokens.update(_provenance_tokens(metadata.get(field)))
    if tokens & APPLICATION_SOURCE_TYPES:
        return "application"
    if metadata.get("contains_unclassified_citations"):
        return "mixed"
    if tokens & MIXED_SOURCE_TYPES:
        return "mixed"
    if tokens & STRONG_GENERIC_SOURCE_TYPES:
        return "generic"
    if tokens & AMBIGUOUS_GENERIC_SOURCE_TYPES:
        return "generic" if _identity_text(metadata) else "unknown"
    return "unknown"


def is_generic_source(metadata: dict[str, Any]) -> bool:
    """True only when provenance is explicitly generic (fail-closed)."""
    return classify_source_provenance(metadata) == "generic"


def _content_is_unclassified_application(text: str) -> bool:
    """Detect explicit application/reproduction prose without using DOI alone."""
    lowered = str(text or "").casefold()
    return any(marker in lowered for marker in _APPLICATION_TEXT_MARKERS)


class RAGLoadError(RuntimeError):
    """A versioned RAG index cannot be loaded for a stable runtime reason."""

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason


def _load_index_manifest(chroma_path: Path) -> dict[str, Any]:
    if not chroma_path.is_dir():
        raise RAGLoadError("missing", "versioned RAG index directory is missing")

    manifest_path = chroma_path / "index_manifest.json"
    if not manifest_path.is_file():
        names = {path.name for path in chroma_path.iterdir() if path.is_file()}
        if names.intersection(_LEGACY_LLAMA_INDEX_FILES):
            raise RAGLoadError(
                "legacy_llamaindex",
                "legacy LlamaIndex storage is not a versioned Chroma RAG index",
            )
        raise RAGLoadError("missing", "versioned RAG index manifest is missing")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise RAGLoadError("manifest_corrupt", "versioned RAG index manifest is unreadable") from exc

    if not isinstance(manifest, dict) or not isinstance(manifest.get("index_version"), str):
        raise RAGLoadError("manifest_corrupt", "versioned RAG index manifest has an invalid structure")
    if not manifest["index_version"].strip():
        raise RAGLoadError("manifest_corrupt", "versioned RAG index manifest has an invalid structure")

    embedding = manifest.get("embedding")
    collections = manifest.get("collections")
    if not isinstance(embedding, dict) or not isinstance(collections, dict):
        raise RAGLoadError("manifest_corrupt", "versioned RAG index manifest has an invalid structure")
    if (
        not isinstance(embedding.get("name"), str)
        or not isinstance(embedding.get("dimension"), int)
        or isinstance(embedding["dimension"], bool)
        or embedding["dimension"] <= 0
    ):
        raise RAGLoadError("manifest_corrupt", "versioned RAG index manifest has an invalid structure")

    missing_domains = [domain for domain in REQUIRED_DOMAINS if domain not in collections]
    if missing_domains:
        raise RAGLoadError(
            "collections_missing",
            f"versioned RAG index is missing required collections: {', '.join(missing_domains)}",
        )
    for domain in REQUIRED_DOMAINS:
        entry = collections[domain]
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get("name"), str)
            or not entry["name"].strip()
            or not isinstance(entry.get("count"), int)
            or isinstance(entry["count"], bool)
            or entry["count"] < 0
        ):
            raise RAGLoadError("manifest_corrupt", "versioned RAG index manifest has an invalid structure")
    return manifest


def validate_rag_index(chroma_path: str | Path):
    """Validate the versioned index boundary without loading collection documents."""
    if chromadb is None:
        raise RAGLoadError("dependency_missing", "chromadb is not installed")
    path = Path(chroma_path)
    manifest = _load_index_manifest(path)
    runtime_embedding = NGramEmbedding()
    embedding = manifest["embedding"]
    if (
        embedding["name"] != runtime_embedding.name()
        or embedding["dimension"] != len(runtime_embedding(["probe"])[0])
    ):
        raise RAGLoadError(
            "embedding_incompatible",
            "versioned RAG index embedding is incompatible with the runtime",
        )
    try:
        client = chromadb.PersistentClient(path=str(path))
    except Exception as exc:  # noqa: BLE001
        raise RAGLoadError("manifest_corrupt", "versioned RAG index storage is unreadable") from exc

    collections = {}
    missing_collections = []
    for domain in REQUIRED_DOMAINS:
        collection_name = manifest["collections"][domain]["name"]
        try:
            collections[domain] = client.get_collection(
                collection_name, embedding_function=runtime_embedding
            )
        except ValueError as exc:
            if "embedding" in str(exc).casefold():
                raise RAGLoadError(
                    "embedding_incompatible",
                    "versioned RAG index embedding is incompatible with the runtime",
                ) from exc
            missing_collections.append(domain)
        except Exception:
            missing_collections.append(domain)
    if missing_collections:
        raise RAGLoadError(
            "collections_missing",
            "versioned RAG index is missing required collections: "
            + ", ".join(missing_collections),
        )
    count_mismatches = [
        domain for domain in REQUIRED_DOMAINS
        if collections[domain].count() != manifest["collections"][domain]["count"]
    ]
    if count_mismatches:
        raise RAGLoadError(
            "collections_mismatch",
            "versioned RAG collection counts do not match its manifest: "
            + ", ".join(count_mismatches),
        )
    return manifest, client, runtime_embedding, collections


@dataclass(frozen=True)
class RetrievalRequest:
    purpose: str
    query: str
    platform: str = ""
    data_stage: str = ""
    analysis_stage: str = ""
    top_k: int = 6
    candidate_k: int = 30
    knowledge_policy: str = KNOWLEDGE_POLICY_LEGACY


@dataclass(frozen=True)
class RetrievalResult:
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
    index_version: str
    score: float
    channels: tuple[str, ...]
    # Retrieval scores are relative ranking relevance, not calibrated confidence.
    score_kind: str = "relevance_rank"
    entry_id: str = ""
    evidence_kind: str = "unknown"
    source_identity_status: str = "unverified"
    source_line: int = 0
    source_span: str = ""
    # Stable SHA-256 fingerprint of the retrieved entry text.  It is an audit
    # identity, never a relevance or scientific-confidence score.
    content_hash: str = ""


@dataclass(frozen=True)
class RetrievalResponse:
    status: str
    request: RetrievalRequest
    results: tuple[RetrievalResult, ...]
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "request": asdict(self.request),
            "reason": self.reason,
            "results": [asdict(result) for result in self.results],
        }


def _tokens(text: str) -> list[str]:
    low = text.casefold()
    tokens = re.findall(r"[a-z0-9][a-z0-9_.+/-]*", low)
    for sequence in re.findall(r"[\u4e00-\u9fff]+", low):
        if len(sequence) == 1:
            tokens.append(sequence)
        else:
            tokens.extend(sequence[index:index + 2] for index in range(len(sequence) - 1))
    return tokens


def _content_tokens(text: str) -> set[str]:
    """Lexical tokens with common English stopwords removed."""
    return {token for token in _tokens(text) if token not in STOP}


def _is_quarantined(metadata: dict[str, Any]) -> bool:
    """Interpret the quarantine marker without treating the string 'False' as true."""
    value = metadata.get("quarantined", False)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().casefold()
        if normalized in _QUARANTINE_TRUE_STRINGS:
            return True
        if normalized in _QUARANTINE_FALSE_STRINGS:
            return False
        return True
    return bool(value)


def _source_key(metadata: dict[str, Any]) -> str:
    """Return the identity used to keep retrieval results source-diverse."""
    source_id = str(metadata.get("source_id") or "").strip()
    lowered = source_id.casefold()
    if lowered.startswith("doi:") or lowered.startswith("pmid:"):
        return source_id
    entry_id = str(metadata.get("entry_id") or "").strip()
    if entry_id:
        return entry_id
    return str(metadata.get("source_path") or "")


class _BM25:
    def __init__(self, rows: list[dict[str, Any]]):
        self.rows = rows
        self.term_frequencies = [Counter(_tokens(row["search_text"])) for row in rows]
        self.lengths = [sum(frequencies.values()) for frequencies in self.term_frequencies]
        self.average_length = sum(self.lengths) / len(self.lengths) if self.lengths else 0.0
        self.document_frequency: Counter[str] = Counter()
        for frequencies in self.term_frequencies:
            self.document_frequency.update(frequencies.keys())

    def rank(self, query: str, predicate, limit: int) -> list[tuple[str, float]]:
        query_tokens = _tokens(query)
        if not query_tokens or not self.rows:
            return []
        scores = []
        document_count = len(self.rows)
        k1, b = 1.5, 0.75
        for row, frequencies, length in zip(self.rows, self.term_frequencies, self.lengths):
            if not predicate(row["metadata"]):
                continue
            score = 0.0
            for token in query_tokens:
                frequency = frequencies.get(token, 0)
                if not frequency:
                    continue
                df = self.document_frequency[token]
                inverse_frequency = math.log(1 + (document_count - df + 0.5) / (df + 0.5))
                denominator = frequency + k1 * (
                    1 - b + b * length / (self.average_length or 1.0)
                )
                score += inverse_frequency * frequency * (k1 + 1) / denominator
            if score > 0:
                scores.append((row["id"], score))
        scores.sort(key=lambda value: value[1], reverse=True)
        return scores[:limit]


def load_stage_tools(path: str | Path) -> dict[str, set[str]]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    result: dict[str, set[str]] = defaultdict(set)
    for entry in payload.get("tools", []):
        if entry.get("support_status") == "supported":
            result[str(entry.get("stage") or "")].add(str(entry.get("keyword") or ""))
    return dict(result)


def _tool_key(value: str) -> str:
    return "".join(re.findall(r"[a-z0-9]+", value.casefold()))


class HybridRetriever:
    def __init__(self, chroma_path: str | Path, *, stage_tools: dict[str, set[str]] | None = None,
                 source_review_manifest: str | Path | None = None):
        self.source_review_manifest = source_review_manifest
        self.chroma_path = Path(chroma_path)
        self.manifest, self.client, self.embedding, collections = validate_rag_index(self.chroma_path)
        self._stage_tools = {
            stage: {_tool_key(tool) for tool in tools if _tool_key(tool)}
            for stage, tools in (stage_tools or {}).items()
        }
        self._known_tools = set().union(*self._stage_tools.values()) if self._stage_tools else set()
        self._collections = {}
        self._rows = {}
        self._bm25 = {}
        for domain in REQUIRED_DOMAINS:
            collection = collections[domain]
            try:
                raw = collection.get(include=["documents", "metadatas"])
            except Exception as exc:  # noqa: BLE001
                raise RAGLoadError(
                    "index_unreadable",
                    "versioned RAG index collection data is unreadable",
                ) from exc
            rows = [
                {
                    "id": chunk_id,
                    "text": document,
                    "metadata": metadata or {},
                    "search_text": (
                        f"{(metadata or {}).get('source_path', '')} "
                        f"{(metadata or {}).get('tool', '')} "
                        f"{(metadata or {}).get('title', '')} {document}"
                    ),
                }
                for chunk_id, document, metadata in zip(
                    raw["ids"], raw["documents"], raw["metadatas"]
                )
            ]
            for row in rows:
                # Old mixed tool files have no per-paragraph provenance. Any
                # unclassified paper citation makes that chunk ineligible for
                # the blind policy; legacy retrieval remains unchanged.
                # A DOI is an identity and is not, by itself, evidence that a
                # reviewed method entry is application-derived.  Only explicit
                # application/reproduction prose is quarantined here; path/id
                # markers are handled by ``classify_source_provenance``.
                row["metadata"]["contains_unclassified_citations"] = (
                    _content_is_unclassified_application(row["text"])
                )
                original_hash = str(row["metadata"].get("content_hash") or "")
                actual_hash = content_fingerprint(row["text"])
                # Preserve a mismatch so the trusted review lookup fails; an
                # old index without a hash gets the observed content identity.
                row["metadata"]["content_hash"] = original_hash or actual_hash
                row["metadata"]["content_hash_valid"] = not original_hash or original_hash == actual_hash
            self._collections[domain] = collection
            self._rows[domain] = {row["id"]: row for row in rows}
            self._bm25[domain] = _BM25(rows)

    @staticmethod
    def _compatible(metadata: dict[str, Any], request: RetrievalRequest, *,
                    manifest_path: str | Path | None = None) -> bool:
        for field in ("platform", "data_stage", "analysis_stage"):
            requested = getattr(request, field)
            actual = str(metadata.get(field) or "unspecified")
            if requested and actual not in {requested, "unspecified"}:
                return False
        if _is_quarantined(metadata):
            return False
        if (
            getattr(request, "knowledge_policy", KNOWLEDGE_POLICY_LEGACY)
            == KNOWLEDGE_POLICY_GENERIC_ONLY
            and (metadata.get("content_hash_valid") is False
                 or not is_reviewed_generic_source(metadata, manifest_path=manifest_path))
        ):
            return False
        return True

    @staticmethod
    def _where(request: RetrievalRequest) -> dict[str, Any] | None:
        clauses = []
        for field in ("platform", "data_stage", "analysis_stage"):
            value = getattr(request, field)
            if value:
                clauses.append({"$or": [{field: value}, {field: "unspecified"}]})
        if not clauses:
            return None
        return clauses[0] if len(clauses) == 1 else {"$and": clauses}

    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        if request.purpose not in PURPOSE_DOMAINS:
            raise ValueError(f"unknown retrieval purpose: {request.purpose}")
        if not request.query.strip():
            raise ValueError("retrieval query must not be empty")
        if request.top_k <= 0 or request.candidate_k <= 0:
            raise ValueError("top_k and candidate_k must be positive")
        policy = normalize_knowledge_policy(request.knowledge_policy)
        if policy != request.knowledge_policy:
            request = replace(request, knowledge_policy=policy)

        domain = PURPOSE_DOMAINS[request.purpose]
        collection = self._collections[domain]
        collection_count = collection.count()
        if collection_count == 0:
            # An empty collection cannot satisfy any query; never forward
            # n_results=0 to Chroma.
            return RetrievalResponse(
                status="insufficient",
                request=request,
                results=(),
                reason="empty",
            )
        candidate_k = min(request.candidate_k, collection_count)
        query_args: dict[str, Any] = {
            "query_texts": [request.query],
            "n_results": candidate_k,
            "include": ["documents", "metadatas", "distances"],
        }
        where = self._where(request)
        if where:
            query_args["where"] = where
        dense_raw = collection.query(**query_args)
        dense_ids = dense_raw["ids"][0]
        lexical = self._bm25[domain].rank(
            request.query,
            lambda metadata: self._compatible(metadata, request, manifest_path=self.source_review_manifest),
            candidate_k,
        )
        lexical_ids = [chunk_id for chunk_id, _ in lexical]

        ranks: dict[str, dict[str, int]] = defaultdict(dict)
        for rank, chunk_id in enumerate(dense_ids, start=1):
            ranks[chunk_id]["dense"] = rank
        for rank, chunk_id in enumerate(lexical_ids, start=1):
            ranks[chunk_id]["bm25"] = rank

        query_tokens = _content_tokens(request.query)
        had_compatible = False
        scored = []
        for chunk_id, channel_ranks in ranks.items():
            row = self._rows[domain].get(chunk_id)
            if row is None or not self._compatible(row["metadata"], request, manifest_path=self.source_review_manifest):
                continue
            had_compatible = True
            # Lexical overlap (shared content/tool/title tokens) is a necessary
            # condition for the current hash backend, not proof of relevance: it
            # cannot establish semantic relevance and it rejects legitimate
            # cross-language matches that share no token. source_path is
            # deliberately excluded so file names cannot make content relevant.
            row_tokens = _content_tokens(
                f"{row['metadata'].get('tool', '')} "
                f"{row['metadata'].get('title', '')} {row['text']}"
            )
            overlap = query_tokens.intersection(row_tokens)
            if not overlap:
                continue
            rrf = sum(1.0 / (60 + rank) for rank in channel_ranks.values())
            coverage = len(overlap) / (len(query_tokens) or 1)
            quality = int(row["metadata"].get("quality_score", 0)) / 100
            source_tool = str(row["metadata"].get("tool") or "")
            if not source_tool:
                source_tool = Path(str(row["metadata"].get("source_path") or "")).stem
            tool_key = _tool_key(source_tool)
            compatible_tools = self._stage_tools.get(request.analysis_stage, set())
            if not compatible_tools or not tool_key:
                tool_compatibility = 0.5
            elif any(tool_key.startswith(item) or item.startswith(tool_key) for item in compatible_tools):
                tool_compatibility = 1.0
            elif any(tool_key.startswith(item) or item.startswith(tool_key) for item in self._known_tools):
                tool_compatibility = 0.0
            else:
                tool_compatibility = 0.5
            scored.append((
                chunk_id, rrf, coverage, quality, tool_compatibility,
                tuple(sorted(channel_ranks)),
            ))
        if not scored:
            return RetrievalResponse(
                status="insufficient",
                request=request,
                results=(),
                reason="lexical_overlap_missing" if had_compatible else "no_candidate",
            )
        ranked = sorted(
            (
                (
                    chunk_id,
                    0.55 * (rrf / _RRF_THEORETICAL_MAX) + 0.15 * coverage
                    + 0.15 * quality + 0.15 * tool_compatibility,
                    channels,
                )
                for chunk_id, rrf, coverage, quality, tool_compatibility, channels in scored
            ),
            key=lambda value: value[1],
            reverse=True,
        )

        # Prefer source diversity so several chunks from one long document do not
        # crowd out independent tools, workflows, or reporting guidance.
        results = []
        per_source: Counter[str] = Counter()
        deferred = []
        for chunk_id, score, channels in ranked:
            row = self._rows[domain][chunk_id]
            metadata = row["metadata"]
            source_path = str(metadata.get("source_path") or "")
            source_key = _source_key(metadata)
            if per_source[source_key] >= 1:
                deferred.append((chunk_id, score, channels))
                continue
            per_source[source_key] += 1
            results.append(RetrievalResult(
                chunk_id=chunk_id,
                text=row["text"],
                source_path=source_path,
                source_id=str(metadata.get("source_id") or ""),
                title=str(metadata.get("title") or ""),
                source_type=str(metadata.get("source_type") or ""),
                domain=str(metadata.get("domain") or domain),
                platform=str(metadata.get("platform") or "unspecified"),
                data_stage=str(metadata.get("data_stage") or "unspecified"),
                analysis_stage=str(metadata.get("analysis_stage") or "unspecified"),
                tool=str(metadata.get("tool") or ""),
                quality_score=int(metadata.get("quality_score") or 0),
                index_version=str(metadata.get("index_version") or ""),
                score=round(score, 6),
                channels=channels,
                entry_id=str(metadata.get("entry_id") or ""),
                evidence_kind=str(metadata.get("evidence_kind") or "unknown"),
                source_identity_status=str(metadata.get("source_identity_status") or "unverified"),
                source_line=int(metadata.get("source_line") or 0),
                source_span=str(metadata.get("source_span") or ""),
                content_hash=str(metadata.get("content_hash") or hashlib.sha256(
                    row["text"].encode("utf-8")
                ).hexdigest()),
            ))
            if len(results) >= request.top_k:
                break
        if len(results) < request.top_k:
            for chunk_id, score, channels in deferred:
                row = self._rows[domain][chunk_id]
                metadata = row["metadata"]
                source_path = str(metadata.get("source_path") or "")
                source_key = _source_key(metadata)
                if per_source[source_key] >= 2:
                    continue
                per_source[source_key] += 1
                results.append(RetrievalResult(
                    chunk_id=chunk_id,
                    text=row["text"],
                    source_path=source_path,
                    source_id=str(metadata.get("source_id") or ""),
                    title=str(metadata.get("title") or ""),
                    source_type=str(metadata.get("source_type") or ""),
                    domain=str(metadata.get("domain") or domain),
                    platform=str(metadata.get("platform") or "unspecified"),
                    data_stage=str(metadata.get("data_stage") or "unspecified"),
                    analysis_stage=str(metadata.get("analysis_stage") or "unspecified"),
                    tool=str(metadata.get("tool") or ""),
                    quality_score=int(metadata.get("quality_score") or 0),
                    index_version=str(metadata.get("index_version") or ""),
                    score=round(score, 6),
                    channels=channels,
                    entry_id=str(metadata.get("entry_id") or ""),
                    evidence_kind=str(metadata.get("evidence_kind") or "unknown"),
                    source_identity_status=str(metadata.get("source_identity_status") or "unverified"),
                    source_line=int(metadata.get("source_line") or 0),
                    source_span=str(metadata.get("source_span") or ""),
                    content_hash=str(metadata.get("content_hash") or hashlib.sha256(
                        row["text"].encode("utf-8")
                    ).hexdigest()),
                ))
                if len(results) >= request.top_k:
                    break
        return RetrievalResponse(
            status="ok" if results else "insufficient",
            request=request,
            results=tuple(results),
        )
