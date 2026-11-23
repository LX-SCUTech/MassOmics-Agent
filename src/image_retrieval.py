"""论文图图片检索：CLIP 向量检索（按图搜图 / 文本检索图）。

数据由 test_py/temporary_script/rag_build/build_image_vectors.py 生成：
  softwares_database_RAG/image_clip_vectors.npz  — 归一化图片向量 (N, 512)
  softwares_database_RAG/image_clip_paths.json   — 向量行 → 项目相对图片路径

配合 figure_catalog.json 提供每张图的类型/描述，让检索结果可直接供 planner 使用。

设计：
  - open_clip 懒加载（首次调用才 import/加载），且 import 失败时优雅降级为空结果，
    不阻塞主流程（图片检索是可选的增强，文本 RAG 始终可用）。
  - query 支持两种：图片绝对路径（按图搜图）或文本（语义检索图，英文效果好）。
"""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_VECTORS = ROOT / "softwares_database_RAG" / "image_clip_vectors.npz"
DEFAULT_PATHS = ROOT / "softwares_database_RAG" / "image_clip_paths.json"
DEFAULT_CATALOG = ROOT / "test_py" / "temporary_script" / "rag_build" / "figure_catalog.json"

MODEL_NAME = "ViT-B-32"
PRETRAINED = "openai"

_model = None
_preprocess = None
_vectors = None
_paths = None


def to_project_relative(path, root=None):
    """Return a root-relative POSIX path, preserving paths outside root."""
    root = ROOT if root is None else Path(root)
    candidate = Path(path)
    if not candidate.is_absolute():
        return candidate.as_posix()
    try:
        return candidate.resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return candidate.as_posix()


def resolve_image_path(path, root=None):
    """Resolve a persisted image path against the project root at access time."""
    root = ROOT if root is None else Path(root)
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = Path(root) / candidate
    return candidate.resolve()


def _load_clip():
    """懒加载 open_clip 模型（仅调用图片检索时才加载）。失败返回 None。

    权重由 build_image_vectors.py 预下载到缓存；离线模式避免每次联网检查超时。
    若缓存缺失则返回 None 优雅降级（图片检索是可选增强，不阻塞文本 RAG）。
    """
    global _model, _preprocess
    if _model is not None:
        return _model, _preprocess
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    try:
        import open_clip
    except ImportError:
        return None, None
    try:
        _model, _preprocess, _ = open_clip.create_model_and_transforms(
            MODEL_NAME, pretrained=PRETRAINED, device="cpu"
        )
        _model.eval()
        return _model, _preprocess
    except Exception as e:
        print(f"[image_retrieval] CLIP 模型加载失败: {e}")
        return None, None


def _load_vectors(vectors_path=None, paths_path=None):
    """加载图片向量与路径索引。返回 (vectors, paths)。"""
    global _vectors, _paths
    vp = vectors_path or DEFAULT_VECTORS
    pp = paths_path or DEFAULT_PATHS
    if _vectors is not None:
        return _vectors, _paths
    if not os.path.exists(vp) or not os.path.exists(pp):
        return None, None
    try:
        import numpy as np
        _vectors = np.load(vp)["vectors"].astype(np.float32)
        _paths = [to_project_relative(path) for path in json.loads(Path(pp).read_text())]
        return _vectors, _paths
    except Exception as e:
        print(f"[image_retrieval] 图片向量加载失败: {e}")
        return None, None


def _load_catalog_desc():
    """加载 figure_catalog.json → {local_path: 描述文本}，用于给检索结果附上文。"""
    try:
        if DEFAULT_CATALOG.exists():
            catalog = json.loads(DEFAULT_CATALOG.read_text())
            return {to_project_relative(e["figure_local_path"]): e for e in catalog}
    except Exception:
        pass
    return {}


def preload_image_retriever(vectors_path=None, paths_path=None):
    """返回图片检索器句柄（dict）。open_clip / 向量不可用时返回 None。"""
    vectors, paths = _load_vectors(vectors_path, paths_path)
    if vectors is None or paths is None:
        return None
    return {"vectors": vectors, "paths": paths, "catalog": _load_catalog_desc()}


def _query_embedding(query):
    """把 query 编码为 CLIP 向量（图片路径 → 图片编码；否则当英文文本）。"""
    model, preprocess = _load_clip()
    if model is None:
        return None
    import torch

    low = query.lower()
    query_path = resolve_image_path(query)
    if low.endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp")) and query_path.exists():
        from PIL import Image
        img = preprocess(Image.open(query_path).convert("RGB")).unsqueeze(0)
        with torch.no_grad():
            emb = model.encode_image(img)
    else:
        import open_clip
        tokenizer = open_clip.get_tokenizer(MODEL_NAME)
        with torch.no_grad():
            emb = model.encode_text(tokenizer([query]))
    return (emb / emb.norm(dim=-1, keepdim=True)).squeeze(0)


def image_retrieve(retriever, query, top_k=5):
    """图片检索。query 为图片路径（按图搜图）或英文文本（语义检索图）。

    返回与 build_RAG_private.retrive() 同风格的文本（空/失败返回提示串）。
    """
    if retriever is None:
        return "No image index available"
    vectors = retriever["vectors"]
    paths = retriever["paths"]
    catalog = retriever.get("catalog", {})

    import numpy as np
    emb = _query_embedding(query)
    if emb is None:
        return "Image embedding unavailable"
    emb = emb.cpu().numpy().astype(np.float32)
    emb = emb / (np.linalg.norm(emb) + 1e-9)

    sims = vectors @ emb
    order = np.argsort(-sims)[:top_k]

    lines = []
    for i, idx in enumerate(order, 1):
        sim = float(sims[idx])
        path = paths[idx]
        desc = catalog.get(path, {})
        header = f"--- Image Document {i} (similarity {sim:.3f}) ---"
        parts = [header, f"figure_local_path: {path}"]
        if desc:
            if desc.get("paper_title"):
                parts.append(f"paper_title: {desc['paper_title'][:150]}")
            if desc.get("figure_caption"):
                parts.append(f"figure_caption: {desc['figure_caption'][:300]}")
            v = desc.get("_vision", {})
            if v.get("ok"):
                if v.get("figure_type"):
                    parts.append(f"figure_type: {v['figure_type']}")
                if v.get("visual_description"):
                    parts.append(f"visual_description: {v['visual_description']}")
            for r in desc.get("figure_recipes", []):
                if r.get("visualization_tools"):
                    parts.append(f"visualization_tools: {r['visualization_tools']}")
                if r.get("statistical_test"):
                    parts.append(f"statistical_test: {r['statistical_test']}")
        lines.append("\n".join(parts))
    return "\n\n".join(lines)
