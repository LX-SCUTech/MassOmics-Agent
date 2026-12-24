"""按原图完整路径管理连续编辑。明确选定历史版本时，只从该版另存。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from web_frontend.backend.session_storage import EDITED_PLOTS_SUBDIR

_INTENT_OR_EDITED_RE = re.compile(
    r"^(?P<base>.+?)_(?:intent|edited)(?:_[a-f0-9]{6,12})?$",
    re.IGNORECASE,
)
import hashlib
import uuid
from src.active_artifacts import is_invalidated_artifact


def current_files(root: Path, pattern: str):
    """自动候选限已发布运行，排除其他运行、草稿、旧版本和失效产物。"""
    root = root.resolve()
    from .gallery import ImageScope, IMAGE_SUFFIXES

    scope = ImageScope(root)
    run = scope.run
    folders = [run] if run else []
    if root != run:
        folders.append(root / "custom_figures")
    for folder in folders:
        if not folder.is_dir() or folder.is_symlink():
            continue
        for path in sorted(folder.rglob(pattern)):
            parts = path.relative_to(folder).parts
            if (not path.is_file() or path.resolve() != path or parts[0] in {"edited_plots", "merged_figures"}
                    or any(x.startswith(".") for x in parts) or is_invalidated_artifact(path)):
                continue
            if path.suffix.lower() in IMAGE_SUFFIXES:
                if scope.status(path.relative_to(root).as_posix()) != "current":
                    continue
            elif not (path in scope.artifacts or (scope.delivery and path == scope.delivery / "agent_c_manifest.json")
                      or (path.name == "source.json" and path.parent.parent == root / "custom_figures")):
                continue
            yield path


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def retry_io(operation):
    """仅短暂的读写异常重试，同一操作最多执行三次。"""
    import time
    for attempt in range(3):
        try:
            return operation()
        except (PermissionError, FileNotFoundError, FileExistsError, IsADirectoryError):
            raise
        except OSError:
            if attempt == 2:
                raise
            time.sleep(0.05 * (attempt + 1))


def _key(source):
    return hashlib.sha256(source.encode()).hexdigest()


def canonical_plot_base(name_or_stem: str) -> str:
    """pca_plot_intent_abc123 / pca_plot_edited → pca_plot；pca_plot.png → pca_plot。"""
    stem = Path(str(name_or_stem or "").strip()).stem
    if not stem:
        return ""
    m = _INTENT_OR_EDITED_RE.match(stem)
    if m:
        return m.group("base")
    return stem


def is_derived_plot_name(name_or_rel: str) -> bool:
    name = Path(str(name_or_rel or "")).name
    stem = Path(name).stem
    return bool(_INTENT_OR_EDITED_RE.match(stem)) or EDITED_PLOTS_SUBDIR in str(
        name_or_rel or ""
    ).replace("\\", "/")


def current_pointer_path(output_root: Path, base: str) -> Path:
    return output_root / EDITED_PLOTS_SUBDIR / f"{base}.current.json"


def read_current_pointer(output_root: Path, base: str) -> str | None:
    path = current_pointer_path(output_root, base)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    rel = str((data or {}).get("rel") or "").strip().lstrip("/")
    if not rel:
        return None
    candidate = (output_root / rel).resolve()
    try:
        candidate.relative_to(output_root.resolve())
    except ValueError:
        return None
    if candidate.is_file() and candidate.suffix.lower() == ".png":
        return Path(rel).as_posix()
    return None


def write_current_pointer(output_root: Path, base: str, rel: str) -> None:
    if not base or not rel:
        return
    original = _recorded_source(output_root, rel)
    if not original:
        raise ValueError("缺少原图来源")
    path = current_pointer_path(output_root, _key(original))
    if path.parent.resolve() != path.parent:
        raise ValueError("改图目录异常")
    draft = path.with_name("." + uuid.uuid4().hex)
    content = json.dumps(dict(base=base, rel=rel, source_rel=original), ensure_ascii=False)
    retry_io(lambda: draft.write_text(content, encoding="utf-8"))
    retry_io(lambda: draft.replace(path))


def list_derived_pngs(output_root: Path, base: str) -> list[Path]:
    edit_dir = output_root / EDITED_PLOTS_SUBDIR
    if not edit_dir.is_dir() or not base:
        return []
    out: list[Path] = []
    for png in (*edit_dir.glob("*.png"), *edit_dir.glob("revision-*/*.png")):
        if canonical_plot_base(png.name) == base and is_derived_plot_name(png.name):
            out.append(png)
    out.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return out


def _recorded_source(root: Path, rel: str) -> str | None:
    from web_frontend.backend.image_edits import editable_json_path

    png = root / rel
    sources = set()
    records = [png.with_suffix(".plot_config.json"), editable_json_path(png)]
    if png.parent.name.startswith("revision-plotly-"):
        records.append(png.with_suffix(".plotly.json"))
    for config in records:
        if config.is_file():
            payload = json.loads(config.read_text(encoding="utf-8"))
            if not isinstance(payload, dict):
                raise ValueError(f"改图记录格式不正确：{config.name}")
            if value := str(payload.get("source_rel") or "").strip():
                sources.add(value)
    if len(sources) > 1:
        raise ValueError("改图来源记录互相冲突，请重新选择原图")
    return next(iter(sources), None)


def find_effective_plot_rel(
    output_root: Path,
    hint_rel_or_name: str | None,
) -> dict[str, Any]:
    """解析当前生效图。

    返回::
        {
          "base": str,
          "effective_rel": str | None,   # 聊天/图库/连续改图应使用
          "original_rel": str | None,    # 分析原图（数据目录）
          "is_derived": bool,
        }
    """
    hint = str(hint_rel_or_name or "").strip().lstrip("/")
    base = canonical_plot_base(Path(hint).name if hint else "")
    if not base and hint:
        base = canonical_plot_base(hint)

    path = output_root / hint
    if not path.resolve().is_relative_to(output_root.resolve()) or is_invalidated_artifact(path):
        raise ValueError("图片不属于有效结果")
    explicit = path.is_file()
    derived_hint = explicit and EDITED_PLOTS_SUBDIR in Path(hint).parts
    if derived_hint:
        original_rel = _recorded_source(output_root, hint)
        effective = hint
    else:
        original_rel = hint if explicit else None
        if not explicit and "/" not in hint and base:
            originals = [p.relative_to(output_root.resolve()).as_posix()
                         for p in current_files(output_root, "*.png") if p.stem == base]
            if len(originals) > 1:
                raise ValueError("存在多个比较的同名图片，请指定完整相对路径")
            original_rel = next(iter(originals), None)
        effective = original_rel
        if original_rel:
            pointer = read_current_pointer(output_root, _key(original_rel))
            if pointer and _recorded_source(output_root, pointer) == original_rel:
                effective = pointer
            elif not pointer:
                # 历史平铺记录只读兼容。未切换成功的新版目录不参与回退。
                legacy = read_current_pointer(output_root, base)
                old = [p.relative_to(output_root).as_posix() for p in list_derived_pngs(output_root, base)
                       if p.parent == output_root / EDITED_PLOTS_SUBDIR]
                for rel in ([legacy] if legacy else []) + old:
                    if _recorded_source(output_root, rel) == original_rel:
                        effective = rel
                        break

    return {
        "base": base,
        "effective_rel": effective,
        "original_rel": original_rel,
        "is_derived": bool(effective and is_derived_plot_name(effective)),
    }


def stable_intent_filename(base: str) -> str:
    """各版本目录内使用相同的可读图名。"""
    return f"{canonical_plot_base(base) or base}_intent.png"


def distinct_chat_files(rels: list[str]) -> list[str]:
    """同一条消息内仅按完整相对路径去重，保留各组和各版本。"""
    return list(dict.fromkeys(rel.strip() for rel in rels if rel and rel.strip()))


__all__ = [
    "canonical_plot_base",
    "is_derived_plot_name",
    "current_pointer_path",
    "read_current_pointer",
    "write_current_pointer",
    "list_derived_pngs",
    "find_effective_plot_rel",
    "stable_intent_filename",
    "distinct_chat_files",
]
