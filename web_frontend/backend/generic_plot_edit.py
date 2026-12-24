"""通用 Agent 改图：对无语义数据源的 PNG，基于 .editable.json + PIL 标题叠加。"""
from __future__ import annotations
import base64
import json
import re
from pathlib import Path
from typing import Any

from src.platform_utils import normalize_display_path

from web_frontend.backend.anti_hallucination import (
    GENERIC_PLOT_EDIT_SYSTEM_GUARD,
    messages_with_system,
)
from web_frontend.backend.image_edits import (
    decode_png, publish_edit, read_edit, png_data_uri,
)
from agent_c.plotting.json_parse import extract_first_json_object
from web_frontend.backend.session_storage import edited_plots_dir, session_work_dir
from web_frontend.backend.plot_versioning import (
    canonical_plot_base,
    find_effective_plot_rel,
    stable_intent_filename,
)
from web_frontend.backend.web_llm import WebLLMClient


class GenericPlotEditError(Exception):
    pass


def _heuristic_title_patch(instruction: str) -> dict[str, Any] | None:
    """从「标题改成 XXX」类自然语言提取 patch，失败返回 None。"""
    text = (instruction or "").strip()
    if not text:
        return None
    patterns = [
        r"(?:把|将)?标题(?:改成|改为|修改为|设为|换成)\s*[「『\"“](.+?)[」』\"”]\s*$",
        r"(?:把|将)?标题(?:改成|改为|修改为|设为|换成)\s*[「『\"']?(.+?)[」』\"']?\s*$",
        r"(?:change|set)\s+(?:the\s+)?title\s+to\s+[\"']?(.+?)[\"']?\s*$",
        r"title\s*[:=]\s*[\"']?(.+?)[\"']?\s*$",
    ]
    for pat in patterns:
        m = re.search(pat, text, flags=re.IGNORECASE)
        if m:
            title = m.group(1).strip().rstrip("。．.！!")
            if title and "字号" not in title and "放大" not in title:
                return {"title": title}
    return None


def parse_generic_edit_instruction(
    *,
    instruction: str,
    current_meta: dict[str, Any],
    source_name: str,
    model: str | None = None,
) -> dict[str, Any]:
    if not instruction.strip():
        raise GenericPlotEditError("改图说明不能为空")
    from web_frontend.backend.plot_edit_registry import is_redraw_only_request

    if is_redraw_only_request(instruction):
        return {}

    from .plot_edit_agent import font_change, single_font_change
    current_meta = {k:current_meta[k] for k in ("title","title_size","title_color","title_position") if k in current_meta}
    font = font_change(instruction, {"title":current_meta.get("title_size",28)})
    if font and "title" not in font:
        raise GenericPlotEditError("普通图片仅支持修改标题，请使用手动编辑处理其他标注")
    font_patch = {"title_size":font["title"]} if font else {}
    title_patch = _heuristic_title_patch(instruction)
    if font_patch and not title_patch and single_font_change(instruction):
        return font_patch
    if title_patch and not font_patch and single_font_change(instruction):
        return title_patch

    prompt = f"""你是图表样式编辑助手。根据用户要求，输出对可编辑图元数据的 JSON patch。
只输出一个 JSON 对象，不要 markdown。

当前图文件: {source_name}
当前元数据:
{json.dumps(current_meta, ensure_ascii=False, indent=2)}

用户要求:
{instruction.strip()}

可修改字段（只返回需要改的键）:
{{
  "title": "新标题",
  "title_position": "top-center|top-left|top-right",
  "title_color": "#RRGGBB",
  "title_size": 28
}}

规则:
- 未提及的字段不要返回
- 只改字号时不要返回 title，必须保留当前标题
- 「放大/缩小 N 个字号」基于当前 title_size 加减后输出绝对值
- 颜色必须是 #RRGGBB
- title_size 范围 12-72
- 不要编造源图路径；不要声称已重绘或已保存文件
- 不要 markdown 或解释文字
"""
    # 常见「改标题」指令可无 LLM，避免配置/网络问题时完全不可用
    heuristic = title_patch or font_patch
    try:
        llm = WebLLMClient(model=model)
        raw = llm.think_complete(
            messages_with_system(GENERIC_PLOT_EDIT_SYSTEM_GUARD, prompt),
            temperature=0.0,
            max_tokens=1024,
        )
    except ValueError as exc:
        if heuristic:
            return heuristic
        raise GenericPlotEditError(str(exc)) from exc
    except Exception as exc:
        if heuristic:
            return heuristic
        raise GenericPlotEditError(f"LLM 调用失败：{exc}") from exc

    if not raw:
        if heuristic:
            return heuristic
        raise GenericPlotEditError("LLM 未返回有效内容，请检查 API 配置")
    patch = extract_first_json_object(raw)
    if not patch or not isinstance(patch, dict):
        if heuristic:
            return heuristic
        raise GenericPlotEditError("无法解析模型返回的改图设置，请重试")
    if font_patch and not title_patch:
        patch.pop("title",None)
    return {**patch, **font_patch, **(title_patch or {})}


def apply_generic_plot_edit(
    *,
    project_root: Path,
    storage_slug: str,
    source_rel: str,
    instruction: str,
    model: str | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    output_root = session_work_dir(project_root, storage_slug).resolve()
    eff = find_effective_plot_rel(output_root, source_rel)
    use_rel = eff.get("effective_rel") or source_rel
    source = (output_root / use_rel).resolve()
    try:
        source.relative_to(output_root)
    except ValueError as exc:
        raise GenericPlotEditError("只能编辑会话输出目录中的图片") from exc
    if not source.is_file() or source.suffix.lower() != ".png":
        raise GenericPlotEditError(f"找不到 PNG：{source_rel}")

    from agent_c.plotting.annotations import compose_layers, title_layer, validate_layers
    from fastapi import HTTPException
    try:
        info = read_edit(output_root, source)
    except HTTPException as ex:
        raise GenericPlotEditError(ex.detail) from ex
    if info["kind"] == "plotly":
        raise GenericPlotEditError("请从 Plotly 编辑器继续修改此版本")
    current = info.get("record") or {}
    if current and not current.get("base_png"):
        raise GenericPlotEditError("旧版记录没有可核验底图，请选择原图")
    objects = current.get("objects", [])
    old = next((o for o in objects if o["type"]=="title"), {})
    if old:
        current.update(title=old["text"],title_color=old.get("fill"),title_position=old.get("titlePosition"),
                       title_size=old.get("fontSize"))
    cfg = source.with_suffix(".plot_config.json")
    if cfg.is_file() and not current:
        current = json.loads(cfg.read_text(encoding="utf-8"))
        current["title_size"] = (current.get("font_size") or {}).get("title")

    patch = parse_generic_edit_instruction(
        instruction=instruction,
        current_meta=current,
        source_name=source.name,
        model=model,
    )

    title = str(patch.get("title") or current.get("title") or Path(eff.get("original_rel") or use_rel).stem.replace("_", " "))
    title_position = str(patch.get("title_position") or current.get("title_position") or "top-center")
    title_color = str(patch.get("title_color") or current.get("title_color") or "#111827")
    title_size = int(patch.get("title_size") or current.get("title_size") or 28)
    title_size = max(12, min(72, title_size))

    base = eff.get("base") or canonical_plot_base(use_rel)
    preserved = eff.get("original_rel") or use_rel
    unsupported = set(patch) - {"title", "title_color", "title_size", "title_position"}
    if title_position not in {"top-left","top-center","top-right"}:
        raise GenericPlotEditError("不支持该标题位置")
    raw_url = current.get("base_png") or png_data_uri(source)
    raw, (width,height) = decode_png(raw_url)
    layer = title_layer(width,title,title_size,title_color,title_position,old)
    if old and "title_position" not in patch:
        for key in ("x","y","align","width"):
            if key in old:
                layer[key] = old[key]
    layers = [layer if obj is old else obj for obj in objects] if old else [*objects, layer]
    try:
        validate_layers(layers)
    except (KeyError, TypeError, ValueError) as exc:
        raise GenericPlotEditError(f"图层数据无效：{exc}") from exc

    before_keys = {
        "title": current.get("title"),
        "title_size": current.get("title_size"),
        "title_color": current.get("title_color"),
        "title_position": current.get("title_position"),
    }
    after_keys = {
        "title": title,
        "title_size": title_size,
        "title_color": title_color,
        "title_position": title_position,
    }
    changed = {
        k: {"from": before_keys[k], "to": after_keys[k]}
        for k in before_keys
        if before_keys[k] != after_keys[k]
    }
    if not any(key in changed for key in patch):
        raise GenericPlotEditError("标题未发生变化，保留当前版本")
    rendered = compose_layers(raw, layers)
    url = "data:image/png;base64," + base64.b64encode(rendered).decode()
    state = dict(version=2, title=title,title_size=title_size,title_color=title_color,
                 title_position=title_position, width=width,height=height,objects=layers,
                 base_png=raw_url, last_instruction=instruction,edit_mode="generic")
    target,sidecar = publish_edit(output_root,edited_plots_dir(output_root),source,
                                  Path(filename or stable_intent_filename(base)).stem,url,state,"editable")
    rel_png = target.relative_to(output_root).as_posix()
    config_diff = dict(changed=changed, added={}, removed={}, summary="已更新标题")
    stat = target.stat()
    return {
        "file": {
            "name": rel_png,
            "path": normalize_display_path(target),
            "size": stat.st_size,
        },
        "editable": {
            "name": sidecar.relative_to(output_root).as_posix(),
            "path": normalize_display_path(sidecar),
        },
        "source_rel": preserved,
        "effective_rel": rel_png,
        "plot_base": base,
        "plot_type": "generic",
        "edit_mode": "generic",
        "agent_patch": patch,
        "visual_warnings": ["未支持的修改：" + "、".join(sorted(unsupported))] if unsupported else [],
        "config_diff": config_diff,
    }


__all__ = [
    "GenericPlotEditError",
    "apply_generic_plot_edit",
    "parse_generic_edit_instruction",
]
