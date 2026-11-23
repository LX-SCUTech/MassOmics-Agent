"""能力 C：知识缺口检测 + 自动补全文献 + 增量入库。

用法:
  python -m plan.gap --goal "糖尿病血清LC-MS非靶向代谢组学" --inspect   # 只检测
  python -m plan.gap --goal "糖尿病血清LC-MS非靶向代谢组学" --max 6      # 检测+下载+入库

流程:
1. detect_gaps: 用目标/描述探测各文献 collection 是否命中、提及工具是否在 param_kb 有参数依据。
2. 对缺口构造针对性 PubMed 查询，调用 fetch_lit 下载新 XML 到对应目录。
3. 增量入库（跳过已在 collection 的 pmcid）。
"""
import argparse
import os
import re
import time

import config as cfg
from .knowledge import KnowledgeBase
from . import build_rag
from . import fetch_lit

KNOWN_TOOLS = [
    "xcms", "mzmin", "camera", "ropls", "ms-dial", "nist", "amdis", "mnova",
    "metaboanalyst", "scipy", "metlin", "skyline",
]


def tokens(text: str) -> list[str]:
    toks = [t for t in re.split(r"[\s,，、/;:()（）\-+_]+", (text or "").lower())
            if len(t) >= 3]
    stop = {"the", "and", "for", "with", "from", "using", "based", "data",
            "analysis", "untargeted", "targeted", "metabolic"}
    return [t for t in toks if t not in stop]


def detect_gaps(kb: KnowledgeBase, goal: str, desc: str) -> dict:
    gaps = {}
    probe = f"{goal} {desc}"
    probe_toks = tokens(probe)
    for label in ["application", "workflow"]:
        col = kb._chroma_cols.get(label)
        if col is None:
            gaps[label] = "该文献库未建库(缺知识)"
            continue
        try:
            r = col.query(query_texts=[probe], n_results=8)
            texts = r["documents"][0]
            metas = r["metadatas"][0]
        except Exception as e:
            gaps[label] = f"查询失败: {e}"
            continue
        if not texts:
            gaps[label] = f"未命中任何文献块（共{col.count()}块）"
            continue
        # 命中判断：返回文档或其标题必须包含 ≥1 个查询关键词
        title_text = " ".join((m.get("title", "") or "") for m in metas).lower()
        corpus = (" ".join(texts).lower()) + " " + title_text
        hit = any(t in corpus for t in probe_toks)
        if not hit:
            gaps[label] = f"仅返回无关最近邻，无实质覆盖（关键词未出现在文献）"
    pk = kb._chroma_cols.get("param_kb")
    missing = []
    low = probe.lower()
    for t in KNOWN_TOOLS:
        if t not in low:
            continue
        hit = False
        if pk is not None:
            try:
                hit = bool(pk.query(query_texts=[f"{t} parameter"],
                                    n_results=1)["documents"][0])
            except Exception:
                hit = False
        if not hit:
            missing.append(t)
    if missing:
        gaps["param_kb"] = "提及工具缺参数依据: " + ", ".join(missing)
    return gaps


def build_queries(goal: str, label: str) -> list[str]:
    goal_toks = tokens(goal.replace(" ", "")) or ["metabolomics"]
    if label == "application":
        qs = [f"metabolomics {goal[:35]} study workflow[Title/Abstract]"]
        qs += [f"{t} metabolomics protocol[Title/Abstract]" for t in goal_toks[:4]]
        return qs
    qs = ["metabolomics data processing pipeline protocol[Title/Abstract]"]
    qs += [f"{t} metabolomics workflow[Title/Abstract]" for t in goal_toks[:3]]
    return qs


def ensure_coverage(kb, goal, desc, max_download=6, live=True):
    print("=" * 60)
    print("[C] 知识缺口检测")
    gaps = detect_gaps(kb, goal, desc)
    if not gaps:
        print("  覆盖充足，无需补全。")
        return {"added": 0, "gaps": {}}
    for k, v in gaps.items():
        print(f"  [gap] {k}: {v}")

    if not live:
        print("  [inspect] 仅报告，不下载。")
        return {"added": 0, "gaps": gaps}

    label = "application" if "application" in gaps else "workflow"
    lit_dir = os.path.join("data", "lit") if label == "application" else os.path.join("data", "lit_wf")
    collection = cfg.CHROMA_COLLECTIONS.get(label, "lit_rag")
    os.makedirs(lit_dir, exist_ok=True)

    queries = build_queries(goal, label)
    print(f"  生成 {len(queries)} 组查询 → 下载至 {lit_dir}")

    seen, fetched = set(), 0
    for q in queries:
        if fetched >= max_download:
            break
        ids = fetch_lit.esearch(q, max(20, max_download * 3), 2020)
        details = fetch_lit.esummary_details(ids)
        for pid in ids:
            if fetched >= max_download:
                break
            if pid in seen:
                continue
            seen.add(pid)
            title = details.get(pid, {}).get("title", "")
            if title and not fetch_lit.is_relevant(title):
                continue
            if fetch_lit.efetch_pmc_xml(pid, lit_dir):
                fetched += 1
                print(f"    [ok] {pid} ({title[:50]})")
                time.sleep(0.4)
    print(f"  下载 {fetched} 篇，开始增量入库 collection='{collection}'")
    build_rag.build(lit_dir, cfg.CHROMA_PATH, collection, wipe=False, incremental=True)
    return {"added": fetched, "gaps": gaps}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--goal", required=True)
    ap.add_argument("--desc", default="mzML raw data")
    ap.add_argument("--max", type=int, default=6)
    ap.add_argument("--inspect", action="store_true", help="只探测缺口不下载")
    args = ap.parse_args()
    kb = KnowledgeBase(cfg.KB_PATH, chroma_path=cfg.CHROMA_PATH,
                       collections=cfg.CHROMA_COLLECTIONS)
    ensure_coverage(kb, args.goal, args.desc, max_download=args.max,
                    live=not args.inspect)


if __name__ == "__main__":
    main()