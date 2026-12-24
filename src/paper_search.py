"""Public literature queries. Never transmit user text, sample IDs or file paths."""
import hashlib
import html
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import urlopen

EPMC_URL = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def offline_requested(text):
    return bool(re.search(
        r"(?:不|禁止|请勿|无需|别).{0,6}(?:联网|上网|在线检索|在线搜索)|仅用本地|离线|"
        r"offline|no (?:internet|web|online|network)|(?:do not|don't) (?:search|browse|go online)|local only",
        text, re.I))


def clean(text):
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(str(text or ""))).split())


def parse_records(data):
    out = []
    for r in (data.get("resultList") or {}).get("result") or []:
        abstract = clean(r.get("abstractText"))
        if not abstract:
            continue
        journal = ((r.get("journalInfo") or {}).get("journal") or {})
        out.append({
            "pmid": str(r.get("pmid") or ""),
            "doi": str(r.get("doi") or ""),
            "title": clean(r.get("title")),
            "abstract": abstract,
            "year": str(r.get("pubYear") or ""),
            "journal": journal.get("isoabbreviation") or journal.get("title") or r.get("journalTitle") or "",
            "authors": clean(r.get("authorString"))[:160],
            "source": "europepmc",
        })
    return out


# Only these canonical terms may leave the run.
_TOPICS = {
    "quality control": ("pooled qc", "qc", "质控"),
    "normalization": ("归一化", "标准化"),
    "batch correction": ("批次",),
    "missing values": ("imputation", "缺失"),
    "feature detection": ("peak picking", "峰提取"),
    "principal component analysis": ("pca", "主成分"),
    "PLS-DA": ("plsda", "偏最小二乘"),
    "pathway enrichment": ("通路", "富集"),
    "molecular networking": ("分子网络",),
    "metabolite identification": ("代谢物鉴定", "注释"),
    "LC-MS": ("lcms",), "GC-MS": ("gcms",),
    "metabolomics": ("代谢组",),
}


def public_query(topic):
    text = topic.lower()
    terms = [name for name, aliases in _TOPICS.items()
             if any(re.search(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])", text)
                    for word in (name.lower(), *aliases))]
    return " AND ".join(dict.fromkeys(["metabolomics", *terms[:3]])) if terms else ""


def fetch(query):
    params = urlencode(dict(query=query, format="json", pageSize=5, resultType="core"))
    with urlopen(EPMC_URL + "?" + params, timeout=20) as response:
        data = json.loads(response.read(2_000_000))
    if not isinstance(data.get("resultList"), dict):
        raise ValueError("Missing Europe PMC result list")
    return parse_records(data)


def abstract_record(item):
    pmid = item["pmid"]
    if not re.fullmatch(r"[1-9][0-9]{0,9}", pmid) or not item["title"] or not item["abstract"]:
        return None
    text = item["abstract"][:1900]
    digest = hashlib.sha256(text.encode()).hexdigest()
    title = f'{item["title"]} {item["year"]} (PMID {pmid})'
    identity = hashlib.sha256((title + "\n" + text).encode()).hexdigest()
    return dict(chunk_id=f"epmc:{identity}", source_id=pmid, title=title,
                source_path=f"https://europepmc.org/article/MED/{pmid}", source_span="abstract",
                purpose="online_abstract", content_hash=digest, text=text)


def search_papers(root, topic, instructions):
    from plan.knowledge_service import append_evidence
    query = public_query(topic)
    if not root or offline_requested(str(instructions)) or os.getenv("MASSAGENT_BIO_RAG", "").lower() in ("off", "offline"):
        return dict(status="disabled", matches=[], message="本次不联网。")
    if not query:
        return dict(status="needs_query", matches=[], message="请使用公开方法词，如 PCA、质控、LC-MS 或通路富集。")
    rows = []
    try:
        for item in fetch(query):
            record = abstract_record(item)
            if record and record not in rows:
                append_evidence(root, record)
                rows.append(record)
            if len(rows) == 3:
                break
    except Exception as exc:
        return dict(status="error", matches=[], message=f"可选文献检索或登记失败（{type(exc).__name__}）")
    return dict(status="ok" if rows else "not_found", matches=rows, query=query,
                message="仅为 Europe PMC 摘要节选，非全文或官方建议。" if rows else "没有可核验的摘要。")


def report_abstracts(root, query, warnings):
    """Reuse intact run abstracts. Search only for an explicit literature request."""
    from plan.knowledge_service import read_evidence
    if re.search(r"(?:查找|检索|搜|查阅|引用|联网).{0,10}(?:论文|文献)|"
                 r"(?:search|find|cite).{0,16}(?:articles|papers|literature)", query, re.I):
        response = search_papers(root, query, query)
        if response["status"] != "ok":
            warnings.append(response["message"])
    try:
        rows = read_evidence(root)
    except (OSError, ValueError, TypeError):
        return
    for row in rows:
        if row.get("purpose") != "online_abstract":
            continue
        try:
            title, text, pmid = row["title"], row["text"], row["source_id"]
            identity = hashlib.sha256((title + "\n" + text).encode()).hexdigest()
            if (not re.fullmatch(r"[1-9][0-9]{0,9}", pmid) or not title.endswith(f"(PMID {pmid})")
                    or row["source_path"] != f"https://europepmc.org/article/MED/{pmid}"
                    or row["source_span"] != "abstract" or row["chunk_id"] != f"epmc:{identity}"
                    or row["content_hash"] != hashlib.sha256(text.encode()).hexdigest()):
                raise ValueError("Invalid Europe PMC abstract")
            yield dict(document_id=f"pmid:{pmid}", title=title, excerpt="[Europe PMC abstract only] " + text,
                       chunk_id=row["chunk_id"], source_span="abstract", content_hash=row["content_hash"])
        except (KeyError, ValueError, TypeError, AttributeError):
            warnings.append("在线论文摘要与登记信息不符，已跳过。")
