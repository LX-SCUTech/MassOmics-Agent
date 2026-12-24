"""读取历史报告的图卡及其已保存的说明。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from agent_c.figure_ecb import build_ecb_blocks


def _png_rel(fig: dict[str, Any], results_root: Path, out_dir: Path | None = None) -> str | None:
    """Resolve historical session paths and report-relative paths without guessing a basename."""
    raw = str(fig.get("rel") or fig.get("png") or "").strip()
    if not raw:
        return None
    path = Path(raw)
    root = results_root.resolve()
    bases = [root]
    if out_dir and not path.is_absolute():
        if path.parts[:1] == ("figures",):
            bases = [out_dir]
        elif not fig.get("rel"):
            bases = [out_dir, root]
    for base in bases:
        candidate = (base / path).resolve()
        if candidate.is_relative_to(root) and candidate.is_file():
            return candidate.relative_to(root).as_posix()
    return None


def figure_card_from_figure(
    fig: dict[str, Any],
    *,
    interpretation: dict[str, Any] | None = None,
    results_root: Path,
    out_dir: Path | None = None,
    zh: bool = True,
    insights_enabled: bool = False,
) -> dict[str, Any]:
    fid = str(fig.get("figure_id") or "")
    blocks = build_ecb_blocks(
        fig,
        interpretation,
        insights_enabled=insights_enabled,
        zh=zh,
    )

    return {
        "figure_id": fid,
        "plot_type": fig.get("plot_type") or "",
        "status": fig.get("status") or "",
        "rel": _png_rel(fig, results_root, out_dir),
        "caption": str(fig.get("caption") or "").strip(),
        "source": fig.get("source") or "agent_c",
        "blocks": blocks,
        "quality": fig.get("quality") or {},
        "layout_manifest": fig.get("layout_manifest"),
        **{key: fig[key] for key in ("collision_audit", "panel_alignment", "facts", "missing_reason")
           if key in fig},
    }


def build_figure_cards(
    report_figures: list[dict[str, Any]],
    figure_interpretations: dict[str, dict[str, Any]],
    *,
    results_root: Path,
    out_dir: Path | None = None,
    zh: bool = True,
    insights_enabled: bool = False,
) -> list[dict[str, Any]]:
    return [
        figure_card_from_figure(
            fig,
            interpretation=figure_interpretations.get(str(fig.get("figure_id") or "")),
            results_root=results_root,
            out_dir=out_dir,
            zh=zh,
            insights_enabled=insights_enabled,
        )
        for fig in report_figures
    ]
