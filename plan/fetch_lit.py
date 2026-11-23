"""PubMed 文献下载：聚焦代谢组学方法学、按最新年份优先，抓取开放获取全文(PMC XML)。

PDF 附件：PMC OA 服务(oa.fcgi)对开放获取文章给出 tgz 包，内含官方排版 PDF +
原始 NXML + 图/补充材料。--with-pdf 在新下载时附带；--backfill-pdf 为已有
<pmcid>.xml 目录补下载。注：2026-04-13 起 legacy oa_package 移入 deprecated 路径，
OA 下载随 NCBI 迁移可能变动。

用法: python -m plan.fetch_lit --since 2023 --max 14 --out data/lit --with-pdf
      python -m plan.fetch_lit --backfill-pdf --out data/lit_wf
"""
import argparse
import os
import re
import time
import urllib.parse
import urllib.request

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"
OA_API = "https://www.ncbi.nlm.nih.gov/pmc/utils/oa/oa.fcgi"
# OA 包路径：2026-04-13 起 legacy 文件移入 deprecated（OA API 2026-08-24 停用前仍有效）
OA_BASE = "https://ftp.ncbi.nlm.nih.gov/pub/pmc/deprecated/oa_package/"
USER_AGENT = {"User-Agent": "metab-agent-rag/0.1 (research; contact: local)"}

# 标题相关性过滤：只保留命中任意白名单词的文献（避免抓到空间转录组/RNA等旁支）
RELEVANT_TERMS = [
    "metabolom", "metabolit", "metabolic", "lc-ms", "gc-ms", "mass spectrometry",
    "high-resolution", "nuclear magnetic resonance", "nmr spectroscopy",
    "peak detection", "feature", "annotation", "preprocessing", "data processing",
    "untargeted", "workflow", "pipeline", "protocol", "processing", "tool",
    "software", "platform", "xcms", "normalization", "quality control", "qc",
]

QUERIES = [
    "metabolomics workflow peak detection alignment XCMS[Title/Abstract]",
    "untargeted metabolomics data processing pipeline protocol[Title/Abstract]",
    "metabolomics preprocessing normalization batch correction workflow[Title/Abstract]",
    "metabolomics annotation identification strategy MS/MS[Title/Abstract]",
    "metabolomics pathway enrichment analysis tutorial[Title/Abstract]",
    "metabolomics experimental design QC normalization review[Title/Abstract]",
]


def _get(url: str, timeout: int = 40) -> bytes:
    req = urllib.request.Request(url, headers=USER_AGENT)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def esearch(query: str, retmax: int, since: int) -> list[str]:
    # sort=pub_date 让结果按最新优先；加 date 过滤只看近期
    q = query
    if since:
        q += f" AND (\"{since}\"[Date - Publication] : \"3000\"[Date - Publication])"
    url = (f"{EUTILS}/esearch.fcgi?db=pmc&retmax={retmax}&retmode=json"
           f"&sort=pub_date&retstart=0&term=" + urllib.parse.quote(q))
    data = _get(url)
    import json
    ids = json.loads(data)["esearchresult"].get("idlist", [])
    return ids


def esummary_details(pmids: list[str]) -> dict[str, dict]:
    """批量获取标题/日期，用于过滤与排序(代价低)。"""
    if not pmids:
        return {}
    url = f"{EUTILS}/esummary.fcgi?db=pmc&retmode=json&id=" + ",".join(pmids)
    try:
        import json
        data = json.loads(_get(url))
    except Exception:
        return {}
    out = {}
    for key, rec in data.get("result", {}).items():
        if key == "uid" or not isinstance(rec, dict):
            continue
        out[key] = {"title": rec.get("title", ""), "pubdate": rec.get("pubdate", "")}
    return out


def efetch_pmc_xml(pmcid: str, out_dir: str) -> str | None:
    url = f"{EUTILS}/efetch.fcgi?db=pmc&id={pmcid}&rettype=full&retmode=xml"
    try:
        data = _get(url, timeout=90)
    except Exception:
        return None
    if len(data) < 2000:
        return None
    path = os.path.join(out_dir, f"{pmcid}.xml")
    with open(path, "wb") as f:
        f.write(data)
    return path


def oa_package_link(pmcid: str) -> str | None:
    """查 PMC OA 服务该文是否开放获取，返回 tgz 链接（已转成 deprecated 新路径）。"""
    try:
        data = _get(f"{OA_API}?id={pmcid}")
    except Exception:
        return None
    m = re.search(r'<link format="tgz"[^>]*href="([^"]+)"', data.decode("utf-8", "ignore"))
    if not m:
        return None
    href = m.group(1)                       # ftp://ftp.ncbi.nlm.nih.gov/pub/pmc/oa_package/<h1>/<h2>/...
    tail = href.split("oa_package/", 1)[-1] if "oa_package/" in href else href
    return OA_BASE + tail


def fetch_oa_pdf(pmcid: str, out_dir: str) -> list[str]:
    """下载并解包 OA tgz：提取 PDF 与原始 nXML 存到 out_dir。返回已存文件列表。"""
    tgz = oa_package_link(pmcid)
    if not tgz:
        print(f"    [no-oa] {pmcid} 非开放获取或无可下载附件")
        return []
    try:
        raw = _get(tgz, timeout=600)
    except Exception as e:
        print(f"    [fail] {pmcid} 下载 OA 包失败: {e!r}")
        return []
    import io
    import tarfile
    saved = []
    try:
        t = tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz")
    except tarfile.TarError:
        return []
    for member in t.getmembers():
        base = os.path.basename(member.name)
        is_orig = base.endswith((".pdf", ".nxml"))
        is_sup = ".pdf" in member.name
        if not (base.endswith(".pdf") or base.endswith(".nxml")) and not is_sup:
            continue
        name = pmcid + base[base.find("."):]  # PMCxxxx.pdf / .nxml / -s001.zip
        f = t.extractfile(member)
        if f is None:
            continue
        with open(os.path.join(out_dir, name), "wb") as out:
            out.write(f.read())
        saved.append(name)
    if saved:
        print(f"  [pdf] {pmcid} 保存 {len(saved)} 附件: {', '.join(saved)}")
    return saved


def is_relevant(title: str) -> bool:
    t = title.lower()
    return any(term in t for term in RELEVANT_TERMS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query", default=None)
    ap.add_argument("--since", type=int, default=2023, help="只取该年及以后的文献")
    ap.add_argument("--max", type=int, default=14)
    ap.add_argument("--out", default="data/lit")
    ap.add_argument("--with-pdf", action="store_true",
                    help="对每篇额外下载 PMC OA PDF 附件(仅开放获取)")
    ap.add_argument("--backfill-pdf", action="store_true",
                    help="扫描 --out 目录已有 <pmcid>.xml，为其补下载 OA PDF 附件")
    args = ap.parse_args()

    if args.backfill_pdf:
        os.makedirs(args.out, exist_ok=True)
        xmls = [f[:-4] for f in os.listdir(args.out) if f.endswith(".xml")]
        print(f"[backfill] 扫描 {args.out}: {len(xmls)} 篇已有 XML，开始补 PDF 附件")
        for pid in sorted(xmls):
            fetch_oa_pdf(f"PMC{pid.lstrip('PMC')}", args.out)
            time.sleep(0.4)
        done = [f for f in os.listdir(args.out) if f.lower().endswith((".pdf", ".nxml"))]
        print(f"[backfill] 完成: 新增 {len(done)} 个 PDF/nXML 附件 → {args.out}")
        return

    os.makedirs(args.out, exist_ok=True)
    queries = [args.query] if args.query else QUERIES
    fetched: dict[str, str] = {}
    seen: set[str] = set()
    for q in queries:
        ids = esearch(q, max(20, args.max * 2), args.since)
        print(f"[query] '{q[:55]}' -> {len(ids)} pmc ids (since {args.since})")
        details = esummary_details(ids)
        candidates = []
        for pid in ids:
            title = (details.get(pid, {}).get("title", ""))
            if is_relevant(title):
                candidates.append(pid)
        if not candidates:
            candidates = ids  # 白名单过空的安全兜底
        for pid in candidates:
            if len(fetched) >= args.max:
                break
            if pid in seen:
                continue
            seen.add(pid)
            path = efetch_pmc_xml(pid, args.out)
            if path:
                fetched[pid] = path
                print(f"  [ok] {pid} ({details.get(pid,{}).get('title','')[:50]})")
                if args.with_pdf:
                    fetch_oa_pdf(pid, args.out)
            time.sleep(0.4)
        if len(fetched) >= args.max:
            break
    print(f"\n共下载 {len(fetched)} 篇，保存在 {args.out}")
    if args.with_pdf:
        extras = [f for f in os.listdir(args.out)
                  if f.lower().endswith((".pdf", ".nxml"))]
        print(f"  含 PDF/nXML 附件 {len(extras)} 个(仅开放获取)，共 {len(fetched) + len(extras)} 文件")


if __name__ == "__main__":
    main()