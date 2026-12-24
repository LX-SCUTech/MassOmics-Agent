"""Figure card 三模块（E 数据支撑 / C 读图观察 / B 图意解读）统一构建。"""
from __future__ import annotations

from typing import Any

ECB_LAYOUT_VERSION = 2
_COMPLETE_STATUSES = frozenset({"rendered"})


def format_figure_interpretation_block(item: dict[str, Any] | None, *, zh: bool = True) -> str:
    if not item:
        return ""
    head = "#### 图意解读\n\n" if zh else "#### Figure interpretation\n\n"
    lines = [head]
    for key, label in (
        ("what_it_shows", "本图说明" if zh else "What this figure shows"),
        ("link_to_objective", "与目标关系" if zh else "Relation to objective"),
        ("relation_to_goal", "与目标关系" if zh else "Relation to objective"),
        ("caveats", "解读边界" if zh else "Caveats"),
    ):
        val = str(item.get(key) or "").strip()
        if val and not any(val in ln for ln in lines[1:]):
            lines.append(f"- **{label}**：{val}")
    return "\n".join(lines) + "\n" if len(lines) > 1 else ""


def format_vision_markdown(obs: dict[str, Any] | None, *, zh: bool = True) -> str:
    if not obs or obs.get("skipped") or obs.get("error"):
        return ""
    patterns = obs.get("visible_patterns") or []
    if not patterns and not obs.get("group_separation"):
        return ""
    head = "#### 读图观察（AI，供参考）\n\n" if zh else "#### Visual observation (AI)\n\n"
    lines = [head]
    for p in patterns:
        if str(p).strip():
            lines.append(f"- {p}")
    gs = str(obs.get("group_separation") or "").strip()
    if gs and gs.upper() != "N/A":
        lines.append(f"- **组间/分组模式**：{gs}" if zh else f"- **Group patterns**: {gs}")
    nf = str(obs.get("notable_features") or "").strip()
    if nf:
        lines.append(f"- **可见要素**：{nf}" if zh else f"- **Notable features**: {nf}")
    boundary = str(obs.get("interpretation_boundary") or "").strip()
    if boundary:
        lines.append(f"- *解读边界*：{boundary}" if zh else f"- *Interpretation limits*: {boundary}")
    return "\n".join(lines) + "\n"


def _has_interpretation(interp: dict[str, Any]) -> bool:
    return bool(
        str(interp.get("what_it_shows") or "").strip()
        or str(interp.get("link_to_objective") or interp.get("relation_to_goal") or "").strip()
        or str(interp.get("caveats") or "").strip()
    )


def build_ecb_blocks(
    fig: dict[str, Any],
    interpretation: dict[str, Any] | None = None,
    *,
    insights_enabled: bool = False,
    zh: bool = True,
) -> dict[str, Any]:
    """仅展示已保存的说明，不从当前设置或方案补写历史解读。"""
    status = str(fig.get("status") or "")
    if status not in _COMPLETE_STATUSES:
        return {}

    narr = fig.get("data_narrative") or {}
    vision = fig.get("vision_observation") or {}
    interp = dict(interpretation or fig.get("interpretation") or {})

    blocks: dict[str, Any] = {}

    # E — 数据支撑
    e_bullets = list(narr.get("bullets") or narr.get("sentences") or [])
    if e_bullets and not narr.get("error"):
        heading = "数据支撑" if zh else "Data support"
        blocks["e"] = {
            "title": "数据支撑" if zh else "Data support",
            "status": "ready",
            "bullets": e_bullets,
            "markdown": f"#### {heading}\n\n" + "\n".join(f"- {b}" for b in e_bullets),
        }
    else:
        msg = str(narr.get("error") or ("没有保存数据说明。" if zh else "No data summary was recorded."))
        blocks["e"] = {
            "title": "数据支撑" if zh else "Data support",
            "status": "placeholder",
            "bullets": [msg],
            "markdown": f"#### {'数据支撑' if zh else 'Data support'}\n\n{msg}",
        }

    # C — 读图观察
    vision_ok = bool(vision) and not vision.get("skipped") and not vision.get("error")
    c_patterns = list(vision.get("visible_patterns") or []) if vision_ok else []
    group_sep = str(vision.get("group_separation") or "").strip() if vision_ok else ""
    if vision_ok and (c_patterns or (group_sep and group_sep.upper() != "N/A")):
        blocks["c"] = {
            "title": "读图观察（AI，供参考）" if zh else "Visual observation (AI)",
            "status": "ready",
            "patterns": c_patterns,
            "group_separation": group_sep,
            "notable_features": str(vision.get("notable_features") or "").strip(),
            "interpretation_boundary": str(vision.get("interpretation_boundary") or "").strip(),
            "markdown": format_vision_markdown(vision, zh=zh).strip(),
        }
    else:
        if vision.get("error"):
            reason = (
                f"读图观察失败：{vision.get('error')}"
                if zh
                else f"Visual observation failed: {vision.get('error')}"
            )
        elif vision.get("skipped"):
            detail = str(vision.get("reason") or "").strip()
            reason = ("读图观察已跳过" if zh else "Visual observation was skipped")
            if detail:
                reason += f": {detail}"
        else:
            reason = str(vision.get("reason") or ("没有保存读图观察。" if zh else "No visual observation was recorded."))
        blocks["c"] = {
            "title": "读图观察（AI，供参考）" if zh else "Visual observation (AI)",
            "status": "placeholder",
            "patterns": [],
            "markdown": f"#### {'读图观察（AI，供参考）' if zh else 'Visual observation (AI)'}\n\n{reason}",
            "placeholder_reason": reason,
        }

    # B — 图意解读
    if _has_interpretation(interp):
        link = str(interp.get("link_to_objective") or interp.get("relation_to_goal") or "").strip()
        blocks["b"] = {
            "title": "图意解读" if zh else "Figure interpretation",
            "status": "ready",
            "source": interp.get("source") or "unknown",
            "what_it_shows": str(interp.get("what_it_shows") or "").strip(),
            "link_to_objective": link,
            "caveats": str(interp.get("caveats") or "").strip(),
            "markdown": format_figure_interpretation_block(interp, zh=zh).strip(),
        }
    else:
        title = "图意解读" if zh else "Figure interpretation"
        msg = "没有保存图意解读。" if zh else "No interpretation was recorded."
        blocks["b"] = {
            "title": title, "status": "placeholder", "source": "unknown", "placeholder_reason": msg,
            "what_it_shows": "", "link_to_objective": "", "caveats": "",
            "markdown": f"#### {title}\n\n{msg}",
        }

    return blocks


def format_ecb_markdown_sections(
    fig: dict[str, Any],
    interpretation: dict[str, Any] | None = None,
    *,
    insights_enabled: bool = False,
    zh: bool = True,
) -> str:
    """将 E/C/B 三模块拼成 Markdown（用于 final_report.md）。"""
    blocks = build_ecb_blocks(
        fig,
        interpretation,
        insights_enabled=insights_enabled,
        zh=zh,
    )
    parts = [str(blocks[k].get("markdown") or "").strip() for k in ("e", "c", "b") if k in blocks]
    return "\n\n".join(p for p in parts if p)


__all__ = [
    "ECB_LAYOUT_VERSION",
    "format_figure_interpretation_block",
    "build_ecb_blocks",
    "format_ecb_markdown_sections",
]
