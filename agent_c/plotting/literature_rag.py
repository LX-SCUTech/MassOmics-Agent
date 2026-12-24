"""Retrieve reviewed passages and record them only in the current run."""

from functools import lru_cache
import hashlib
from pathlib import Path
from typing import Any


def _manifest_fingerprint(path: str) -> str:
    try:
        return hashlib.sha256((Path(path) / "index_manifest.json").read_bytes()).hexdigest()
    except OSError:
        return "missing"


@lru_cache(maxsize=8)
def _retriever(path: str, manifest_fingerprint: str,
               review_manifest: str = "", review_fingerprint: str = "missing"):
    from config import prepare_knowledge_index
    from plan.retrieval import HybridRetriever

    return HybridRetriever(prepare_knowledge_index(path), source_review_manifest=review_manifest)


def _run_context(run: Path, purpose: str) -> dict:
    from config import read_run_knowledge_context
    from plan.knowledge_service import CONTEXT_FILE, INDEX_FILE, LEDGER_FILE, read_skill_index
    from src.run_directories import existing_run_directory

    root = existing_run_directory(run.parent, run)
    required = {CONTEXT_FILE, "plan_final.json", "artifact_manifest.json"}
    if purpose == "figure":
        required.update((INDEX_FILE, LEDGER_FILE))
    for name in required | {INDEX_FILE, LEDGER_FILE}:
        path = root / name
        if path.is_symlink() or (name in required and not path.is_file()):
            raise ValueError(f"Invalid run file: {name}")
    if (root / INDEX_FILE).exists():
        read_skill_index(root)
    context = read_run_knowledge_context(root)
    if context.get("context_status") != "recorded":
        raise ValueError("Missing recorded knowledge context")
    return context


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
        from plan.retrieval import KNOWLEDGE_POLICY_GENERIC_ONLY, RetrievalRequest

        from config import read_run_knowledge_context

        if results_dir is None:
            context = knowledge_context or read_run_knowledge_context()
        else:
            try:
                context = _run_context(Path(results_dir), purpose)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                payload.update(status="unavailable", reason="invalid_run_context",
                               error=f"无法核验本次文献配置，已跳过补充检索（{type(exc).__name__}）")
                return payload
        policy = KNOWLEDGE_POLICY_GENERIC_ONLY
        path = context["curated_chroma_path"]
        if not path.strip():
            payload.update(status="disabled", reason="not_configured", mode="disabled")
            return payload
        review = context.get("source_review_manifest", "")
        response = _retriever(path, _manifest_fingerprint(path), review,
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
                    "source_content_hash": result.source_content_hash,
                    "domain": result.domain,
                    "evidence_kind": result.evidence_kind,
                    "source_type": result.source_type,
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
