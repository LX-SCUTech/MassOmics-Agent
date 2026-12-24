# 富集分析：MetaboAnalyst(ORA) / mummichog / GSEA(fgsea) / ChemRICH / KEGG compound enrichment
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import warnings
from collections import defaultdict

import numpy as np
import pandas as pd
import scipy.stats

from src.annotation_contracts import normalize_annotations
from src.result_tables import resolve_result_table
from src.table_contracts import read_table
from src.tools.shared.runtime_helpers import _get_rscript, _r_libpaths_prefix


# ====================================================================
# 共享 helper：输入读取、列名解析、KEGG 映射、多重检验、R 脚本执行
# ====================================================================

# 缺少 fgsea 时 R 脚本按此状态码退出，GSEA 可改用 Python 等价实现。
_R_MISSING_EXIT = 20

_MZ_ALIASES = ['mz', 'm/z', 'precursor_mz', 'precursormz', 'mass']
_PVAL_ALIASES = ['pvalue', 'p_value', 'p-value', 'pval', 'p']
_LOG2FC_ALIASES = ['log2fc', 'logfc', 'log2foldchange', 'log2_fc']


def _resolve_col(df, aliases):
    """按别名列表在 DataFrame 中定位实际列名（大小写/分隔符不敏感），找不到返回 None。"""
    lower_map = {}
    for c in df.columns:
        key = str(c).lower().replace(' ', '').replace('-', '').replace('/', '')
        lower_map[key] = c
    for a in aliases:
        key = str(a).lower().replace(' ', '').replace('-', '').replace('/', '')
        if key in lower_map:
            return lower_map[key]
    return None


def _safe_float(v):
    try:
        value = float(v)
    except (TypeError, ValueError):
        return None
    return value if np.isfinite(value) else None


def _resolve_mummichog_statistic_col(df):
    column = _resolve_col(df, _LOG2FC_ALIASES)
    if column is not None:
        values = pd.to_numeric(df[column], errors="coerce").to_numpy(dtype=float)
        if np.isfinite(values).any() and np.any(values[np.isfinite(values)] != 0):
            return column
    alternate = _resolve_col(df, ["statistic", "stat", "f_statistic"])
    # ANOVA may have an empty log2FC column. A measured zero remains valid.
    return alternate if alternate is not None else column


def _numeric_column(df, column, *, label, allow_missing=True, require_finite=True):
    """Parse one numeric column strictly; non-text bad tokens are errors, not zeros.

    Missing/blank/NA cells are allowed only when ``allow_missing``. Any other
    non-numeric token or a non-finite value raises ``ValueError`` naming the
    first few offending rows. Returns a float Series with NaN where allowed
    missing values occurred.
    """
    raw = df[column]
    if pd.api.types.is_bool_dtype(raw.dtype):
        raise ValueError(f"{label} 列 {column!r} 不能使用布尔值")
    parsed = pd.to_numeric(raw, errors="coerce")
    if isinstance(raw.dtype, pd.StringDtype) or raw.dtype == object:
        text = raw.astype("string").str.strip()
        blank = (text.isna() | text.eq("")
                 | text.str.lower().isin(["na", "nan", "none", "null", "n/a"])).fillna(False)
        bad = (parsed.isna() & ~blank).fillna(False)
    else:
        bad = parsed.isna()
    if bad.any():
        examples = ", ".join(
            f"row {int(i) + 1}:{raw.iloc[i]!r}" for i in list(np.flatnonzero(bad.to_numpy()))[:5]
        )
        raise ValueError(
            f"{label} 列 {column!r} 含非数值内容，不能补 0 或跳过: {examples}"
            + (f" 等 {int(bad.sum())} 个" if int(bad.sum()) > 5 else "")
        )
    if not allow_missing and parsed.isna().any():
        rows = ", ".join(str(int(i) + 1) for i in list(np.flatnonzero(parsed.isna().to_numpy()))[:5])
        raise ValueError(f"{label} 列 {column!r} 含缺失值（row {rows}），不能补 0 或跳过")
    values = parsed.to_numpy(dtype=float)
    if require_finite and not np.isfinite(values).all():
        finite_bad = np.flatnonzero(~np.isfinite(values))
        examples = ", ".join(
            f"row {int(i) + 1}:{raw.iloc[i]!r}" for i in finite_bad[:5]
        )
        raise ValueError(f"{label} 列 {column!r} 含非有限数值（inf/-inf）: {examples}")
    return parsed.astype(float)


def _format_r_scalar(value):
    """Render a scalar as a safe R literal (never text-interpolated)."""
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError(f"不能把非有限数值写入 R 脚本: {value!r}")
    if isinstance(value, (bool, np.bool_)):
        return "TRUE" if bool(value) else "FALSE"
    if isinstance(value, (int, np.integer)):
        return f"{int(value)}L"
    if isinstance(value, (float, np.floating)):
        number = float(value)
        if number.is_integer() and abs(number) < 1e15:
            return f"{int(number)}L"
        return repr(number)
    return json.dumps(str(value), ensure_ascii=False)


def _read_differential_table(input_dir, *, role="statistics", annotation_candidates_dir=None,
                             output_dir=None, pvalue_cutoff=0.05, background_scope="feature",
                             require_query_selection=True, selection_mode="ora",
                             output_names=(), mapping_targets=("kegg_id",)):
    """Read the requested statistical/query role; never search sibling runs."""
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import (
            preflight_pathway_outputs, prepare_pathway_input,
        )

        preflight_pathway_outputs(output_dir, *output_names)
        prepared = prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                                         pvalue_cutoff=pvalue_cutoff, background_scope=background_scope,
                                         require_query_selection=require_query_selection,
                                         selection_mode=selection_mode, mapping_targets=mapping_targets)
        frame = prepared.full_background
        frame.attrs["pathway_input_audit"] = prepared.audit
        return frame, str(os.path.join(output_dir, "pathway_statistics_background.csv"))
    path = resolve_result_table(input_dir, role=role)
    df = normalize_annotations(read_table(path), require_id=False)
    if df.empty:
        raise ValueError(f"输入统计表为空: {path}")
    return df, path


def _load_compound_pathway(compound_pathway_path=None):
    """读取本地 KEGG compound→pathway 映射表 (database_file/compound_pathway.tsv)。

    返回 (cpd2path: dict[kegg_id]->set(pathway), path2cpd: dict[pathway]->set(kegg_id))。
    """
    if compound_pathway_path is None:
        base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        compound_pathway_path = os.path.join(base_dir, "../..", "database_file/compound_pathway.tsv")
    if not os.path.exists(compound_pathway_path):
        raise FileNotFoundError(f"本地 KEGG compound-pathway 映射表不存在: {compound_pathway_path}")
    if compound_pathway_path == os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "../..", "database_file/compound_pathway.tsv"):
        from src.tools.shared.pathway_resources import kegg_snapshot_audit
        kegg_snapshot_audit(compound_pathway_path)
    from ._input_evidence import read_pathway_mapping
    path2cpd = read_pathway_mapping(compound_pathway_path, "kegg_id")
    cpd2path = {}
    for pathway, compounds in path2cpd.items():
        for compound in compounds:
            cpd2path.setdefault(compound, set()).add(pathway)
    return cpd2path, path2cpd


def _bh_adjust(pvals):
    """Benjamini-Hochberg FDR 校正；NaN 与空输入按原样处理。"""
    pvals = np.asarray(pvals, dtype=float)
    n = len(pvals)
    if n == 0:
        return pvals
    mask = np.isfinite(pvals)
    out = np.full(n, np.nan)
    idx = np.where(mask)[0]
    if len(idx) == 0:
        return out
    p_finite = pvals[mask]
    order = np.argsort(p_finite)
    p_sorted = p_finite[order]
    m = len(p_sorted)
    mult = p_sorted * m / np.arange(1, m + 1)
    adj = np.minimum.accumulate(mult[::-1])[::-1]
    adj = np.minimum(adj, 1.0)
    out[idx[order]] = adj
    return out


def _holm_adjust(pvals):
    """Holm-Bonferroni 校正（R p.adjust("holm") 同款）。"""
    pvals = np.asarray(pvals, dtype=float)
    n = len(pvals)
    if n == 0:
        return pvals
    mask = np.isfinite(pvals)
    out = np.full(n, np.nan)
    idx = np.where(mask)[0]
    if len(idx) == 0:
        return out
    p_finite = pvals[mask]
    m = len(p_finite)                # R p.adjust：检验数 = 非 NA p 值个数
    order = np.argsort(p_finite)
    adj = p_finite[order] * (m - np.arange(1, m + 1) + 1)
    adj = np.maximum.accumulate(adj)   # 单调不减（Holm 保序）
    adj = np.minimum(adj, 1.0)
    out[idx[order]] = adj
    return out


def _write_summary(output_dir, tool, method, note, nrows, *, uses_local_kegg=True):
    """写工具运行摘要 txt。"""
    path = os.path.join(output_dir, f"{tool}_summary.txt")
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(f"tool: {tool}\n")
        fh.write(f"implementation: {method}\n")
        fh.write(f"result_rows: {nrows}\n")
        fh.write(f"note: {note}\n")
        resource = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "database_file", "compound_pathway.tsv"))
        if uses_local_kegg and os.path.isfile(resource) and ("KEGG" in note or "kegg" in note or tool != "enrichment_analysis_chemrich"):
            import json
            from src.tools.shared.pathway_resources import kegg_snapshot_audit
            fh.write("resource: " + json.dumps(kegg_snapshot_audit(resource), ensure_ascii=False) + "\n")
    return path


def _run_r_script(r_script):
    """执行 R 脚本；只在 R/必需包缺失时返回 False 并允许 Python 等价实现。

    R 脚本约定：缺少必需 R 包时 quit(status=20)。
    """
    try:
        rscript = _get_rscript()
    except FileNotFoundError as e:
        print(f"[R] Rscript 不可用，切换到 Python 等价实现: {e}")
        return False
    with tempfile.NamedTemporaryFile(mode='w', suffix='.R', delete=False) as f:
        f.write(r_script)
        r_file = f.name
    try:
        proc = subprocess.run([rscript, r_file], capture_output=True, text=True)
    finally:
        os.unlink(r_file)
    if proc.returncode == 0:
        return True
    if proc.returncode == _R_MISSING_EXIT:
        print("[R] 缺少必需 R 包，切换到 Python 等价实现。")
        return False
    if (proc.returncode == _R_MISSING_EXIT):
        raise RuntimeError("R 脚本缺少必需 R 包（退出码 20）")
    raise RuntimeError(
        f"[R] R 脚本执行失败 (code={proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}"
    )


def _feature_kegg_ids(df):
    """把每个特征映射到输入中明确提供的 KEGG compound 编号。"""
    feature_col = df.columns[0]
    kegg_col = _resolve_col(df, ['kegg_id', 'kegg'])

    mapping = {}
    for _, row in df.iterrows():
        feat = str(row[feature_col])
        if feat in mapping:
            raise ValueError(f"输入含重复特征 ID: {feat!r}")
        ids = set()
        if kegg_col is not None:
            v = row.get(kegg_col)
            if not pd.isna(v) and str(v).strip() not in ('', 'NA', 'nan'):
                for tok in str(v).split(';'):
                    tok = tok.strip()
                    if tok.startswith('C') and tok[1:].isdigit():
                        ids.add(tok)
        mapping[feat] = ids
    return mapping


def _build_pathway_maps(feature_kegg, cpd2path):
    """由 feature→kegg 与 kegg→pathway 构建 feature→pathway 与 pathway→feature。"""
    feature2path = {}
    for feat, cids in feature_kegg.items():
        paths = set()
        for c in cids:
            paths |= cpd2path.get(c, set())
        if paths:
            feature2path[feat] = paths
    path2feature = {}
    for feat, paths in feature2path.items():
        for p in paths:
            path2feature.setdefault(p, set()).add(feat)
    return feature2path, path2feature


def _mummichog_algorithm_equivalent(df, p_col, feature_kegg, cpd2path,
                                    pvalue_cutoff, min_gs, max_gs,
                                    n_perm=100, modeling='no', *, return_meta=False):
    """mummichog 官方算法等价（v2.7/v3 源码口径；官方无 R 包，全程 Python）。

    官方算法要点（mummichog_official_facts.md §1c，v2.7 functional_analysis.py
    cpd_enrich_test / do_permutations / get_adjust_p_by_permutations 逐字）：
      - 通路一级检验 = Fisher 精确检验（右尾 'greater'），作用在化合物映射
        空间：query = 显著集，background = 参考集，通路大小 = 通路∩参考检出的
        成员数；EASE 修正于 v2.7 起取消（p_EASE = p_FET，"EmpCpd 方法已足够
        严格"）；
      - 置换：从参考列表随机抽等量显著特征、重做映射计数，并把所有通路的
        置换 p 值合并为一个零分布（官方默认 permutation=100；论文原文：
        "Random lists of m/z features are drawn from [reference list] many
        times to estimate the null distribution"）；
      - 调整 p：默认 Berriz 秩法 (rank+1)/(n_perm+1)（论文文献 [44]）；可选
        modeling='gamma'：对 -log10(置换 p) 做 MLE Gamma 拟合，p_adj =
        1 − GammaCDF(−log10(p_FET))；
      - 官方无 BH/Bonferroni/FDR 校正（源码注释："adjusted_p should be model
        p-value, not fdr"），I 类错误控制靠置换经验 p。
    差异标注：官方映射 = m/z×ppm×加合物白名单（pos_default 8 种含同位素）+
    RT 共洗脱分裂 + isobaric 合并 → EmpCpd 空间；本实现映射 = 本地 kegg_id
    注释（feature 级，无 EmpCpd 合并层）；通路库 = 本地 compound_pathway.tsv
    （官方为 KEGG/Recon1/Edinburgh 人的代谢物中心网络模型）。
    """
    feature2path, path2feature = _build_pathway_maps(feature_kegg, cpd2path)
    empty = pd.DataFrame(columns=['pathway', 'pathway_size', 'overlap_size',
                                  'overlap_ratio', 'pvalue', 'padj',
                                  'overlap_empirical_compounds', 'overlap_features'])
    meta = {"degenerate": False, "reason": None, "modeling_used": "rank",
            "modeling_requested": modeling}
    if not path2feature:
        meta.update(degenerate=True, reason="no_mapped_pathways")
        empty.attrs.update(meta)
        return (empty, meta) if return_meta else empty
    p_values = _numeric_column(df, p_col, label="pvalue", allow_missing=False)
    sig = set()
    for idx, row in df.iterrows():
        feat = str(row[df.columns[0]])
        if float(p_values.loc[idx]) < pvalue_cutoff:
            sig.add(feat)
    bg = set(feature2path.keys())      # 参考列表 = 可映射特征（官方 reference list）
    sig &= bg
    q = len(sig)
    if q == 0:
        meta.update(degenerate=True, reason="no_significant_mapped_features")
        empty.attrs.update(meta)
        return (empty, meta) if return_meta else empty
    n_bg = len(bg)

    path_members = {p: set(path2feature[p]) & bg for p in path2feature}
    paths = [p for p, m in path_members.items()
             if min_gs <= len(m) <= max_gs]
    if not paths:
        meta.update(degenerate=True, reason="no_pathways_in_size_range")
        empty.attrs.update(meta)
        return (empty, meta) if return_meta else empty
    if q >= n_bg:
        # 官方 rank 公式 (rank+1)/(n_perm+1) 在显著特征覆盖全部背景时所有置换 p 恒为 1、
        # 秩恒为 0，调整 p 恒为 1/(n_perm+1)，不具备区分度；保留公式但标记退化。
        meta.update(degenerate=True, reason="all_background_features_selected")

    kegg_of = {}
    for feat in bg:
        kegg_of[feat] = ';'.join(sorted(feature_kegg.get(feat, set())))

    def fet_p(g, sig_set):
        """右尾 Fisher 精确检验（官方 cpd_enrich_test 同款）；返回 (p, overlap 数)。"""
        a = len(g & sig_set)
        k = len(g)
        if a == 0:
            return 1.0, 0
        negneg = n_bg + a - k - len(sig_set)
        if min(a, len(sig_set) - a, k - a, negneg) < 0:
            return 1.0, 0
        _, p = scipy.stats.fisher_exact(
            [[a, len(sig_set) - a], [k - a, negneg]], alternative='greater')
        return float(p), a

    # --- 置换零分布（官方 do_permutations：随机抽等量特征重做映射） ---
    ref_list = sorted(bg)
    rng = np.random.default_rng(42)
    permutation_record = []
    permutation_by_path = {path: np.empty(n_perm, dtype=float) for path in paths}
    for j in range(n_perm):
        sample = set(rng.choice(ref_list, size=q, replace=False))
        for path in paths:
            p, _ = fet_p(path_members[path], sample)
            permutation_record.append(p)
            permutation_by_path[path][j] = p
    permutation_record = np.asarray(permutation_record, dtype=float)
    if not np.any(permutation_record < 1.0):
        meta.update(degenerate=True, reason=meta["reason"] or "zero_permutation_distribution")

    gamma_params = None
    if modeling == 'gamma':
        vec = -np.log10(permutation_record)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # 退化记录触发 numpy 除零警告（随后 FitError 走回退）
                gamma_params = scipy.stats.gamma.fit(vec)
        except Exception:
            gamma_params = None
        if gamma_params is None or not np.isfinite(gamma_params).all() or gamma_params[0] <= 0:
            # 退化零分布（如几乎全 1.0 → -log10 全 0）时 Gamma MLE 无定义；
            # 官方 scipy.stats.gamma.fit 在此情形同样报错。实际改用 Berriz 秩法并如实记录。
            gamma_params = None
            meta.update(modeling_used="rank", degenerate=True,
                        reason=meta["reason"] or "gamma_fit_failed")
        else:
            meta.update(modeling_used="gamma")

    rows = []
    for path in paths:
        g = path_members[path]
        p_fet, a = fet_p(g, sig)
        if meta["modeling_used"] == "gamma" and gamma_params is not None:
            a_fit, loc_fit, scale_fit = gamma_params
            adj = float(1.0 - scipy.stats.gamma.cdf(
                -np.log10(p_fet), a_fit, loc_fit, scale_fit))
        else:
            # 每条通路与其 n_perm 次空分布比较，保留官方秩式 (rank+1)/(n_perm+1)。
            null_p = np.sort(permutation_by_path[path])
            rank = int(np.searchsorted(null_p, p_fet, side='left'))
            adj = (rank + 1.0) / (n_perm + 1.0)
        overlap = g & sig
        rows.append({
            'pathway': path,
            'pathway_size': len(g),
            'overlap_size': a,
            'overlap_ratio': round(a / len(g), 4),
            'pvalue': p_fet,           # 原始 FET p（论文："Both FET p-value and adjusted p-value are reported"）
            'padj': adj,               # 置换调整 p（Berriz 秩法 / gamma）——官方默认输出，非 BH-FDR
            'overlap_empirical_compounds': ';'.join(sorted({
                c for f in overlap for c in kegg_of[f].split(';') if c
            })),
            'overlap_features': ';'.join(sorted(overlap)),
        })
    res = pd.DataFrame(rows, columns=empty.columns)
    if len(res):
        res = res.sort_values('pvalue').reset_index(drop=True)
    res.attrs.update(meta)
    return (res, meta) if return_meta else res


def _gsea_missing_result_note():
    return ("后端返回成功却缺少六列主结果(pathway,size,ES,NES,pvalue,padj)或主表文件；"
            "按契约明确报错，不静默切换 Python 等价实现")


# GSEA 结果表列契约（R fgsea / Python 等价实现共同遵守）。无命中时也必须写出
# 这份表头，保证下游 pd.read_csv 得到 0 行表格而非 EmptyDataError。
_GSEA_RESULT_COLUMNS = ['pathway', 'size', 'ES', 'NES', 'pvalue', 'padj']


def _gsea_numeric_ranks(df, fc_col):
    """校验 GSEA 排序输入：返回 {feature: 有限数值分数}。

    语义（与 fgsea 官方硬性要求一致，且保持全量排序）：
      - 缺失值（NaN/None/空串/NA）视为无分数，排除该特征——不当作 0 分参与排序；
      - 非数值文本直接报 ValueError（不得静默当成 0 分或丢掉而得到“成功”结果）；
      - ±Inf 同样报错（fgsea："Not all stats values are finite numbers"）；
      - 重复特征 ID 一律报错（fgsea："Duplicate values in names(stats) not allowed"）；
      - 其余有限数值全部保留并按数值降序排序（不按 p 值截取）。
    """
    feature_col = df.columns[0]
    ranks, bad_values, nonfinite, duplicates, seen = {}, [], [], [], set()
    for _, row in df.iterrows():
        fid = str(row[feature_col])
        if fid in seen:
            duplicates.append(fid)
        seen.add(fid)
        raw = row.get(fc_col)
        if raw is None or (isinstance(raw, str) and raw.strip() == ''):
            continue
        try:
            if pd.isna(raw):
                continue
        except (TypeError, ValueError):
            pass
        try:
            v = float(raw)
        except (TypeError, ValueError):
            bad_values.append(f"{fid}={raw!r}")
            continue
        if not np.isfinite(v):
            nonfinite.append(f"{fid}={raw!r}")
            continue
        ranks[fid] = v
    if duplicates:
        unique_dups = list(dict.fromkeys(duplicates))
        raise ValueError(
            "GSEA 排序输入含重复特征 ID（fgsea 要求 names(stats) 唯一，不能任取一行或平均）: "
            f"{', '.join(unique_dups[:5])}"
            + (f" 等 {len(unique_dups)} 个" if len(unique_dups) > 5 else "")
        )
    if bad_values:
        raise ValueError(
            f"log2FC/排序分数列含非数值内容，无法做 GSEA 排序（请先修正输入表）: "
            f"{', '.join(bad_values[:5])}"
            + (f" 等 {len(bad_values)} 个" if len(bad_values) > 5 else "")
        )
    if nonfinite:
        raise ValueError(
            f"log2FC/排序分数列含非有限数值（inf/-inf），无法做 GSEA 排序: {', '.join(nonfinite[:5])}"
            + (f" 等 {len(nonfinite)} 个" if len(nonfinite) > 5 else "")
        )
    if not ranks:
        raise ValueError("log2FC 列无有效数值，无法做 GSEA")
    return ranks


def _write_gsea_result(res, result_csv):
    """总是写出带表头的 GSEA 结果表（无命中时为零行表，读回可得到空 DataFrame）。"""
    if res is None:
        res = pd.DataFrame(columns=_GSEA_RESULT_COLUMNS)
    else:
        res = res.reindex(columns=_GSEA_RESULT_COLUMNS)
    res.to_csv(result_csv, index=False)
    return res


def _gsea_result_table_status(result_csv):
    """读取 GSEA 主表：缺失/不可读/缺列 -> None（= 计算失败）；否则返回 DataFrame（可为 0 行）。"""
    if not os.path.isfile(result_csv):
        return None
    try:
        table = pd.read_csv(result_csv)
    except Exception:
        return None
    if any(column not in table.columns for column in _GSEA_RESULT_COLUMNS):
        return None
    return table


def _gsea_result_rows(result_csv):
    """读取已写出的 GSEA 结果表行数；结果表缺失、不可读或不符合六列契约返回 None。"""
    table = _gsea_result_table_status(result_csv)
    return None if table is None else len(table)


_GSEA_NO_HIT_NOTE = ("当前排序/映射/集合大小条件下无可报告通路（no-hit）；"
                     "计算已完成但不显著，不代表不存在生物学差异")
_GSEA_FAILED_NOTE = "GSEA 计算未产生可读结果表（计算失败）"
_GSEA_MISSING_PRIMARY_NOTE = "GSEA 后端报告成功但未生成六列主结果表（计算失败）"


def _gsea_outcome_note(result_csv):
    """区分 no-hit（0 行，状态码 no_hit）与计算失败（结果表缺失/不可读，failed）。"""
    nrow = _gsea_result_rows(result_csv)
    if nrow is None:
        return f"status: failed（{_GSEA_FAILED_NOTE}）"
    if nrow == 0:
        return f"status: no_hit（结果表 0 行，表头完整）；{_GSEA_NO_HIT_NOTE}"
    return f"status: ok（{nrow} 条通路结果）"


def _gsea_python_fallback(df, fc_col, feature_kegg, cpd2path,
                          min_gs, max_gs, n_perm):
    """fgsea 算法等价实现（官方口径：Subramanian 2005 / fgsea calcGseaStat）。

    官方算法要点（见 gsea_fgsea_official_facts.md §3，fgsea 1.32.4 源码核对）：
      - ES：加权运行和。命中步增量 |r_j|^p/NR（NR=Σ_{j∈S}|r_j|^p），未命中步增量
        -1/(N-k)；ES 取 max(tops) 与 -min(bottoms) 的较大侧（calcGseaStat 同款；
        论文取 p=1，fgsea gseaParam 默认 1）。
      - NES：ES / 同号零分布 ES 均值（fgsea geZeroMean/abs(leZeroMean) 同款）。
      - 名义 p：按 ES 符号取方向性单侧经验 p，(1+n_extreme)/(1+n_side)
        （fgseaSimpleImpl 同款，含 +1 Laplace 校正）；零分布为随机等大小基因集
        置换（fgsea 口径，非 GSEA 2005 论文的表型置换）。
      - padj：BH（fgsea 官方固定 p.adjust(method="BH")）。
    差异标注：通路集合为本地 m/z→KEGG→pathway 映射构造（非官方基因集）；
    无 log2err 列（简单置换口径）；置换固定种子可复现。
    """
    feature2path, path2feature = _build_pathway_maps(feature_kegg, cpd2path)
    empty = pd.DataFrame(columns=_GSEA_RESULT_COLUMNS)
    # 排序输入先做数值校验（缺失才是“排除”，非数值是错误），再判断是否有可用映射。
    ranks = _gsea_numeric_ranks(df, fc_col)
    if not path2feature:
        return empty
    ranked = sorted(ranks.items(), key=lambda kv: kv[1], reverse=True)
    features = [f for f, _ in ranked]
    N = len(features)
    idx_of = {f: i for i, f in enumerate(features)}
    scores = np.array([float(v) for _, v in ranked])
    p_pow = 1.0  # gseaParam=1（GSEA 2005 论文与 fgsea 默认）

    def es_of(member_idx):
        """加权运行和；返回有符号 ES；官方 calcGseaStat 口径。"""
        k = len(member_idx)
        if k <= 0 or k >= N:
            return 0.0
        s = np.sort(np.asarray(member_idx, dtype=int))
        r_abs = np.abs(scores[s]) ** p_pow
        nr = r_abs.sum()
        if nr <= 0:
            hit_steps = np.full(k, 1.0 / k)
        else:
            hit_steps = r_abs / nr
        hits = np.cumsum(hit_steps)                     # P_hit(i)
        misses = (s - np.arange(k)) / (N - k)           # P_miss(i)
        tops = hits - misses
        max_p = float(tops.max())
        min_p = float((tops - hit_steps).min())          # bottoms = tops - 命中步增量
        if max_p > -min_p:
            return max_p
        if -min_p > max_p:
            return min_p
        return 0.0

    rng = np.random.default_rng(42)
    results = []
    for path, members in path2feature.items():
        m = set(members) & set(features)
        k = len(m)
        if k < min_gs or k > max_gs:
            continue
        m_idx = np.array([idx_of[f] for f in m], dtype=int)
        es_out = es_of(m_idx)
        if es_out == 0.0:
            continue
        null_es = np.empty(n_perm)
        for j in range(n_perm):
            smp = rng.choice(N, size=k, replace=False)
            null_es[j] = es_of(smp)
        if es_out > 0.0:
            side_mask = null_es >= 0
            n_extreme = int((null_es >= es_out).sum())
        else:
            side_mask = null_es <= 0
            n_extreme = int((null_es <= es_out).sum())
        n_side = int(side_mask.sum())
        if n_side == 0:
            p_val = 1.0
        else:
            p_val = (n_extreme + 1.0) / (n_side + 1.0)  # 官方 +1 Laplace 校正
        side_mean = float(null_es[side_mask].mean()) if n_side else 0.0
        nes = es_out / abs(side_mean) if side_mean != 0 else 0.0
        results.append({
            'pathway': path,
            'size': k,
            'ES': round(es_out, 6),
            'NES': round(nes, 6),
            'pvalue': p_val,
        })
    res = pd.DataFrame(results)
    res = res.reindex(columns=_GSEA_RESULT_COLUMNS)
    if len(res):
        res['padj'] = _bh_adjust(res['pvalue'].values)
        res = res.sort_values('pvalue').reset_index(drop=True)
    return res


_CHEMRICH_COMPOUND_ID_ALIASES = [
    'compound_id', 'compoundid', 'kegg_id', 'inchikey', 'inchi_key', 'hmdb_id',
    'chebi_id', 'pubchem_id', 'cid',
]


def _chemrich_set_assignment(df, category_col, feature_kegg, cpd2path, path2cpd,
                             compound_col=None):
    """ChemRICH set 分配（non-overlapping：一个分析单元只进一个集合）。

    set 来源优先级：
      1. category_col（或输入表 chemical_class/netidclass/class/subclass/category
         类列）——官方现行接口的用户 set 列（官方允许化学类别/通路/亚类/本体项等
         任意集合定义，chemrich.idsl.me docs）；
      2. 本地 KEGG pathway——每分析单元取成员最少的通路（最特异）作 set，
         仅在无类别列时显式回退（官方现行接口允许 pathway 作为 set 定义之一）。
    分析单元：若存在明确 compound 标识列（compound_col 或 compound_id/kegg_id/
    inchikey 等），按该标识去重计数，返回 {(compound_id, category): row_index}；
    只有 feature + class 时按 feature 计数，返回 {(feature, category): row_index}。
    缺少类别或映射的单元不进入任何集合。
    """
    feature_col = df.columns[0]
    if compound_col is None:
        compound_col = _resolve_col(df, _CHEMRICH_COMPOUND_ID_ALIASES)
    count_by = "compound" if compound_col is not None else "feature"

    def unit_of(index, row):
        if compound_col is not None:
            value = row.get(compound_col)
            if pd.isna(value) or str(value).strip() in ('', 'NA', 'nan', 'None'):
                return None
            return str(value).strip()
        return str(row[feature_col])

    unit2set = {}
    if category_col is not None:
        for index, row in df.iterrows():
            unit = unit_of(index, row)
            value = row.get(category_col)
            if unit is None or pd.isna(value) or str(value).strip() in ('', 'NA', 'nan'):
                continue
            key = (unit, "class:" + str(value).strip())
            unit2set.setdefault(key, index)
    else:
        for index, row in df.iterrows():
            unit = unit_of(index, row)
            if unit is None:
                continue
            feat = str(row[feature_col])
            kegg_ids = feature_kegg.get(feat, set())
            candidates = []
            for c in kegg_ids:
                for p in cpd2path.get(c, set()):
                    candidates.append((len(path2cpd.get(p, set())), p))
            if candidates:
                _sz, best = min(candidates)
                key = (unit, "pathway:" + best)
                unit2set.setdefault(key, index)
    return unit2set


def _chemrich_ks_enrich(df, p_col, fc_col, name_col, feat2set,
                        pvalue_cutoff, min_cluster_size):
    """ChemRICH 簇级富集：单样本 KS 检验 + FDR（官方脚本统计口径的 Python 实现）。

    官方依据（chemrich_minimum_analysis.R:64-77 逐字；论文 Barupal & Fiehn,
    Sci Rep 2017;7:14567, PMC5673929）：
      - 集合频数 < min_cluster_size 忽略（官方 table(ndf$set)>2 即 ≥3）；
      - 集合内无成员 raw p < pvalue_cutoff 时簇 p=1（官方硬编码 0.05）；
      - 簇级统计量 = 单样本 KS 检验 ks.test(p, "punif", alternative="greater")
        ——检验成员 p 值是否偏离均匀分布（单侧）；官方明确拒绝
        Fisher/hypergeometric（"significance levels entirely depend on the
        size of background database"，论文 Enrichment statistics 小节）；
      - p=0 截为 2.2e-20；
      - FDR = p.adjust(method="fdr")（BH）。
    方向/比率列：altered = 成员 raw p < pvalue_cutoff；increased/decreased 按
    log2FC 符号（官方 effect_size 只取方向：fold change ≥1 / beta ≥0 → up）；
    increased_ratio = up/(up+down)；altered_ratio = altered/size。
    输入错误：p 列缺值、非数值或非有限值一律 ValueError，不把坏 p 补成 1。
    本实现计数单元由 feat2set 的键决定（compound 去重或 feature）。
    """
    feature_col = df.columns[0]
    p_values = _numeric_column(df, p_col, label="pvalue", allow_missing=False)
    if ((p_values < 0) | (p_values > 1)).any():
        raise ValueError("pvalue 列含超出 [0,1] 范围的值")
    if df[feature_col].astype(str).duplicated().any():
        raise ValueError("ChemRICH 输入含重复特征 ID")
    effects = (_numeric_column(df, fc_col, label="log2FC", allow_missing=True)
               if fc_col is not None else None)
    info = {}
    for index, row in df.iterrows():
        feat = str(row[feature_col])
        pv = float(p_values.loc[index])
        if pv < 0.0 or pv > 1.0:
            raise ValueError(f"row {int(index) + 1}: pvalue={pv!r} 超出 [0,1] 范围")
        lfc = None if effects is None or pd.isna(effects.loc[index]) else float(effects.loc[index])
        nm = row.get(name_col) if name_col is not None else None
        info[feat] = {"p": pv, "lfc": lfc,
                      "name": None if pd.isna(nm) else str(nm).strip()}

    by_set = defaultdict(list)
    for (unit, s), index in feat2set.items():
        if index in df.index and str(df.at[index, feature_col]) in info:
            by_set[s].append((unit, index))

    rows = []
    for s, members in by_set.items():
        k = len(members)
        if k < min_cluster_size:
            continue
        ps = np.array([info[str(df.at[index, feature_col])]["p"] for _, index in members], dtype=float)
        alternated = [idx for (_, idx) in members if info[str(df.at[idx, feature_col])]["p"] < pvalue_cutoff]
        if not alternated:
            pval = 1.0
        else:
            pval = float(scipy.stats.kstest(ps, 'uniform',
                                            alternative='greater').pvalue)
            if pval == 0.0:
                pval = 2.2e-20
        key_idx = min((idx for _, idx in members), key=lambda idx: info[str(df.at[idx, feature_col])]["p"])
        key_feat = str(df.at[key_idx, feature_col])
        inc = sum(1 for idx in alternated
                  if info[str(df.at[idx, feature_col])]["lfc"] is not None
                  and info[str(df.at[idx, feature_col])]["lfc"] >= 0)
        dec = sum(1 for idx in alternated
                  if info[str(df.at[idx, feature_col])]["lfc"] is not None
                  and info[str(df.at[idx, feature_col])]["lfc"] < 0)
        rows.append({
            'cluster': s,
            'cluster_size': k,
            'pvalue': pval,
            'key_compound': info[key_feat]["name"] or key_feat,
            'altered_metabolites': len(alternated),
            'increased': inc,
            'decreased': dec,
            'increased_ratio': inc / (inc + dec) if (inc + dec) else float('nan'),
            'altered_ratio': len(alternated) / k,
        })
    columns = ['cluster', 'cluster_size', 'pvalue', 'key_compound',
               'altered_metabolites', 'increased', 'decreased',
               'increased_ratio', 'altered_ratio', 'padj']
    if not rows:
        return pd.DataFrame(columns=columns)
    res = pd.DataFrame(rows)
    if len(res):
        res['padj'] = _bh_adjust(res['pvalue'].values)
        res = res.sort_values('pvalue').reset_index(drop=True)
    return res


# ====================================================================
# 四个缺失工具的 _impl
# ====================================================================

def enrichment_analysis_metaboanalyst_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    min_gs: int = 3,
    max_gs: int = 500,
    observed_universe: list[str] | None = None,
    annotation_candidates_dir: str | None = None,
) -> None:
    """MetaboAnalyst 富集分析（ORA，官方法学 Python 等价实现）。

    官方依据（metaboanalyst_enrichment_official_facts.md；MetaboAnalystR master
    4.3.0 源码 enrich_stats.R `CalculateHyperScore` L17-143 逐字核对）：
      - 模块身份：web 版「Enrichment Analysis」＝ R 版 anal.type "msetora"
        （ORA，超几何上尾检验）；QEA/SSP 属其它模块，不在本实现范围。
      - 官方论文：Xia TS & Wishart DS. "MSEA: a web-based tool to identify
        biologically meaningful patterns in quantitative metabolomic data."
        NAR 2010;38(suppl 2):W71-W77, DOI 10.1093/nar/gkq329（ORA/超几何方法
        出处，全文已核对）；Chong J, Xia J. Bioinformatics 2018;34(24):4313
        （MetaboAnalystR, DOI 10.1093/bioinformatics/bty528）；Chong et al.
        NAR 2018;46(W1):W486（web 4.0, gky310）；Pang et al. NAR 2021;49(W1):
        W388（web 5.0, gkab382）。注意：MetPA 论文为 Xia & Wishart
        Bioinformatics 2010;26(18):2342（btq418），与 MSEA 不同篇（出处纠错）。
      - 官方算法（CalculateHyperScore 逐字）：
          p = phyper(hit.num-1, set.num, uniq.count-set.num, q.size,
                     lower.tail=FALSE)   # 超几何上尾 P(X >= hits)
          expected = q.size * (set.num / uniq.count)
          校正 = Holm p + FDR（BH）；hits=0 的通路过滤；按 Raw p 升序；
          背景 uniq.count = 代谢物库全集（非查询集）；
          输出 msea_ora_result.csv，列名逐字 total/expected/hits/Raw p/Holm p/FDR。
      - 官方流程（官方 testthat/vignette）：InitDataObjects("conc","msetora",
        FALSE) → Setup.MapData → CrossReferencing("name") →
        CreateMappingResultTable → SetMetabolomeFilter(F) →
        SetCurrentMsetLib("smpdb_pathway", 0) → CalculateHyperScore。
    本实现说明：本机 MetaboAnalystR 未安装（step8 记录两轮安装失败；Cairo、
    qqconf/Deriv 编译失败、KEGGgraph/siggenes/mutoss 依赖不可得），且官方 KEGG
    库走 xialab.ca API、其余库 .qs 需从 metaboanalyst.ca 下载（本机网络不可达）
    ——R 官方路径在本机不可执行，实现为 Python 官方法学等价：
      查询 = 入选特征的 kegg_id 去重列表。单输入采用 p < pvalue_cutoff，双输入优先
      采用上游显式筛选依据，实际依据写入摘要；
      库 = 本地 database_file/compound_pathway.tsv（KEGG 化合物-通路映射，
      通路规模按 min_gs/max_gs 过滤，对应官方 SetCurrentMsetLib excludeNum）；
      统计 = scipy.stats.hypergeom.sf(hits-1, uniq, set, q)；
      校正 = Holm + BH-FDR（官方双列逐字保留）。
      若提供 observed_universe，则背景改为该列表与本地映射化合物全集的交集，
      每个通路也先限制在该背景后再按 min_gs/max_gs 筛选；查询、通路大小、期望数
      与超几何分母均使用该背景。自定义检测背景是本实现扩展，不等同于 MetaboAnalyst
      在线端按所选库全集计算的计数口径；背景模式和映射/查询数量会写入摘要。
    输出：enrichment_analysis_metaboanalyst_result.csv（列 pathway, total,
    expected, hits, raw_p, holm_p, fdr——官方列名逐字对应）+ *_summary.txt。
    """
    print("\nPerforming MetaboAnalyst enrichment analysis (ORA, hypergeometric)...")
    if type(min_gs) is not int or type(max_gs) is not int or min_gs < 1 or max_gs < min_gs:
        raise ValueError("min_gs/max_gs 必须为正整数，且 min_gs 不大于 max_gs")
    if not np.isfinite(float(pvalue_cutoff)) or not 0 <= pvalue_cutoff <= 1:
        raise ValueError("pvalue_cutoff 必须在 [0,1] 内")
    # Double-input preparation already established the query and its selection source.
    df, input_path = _read_differential_table(
        input_dir, role="enrichment_query", annotation_candidates_dir=annotation_candidates_dir,
        output_dir=output_dir, pvalue_cutoff=pvalue_cutoff, background_scope="mapped_compound",
        output_names=("enrichment_analysis_metaboanalyst_result.csv",
                      "enrichment_analysis_metaboanalyst_summary.txt",
                      "pathway_mapping_audit.csv", "pathway_da_scores.csv"))
    connection = df.attrs.get("pathway_input_audit")
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_metaboanalyst_result.csv")

    if not connection:
        p_col = _resolve_col(df, _PVAL_ALIASES)
        if p_col is None:
            raise ValueError("输入表缺少 pvalue 列；请连接全量统计结果及 KEGG 鉴定结果，无法做 MetaboAnalyst 富集")
        p_values = _numeric_column(df, p_col, label="pvalue", allow_missing=False)
        if ((p_values < 0) | (p_values > 1)).any():
            raise ValueError("pvalue 列含超出 [0,1] 范围的值")
    kegg_col = _resolve_col(df, ['kegg_id', 'kegg'])
    if kegg_col is None:
        raise ValueError("输入表缺少 kegg_id；请按 feature_id 关联 KEGG 鉴定结果与全量统计结果")
    identifiers = df[kegg_col].dropna().astype(str).str.split(";").explode().str.strip()
    if not identifiers.str.fullmatch(r"C\d+").any():
        raise ValueError("输入表没有有效 kegg_id；请连接 KEGG 鉴定结果，不能把其他数据库 ID 改名为 kegg_id")

    # --- 查询集：显著特征 kegg_id（官方 ORA 输入为化合物列表，去重） ---
    query = set()
    query_requested = set()
    if connection:
        from src.tools.pathway_enrichment._input_evidence import database_compound_sets

        query_list, observed_universe = database_compound_sets(
            df, "kegg_id", output_dir, observed_universe)
        query = set(query_list)
        query_requested = set(query)
    else:
        for idx, row in df.iterrows():
            pv = float(p_values.loc[idx])
            if pv < pvalue_cutoff:
                v = row.get(kegg_col)
                if not pd.isna(v) and str(v).strip() not in ('', 'NA', 'nan'):
                    for tok in str(v).split(';'):
                        tok = tok.strip()
                        if tok.startswith('C') and tok[1:].isdigit():
                            query.add(tok)
        query_requested = set(query)
    cpd2path, path2cpd = _load_compound_pathway()
    mapped_universe = set(cpd2path)
    if observed_universe is None:
        # Preserve MetaboAnalyst-style selected-library background when no detected universe is supplied.
        lib_paths = {p: set(m) for p, m in path2cpd.items()
                     if min_gs <= len(m) <= max_gs}
        background_mode = "selected_library"
        background_requested = "not_supplied"
        if not lib_paths:
            raise ValueError("本地 KEGG 化合物-通路库为空（min_gs/max_gs 过滤后）")
        uniq = set().union(*lib_paths.values())
    else:
        if isinstance(observed_universe, (str, bytes)):
            raise TypeError("observed_universe 必须是化合物 ID 列表，不能是单个字符串")
        requested_ids = {
            str(value).strip().removeprefix("cpd:")
            for value in observed_universe if str(value).strip()
        }
        if not requested_ids:
            raise ValueError("observed_universe 不能为空")
        background_mode = "observed_universe"
        background_requested = len(requested_ids)
        uniq = requested_ids & mapped_universe
        if not uniq:
            raise ValueError("observed_universe 与本地 KEGG 映射化合物没有交集")
        # Restrict TERM2GENE before filtering set sizes, matching the custom universe used in the test.
        restricted_paths = {p: set(m) & uniq for p, m in path2cpd.items()}
        lib_paths = {p: members for p, members in restricted_paths.items()
                     if min_gs <= len(members) <= max_gs}
    if not lib_paths:
        raise ValueError("本地 KEGG 通路在统计背景内为空（min_gs/max_gs 过滤后）")
    uniq_count = len(uniq)
    query &= uniq  # Match significant queries against the selected statistical background.
    if connection:
        from src.tools.pathway_enrichment._input_evidence import write_pathway_mapping_audit
        write_pathway_mapping_audit(df, "kegg_id", output_dir, lib_paths,
                                    observed_universe=uniq, min_gs=min_gs, max_gs=max_gs)
    q = len(query)
    selection_source = connection["selection_source"] if connection else f"{p_col} < {pvalue_cutoff}"
    background_audit = (
        f"selection_source={selection_source}; "
        f"background_mode={background_mode}, background_requested={background_requested}, "
        f"background_mapped={uniq_count}, query_requested={len(query_requested)}, "
        f"query_in_background={q}, query_outside_background={len(query_requested - uniq)}"
    )
    result_columns = ['pathway', 'total', 'expected', 'hits', 'raw_p', 'holm_p', 'fdr']
    if q == 0:
        empty = pd.DataFrame(columns=result_columns)
        empty.to_csv(result_csv, index=False)
        _write_summary(output_dir, "enrichment_analysis_metaboanalyst",
                       "Python MetaboAnalyst-style hypergeometric ORA",
                       f"背景中无显著 kegg_id 查询化合物; {background_audit}; "
                       "result_columns=pathway,total,expected,hits,raw_p,holm_p,fdr", 0)
        return None

    rows = []
    for path, members in lib_paths.items():
        hit_num = len(members & query)
        if hit_num == 0:
            continue  # 官方 hits>0 过滤
        set_num = len(members)
        expected = q * (set_num / uniq_count)
        # 官方 p = phyper(hit.num-1, set.num, uniq.count-set.num, q.size, lower.tail=F)
        raw_p = float(scipy.stats.hypergeom.sf(
            hit_num - 1, uniq_count, set_num, q))
        if not np.isfinite(raw_p):
            raw_p = 1.0  # 超几何上尾在数值下溢时为 1.0（不产生 NaN）
        rows.append({'pathway': path, 'total': set_num, 'expected': expected,
                     'hits': hit_num, 'raw_p': raw_p})
    res = pd.DataFrame(rows, columns=['pathway', 'total', 'expected',
                                      'hits', 'raw_p'])
    if len(res):
        res['holm_p'] = _holm_adjust(res['raw_p'].values)
        res['fdr'] = _bh_adjust(res['raw_p'].values)
        res = res.sort_values('raw_p').reset_index(drop=True)
    res = res.reindex(columns=result_columns)
    res.to_csv(result_csv, index=False)
    _write_summary(output_dir, "enrichment_analysis_metaboanalyst",
                   "Python MetaboAnalyst-style hypergeometric ORA (Holm/BH-FDR)",
                   f"min_gs={min_gs}, max_gs={max_gs}; "
                   f"{background_audit}; result_columns=pathway,total,expected,hits,raw_p,holm_p,fdr; "
                   "custom observed_universe uses the local mapped compound "
                   "universe and is not asserted to match the remote MetaboAnalyst library counts",
                   len(res))
    return None


_MUMMICHOG_OFFICIAL_RESULT_NAME = "mcg_pathwayanalysis_res.tsv"
_MUMMICHOG_OFFICIAL_COLUMNS = [
    "pathway",
    "overlap_size",
    "pathway_size",
    "p-value",
    "overlap_EmpiricalCompounds (id)",
    "overlap_features (id)",
    "overlap_features (name)",
]


def _new_official_mummichog_workdir(output_dir):
    """唯一本次 CLI 工作目录（不扫描/复用旧目录）。"""
    base = os.path.abspath(os.path.join(output_dir, "mummichog_official_out"))
    os.makedirs(base, exist_ok=True)
    try:
        return tempfile.mkdtemp(prefix="work_", dir=base)
    except OSError:
        import uuid

        path = os.path.join(base, "work_" + uuid.uuid4().hex)
        os.makedirs(path, exist_ok=False)
        return path


def _parse_mummichog_official_output(workdir):
    """仅验收本次独立工作目录内 v2.7 的唯一主表，保留官方列名和成员含义。"""
    # get_user_data.cli_options uses str(time.time()) + ".res" for -o res.
    candidates = []
    for run in Path(workdir).iterdir():
        if run.is_symlink() or not run.is_dir() or not re.fullmatch(r"[0-9]+(?:[.][0-9]+)?[.]res", run.name):
            continue
        tables = run / "tables"
        main = tables / _MUMMICHOG_OFFICIAL_RESULT_NAME
        if not tables.is_symlink() and not main.is_symlink() and main.is_file():
            candidates.append(main)
    if not candidates:
        return None
    if len(candidates) > 1:
        raise ValueError(f"mummichog 官方 CLI 本次工作目录存在多个主表: {candidates}")
    main_path = candidates[0]
    raw = pd.read_csv(main_path, sep="\t", dtype=str, keep_default_na=False)
    missing = [column for column in _MUMMICHOG_OFFICIAL_COLUMNS if column not in raw.columns]
    if missing:
        raise ValueError(
            f"mummichog 官方主结果 {_MUMMICHOG_OFFICIAL_RESULT_NAME} 缺少官方列: {missing}"
        )

    def _require_numeric(column):
        values = pd.to_numeric(raw[column], errors="coerce")
        if values.isna().any() or not np.isfinite(values).all():
            raise ValueError(
                f"mummichog 官方主结果 {_MUMMICHOG_OFFICIAL_RESULT_NAME} 的 {column!r} 列含坏数值/空白"
            )
        return values

    overlap_size = _require_numeric("overlap_size")
    pathway_size = _require_numeric("pathway_size")
    pvalue = _require_numeric("p-value")
    # Official v2.7 exports pathways with zero reference members as 0/0.
    if ((overlap_size < 0) | (overlap_size > pathway_size)
            | (overlap_size % 1 != 0) | (pathway_size % 1 != 0)
            | (pvalue < 0) | (pvalue > 1)).any():
        raise ValueError("mummichog 官方主结果的 size/p-value 超出合法范围")
    return raw[_MUMMICHOG_OFFICIAL_COLUMNS]


def enrichment_analysis_mummichog_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    adducts: str = "pos_default",
    use_network_kegg: bool = False,
    n_perm: int = 100,
    modeling: str = "no",
    annotation_candidates_dir: str | None = None,
) -> None:
    """mummichog：基于 m/z 的通路活性检验（官方算法等价；官方实现为 Python）。

    官方依据：
      - 论文：Li S, Park Y, Duraisingham S, et al. "Predicting network activity
        from high throughput metabolomics." PLoS Comput Biol 2013;9(7):e1003123,
        PMID 23861661, PMCID PMC3701697, DOI 10.1371/journal.pcbi.1003123
        （开放获取，全文已核对）。注意：早前任务给定 PMID 23696746 为错
        （该 PMID 实为 Campylobacter jejuni 转录组论文，Europe PMC 查证）。
      - 官方实现：官方文档站 mummichog.org 原文"Mummichog is a free Python
        program"（pip install mummichog / mummichog1）；GitHub
        shuzhao-li/mummichog 全部分支均为 Python（master v3.1.1 dev、
        mummichog-2.7 v2.7.0）；Bioconductor 官方站点无任何收录记录。
        **不存在官方 R 包 mummichog()**——原脚本 R 路径
        （mummichog(mzlist=…, path=NULL, adducts=…)）无官方对应，已移除。
    算法（论文 Methods + 官方 v2.7/v3 源码，详见 mummichog_official_facts.md）：
      - 输入 = 显著 m/z 列表 + 参考列表；m/z 以默认 10 ppm 容差匹配化合物
        （官方默认 instrument 未指定 → 容差 0.00001×m/z；加合物白名单
        pos_default 8 种含同位素）；RT 共洗脱分裂 + isobaric 合并 → EmpCpd；
      - 通路一级检验 = Fisher 精确检验右尾（EASE 修正 v2.7 起取消）；
      - 置换默认为 100 次（随机抽等量参考特征重做映射）；调整 p = Berriz
        秩法 (rank+1)/(n_perm+1)，可选 modeling='gamma'；官方无 BH-FDR
        （源码注释："adjusted_p should be model p-value, not fdr"）。
    本实现：检测到官方 Python 包时先调用其 v2.7 CLI（-f input -o res -k workdir
    -m mode -p n_perm -c cutoff -d no|gamma），只读本次新建工作目录下的主结果
    <时间戳>.res/tables/mcg_pathwayanalysis_res.tsv，不递归猜表。保留官方列，
    p-value 表示调整 P，成员列保留为原始证据。官方 CLI
    失败、成功但缺少/损坏主表时直接报错，不静默改用内置实现。仅在官方包
    未安装时使用内置统计实现（_mummichog_algorithm_equivalent：kegg_id 注释 + FET
    + 置换秩/gamma），并在摘要中明确记录实际方法、资源与切换原因。
    退化：全背景入选，或内置实现检测出零分布无区分度时，摘要记录 degenerate=true 与
    degenerate_reason，下游不得据此标记 significant。
    差异标注：本机映射为 kegg_id 注释（无加合物/RT 合并层）；通路库为本地
    compound_pathway.tsv（官方为 KEGG/Recon1/Edinburgh 人的代谢物中心网络）；
    adducts 参数接受官方模式名（pos_default / generic_positive / negative /
    dpj_positive，默认 pos_default 与官方一致），只作用于官方 CLI 路径；
    padj_method / qvalue_cutoff 保留仅为接口兼容（官方无 BH-FDR/qvalue 概念），
    非默认值显式报错。
    """
    print("\nPerforming mummichog pathway enrichment analysis...")
    # --- 官方 Python 包探测与调用（v2.7 CLI 参数；未安装时不走官方路径） ---
    mm_cli = shutil.which("mummichog")
    mm_prefix = []
    if mm_cli is None:
        # PATH 未含 .venv/bin 时以 python -m mummichog.main 方式调用
        import importlib.util
        if importlib.util.find_spec("mummichog") is not None:
            mm_cli = sys.executable
            mm_prefix = ["-m", "mummichog.main"]
    if not np.isfinite(pvalue_cutoff) or not 0 <= pvalue_cutoff <= 1:
        raise ValueError("mummichog pvalue_cutoff 必须在 [0,1] 内")
    if mm_cli is not None and pvalue_cutoff == 0:
        raise ValueError("官方 CLI 将 pvalue_cutoff=0 解释为自动选阈值，请明确指定 (0,1] 内的阈值")
    df, input_path = _read_differential_table(
        input_dir, annotation_candidates_dir=annotation_candidates_dir,
        output_dir=output_dir, pvalue_cutoff=pvalue_cutoff, selection_mode="mummichog",
        mapping_targets=() if mm_cli is not None else ("kegg_id",),
        output_names=("enrichment_analysis_mummichog_result.csv",
                      "enrichment_analysis_mummichog_summary.txt",
                      "mummichog_input.tsv", "mummichog_sig_mz.txt"))
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_mummichog_result.csv")

    mz_col = _resolve_col(df, _MZ_ALIASES)
    p_col = _resolve_col(df, _PVAL_ALIASES)
    if mz_col is None:
        raise ValueError("输入表缺少 m/z 列")
    if p_col is None:
        raise ValueError("输入表缺少 pvalue 列；请连接含 m/z、pvalue 和统计量的全量统计结果")

    # 失效公开参数：非默认值明确报错（不默默忽略）
    if padj_method != "BH":
        raise ValueError(
            "mummichog 不使用 BH/padj_method；官方调整 p 为置换经验 p 或 gamma，"
            f"不支持的 padj_method: {padj_method!r}"
        )
    if qvalue_cutoff != 0.1:
        raise ValueError(
            "mummichog 不使用 qvalue_cutoff（官方无 qvalue 概念）；"
            f"不支持的非默认值: {qvalue_cutoff!r}"
        )
    if n_perm < 1:
        raise ValueError(f"n_perm 必须 >= 1，收到 {n_perm!r}")
    if modeling not in ("no", "gamma"):
        raise ValueError(f"不支持的 modeling 选项: {modeling!r}，可选值: ('no', 'gamma')")

    valid_adducts = ('pos_default', 'generic_positive', 'negative', 'dpj_positive')
    if adducts not in valid_adducts:
        raise ValueError(f"不支持的 adducts 选项: {adducts!r}，可选值: {valid_adducts}")
    mode = adducts

    # 两条路线均需要特征的真实 m/z 和原始 P 值。
    mz_values = _numeric_column(df, mz_col, label="mz", allow_missing=False)
    p_values = _numeric_column(df, p_col, label="pvalue", allow_missing=False)
    if (mz_values <= 0).any():
        bad = df.index[mz_values.to_numpy() <= 0]
        raise ValueError(
            "mz 列必须为正数；" + ", ".join(f"row {int(i) + 1}" for i in bad[:5])
        )
    if (p_values < 0).any() or (p_values > 1).any():
        bad = df.index[(p_values.to_numpy() < 0) | (p_values.to_numpy() > 1)]
        raise ValueError(
            "pvalue 列必须位于 [0,1]；" + ", ".join(f"row {int(i) + 1}" for i in bad[:5])
        )
    rt_col = _resolve_col(df, ['rt', 'rt_med', 'retention_time'])
    statistic_col = _resolve_mummichog_statistic_col(df)
    if mm_cli is not None:
        missing = [name for name, col in (("rt", rt_col), ("statistic", statistic_col)) if col is None]
        if missing:
            raise ValueError("mummichog 官方 CLI 输入缺少必需列 " + ", ".join(missing) + "，不能补 0")

    # v2.7 reads four floats in fixed order. The local evidence table records
    # only available measurements, with no synthetic RT or statistic column.
    columns = {"mz": mz_values}
    if rt_col is not None:
        columns["rtime"] = _numeric_column(df, rt_col, label="rt", allow_missing=False)
    columns["p-value"] = p_values
    if statistic_col is not None:
        columns["statistic"] = _numeric_column(df, statistic_col, label="statistic", allow_missing=False)
    columns["id"] = df.iloc[:, 0]
    input_tsv = os.path.abspath(os.path.join(output_dir, "mummichog_input.tsv"))
    pd.DataFrame(columns).to_csv(input_tsv, sep="\t", index=False)
    selected = p_values < pvalue_cutoff
    sig_mz = sorted({round(float(mz), 4) for mz in mz_values[selected]})
    mz_file = os.path.join(output_dir, "mummichog_sig_mz.txt")
    with open(mz_file, 'w', encoding="utf-8") as fh:
        fh.write("\n".join(str(x) for x in sig_mz))

    if mm_cli is not None:
        print(f"[mummichog] 检测到官方 Python 包（{mm_cli}），尝试官方路径...")
        try:
            workdir = _new_official_mummichog_workdir(output_dir)
            cmd = [mm_cli] + mm_prefix
            # 官方 v2.7：-o 为输出标识串（非路径），实际输出 <workdir>/<时间戳>.<标识>/；
            # -k 指定工作目录
            cmd += ["-f", input_tsv, "-o", "res", "-k", workdir,
                    "-m", mode, "-p", str(n_perm), "-c", str(pvalue_cutoff),
                    "-d", "gamma" if modeling == 'gamma' else "no"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
        except Exception as e:
            raise RuntimeError(
                f"mummichog 官方 CLI 调用失败（{type(e).__name__}: {e}）。"
                "官方 CLI 失败不静默改用内置实现；请重试或撤销该包后显式改路线。"
            ) from e
        if proc.returncode != 0:
            raise RuntimeError(
                f"mummichog 官方 CLI 执行失败，退出码 {proc.returncode}："
                f"{(proc.stderr or proc.stdout or '')[-1000:]}"
            )
        res = _parse_mummichog_official_output(workdir)
        if res is None:
            raise RuntimeError(
                "mummichog 官方 CLI 成功退出，但本次工作目录缺少可解析的 "
                f"{_MUMMICHOG_OFFICIAL_RESULT_NAME} 主表（只读该主表，不递归猜表）。"
                "官方 CLI 失败不静默改用内置实现；请重试或显式改路线。"
            )
        res.to_csv(result_csv, index=False)
        nrow = len(res)
        degenerate_reason = ("all_background_features_selected" if selected.all()
                             else "no_selected_features" if not selected.any() else None)
        _write_summary(output_dir, "enrichment_analysis_mummichog",
                       f"Official Python mummichog CLI (v2.7, mode={mode})",
                       f"sig_mz={len(sig_mz)}, n_perm={n_perm}, cutoff={pvalue_cutoff}; "
                       f"main_result={_MUMMICHOG_OFFICIAL_RESULT_NAME}; "
                       f"degenerate={str(bool(degenerate_reason)).lower()}, degenerate_reason={degenerate_reason}; "
                       "official p-value column (adjusted_p); "
                       "overlap_* columns kept as official raw evidence; "
                       f"modeling_requested={modeling}, modeling_sent={('gamma' if modeling == 'gamma' else 'no')}; "
                       f"input_tsv={os.path.basename(input_tsv)}, sig_mz_file={os.path.basename(mz_file)}",
                       nrow, uses_local_kegg=False)
        return None

    # --- Python 官方算法等价实现（v2.7/v3 源码口径） ---
    print("[mummichog] 使用内置统计实现（kegg_id 注释 + FET + 置换秩/gamma）。")
    if use_network_kegg:
        raise ValueError("mummichog 不支持联网 KEGG 映射，请提供输入中真实的 kegg_id")
    feature_kegg = _feature_kegg_ids(df)
    if not any(feature_kegg.values()):
        raise ValueError("没有有效 KEGG 映射；请提供真实 kegg_id 或 kegg 编号")
    cpd2path, _ = _load_compound_pathway()
    res, mummichog_meta = _mummichog_algorithm_equivalent(
        df, p_col, feature_kegg, cpd2path, pvalue_cutoff, min_gs, max_gs,
        n_perm=n_perm, modeling=modeling, return_meta=True)
    res.to_csv(result_csv, index=False)
    if mummichog_meta["degenerate"]:
        outcome_note = (
            "degenerate=true; reason=" + str(mummichog_meta["reason"])
            + "; 退化结果不具备统计区分度，下游不得据此标记 significant"
        )
    elif res.empty:
        outcome_note = "当前映射与筛选条件下无可报告通路；不代表不存在生物学差异"
    else:
        outcome_note = "通路检验完成"
    _write_summary(output_dir, "enrichment_analysis_mummichog",
                   "Python local KEGG annotations (FET + permutation rank/gamma; no adduct/RT merging)",
                   f"official_python_package_not_installed=true; sig_mz={len(sig_mz)}, "
                   f"n_perm={n_perm}, modeling_requested={modeling}, "
                   f"modeling_used={mummichog_meta['modeling_used']}, mode={mode}; "
                   f"degenerate={str(mummichog_meta['degenerate']).lower()}, "
                   f"degenerate_reason={mummichog_meta['reason']}; "
                   f"input_features={len(df)}, mapped_features={sum(bool(v) for v in feature_kegg.values())}, "
                   f"min_gs={min_gs}, max_gs={max_gs}; {outcome_note}", len(res))
    return None


def enrichment_analysis_gsea_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    min_gs: int = 3,
    max_gs: int = 500,
    n_perm: int = 1000,
    use_network_kegg: bool = False,
    annotation_candidates_dir: str | None = None,
) -> None:
    """GSEA：对按 log2FC 排序的特征列表做基因集富集（R 包 fgsea，Bioconductor 1.32.4）。

    官方依据：
      - GSEA 方法学：Subramanian A, et al. PNAS 102(43):15545-15550 (2005),
        PMID 16199517, PMCID PMC1239896（加权运行和 ES、同号零分布归一化 NES）。
      - 官方 R 实现：fgsea（Korotkevich G, et al. "Fast gene set enrichment
        analysis", bioRxiv 060012；Bioconductor fgsea 1.32.4 帮助页/源码核对，
        见 temporary_script/enrichment_research/gsea_fgsea_official_facts.md）。
    首选调用 R 包 fgsea 官方推荐入口 fgseaMultilevel（fgsea() 的 nperm 参数在
    1.32.4 已弃用：每次调用发 warning 并转 fgseaSimple，实测），并以
    BPPARAM=BiocParallel::SerialParam() 避免沙箱内并行端口问题；若 R 或 fgsea 包缺失，
    自动切换到 Python 官方算法等价实现（加权运行和 + 经验置换 p 值 + BH）；实际脚本错误则失败，
    不以另一后端结果掩盖；fgsea 返回成功却缺主表也明确报错，不回退 Python。
    通路集合由输入中的 feature→KEGG→pathway 映射构造（项目约定，非官方基因集）。
    输入校验：重复特征 ID 一律报错（fgsea 官方硬性要求 names(stats) 唯一）、数值必须有限；
    统一输出六列 pathway,size,ES,NES,pvalue,padj（空结果保留表头）。
    双输入 annotation_candidates_dir 时只做完整背景与候选连接，不要求 selected/significant/pvalue。
    padj 在 fgsea 中固定为 BH，padj_method 参数对 R 路径不生效（仅 Python 路径
    保留接口一致性）。
    """
    print("\nPerforming GSEA enrichment analysis...")
    df, input_path = _read_differential_table(
        input_dir, role="enrichment_query", annotation_candidates_dir=annotation_candidates_dir,
        output_dir=output_dir, pvalue_cutoff=pvalue_cutoff, background_scope="feature",
        require_query_selection=False,
        output_names=("enrichment_analysis_gsea_result.csv", "enrichment_analysis_gsea_summary.txt",
                      "gsea_ranks.tsv", "gsea_pathways.tsv", "gsea_backend_version.txt"))
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_gsea_result.csv")

    fc_col = _resolve_col(df, _LOG2FC_ALIASES)
    if fc_col is None:
        raise ValueError("输入表缺少 log2FC 列；请连接全量统计结果，线性 fold_change 或重要度不能替代 log2FC")

    # 先校验全部排序分数（非数值/非有限值显式 ValueError；缺失视为无分数），
    # 再判断映射——在任何产物写出之前失败，避免留下“看似成功”的空/半成品输出。
    # 重复特征 ID 一律报错：fgsea 官方硬性要求 names(stats) 唯一
    # （"Duplicate values in names(stats) not allowed"）、stats 含 NA/Inf 直接报错
    # （"Not all stats values are finite numbers"），实测 fgsea 1.32.4。
    rank_map = _gsea_numeric_ranks(df, fc_col)
    ranks = sorted(rank_map.items(), key=lambda kv: kv[1], reverse=True)

    # 构建 feature→pathway（Python 侧读取已有 KEGG 编号，供 R fgsea 使用）
    if use_network_kegg:
        raise ValueError("GSEA 不支持联网 KEGG 映射，请提供输入中真实的 kegg_id")
    feature_kegg = _feature_kegg_ids(df)
    if not any(feature_kegg.values()):
        raise ValueError("没有有效 KEGG 映射；请提供真实 kegg_id 或 kegg 编号")
    cpd2path, _ = _load_compound_pathway()
    feature2path, path2feature = _build_pathway_maps(feature_kegg, cpd2path)

    ranks_file = os.path.join(output_dir, "gsea_ranks.tsv")
    gmt_file = os.path.join(output_dir, "gsea_pathways.tsv")
    backend_version_file = os.path.join(output_dir, "gsea_backend_version.txt")
    with open(ranks_file, 'w', encoding="utf-8", newline="") as fh:
        fh.write("feature\tlog2fc\n")
        for f, v in ranks:
            if any(char in f for char in "\t\r\n|"):
                raise ValueError(f"GSEA 特征 ID 含表格分隔符: {f!r}")
            fh.write(f"{f}\t{v!r}\n")
    with open(gmt_file, 'w', encoding="utf-8", newline="") as fh:
        for path, members in path2feature.items():
            if min_gs <= len(members) <= max_gs:
                fh.write(f"{path}\t" + "|".join(sorted(members)) + "\n")

    r_literals = "\n".join(
        f"{name} <- {_format_r_scalar(value)}" for name, value in (
            ("backend_version_file", os.path.abspath(backend_version_file)),
            ("ranks_file", os.path.abspath(ranks_file)),
            ("gmt_file", os.path.abspath(gmt_file)),
            ("result_csv", os.path.abspath(result_csv)),
            ("min_gs", min_gs),
            ("max_gs", max_gs),
            ("n_perm_r", n_perm),
        )
    )
    r_script = f'''
{_r_libpaths_prefix()}
{r_literals}
if (!requireNamespace("fgsea", quietly = TRUE)) quit(status = 20)
if (!requireNamespace("BiocParallel", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(fgsea))
writeLines(as.character(packageVersion("fgsea")), backend_version_file)
reads <- read.delim(ranks_file, header = TRUE, sep = "\\t", quote = "",
                    comment.char = "", colClasses = c("character", "character"),
                    na.strings = NULL, check.names = FALSE, stringsAsFactors = FALSE)
rvec <- setNames(as.numeric(reads[[2]]), reads[[1]])
if (any(!is.finite(rvec)) || anyDuplicated(names(rvec))) quit(status = 21L)
rvec <- sort(rvec, decreasing = TRUE)
# stats 并列允许，仅提示并列项顺序任意；不做额外扰动。
pathways <- list()
gmt_lines <- readLines(gmt_file, warn = FALSE, encoding = "UTF-8")
if (length(gmt_lines) > 0L) {{
    for (line in gmt_lines) {{
        fields <- strsplit(line, "\\t", fixed = TRUE)[[1L]]
        if (length(fields) != 2L || anyNA(fields) || any(!nzchar(fields))) {{
            quit(status = 21L)
        }}
        pathway_name <- fields[[1L]]
        members <- strsplit(fields[[2L]], "|", fixed = TRUE)[[1L]]
        if (anyDuplicated(members) || pathway_name %in% names(pathways)) quit(status = 21L)
        pathways[[pathway_name]] <- members
    }}
}}
if (length(pathways) > 0L) {{
    pathways <- pathways[lengths(pathways) >= min_gs & lengths(pathways) <= max_gs]
}}
if (length(pathways) == 0L) {{
    # 合法空结果：写零行但保留六列表头（下游可读，不当作计算失败）。
    write.csv(data.frame(pathway = character(0), size = integer(0),
                         ES = numeric(0), NES = numeric(0),
                         pvalue = numeric(0), padj = numeric(0)),
              result_csv, row.names = FALSE)
    quit(status = 0L)
}}
# 官方推荐入口：fgseaMultilevel（fgsea() 的 nperm 参数已弃用，实测 1.32.4 每次
# 调用发 warning 并转 fgseaSimple；nPermSimple 为简单阶段的置换数）。默认
# eps=1e-50、gseaParam=1（与论文 p=1 一致）；maxSize 官方建议 ~500 为上限。
# BPPARAM = SerialParam() 避免沙箱内 BiocParallel 派生进程/端口失败。
fgsea_res <- fgseaMultilevel(
    pathways = pathways,
    stats = rvec,
    minSize = min_gs,
    maxSize = max_gs,
    gseaParam = 1,
    eps = 1e-50,
    nPermSimple = n_perm_r,
    BPPARAM = BiocParallel::SerialParam()
)
if (!is.data.frame(fgsea_res) ||
    !all(c("pathway", "size", "ES", "NES", "pval", "padj") %in% colnames(fgsea_res))) {{
    quit(status = 21L)
}}
res_cols <- c("pathway", "size", "ES", "NES", "pval", "padj")
fgsea_out <- as.data.frame(fgsea_res)[, res_cols, drop = FALSE]
names(fgsea_out)[names(fgsea_out) == "pval"] <- "pvalue"
fgsea_out$pathway <- as.character(fgsea_out$pathway)
write.csv(fgsea_out, result_csv, row.names = FALSE)
'''
    r_ok = _run_r_script(r_script)
    if r_ok:
        if not os.path.isfile(result_csv):
            raise RuntimeError("R fgsea 成功退出但未写入主结果表: " + _gsea_missing_result_note())
        table = _gsea_result_table_status(result_csv)
        if table is None:
            raise RuntimeError("R fgsea 主结果表不可读或不符合六列契约: " + _gsea_missing_result_note())
        # R 成功即写总结；无命中也带完整表头（0 行 = no-hit，不是计算失败）。
        if not os.path.isfile(backend_version_file):
            raise RuntimeError("R fgsea 未记录实际 packageVersion，不能发布后端版本摘要")
        with open(backend_version_file, encoding="utf-8") as fh:
            backend_version = fh.read().strip()
        if not backend_version:
            raise RuntimeError("R fgsea packageVersion 为空")
        _write_summary(output_dir, "enrichment_analysis_gsea",
                       f"R fgsea {backend_version} (fgseaMultilevel)",
                       f"nPermSimple={n_perm}, min_gs={min_gs}, max_gs={max_gs}, "
                       "BPPARAM=BiocParallel::SerialParam; "
                       + f"{_gsea_outcome_note(result_csv)}", len(table))
        return None

    # --- Python 官方算法等价实现 ---
    print("[gsea] 使用 Python 官方算法等价实现（加权运行和 + 经验置换 + BH）。")
    res = _gsea_python_fallback(df, fc_col, feature_kegg, cpd2path,
                                min_gs, max_gs, n_perm)
    res = _write_gsea_result(res, result_csv)
    _write_summary(output_dir, "enrichment_analysis_gsea",
                   "Python algorithm-equivalent GSEA (weighted ES + permutation)",
                   "R/fgsea 或 Rscript 不可用，使用官方算法等价兜底（Subramanian 2005 / calcGseaStat 口径）; "
                   + _gsea_outcome_note(result_csv), len(res))
    return None


def enrichment_analysis_chemrich_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    min_cluster_size: int = 3,
    mz_window_da: float = 0.01,
    mz_window_ppm: float = 5.0,
    category_col: str | None = None,
    use_network_kegg: bool = False,
    annotation_candidates_dir: str | None = None,
) -> None:
    """ChemRICH：化学相似性富集（官方脚本统计口径的 Python 实现）。

    官方依据：
      - 论文（出处纠错）：Barupal DK, Fiehn O. "Chemical Similarity Enrichment
        Analysis (ChemRICH) as alternative to biochemical pathway mapping for
        metabolomic datasets." Sci Rep 2017;7:14567, PMID 29109515, PMCID
        PMC5673929, DOI 10.1038/s41598-017-15231-w（开放获取，全文已核对）。
        注意：早前任务给定 "Bioinformatics 34(15):2639-2645 / DOI bty114" 为错
        ——bty114 经 Europe PMC 查证实为另一篇论文（PMID 29490008）。
      - 官方实现：GitHub barupal/ChemRICH。官方仓库为 R 脚本分发
        （chemrich_minimum_analysis.R / chemrich_chemical_classes.R /
        chemrich_multiple_groups.R，共 107 个 commit 无 R/ChemRICH.R、无
        DESCRIPTION/NAMESPACE），**不存在 ChemRICH::ChemRICH() 函数**；官方
        现行接口是脚本函数 run_chemrich_basic(inputfile="*.xlsx") 等（官方
        文档站 chemrich.idsl.me）。故本实现不调用不存在的 R 包接口。
    本实现（保守子集，不声称与官方完全等价）：
      - 集合（set）由调用方提供：类别列优先；仅当无可用类别列时才显式回退本地
        KEGG 最特异通路，此时才需要 compound_pathway.tsv。已有类别时不强依赖 KEGG。
      - 分析单元计数：存在化合物标识列（compound_id/kegg_id/inchikey 等）时按该
        标识去重计数；只有 feature + class 时按 feature 计数并在摘要如实声明。
      - 集合频数 < min_cluster_size（默认 3）忽略；集合内无成员 raw p < pvalue_cutoff
        时簇 p = 1；
      - 簇级统计量 = 单样本 KS 检验 kstest(p, 'uniform', alternative='greater')；
        p = 0 截为 2.2e-20；padj = BH。
      - 输入 p 列缺值/非数值/非有限值一律 ValueError，不补 1。
    与官方差异：官方以化学结构相似性（Elder/SuperVariant 邻居统计、MeSH+PubChem 指纹
    归类、FDR 等）完成富集，本实现未实现这些步骤；类别语义取自输入表；effect_size
    方向仅由 log2FC 符号近似；R ks.test 与 scipy kstest 小样本数值可能略有出入。
    mz_window_da / mz_window_ppm 已失效（官方无 m/z 近邻聚类），保留仅为接口兼容；
    非默认值显式报错。padj_method 固定 BH，非 "BH" 报错。
    """
    print("\nPerforming ChemRICH chemical similarity enrichment (conservative KS variant, not official R)...")
    df, input_path = _read_differential_table(
        input_dir, annotation_candidates_dir=annotation_candidates_dir, output_dir=output_dir,
        pvalue_cutoff=pvalue_cutoff,
        output_names=("enrichment_analysis_chemrich_result.csv", "enrichment_analysis_chemrich_summary.txt"))
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_chemrich_result.csv")

    if mz_window_da != 0.01 or mz_window_ppm != 5.0:
        raise ValueError(
            "mz_window_da / mz_window_ppm 已失效且官方无 m/z 聚类步骤；"
            "不支持非默认值，请保持默认或从调用中移除"
        )
    if padj_method != "BH":
        raise ValueError("ChemRICH 的 padj 固定为 BH-FDR；不支持的 padj_method: " f"{padj_method!r}")
    p_col = _resolve_col(df, _PVAL_ALIASES)
    if p_col is None:
        raise ValueError("输入表缺少 pvalue 列；请按 feature_id 关联全量统计结果与化学分类/鉴定结果")
    if category_col is None:
        category_col = _resolve_col(df, ['chemical_class', 'netidclass', 'class', 'subclass', 'category'])
    if category_col is not None:
        usable_categories = df[category_col].map(
            lambda value: not pd.isna(value) and str(value).strip() not in ('', 'NA', 'nan')
        )
        if not usable_categories.any():
            # A present-but-empty category column carries no set assignments.
            # Treat it like an absent column so the documented local KEGG fallback runs.
            category_col = None

    # 类别列存在时不需要 KEGG；仅无类别列时显式回退本地 KEGG 通路映射
    if use_network_kegg:
        raise ValueError("ChemRICH 不支持联网 KEGG 映射，请提供输入中真实的 kegg_id")
    feature_kegg = _feature_kegg_ids(df)
    cpd2path, path2cpd = ({}, {})
    if category_col is None:
        cpd2path, path2cpd = _load_compound_pathway()

    feat2set = _chemrich_set_assignment(
        df, category_col, feature_kegg, cpd2path, path2cpd)
    if not feat2set:
        raise ValueError("ChemRICH 缺少可用化学类别或 KEGG 映射；请关联分类/鉴定结果与全量统计结果")
    fc_col = _resolve_col(df, _LOG2FC_ALIASES)
    name_col = _resolve_col(df, ['compound_name', 'name'])
    res = _chemrich_ks_enrich(df, p_col, fc_col, name_col, feat2set,
                              pvalue_cutoff, min_cluster_size)
    res.to_csv(result_csv, index=False)
    compound_col = next((col for alias in _CHEMRICH_COMPOUND_ID_ALIASES
                         if (col := _resolve_col(df, [alias])) is not None
                         and df[col].astype("string").str.strip().ne("").any()), None)
    count_by = "compound" if compound_col is not None else "feature"
    set_source = ("input_category_column" if category_col is not None
                  else "local_KEGG_most_specific_pathway")
    counting_note = (
        f"counting_unit={count_by}"
        + (f" (column={compound_col}, duplicates collapsed)"
           if count_by == "compound"
           else " (no compound identifier column: each input feature counted separately; "
                "not official compound dedup)")
        + f", set_source={set_source}"
        + (f", category_column={category_col}" if category_col else "")
    )
    _write_summary(output_dir, "enrichment_analysis_chemrich",
                   "Conservative Python ChemRICH-style variant (one-sample KS test vs uniform; not official R ChemRICH)",
                   "非官方等价实现：官方仓库为脚本分发（无 R 包接口）；本实现使用单样本 KS 作为簇内保守筛查，"
                   "elder/neighbor 统计、MeSH+PubChem 化学类别与官方计算流程均未实现，"
                   "不得称为与官方完全等价；pvalue_cutoff="
                   f"{pvalue_cutoff}, min_cluster_size={min_cluster_size}; {counting_note}"
                   + ("；未提供 log2FC，变化方向未评估" if fc_col is None else ""), len(res))
    return None
