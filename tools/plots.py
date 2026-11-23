#!/usr/bin/env python
"""plots.py — 代谢组学可视化：火山图、显著差异热图（复刻 matplotlib 工具单元意图）。

作用：读 diff_stats 输出 → 画火山图(log2FC vs -log10p) 与显著 feature 热图。
参数对齐 param_kb：差异特征筛选用 BH-FDR、fold-change 阈值。
"""
import argparse
import os
import numpy as np
import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-stats", required=True, help="diff_stats 输出的 csv")
    ap.add_argument("--in-table", default="", help="归一化峰表(画热图用)")
    ap.add_argument("--out", required=True, help="输出前缀")
    ap.add_argument("--fc", type=float, default=1.5)
    ap.add_argument("--alpha", type=float, default=0.05)
    args = ap.parse_args()

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    stats = pd.read_csv(args.in_stats)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)

    # 火山图
    lfc = stats["log2FC"].to_numpy()
    negp = -np.log10(stats["FDR"].clip(lower=1e-20)).to_numpy()
    sig_mask = (stats["FDR"] < args.alpha) & (np.abs(lfc) >= np.log2(args.fc))
    sig = sig_mask
    fig, ax = plt.subplots(figsize=(6, 5))
    ax.scatter(lfc, negp, s=7, color="#94a3b8", alpha=0.6, label="non-sig")
    if sig.any():
        ax.scatter(lfc[sig.to_numpy()], negp[sig.to_numpy()], s=12,
                   color="#f87171", label=f"{int(sig.sum())} sig")
    ax.set_xlabel("log2(FC)")
    ax.set_ylabel("-log10(FDR)")
    ax.set_title("Volcano plot")
    ax.legend()
    fig.tight_layout()
    fig.savefig(args.out + "_volcano.png", dpi=140)
    plt.close(fig)

    # 热图
    if args.in_table and sig.any():
        table = pd.read_csv(args.in_table)
        sigf = set(stats.loc[sig, "feature"])
        sub = table[table["feature"].isin(sigf)]
        sample_cols = [c for c in sub.columns if c not in ("feature", "rt", "mz", "scan")]
        if len(sub) > 0:
            mat = sub[sample_cols].to_numpy(dtype=float)
            mat = np.log1p(mat)
            fig, ax = plt.subplots(figsize=(max(4, len(sample_cols) * 0.5),
                                            max(3, len(sub) * 0.4)))
            im = ax.imshow(mat, cmap="RdBu_r", aspect="auto")
            ax.set_yticks(range(len(sub)))
            ax.set_yticklabels(sub["feature"], fontsize=7)
            ax.set_xticks(range(len(sample_cols)))
            ax.set_xticklabels(sample_cols, fontsize=7, rotation=90)
            ax.set_title("Significant features heatmap (log)")
            fig.colorbar(im, ax=ax, shrink=0.6)
            fig.tight_layout()
            fig.savefig(args.out + "_heatmap.png", dpi=140)
            plt.close(fig)

    print(f"[plots] 火山图 → {args.out}_volcano.png; 热图(若有) → {args.out}_heatmap.png")


if __name__ == "__main__":
    raise SystemExit(main())