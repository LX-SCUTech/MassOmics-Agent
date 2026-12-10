"""Purpose-scoped, read-only curated retrieval for standalone Agent C."""

from functools import lru_cache
import hashlib
from pathlib import Path
from typing import Any


def _curated_chroma_path() -> str:
    from agent_c.compat.knowledge import knowledge_paths

    return knowledge_paths("generic_only")["curated_chroma_path"]


def _manifest_fingerprint(path: str) -> str:
    try:
        return hashlib.sha256((Path(path) / "index_manifest.json").read_bytes()).hexdigest()
    except OSError:
        return "missing"


@lru_cache(maxsize=8)
def _retriever(path: str, manifest_fingerprint: str, policy: str = "generic_only",
               review_manifest: str = "", review_fingerprint: str = "missing"):
    from agent_c.compat.knowledge import prepare_knowledge_index
    from agent_c.compat.retrieval import HybridRetriever

    return HybridRetriever(prepare_knowledge_index(path), source_review_manifest=review_manifest)


def clear_retriever_cache() -> None:
    _retriever.cache_clear()


def retrieve_literature(query: str, *, purpose: str = "figure", top_k: int = 3,
                        results_dir: str | Path | None = None, knowledge_context: dict | None = None) -> dict[str, Any]:
    if purpose not in {"figure", "interpretation"}:
        raise ValueError("Agent C retrieval purpose must be figure or interpretation")
    if top_k < 1:
        raise ValueError("top_k must be positive")
    payload: dict[str, Any] = {
        "text": "", "mode": "empty", "sources": [], "error": None,
        "status": "insufficient", "reason": "empty_query",
    }
    if not query.strip():
        return payload
    try:
        from agent_c.compat.retrieval import RetrievalRequest

        from agent_c.compat.knowledge import read_run_knowledge_context

        context = knowledge_context or read_run_knowledge_context(results_dir)
        policy = ("generic_only" if context.get("analysis_context") == "benchmark_blind"
                  else context.get("knowledge_policy", "generic_only"))
        path = context["curated_chroma_path"]
        if not path.strip():
            payload.update(status="disabled", reason="not_configured", mode="disabled")
            return payload
        review = context.get("source_review_manifest", "")
        response = _retriever(path, _manifest_fingerprint(path), policy, review,
                              context.get("review_fingerprint", "missing")).retrieve(
            RetrievalRequest(purpose=purpose, query=query, top_k=top_k, knowledge_policy=policy)
        )
        if results_dir is not None:
            from plan.knowledge_service import append_evidence
            for result in response.results:
                append_evidence(results_dir, {
                    "chunk_id": result.chunk_id,
                    "source_id": result.source_id,
                    "source_path": result.source_path,
                    "title": result.title,
                    "source_span": result.source_span,
                    "source_line": result.source_line,
                    "index_version": result.index_version,
                    "content_hash": result.content_hash or hashlib.sha256(result.text.encode()).hexdigest(),
                    "text": result.text,
                    "purpose": purpose,
                })
        payload["context_status"] = context.get("context_status", "recorded")
        payload["status"] = response.status
        payload["reason"] = getattr(response, "reason", "")
        payload["text"] = "\n\n".join(result.text for result in response.results)
        payload["sources"] = [
            {
                **{key: getattr(result, key) for key in (
                    "chunk_id", "source_id", "source_path", "title", "source_type", "domain", "index_version", "score",
                )},
                **{key: getattr(result, key) for key in (
                    "score_kind", "entry_id", "evidence_kind", "source_identity_status", "source_line", "source_span",
                ) if hasattr(result, key)},
            }
            for result in response.results
        ]
        payload["mode"] = "curated" if response.results else "empty"
    except Exception as error:
        payload["status"] = "unavailable"
        payload["reason"] = getattr(error, "reason", "query_failed")
        payload["error"] = f"{payload['reason']} ({type(error).__name__})"
    return payload
