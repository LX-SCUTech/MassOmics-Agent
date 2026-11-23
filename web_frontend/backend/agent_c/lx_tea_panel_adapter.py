"""配方 panels 拼图。部署版茶论文图没有这条路径，由这里补上。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

from web_frontend.backend.agent_c import tea_paper_plots as tea

_PANEL_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _panel_text(panel: Any) -> str:
    if isinstance(panel, dict):
        return str(panel.get("title") or panel.get("kind") or "")
    return str(panel or "")


def _panel_kind(text: str) -> str:
    lowered = text.lower()
    if "permutation" in lowered:
        return "permutation"
    if "hca" in lowered or "cluster" in lowered:
        return "hca"
    if "network" in lowered:
        return "network"
    if "pls" in lowered:
        return "plsda"
    if "pca" in lowered:
        return "pca"
    if "differential" in lowered or "heatmap" in lowered or "metabolite" in lowered:
        return "heatmap"
    return "unknown"


def _draw_hca_panel(ax, data_dir: Path, plot_config: dict[str, Any], letter: str) -> None:
    path = data_dir / "hca_matrix.csv"
    if not path.is_file():
        ax.set_axis_off()
        ax.text(0.5, 0.5, "Missing hca_matrix.csv", ha="center", fontproperties=tea._cjk(9), color="#888888")
        tea._panel_letter(ax, letter)
        return
    df = tea._read_csv(path)
    if str(df.columns[0]).lower() in {"sample", "sample_id"} or df.columns[0] == "Sample":
        df = df.set_index(df.columns[0])
    mat = df.apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    im = ax.imshow(mat, aspect="auto", cmap=str(plot_config.get("cmap") or "viridis"))
    ax.set_yticks(range(min(len(df.index), 20)))
    ax.set_yticklabels(list(df.index.astype(str))[:20], fontproperties=tea._cjk(6))
    ax.set_xticks([])
    ax.set_title("HCA", fontproperties=tea._cjk(10, bold=True))
    ax.figure.colorbar(im, ax=ax, fraction=0.04)
    tea._panel_letter(ax, letter)
    _apply_paper_ax(ax, plot_config)


def _draw_permutation_panel(ax, data_dir: Path, plot_config: dict[str, Any], letter: str) -> None:
    path = data_dir / "plsda_permutation.csv"
    if not path.is_file():
        ax.set_axis_off()
        ax.text(0.5, 0.5, "Missing plsda_permutation.csv", ha="center", fontproperties=tea._cjk(9), color="#888888")
        tea._panel_letter(ax, letter)
        return
    dfp = tea._read_csv(path)
    if not {"R2", "Q2"} <= set(dfp.columns):
        ax.set_axis_off()
        ax.text(0.5, 0.5, "Permutation table has no R2/Q2", ha="center", fontproperties=tea._cjk(9), color="#888888")
        tea._panel_letter(ax, letter)
        return
    pcol = "permutation" if "permutation" in dfp.columns else dfp.columns[0]
    ax.scatter(dfp[pcol], dfp["R2"], s=10, alpha=0.6, color="#4C72B0", label="R²")
    ax.scatter(dfp[pcol], dfp["Q2"], s=10, alpha=0.6, color="#C44E52", label="Q²")
    ax.axhline(float(dfp["R2"].iloc[0]), color="#4C72B0", ls="--", lw=0.9)
    ax.axhline(float(dfp["Q2"].iloc[0]), color="#C44E52", ls="--", lw=0.9)
    ax.set_title("Permutation", fontproperties=tea._cjk(10, bold=True))
    ax.legend(prop=tea._cjk(7), frameon=False)
    _apply_paper_ax(ax, plot_config)
    tea._panel_letter(ax, letter)


def _draw_abundance_panel(ax, data_dir: Path, letter: str) -> None:
    abund = data_dir / "differential_metabolites_abundance.csv"
    if not abund.is_file():
        abund = data_dir / "volatile_differential_abundance.csv"
    if not abund.is_file():
        ax.set_axis_off()
        ax.text(0.5, 0.5, "Missing differential abundance", ha="center", fontproperties=tea._cjk(9), color="#888888")
        tea._panel_letter(ax, letter)
        return
    dfa = tea._read_csv(abund)
    if str(dfa.columns[0]).lower() in {"compound", "feature", "metabolite", "name"}:
        dfa = dfa.set_index(dfa.columns[0])
    cols = [c for c in dfa.columns if c in tea.GRADE_ORDER] or [
        c for c in dfa.columns if str(c).lower() not in {"vip", "class", "name"}
    ]
    mat = dfa[cols].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    im = ax.imshow(mat, aspect="auto", cmap="YlOrRd")
    ax.set_xticks(range(len(cols)))
    ax.set_xticklabels([str(c) for c in cols], rotation=30, ha="right", fontproperties=tea._cjk(8))
    ax.set_yticks(range(len(dfa)))
    ax.set_yticklabels(list(dfa.index.astype(str)), fontproperties=tea._cjk(6))
    ax.set_title("Differential metabolites", fontproperties=tea._cjk(10, bold=True))
    ax.figure.colorbar(im, ax=ax, fraction=0.03)
    tea._panel_letter(ax, letter)


def render_panel_composite(
    data_dir: Path,
    output_path: Path,
    plot_config: dict[str, Any],
    *,
    metadata_csv: Path | None = None,
    panels: list[Any] | None = None,
    fallback_title: str = "",
) -> None:
    """按 recipe panels 排面板。缺表的面板只写缺失文件名。"""
    items = list(panels if panels is not None else plot_config.get("panels") or [])
    if not items:
        items = ["A: PCA", "B: PLS-DA"]
    n = len(items)
    ncols = 3 if n > 3 else max(n, 1)
    nrows = (n + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(3.9 * ncols, 3.5 * nrows), squeeze=False)
    pca_file = "volatile_pca_scores.csv" if (data_dir / "volatile_pca_scores.csv").is_file() else "pca_scores.csv"
    plsda_file = "volatile_plsda_scores.csv" if (data_dir / "volatile_plsda_scores.csv").is_file() else "plsda_scores.csv"
    for index, panel in enumerate(items):
        ax = axes[index // ncols][index % ncols]
        text = _panel_text(panel)
        letter = text.split(":", 1)[0].strip()[:1] or _PANEL_LETTERS[index]
        kind = _panel_kind(text)
        if kind == "pca":
            tea._draw_score_ax(ax, data_dir, pca_file, plot_config, plot_type="pca", metadata_csv=metadata_csv, letter=letter, title="PCA")
        elif kind == "plsda":
            tea._draw_score_ax(ax, data_dir, plsda_file, plot_config, plot_type="plsda", metadata_csv=metadata_csv, letter=letter, title="PLS-DA")
        elif kind == "network":
            tea._draw_network_ax(ax, data_dir, plot_config, letter, "Molecular network")
        elif kind == "hca":
            _draw_hca_panel(ax, data_dir, plot_config, letter)
        elif kind == "permutation":
            _draw_permutation_panel(ax, data_dir, plot_config, letter)
        elif kind == "heatmap":
            _draw_abundance_panel(ax, data_dir, letter)
        else:
            ax.set_axis_off()
            ax.text(0.5, 0.5, f"Unsupported panel: {text}", ha="center", fontproperties=tea._cjk(8), color="#888888")
    for index in range(n, nrows * ncols):
        axes[index // ncols][index % ncols].set_axis_off()
    fig.suptitle(tea._title_from_config(plot_config, fallback_title), fontproperties=tea._cjk(12, bold=True), y=1.02)
    fig.tight_layout()
    tea._save_fig(fig, output_path)


