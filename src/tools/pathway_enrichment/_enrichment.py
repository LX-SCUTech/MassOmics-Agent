# step13 富集分析：MetaboAnalyst(ORA) / mummichog / GSEA(fgsea) / ChemRICH / KEGG compound enrichment
import os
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
from src.tools._shared import _get_rscript, _r_libpaths_prefix


def _kegg_api_request(url_path: str, timeout: float = 10.0) -> str | None:
    """
    Make a request to the KEGG REST API with HTTPS→HTTP fallback.

    From mainland China, HTTPS connections to rest.kegg.jp often experience
    SSL handshake timeouts due to network interference.  KEGG REST API
    supports plain HTTP, so we try HTTPS first (for security), then fall
    back to HTTP when the SSL layer fails.

    Proxy support: respects the conventional http_proxy / HTTP_PROXY
    environment variables.

    Parameters
    ----------
    url_path : str
        Path portion of the URL, e.g. "find/compound/glucose".
    timeout : float
        Request timeout in seconds.

    Returns
    -------
    str or None
        Response body text, or None if all attempts fail.
    """
    import ssl
    import urllib.error
    import urllib.request

    # Respect proxy environment variables
    proxies = {}
    http_proxy = os.environ.get('http_proxy') or os.environ.get('HTTP_PROXY')
    if http_proxy:
        proxies['http'] = http_proxy
        # Also use http proxy for https when no separate https_proxy is set
        if not (os.environ.get('https_proxy') or os.environ.get('HTTPS_PROXY')):
            proxies['https'] = http_proxy
    https_proxy = os.environ.get('https_proxy') or os.environ.get('HTTPS_PROXY')
    if https_proxy:
        proxies['https'] = https_proxy

    proxy_handler = urllib.request.ProxyHandler(proxies) if proxies else None

    # Try HTTPS first, then HTTP (KEGG supports both)
    for scheme in ('https', 'http'):
        url = f"{scheme}://rest.kegg.jp/{url_path}"
        try:
            if proxy_handler:
                opener = urllib.request.build_opener(proxy_handler)
                with opener.open(url, timeout=timeout) as resp:
                    return resp.read().decode('utf-8').strip()
            else:
                req = urllib.request.Request(url)
                with urllib.request.urlopen(req, timeout=timeout,
                                             context=ssl._create_unverified_context()) as resp:
                    return resp.read().decode('utf-8').strip()
        except Exception:
            continue  # try next scheme

    return None


def _lookup_kegg_by_name(compound_name: str, timeout: float = 10.0) -> str | None:
    """
    Look up a KEGG compound ID by chemical name via the KEGG REST API.

    Parameters
    ----------
    compound_name : str
        Chemical name to search for.
    timeout : float
        HTTP request timeout in seconds.

    Returns
    -------
    str or None
        KEGG compound ID (e.g. "C00031") if found, else None.
    """
    import urllib.error
    import urllib.parse
    import urllib.request

    # Clean the name for URL
    encoded = urllib.parse.quote(compound_name.strip())
    text = _kegg_api_request(f"find/compound/{encoded}", timeout=timeout)

    if not text:
        return None

    # Response format: "C00031\tD-Glucose; ..."
    first_line = text.split('\n')[0]
    parts = first_line.split('\t')
    if len(parts) >= 1:
        cpd_id = parts[0].strip()
        if cpd_id.startswith('C') and cpd_id[1:].isdigit():
            return cpd_id
    return None


def _lookup_kegg_by_mass(neutral_mass: float, ppm: float = 10.0, timeout: float = 10.0) -> list[str]:
    """
    Look up KEGG compound IDs by exact neutral mass via KEGG REST API.

    Parameters
    ----------
    neutral_mass : float
        Neutral monoisotopic mass to search for.
    ppm : float
        Mass tolerance in ppm.
    timeout : float
        HTTP request timeout in seconds.

    Returns
    -------
    List[str]
        KEGG compound IDs matching the mass within tolerance.
    """
    text = _kegg_api_request(
        f"find/compound/{neutral_mass}/exact_mass", timeout=timeout
    )

    if not text:
        return []

    # Response format: "C00031\tC6H12O6" (one per line)
    results = []
    for line in text.split('\n'):
        parts = line.strip().split('\t')
        if len(parts) >= 1 and parts[0].startswith('C') and parts[0][1:].isdigit():
            results.append(parts[0])
    return results


def _supplement_kegg_ids(input_csv: str, mzannotation_dir: str | None = None) -> str:
    """
    Supplement KEGG compound IDs in the spectral annotation clean output CSV.

    For rows where kegg_id is NA, attempts to look up KEGG IDs via:
    1. Molecular formula search (if formula column is available)
    2. Compound name search on KEGG REST API
    3. m/z → neutral mass → KEGG exact mass lookup (for all unmatched features)

    Parameters
    ----------
    input_csv : str
        Path to differential_feature_table_library_match_clean&add.csv
    mzannotation_dir : str, optional
        Path to mzAnnotation output directory for supplementary annotations.

    Returns
    -------
    str
        Path to the (possibly updated) CSV file. If no changes were needed,
        returns the original path. If changes were made, writes a temp file.
    """
    import re
    import urllib.error
    import urllib.parse
    import urllib.request

    df = normalize_annotations(read_table(input_csv), require_id=False)
    if 'kegg_id' not in df.columns:
        raise ValueError("输入表缺少 kegg_id；请连接 KEGG 鉴定结果，不能把其他数据库 ID 改名为 kegg_id")

    # Count rows needing supplementation
    na_mask = df['kegg_id'].isna() | (df['kegg_id'].astype(str).str.strip() == '')
    n_na = na_mask.sum()
    if n_na == 0:
        print("  [KEGG supplement] All rows already have KEGG IDs, skipping")
        return input_csv

    # Unknown identities remain unknown in the detected background.
    # Online name/mass inference must be prepared as a fixed audited resource.
    return input_csv


def kegg_compound_enrich_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    mzannotation_dir: str | None = None
) -> None:
    """
    KEGG compound pathway enrichment analysis (ORA style)
    based on compound → pathway mapping (NOT gene-based).

    Parameters
    ----------
    mzannotation_dir : str, optional
        Path to mzAnnotation output directory. If provided, mzAnnotation
        annotation hypotheses are used as a supplementary source of KEGG
        compound IDs when spectral library matches have no KEGG IDs.
    """

    print("\nPerforming KEGG compound pathway enrichment analysis...")

    input_file = resolve_result_table(input_dir, role="annotation")
    input_df = normalize_annotations(read_table(input_file), require_id=False)
    kegg_column = _resolve_col(input_df, ['kegg_id', 'kegg', 'kegg_compound_id'])
    if kegg_column is None:
        raise ValueError("输入表缺少 kegg_id；请连接 KEGG 鉴定结果")
    if kegg_column != 'kegg_id':
        input_df = input_df.rename(columns={kegg_column: 'kegg_id'})
    # R read.csv consumes a canonical CSV view; the producer may have emitted TSV/BOM.
    os.makedirs(output_dir, exist_ok=True)
    input_file = os.path.join(output_dir, "kegg_compound_enrich_input.csv")
    input_df.to_csv(input_file, index=False)

    # --- Supplement KEGG IDs from Python level ---
    input_file = _supplement_kegg_ids(input_file, mzannotation_dir)
    identifiers = read_table(input_file)['kegg_id'].dropna().astype(str).str.strip()
    if not identifiers.str.fullmatch(r"C\d+").any():
        raise ValueError("输入表没有有效 kegg_id；KEGG 映射未产生可用于富集的化合物")

    os.makedirs(output_dir, exist_ok=True)
    enrich_table_out = os.path.join(output_dir, "kegg_compound_enrich.csv")
    bubble_plot_out = os.path.join(output_dir, "kegg_compound_bubble.png")
    dotplot_out = os.path.join(output_dir, "kegg_compound_dotplot.png")
    barplot_out = os.path.join(output_dir, "kegg_compound_barplot.png")

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    compound_pathway_path = os.path.join(base_dir, "../..", "database_file/compound_pathway.tsv")
    from src.tools.shared.pathway_resources import kegg_snapshot_audit
    kegg_snapshot_audit(compound_pathway_path)

    r_script = f"""
library(clusterProfiler)
library(ggplot2)
library(KEGGREST)
library(dplyr)
library(enrichplot)

compound_pathway_path <- "{compound_pathway_path.replace(os.sep, '/')}"

# 1. Read input metabolites
sig_met <- read.csv("{input_file}", check.names = FALSE)
compound_list <- unique(
    sig_met$kegg_id[
        !is.na(sig_met$kegg_id) &
        sig_met$kegg_id != ""
    ]
)

# 2. Build KEGG compound-pathway mapping
cpd2path <- read.table(
    compound_pathway_path,
    sep = "\t",
    header = FALSE,
    stringsAsFactors = FALSE,
    fill = TRUE,
    quote = "",
    comment.char = ""
)
cpd2path <- cpd2path[,1:2]
colnames(cpd2path) <- c("compound", "pathway")

term2gene <- data.frame(
    pathway = sub("path:", "", cpd2path$pathway),
    compound = sub("cpd:", "", cpd2path$compound)
)

# 3. ORA enrichment
enrich_res <- enricher(
    gene = compound_list,
    TERM2GENE = term2gene,
    pvalueCutoff = {pvalue_cutoff},
    pAdjustMethod = "{padj_method}",
    qvalueCutoff = {qvalue_cutoff},
    minGSSize = {min_gs},
    maxGSSize = {max_gs}
)
enrich_df <- as.data.frame(enrich_res)
write.csv(enrich_df, "{enrich_table_out}", row.names = FALSE)

if (nrow(enrich_df) > 0) {{

    # 4. Bubble plot
    plot_data <- enrich_df %>% head({top_n})
    p <- ggplot(plot_data, aes(
        x = Count,
        y = reorder(Description, -p.adjust),
        size = Count,
        color = -log10(p.adjust)
    )) +
    geom_point(alpha = 0.8) +
    scale_color_gradient(low = "blue", high = "red") +
    labs(
        x = "Number of Compounds",
        y = "Pathway",
        title = "KEGG Compound Pathway Enrichment",
        color = "-log10(FDR)",
        size = "Count"
    ) +
    theme_minimal()
    ggsave("{bubble_plot_out}", plot = p, width = 12, height = 8, dpi = 300)

    # 5. clusterProfiler dotplot
    p_dot <- dotplot(
        enrich_res,
        showCategory = {top_n},
        font.size = 12,
        title = "KEGG Compound Enrichment Dotplot"
    )

    ggsave(
        "{dotplot_out}",
        plot = p_dot,
        width = 12,
        height = 8,
        dpi = 300
    )

    # 6. clusterProfiler barplot
    p_bar <- barplot(
        enrich_res,
        showCategory = {top_n},
        font.size = 12,
        title = "KEGG Compound Enrichment Barplot"
    )

    ggsave(
        "{barplot_out}",
        plot = p_bar,
        width = 12,
        height = 8,
        dpi = 300
    )
}}
"""

    with tempfile.NamedTemporaryFile(mode='w', suffix='.R', delete=False) as f:
        f.write(r_script)
        r_file = f.name

    try:
        subprocess.run([_get_rscript(), r_file], check=True, capture_output=True)
    finally:
        os.unlink(r_file)


# ====================================================================
# 共享 helper：输入读取、列名解析、KEGG 映射、多重检验、R 脚本执行
# ====================================================================

# mummichog / fgsea / ChemRICH 缺少必需 R 包时，R 脚本按此状态码退出，
# 上层据此切换到 Python 算法等价实现（FR-7.5：不静默跳过）。
_R_MISSING_EXIT = 20

_MZ_ALIASES = ['mz', 'm/z', 'precursor_mz', 'precursormz', 'mass']
_PVAL_ALIASES = ['pvalue', 'p_value', 'p-value', 'pval', 'p']
_PADJ_ALIASES = ['padj', 'p.adjust', 'adjusted_p', 'adjustedpvalue', 'fdr']
_LOG2FC_ALIASES = ['log2fc', 'logfc', 'log2foldchange', 'log2_fc']
_ION_ALIASES = ['ion_mode_match', 'ionmode', 'adduct']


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
    return _resolve_col(df, ["statistic", "stat", "f_statistic"])


def _read_differential_table(input_dir, *, role="statistics", annotation_candidates_dir=None,
                             output_dir=None, pvalue_cutoff=0.05, background_scope="feature"):
    """Read the requested statistical/query role; never search sibling runs."""
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

        prepared = prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                                         pvalue_cutoff=pvalue_cutoff, background_scope=background_scope)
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
    cpd2path, path2cpd = {}, {}
    with open(compound_pathway_path, encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\n')
            if not line or '\t' not in line:
                continue
            cpd, path = line.split('\t', 1)
            cpd = cpd.replace('cpd:', '').strip()
            path = path.replace('path:', '').strip()
            if not cpd or not path:
                continue
            cpd2path.setdefault(cpd, set()).add(path)
            path2cpd.setdefault(path, set()).add(cpd)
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


def _write_summary(output_dir, tool, method, note, nrows):
    """写工具运行摘要 txt。"""
    path = os.path.join(output_dir, f"{tool}_summary.txt")
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(f"tool: {tool}\n")
        fh.write(f"implementation: {method}\n")
        fh.write(f"result_rows: {nrows}\n")
        fh.write(f"note: {note}\n")
        resource = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "database_file", "compound_pathway.tsv"))
        if os.path.isfile(resource) and ("KEGG" in note or "kegg" in note or tool != "enrichment_analysis_chemrich"):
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
    raise RuntimeError(
        f"[R] R 脚本执行失败 (code={proc.returncode}):\n{proc.stdout[-1500:]}\n{proc.stderr[-1500:]}"
    )


def _kegg_http_exact_mass(neutral_mass, timeout=5):
    """exact_mass 查询：m/z→KEGG compound 补全。

    复用 _kegg_api_request（HTTPS→HTTP 自动回退），避免 exact_mass 端点
    http→https 重定向在单一协议下不稳定导致的漏查。解析同 _lookup_kegg_by_mass。
    """
    text = _kegg_api_request(f"find/compound/{neutral_mass}/exact_mass", timeout=timeout)
    if not text:
        return []
    out = []
    for line in text.split('\n'):
        parts = line.strip().split('\t')
        if len(parts) >= 1 and parts[0].startswith('C') and parts[0][1:].isdigit():
            out.append(parts[0])
    return out


def _neutral_mass(mz, ion_mode):
    """由观测 m/z 与电离模式估算中性单同位素质量（与 _supplement_kegg_ids 一致）。"""
    ion = str(ion_mode).strip().upper() if not pd.isna(ion_mode) else 'UNKNOWN'
    adduct = -1.0078 if ion == 'NEG' else 1.0078
    return float(mz) - adduct


def _feature_kegg_ids(df, mz_col=None, ion_col=None, network=False, cache_path=None,
                      max_network=200):
    """把每个特征映射到 KEGG compound 集合。

    映射来源（按优先级）：
      1. kegg_id 列（本地、确定性）；
      2. 可选：m/z→中性质量→KEGG REST exact_mass 查询（HTTP，结果缓存到 cache_path）。
    返回 {feature: set(kegg_id)}。
    """
    import json

    feature_col = df.columns[0]
    kegg_col = _resolve_col(df, ['kegg_id', 'kegg'])
    if mz_col is None:
        mz_col = _resolve_col(df, _MZ_ALIASES)
    if ion_col is None:
        ion_col = _resolve_col(df, _ION_ALIASES)

    mapping = {}
    for _, row in df.iterrows():
        feat = str(row[feature_col])
        ids = set()
        if kegg_col is not None:
            v = row.get(kegg_col)
            if not pd.isna(v) and str(v).strip() not in ('', 'NA', 'nan'):
                for tok in str(v).split(';'):
                    tok = tok.strip()
                    if tok.startswith('C') and tok[1:].isdigit():
                        ids.add(tok)
        mapping[feat] = ids

    if network and mz_col is not None and any(not ids for ids in mapping.values()):
        raise ValueError("KEGG 质量映射缺少固定本地资源、已确认离子模式和物种；禁止分析时在线补充，请提供真实 kegg_id")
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
                                    n_perm=100, modeling='no'):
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
    if not path2feature:
        return empty
    sig = set()
    for _, row in df.iterrows():
        feat = str(row[df.columns[0]])
        pv = _safe_float(row.get(p_col))
        if pv is not None and pv < pvalue_cutoff:
            sig.add(feat)
    bg = set(feature2path.keys())      # 参考列表 = 可映射特征（官方 reference list）
    sig &= bg
    q = len(sig)
    if q == 0:
        return empty
    n_bg = len(bg)

    path_members = {p: set(path2feature[p]) & bg for p in path2feature}
    paths = [p for p, m in path_members.items()
             if min_gs <= len(m) <= max_gs]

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
    for j in range(n_perm):
        sample = set(rng.choice(ref_list, size=q, replace=False))
        for path in paths:
            p, _ = fet_p(path_members[path], sample)
            permutation_record.append(p)
    permutation_record = np.asarray(permutation_record, dtype=float)

    gamma_params = None
    if modeling == 'gamma':
        vec = -np.log10(permutation_record)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")  # 退化记录触发 numpy 除零警告（随后 FitError 走回退）
                gamma_params = scipy.stats.gamma.fit(vec)
        except Exception as e:
            # 置换记录退化（如几乎全 1.0 → -log10 全 0）时 MLE 拟合失败；
            # 官方 scipy.stats.gamma.fit 在此情形同样报错。此处回退 Berriz 秩法。
            print(f"[mummichog] gamma 拟合失败（{type(e).__name__}），回退 Berriz 秩法。")

    rows = []
    for path in paths:
        g = path_members[path]
        p_fet, a = fet_p(g, sig)
        if modeling == 'gamma' and gamma_params is not None:
            a_fit, loc_fit, scale_fit = gamma_params
            adj = float(1.0 - scipy.stats.gamma.cdf(
                -np.log10(p_fet), a_fit, loc_fit, scale_fit))
        else:
            # 官方把每次置换的所有通路 p 值汇入同一 record，再按秩计算经验 p。
            total = np.concatenate(([p_fet], permutation_record))
            total.sort()
            idx = int(np.searchsorted(total, p_fet, side='left'))
            adj = (idx + 1.0) / (len(permutation_record) + 1.0)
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
    return res


# GSEA 结果表列契约（R fgsea / Python 等价实现共同遵守）。无命中时也必须写出
# 这份表头，保证下游 pd.read_csv 得到 0 行表格而非 EmptyDataError。
_GSEA_RESULT_COLUMNS = ['pathway', 'size', 'ES', 'NES', 'pvalue', 'padj']


def _gsea_numeric_ranks(df, fc_col):
    """校验 GSEA 排序输入：返回 {feature: 有限数值分数}（同名去重取最后一行）。

    语义（与 fgsea 官方硬性要求一致，且保持全量排序）：
      - 缺失值（NaN/None/空串/NA）视为无分数，排除该特征——不当作 0 分参与排序；
      - 非数值文本直接报 ValueError（不得静默当成 0 分或丢掉而得到“成功”结果）；
      - ±Inf 同样报错（fgsea："Not all stats values are finite numbers"）；
      - 其余有限数值全部保留并按数值降序排序（不按 p 值截取）。
    """
    feature_col = df.columns[0]
    ranks, bad_values, nonfinite = {}, [], []
    for _, row in df.iterrows():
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
            bad_values.append(f"{row[feature_col]}={raw!r}")
            continue
        if not np.isfinite(v):
            nonfinite.append(f"{row[feature_col]}={raw!r}")
            continue
        ranks[str(row[feature_col])] = v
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


def _gsea_result_rows(result_csv):
    """读取已写出的 GSEA 结果表行数；结果表缺失或不可读返回 None（= 计算失败）。"""
    try:
        return len(pd.read_csv(result_csv))
    except Exception:
        return None


_GSEA_NO_HIT_NOTE = ("当前排序/映射/集合大小条件下无可报告通路（no-hit）；"
                     "计算已完成但不显著，不代表不存在生物学差异")
_GSEA_FAILED_NOTE = "GSEA 计算未产生可读结果表（计算失败）"


def _gsea_outcome_note(result_csv):
    """区分 no-hit（0 行，状态码 no_hit）与计算失败（结果表缺失/不可读，failed）。"""
    nrow = _gsea_result_rows(result_csv)
    if nrow is None:
        return f"status: failed（{_GSEA_FAILED_NOTE}）"
    if nrow == 0:
        return f"status: no_hit（结果表 0 行，表头完整）；{_GSEA_NO_HIT_NOTE}"
    return f"status: ok（{nrow} 条通路结果）"


def _gsea_python_fallback(df, fc_col, mz_col, feature_kegg, cpd2path,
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
    if len(res):
        res['padj'] = _bh_adjust(res['pvalue'].values)
        res = res.sort_values('pvalue').reset_index(drop=True)
    return res


def _chemrich_set_assignment(df, category_col, feature_kegg, cpd2path, path2cpd):
    """ChemRICH set 分配（官方 non-overlapping 口径：一个化合物一个集合）。

    set 来源优先级：
      1. category_col（或输入表 chemical_class/netidclass/class/subclass/category
         类列）——官方现行接口的用户 set 列（官方允许化学类别/通路/亚类/本体项等
         任意集合定义，chemrich.idsl.me docs）；
      2. 本地 KEGG pathway——每化合物取成员最少的通路（最特异）作 set，
         仅在无类别列时使用（官方现行接口允许 pathway 作为 set 定义之一）。
    返回 {feature: set_name}；无集合归属的化合物自然不进任何集合（官方语义）。
    """
    feature_col = df.columns[0]
    feat2set = {}
    if category_col is not None:
        for _, row in df.iterrows():
            feat = str(row[feature_col])
            v = row.get(category_col)
            if pd.isna(v) or str(v).strip() in ('', 'NA', 'nan'):
                continue
            feat2set[feat] = "class:" + str(v).strip()
    else:
        for feat, kegg_ids in feature_kegg.items():
            candidates = []
            for c in kegg_ids:
                for p in cpd2path.get(c, set()):
                    candidates.append((len(path2cpd.get(p, set())), p))
            if candidates:
                _sz, best = min(candidates)
                feat2set[feat] = "pathway:" + best
    return feat2set


def _chemrich_ks_enrich(df, p_col, fc_col, name_col, feat2set,
                        pvalue_cutoff, min_cluster_size):
    """ChemRICH 簇级富集：单样本 KS 检验 + FDR（官方算法，Python 等价）。

    官方依据（chemrich_minimum_analysis.R:64-77 逐字；论文 Barupal & Fiehn,
    Sci Rep 2017;7:14567, PMC5673929）：
      - 集合频数 < min_cluster_size 忽略（官方 table(ndf$set)>2 即 ≥3）；
      - 集合内无成员 raw p < pvalue_cutoff 时簇 p=1（官方硬编码 0.05）；
      - 簇级统计量 = 单样本 KS 检验 ks.test(p, "punif", alternative="greater")
        ——检验成员 p 值是否偏离均匀分布（单侧）；官方明确拒绝
        Fisher/hypergeometric（"significance levels entirely depend on the
        size of background database"，论文 Enrichment statistics 小节）；
      - p=0 截为 2.2e-20（官方 "All the zero are rounded to the double.eps"）；
      - FDR = p.adjust(method="fdr")（BH）。
    方向/比率列：altered = 成员 raw p < pvalue_cutoff；increased/decreased 按
    log2FC 符号（官方 effect_size 只取方向：fold change ≥1 / beta ≥0 → up）；
    increased_ratio = up/(up+down)；altered_ratio = altered/size。
    注：R ks.test 小样本用精确分布，scipy kstest 为渐近/自动，数值可能略有
    出入（详见 chemrich_official_facts.md 未确认项 4）。
    """
    feature_col = df.columns[0]
    info = {}
    for _, row in df.iterrows():
        feat = str(row[feature_col])
        pv = _safe_float(row.get(p_col))
        if pv is None:
            pv = 1.0  # 官方脚本对缺失 p 无处理逻辑（facts 未确认项 3），以 1.0 保守对待
        lfc = _safe_float(row.get(fc_col)) if fc_col is not None else None
        nm = row.get(name_col) if name_col is not None else None
        info[feat] = {"p": pv, "lfc": lfc,
                      "name": None if pd.isna(nm) else str(nm).strip()}

    by_set = defaultdict(list)
    for feat, s in feat2set.items():
        if feat in info:
            by_set[s].append(feat)

    rows = []
    for s, feats in by_set.items():
        k = len(feats)
        if k < min_cluster_size:
            continue
        ps = np.array([info[f]["p"] for f in feats], dtype=float)
        alternated = [f for f in feats if info[f]["p"] < pvalue_cutoff]
        if not alternated:
            pval = 1.0
        else:
            pval = float(scipy.stats.kstest(ps, 'uniform',
                                            alternative='greater').pvalue)
            if pval == 0.0:
                pval = 2.2e-20
        key_feat = min(feats, key=lambda f: info[f]["p"])
        inc = sum(1 for f in alternated
                  if info[f]["lfc"] is not None and info[f]["lfc"] >= 0)
        dec = sum(1 for f in alternated
                  if info[f]["lfc"] is not None and info[f]["lfc"] < 0)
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
      查询 = 显著特征（p < pvalue_cutoff）的 kegg_id 去重列表（官方 ORA 输入
      为化合物列表；本实现以 kegg_id 注释充当）；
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
    # Read the full statistics table; pvalue_cutoff selects the query, never the background.
    df, input_path = _read_differential_table(
        input_dir, role="enrichment_query", annotation_candidates_dir=annotation_candidates_dir,
        output_dir=output_dir, pvalue_cutoff=pvalue_cutoff, background_scope="mapped_compound")
    connection = df.attrs.get("pathway_input_audit")
    if connection:
        from src.tools.pathway_enrichment._input_evidence import database_compound_sets

        _, observed_universe = database_compound_sets(df, "kegg_id", output_dir, observed_universe)
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_metaboanalyst_result.csv")

    p_col = _resolve_col(df, _PVAL_ALIASES)
    kegg_col = _resolve_col(df, ['kegg_id', 'kegg'])
    if p_col is None:
        raise ValueError("输入表缺少 pvalue 列；请连接全量统计结果及 KEGG 鉴定结果，无法做 MetaboAnalyst 富集")
    if kegg_col is None:
        raise ValueError("输入表缺少 kegg_id；请按 feature_id 关联 KEGG 鉴定结果与全量统计结果")
    identifiers = df[kegg_col].dropna().astype(str).str.split(";").explode().str.strip()
    if not identifiers.str.fullmatch(r"C\d+").any():
        raise ValueError("输入表没有有效 kegg_id；请连接 KEGG 鉴定结果，不能把其他数据库 ID 改名为 kegg_id")

    cpd2path, path2cpd = _load_compound_pathway()

    # --- 查询集：显著特征 kegg_id（官方 ORA 输入为化合物列表，去重） ---
    query = set()
    if kegg_col is not None:
        for _, row in df.iterrows():
            pv = _safe_float(row.get(p_col))
            if (bool(row["is_hit"]) if connection else pv is not None and pv < pvalue_cutoff):
                v = row.get(kegg_col)
                if not pd.isna(v) and str(v).strip() not in ('', 'NA', 'nan'):
                    for tok in str(v).split(';'):
                        tok = tok.strip()
                        if tok.startswith('C') and tok[1:].isdigit():
                            query.add(tok)
    query_requested = set(query)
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
    background_audit = (
        f"background_mode={background_mode}, background_requested={background_requested}, "
        f"background_mapped={uniq_count}, query_requested={len(query_requested)}, "
        f"query_in_background={q}, query_outside_background={len(query_requested - uniq)}"
    )
    if q == 0:
        empty = pd.DataFrame(columns=['pathway', 'total', 'expected',
                                      'hits', 'raw_p', 'holm_p', 'fdr'])
        empty.to_csv(result_csv, index=False)
        _write_summary(output_dir, "enrichment_analysis_metaboanalyst",
                       "Python MetaboAnalyst-style hypergeometric ORA",
                       f"背景中无显著 kegg_id 查询化合物; {background_audit}", 0)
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
        rows.append({'pathway': path, 'total': set_num, 'expected': expected,
                     'hits': hit_num, 'raw_p': raw_p})
    res = pd.DataFrame(rows, columns=['pathway', 'total', 'expected',
                                      'hits', 'raw_p'])
    if len(res):
        res['holm_p'] = _holm_adjust(res['raw_p'].values)
        res['fdr'] = _bh_adjust(res['raw_p'].values)
        res = res.sort_values('raw_p').reset_index(drop=True)
    res.to_csv(result_csv, index=False)
    _write_summary(output_dir, "enrichment_analysis_metaboanalyst",
                   "Python MetaboAnalyst-style hypergeometric ORA (Holm/BH-FDR)",
                   f"MetaboAnalystR 未安装且官方库走网络 API（本机不可达）；"
                   f"pvalue_cutoff={pvalue_cutoff}, min_gs={min_gs}, max_gs={max_gs}; "
                   f"{background_audit}; custom observed_universe uses the local mapped compound "
                   "universe and is not asserted to match the remote MetaboAnalyst library counts",
                   len(res))
    return None


def _parse_mummichog_official_output(workdir):
    """尽力解析官方 v2.7 CLI 输出表（官方 reporting 文本表）。

    解析失败返回 None（上层自动回退到官方算法等价实现）。
    """
    import glob
    txts = [p for p in glob.glob(os.path.join(workdir, "**", "*"), recursive=True)
            if p.endswith(('.txt', '.tsv', '.csv'))]
    for p in sorted(txts):
        try:
            df = pd.read_csv(p, sep='\t', comment='#')
        except Exception:
            continue
        cols = [str(c).lower() for c in df.columns]
        # 官方通路表头逐字：pathway / overlap_size / pathway_size / p-value /
        # overlap_EmpiricalCompounds (id) / overlap_features (id) / ...
        if 'pathway' in cols and any('overlap' in c for c in cols):
            return df
    return None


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
    本实现：首选探测官方 Python 包（pip install mummichog）并调用其 v2.7 CLI，
    输出表尽力解析；未安装/失败时使用内置官方算法等价实现
    （_mummichog_algorithm_equivalent：kegg_id 注释 + FET + 置换秩/gamma）。
    差异标注：本机映射为 kegg_id 注释（无加合物/RT 合并层）；通路库为本地
    compound_pathway.tsv（官方为 KEGG/Recon1/Edinburgh 人的代谢物中心网络）；
    adducts 参数接受官方模式名（pos_default / generic_positive / negative /
    dpj_positive，默认 pos_default 与官方一致）；padj_method / qvalue_cutoff
    保留仅为接口一致（官方无 BH-FDR/qvalue 概念，不生效）。
    """
    print("\nPerforming mummichog pathway enrichment analysis...")
    df, input_path = _read_differential_table(
        input_dir, annotation_candidates_dir=annotation_candidates_dir,
        output_dir=output_dir, pvalue_cutoff=pvalue_cutoff)
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_mummichog_result.csv")

    mz_col = _resolve_col(df, _MZ_ALIASES)
    p_col = _resolve_col(df, _PVAL_ALIASES)
    if mz_col is None:
        raise ValueError("输入表缺少 m/z 列")
    if p_col is None:
        raise ValueError("输入表缺少 pvalue 列；请连接含 m/z、pvalue 和统计量的全量统计结果")

    mode = adducts if adducts in (
        'pos_default', 'generic_positive', 'negative', 'dpj_positive'
    ) else 'pos_default'

    # --- 官方输入工件：mummichog_input.tsv（官方列序硬编码：mz, rtime,
    #     p-value, statistic, id）+ 显著 m/z 列表 ---
    rt_col = _resolve_col(df, ['rt', 'rt_med', 'retention_time'])
    statistic_col = _resolve_mummichog_statistic_col(df)
    input_tsv = os.path.join(output_dir, "mummichog_input.tsv")
    sig_mz = []
    with open(input_tsv, 'w') as fh:
        fh.write("mz\trtime\tp-value\tstatistic\tid\n")
        for _, row in df.iterrows():
            pv = _safe_float(row.get(p_col))
            mz = _safe_float(row.get(mz_col))
            if pv is None or mz is None:
                continue
            rt = _safe_float(row.get(rt_col)) if rt_col is not None else None
            st = _safe_float(row.get(statistic_col)) if statistic_col is not None else None
            if pv < pvalue_cutoff:
                sig_mz.append(round(mz, 4))
            fh.write(f"{mz}\t{rt or 0.0}\t{pv}\t{st or 0.0}\t{row[df.columns[0]]}\n")
    sig_mz = sorted(set(sig_mz))
    mz_file = os.path.join(output_dir, "mummichog_sig_mz.txt")
    with open(mz_file, 'w') as fh:
        fh.write("\n".join(str(x) for x in sig_mz))

    # --- 官方 Python 包探测与调用（v2.7 CLI 参数；未安装时跳过） ---
    official_used = False
    mm_cli = shutil.which("mummichog")
    mm_prefix = []
    if mm_cli is None:
        # PATH 未含 .venv/bin 时以 python -m mummichog.main 方式调用
        import importlib.util
        if importlib.util.find_spec("mummichog") is not None:
            mm_cli = sys.executable
            mm_prefix = ["-m", "mummichog.main"]
    if mm_cli is not None:
        print(f"[mummichog] 检测到官方 Python 包（{mm_cli}），尝试官方路径...")
        try:
            workdir = os.path.join(output_dir, "mummichog_official_out")
            os.makedirs(workdir, exist_ok=True)
            cmd = [mm_cli] + mm_prefix
            # 官方 v2.7：-o 为输出标识串（非路径），实际输出 <workdir>/<时间戳>.<标识>/；
            # -k 指定工作目录
            cmd += ["-f", input_tsv, "-o", "res", "-k", workdir,
                    "-m", mode, "-p", str(n_perm), "-c", str(pvalue_cutoff),
                    "-d", "gamma" if modeling == 'gamma' else "no"]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=900)
            if proc.returncode == 0:
                res = _parse_mummichog_official_output(workdir)
                if res is not None:
                    res.to_csv(result_csv, index=False)
                    official_used = True
            else:
                print(f"[mummichog] 官方 CLI 退出码 {proc.returncode}: {proc.stderr[-300:]}")
        except Exception as e:
            print(f"[mummichog] 官方 CLI 调用失败（{type(e).__name__}: {e}），使用算法等价。")

    if official_used:
        try:
            nrow = len(pd.read_csv(result_csv))
        except Exception:
            nrow = 0
        _write_summary(output_dir, "enrichment_analysis_mummichog",
                       f"Official Python mummichog CLI (v2.7, mode={mode})",
                       f"n_perm={n_perm}, cutoff={pvalue_cutoff}", nrow)
        return None

    # --- Python 官方算法等价实现（v2.7/v3 源码口径） ---
    print("[mummichog] 使用官方算法等价实现（kegg_id 注释 + FET + 置换秩/gamma）。")
    feature_kegg = _feature_kegg_ids(df, mz_col=mz_col, network=use_network_kegg,
                                     cache_path=os.path.join(output_dir, "kegg_mz_cache.json"))
    if not any(feature_kegg.values()):
        raise ValueError("没有有效 KEGG 映射；请提供真实 kegg_id 或启用可用的质量映射")
    cpd2path, _ = _load_compound_pathway()
    res = _mummichog_algorithm_equivalent(df, p_col, feature_kegg, cpd2path,
                                          pvalue_cutoff, min_gs, max_gs,
                                          n_perm=n_perm, modeling=modeling)
    res.to_csv(result_csv, index=False)
    outcome_note = (
        "当前映射与筛选条件下无可报告通路；不代表不存在生物学差异"
        if res.empty else "通路检验完成"
    )
    _write_summary(output_dir, "enrichment_analysis_mummichog",
                   "Python official-algorithm equivalent (FET + permutation rank/gamma)",
                   f"官方 Python 包未安装或调用失败; sig_mz={len(sig_mz)}, "
                   f"n_perm={n_perm}, modeling={modeling}, mode={mode}; "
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
    1.32.4 已弃用：每次调用发 warning 并转 fgseaSimple，实测）；若 R 或 fgsea 包缺失，
    自动切换到 Python 官方算法等价实现（加权运行和 + 经验置换 p 值 + BH）；实际脚本错误则失败，
    不以另一后端结果掩盖。
    通路集合由本地 m/z→KEGG→pathway 映射构造（项目约定，非官方基因集）。
    注意：fgsea 对 stats 的官方硬性要求——names 去重（Duplicate values not
    allowed）、数值有限（Not all stats values are finite numbers），此处均满足；
    padj 在 fgsea 中固定为 BH，padj_method 参数对 R 路径不生效（仅 Python 路径
    保留接口一致性）。
    """
    print("\nPerforming GSEA enrichment analysis...")
    df, input_path = _read_differential_table(
        input_dir, annotation_candidates_dir=annotation_candidates_dir, output_dir=output_dir,
        pvalue_cutoff=pvalue_cutoff)
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_gsea_result.csv")

    fc_col = _resolve_col(df, _LOG2FC_ALIASES)
    mz_col = _resolve_col(df, _MZ_ALIASES)
    if fc_col is None:
        raise ValueError("输入表缺少 log2FC 列；请连接全量统计结果，线性 fold_change 或重要度不能替代 log2FC")

    # 先校验全部排序分数（非数值/非有限值显式 ValueError；缺失视为无分数），
    # 再判断映射——在任何产物写出之前失败，避免留下“看似成功”的空/半成品输出。
    # 按特征名去重（同名取最后一行，与 _gsea_python_fallback 的 dict 语义一致），
    # 并过滤非有限值——fgsea 官方硬性要求：names(stats) 重复直接报错
    # （"Duplicate values in names(stats) not allowed"）、stats 含 NA/Inf 直接报错
    # （"Not all stats values are finite numbers"），实测 fgsea 1.32.4。
    rank_map = _gsea_numeric_ranks(df, fc_col)
    ranks = sorted(rank_map.items(), key=lambda kv: kv[1], reverse=True)

    # 构建 feature→pathway（Python 侧做 m/z→KEGG 映射，供 R fgsea 使用）
    feature_kegg = _feature_kegg_ids(df, mz_col=mz_col, network=use_network_kegg,
                                     cache_path=os.path.join(output_dir, "kegg_mz_cache.json"))
    if not any(feature_kegg.values()):
        raise ValueError("没有有效 KEGG 映射；请提供真实 kegg_id 或启用可用的质量映射")
    cpd2path, _ = _load_compound_pathway()
    feature2path, path2feature = _build_pathway_maps(feature_kegg, cpd2path)

    ranks_file = os.path.join(output_dir, "gsea_ranks.tsv")
    gmt_file = os.path.join(output_dir, "gsea_pathways.tsv")
    backend_version_file = os.path.join(output_dir, "gsea_backend_version.txt")
    with open(ranks_file, 'w') as fh:
        fh.write("feature\tlog2fc\n")
        for f, v in ranks:
            fh.write(f"{f}\t{v}\n")
    with open(gmt_file, 'w') as fh:
        for path, members in path2feature.items():
            if min_gs <= len(members) <= max_gs:
                fh.write(f"{path}\t{'|'.join(sorted(members))}\n")

    r_script = f'''
{_r_libpaths_prefix()}
if (!requireNamespace("fgsea", quietly = TRUE)) quit(status = 20)
suppressPackageStartupMessages(library(fgsea))
writeLines(as.character(packageVersion("fgsea")), "{backend_version_file}")
ranks <- read.table("{ranks_file}", header = TRUE, sep = "\\t", stringsAsFactors = FALSE)
rvec <- setNames(as.numeric(ranks$log2fc), ranks$feature)
rvec <- rvec[is.finite(rvec)]
rvec <- sort(rvec, decreasing = TRUE)
# fgsea 官方允许并列 stats，仅提示并列项顺序任意；不做额外扰动。
pw <- read.table("{gmt_file}", header = FALSE, sep = "\\t", stringsAsFactors = FALSE,
                 quote = "", comment.char = "", fill = TRUE)
pathways <- list()
if (nrow(pw) > 0) {{
    for (i in seq_len(nrow(pw))) {{
        pathways[[pw[i, 1]]] <- unlist(strsplit(pw[i, 2], "\\\\|"))
    }}
}}
if (length(pathways) == 0) {{
    # 无可用通路集合：写零行但保留完整表头（下游可读，不会被当作计算失败）。
    write.csv(data.frame(pathway = character(0), size = integer(0),
                         ES = numeric(0), NES = numeric(0),
                         pvalue = numeric(0), padj = numeric(0)),
              "{result_csv}", row.names = FALSE)
    quit(status = 0)
}}
# 官方推荐入口：fgseaMultilevel（fgsea() 的 nperm 参数已弃用，实测 1.32.4 每次
# 调用发 warning 并转 fgseaSimple；nPermSimple 为简单阶段的置换数）。默认
# eps=1e-50、gseaParam=1（与论文 p=1 一致）；maxSize 官方建议 ~500 为上限。
fgsea_res <- fgseaMultilevel(pathways = pathways, stats = rvec,
                             minSize = {min_gs}, maxSize = {max_gs},
                             gseaParam = 1, nPermSimple = {n_perm})
fgsea_res <- as.data.frame(fgsea_res)
fgsea_res$leadingEdge <- NULL
write.csv(fgsea_res, "{result_csv}", row.names = FALSE)
'''
    r_ok = _run_r_script(r_script)
    if r_ok and os.path.exists(result_csv):
        # R 成功即写总结；无命中也带完整表头（0 行 = no-hit，不是计算失败）。
        if not os.path.isfile(backend_version_file):
            raise RuntimeError("R fgsea 未记录实际 packageVersion，不能发布后端版本摘要")
        with open(backend_version_file, encoding="utf-8") as fh:
            backend_version = fh.read().strip()
        if not backend_version:
            raise RuntimeError("R fgsea packageVersion 为空")
        _write_summary(output_dir, "enrichment_analysis_gsea",
                       f"R fgsea {backend_version} (fgseaMultilevel)",
                       f"nPermSimple={n_perm}, min_gs={min_gs}, max_gs={max_gs}; "
                       + f"{_gsea_outcome_note(result_csv)}", _gsea_result_rows(result_csv))
        return None

    # --- Python 官方算法等价实现 ---
    print("[gsea] 使用 Python 官方算法等价实现（加权运行和 + 经验置换 + BH）。")
    res = _gsea_python_fallback(df, fc_col, mz_col, feature_kegg, cpd2path,
                                min_gs, max_gs, n_perm)
    res = _write_gsea_result(res, result_csv)
    _write_summary(output_dir, "enrichment_analysis_gsea",
                   "Python algorithm-equivalent GSEA (weighted ES + permutation)",
                   "fgsea 不可用，使用官方算法等价兜底（Subramanian 2005 / calcGseaStat 口径）; "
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
    """ChemRICH：化学相似性富集（官方算法，Python 等价实现）。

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
        文档站 chemrich.idsl.me）。故本实现不再调用不存在的 R 包接口，改为
        Python 忠实实现官方算法（详见 chemrich_official_facts.md）。
    官方算法要点（论文 Enrichment statistics 小节 + 官方脚本逐字）：
      - 集合（set）由用户提供，一个化合物一个集合（non-overlapping）；官方允许
        "chemical class, a pathway, a subclass, an ontology term…" 等任意集合
        定义。本实现 set 来源：化学类别类列（优先）> 本地 KEGG 最特异通路。
      - 集合频数 ≥3 才检验（官方 table(ndf$set)>2）；集合内无成员 raw p<0.05
        时簇 p=1（官方硬编码 0.05，此处用 pvalue_cutoff 参数，默认一致）；
      - 簇级统计量 = 单样本 KS 检验 ks.test(p, "punif", alternative="greater")
        （检验集合内 p 值偏离均匀分布；论文明确拒绝 Fisher/hypergeometric：
        其显著性依赖背景库大小）；p=0 截为 2.2e-20；
      - FDR = p.adjust(method="fdr")（BH）。无背景库、无硬性 p 阈值二值化。
    差异标注：官方"化学类别"语义 = MeSH 本体 + PubChem 881-bit 指纹 Tanimoto
    相似性（>0.90/放宽 >0.75）映射（本机无 MeSH/指纹库，直接用输入表类别列）；
    effect_size 方向由 log2FC 符号近似（官方 fold change / beta 方向，幅度不用）；
    R ks.test 与 scipy kstest 小样本数值可能略有出入（未确认项）。
    mz_window_da / mz_window_ppm 参数已废弃（官方无 m/z 近邻聚类概念），保留
    仅为接口向后兼容，不再使用；min_cluster_size 默认值按官方 ≥3 修正（原 2）。
    """
    print("\nPerforming ChemRICH chemical similarity enrichment (official algorithm, KS test)...")
    df, input_path = _read_differential_table(
        input_dir, annotation_candidates_dir=annotation_candidates_dir, output_dir=output_dir,
        pvalue_cutoff=pvalue_cutoff)
    os.makedirs(output_dir, exist_ok=True)
    result_csv = os.path.join(output_dir, "enrichment_analysis_chemrich_result.csv")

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

    # set 分配需要本地 KEGG 通路映射（无类别列时的兜底 set 定义）
    feature_kegg = _feature_kegg_ids(df, mz_col=_resolve_col(df, _MZ_ALIASES),
                                     network=use_network_kegg and category_col is None,
                                     cache_path=os.path.join(output_dir, "kegg_mz_cache.json"))
    cpd2path, path2cpd = _load_compound_pathway()

    feat2set = _chemrich_set_assignment(df, category_col, feature_kegg, cpd2path, path2cpd)
    if not feat2set:
        raise ValueError("ChemRICH 缺少可用化学类别或 KEGG 映射；请关联分类/鉴定结果与全量统计结果")
    fc_col = _resolve_col(df, _LOG2FC_ALIASES)
    name_col = _resolve_col(df, ['compound_name', 'name'])
    res = _chemrich_ks_enrich(df, p_col, fc_col, name_col, feat2set,
                              pvalue_cutoff, min_cluster_size)
    res.to_csv(result_csv, index=False)
    _write_summary(output_dir, "enrichment_analysis_chemrich",
                   "ChemRICH official algorithm (one-sample KS test vs uniform), Python",
                   "官方仓库为脚本分发（无 R 包接口；ChemRICH::ChemRICH 不存在），"
                   "按官方论文+脚本实现；pvalue_cutoff="
                   f"{pvalue_cutoff}, min_cluster_size={min_cluster_size}"
                   + ("；未提供 log2FC，变化方向未评估" if fc_col is None else ""), len(res))
    return None
