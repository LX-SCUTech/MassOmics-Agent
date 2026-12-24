"""Purpose-scoped hybrid retrieval over the versioned curated RAG."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import re
from typing import Any

try:
    import chromadb
except ImportError:  # optional for template-only planning environments
    chromadb = None

from plan.embedding import STOP, NGramEmbedding
from plan.rag_index import REQUIRED_DOMAINS, SCHEMA_VERSION
from plan.source_review import content_fingerprint, SourceReviews

PURPOSE_DOMAINS = {
    "workflow": "workflow",
    "method": "method_param",
    "parameter": "method_param",
    "figure": "figure_report",
    "interpretation": "method_param",
}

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

KNOWLEDGE_POLICY_GENERIC_ONLY = "generic_only"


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
    knowledge_policy: str = KNOWLEDGE_POLICY_GENERIC_ONLY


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
    source_content_hash: str = ""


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
            if not predicate(row["id"]):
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
                metadata = row["metadata"]
                metadata.setdefault("content_hash", content_fingerprint(row["text"]))
                metadata["chunk_id"] = row["id"]
                if self.manifest.get("schema_version") == SCHEMA_VERSION and (
                    not metadata.get("source_content_hash")
                    or self.manifest.get("source_hashes", {}).get(metadata.get("source_path"))
                    != metadata["source_content_hash"]
                    or self.manifest.get("content_fingerprints", {}).get(row["id"]) != metadata["content_hash"]
                    or metadata.get("domain") != domain
                ):
                    raise RAGLoadError("index_unreadable", "RAG passage does not match its manifest")
            self._collections[domain] = collection
            self._rows[domain] = {row["id"]: row for row in rows}
            self._bm25[domain] = _BM25(rows)

    @staticmethod
    def _compatible(metadata: dict[str, Any], request: RetrievalRequest, *,
                    reviews: SourceReviews | None = None, text: str | None = None) -> bool:
        for field in ("platform", "data_stage", "analysis_stage"):
            requested = getattr(request, field)
            actual = str(metadata.get(field) or "unspecified")
            if requested and actual not in {requested, "unspecified"}:
                return False
        if _is_quarantined(metadata):
            return False
        return (reviews or SourceReviews()).match(metadata, text) is not None

    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        if request.purpose not in PURPOSE_DOMAINS:
            raise ValueError(f"unknown retrieval purpose: {request.purpose}")
        if not request.query.strip():
            raise ValueError("retrieval query must not be empty")
        if request.top_k <= 0 or request.candidate_k <= 0:
            raise ValueError("top_k and candidate_k must be positive")
        if request.knowledge_policy != KNOWLEDGE_POLICY_GENERIC_ONLY:
            raise ValueError("Only reviewed generic knowledge is supported")

        domain = PURPOSE_DOMAINS[request.purpose]
        collection = self._collections[domain]
        if collection.count() == 0:
            return RetrievalResponse("insufficient", request, (), reason="empty")
        reviews = SourceReviews(self.source_review_manifest)
        eligible = {key for key, row in self._rows[domain].items()
                    if self._compatible(row["metadata"], request, reviews=reviews, text=row["text"])}
        if not eligible:
            return RetrievalResponse("insufficient", request, (), reason="no_candidate")
        candidate_k = min(request.candidate_k, len(eligible))
        # Current indexes include a searchable chunk ID. Historical rows may lack it.
        where = ({"chunk_id": {"$in": sorted(eligible)}}
                 if self.manifest.get("schema_version") == SCHEMA_VERSION else None)
        dense_ids = collection.query(query_texts=[request.query], where=where,
                                     n_results=candidate_k, include=[])["ids"][0]
        lexical = self._bm25[domain].rank(request.query, eligible.__contains__, candidate_k)
        lexical_ids = [chunk_id for chunk_id, _ in lexical]

        ranks: dict[str, dict[str, int]] = defaultdict(dict)
        for rank, chunk_id in enumerate(dense_ids, start=1):
            ranks[chunk_id]["dense"] = rank
        for rank, chunk_id in enumerate(lexical_ids, start=1):
            ranks[chunk_id]["bm25"] = rank

        query_tokens = _content_tokens(request.query)
        scored = []
        for chunk_id, channel_ranks in ranks.items():
            if chunk_id not in eligible:
                continue
            row = self._rows[domain][chunk_id]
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
            tool_key = _tool_key(source_tool)
            compatible_tools = self._stage_tools.get(request.analysis_stage, set())
            if not compatible_tools or not tool_key:
                tool_compatibility = 0.5
            elif tool_key in compatible_tools:
                tool_compatibility = 1.0
            elif tool_key in self._known_tools:
                tool_compatibility = 0.0
            else:
                tool_compatibility = 0.5
            score = (0.55 * (rrf / _RRF_THEORETICAL_MAX) + 0.15 * coverage
                     + 0.15 * quality + 0.15 * tool_compatibility)
            scored.append((chunk_id, score, tuple(sorted(channel_ranks))))
        if not scored:
            return RetrievalResponse("insufficient", request, (), reason="lexical_overlap_missing")
        ranked = sorted(scored, key=lambda value: value[1], reverse=True)

        # Take one passage per source first, then at most one additional passage.
        results = []
        per_source = Counter()
        deferred = []
        for chunk_id, score, channels in ranked:
            row = self._rows[domain][chunk_id]
            metadata = row["metadata"]
            key = _source_key(metadata)
            if per_source[key] >= 2:
                continue
            bucket = results if per_source[key] == 0 else deferred
            per_source[key] += 1
            bucket.append(RetrievalResult(
                chunk_id=chunk_id,
                text=row["text"],
                source_path=str(metadata.get("source_path") or ""),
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
                content_hash=metadata["content_hash"],
                source_content_hash=str(metadata.get("source_content_hash") or ""),
            ))
            if len(results) >= request.top_k:
                break
        return RetrievalResponse("ok", request, tuple((results + deferred)[:request.top_k]))
