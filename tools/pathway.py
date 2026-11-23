#!/usr/bin/env python
"""pathway.py — 通路富集分析（复刻 MetaboAnalyst 通路富集意图，超几何检验）。

作用：读显著差异代谢物(KEGG C 号) → 与 KEGG 通路库映射 → 超几何富集 →
输出富集表 + 气泡图。参数对齐 param_kb：over-representation(超几何)稳健。

数据源两种：
- 真实 KEGG（--species hsa）：`rest.kegg.jp/list/pathway/<org>` 拉通路列表 →
  `get/<pathway>` 的 COMPOUND 段正则抓 C 号 → 本地缓存(JSON)。旧 `link/compound`
  端点返回空，应使用本方法。
- 内置精简演示库（无 --species 时，输入用代谢物名）。
"""
import argparse
import json
import os
import re
import urllib.request

import numpy as np

KEGG_REST = "https://rest.kegg.jp"
USER_AGENT = "metab-agent/0.1"
COMPOUND_RE = re.compile(r"C\d{5}")

# 演示内置通路-代谢物(名字)映射
PATHWAY_LIB = {
    "Tryptophan metabolism": ["tryptophan", "kynurenine", "serotonin", "indole"],
    "Glycolysis / Gluconeogenesis": ["glucose", "pyruvate", "lactate", "glucose-6p"],
    "Citrate cycle (TCA)": ["citrate", "alpha-ketoglutarate", "succinate", "malate"],
    "Aminoacyl-tRNA biosynthesis": ["leucine", "isoleucine", "valine", "phenylalanine"],
    "Fatty acid biosynthesis": ["palmitate", "stearate", "acetate"],
    "Alanine, aspartate and glutamate metabolism": ["alanine", "aspartate", "glutamate", "glutamine"],
    "Purine metabolism": ["adenosine", "inosine", "guanosine", "uric acid"],
    "Cysteine and methionine metabolism": ["cysteine", "methionine", "taurine"],
    "Arginine and proline metabolism": ["arginine", "proline", "ornithine", "citrulline"],
    "Pyrimidine metabolism": ["uracil", "cytidine", "thymine"],
}


def _kegg_get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def list_pathways(org):
    raw = _kegg_get(f"{KEGG_REST}/list/pathway/{org}")
    return [line.split("\t")[0].strip() for line in raw.strip().splitlines()
            if "\t" in line]


def get_compounds(pid):
    """从 get/<pathway> 的 COMPOUND 段取 C 号集合。"""
    raw = _kegg_get(f"{KEGG_REST}/get/{pid}")
    in_comp = False
    comps = []
    for line in raw.splitlines():
        if line.strip().startswith("COMPOUND"):
            in_comp = True
            continue
        if in_comp and line.strip():
            # 有缩进的为属于 COMPOUND 的续行；无缩进表示进入下一顶级字段
            if line[0].isspace():
                comps.extend(COMPOUND_RE.findall(line))
            else:
                in_comp = False
    return sorted(set(comps))


def build_kegg_library(org, cache_dir, force=False):
    """拉取 KEGG 通路-代谢物映射并缓存为 JSON。返回 {pathway_id: [cids], ...}。

    可断点续传：每 20 条写盘一次并覆盖缓存，中断后重跑会跳过已完成通路。
    """
    os.makedirs(cache_dir, exist_ok=True)
    cache_path = os.path.join(cache_dir, f"kegg_pathways_{org}.json")
    lib = {}
    if os.path.exists(cache_path):
        with open(cache_path, encoding="utf-8") as f:
            lib = json.load(f)
        if not force:
            print(f"[pathway] 载入 KEGG 缓存 {cache_path} ({len(lib)} 通路)")
    pwids = list_pathways(org)
    todo = [p for p in pwids if p not in lib] if not force else pwids
    print(f"[pathway] KEGG {org}: 共 {len(pwids)} 通路, 待拉取 {len(todo)} ...")
    fail = 0
    for i, pid in enumerate(todo):
        try:
            comps = get_compounds(pid)
            if comps:
                lib[pid] = comps
        except Exception:
            fail += 1
        if i and i % 20 == 0:
            _save(lib, cache_path)
            print(f"    ... {len(lib)}/{len(pwids)}")
    _save(lib, cache_path)
    print(f"[pathway] 拉取完成: {len(lib)} 通路, 失败 {fail} → 缓存 {cache_path}")
    return lib


def _save(lib, cache_path):
    tmp = cache_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(lib, f, ensure_ascii=False)
    os.replace(tmp, cache_path)


def fisher_enrich(input_ids: set, lib: dict, total_metabs: int) -> list[dict]:
    from scipy.stats import hypergeom
    results = []
    n_in = len(input_ids)
    for pw, members in lib.items():
        hit = len(input_ids & set(members))
        if hit == 0:
            continue
        pval = hypergeom.sf(hit - 1, total_metabs, len(members), n_in)
        results.append({"pathway": pw, "hit": hit, "lib_size": len(members),
                        "pval": round(float(pval), 4),
                        "metabolites": ", ".join(sorted(input_ids & set(members)))})
    results.sort(key=lambda r: r["pval"])
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--in-metabs", required=True, help="每行一个代谢物名或 KEGG C 号")
    ap.add_argument("--out", required=True)
    ap.add_argument("--background", type=int, default=2000,
                    help="背景代谢物总数（演示默认 2000）")
    ap.add_argument("--species", default=None,
                    help="KEGG 物种代码(如 hsa)。提供则用真实 KEGG 通路库")
    ap.add_argument("--cache", default=None, help="KEGG 缓存目录(默认 data/kegg_cache)")
    args = ap.parse_args()

    with open(args.in_metabs, "r", encoding="utf-8") as f:
        raw = {line.strip() for line in f if line.strip()}
    cid_input = {x.upper() for x in raw if COMPOUND_RE.match(x.upper())}

    if args.species:
        cache = args.cache or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "data", "kegg_cache")
        lib = build_kegg_library(args.species, cache)
        ids = cid_input
        if not ids:
            print("[err] KEGG 模式需输入 C 号（如 C00031）；当前为代谢物名，无法自动映射")
            return 1
    else:
        lib = {k: v for k, v in PATHWAY_LIB.items()}
        ids = {x.lower() for x in raw}

    if not ids:
        print("[err] 空输入")
        return 1

    results = fisher_enrich(ids, lib, args.background)
    import pandas as pd
    out_dir = os.path.dirname(args.out)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    df = pd.DataFrame(results)
    df.to_csv(args.out, index=False)
    print(f"[pathway] 输入 {len(ids)} 代谢物, 富集 {len(df)} 条通路 → {args.out}")
    for r in results[:5]:
        print(f"  {r['pathway']}: p={r['pval']} hits={r['hit']}/{r['lib_size']}")

    if len(results) > 0:
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            y = np.arange(len(results))
            sizes = [50 + r["hit"] * 40 for r in results]
            colors = [-np.log10(max(r["pval"], 1e-20)) for r in results]
            fig, ax = plt.subplots(figsize=(6.5, max(3, len(results) * 0.4)))
            ax.scatter(colors, y, s=sizes, c=colors, cmap="Reds", alpha=0.8)
            ax.set_yticks(y)
            ax.set_yticklabels([r["pathway"] for r in results], fontsize=8)
            ax.set_xlabel("-log10(p)")
            ax.set_title("Pathway enrichment")
            fig.tight_layout()
            fig.savefig(args.out.replace(".csv", ".png"), dpi=140)
            plt.close(fig)
        except Exception as e:
            print("  [warn] 气泡图失败:", e)


if __name__ == "__main__":
    raise SystemExit(main())