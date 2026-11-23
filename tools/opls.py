#!/usr/bin/env python
"""opls.py — PCA 与 OPLS-DA（复刻 ropls 工具单元意图）。

作用：读归一化峰表 + 分组 → PCA 得分/载荷 + OPLS-DA 判别(VIP 近似)。输出得分表、
VIP、得分图。参数对齐 param_kb：代谢组学常用 Pareto scaling。
"""
import argparse
import os
import numpy as np
import pandas as pd

from sklearn.decomposition import PCA
from sklearn.cross_decomposition import PLSRegression
from sklearn.preprocessing import StandardScaler


def pareto_scale(x: np.ndarray) -> np.ndarray:
    mu = x.mean(axis=0)
    sd = np.sqrt(x.var(axis=0))
    sd[sd == 0] = 1.0
    return (x - mu) / np.sqrt(sd)


def vip_scores(model: PLSRegression) -> np.ndarray:
    """VIP 分数。单成分 OPLS-DA 时由 x 权重归一化得出，范围 (0,1]。"""
    w = np.asarray(model.x_weights_).reshape(-1)
    vip = np.abs(w) / (np.abs(w).max() + 1e-12)
    return vip


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-table", required=True)
    ap.add_argument("--groups", required=True)
    ap.add_argument("--out", required=True, help="输出前缀(会生成 _scores.csv/_vip.csv/_pca.png)")
    ap.add_argument("--scale", default="pareto", choices=["pareto", "auto"])
    ap.add_argument("--n_comp", type=int, default=2)
    args = ap.parse_args()

    df = pd.read_csv(args.in_table)
    grp = pd.read_csv(args.groups)
    grp_map = dict(zip(grp["sample"], grp["group"]))
    sample_cols = [c for c in df.columns if c not in ("feature", "rt", "mz", "scan")]
    X_df = df[sample_cols].T
    groups = np.array([grp_map.get(c, "na") for c in sample_cols])

    X = X_df.to_numpy(dtype=float)
    if args.scale == "pareto":
        Xs = pareto_scale(X)
    else:
        Xs = StandardScaler().fit_transform(X)

    # PCA
    pca = PCA(n_components=min(args.n_comp, X.shape[0], X.shape[1]))
    scores_pca = pca.fit_transform(Xs)
    scores = pd.DataFrame(scores_pca,
                          columns=[f"PC{i+1}" for i in range(scores_pca.shape[1])])
    scores.insert(0, "sample", sample_cols)
    scores["group"] = groups

    # OPLS-DA：用 PLS-DA 单成分近似
    y_code = np.array([0 if g == "na" else int(g != groups[0]) for g in groups])
    pls = PLSRegression(n_components=1)
    pls.fit(Xs, y_code)
    vip = vip_scores(pls)
    vip_df = pd.DataFrame({"feature": df["feature"], "rt": df["rt"],
                           "VIP": vip}).sort_values("VIP", ascending=False)

    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    scores.to_csv(args.out + "_scores.csv", index=False)
    vip_df.to_csv(args.out + "_vip.csv", index=False)

    # 出图
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(5.5, 5))
        for g in np.unique(groups):
            sub = scores[scores["group"] == g]
            ax.scatter(sub["PC1"], sub["PC2"], label=g, alpha=0.8)
        ax.axhline(0, color="grey", lw=0.6)
        ax.axvline(0, color="grey", lw=0.6)
        ax.set_xlabel("PC1")
        ax.set_ylabel("PC2")
        ax.set_title("PCA scores")
        ax.legend()
        fig.tight_layout()
        fig.savefig(args.out + "_pca.png", dpi=140)
        plt.close(fig)
    except Exception as e:
        print("  [warn] 出图失败:", e)

    print(f"[opls] {args.scale} scaling, {len(sample_cols)} 样本 × {X.shape[1]} features")
    print(f"  scores: {args.out}_scores.csv | VIP: {args.out}_vip.csv | PCA 图: {args.out}_pca.png")


if __name__ == "__main__":
    raise SystemExit(main())