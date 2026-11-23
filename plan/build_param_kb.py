"""把参数方法学依据(param_kb.json)向量化进 Chroma 专用 collection `param_kb`。
用法: python -m plan.build_param_kb
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import chromadb

from plan.embedding import NGramEmbedding
import config as cfg

KB_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "kb", "param_kb.json")


def main():
    with open(KB_PATH, encoding="utf-8") as f:
        entries = json.load(f)
    ef = NGramEmbedding()
    client = chromadb.PersistentClient(path=cfg.CHROMA_PATH)
    col = client.get_or_create_collection("param_kb", embedding_function=ef)
    ids, docs, metas = [], [], []
    for i, e in enumerate(entries):
        ids.append(f"param_{i}")
        docs.append(f"{e.get('tool')} {e.get('param')}: {e.get('context')}")
        metas.append({"tool": e.get("tool"), "param": e.get("param"), "topic": e.get("topic")})
    col.upsert(ids=ids, documents=docs, metadatas=metas)
    print(f"param_kb 入库 {col.count()} 条")


if __name__ == "__main__":
    main()