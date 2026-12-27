"""生物学解释的证据包：结果事实 + 本地知识 + 在线文献摘要（缓存到运行目录，可离线复现）。

模式由 ``MASSAGENT_BIO_RAG`` 控制：
- ``online``（默认）：EuropePMC 检索，失败时 PubMed；每条查询的响应写入缓存。
- ``offline``：只读缓存，不联网；同一结果目录重跑得到相同证据。
- ``off``：只用结果事实、知识卡片与 KEGG 本地表。
``knowledge_policy.json`` 的 ``analysis_context == benchmark_blind`` 时只保留通用方法卡片与 KEGG。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

from src.paper_search import EPMC_URL, clean as _clean, parse_records
from web_frontend.backend.agent_c.bio_knowledge import (
    detect_matrices,
    knowledge_warnings,
    kegg_membership,
    match_cards,
    normalize_name,
)
from web_frontend.backend.agent_c.bio_targets import build_bio_targets


ESEARCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
EFETCH_URL = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
EVIDENCE_DIRNAME = "bio_evidence"
PAGE_SIZE = 8
PER_QUERY_KEEP = 3
MAX_LITERATURE = 30
_STOP = {
    "the", "and", "of", "in", "a", "an", "to", "for", "with", "by", "on", "or", "as", "at", "is", "are",
    "was", "were", "be", "this", "that", "from", "its", "their", "which", "these", "than", "also",
}
_STEREO_DISPLAY = re.compile(r"^(?:\([+\-±]\)-|\(\s*[RSrs]\s*\)-|DL-|dl-|[LD]-)+")


def resolve_mode(results_dir: str | Path, mode: str | None = None) -> str:
    chosen = (mode or os.getenv("MASSAGENT_BIO_RAG") or "online").strip().lower()
    aliases = {"off": "off", "none": "off", "disabled": "off",
               "online": "online", "offline": "offline"}
    if chosen not in aliases:
        chosen = "online"
    try:
        policy = json.loads((Path(results_dir) / "knowledge_policy.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        policy = {}
    requested = policy.get("bio_rag_mode") or policy.get("literature_mode")
    if isinstance(requested, str) and not mode and not os.getenv("MASSAGENT_BIO_RAG"):
        chosen = requested.strip().lower()
    if chosen in {"generic_only", "benchmark_blind"}:
        # Historical policy values are recorded as warnings by the caller. They no
        # longer silently change the evidence contract.
        return "offline" if chosen == "benchmark_blind" else "off"
    return aliases.get(chosen, "online")


# ---------------------------------------------------------------- HTTP clients
_NCBI_LOCK = threading.Lock()
_NCBI_LAST = [0.0]
_NCBI_INTERVAL = 0.4  # E-utilities allow 3 requests/s without an API key


def _get(url: str, params: dict[str, Any], timeout: float) -> bytes:
    full = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(full, headers={"User-Agent": "MassAgent-C/1.0 (bio interpretation)"})
    ncbi = "ncbi.nlm.nih.gov" in url
    for attempt in range(3):
        if ncbi:
            with _NCBI_LOCK:
                wait = _NCBI_LAST[0] + _NCBI_INTERVAL - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                _NCBI_LAST[0] = time.monotonic()
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code != 429 or attempt == 2:
                raise
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("unreachable")


def search_europepmc(query: str, *, page_size: int = PAGE_SIZE, timeout: float = 20.0) -> list[dict[str, Any]]:
    data = json.loads(_get(EPMC_URL, {
        "query": query, "format": "json", "pageSize": page_size, "resultType": "core",
    }, timeout))
    return parse_records(data)


def search_pubmed(query: str, *, retmax: int = PAGE_SIZE, timeout: float = 20.0) -> list[dict[str, Any]]:
    ids = json.loads(_get(ESEARCH_URL, {
        "db": "pubmed", "term": query, "retmax": retmax, "retmode": "json",
    }, timeout)).get("esearchresult", {}).get("idlist") or []
    if not ids:
        return []
    root = ET.fromstring(_get(EFETCH_URL, {"db": "pubmed", "id": ",".join(ids), "retmode": "xml"}, timeout))
    out = []
    for art in root.findall(".//PubmedArticle"):
        # Only the article's own nodes: PubmedData/ReferenceList also carries cited papers' DOIs.
        article = art.find("MedlineCitation/Article")
        if article is None:
            continue
        abstract = " ".join(_clean("".join(t.itertext())) for t in article.findall("Abstract/AbstractText"))
        if not abstract:
            continue
        doi = ""
        for aid in art.findall("PubmedData/ArticleIdList/ArticleId"):
            if aid.get("IdType") == "doi":
                doi = (aid.text or "").strip()
        if not doi:
            for loc in article.findall("ELocationID"):
                if loc.get("EIdType") == "doi":
                    doi = (loc.text or "").strip()
        authors = [
            f"{(a.findtext('LastName') or '').strip()} {(a.findtext('Initials') or '').strip()}".strip()
            for a in article.findall("AuthorList/Author")
        ]
        title = article.find("ArticleTitle")
        out.append({
            "pmid": (art.findtext("MedlineCitation/PMID") or "").strip(),
            "doi": doi,
            "title": _clean("".join(title.itertext())) if title is not None else "",
            "abstract": abstract,
            "year": (article.findtext("Journal/JournalIssue/PubDate/Year") or "").strip(),
            "journal": (article.findtext("Journal/ISOAbbreviation") or "").strip(),
            "authors": ", ".join(a for a in authors if a)[:160],
            "source": "pubmed",
        })
    return out


# ---------------------------------------------------------------- queries
def display_name(name: str) -> str:
    return _STEREO_DISPLAY.sub("", str(name or "").strip())


def _phrase_terms(entity: dict[str, Any]) -> list[str]:
    terms = [display_name(entity["name"])]
    for syn in entity.get("synonyms") or []:
        syn = display_name(syn)
        if 3 <= len(syn) <= 48 and normalize_name(syn) not in {normalize_name(t) for t in terms}:
            terms.append(syn)
    for key in ("kegg_id", "inchikey", "pubchem_cid"):
        value = str(entity.get(key) or "").strip()
        if value and value not in terms:
            terms.append(value)
    return terms[:5]


def render_epmc(entity_terms: list[str], matrix_terms: list[str], extra: list[str]) -> str:
    def group(terms: list[str]) -> str:
        return "(" + " OR ".join(f'TITLE:"{t}" OR ABSTRACT:"{t}"' for t in terms) + ")"

    parts = [group(entity_terms)]
    if matrix_terms:
        parts.append(group(matrix_terms))
    parts += [group([t]) for t in extra]
    return " AND ".join(parts) + " AND HAS_ABSTRACT:y"


def render_pubmed(entity_terms: list[str], matrix_terms: list[str], extra: list[str]) -> str:
    def group(terms: list[str]) -> str:
        return "(" + " OR ".join(f'"{t}"[tiab]' for t in terms) + ")"

    parts = [group(entity_terms)]
    if matrix_terms:
        parts.append(group(matrix_terms))
    parts += [group([t]) for t in extra]
    return " AND ".join(parts) + " AND hasabstract"


def build_queries(targets: dict[str, Any], matrices: list[dict[str, Any]]) -> list[dict[str, Any]]:
    matrix_terms: list[str] = []
    for m in matrices:
        for t in m.get("query") or []:
            if t not in matrix_terms:
                matrix_terms.append(t)
    queries = []
    for ent in targets.get("entities") or []:
        terms = _phrase_terms(ent)
        extra = [] if matrix_terms else ["metabolism"]
        queries.append({
            "qid": f"Q{len(queries) + 1}",
            "entity_id": ent["entity_id"],
            "kind": ent["kind"],
            "entity_terms": terms,
            "matrix_terms": matrix_terms,
            "extra_terms": extra,
        })
    if matrix_terms:
        queries.append({
            "qid": f"Q{len(queries) + 1}",
            "entity_id": "",
            "kind": "context",
            "entity_terms": ["metabolomics", "metabolomic", "metabolite profiling"],
            "matrix_terms": matrix_terms,
            "extra_terms": [],
        })
    for q in queries:
        q["epmc"] = render_epmc(q["entity_terms"], q["matrix_terms"], q["extra_terms"])
        q["pubmed"] = render_pubmed(q["entity_terms"], q["matrix_terms"], q["extra_terms"])
    return queries


# ---------------------------------------------------------------- cache + fetch
def _cache_path(cache_dir: Path, query: dict[str, Any]) -> Path:
    digest = hashlib.sha1(query["epmc"].encode("utf-8")).hexdigest()[:16]
    return cache_dir / "queries" / f"{digest}.json"


Fetcher = Callable[[dict[str, Any]], tuple]


def default_fetcher(query: dict[str, Any]) -> tuple[list[dict[str, Any]], str, str]:
    """Return (records, source, fallback_reason)."""
    timeout = float(os.getenv("MASSAGENT_BIO_RAG_TIMEOUT", "20") or 20)
    try:
        return search_europepmc(query["epmc"], timeout=timeout), "europepmc", ""
    except Exception as epmc_error:  # noqa: BLE001 - fall back to PubMed
        try:
            return search_pubmed(query["pubmed"], timeout=timeout), "pubmed", f"europepmc: {epmc_error}"[:200]
        except Exception as pubmed_error:  # noqa: BLE001
            raise RuntimeError(f"europepmc: {epmc_error}; pubmed: {pubmed_error}") from pubmed_error


def fetch_queries(
    queries: list[dict[str, Any]],
    cache_dir: Path,
    *,
    mode: str,
    fetcher: Fetcher | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Return {qid: cached payload}; online writes every response, offline only reads."""
    out: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    todo = []
    for q in queries:
        path = _cache_path(cache_dir, q)
        if path.is_file():
            try:
                out[q["qid"]] = json.loads(path.read_text(encoding="utf-8"))
                continue
            except (OSError, ValueError):
                pass
        if mode == "online":
            todo.append(q)
        else:
            out[q["qid"]] = {"query": q["epmc"], "records": [], "status": "not_cached"}
    if todo:
        fetch = fetcher or default_fetcher

        def run(q: dict[str, Any]) -> tuple[str, dict[str, Any]]:
            try:
                result = fetch(q)
                records, source = result[0], result[1]
                payload = {
                    "query": q["epmc"], "pubmed_query": q["pubmed"], "source": source, "status": "ok",
                    "fetched_at": dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).isoformat(timespec="seconds"),
                    "records": records,
                }
                if len(result) > 2 and result[2]:
                    payload["fallback_reason"] = result[2]
                path = _cache_path(cache_dir, q)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            except Exception as exc:  # noqa: BLE001 - a failed query must not break the report
                payload = {"query": q["epmc"], "records": [], "status": "error", "error": str(exc)[:300]}
            return q["qid"], payload

        workers = max(1, min(4, len(todo)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for qid, payload in pool.map(run, todo):
                out[qid] = payload
                if payload.get("status") == "error":
                    warnings.append(f"文献检索失败 {qid}: {payload.get('error')}")
                time.sleep(0.05)
        fallbacks = [p["fallback_reason"] for p in out.values() if p.get("fallback_reason")]
        if fallbacks:
            warnings.append(f"Europe PMC 不可用，{len(fallbacks)} 个查询改用 PubMed（{fallbacks[0]}）")
    return out, warnings


# ---------------------------------------------------------------- ranking
def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.casefold()) if t not in _STOP and len(t) > 1]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9(])", text) if len(s.strip()) > 20]


def bm25_scores(docs: list[list[str]], query: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    n = len(docs)
    if not n:
        return []
    avg = sum(len(d) for d in docs) / n or 1.0
    df = Counter(t for d in docs for t in set(d))
    scores = []
    for d in docs:
        tf = Counter(d)
        s = 0.0
        for t in set(query):
            if t not in tf:
                continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            s += idf * tf[t] * (k1 + 1) / (tf[t] + k1 * (1 - b + b * len(d) / avg))
        scores.append(s)
    return scores


def _mentions(text: str, terms: list[str]) -> bool:
    norm = " " + normalize_name(text) + " "
    return any(f" {normalize_name(t)} " in norm for t in terms if normalize_name(t))


def rank_records(query: dict[str, Any], records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Admit records whose title/abstract mention the entity (and matrix), then BM25-rank sentences."""
    admitted = []
    for rec in records:
        blob = f"{rec.get('title', '')} {rec.get('abstract', '')}"
        if not _mentions(blob, query["entity_terms"]):
            continue
        if query["matrix_terms"] and not _mentions(blob, query["matrix_terms"]):
            continue
        admitted.append(rec)
    if not admitted:
        return []
    q_tokens = _tokens(" ".join(query["entity_terms"] + query["matrix_terms"] + query["extra_terms"]))
    sents = [(i, s) for i, rec in enumerate(admitted) for s in _sentences(rec["abstract"])]
    scores = bm25_scores([_tokens(s) for _, s in sents], q_tokens)
    best: dict[int, list[tuple[float, str]]] = {}
    for (i, s), sc in zip(sents, scores):
        bonus = 1.0 if _mentions(s, query["entity_terms"]) else 0.0
        best.setdefault(i, []).append((sc + bonus, s))
    ranked = []
    for i, rec in enumerate(admitted):
        top = sorted(best.get(i, []), key=lambda x: -x[0])[:2]
        title_bonus = 1.5 if _mentions(rec.get("title", ""), query["entity_terms"]) else 0.0
        snippet = " … ".join(s for _, s in top)[:600] or rec["abstract"][:400]
        ranked.append({**rec, "score": round((top[0][0] if top else 0.0) + title_bonus, 4), "snippet": snippet})
    ranked.sort(key=lambda r: (-r["score"], r.get("pmid") or r.get("doi") or r.get("title")))
    return ranked[:PER_QUERY_KEEP]


# ---------------------------------------------------------------- evidence pack
def _record_key(rec: dict[str, Any]) -> str:
    return (rec.get("pmid") or rec.get("doi") or normalize_name(rec.get("title", ""))).casefold()


def _fingerprint(pack: dict[str, Any]) -> str:
    core = {k: pack.get(k) for k in ("objective", "result_facts", "cards", "kegg", "literature", "identity_status",
                                    "pathway_graphs", "annotation_candidates", "annotation_conflicts",
                                    "statistics_status", "pathway_comparisons", "enrichment_outcomes")}
    return hashlib.sha256(json.dumps(core, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def study_text(plan: dict[str, Any] | None, goal_text: str = "") -> str:
    plan = plan or {}
    return "\n".join(str(plan.get(k) or "") for k in ("objective", "title", "goal")) + "\n" + (goal_text or "")


def build_bio_evidence(
    results_dir: str | Path,
    out_dir: str | Path,
    *,
    plan: dict[str, Any] | None = None,
    goal_text: str = "",
    metadata_csv: str | Path | None = None,
    mode: str | None = None,
    fetcher: Fetcher | None = None,
    snapshot: dict[str, Any] | None = None,
    reference_records: list[dict[str, Any]] | None = None,
    inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Assemble R/C/K/L evidence and write ``bio_evidence/bio_evidence.json``."""
    results = Path(results_dir)
    evidence_dir = Path(out_dir) / EVIDENCE_DIRNAME
    evidence_dir.mkdir(parents=True, exist_ok=True)
    mode_eff = resolve_mode(results, mode)
    targets = build_bio_targets(results, metadata_csv=metadata_csv, snapshot=snapshot, inventory=inventory)
    matrices = detect_matrices(study_text(plan, goal_text))
    no_identity = targets["identity_status"] == "no_identity"
    entities = targets["entities"]
    warnings: list[str] = list(knowledge_warnings())
    policy_path = results / "knowledge_policy.json"
    if policy_path.is_file():
        try:
            policy = json.loads(policy_path.read_text(encoding="utf-8"))
            legacy = policy.get("analysis_context")
            if legacy in {"benchmark_blind", "generic_only"}:
                warnings.append(f"旧知识策略 {legacy} 已记录，但不改变新版证据交接")
        except (OSError, ValueError, TypeError):
            warnings.append("knowledge_policy.json 无法读取，使用显式模式")

    if mode_eff == "generic_only":
        cards_raw = [c for c in match_cards(entities, [], has_pathways=bool(targets["pathways"]))
                     if c["matrix"] == "*"]
    else:
        cards_raw = match_cards(entities, matrices, has_pathways=bool(targets["pathways"]),
                                context_only=no_identity)
    cards = []
    for i, card in enumerate(cards_raw, 1):
        cards.append({
            "id": f"C{i}",
            "card_id": card["card_id"],
            "statement": card["statement_zh"],
            "evidence_quote": card.get("evidence_quote", ""),
            "refs": card["refs"],
            "matched_entities": card["matched_entities"],
            "role": card["role"],
            "reviewed": card["reviewed"],
            "file": card["file"],
        })

    kegg = []
    for i, item in enumerate(kegg_membership(entities), 1):
        kegg.append({"id": f"K{i}", **item})

    queries: list[dict[str, Any]] = []
    literature: list[dict[str, Any]] = []
    shared_records = []
    for passage in reference_records or []:
        if not isinstance(passage, dict):
            continue
        title = str(passage.get("title") or "").strip()
        snippet = str(passage.get("excerpt") or passage.get("snippet") or "").strip()
        if not title or not snippet:
            continue
        shared_records.append({
            "id": str(passage.get("id") or f"L{len(shared_records) + 1}"),
            "pmid": passage.get("pmid", ""), "doi": passage.get("doi", ""),
            "title": title, "year": passage.get("year", ""),
            "journal": passage.get("journal", ""), "authors": passage.get("authors", ""),
            "source": "shared_reference_ledger", "snippet": snippet, "score": None,
            "matched_entities": [], "role": "matrix_context",
            "evidence_type": "verified_passage", "relation": "background", "queries": [],
        })
    literature.extend(shared_records[:MAX_LITERATURE])
    if mode_eff in {"online", "offline"}:
        queries = build_queries({"entities": entities}, matrices)
        payloads, fetch_warn = fetch_queries(queries, evidence_dir, mode=mode_eff, fetcher=fetcher)
        warnings += fetch_warn
        by_key: dict[str, dict[str, Any]] = {
            _record_key(item): item for item in literature
        }
        for q in queries:
            payload = payloads.get(q["qid"]) or {}
            q["status"] = payload.get("status", "")
            q["source"] = payload.get("source", "")
            q["n_records"] = len(payload.get("records") or [])
            kept = rank_records(q, payload.get("records") or [])
            q["n_admitted"] = len(kept)
            for rec in kept:
                key = _record_key(rec)
                if key in by_key:
                    hit = by_key[key]
                    if q["entity_id"] and q["entity_id"] not in hit["matched_entities"]:
                        hit["matched_entities"].append(q["entity_id"])
                    hit["queries"].append(q["qid"])
                    continue
                if len(by_key) >= MAX_LITERATURE:
                    continue
                by_key[key] = {
                    "id": f"L{len(by_key) + 1}",
                    **{k: rec.get(k, "") for k in ("pmid", "doi", "title", "year", "journal", "authors", "source")},
                    "snippet": rec["snippet"],
                    "score": rec["score"],
                    "matched_entities": [q["entity_id"]] if q["entity_id"] else [],
                    "role": "entity" if q["entity_id"] else "matrix_context",
                    "evidence_type": "abstract_snippet",
                    "relation": "compound_linked" if q["entity_id"] else "background",
                    "queries": [q["qid"]],
                }
        literature = list(by_key.values())
        if mode_eff == "offline" and any(q["status"] == "not_cached" for q in queries):
            warnings.append("离线模式：部分查询没有缓存，相应文献证据为空")

    pack = {
        "version": "1.0",
        "mode": mode_eff,
        "results_dir": str(results),
        "matrices": matrices,
        "identity_status": targets["identity_status"],
        "identity_gap": targets["identity_gap"],
        "objective": targets["objective"],
        "design": targets["design"],
        "entities": entities,
        "pathways": targets["pathways"],
        "pathways_total": targets["pathways_total"],
        "features": targets["features"],
        "feature_scope": targets.get("feature_scope", {}),
        "result_facts": targets["result_facts"],
        "pathway_graphs": targets.get("pathway_graphs", []),
        "annotation_candidates": targets.get("annotation_candidates", []),
        "annotation_conflicts": targets.get("annotation_conflicts", []),
        "statistics_status": targets.get("statistics_status", {}),
        "grouping_status": targets.get("grouping_status", {}),
        "grouping_conflict": targets.get("grouping_conflict"),
        "pathway_comparisons": targets.get("pathway_comparisons", []),
        "enrichment_outcomes": targets.get("enrichment_outcomes", []),
        "cards": cards,
        "kegg": kegg,
        "literature": literature,
        "queries": [{k: q.get(k) for k in ("qid", "entity_id", "kind", "epmc", "status", "source",
                                            "n_records", "n_admitted")} for q in queries],
        "sources": {
            "stats": targets["stats_sources"],
            "annotation": targets["annotation_sources"],
            "enrichment": targets["enrichment_sources"],
            "kegg_tables": targets["kegg_tables"],
        },
        "warnings": warnings,
    }
    pack["fingerprint"] = _fingerprint(pack)
    path = evidence_dir / "bio_evidence.json"
    path.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding="utf-8")
    pack["path"] = str(path)
    return pack


__all__ = [
    "build_bio_evidence",
    "build_queries",
    "bm25_scores",
    "fetch_queries",
    "rank_records",
    "resolve_mode",
    "search_europepmc",
    "search_pubmed",
]
