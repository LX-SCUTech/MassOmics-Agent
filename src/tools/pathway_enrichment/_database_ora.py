# KEGG、HMDB、Reactome、BioCyc 的离线或官方服务 ORA 实现。
import os
import json
import math
import re
import subprocess
import tempfile

import pandas as pd

from src.annotation_contracts import normalize_annotations
from src.result_tables import resolve_result_table, validate_result_table
from src.table_contracts import read_table
from src.tools.pathway_enrichment._input_evidence import (
    BIOCYC_COLUMNS, biocyc_columns, biocyc_ids, compound_key, database_compound_sets,
    preflight_pathway_outputs, prepare_pathway_input, read_pathway_mapping,
    write_pathway_mapping_audit,
)
from src.tools.shared.runtime_helpers import _get_rscript, _r_libpaths_prefix

# pathway_analysis_kegg_result.csv 的标准列（enricher 输出 / 空表共用）
_RESULT_COLUMNS = [
    "ID", "Description", "GeneRatio", "BgRatio",
    "pvalue", "p.adjust", "qvalue", "geneID", "Count",
]

# KEGG compound ID 候选列名
_KEGG_COLUMN_CANDIDATES = [
    "kegg_id", "kegg", "keggid", "cpd_id", "cpd",
    "compound_id", "kegg_compound_id",
]

# 合法 KEGG compound ID 形如 C00031
_CPD_ID_RE = re.compile(r"^C\d+$")


def _find_input_table(input_dir: str) -> str | None:
    """Resolve a controlled annotation table or an annotated full statistics table."""
    try:
        return resolve_result_table(input_dir, role="annotation")
    except FileNotFoundError:
        try:
            path = resolve_result_table(input_dir, role="statistics")
            validate_result_table(path, "annotation")
            return path
        except (FileNotFoundError, ValueError):
            return None


def _detect_kegg_column(df: pd.DataFrame) -> str | None:
    """识别 KEGG compound ID 列（忽略大小写匹配候选列名）。"""
    cols = [c for c in df.columns if isinstance(c, str)]
    for cand in _KEGG_COLUMN_CANDIDATES:
        for c in cols:
            if c.strip().lower() == cand.lower():
                return c
    return None


def _extract_kegg_ids(df: pd.DataFrame, col: str) -> list[str]:
    """提取列中合法的 KEGG compound ID（剥除 cpd: 前缀，去重保序）。"""
    ids, seen = [], set()
    for raw in df[col].astype(object).tolist():
        if raw is None or pd.isna(raw):
            continue
        s = str(raw).strip()
        if not s or s.lower() in ("na", "nan", "none"):
            continue
        s = s.replace("cpd:", "").replace("CPD:", "")
        for token in re.split(r"[;|,/\s]+", s):
            t = token.strip()
            if _CPD_ID_RE.match(t) and t not in seen:
                seen.add(t)
                ids.append(t)
    return ids


def needs_annotation(path, database):
    """Use the actual single-input resolvers. Preserve ambiguity errors for B."""
    frame = normalize_annotations(read_table(path), require_id=False)
    if database == "kegg":
        column = _detect_kegg_column(frame)
        return column is None or not _extract_kegg_ids(frame, column)
    if database == "biocyc" and not biocyc_columns(frame):
        return True
    resolvers = {"hmdb": _resolve_hmdb_ids,
                 "biocyc": _resolve_biocyc_ids, "reactome": _resolve_reactome_ids}
    return not resolvers[database](frame)[0]


def _detect_precursor_mz_column(df: pd.DataFrame) -> str | None:
    """Locate measured query-ion m/z, never reference-library or molecular-formula mass."""
    columns = {str(column).strip().casefold(): column for column in df.columns}
    for alias in ("mz", "m/z", "precursor_mz", "query_precursor_mz", "ionmass"):
        if alias in columns:
            return columns[alias]
    return None


def _collect_kegg_ids(df: pd.DataFrame):
    """仅收集表中明确给出的 KEGG 化合物编号。"""
    col = _detect_kegg_column(df)
    if col is not None:
        ids = _extract_kegg_ids(df, col)
        if ids:
            return ids, f"KEGG ID 列: {col}"

    if _detect_precursor_mz_column(df) is not None:
        raise ValueError("KEGG 不支持由 m/z 推断化合物；请提供真实 kegg_id 注释")
    return [], "无 KEGG compound ID 列"


def _resolve_compound_pathway_tsv(explicit: str | None) -> str | None:
    """解析化合物-通路映射文件（参数优先，其次默认 database_file 位置）。"""
    if explicit:
        if not os.path.isfile(explicit):
            raise FileNotFoundError(f"compound_pathway_tsv 不存在: {explicit}")
        return explicit
    default = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "../..", "database_file/compound_pathway.tsv"
    )
    if os.path.isfile(default):
        from src.tools.shared.pathway_resources import kegg_snapshot_audit
        kegg_snapshot_audit(default)
        return default
    return None


def _get_pathway_names() -> dict[str, str]:
    """读取共享的离线通路名称，不联网，也不使用内置片段表。"""
    from src.tools.shared.pathway_resources.names import kegg_pathway_names

    return dict(kegg_pathway_names())


def _prepare_ora_sets(compound_ids, pathways, observed_universe, id_column):
    """Resolve the query and test background against compounds in TERM2GENE."""
    mapped_ids = {member for members in pathways.values() for member in members}
    query_ids = list(dict.fromkeys(
        compound_key(value, id_column)
        for value in compound_ids if str(value).strip()
    ))
    if observed_universe is None:
        requested_background = mapped_ids
        mode = "term2gene"
    else:
        if isinstance(observed_universe, (str, bytes)):
            raise TypeError("observed_universe 必须是化合物 ID 列表，不能是单个字符串")
        requested_background = {
            compound_key(value, id_column)
            for value in observed_universe if str(value).strip()
        }
        if not requested_background:
            raise ValueError("observed_universe 不能为空")
        mode = "observed_universe"

    background_ids = sorted(requested_background & mapped_ids)
    if not background_ids:
        raise ValueError("observed_universe 与 TERM2GENE 没有可用的化合物交集")
    query_in_background = sorted(set(query_ids) & set(background_ids))
    audit: dict[str, int | str] = {
        "background_mode": mode,
        "background_requested": len(requested_background),
        "background_mapped": len(background_ids),
        "query_requested": len(query_ids),
        "query_in_background": len(query_in_background),
        "query_outside_background": len(set(query_ids) - set(background_ids)),
    }
    # R 读取的是交集，需保留取交集前查询为空、未命中库和被背景排除的区别。
    if not query_in_background:
        audit["empty_reason"] = ("no_compound" if not query_ids else
                                 "no_mapping_match" if mapped_ids.isdisjoint(query_ids)
                                 else "no_query_in_universe")
    return query_in_background, background_ids, audit


def _r_string(value: object) -> str:
    """Render a path or other scalar as a safely quoted R string."""
    return json.dumps(os.fspath(value) if isinstance(value, os.PathLike) else str(value),
                      ensure_ascii=False)


def _validate_ora_parameters(pvalue_cutoff, padj_method, qvalue_cutoff,
                             min_gs, max_gs, top_n):
    if type(pvalue_cutoff) not in (int, float) or not math.isfinite(pvalue_cutoff) or not 0 <= pvalue_cutoff <= 1:
        raise ValueError("pvalue_cutoff 必须是 [0,1] 内的有限数")
    if padj_method not in {"holm", "hochberg", "hommel", "bonferroni", "BH", "BY", "fdr", "none"}:
        raise ValueError(f"不支持的 padj_method: {padj_method!r}")
    if type(qvalue_cutoff) not in (int, float) or not math.isfinite(qvalue_cutoff) or not 0 <= qvalue_cutoff <= 1:
        raise ValueError("qvalue_cutoff 必须是 [0,1] 内的有限数")
    if type(min_gs) is not int or type(max_gs) is not int or min_gs < 1 or max_gs < min_gs:
        raise ValueError("min_gs/max_gs 必须满足 1 <= min_gs <= max_gs")
    if type(top_n) is not int or top_n < 0:
        raise ValueError("top_n 必须是非负整数")


def _ora_audit_text(audit: dict[str, int | str]) -> str:
    return ", ".join(f"{key}={value}" for key, value in audit.items() if key != "empty_reason")


def _prepare_dual_input(database, id_column, input_dir, annotations, output_dir, cutoff, **local):
    prefix = f"pathway_analysis_{database}"
    preflight_pathway_outputs(output_dir, f"{prefix}_result.csv", f"{prefix}_summary.txt",
                              "pathway_mapping_audit.csv", "pathway_da_scores.csv")
    prepared = prepare_pathway_input(
        input_dir, annotations, output_dir, pvalue_cutoff=cutoff, background_scope="mapped_compound",
        mapping_targets=(id_column,) if id_column in {"kegg_id", "hmdb_id"} else (),
        database_id_column=id_column, **local)
    return os.path.join(output_dir, "pathway_statistics_background.csv"), prepared.full_background


def pathway_analysis_kegg_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    compound_pathway_tsv: str | None = None,
    mass_ppm: float = 10.0,
    observed_universe: list[str] | None = None,
    annotation_candidates_dir: str | None = None,
    local_compound_key_tsv: str | None = None,
    local_kegg_cross_tsv: str | None = None,
) -> None:
    """KEGG compound ORA through the shared clusterProfiler engine."""
    _validate_ora_parameters(pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs, top_n)
    if type(mass_ppm) not in (int, float) or not math.isfinite(mass_ppm) or mass_ppm != 10.0:
        raise ValueError("mass_ppm 已失效，不支持质量换算；请提供真实 KEGG 编号")
    if annotation_candidates_dir is None and (local_compound_key_tsv is not None or local_kegg_cross_tsv is not None):
        raise ValueError("explicit local structure mapping requires annotation_candidates_dir")

    print("\nPerforming KEGG pathway enrichment analysis...")
    if annotation_candidates_dir is not None:
        input_file, df = _prepare_dual_input(
            "kegg", "kegg_id", input_dir, annotation_candidates_dir, output_dir, pvalue_cutoff,
            local_compound_key_tsv=local_compound_key_tsv, local_kegg_cross_tsv=local_kegg_cross_tsv)
        compound_ids, observed_universe = database_compound_sets(
            df, "kegg_id", output_dir, observed_universe)
        source_note = "完整观测背景与无歧义 KEGG 候选映射"
    else:
        input_file = _find_input_table(input_dir)
        if input_file is None:
            raise FileNotFoundError("input_dir 内未找到受支持的统计或注释表")
        df = normalize_annotations(read_table(input_file), require_id=False)
        if df.empty:
            raise ValueError(f"输入表为空: {input_file}")

        compound_ids, source_note = _collect_kegg_ids(df)
        if not compound_ids:
            raise ValueError(f"无可用 KEGG compound ID（{source_note}）；请连接含有效 KEGG ID 的鉴定结果")

    mapping_tsv = _resolve_compound_pathway_tsv(compound_pathway_tsv)
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 compound_pathway.tsv 映射资源；请提供正式本地映射文件")
    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_kegg_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_kegg_summary.txt")
    term2name_file = os.path.join(os.path.dirname(os.path.abspath(mapping_tsv)), "pathway_names.tsv")
    temporary_names = None
    if not os.path.isfile(term2name_file):
        names = _get_pathway_names()
        if names:
            fd, temporary_names = tempfile.mkstemp(suffix=".tsv")
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
                for pathway, name in sorted(names.items()):
                    handle.write(f"{pathway}\t{name}\n")
            term2name_file = temporary_names
        else:
            term2name_file = None
    try:
        audit = _run_ora_enricher(
            compound_ids, mapping_tsv, term2name_file, result_out,
            pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
            id_column="kegg_id", evidence_frame=df if annotation_candidates_dir is not None else None,
            observed_universe=observed_universe,
        )
    finally:
        if temporary_names:
            try:
                os.unlink(temporary_names)
            except OSError:
                pass
    _write_db_summary(
        "kegg", summary_out, input_file, source_note,
        f"pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}; "
        + _ora_audit_text(audit), result_out, top_n, pvalue_cutoff, audit.get("empty_reason"),
    )
    print(f"  [pathway_analysis] 结果已写入: {result_out}")
    print(f"  [pathway_analysis] 摘要已写入: {summary_out}")


# ===========================================================================
# HMDB / Reactome / BioCyc 通路分析
# ---------------------------------------------------------------------------
# 说明：
#   - HMDB 使用直接编号，或由精确 SMILES / KEGG 对应映射到 HMDB。
#   - Reactome 可使用官方在线 ORA，或显式选择带来源清单的本地映射。
#   - BioCyc 使用本地映射，缺少映射文件时明确失败。
# ===========================================================================

_DB_FILE_DIR = os.path.abspath(
    os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "..", "..", "database_file")
)

# HMDB：官方 7 位访问号（HMDB0000001，facts §2a）；候选列名
_HMDB_COLUMN_CANDIDATES = [
    "hmdb_id", "hmdb", "hmdbid", "hmdb_accession", "hmdb_compound_id",
]
_HMDB_ID_RE = re.compile(r"^HMDB\d{7}$")

# Reactome：官方支持 ChEBI 标识符（facts §2d）；候选列名（接受 chEBI 大小写变体）
_REACTOME_COLUMN_CANDIDATES = [
    "chebi", "chebi_id", "chebi_compound_id", "chebiid",
]
# 提取时剥 CHEBI: 前缀后应为纯数字（匹配大小写不敏感，见 _extract_ids）
_CHEBI_ID_RE = re.compile(r"^\d+$")
_CHEBI_PREFIXES = ("CHEBI:",)

def _detect_id_column(df: pd.DataFrame, candidates: list[str]) -> str | None:
    """识别候选 ID 列（忽略大小写匹配列名）。"""
    cols = [c for c in df.columns if isinstance(c, str)]
    for cand in candidates:
        for c in cols:
            if c.strip().lower() == cand.lower():
                return c
    return None


def _extract_ids(df: pd.DataFrame, col: str, id_re: re.Pattern,
                 prefixes: tuple[str, ...] = ()) -> list[str]:
    """提取列中合法 ID（剥前缀、按分隔符切分、去重保序）。"""
    ids, seen = [], set()
    for raw in df[col].astype(object).tolist():
        if raw is None or pd.isna(raw):
            continue
        s = str(raw).strip()
        if not s or s.lower() in ("na", "nan", "none"):
            continue
        for token in re.split(r"[;|,/\s]+", s):
            t = token.strip()
            for p in prefixes:
                if t.lower().startswith(p.lower()):
                    t = t[len(p):]
                    break
            if id_re.match(t) and t not in seen:
                seen.add(t)
                ids.append(t)
    return ids


def _resolve_db_mapping_tsv(db: str, explicit: str | None) -> str | None:
    """解析 <db> 化合物-通路映射文件（参数优先，其次 database_file/<db>_pathway.tsv）。"""
    if explicit:
        if not os.path.isfile(explicit):
            raise FileNotFoundError(f"{db}_pathway_tsv 不存在: {explicit}")
        return explicit
    default = os.path.join(_DB_FILE_DIR, f"{db}_pathway.tsv")
    if os.path.isfile(default):
        return default
    return None


def _resolve_names_tsv(db: str) -> str | None:
    """database_file/<db>_pathway_names.tsv（通路 ID -> 名称），不存在返回 None。"""
    p = os.path.join(_DB_FILE_DIR, f"{db}_pathway_names.tsv")
    return p if os.path.isfile(p) else None


def _run_ora_enricher(compound_ids: list[str], mapping_tsv: str,
                      term2name_file: str | None, result_out: str,
                      pvalue_cutoff: float, padj_method: str, qvalue_cutoff: float,
                      min_gs: int, max_gs: int,
                      observed_universe: list[str] | None = None, *,
                      require_mapped_query: bool = False, id_column=None,
                      evidence_frame=None, reactome=None) -> dict[str, int | str]:
    """四库共用的离线 ORA 引擎。合法零行返回 EMPTY_REASON，R 失败直接报错。

    结果仅保留 _RESULT_COLUMNS 九列，丢弃后端额外列。缺少必要列时直接报错。
    """
    pathways = read_pathway_mapping(mapping_tsv, id_column)
    query_ids, background_ids, audit = _prepare_ora_sets(
        compound_ids, pathways, observed_universe, id_column)
    if evidence_frame is not None:
        from pathlib import Path
        from src.tools.shared.pathway_resources import mapping_audit
        directory = Path(result_out).parent
        write_pathway_mapping_audit(evidence_frame, id_column, directory, pathways,
                                    observed_universe=background_ids, min_gs=min_gs,
                                    max_gs=max_gs, reactome=reactome,
                                    ora_sets=(set(background_ids), set(query_ids)),
                                    pathway_resource=reactome or mapping_audit(mapping_tsv))
    empty_input = audit.pop("empty_reason", None)
    if require_mapped_query and empty_input == "no_mapping_match":
        raise ValueError("输入的化合物 ID 均未命中指定通路映射，无法确认数据库身份")
    with tempfile.TemporaryDirectory(prefix="moa-ora-") as work:
        compound_file = os.path.join(work, "query.txt")
        universe_file = os.path.join(work, "background.txt")
        members_file = os.path.join(work, "members.tsv")
        for filename, ids in ((compound_file, query_ids), (universe_file, background_ids)):
            with open(filename, "w", encoding="utf-8") as handle:
                handle.writelines(f"{value}\n" for value in ids)
        with open(members_file, "w", encoding="utf-8") as handle:
            for pathway, members in pathways.items():
                handle.writelines(f"{value}\t{pathway}\n" for value in sorted(members))
        mapping_tsv_r = _r_string(os.path.abspath(members_file))
        compound_file_r = _r_string(os.path.abspath(compound_file))
        universe_file_r = _r_string(os.path.abspath(universe_file))
        term2name_file_r = _r_string(os.path.abspath(term2name_file) if term2name_file else "")
        result_out_r = _r_string(os.path.abspath(result_out))
        r_script = f"""
{_r_libpaths_prefix()}

library(clusterProfiler)

compound_file <- {compound_file_r}
universe_file <- {universe_file_r}
result_out <- {result_out_r}
mapping_tsv <- {mapping_tsv_r}
term2name_file <- {term2name_file_r}

res_cols <- c("ID", "Description", "GeneRatio", "BgRatio",
              "pvalue", "p.adjust", "qvalue", "geneID", "Count")

write_empty <- function(out, reason) {{
    df <- data.frame(matrix(ncol = length(res_cols), nrow = 0))
    colnames(df) <- res_cols
    write.csv(df, out, row.names = FALSE)
    cat("EMPTY_REASON:", reason, "\\n")
}}

compound_list <- readLines(compound_file)
compound_list <- compound_list[nzchar(compound_list)]
compound_list <- unique(compound_list)
universe <- readLines(universe_file)
universe <- unique(universe[nzchar(universe)])

if (length(compound_list) == 0) {{
    write_empty(result_out, {_r_string(empty_input or "no_compound")})
    quit("no", status = 0)
}}

cpd2path <- read.table(mapping_tsv, sep = "\\t", header = FALSE,
                       colClasses = c("character", "character"), na.strings = NULL,
                       stringsAsFactors = FALSE, fill = FALSE,
                       quote = "", comment.char = "")
colnames(cpd2path) <- c("compound", "pathway")
term2gene <- cpd2path[, c("pathway", "compound"), drop = FALSE]

if (length(intersect(compound_list, term2gene$compound)) == 0) {{
    write_empty(result_out, "no_mapping_match")
    quit("no", status = 0)
}}

term2gene <- term2gene[term2gene$compound %in% universe, , drop = FALSE]
compound_list <- intersect(compound_list, universe)
if (length(universe) == 0) stop("observed_universe has no compounds in TERM2GENE")
if (length(compound_list) == 0) {{
    write_empty(result_out, "no_query_in_universe")
    quit("no", status = 0)
}}

term2name <- NULL
if (nzchar(term2name_file) && file.exists(term2name_file)) {{
    nm <- read.table(term2name_file, sep = "\\t", header = FALSE,
                     colClasses = c("character", "character"), na.strings = NULL,
                     stringsAsFactors = FALSE, fill = FALSE, quote = "", comment.char = "")
    if (ncol(nm) != 2) stop("term2name must contain exactly two columns")
    if (nrow(nm) > 0) {{
        colnames(nm) <- c("term", "name")
        term2name <- nm
    }}
}}

res <- enricher(
    gene = compound_list,
    universe = universe,
    TERM2GENE = term2gene,
    TERM2NAME = term2name,
    pvalueCutoff = {pvalue_cutoff},
    pAdjustMethod = "{padj_method}",
    qvalueCutoff = {qvalue_cutoff},
    minGSSize = {min_gs},
    maxGSSize = {max_gs}
)

# enricher 在没有符合规模要求的集合时可能返回 NULL。
if (is.null(res)) {{
    write_empty(result_out, "no_significant")
    quit("no", status = 0)
}}

# 统一输出契约：仅保留 res_cols 九列且按该顺序写出；
# 后端特有列（如 clusterProfiler 的 RichFactor/FoldEnrichment/zScore）一律丢弃
enrich_df <- as.data.frame(res)
missing_cols <- setdiff(res_cols, colnames(enrich_df))
if (length(missing_cols) > 0) {{
    stop("enricher result missing required columns: ", paste(missing_cols, collapse = ", "))
}}
if (nrow(enrich_df) == 0) {{
    write_empty(result_out, "no_significant")
    quit("no", status = 0)
}}
enrich_df <- enrich_df[, res_cols, drop = FALSE]
write.csv(enrich_df, result_out, row.names = FALSE)
cat("DONE\\n")
"""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".R", delete=False) as f:
            f.write(r_script)
            r_file = f.name
        try:
            proc = subprocess.run([_get_rscript(), r_file], capture_output=True, text=True)
        finally:
            os.unlink(r_file)
        if proc.returncode != 0:
            raise RuntimeError(f"R 脚本执行失败:\n{proc.stdout}\n{proc.stderr}")
    reasons = [line.partition(":")[2].strip() for line in proc.stdout.splitlines()
               if line.strip().startswith("EMPTY_REASON:")]
    if reasons:
        if len(reasons) != 1 or reasons[0] not in _R_EMPTY_REASONS:
            raise RuntimeError(f"R 返回异常 EMPTY_REASON: {reasons!r}")
        audit["empty_reason"] = reasons[0]
    return audit


_R_EMPTY_REASONS = {
    "no_compound": "没有入选的查询化合物",
    "no_mapping_match": "查询化合物均未命中通路映射",
    "no_query_in_universe": "没有输入化合物落在统计背景中",
    "no_significant": "当前通路规模和显著性条件下没有可报告的通路",
}


def _write_db_summary(db: str, summary_out: str, input_file: str, source_note: str,
                      params_line: str, result_out: str, top_n: int,
                      pvalue_cutoff: float, empty_reason: str | None = None) -> None:
    """按 KEGG 摘要格式写 <db> 摘要（显著 = p.adjust <= pvalue_cutoff）。"""
    summary_lines = [
        f"# pathway_analysis_{db} 摘要",
        f"# 输入: {os.path.basename(input_file)}",
        f"# 来源: {source_note}",
        f"# 参数: {params_line}",
    ]
    result_df = pd.read_csv(result_out)
    if list(result_df.columns) != _RESULT_COLUMNS:
        raise RuntimeError(f"ORA 结果列不符合九列契约: {list(result_df.columns)}")
    if result_df.empty:
        if empty_reason == "reactome_empty" and db == "reactome":
            summary_lines.append("# 原因: Reactome 在线服务返回空通路列表")
        elif empty_reason in _R_EMPTY_REASONS:
            summary_lines.extend([f"# 原因: {_R_EMPTY_REASONS[empty_reason]}",
                                  f"EMPTY_REASON: {empty_reason}"])
        else:
            raise RuntimeError("ORA 空表缺少有效的 EMPTY_REASON")
    else:
        if empty_reason:
            raise RuntimeError("ORA 非空结果与 EMPTY_REASON 矛盾")
        sig = result_df[result_df["p.adjust"].notna()]
        sig = sig[sig["p.adjust"] <= pvalue_cutoff]
        sig = sig.sort_values("p.adjust", na_position="last")
        summary_lines.append(f"富集通路数: {len(result_df)}; 显著通路数: {len(sig)}")
        summary_lines.append("")
        for _, row in sig.head(top_n).iterrows():
            summary_lines.append(
                f"{row['ID']}\t{row['Description']}\t"
                f"p={row['pvalue']:.3g}\tpadj={row['p.adjust']:.3g}\tCount={row['Count']}"
            )
    with open(summary_out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(summary_lines) + "\n")


# ---------- HMDB：ID 解析与离线映射（官方 PathBank 数据） ----------

_HMDB_KEY_CACHE: dict[str, set[str]] | None = None
_HMDB_KEGG_CACHE: dict[str, set[str]] | None = None


def _load_hmdb_compound_key() -> dict[str, set[str]]:
    """SMILES -> HMDB ID（官方 PathBank hmdb_compound_key.tsv，惰性加载）。"""
    global _HMDB_KEY_CACHE
    if _HMDB_KEY_CACHE is None:
        d: dict[str, set[str]] = {}
        p = os.path.join(_DB_FILE_DIR, "hmdb_compound_key.tsv")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) >= 3 and parts[2].strip() and parts[0].strip():
                        d.setdefault(parts[2].strip(), set()).add(parts[0].strip())
        _HMDB_KEY_CACHE = d
    return _HMDB_KEY_CACHE


def _load_hmdb_kegg_cross() -> dict[str, set[str]]:
    """KEGG compound ID -> HMDB ID（官方 PathBank 数据中的官方对应，惰性加载）。"""
    global _HMDB_KEGG_CACHE
    if _HMDB_KEGG_CACHE is None:
        d: dict[str, set[str]] = {}
        p = os.path.join(_DB_FILE_DIR, "hmdb_kegg_cross.tsv")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
                        key = parts[0].strip().removeprefix("cpd:")
                        value = parts[1].strip().removeprefix("cpd:")
                        d.setdefault(key, set()).add(value)
        _HMDB_KEGG_CACHE = d
    return _HMDB_KEGG_CACHE


def _resolve_hmdb_ids(df: pd.DataFrame) -> tuple[list[str], str]:
    """逐行解析 HMDB ID，并拒绝映射表或来源之间的歧义。"""
    try:
        df = normalize_annotations(df, require_id=False)
    except ValueError as exc:
        raise ValueError(f"HMDB 输入表无法解析为注释数据: {exc}") from exc
    col = _detect_id_column(df, _HMDB_COLUMN_CANDIDATES)
    has_smiles = "smiles" in df.columns
    hmdb_by_smiles = _load_hmdb_compound_key() if has_smiles else {}
    kegg_col = _detect_kegg_column(df)
    cross = _load_hmdb_kegg_cross() if kegg_col is not None else {}

    def values_for(mapping, key: str, source: str) -> set[str]:
        raw_values = mapping.get(key, set())
        values = {raw_values} if isinstance(raw_values, str) else set(raw_values)
        if len(values) > 1:
            raise ValueError(f"HMDB {source} 映射一对多，拒绝静默选择: {key} -> {sorted(values)}")
        return values

    resolved: list[str] = []
    seen: set[str] = set()
    used_sources: set[str] = set()
    for row_number, (_, row) in enumerate(df.iterrows(), 2):
        by_source: dict[str, set[str]] = {}
        if col is not None:
            direct = _extract_ids(pd.DataFrame({col: [row[col]]}), col,
                                  _HMDB_ID_RE, ("HMDB:", "hmdb:"))
            if direct:
                by_source["HMDB ID"] = set(direct)
        smiles = row.get("smiles")
        if smiles is not None and not pd.isna(smiles):
            values = values_for(hmdb_by_smiles, str(smiles).strip(), "SMILES")
            if values:
                by_source["SMILES"] = set(values)
        if kegg_col is not None:
            kegg_ids = _extract_kegg_ids(pd.DataFrame({kegg_col: [row[kegg_col]]}), kegg_col)
            values = {hmdb for kegg_id in kegg_ids
                      for hmdb in values_for(cross, kegg_id, "KEGG")}
            if values:
                by_source["KEGG"] = values
        if any(len(values) > 1 for values in by_source.values()):
            raise ValueError(f"HMDB 第 {row_number} 行同一来源映射到多个编号，拒绝静默选择")
        candidates = set().union(*by_source.values()) if by_source else set()
        if len(candidates) > 1:
            details = ", ".join(f"{source}={sorted(values)}" for source, values in by_source.items())
            raise ValueError(f"HMDB 第 {row_number} 行多来源编号冲突: {details}")
        if candidates:
            value = next(iter(candidates))
            if value not in seen:
                seen.add(value)
                resolved.append(value)
            used_sources.update(by_source)
    if resolved:
        return resolved, "逐行核对来源: " + ", ".join(sorted(used_sources))
    return [], f"无 HMDB ID 列或可解析映射（候选: {', '.join(_HMDB_COLUMN_CANDIDATES)}）"


def pathway_analysis_hmdb_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    hmdb_pathway_tsv: str | None = None,
    observed_universe: list[str] | None = None,
    annotation_candidates_dir: str | None = None,
) -> None:
    """HMDB 通路富集分析（ORA）。

    官方依据：HMDB 定位为代谢物条目数据库、无官方在线富集服务，通路字段为每记录官方字段，
    官方通路体系为 PathBank（HMDB 5.0 官方论文 NAR 2022, gkab1062）；本实现离线优先，
    化合物→通路映射来自官方 PathBank 下载（pathbank.org/downloads，人类子集，
    database_file/hmdb_pathway.tsv，构建见 mapping_build_manifest.md）。

    输入：input_dir 内差异特征表；化合物来源优先级：
      1) HMDB ID 列（hmdb_id / hmdb / hmdbid / hmdb_accession / hmdb_compound_id）
      2) SMILES 列精确匹配官方 hmdb_compound_key.tsv（PathBank 官方 SMILES）
      3) kegg_id 列经官方 KEGG↔HMDB 对应（hmdb_kegg_cross.tsv）
    映射文件优先级：hmdb_pathway_tsv 参数 > database_file/hmdb_pathway.tsv；缺少资源明确失败。

    输出：pathway_analysis_hmdb_result.csv + pathway_analysis_hmdb_summary.txt。
    依赖 R 包：clusterProfiler（MOA 基线已装）。
    """
    print("\nPerforming HMDB pathway enrichment analysis...")
    _validate_ora_parameters(pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs, top_n)
    if annotation_candidates_dir is not None:
        input_file, df = _prepare_dual_input(
            "hmdb", "hmdb_id", input_dir, annotation_candidates_dir, output_dir, pvalue_cutoff)
        compound_ids, observed_universe = database_compound_sets(
            df, "hmdb_id", output_dir, observed_universe)
        source_note = "完整观测背景与无歧义 HMDB 候选映射"
    else:
        input_file = _find_input_table(input_dir)
        if input_file is None:
            raise FileNotFoundError("input_dir 内未找到差异特征表")
        df = normalize_annotations(read_table(input_file), require_id=False)
        if df is None or df.empty:
            raise ValueError(f"输入表为空: {input_file}")

        compound_ids, source_note = _resolve_hmdb_ids(df)

    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_hmdb_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_hmdb_summary.txt")

    mapping_tsv = _resolve_db_mapping_tsv("hmdb", hmdb_pathway_tsv)
    if not compound_ids and annotation_candidates_dir is None:
        raise ValueError(f"无可用 HMDB compound ID（{source_note}）；请连接含有效数据库 ID 的鉴定结果")
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 hmdb_pathway.tsv 映射资源；请提供正式映射文件")
    term2name_file = _resolve_names_tsv("hmdb")
    universe_audit = _run_ora_enricher(
        compound_ids, mapping_tsv, term2name_file, result_out,
        pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
        id_column="hmdb_id", evidence_frame=df if annotation_candidates_dir is not None else None,
        observed_universe=observed_universe,
    )
    _write_db_summary(
        "hmdb", summary_out, input_file, source_note,
        f"pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}; "
        + _ora_audit_text(universe_audit),
        result_out, top_n, pvalue_cutoff, universe_audit.get("empty_reason"),
    )
    print(f"  [pathway_analysis] HMDB 结果已写入: {result_out}")
    print(f"  [pathway_analysis] HMDB 摘要已写入: {summary_out}")


# ---------- Reactome：官方 Analysis Service 或明确选择的离线数据 ----------

def _resolve_reactome_ids(df: pd.DataFrame) -> tuple[list[str], str]:
    """ChEBI ID 解析（官方支持标识符；剥 CHEBI: 前缀，裸数字保留）。"""
    col = _detect_id_column(df, _REACTOME_COLUMN_CANDIDATES)
    if col is None:
        return [], f"无 ChEBI ID 列（候选: {', '.join(_REACTOME_COLUMN_CANDIDATES)}）"
    ids = _extract_ids(df, col, _CHEBI_ID_RE, _CHEBI_PREFIXES)
    return ids, f"ChEBI ID 列: {col}"


def _reactome_analysis_service(chebi_ids: list[str], species: str,
                               timeout: float = 15.0) -> dict | None:
    """调用 Reactome 官方 Analysis Service（POST /identifiers/，官方源码路由+参数）。

    请求构造按官方源码（IdentifiersController）与官方文档：text/plain，首行 # 头，
    每行一个 CHEBI:xxxxx；species/resource=TOTAL/includeDisease=true 显式传参。
    返回解析后的 JSON dict；网络失败/非 200/响应非 JSON 返回 None。
    网络失败、非 200 或响应不可解析时返回 None，由调用方交回 B 决定重试或明确改用离线入口。
    """
    import json as _json
    import urllib.parse
    import urllib.request

    body = "#Compounds\n" + "\n".join(f"CHEBI:{c}" for c in chebi_ids)
    url = ("https://reactome.org/AnalysisService/identifiers/?"
           f"species={urllib.parse.quote(species)}&resource=TOTAL&includeDisease=true")
    req = urllib.request.Request(url, data=body.encode("utf-8"),
                                 headers={"Content-Type": "text/plain"}, method="POST")
    try:
        # 使用系统证书校验。网络失败由调用方明确记录并交回 B，不能用关闭证书
        # 校验的方式制造“在线成功”或掩盖环境问题。
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return _json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None


def _reactome_response_to_df(data: dict) -> pd.DataFrame:
    """官方 Analysis Service 响应 -> 统一 9 列结果表。

    字段映射仅取官方文档/官方 JS 示例确认的字段：stId/name/entities.pValue/entities.fdr
    （facts §2b）；其余列（GeneRatio/BgRatio/geneID/Count）尽力而为：entities.found/total
    存在则填，否则留空——原始响应另存 pathway_analysis_reactome_raw.json 备查。
    """
    if not isinstance(data, dict) or not isinstance(data.get("pathways"), list):
        raise ValueError("Reactome 在线响应缺少有效 pathways 列表")
    pathways = data["pathways"]
    rows = []
    for index, p in enumerate(pathways, 1):
        if not isinstance(p, dict) or not isinstance(p.get("entities"), dict):
            raise ValueError(f"Reactome pathways[{index}] 不是有效通路记录")
        ent = p["entities"]
        st_id = p.get("stId")
        name = p.get("name")
        found = ent.get("found")
        total = ent.get("total")
        pvalue = ent.get("pValue")
        fdr = ent.get("fdr")
        if not isinstance(st_id, str) or not st_id.strip() or not isinstance(name, str) or not name.strip():
            raise ValueError(f"Reactome pathways[{index}] 缺少 stId 或 name")
        if (type(found) is not int or type(total) is not int or found < 0 or total < found
                or type(pvalue) not in (int, float) or type(fdr) not in (int, float)
                or not math.isfinite(pvalue) or not math.isfinite(fdr)
                or not 0 <= pvalue <= 1 or not 0 <= fdr <= 1):
            raise ValueError(f"Reactome pathways[{index}] 的实体数或 P 值无效")
        rows.append({
            "ID": st_id,
            "Description": name,
            # Reactome entities.total describes pathway entities, not the submitted query size.
            "GeneRatio": "",
            "BgRatio": "",
            "pvalue": pvalue,
            "p.adjust": fdr,
            "qvalue": None,
            "geneID": "",
            "Count": found,
        })
    return pd.DataFrame(rows, columns=_RESULT_COLUMNS)


def pathway_analysis_reactome_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    reactome_pathway_tsv: str | None = None,
    species: str = "Homo sapiens",
    use_online: bool = True,
    timeout: float = 15.0,
    observed_universe: list[str] | None = None,
    annotation_candidates_dir: str | None = None,
) -> None:
    """Reactome 通路富集分析（官方在线服务或明确选择的官方离线数据）。

    官方依据：Reactome 官方 Analysis Service 为在线 ORA 服务（超几何检验 + B-H FDR，
    Gillespie et al. NAR 2022, gkab1028；ChEBI 为官方支持标识符，facts §2d）。
    主路径：POST https://reactome.org/AnalysisService/identifiers/（species/resource=TOTAL）；
    在线服务失败不会自动切换统计口径。调用方需要重试在线服务，或显式设置
    ``use_online=false`` 使用 database_file/reactome_pathway.tsv（官方
    ChEBI2Reactome_All_Levels release 98，Homo sapiens 子集）。
    输入：差异特征表需含 ChEBI ID 列（chebi / chebi_id / chebi_compound_id / chebiid，
    接受 CHEBI: 前缀或裸数字）。
    输出：pathway_analysis_reactome_result.csv + pathway_analysis_reactome_summary.txt
      （在线主路径时另存 pathway_analysis_reactome_raw.json 官方原始响应）。
    """
    import json as _json

    print("\nPerforming Reactome pathway enrichment analysis...")
    _validate_ora_parameters(pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs, top_n)
    if (not isinstance(species, str) or not species.strip()
            or type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0
            or type(use_online) is not bool):
        raise ValueError("Reactome species 和正数 timeout 必须有效")
    if use_online and observed_universe is None and annotation_candidates_dir is None:
        unsupported = []
        if padj_method != "BH":
            unsupported.append("padj_method")
        if qvalue_cutoff != 0.1:
            unsupported.append("qvalue_cutoff")
        if min_gs != 3 or max_gs != 500:
            unsupported.append("min_gs/max_gs")
        if reactome_pathway_tsv is not None:
            unsupported.append("reactome_pathway_tsv")
        if unsupported:
            raise ValueError(
                "Reactome 在线服务不支持这些非默认/本地参数，请设置 use_online=False: "
                + ", ".join(unsupported)
            )
    if annotation_candidates_dir is not None:
        input_file, df = _prepare_dual_input(
            "reactome", "chebi_id", input_dir, annotation_candidates_dir, output_dir, pvalue_cutoff)
        chebi_ids, observed_universe = database_compound_sets(
            df, "chebi_id", output_dir, observed_universe)
        source_note = "完整观测背景与无歧义 ChEBI 候选映射"
    else:
        input_file = _find_input_table(input_dir)
        if input_file is None:
            raise FileNotFoundError("input_dir 内未找到差异特征表")
        df = normalize_annotations(read_table(input_file), require_id=False)
        if df is None or df.empty:
            raise ValueError(f"输入表为空: {input_file}")

        if _detect_id_column(df, _REACTOME_COLUMN_CANDIDATES) is None:
            raise ValueError(
                f"输入表缺少 ChEBI ID 列（候选: {', '.join(_REACTOME_COLUMN_CANDIDATES)}）: {input_file}"
            )

        chebi_ids, source_note = _resolve_reactome_ids(df)

    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_reactome_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_reactome_summary.txt")

    if not chebi_ids and annotation_candidates_dir is None:
        raise ValueError(f"无可用 ChEBI ID（{source_note}）；请连接含有效数据库 ID 的鉴定结果")

    params_line = f"pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}"

    # 在线服务使用自己的统计背景；显式背景只能由离线映射入口应用。
    online_skipped_for_universe = observed_universe is not None
    if use_online and not online_skipped_for_universe:
        resp = _reactome_analysis_service(chebi_ids, species, timeout)
        if isinstance(resp, dict) and resp.get("pathways") is not None:
            with open(os.path.join(output_dir, "pathway_analysis_reactome_raw.json"),
                      "w", encoding="utf-8") as fh:
                _json.dump(resp, fh, ensure_ascii=False, indent=1)
            resp_df = _reactome_response_to_df(resp)
            resp_df.to_csv(result_out, index=False)
            src = (f"Reactome 官方 Analysis Service（species={species}, resource=TOTAL; "
                   f"接口 2026-08-26 可达性见 facts §3）")
            _write_db_summary("reactome", summary_out, input_file, src, params_line,
                              result_out, top_n, pvalue_cutoff, "reactome_empty" if resp_df.empty else None)
            print(f"  [pathway_analysis] Reactome 结果已写入: {result_out}（官方在线服务）")
            print(f"  [pathway_analysis] Reactome 摘要已写入: {summary_out}")
            print("  [pathway_analysis] Reactome 官方原始响应: pathway_analysis_reactome_raw.json")
            return None
        raise RuntimeError(
            "Reactome 官方在线 Analysis Service 未返回可解析结果。"
            "不会静默切换到离线统计，请让 B 重试或明确改用 use_online=false。"
        )

    # 离线物种和版本由实际映射清单确认。
    mapping_tsv = _resolve_db_mapping_tsv("reactome", reactome_pathway_tsv)
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 reactome_pathway.tsv 映射资源；请提供正式映射文件")
    from src.tools.shared.pathway_resources import validate_reactome_mapping
    resource_audit = validate_reactome_mapping(mapping_tsv, species, _DB_FILE_DIR)
    term2name_file = _resolve_names_tsv("reactome")
    universe_audit = _run_ora_enricher(
        chebi_ids, mapping_tsv, term2name_file, result_out,
        pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
        id_column="chebi_id", evidence_frame=df if annotation_candidates_dir is not None else None,
        reactome=resource_audit, observed_universe=observed_universe,
    )
    offline_note = (f"{source_note}；离线 ChEBI2Reactome ORA，species={resource_audit['species']}，"
                    f"release {resource_audit['release']}")
    if online_skipped_for_universe:
        offline_note += "；为应用 observed_universe 跳过无法接受自定义背景的在线服务"
    _write_db_summary("reactome", summary_out, input_file, offline_note, params_line,
                      result_out, top_n, pvalue_cutoff, universe_audit.get("empty_reason"))
    with open(summary_out, "a", encoding="utf-8") as fh:
        import json
        fh.write("# resource: " + json.dumps(resource_audit, ensure_ascii=False) + "\n")
        fh.write(f"# 统计背景: {_ora_audit_text(universe_audit)}\n")
    print(f"  [pathway_analysis] Reactome 结果已写入: {result_out}（明确离线 ORA）")
    print(f"  [pathway_analysis] Reactome 摘要已写入: {summary_out}")


# ---------- BioCyc：官方通路数据映射 + ORA（数据缺失时明确失败） ----------

def _resolve_biocyc_ids(df: pd.DataFrame) -> tuple[list[str], str]:
    """单输入保留明确列内的编号，使用与双输入一致的前缀和分隔符规则。"""
    columns = biocyc_columns(df)
    if not columns:
        raise ValueError(f"输入表缺少 BioCyc/MetaCyc ID 列（候选: {', '.join(BIOCYC_COLUMNS)}）")
    ids = dict.fromkeys(identifier for col in columns for value in df[col] for identifier in biocyc_ids(value))
    return list(ids), f"BioCyc ID 列: {', '.join(columns)}"


def pathway_analysis_biocyc_impl(
    input_dir: str,
    output_dir: str,
    pvalue_cutoff: float = 0.05,
    padj_method: str = "BH",
    qvalue_cutoff: float = 0.1,
    min_gs: int = 3,
    max_gs: int = 500,
    top_n: int = 15,
    biocyc_pathway_tsv: str | None = None,
    observed_universe: list[str] | None = None,
    annotation_candidates_dir: str | None = None,
) -> None:
    """BioCyc（MetaCyc）通路富集分析（ORA）。

    官方依据：BioCyc 官方提供化合物→通路映射（MetaCyc META 层与各 PGDB 层，官方论文
    Karp et al., Metabolites 2015, 5:291, doi:10.3390/metabo5020291）；官方富集能力为
    Pathway Tools 本地软件功能，在线无公开 ORA 服务（facts §0/§2c）。
    本机 biocyc.org / websvc.biocyc.org 不可达（facts §3），database_file/biocyc_pathway.tsv
    无法从官方下载（mapping_build_manifest.md 如实记录）→ 缺少映射资源时明确报错；
    映射文件可经 biocyc_pathway_tsv 参数指定（用户自备官方数据文件）。
    输入：差异特征表需含 BioCyc ID 列（biocyc_id / biocyc_compound_id / metacyc_id /
    metacyc_compound_id / meta_compound_id / biocyc），由本地映射表确认编号身份。
    输出：pathway_analysis_biocyc_result.csv + pathway_analysis_biocyc_summary.txt。
    """
    print("\nPerforming BioCyc pathway enrichment analysis...")
    _validate_ora_parameters(pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs, top_n)
    if observed_universe is not None:
        if isinstance(observed_universe, (str, bytes)):
            raise TypeError("observed_universe 必须是化合物 ID 列表")
        observed_universe = [identifier for value in observed_universe for identifier in biocyc_ids(value)]
    if annotation_candidates_dir is not None:
        input_file, df = _prepare_dual_input(
            "biocyc", "biocyc_id", input_dir, annotation_candidates_dir, output_dir, pvalue_cutoff)
        compound_ids, observed_universe = database_compound_sets(
            df, "biocyc_id", output_dir, observed_universe)
        source_note = "完整观测背景与无歧义 BioCyc 候选映射"
    else:
        input_file = _find_input_table(input_dir)
        if input_file is None:
            raise FileNotFoundError("input_dir 内未找到差异特征表")
        df = normalize_annotations(read_table(input_file), require_id=False)
        if df is None or df.empty:
            raise ValueError(f"输入表为空: {input_file}")

        compound_ids, source_note = _resolve_biocyc_ids(df)

    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_biocyc_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_biocyc_summary.txt")

    mapping_tsv = _resolve_db_mapping_tsv("biocyc", biocyc_pathway_tsv)
    if not compound_ids and annotation_candidates_dir is None:
        raise ValueError(f"无可用 BioCyc compound ID（{source_note}）；请连接含有效数据库 ID 的鉴定结果")
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 biocyc_pathway.tsv 映射资源；请提供正式映射文件")
    term2name_file = _resolve_names_tsv("biocyc")
    universe_audit = _run_ora_enricher(
        compound_ids, mapping_tsv, term2name_file, result_out,
        pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
        id_column="biocyc_id", evidence_frame=df if annotation_candidates_dir is not None else None,
        observed_universe=observed_universe, require_mapped_query=annotation_candidates_dir is None,
    )
    _write_db_summary(
        "biocyc", summary_out, input_file, source_note,
        f"pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}; "
        + _ora_audit_text(universe_audit),
        result_out, top_n, pvalue_cutoff, universe_audit.get("empty_reason"),
    )
    print(f"  [pathway_analysis] BioCyc 结果已写入: {result_out}")
    print(f"  [pathway_analysis] BioCyc 摘要已写入: {summary_out}")
