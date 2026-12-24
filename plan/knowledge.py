"""Agent A's optional workflow Skills and reviewed literature retrieval."""
from dataclasses import asdict, replace
from pathlib import Path

from .knowledge_service import (
    INDEX_FILE,
    append_skill_evidence,
    build_skill_index,
    prepare_run_knowledge,
    read_indexed_skill,
    read_skill_index,
    skill_rows,
)
from .retrieval import (
    KNOWLEDGE_POLICY_GENERIC_ONLY,
    PURPOSE_DOMAINS,
    REQUIRED_DOMAINS,
    HybridRetriever,
    RAGLoadError,
    RetrievalRequest,
    RetrievalResponse,
    load_stage_tools,
    validate_rag_index,
)
from .source_review import content_fingerprint, SourceReviews


class KnowledgeBase:
    def __init__(self, *, curated_chroma_path: str | None = None,
                 tool_catalog_path: str | None = None, source_review_manifest: str | None = None,
                 skills_dir: str | Path | None = None, run_dir: str | Path | None = None):
        self.run_dir = Path(run_dir) if run_dir is not None else None
        self.source_review_manifest = source_review_manifest
        self._skill_index = build_skill_index([skills_dir]) if skills_dir else {"skills": []}
        self.retrieval_audit = []
        self._retriever = None
        self._rag_status = {
            "status": "disabled",
            "reason": "missing",
            "message": "文献 RAG 未配置，规划可继续。",
            "index_version": "",
            "collections": [],
        }
        if curated_chroma_path:
            stage_tools = load_stage_tools(tool_catalog_path) if tool_catalog_path else None
            try:
                self._retriever = HybridRetriever(curated_chroma_path, stage_tools=stage_tools,
                                                  source_review_manifest=source_review_manifest)
            except RAGLoadError as exc:
                self._rag_status = {
                    "status": "degraded",
                    "reason": exc.reason,
                    "message": f"文献 RAG 降级 [{exc.reason}]，规划可继续。",
                    "index_version": "",
                    "collections": [],
                }
            else:
                self._rag_status = {
                    "status": "ready",
                    "reason": "",
                    "message": "文献 RAG 已加载。",
                    "index_version": self._retriever.manifest["index_version"],
                    "collections": list(REQUIRED_DOMAINS),
                }

    def _workflow_skills(self) -> dict[str, dict]:
        index = read_skill_index(self.run_dir) if self.run_dir is not None else self._skill_index
        return skill_rows(index, "workflow_reference")

    def available_skills(self) -> list[str]:
        return sorted(self._workflow_skills())

    def read_workflow_skill(self, name: str) -> str:
        row = self._workflow_skills().get(name)
        if row is None:
            raise ValueError(f"Workflow Skill is unavailable: {name}")
        text = read_indexed_skill(row)
        if self.run_dir is not None:
            append_skill_evidence(self.run_dir, row, text, purpose="workflow_reference")
        return text

    def query_workflow_skill(self, name: str, query: str) -> dict:
        if self.run_dir is None:
            row = self._workflow_skills().get(name)
            if row is None:
                return {"status": "missing", "matches": []}
            from plan.knowledge_service import _matched_windows, read_indexed_skill
            lines = read_indexed_skill(row).splitlines()
            matches = [{"source_id": name, "source_path": row["path"],
                        "source_content_hash": row["sha256"],
                        "source_span": f"lines:{start + 1}-{end}",
                        "text": "\n".join(lines[start:end])}
                       for start, end in _matched_windows(lines, query)]
            return {"status": "ok" if matches else "not_found", "matches": matches}
        from plan.knowledge_service import query_workflow_skill
        return query_workflow_skill(self.run_dir, name, query)

    def has_literature(self) -> bool:
        return self._retriever is not None

    def rag_status(self) -> dict:
        """Return a stable, secret-free diagnosis of the versioned RAG runtime."""
        return dict(self._rag_status)

    @staticmethod
    def inspect_rag(curated_chroma_path: str | None) -> dict:
        """Diagnose a configured index without loading its documents."""
        if not curated_chroma_path:
            return {
                "status": "disabled",
                "reason": "missing",
                "message": "文献 RAG 未配置，规划可继续。",
                "index_version": "",
                "collections": [],
            }
        try:
            manifest, _, _, _ = validate_rag_index(curated_chroma_path)
        except RAGLoadError as exc:
            return {
                "status": "degraded",
                "reason": exc.reason,
                "message": f"文献 RAG 降级 [{exc.reason}]，规划可继续。",
                "index_version": "",
                "collections": [],
            }
        return {
            "status": "ready",
            "reason": "",
            "message": "文献 RAG 已加载。",
            "index_version": manifest["index_version"],
            "collections": list(REQUIRED_DOMAINS),
        }

    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        if request.purpose not in PURPOSE_DOMAINS or not request.query.strip():
            raise ValueError("valid retrieval purpose and nonempty query are required")
        if request.top_k <= 0 or request.candidate_k <= 0:
            raise ValueError("top_k and candidate_k must be positive")
        request = replace(request, knowledge_policy=KNOWLEDGE_POLICY_GENERIC_ONLY)
        if self._retriever is None:
            status = "disabled" if self._rag_status["status"] == "disabled" else "unavailable"
            return RetrievalResponse(status, request, (), reason=self._rag_status["reason"])
        try:
            response = self._retriever.retrieve(request)
            # Independently recheck the public boundary, including custom retrievers.
            if response.results:
                reviews = SourceReviews(self.source_review_manifest)
                filtered = tuple(result for result in response.results
                                 if reviews.match(asdict(result), result.text))
                if len(filtered) != len(response.results):
                    response = replace(
                        response,
                        status="ok" if filtered else "insufficient",
                        results=filtered,
                        reason="provenance_filtered" if not filtered else response.reason,
                    )
            self.retrieval_audit.append({
                "knowledge_policy": request.knowledge_policy,
                "purpose": request.purpose,
                "sources": [{"source_id": item.source_id, "source_path": item.source_path,
                             "chunk_id": item.chunk_id, "source_type": item.source_type,
                             "evidence_kind": item.evidence_kind,
                             "content_hash": item.content_hash or content_fingerprint(item.text)}
                            for item in response.results],
            })
            return response
        except Exception:
            # Backend errors may contain paths or credentials. Preserve the
            # failure category without presenting it as a successful refusal.
            return RetrievalResponse("unavailable", request, (), reason="query_failed")


def prepare_planning_knowledge(run_dir, analysis_context, references="", *, append_references=False):
    """Bind both planning entry points to the run's index, ledger and RAG configuration."""
    import config as cfg
    from .memory import Memory

    run_dir = Path(run_dir)
    warnings = []
    resources = {"knowledge_policy": KNOWLEDGE_POLICY_GENERIC_ONLY, "analysis_context": analysis_context,
                 "curated_chroma_path": "", "source_review_manifest": ""}
    try:
        resources = (cfg.read_run_knowledge_context(run_dir)
                     if (run_dir / "knowledge_policy.json").is_file()
                     else cfg.knowledge_context(analysis_context=analysis_context))
        runtime_index = cfg.prepare_knowledge_index(resources["curated_chroma_path"])
        kb = KnowledgeBase(run_dir=run_dir, curated_chroma_path=runtime_index,
                           tool_catalog_path=cfg.MOA_TOOL_CATALOG_PATH,
                           source_review_manifest=resources["source_review_manifest"])
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, ImportError) as exc:
        kb = KnowledgeBase(run_dir=run_dir)
        warnings.append(f"文献知识不可用，继续基础规划（{type(exc).__name__}）")
    try:
        prepare_run_knowledge(run_dir, references=references, append_references=append_references)
        resources["run_skill_index"] = str(run_dir / INDEX_FILE)
    except (OSError, ValueError, TypeError) as exc:
        warnings.append(f"运行知识索引不可用（{type(exc).__name__}）")
    try:
        memory = Memory()
    except (OSError, ValueError) as exc:
        warnings.append(f"历史会话不可用（{type(exc).__name__}）")
        memory = Memory(isolated=True)
    return kb, memory, resources, warnings


def planning_knowledge_snapshot(kb, memory, resources, warnings):
    try:
        allowed_skills = kb.available_skills()
    except (OSError, ValueError) as exc:
        allowed_skills = []
        warnings = [*warnings, f"流程技能索引不可读（{type(exc).__name__}）"]
    source_keys = ("source_id", "source_path", "chunk_id", "source_type", "evidence_kind", "content_hash")
    audit = []
    for row in kb.retrieval_audit:
        sources = [{key: source[key] for key in source_keys if key in source}
                   for source in row.get("sources", [])]
        audit.append({"knowledge_policy": row["knowledge_policy"], "purpose": row["purpose"], "sources": sources})
    return {**resources, "allowed_skills": allowed_skills, "warnings": warnings,
            "memory_isolated": memory.isolated, "retrieval_audit": audit}


def save_planning_knowledge(run_dir, kb, memory, resources, warnings):
    from .knowledge_service import write_knowledge_context

    write_knowledge_context(run_dir, planning_knowledge_snapshot(kb, memory, resources, warnings))
