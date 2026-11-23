import json
import os
import re
from dataclasses import asdict, replace
from typing import List, Optional

from .embedding import NGramEmbedding
from .source_review import content_fingerprint, is_reviewed_generic_source
from .retrieval import (
    KNOWLEDGE_POLICY_GENERIC_ONLY,
    KNOWLEDGE_POLICY_LEGACY,
    PURPOSE_DOMAINS,
    REQUIRED_DOMAINS,
    HybridRetriever,
    RAGLoadError,
    RetrievalRequest,
    RetrievalResponse,
    load_stage_tools,
    normalize_knowledge_policy,
    validate_rag_index,
)

try:
    import chromadb
    _HAS_CHROMA = True
except Exception:
    _HAS_CHROMA = False


def _load_workflows(path: str) -> List[dict]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _workflow_review_text(workflow: dict) -> str:
    """Canonical template body; inline review/hash claims cannot grant access."""
    body = {key: value for key, value in workflow.items() if key not in {
        "content_hash", "review_status", "reviewed", "application_free",
    }}
    return json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _frontmatter_list(text: str, key: str) -> List[str]:
    """取 frontmatter 中某个 YAML 列表键的条目（如 ``metadata.keywords`` 下的 ``- xxx``）。

    这是 skill 作者为"触发"而显式声明的词表，比从 description 散文里切出的片段可靠：
    散文片段（"关联"、"氨基酸"、"等级判别"）几乎任何同类目标都会命中。
    """
    frontmatter = re.match(r"^---\s*\n(.*?)\n---", text.lstrip("\ufeff"), re.S)
    if not frontmatter:
        return []
    items: List[str] = []
    collecting = False
    for line in frontmatter.group(1).splitlines():
        stripped = line.strip()
        if re.match(rf"^\s*{re.escape(key)}:\s*$", line):
            collecting = True
            continue
        if not collecting:
            continue
        if not stripped:
            continue
        if not stripped.startswith("-"):
            collecting = False
            continue
        value = re.sub(r"^[\s\-*•·]+", "", stripped).strip()
        if len(value) >= 2:
            items.append(value)
    return list(dict.fromkeys(items))


def parse_skill_md(path: str) -> dict | None:
    """解析技能 SKILL.md，返回可检索的正文和轻量 frontmatter 元数据。"""
    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except Exception:
        return None
    if not text.strip():
        return None
    name = os.path.basename(os.path.dirname(path))
    metadata: dict[str, str] = {}
    frontmatter = re.match(r"^---\s*\n(.*?)\n---", text.lstrip("\ufeff"), re.S)
    if frontmatter:
        metadata_section = False
        for line in frontmatter.group(1).splitlines():
            if re.match(r"^metadata:\s*$", line):
                metadata_section = True
                continue
            nested = re.match(r"^\s{2,}([A-Za-z_][A-Za-z0-9_-]*):\s*(.+?)\s*$", line)
            if metadata_section and nested:
                metadata[nested.group(1).strip().lower()] = nested.group(2).strip().strip("'\"")
                continue
            metadata_section = False
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.+?)\s*$", line)
            if match:
                metadata[match.group(1).strip().lower()] = match.group(2).strip().strip("'\"")
    desc = ""
    # 折叠标量 `description: >` 只含其后的缩进行；终止在"回到顶层键"（如 metadata:），
    # 不能用 `\n---`——那会把整个 metadata 块一并吞进 description。
    m = re.search(r"description:\s*>\s*\n((?:[ \t]+.*(?:\n|$))*)", text)
    if m:
        desc = m.group(1).strip()
    # 从 description 提取触发词(中文逗号/顿号/分号/换行分隔的词或短语)
    keywords = [
        cleaned
        for k in re.split(r"[，,。、；;\n]+", desc)
        if len(cleaned := re.sub(r"^[\s\-*•·]+", "", k).strip()) >= 2
    ]
    # 作者显式声明的触发词（frontmatter metadata.keywords）
    declared_keywords = _frontmatter_list(text, "keywords")
    # 主标题行
    title = ""
    m = re.search(r"^#\s+(.+)$", text, re.M)
    if m:
        title = m.group(1).strip()
    return {
        "name": name,
        "title": title or name,
        "description": desc,
        "keywords": keywords,
        "declared_keywords": declared_keywords,
        "metadata": metadata,
        "source_path": str(path),
        "body": text,
    }


class SkillLibrary:
    """文献流程技能库：读取 metab_agent/skills/<分支>/<文献>/SKILL.md。

    每个 skill 是一篇文献沉淀出的完整分析流水线(平台 + 工具 + 参数 + 出图清单)。
    作为规划参考：抽出流程总览/工具链/参数/出图清单的精华，不做主框架。

    ``generic_only`` 策略下只保留声明为通用工具/方法来源的 skill；论文派生、
    混合或来源未声明的 skill 一律不进入检索（fail closed）。
    """

    def __init__(self, root: str, *, knowledge_policy: str = KNOWLEDGE_POLICY_LEGACY,
                 source_review_manifest: str | None = None):
        self.root = root
        self.source_review_manifest = source_review_manifest
        self._knowledge_policy = normalize_knowledge_policy(knowledge_policy)
        self.skills: dict[str, dict] = {}
        self._scan()

    def _scan(self):
        if not os.path.isdir(self.root):
            return
        for dirpath, _, files in os.walk(self.root):
            if "SKILL.md" in files:
                sk = parse_skill_md(os.path.join(dirpath, "SKILL.md"))
                if sk and self._allowed(sk):
                    self.skills[sk["name"]] = sk

    def _allowed(self, sk: dict) -> bool:
        """Whether a skill may be retrieved under the active knowledge policy.

        Under ``generic_only`` the skill's own name is folded into the
        provenance metadata so an application directory name cannot hide behind
        a generic-looking frontmatter class label.
        """
        if self._knowledge_policy != KNOWLEDGE_POLICY_GENERIC_ONLY:
            return True
        metadata = dict(sk.get("metadata") or {})
        if sk.get("name"):
            metadata.setdefault("name", sk["name"])
        metadata["source_path"] = sk.get("source_path") or metadata.get("source_path", "")
        return is_reviewed_generic_source(metadata, sk.get("body", ""),
                                          manifest_path=self.source_review_manifest)

    def rank(self, query: str, top_k: int = 3) -> List[tuple[int, int, dict]]:
        """返回 ``[(score, declared_hits, skill), ...]`` 降序，供调用方判断证据强弱。

        作者声明的触发词（``metadata.keywords``）按高权重计分；description/name/title/
        metadata 的松散 token 命中按低权重计分。二者分开是因为散文 token 命中几乎
        任何同类目标（"氨基酸"、"关联"），不足以说明"这篇就是本次任务"。
        """
        lowered = (query or "").lower()
        tokens = [t for t in re.split(r"[\s,，。、/;；()（）\-]+", lowered)
                  if len(t) >= 2]
        scored: List[tuple[int, int, dict]] = []
        for sk in self.skills.values():
            if not self._allowed(sk):
                continue
            required_terms = _frontmatter_list(sk.get("body", ""), "activation_terms")
            if required_terms and not any(term.casefold() in lowered for term in required_terms):
                continue
            declared_hits = sum(
                1 for kw in (sk.get("declared_keywords") or [])
                if str(kw).strip().lower() and str(kw).strip().lower() in lowered
            )
            text = " ".join([sk["description"].lower(), sk["name"].lower(),
                             sk["title"].lower(), " ".join(sk.get("metadata", {}).values()).lower()])
            loose = sum(1 for t in tokens if t in text)
            score = 5 * declared_hits + loose
            if score > 0:
                scored.append((score, declared_hits, sk))
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[:top_k]

    def search(self, query: str, top_k: int = 3) -> List[dict]:
        """按关键词命中选择最相关文献流水线技能。"""
        return [sk for _score, _declared, sk in self.rank(query, top_k)]

    def enabled_names(self) -> List[str]:
        """Names of skills admissible under the active knowledge policy."""
        return sorted(sk["name"] for sk in self.skills.values() if self._allowed(sk))

    # ---------------- 精华抽取 ----------------
    _KEEP_SECTIONS = ("流程总览", "全程工具链", "出图清单", "关键注意", "步骤详解")

    def _essence(self, sk: dict, max_chars: int = 900) -> str:
        """抽取 skill 关键区块（流程总览/工具链表/步骤详解中的具体参数），压缩成精华。"""
        # Candidate summaries prioritize applicability and evidence boundaries.
        # Selected skills are already loaded in full by Planner.
        body = re.sub(r"\A\ufeff?---\s*\n.*?\n---\s*", "", sk["body"], flags=re.S)
        sections = re.split(r"(?=^#{1,3} )", body, flags=re.M)
        priority = ("适用", "边界", "排除", "前置", "验证", "证据", "局限",
                    "applicab", "boundar", "prerequisite", "validation", "limitation")
        chosen = [part.strip() for part in sections
                  if any(word in part.split("\n", 1)[0].casefold() for word in priority)]
        lead = str(sk.get("description") or sk.get("title") or sk["name"])
        if not chosen:
            chosen = [part.strip() for part in sections
                      if any(word in part.split("\n", 1)[0] for word in self._KEEP_SECTIONS)]
        section_budget = max(80, (max_chars - min(len(lead), 180) - 30) // max(1, len(chosen)))
        text = "\n\n".join([lead[:180], *[part[:section_budget] for part in chosen]])
        return text if len(text) <= max_chars else text[:max_chars] + "\n…[选中后读取全文]"

    def as_reference(self, query: str) -> str:
        """返回命中的多个 skill 的精简参考（供整合，非主框架）。"""
        hits = self.search(query)
        if not hits:
            return ""
        blocks = ["参考文献流程（来自技能库，供整合参考；仅为日常做法，非强制流程）:"]
        for sk in hits:
            blocks.append(f"[Skill: {sk['name']}]\n{self._essence(sk)}")
        return "\n\n".join(blocks)


class KnowledgeBase:
    """多源知识检索：
    - 文献 RAG（多 collection）：应用文献 lit_app（实际方法+参数）、方法流程文献 lit_wf（步骤作用与选择）
    - 内置 JSON 工作流模板（兜底，每个模板标注可用软件/工具）

    ``generic_only`` 是强制策略：它同时约束 RAG、技能库、模板和直达检索，
    任何调用方传入的较弱 request 策略都不会削弱它。
    """

    def __init__(self, workflows_path: str, chroma_path: Optional[str] = None,
                 collections: Optional[dict] = None,
                 skills_dir: Optional[str] = None,
                 curated_chroma_path: Optional[str] = None,
                 tool_catalog_path: Optional[str] = None,
                 knowledge_policy: str = KNOWLEDGE_POLICY_LEGACY,
                 source_review_manifest: str | None = None):
        self._knowledge_policy = normalize_knowledge_policy(knowledge_policy)
        self.source_review_manifest = source_review_manifest
        loaded_workflows = _load_workflows(workflows_path)
        if self._knowledge_policy == KNOWLEDGE_POLICY_GENERIC_ONLY:
            # Drop contaminated/ambiguous templates at storage time so direct
            # ``workflows`` access cannot bypass the policy either.
            loaded_workflows = [
                workflow for workflow in loaded_workflows
                if is_reviewed_generic_source(workflow, _workflow_review_text(workflow),
                                              manifest_path=self.source_review_manifest)
            ]
        self.workflows = loaded_workflows
        # 默认找 <项目根>/skills（与 main.py 的 data 布局一致）
        if skills_dir is None:
            root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            default_skills = os.path.join(root, "skills")
            skills_dir = default_skills if os.path.isdir(default_skills) else None
        self._redis = (SkillLibrary(skills_dir, knowledge_policy=self._knowledge_policy,
                                    source_review_manifest=source_review_manifest)
                       if skills_dir else None)
        self._chroma_path = chroma_path
        self._collections = collections or {}
        self._chroma_cols: dict[str, object] = {}
        self._retriever = None
        self._rag_status = {
            "status": "disabled",
            "reason": "missing",
            "message": "文献 RAG 未配置；继续使用内置模板。",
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
                    "message": f"文献 RAG 降级 [{exc.reason}]；继续使用内置模板。",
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
        if not self.generic_only and chroma_path and _HAS_CHROMA and self._has_store():
            client = chromadb.PersistentClient(path=chroma_path)
            for label, name in self._collections.items():
                try:
                    self._chroma_cols[label] = client.get_collection(
                        name, embedding_function=NGramEmbedding())
                except Exception:
                    self._chroma_cols[label] = None

    def _has_store(self) -> bool:
        return bool(self._chroma_path) and os.path.isdir(self._chroma_path)

    def knowledge_policy(self) -> str:
        """Active knowledge provenance policy (``legacy`` by default)."""
        return self._knowledge_policy

    @property
    def generic_only(self) -> bool:
        return self._knowledge_policy == KNOWLEDGE_POLICY_GENERIC_ONLY

    def _effective_policy(self, request_policy: str) -> str:
        """Monotonic policy: generic-only is never weakened by a request.

        The request default is ``legacy``; a direct caller that does not set the
        policy must still be constrained by a generic-only KnowledgeBase.
        """
        requested = normalize_knowledge_policy(request_policy)
        if (self._knowledge_policy == KNOWLEDGE_POLICY_GENERIC_ONLY
                or requested == KNOWLEDGE_POLICY_GENERIC_ONLY):
            return KNOWLEDGE_POLICY_GENERIC_ONLY
        return KNOWLEDGE_POLICY_LEGACY

    def rag_status(self) -> dict:
        """Return a stable, secret-free diagnosis of the versioned RAG runtime."""
        return dict(self._rag_status)

    @staticmethod
    def inspect_rag(curated_chroma_path: Optional[str]) -> dict:
        """Diagnose a configured index without loading its documents."""
        if not curated_chroma_path:
            return {
                "status": "disabled",
                "reason": "missing",
                "message": "文献 RAG 未配置；继续使用内置模板。",
                "index_version": "",
                "collections": [],
            }
        try:
            manifest, _, _, _ = validate_rag_index(curated_chroma_path)
        except RAGLoadError as exc:
            return {
                "status": "degraded",
                "reason": exc.reason,
                "message": f"文献 RAG 降级 [{exc.reason}]；继续使用内置模板。",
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

    # ---------------- 文献 RAG ----------------
    def retrieve(self, request: RetrievalRequest) -> RetrievalResponse:
        if request.purpose not in PURPOSE_DOMAINS or not request.query.strip():
            raise ValueError("valid retrieval purpose and nonempty query are required")
        if request.top_k <= 0 or request.candidate_k <= 0:
            raise ValueError("top_k and candidate_k must be positive")
        # Force the KnowledgeBase's policy onto the request; direct calls that
        # rely on the legacy request default must not bypass generic-only.
        effective = self._effective_policy(request.knowledge_policy)
        if effective != request.knowledge_policy:
            request = replace(request, knowledge_policy=effective)
        if self._retriever is None:
            status = "disabled" if self._rag_status["status"] == "disabled" else "unavailable"
            return RetrievalResponse(status, request, (), reason=self._rag_status["reason"])
        try:
            response = self._retriever.retrieve(request)
            # Keep the boundary at the public KnowledgeBase entry point as a
            # second line of defence.  A custom/legacy retriever (or a caller
            # replacing ``_retriever`` in an integration) must not be able to
            # return application, mixed or unknown evidence merely because the
            # request happened to carry a generic-only policy.
            if effective == KNOWLEDGE_POLICY_GENERIC_ONLY and response.results:
                filtered = tuple(
                    result for result in response.results
                    if is_reviewed_generic_source(asdict(result), result.text,
                                                  manifest_path=self.source_review_manifest)
                )
                if len(filtered) != len(response.results):
                    response = replace(
                        response,
                        status="ok" if filtered else "insufficient",
                        results=filtered,
                        reason="provenance_filtered" if not filtered else response.reason,
                    )
            if not hasattr(self, "retrieval_audit"):
                self.retrieval_audit = []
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

    @staticmethod
    def _format_response(response: RetrievalResponse) -> str:
        blocks = []
        for result in response.results:
            blocks.append(
                f"- chunk_id={result.chunk_id} [{result.source_id}] {result.title}\n"
                f"  来源: {result.source_path} | 整理启发分（非科学可信度）: {result.quality_score}/100\n"
                f"  {result.text.strip()[:600]}"
            )
        return "\n\n".join(blocks)

    def search_collection(self, label: str, query: str, top_k: int = 3) -> str:
        """Query a legacy chroma collection.

        These collections carry no per-entry provenance, so under
        ``generic_only`` they cannot be proven clean and always fail closed.
        """
        if self.generic_only:
            return ""
        col = self._chroma_cols.get(label)
        if not col:
            return ""
        try:
            r = col.query(query_texts=[query], n_results=top_k)
        except Exception:
            return ""
        blocks = []
        for doc, meta in zip(r["documents"][0], r["metadatas"][0]):
            title = (meta or {}).get("title", "")
            blocks.append(f"- [{meta.get('pmcid', '')}] {title}\n  {doc.strip()[:600]}")
        return "\n\n".join(blocks)

    def search_literature(self, query: str) -> str:
        """合并检索应用库 + 方法库，分别取 top_k。

        ``generic_only`` 下把策略传给 RAG，逐条按来源类别过滤；缺少可确认
        来源元数据的旧 chroma collection 无法证明干净，直接不检索（fail closed）。
        """
        if self._retriever is not None:
            workflow = self.retrieve(RetrievalRequest(
                purpose="workflow", query=query, top_k=3,
                knowledge_policy=self._knowledge_policy,
            ))
            method = self.retrieve(RetrievalRequest(
                purpose="method", query=query, top_k=3,
                knowledge_policy=self._knowledge_policy,
            ))
            parts = []
            if workflow.results:
                parts.append("方法流程文献（各步骤的作用与选择依据）:\n" + self._format_response(workflow))
            if method.results:
                parts.append("实际应用与方法文献（工具、参数和质量控制）:\n" + self._format_response(method))
            return "\n\n".join(parts)
        if self.generic_only:
            # The legacy chroma collections carry no per-entry provenance, so
            # they cannot be proven generic. Fail closed instead of guessing.
            return ""
        parts = []
        app = self.search_collection("application", query, top_k=3)
        if app:
            parts.append(f"实际应用文献（真实方法与具体参数）:\n{app}")
        wf = self.search_collection("workflow", query, top_k=3)
        if wf:
            parts.append(f"方法流程文献（各步骤的作用与选择依据）:\n{wf}")
        return "\n\n".join(parts)

    # ---------------- 内置模板兜底 ----------------
    def _score(self, workflow: dict, tokens: List[str]) -> int:
        text = (workflow.get("name", "") + " " + workflow.get("description", "")
                + " " + " ".join(workflow.get("keywords", [])) + " "
                + " ".join(workflow.get("domains", []))).lower()
        return sum(1 for t in tokens if t in text)

    def search_templates(self, query: str, top_k: int = 3) -> List[dict]:
        tokens = [t for t in re.split(r"[\s,，。、/;；()（）\-]+", query.lower()) if len(t) >= 2]
        # ``workflows`` remains a public compatibility attribute.  Re-check at
        # retrieval time so callers cannot append an untrusted template after
        # initialization and bypass generic-only admission.
        workflows = [
            workflow for workflow in self.workflows
            if self._knowledge_policy != KNOWLEDGE_POLICY_GENERIC_ONLY
            or is_reviewed_generic_source(workflow, _workflow_review_text(workflow),
                                              manifest_path=self.source_review_manifest)
        ]
        scored = sorted(workflows, key=lambda w: self._score(w, tokens), reverse=True)
        hits = [w for w in scored if self._score(w, tokens) > 0]
        return (hits or scored)[:top_k]

    def as_templates_context(self, query: str) -> str:
        results = self.search_templates(query)
        if not results:
            return "（无匹配模板）"
        blocks = []
        for w in results:
            names = ", ".join(w.get("known_tools", []) or [])
            blocks.append(
                f"- 流程: {w.get('name', '')}\n"
                f"  适用: {w.get('domains', [])}\n"
                f"  描述: {w.get('description', '')}\n"
                f"  步骤: {w.get('steps', [])}\n"
                f"  对应软件/工具(可做成执行单元): {names}"
            )
            # 附上每个工具的执行单元定义(输入/输出/参数)
            units = w.get("tool_units", {})
            if units:
                unit_lines = []
                for tname, u in units.items():
                    ins = ", ".join(i.get("name", "") for i in u.get("inputs", []))
                    outs = ", ".join(o.get("name", "") for o in u.get("outputs", []))
                    ps = "; ".join(f"{p.get('name','')}={p.get('default','')}" for p in u.get("params", []))
                    skill = u.get('skill', '')
                    unit_lines.append(
                        f"      - {tname} [作用: {u.get('role','')}]\n"
                        f"        输入: {ins or '-'} | 输出: {outs or '-'}\n"
                        f"        参数: {ps or '-'}\n"
                        f"        技能文档: {skill or '-'}"
                    )
                blocks.append("  执行单元定义:\n" + "\n".join(unit_lines))
        return "\n".join(blocks)

    def search_param_kb(self, query: str, top_k: int = 3) -> str:
        if self._retriever is not None:
            response = self.retrieve(RetrievalRequest(
                purpose="parameter", query=query, top_k=top_k,
                knowledge_policy=self._knowledge_policy,
            ))
            return self._format_response(response)
        if self.generic_only:
            # The legacy param_kb collection has no per-entry provenance; fail
            # closed instead of assuming tool-parameter rows are generic.
            return ""
        col = self._chroma_cols.get("param_kb")
        if not col:
            return ""
        try:
            r = col.query(query_texts=[query], n_results=top_k)
        except Exception:
            return ""
        rows = []
        for doc, meta in zip(r["documents"][0], r["metadatas"][0]):
            tool = (meta or {}).get("tool", "")
            param = (meta or {}).get("param", "")
            rows.append(f"- [{tool}/{param}] {doc.strip()[:400]}")
        return "\n".join(rows)

    # ---------------- 对外统一 ----------------
    def as_prompt_context(self, query: str, goal: str = "", data_desc: str = "") -> str:
        """整合多源知识为规划上下文。

        主框架 = 内置工作流模板(兜底，保证流程骨架可用)；
        参考   = 技能库精华(多篇文献流程) + 文献 RAG + 参数依据，
        最后统一按用户输入的数据描述与目标标注，让 LLM 整合而非照搬。
        """
        parts = []
        # 素材1：内置工作流模板(通用骨架，作参考原料之一，不限定为唯一框架)
        parts.append(f"内置工作流模板（通用骨架，作参考原料之一）:\n{self.as_templates_context(query)}")
        # 素材2：技能库精华(多篇文献流程)
        if self._redis:
            sk = self._redis.as_reference(query)
            if sk:
                parts.append(sk)
        # 素材3：RAG 文献
        lit = self.search_literature(query)
        if lit:
            parts.append(f"文献知识（来自 PubMed 代谢组学文献 RAG）:\n{lit}")
        # 素材4：参数依据
        pk = self.search_param_kb(query)
        if pk:
            parts.append(f"工具参数方法学依据（用 <tool>/<param> 标注）:\n{pk}")
        # 定制指示
        parts.append(
            "以上均为**参考素材**，不是可选项：请综合这些素材，结合本次用户的数据与目的"
            f"（数据: {data_desc or '(用户未说明)'}；目标: {goal or query}），"
            "设计一套**量身定制**的分析计划。不要原样套用任何模板、技能或单篇文献；"
            "吸收技能/文献中的工具、参数与出图思路，针对该数据重组、裁剪、补全，"
            "使每一步都贴合输入数据与目标。\n"
            "规划顺序不是固定三段式，而应**由数据形态决定**：\n"
            "- 输入是原始/已转换谱数据(mzML/供应商目录/未峰检测)：需要预处理/峰检测/特征提取这一步；\n"
            "- 输入已是峰表/矩阵/已注释表格：跳过原始预处理，直接从读表→归一化→统计开始；\n"
            "- 只有谱库(MSP/MGF/SDF)：作为注释/匹配库使用，不虚构『峰检测』等无关步骤；\n"
            "- 只有分组/元数据表：它只是设计信息，不是可独立分析的步骤。\n"
            "每一步都应是该数据下确实需要的动作，宁可步骤少而准，不要为了凑模板而多加不必要步骤。"
        )
        return "\n\n".join(parts)

    def available_collections(self) -> List[str]:
        values = [k for k, v in self._chroma_cols.items() if v is not None]
        if self._retriever is not None:
            values.extend(["v2:workflow", "v2:method_param", "v2:figure_report"])
        return values

    def has_literature(self) -> bool:
        return self._retriever is not None or any(v is not None for v in self._chroma_cols.values())

    def has_curated(self) -> bool:
        return self._retriever is not None

    def available_skills(self) -> List[str]:
        if not self._redis:
            return []
        return self._redis.enabled_names()
