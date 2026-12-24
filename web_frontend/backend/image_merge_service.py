"""Agent 聊天合并图片：PIL 自动排版并保存到 merged_figures/。"""
from __future__ import annotations
from tempfile import TemporaryDirectory
from .plot_versioning import file_digest, retry_io
import json
import uuid
from pathlib import Path
from typing import Any

from PIL import Image

from src.platform_utils import normalize_display_path

from web_frontend.backend.image_merge_registry import (
    DEFAULT_MERGE_OPTIONS,
    apply_merge_options,
    compute_cols,
    list_mergeable_images,
    is_paper_request,
    list_merged_figures,
    parse_merge_options,
    merge_selection,
    resolve_merged_figure_target,
)
from agent_c.plotting.image_grid import ImageMergeError, GridLayout, grid_layout, merge_images_grid
from web_frontend.backend.session_storage import merged_figures_dir, session_work_dir


def _suggest_merge_filename(sources: list[str], cols: int | None) -> str:
    parts: list[str] = []
    for rel in sources[:4]:
        stem = Path(rel).stem
        for suffix in ("_distribution", "_plot", "_edited"):
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)]
                break
        parts.append(stem[:16] or "img")
    slug = "_".join(parts)[:48] or "figure"
    col_suffix = f"_{cols}col" if cols else ""
    return f"merged_{slug}{col_suffix}.png"


def _resolve_output_png(output_root: Path, filename: str | None = None) -> Path:
    merge_dir = merged_figures_dir(output_root)
    stem = Path(filename or "merged_figure.png").stem
    if merge_dir.resolve() != merge_dir:
        raise ImageMergeError("拼图目录异常")
    return merge_dir / f"{stem[:90]}_{uuid.uuid4().hex[:12]}.png"


def _load_merge_meta(output_root: Path, target_rel: str) -> tuple[Path, dict[str, Any]]:
    png_path = (output_root / target_rel.strip().lstrip("/")).resolve()
    try:
        png_path.relative_to(output_root)
    except ValueError as exc:
        raise ImageMergeError("只能编辑 outputspace 中的拼图") from exc
    if not png_path.is_file() or png_path.suffix.lower() not in {".png", ".svg"}:
        raise ImageMergeError("目标必须是拼图文件")
    meta_path = png_path.with_suffix(".merge.json")
    if not meta_path.resolve().is_relative_to(output_root) or not meta_path.is_file():
        raise ImageMergeError(
            f"找不到拼图参数文件 {meta_path.name}，无法 Agent 重绘。"
            "请使用带 .merge.json 的拼图，或重新合并生成。"
        )
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ImageMergeError("拼图参数 JSON 损坏") from exc
    if not isinstance(meta, dict):
        raise ImageMergeError("拼图参数格式无效")
    sources = meta.get("sources")
    if not isinstance(sources, list) or len(sources) < 2:
        raise ImageMergeError("拼图元数据缺少 sources，无法从原图重排")
    return png_path, meta


def _render_merged_figure(
    *,
    output_root: Path,
    sources: list[str],
    options: dict[str, Any],
    layout: GridLayout,
) -> Image.Image:
    paths: list[Path] = []
    for rel in sources:
        path = (output_root / rel).resolve()
        if not path.is_relative_to(output_root) or not path.is_file():
            raise ImageMergeError(f"无效的会话子图：{rel}")
        paths.append(path)
    return merge_images_grid(
        paths,
        layout=layout,
        gap=options["gap"],
        label_mode=options["label_mode"],
        label_font_size=options["label_font_size"],
    )


class SelectionRequired(ImageMergeError):
    """当前拼图指令可以补全后再提交。"""


def _layout_suggestion(root, sources, message, current, warnings, refs, *, model=None, parse_edit=False):
    from .plot_edit_service import requested_plot_style
    from .visual_validation import validate_merge_options

    from .analysis_intent import mask_visual_text
    from .plot_edit_agent import requests_literature_style
    from .visual_ir import evidence_refs

    references = {}
    if requests_literature_style(mask_visual_text(message)):
        references = requested_plot_style(root, sources, "multi-panel figure", message)
        refs.extend(evidence_refs(references.get("cards", [])))
        if refs:
            warnings.append("已记录检索到的文献，供排版参考，不代表采用了文献中的所有设置。")
        elif not references.get("text"):
            warnings.append("未找到可核实的拼图参考文献。")
    warnings.extend(references.get("warnings", []))
    text = references.get("text", "")
    if not text and not parse_edit:
        return {}
    try:
        from .image_merge_agent import parse_merge_edit_instruction

        patch = parse_merge_edit_instruction(instruction=message, current_options=current,
                                             sources=sources, model=model, literature_context=text)
        if parse_edit and not text:
            return patch
        # 参考图的文字和分组不能变成本次子图标签。
        # 论文组图在 paper_options 中按磅核对数值，普通拼图按像素核对。
        paper = current.get("layout") == "paper" or is_paper_request(message)
        numeric = {k: patch.pop(k) for k in ("gap", "label_font_size", "cols") if paper and k in patch}
        checked = validate_merge_options(options=patch, sources=sources)
        warnings.extend(checked["warnings"])
        style = checked["accepted_options"]
        style.pop("custom_labels", None)
        if style.get("label_mode") == "custom" or current.get("custom_labels"):
            style.pop("label_mode", None)
        return {**style, **numeric}
    except Exception:
        warnings.append("模型未能解析排版要求，仅保留能够明确识别的修改。")
        return {}


def agent_merge_images(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    message: str,
    filename: str | None = None,
    revisions=None,
    failures=None,
) -> dict[str, Any]:
    output_root = session_work_dir(project_root, storage_slug).resolve()
    paper = is_paper_request(message)
    images = list_mergeable_images(output_root, include_svg=paper, message=message)
    if len(images) < 2:
        raise SelectionRequired("当前会话可合并的图片不足两张，请补充图片后再提交。")

    rels, missing = merge_selection(message, images)
    if missing or len(rels) < 2:
        detail = "请核对图名或指定完整相对路径。" if not missing else "请核对或补选「" + "、".join(missing) + "」。"
        if len(rels) < 2:
            detail += "请至少选择两张不同的图。"
        raise SelectionRequired(f"已识别 {len(rels)} 张，尚未拼图。{detail}")

    if failures or revisions:
        from .image_merge_registry import bind_edited_sources
        rels = bind_edited_sources(message, images, rels, revisions or {}, failures or set())

    warnings, refs = [], []
    suggested = _layout_suggestion(output_root, rels, message, {}, warnings, refs)
    if paper:
        from web_frontend.backend.paper_figure_service import create_paper_figure, paper_options

        try:
            options, notes = paper_options(message, suggested=suggested, sources=rels)
            result = create_paper_figure(output_root, rels, options, instruction=message)
            result.setdefault("visual_warnings", []).extend(warnings + notes)
            return result
        except (ValueError, RuntimeError) as exc:
            raise ImageMergeError(str(exc)) from exc

    return _save_grid(output_root, rels, {**suggested, **parse_merge_options(message)},
                      message, filename=filename, warnings=warnings, refs=refs)


def _grid_digests(root, sources):
    from .paper_figure_service import source_digests

    try:
        return source_digests(root, sources)
    except (ValueError, OSError) as exc:
        raise ImageMergeError(str(exc)) from exc


def _save_grid(root, sources, patch, message, *, filename=None, previous=None, warnings=None, refs=None):
    from .visual_edit_journal import record_edit
    from .visual_validation import validate_merge_options

    old = (previous or {}).get("options") or {}
    before = _grid_digests(root, sources)
    if previous and previous.get("source_sha256") and previous["source_sha256"] != before:
        raise ImageMergeError("子图版本发生变化，请重新选择原图")
    checked = validate_merge_options(options=patch,sources=sources)
    warnings = (warnings or []) + checked["warnings"]
    if checked["errors"]:
        raise ImageMergeError("；".join(checked["errors"]))
    accepted = checked["accepted_options"]
    if accepted.get("label_mode")=="custom" and not accepted.get("custom_labels"):
        accepted.pop("label_mode")
        warnings.append("没有可用的自定义标签")
    opts = apply_merge_options(old, accepted)
    layout = grid_layout(sources, opts.get("cols"), opts["label_mode"], opts.get("custom_labels"))
    cols = layout.cols
    changes = {k:v for k,v in opts.items() if old.get(k)!=v}
    if previous:
        if cols == compute_cols(len(sources),old.get("cols")):
            changes.pop("cols",None)
        if opts["label_mode"]=="none":
            changes.pop("label_font_size",None)
        if not changes:
            return dict(edited=False,agent_patch={},visual_warnings=warnings,sources=sources,options=old)
    merged = _render_merged_figure(output_root=root, sources=sources, options=opts, layout=layout)
    target = _resolve_output_png(root,filename or _suggest_merge_filename(sources,cols))
    side = target.with_suffix(".merge.json")
    with TemporaryDirectory(dir=target.parent,prefix=".draft-") as work:
        png = Path(work)/target.name
        retry_io(lambda: merged.save(png,format="PNG",optimize=True))
        with Image.open(png) as im:
            im.verify()
        digest = file_digest(png)
        if before != _grid_digests(root, sources):
            raise ImageMergeError("子图在拼图过程中发生变化，请重新选择")
        if previous and digest == previous.get("image_sha256",{}).get("png"):
            return dict(edited=False,agent_patch={},visual_warnings=warnings,sources=sources,options=old)
        meta = dict(version=2,type="merged_figure",sources=sources,options=opts,source_sha256=before,
                    image_sha256={"png":digest},instruction=message,evidence_refs=refs,
                    requested_options=patch, cols_used=cols, previous_rel=(previous or {}).get("rel"),
                    panels=[dict(index=i, source_rel=src, label=layout.labels[i]) for i, src in enumerate(sources)])
        info = Path(work)/side.name
        retry_io(lambda: info.write_text(json.dumps(meta,ensure_ascii=False,allow_nan=False),encoding="utf-8"))
        retry_io(lambda: info.rename(side))
        try:
            retry_io(lambda: png.rename(target))
        except OSError:
            side.rename(info)
            raise
    rel = target.relative_to(root).as_posix()
    result = dict(file=dict(name=rel,path=normalize_display_path(target),size=target.stat().st_size),
                  meta=dict(name=side.relative_to(root).as_posix(),path=normalize_display_path(side)),
                  sources=sources,options=opts,cols_used=cols,evidence_refs=refs,
                  visual_warnings=warnings,edited=bool(previous),agent_patch=changes if previous else {})
    record_edit(result,output_root=root,subdir="merged_figures",event_type="merge_edit" if previous else "merge_create",
                before=old, after=opts, user_instruction=message,
                input_files=[previous["rel"]] if previous else sources)
    return result


def agent_edit_merged_figure(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    message: str,
    target_rel: str | None = None,
    model: str | None = None,
    use_llm: bool = True,
) -> dict[str, Any]:
    output_root = session_work_dir(project_root, storage_slug).resolve()
    merged_list = list_merged_figures(output_root) if not target_rel else [target_rel]
    if not merged_list:
        raise ImageMergeError("当前会话没有可编辑的拼图。请先在 merged_figures/ 中生成拼图。")

    rel = target_rel or resolve_merged_figure_target(message, merged_list)
    if not rel:
        raise ImageMergeError("未找到要编辑的拼图")

    from .gallery import require_current_images

    try:
        require_current_images(output_root, [rel])
    except ValueError as exc:
        raise ImageMergeError(str(exc)) from exc
    png_path, meta = _load_merge_meta(output_root, rel)
    sources = [str(s) for s in meta.get("sources") or []]
    meta["rel"] = rel
    digest = (meta.get("image_sha256") or {}).get(png_path.suffix[1:])
    if digest and file_digest(png_path)!=digest:
        raise ImageMergeError("拼图与保存记录不一致，请重新选择")
    if meta.get("source_sha256") and meta["source_sha256"]!=_grid_digests(output_root, sources):
        raise ImageMergeError("原图已变化，请重新选择子图")
    paper = png_path.suffix.lower() == ".svg" or (meta.get("options") or {}).get("layout") == "paper"
    warnings, refs = [], []
    current = meta.get("options") or {}
    if not paper:
        current = apply_merge_options(DEFAULT_MERGE_OPTIONS, current)
    suggested = (_layout_suggestion(output_root, sources, message, current, warnings, refs,
                                    model=model, parse_edit=not paper) if use_llm and message.strip() else {})
    if paper:
        from web_frontend.backend.paper_figure_service import create_paper_figure, paper_options

        try:
            options, notes = paper_options(message, current, suggested=suggested, sources=sources)
            warnings.extend(notes)
            from agent_c.paper_figure import compose_paper_figure
            old = meta["options"]
            if options == old or compose_paper_figure(output_root, sources, options)[0] == compose_paper_figure(output_root, sources, old)[0]:
                return dict(edited=False, sources=sources, options=old, agent_patch={},
                            visual_warnings=warnings + ["排版没有变化，请检查所选子图是否有可编辑文字及已标记的标题。"])
            result = create_paper_figure(output_root, sources, options, instruction=message,
                                         expected_hashes=meta.get("source_sha256"))
            result.update(edited=True, agent_patch={k: v for k, v in options.items() if v != old.get(k)})
            result.setdefault("visual_warnings", []).extend(warnings)
            return result
        except (ValueError, RuntimeError) as exc:
            raise ImageMergeError(str(exc)) from exc
    return _save_grid(output_root,sources,{**suggested,**parse_merge_options(message)},message,
                      previous=meta,warnings=warnings, refs=refs)


__all__ = ["ImageMergeError", "agent_merge_images", "agent_edit_merged_figure", "merge_images_grid"]
