"""首次出图使用现有配置和基线样式，另记可供参考的文献。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Callable

from agent_c.plotting.literature_plot_knowledge import env_enabled, evidence_origin
from agent_c.plotting.plot_theme import initial_plot_defaults, normalize_plot_config, overlay_plot_defaults

# 仅固定用途的颜色需要同步到编辑色板。分组名由数据提供，可能与颜色键同名。
_FIXED_COLOR_PLOTS = {
    "volcano", "vip_bar", "degree_hist", "cosine_hist", "precursor_mass_diff", "pearson_hist",
    "mass2motif_fragments", "annotation_propagation", "kegg_barplot", "mass2motif_network",
    "splot", "opls_outlier", "roc_auc_hist", "log2fc_hist", "plsda_permutation", "oplsda_permutation",
}


def resolve_figure_style(
    *,
    plot_type: str,
    goal_text: str = "",
    instruction: str = "",
    results_dir: str | Path | None = None,
    use_literature: bool = True,
    max_cards: int = 4,
) -> dict[str, Any]:
    """返回基线样式与可核验的匹配资料。匹配不表示已经采用。"""
    if not plot_type:
        return _empty_style()

    style: dict[str, Any] = {
        "patch": initial_plot_defaults(plot_type),
        "journal": None,
        "title_suggestion": {"pca": "PCA Score Plot", "plsda": "PLS-DA Score Plot"}.get(plot_type, ""),
        "evidence_refs": [],
        "matched": [],
        "warnings": [],
        "applied_fields": ["publication_baseline"],
        "source": "baseline",
    }

    if not use_literature or not env_enabled():
        return style

    try:
        from agent_c.plotting.literature_evidence import collect_evidence_cards

        cards = collect_evidence_cards(
            plot_type=plot_type,
            goal_text=goal_text,
            instruction=instruction,
            max_cards=max_cards,
            results_dir=results_dir, warnings=style["warnings"],
        )
    except Exception as exc:
        style["warnings"].append(f"绘图资料暂不可用（{type(exc).__name__}）")
        return style

    if not cards:
        return style

    style["matched"] = list(dict.fromkeys(c["skill_id"] for c in cards if c.get("skill_id")))

    style["evidence_refs"] = [
        {
            **evidence_origin(c),
            "evidence_id": c.get("evidence_id"),
            "skill_id": c.get("skill_id"),
            "doi": c.get("doi"),
            "claim_type": c.get("claim_type"),
            "quote": (c.get("quote") or "")[:200],
        }
        for c in cards
    ]

    return style


def _empty_style() -> dict[str, Any]:
    return {
        "patch": {},
        "journal": None,
        "title_suggestion": "",
        "evidence_refs": [],
        "matched": [],
        "warnings": [],
        "applied_fields": [],
        "source": "none",
    }


def _is_placeholder_title(title: str, weak_titles: list[str] | None) -> bool:
    """方案常把 figure_id / plot_type 当标题占位，这类标题可被默认标题替换。"""
    t = (title or "").strip().lower()
    if not t:
        return True
    if re.fullmatch(r"(figure|fig|图)\s*\d+", t):
        return True
    return any(t == str(w).strip().lower() for w in (weak_titles or []) if w)


def build_initial_plot_config(
    *,
    plot_type: str,
    plan_hint: dict[str, Any] | None = None,
    normalize_config: Callable[..., dict[str, Any]] | None = None,
    title: str = "",
    color_keys: list[str] | None = None,
    goal_text: str = "",
    results_dir: str | Path | None = None,
    use_literature: bool = True,
    weak_titles: list[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """构造首次出图的 plot_config。

    优先级：方案 hint > 基线样式 > 系统默认。
    ``weak_titles`` 中的标题视为占位符，允许被默认标题替换。
    Returns: (plot_config, style)
    """
    style = resolve_figure_style(
        results_dir=results_dir,
        plot_type=plot_type,
        goal_text=goal_text,
        use_literature=use_literature,
    )
    hint = dict(plan_hint or {})
    raw = overlay_plot_defaults(style.get("patch") or {}, hint)

    # 方案显式标题优先；占位式标题（Figure 1 / plot_type）让位给默认标题
    hint_title = str(hint.get("title") or "").strip()
    effective_title = hint_title or (title or "").strip()
    suggestion = str(style.get("title_suggestion") or "")
    if not hint_title and _is_placeholder_title(effective_title, weak_titles):
        effective_title = suggestion
    if effective_title:
        raw["title"] = effective_title

    config = (normalize_config or normalize_plot_config)(raw, plot_type=plot_type, color_keys=color_keys or [])
    # 固定用途的色板与实际渲染颜色保持一致。
    colors = config.get("colors") if isinstance(config.get("colors"), dict) else {}
    palette = config.get("palette") if isinstance(config.get("palette"), dict) else {}
    if plot_type in _FIXED_COLOR_PLOTS:
        for key in palette.keys() & colors.keys():
            palette[key] = colors[key]

    if style.get("matched") or style.get("applied_fields"):
        config["literature_style"] = {
            "source": style.get("source"),
            "journal": None,
            "matched": style.get("matched") or [],
            "applied_fields": style.get("applied_fields") or [],
            "evidence_refs": style.get("evidence_refs") or [],
            "warnings": style.get("warnings") or [],
        }
    return config, style


__all__ = ["resolve_figure_style", "build_initial_plot_config"]
