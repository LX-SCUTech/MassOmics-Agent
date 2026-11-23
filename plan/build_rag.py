"""文献 解析 → 分块 → 向量化 → 入库 Chroma (文献RAG)。

用法: python -m plan.build_rag --lit-dir data/lit --chroma data/chroma --collection lit_rag
"""
import argparse
import glob
import os
import re
import shutil
from xml.etree import ElementTree as ET

import chromadb

from .embedding import NGramEmbedding

# PMC XML 使用 XHTML 命名空间
XHTML = "{http://www.w3.org/1999/xhtml}"


def split_blocks(text: str, max_chars: int = 1200, overlap: int = 120) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return [text] if text else []
    parts, start = [], 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        split_at = text.rfind(" ", start + max_chars // 2, end)
        if end < len(text) and split_at != -1:
            end = split_at
        parts.append(text[start:end])
        start = max(start + 1, end - overlap)
    return parts


def parse_pmc(path: str) -> tuple[str, str]:
    """返回 (title, fulltext)。兼容有无命名空间前缀的 XML。"""
    tree = ET.parse(path)
    root = tree.getroot()
    title = ""
    for t in root.iter():
        if t.tag.endswith("article-title"):
            title = " ".join(t.itertext())
            break

    # 找真正全文：优先 body 元素；没有则退回完整的 front+body 文本
    body_el = None
    for t in root.iter():
        if t.tag.endswith("body"):
            body_el = t
            break

    def collect(el) -> str:
        parts = []
        for node in el.iter():
            txt = "".join(node.itertext()).strip()
            if not txt:
                continue
            if txt.startswith("no pmc-prop") or txt.startswith("pmc-"):
                continue
            parts.append(txt)
        return " ".join(parts)

    if body_el is not None:
        full = collect(body_el)
    else:
        full = collect(root)
    return title, full


def itertext(el):
    return (p for p in (t.text or "" for t in el.iter()) if p)


def safe(s: str) -> str:
    return s.encode("gbk", "ignore").decode("gbk") if s else ""


def build(lit_dir: str, chroma_path: str, collection: str, wipe: bool, incremental: bool = False):
    if wipe and os.path.isdir(chroma_path):
        shutil.rmtree(chroma_path)
        print(f"[wipe] 已清空 {chroma_path}")

    ef = NGramEmbedding()
    client = chromadb.PersistentClient(path=chroma_path)
    col = client.get_or_create_collection(collection, embedding_function=ef)

    existing: set[str] = set()
    if incremental:
        try:
            for m in col.get(include=["metadatas"])["metadatas"]:
                if m and m.get("pmcid"):
                    existing.add(m["pmcid"])
            print(f"[incremental] 已在库 {len(existing)} 篇，跳过它们")
        except Exception as e:
            print(f"[warn] 增量检测失败，退化为全量: {e}")

    files = sorted(glob.glob(os.path.join(lit_dir, "*.xml")))
    ids, docs, metas = [], [], []
    added = 0
    for path in files:
        pmcid = os.path.splitext(os.path.basename(path))[0]
        if pmcid in existing:
            continue
        try:
            title, fulltext = parse_pmc(path)
        except Exception as e:
            print(f"[skip] {pmcid}: {e}")
            continue
        blocks = split_blocks(fulltext)
        for j, blk in enumerate(blocks):
            ids.append(f"{pmcid}#{j}")
            docs.append(blk)
            metas.append({"pmcid": pmcid, "title": title[:200], "chunk": j})
        added += 1
        print(f"  [parse] {pmcid}: title={safe(title[:60])!r} blocks={len(blocks)}")
    if ids:
        col.upsert(ids=ids, documents=docs, metadatas=metas)
    print(f"新增 {added} 篇, collection='{collection}' 总 {col.count()} 个文本块")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lit-dir", default="data/lit")
    ap.add_argument("--chroma", default="data/chroma")
    ap.add_argument("--collection", default="lit_rag")
    ap.add_argument("--wipe", action="store_true")
    ap.add_argument("--incremental", action="store_true",
                    help="只入库 lit_dir 中新增的 pmcid，跳过已在库的")
    args = ap.parse_args()
    build(args.lit_dir, args.chroma, args.collection, args.wipe, args.incremental)


if __name__ == "__main__":
    main()