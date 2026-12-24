"""核对图面修改和实际绘图限制。"""
from __future__ import annotations

import copy
import re
from typing import Any

from agent_c.plotting.plot_theme import _valid_color, sanitize_volcano_plot_patch
from .agent_c.figure_engine.edit_scope import classify_plot_patch
from .analysis_intent import mask_visual_text


def _requested_axes(text):
    allowed, denied = set(), set()
    for part in re.split(r"[，,。；;\n]|但|只改|仅改", mask_visual_text(text).lower()):
        axes = {axis for axis, pattern in (("x", r"横轴|横坐标|x\s*(?:轴|axis)|x[_-](?:min|max)"),
                                          ("y", r"纵轴|纵坐标|y\s*(?:轴|axis)|y[_-](?:min|max)"))
                if re.search(pattern, part)}
        fields = set()
        if not axes and not re.search(r"坐标|两轴|双轴|axes|axis", part):
            continue
        if re.search(r"范围|上下限|limits?|\brange\b", part):
            fields.update(("min", "max"))
        if re.search(r"下限|最小值|[_-]min", part):
            fields.add("min")
        if re.search(r"上限|最大值|[_-]max", part):
            fields.add("max")
        if (axes or re.search(r"坐标|axis", part)) and re.search(r"标题|名称|title|label", part) and not re.search(
                r"字号|字体|大小|font", part):
            fields.add("title")
        protected = re.search(r"不|勿|别|禁止|保持|原样|无需|不要|don't|do not|keep|unchanged|without", part)
        if protected and not fields and (axes or "坐标" in part):
            fields.update(("min", "max", "title"))
        target = denied if protected else allowed
        target.update(f"{axis}_{field}" for axis in axes or ("x", "y") for field in fields)
    return allowed - denied


def validate_plot_patch(*, patch, intent, user_instruction, plot_type=""):
    accepted = copy.deepcopy(patch)
    warnings = list(intent.get("warnings", []))
    for key in classify_plot_patch(accepted)["analysis"]:
        accepted.pop(key)
        warnings.append(f"{key} 涉及分析条件，改图不会重新筛选数据")
    if plot_type == "volcano":
        accepted = sanitize_volcano_plot_patch(accepted)
        accepted.pop("reference_lines", None)
        if intent.get("reference_lines"):
            accepted["reference_lines"] = intent["reference_lines"]
    if "score_style" in accepted:
        from agent_c.plotting.plot_theme import normalize_score_style
        if plot_type not in {"pca", "plsda"} or not re.search(
            r"原版|风格|样式|分组外框|original|simca|ggplot|style", mask_visual_text(user_instruction), re.I
        ):
            accepted.pop("score_style")
            warnings.append("未要求切换得分图风格，保留原样。")
        else:
            try:
                accepted["score_style"] = normalize_score_style(accepted["score_style"])
            except ValueError as exc:
                accepted.pop("score_style")
                warnings.append(str(exc))
    if "axes" in accepted:
        axes = accepted.pop("axes")
        permitted = _requested_axes(user_instruction)
        kept = {k: v for k, v in axes.items() if k in permitted} if isinstance(axes, dict) else {}
        if kept != axes:
            warnings.append("已忽略未要求或明确要求保留的坐标设置，分析阈值不变。")
        if kept:
            accepted["axes"] = kept
    if plot_type in ("pca", "plsda"):
        mapping_fields = ("color_by", "color_type", "cluster")
        if not intent.get("color_by") and not intent.get("missing_group") and any(k in accepted for k in mapping_fields):
            warnings.append("未要求更换着色字段，已保留原分组。")
        for key in mapping_fields:
            if intent.get(key) is None:
                accepted.pop(key, None)
            else:
                accepted[key] = intent[key]
        if intent.get("missing_group"):
            accepted.pop("palette", None)
    return {"accepted_patch": accepted, "warnings": warnings}


def check_colors(patch, categories, warnings):
    """只检查本次提交的颜色，保留未改动的原图设置。"""
    for section in ("palette", "colors"):
        if section not in patch:
            continue
        values = patch.pop(section)
        if not isinstance(values, dict):
            warnings.append(f"无效颜色设置 {section}，已忽略")
            continue
        valid = {}
        for key, value in values.items():
            color = _valid_color(value)
            if not color:
                warnings.append(f"无效颜色 {section}.{key}，已忽略")
            elif section == "palette" and categories is not None and key not in categories:
                warnings.append(f"当前分组中没有 {key}，已忽略该颜色")
            else:
                valid[key] = color
        if valid:
            patch[section] = valid


def validate_merge_options(
    *,
    options: dict[str, Any],
    sources: list[str],
) -> dict[str, Any]:
    warnings: list[str] = []
    errors: list[str] = []
    opts = {}
    if len(sources) < 2:
        errors.append("拼图至少需要 2 张源图")
    limits = {"cols": (1, 99, "列数", "列"), "label_font_size": (8, 400, "标签字号", "像素"),
              "gap": (0, 120, "间距", "像素")}
    for key, val in options.items():
        if key in limits:
            if val is None and key=="cols":
                opts[key]=None
                continue
            low, high, label, unit = limits[key]
            if not re.fullmatch(r"[0-9]{1,4}",str(val)) or not low<=int(val)<=high:
                warnings.append(f"已忽略无效的{label}，允许 {low}–{high} {unit}。")
                continue
            opts[key]=min(int(val),len(sources)) if key=="cols" else int(val)
        elif key=="label_mode" and val in ("upper","lower","num","none","custom"):
            opts[key]=val
        elif key=="custom_labels" and isinstance(val,dict):
            labels = {}
            for i,label in val.items():
                if (str(i) in sources or str(i) in map(str,range(len(sources)))) and isinstance(label,str):
                    labels[str(i)]=label
                else:
                    warnings.append(f"忽略无效的子图标签 {i}")
            if labels:
                opts[key]=labels
        else:
            warnings.append(f"忽略不支持的拼图设置 {key}")
    return {"accepted_options":opts, "warnings":warnings, "errors":errors}
