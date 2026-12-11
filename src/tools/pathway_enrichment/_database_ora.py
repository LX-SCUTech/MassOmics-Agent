# step14 通路分析：KEGG / HMDB / Reactome / BioCyc 四库通路富集
# （pathway_analysis_kegg 保持现状；HMDB/Reactome/BioCyc 为 2026-08-26 新增，仅依据各库官方文档/论文，
#  官方事实清单见 temporary_script/pathway_research/<db>_official_facts.md）
import os
import re
import subprocess
import tempfile

import pandas as pd

from src.annotation_contracts import normalize_annotations
from src.result_tables import resolve_result_table
from src.table_contracts import read_table
from src.tools._shared import _get_rscript, _r_libpaths_prefix

# KEGG REST API 域名：默认 HTTPS，失败回退 HTTP（国内网络常见 SSL 超时）
_KEGG_REST_BASE = "rest.kegg.jp"

# pathway_analysis_kegg_result.csv 的标准列（enricher 输出 / 空表共用）
_RESULT_COLUMNS = [
    "ID", "Description", "GeneRatio", "BgRatio",
    "pvalue", "p.adjust", "qvalue", "geneID", "Count",
]

# 输入表候选文件名
_INPUT_FILE_CANDIDATES = [
    "differential_feature_table_library_match_clean&add.csv",
    "differential_feature_table.csv",
    "differential_feature_table_library_match.csv",
    "kegg_annotation.csv",
    "kegg_compound_annotation.csv",
]

# KEGG compound ID 候选列名
_KEGG_COLUMN_CANDIDATES = [
    "kegg_id", "kegg", "keggid", "cpd_id", "cpd",
    "compound_id", "kegg_compound_id",
]

# 合法 KEGG compound ID 形如 C00031
_CPD_ID_RE = re.compile(r"^C\d+$")


def _kegg_rest(path: str, timeout: float = 10.0) -> str | None:
    """请求 KEGG REST API（HTTPS→HTTP 回退，透传代理环境变量）。"""
    import ssl
    import urllib.error
    import urllib.request

    proxies = {}
    http_proxy = os.environ.get("http_proxy") or os.environ.get("HTTP_PROXY")
    https_proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY")
    if http_proxy:
        proxies["http"] = http_proxy
    if https_proxy:
        proxies["https"] = https_proxy
    if "http" in proxies:
        proxies["https"] = proxies["http"]

    handler = urllib.request.ProxyHandler(proxies) if proxies else None
    for scheme in ("https", "http"):
        url = f"{scheme}://{_KEGG_REST_BASE}/{path}"
        try:
            if handler:
                opener = urllib.request.build_opener(handler)
                with opener.open(url, timeout=timeout) as resp:
                    return resp.read().decode("utf-8").strip()
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=timeout,
                                         context=ssl._create_unverified_context()) as resp:
                return resp.read().decode("utf-8").strip()
        except Exception:
            continue
    return None


def _find_input_table(input_dir: str) -> str | None:
    """Resolve a controlled annotation/differential filename or explicit table."""
    try:
        return resolve_result_table(input_dir, role="annotation")
    except FileNotFoundError:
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


def _mass_to_kegg_ids(mass: float, ppm: float, timeout: float = 5.0):
    """按精确质量（±ppm）查 KEGG compound。返回 (id列表, 网络是否可达)。"""
    text = _kegg_rest(f"find/compound/{mass}/exact_mass", timeout=timeout)
    if text is None:
        return [], False  # 网络不可达
    results = []
    for line in text.split("\n"):
        parts = line.strip().split("\t")
        if len(parts) >= 1 and _CPD_ID_RE.match(parts[0]):
            results.append(parts[0])
    return results, True


def _detect_precursor_mz_column(df: pd.DataFrame) -> str | None:
    """Locate measured query-ion m/z, never reference-library or molecular-formula mass."""
    columns = {str(column).strip().casefold(): column for column in df.columns}
    for alias in ("mz", "m/z", "precursor_mz", "query_precursor_mz", "ionmass"):
        if alias in columns:
            return columns[alias]
    return None


def _collect_kegg_ids(df: pd.DataFrame, mass_ppm: float):
    """收集 KEGG compound ID 列表。返回 (id列表, 是否用质量映射, 说明文本)。"""
    col = _detect_kegg_column(df)
    if col is not None:
        ids = _extract_kegg_ids(df, col)
        if ids:
            return ids, False, f"KEGG ID 列: {col}"

    if _detect_precursor_mz_column(df) is not None:
        raise ValueError("KEGG 质量映射缺少固定本地资源、已确认离子模式和物种；请提供真实 kegg_id 注释")
    return [], False, "无 KEGG compound ID 列且无可用 m/z"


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


# 常见 KEGG 通路名称（map ID -> 名称）：网络不可用时的离线兜底，仅覆盖常见代谢通路
_LOCAL_PATHWAY_NAMES = {
    "map00010": "Glycolysis / Gluconeogenesis",
    "map00020": "Citrate cycle (TCA cycle)",
    "map00030": "Pentose phosphate pathway",
    "map00040": "Pentose and glucuronate interconversions",
    "map00051": "Fructose and mannose metabolism",
    "map00052": "Galactose metabolism",
    "map00053": "Ascorbate and aldarate metabolism",
    "map00061": "Fatty acid biosynthesis",
    "map00062": "Fatty acid elongation",
    "map00071": "Fatty acid degradation",
    "map00100": "Steroid biosynthesis",
    "map00120": "Primary bile acid biosynthesis",
    "map00130": "Ubiquinone and other terpenoid-quinone biosynthesis",
    "map00190": "Oxidative phosphorylation",
    "map00220": "Arginine biosynthesis",
    "map00230": "Purine metabolism",
    "map00240": "Pyrimidine metabolism",
    "map00250": "Alanine, aspartate and glutamate metabolism",
    "map00260": "Glycine, serine and threonine metabolism",
    "map00270": "Cysteine and methionine metabolism",
    "map00280": "Valine, leucine and isoleucine degradation",
    "map00290": "Valine, leucine and isoleucine biosynthesis",
    "map00300": "Lysine biosynthesis",
    "map00310": "Lysine degradation",
    "map00330": "Arginine and proline metabolism",
    "map00340": "Histidine metabolism",
    "map00350": "Tyrosine metabolism",
    "map00360": "Phenylalanine metabolism",
    "map00380": "Tryptophan metabolism",
    "map00400": "Phenylalanine, tyrosine and tryptophan biosynthesis",
    "map00410": "beta-Alanine metabolism",
    "map00430": "Taurine and hypotaurine metabolism",
    "map00450": "Selenocompound metabolism",
    "map00460": "Cyanoamino acid metabolism",
    "map00480": "Glutathione metabolism",
    "map00500": "Starch and sucrose metabolism",
    "map00520": "Amino sugar and nucleotide sugar metabolism",
    "map00540": "Lipopolysaccharide biosynthesis",
    "map00562": "Inositol phosphate metabolism",
    "map00564": "Glycerophospholipid metabolism",
    "map00590": "Arachidonic acid metabolism",
    "map00591": "Linoleic acid metabolism",
    "map00592": "alpha-Linolenic acid metabolism",
    "map00600": "Sphingolipid metabolism",
    "map00620": "Pyruvate metabolism",
    "map00630": "Glyoxylate and dicarboxylate metabolism",
    "map00640": "Propanoate metabolism",
    "map00650": "Butanoate metabolism",
    "map00660": "C5-Branched dibasic acid metabolism",
    "map00670": "One carbon pool by folate",
    "map00680": "Methane metabolism",
    "map00710": "Carbon fixation in photosynthetic organisms",
    "map00720": "Carbon fixation pathways in prokaryotes",
    "map00730": "Thiamine metabolism",
    "map00740": "Riboflavin metabolism",
    "map00750": "Vitamin B6 metabolism",
    "map00760": "Nicotinate and nicotinamide metabolism",
    "map00770": "Pantothenate and CoA biosynthesis",
    "map00780": "Biotin metabolism",
    "map00785": "Lipoic acid metabolism",
    "map00790": "Folate biosynthesis",
    "map00830": "Retinol metabolism",
    "map00900": "Terpenoid backbone biosynthesis",
    "map00910": "Nitrogen metabolism",
    "map00920": "Sulfur metabolism",
    "map00930": "Caprolactam degradation",
    "map00940": "Phenylpropanoid biosynthesis",
    "map00941": "Flavonoid biosynthesis",
    "map00950": "Isoquinoline alkaloid biosynthesis",
    "map00960": "Tropane, piperidine and pyridine alkaloid biosynthesis",
    "map00970": "Aminoacyl-tRNA biosynthesis",
    "map00980": "Metabolism of xenobiotics by cytochrome P450",
    "map00982": "Drug metabolism - cytochrome P450",
    "map01040": "Biosynthesis of unsaturated fatty acids",
    "map01062": "Biosynthesis of terpenoids and steroids",
    "map01100": "Metabolic pathways",
    "map01110": "Biosynthesis of secondary metabolites",
    "map01120": "Microbial metabolism in diverse environments",
    "map01200": "Carbon metabolism",
    "map01210": "2-Oxocarboxylic acid metabolism",
    "map01212": "Fatty acid metabolism",
    "map01230": "Biosynthesis of amino acids",
    "map01240": "Biosynthesis of cofactors",
    "map01250": "Biosynthesis of nucleotide sugars",
    "map04922": "Glucagon signaling pathway",
    "map04930": "Type II diabetes mellitus",
    "map04931": "Insulin resistance",
    "map04940": "Type I diabetes mellitus",
    "map04970": "Salivary secretion",
    "map04976": "Bile secretion",
    "map04977": "Vitamin digestion and absorption",
    "map04978": "Mineral absorption",
    "map05230": "Central carbon metabolism in cancer",
}


def _get_pathway_names() -> dict | None:
    """获取 KEGG pathway 名称（mapID -> 名称）。

    优先用 KEGG REST API 在线拉取（覆盖更全），失败时回退本地常见通路表。
    """
    names = dict(_LOCAL_PATHWAY_NAMES)
    text = _kegg_rest("list/pathway/map", timeout=8)
    if text:
        for line in text.split("\n"):
            parts = line.split("\t")
            if len(parts) >= 2:
                pid = parts[0].strip()
                if pid.startswith("path:"):
                    pid = pid[5:]
                if pid.startswith("map"):
                    names[pid] = parts[1].strip()
    return names or None


def _prepare_ora_sets(compound_ids: list[str], mapping_tsv: str,
                      observed_universe: list[str] | None) -> tuple[list[str], list[str], dict[str, int | str]]:
    """Resolve the query and test background against compounds in TERM2GENE."""
    mapped_ids: set[str] = set()
    with open(mapping_tsv, encoding="utf-8") as handle:
        for line in handle:
            parts = line.rstrip("\r\n").split("\t")
            if len(parts) < 2:
                continue
            compound = parts[0].strip()
            if compound.startswith("cpd:"):
                compound = compound[4:]
            if compound:
                mapped_ids.add(compound)
    if not mapped_ids:
        raise ValueError(f"通路映射文件没有可用化合物: {mapping_tsv}")

    query_ids = list(dict.fromkeys(
        str(value).strip().removeprefix("cpd:")
        for value in compound_ids if str(value).strip()
    ))
    if observed_universe is None:
        requested_background = mapped_ids
        mode = "term2gene"
    else:
        if isinstance(observed_universe, (str, bytes)):
            raise TypeError("observed_universe 必须是化合物 ID 列表，不能是单个字符串")
        requested_background = {
            str(value).strip().removeprefix("cpd:")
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
    return query_in_background, background_ids, audit


def _write_id_file(values: list[str]) -> str:
    fd, path = tempfile.mkstemp(suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write("\n".join(values) + "\n")
    return path


def _ora_audit_text(audit: dict[str, int | str]) -> str:
    return ", ".join(f"{key}={value}" for key, value in audit.items())


def _write_empty_outcome(result_out: str, summary_out: str, input_file: str,
                         source_note: str, reason: str) -> None:
    """映射缺失/无匹配时输出列结构完整的空富集表 + 摘要说明。"""
    empty = pd.DataFrame(columns=_RESULT_COLUMNS)
    empty.to_csv(result_out, index=False)
    lines = [
        "# pathway_analysis_kegg 摘要",
        f"# 输入: {os.path.basename(input_file)}",
        "# 状态: 富集表为空",
        f"# 原因: {reason}",
    ]
    if source_note:
        lines.insert(3, f"# 来源: {source_note}")
    with open(summary_out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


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
    """
    KEGG 通路富集分析（ORA，化合物→通路层级）。

    输入：input_dir 内差异特征表（differential_feature_table*.csv 或 KEGG 注释输出），
    要求含 KEGG compound ID 列（kegg_id / cpd_id / compound_id 等）。
    若表中无 KEGG ID 但含 m/z 列，则按质量（±mass_ppm ppm）经 KEGG REST API
    映射到 KEGG compound 后做通路富集（best-effort；网络失败或无法映射时降级
    为输出列结构完整的空富集表）。

    化合物→通路映射优先级：
      1) compound_pathway_tsv 参数指定的文件
      2) database_file/compound_pathway.tsv（默认）
      3) 均缺失时降级：记录映射缺失并输出空富集表

    输出（写入 output_dir）：
      pathway_analysis_kegg_result.csv  通路富集结果表（ID、Description、pvalue、
        p.adjust、qvalue、Count 等，clusterProfiler enricher 输出列）
      pathway_analysis_kegg_summary.txt 显著通路 top N 摘要

    依赖 R 包：clusterProfiler（MOA 基线已装，无需新装）。

    双输入模式以完整 03 背景和全部 04 候选为证据，严格完整 InChIKey27。
    local_compound_key_tsv（无表头 HMDB/InChIKey/SMILES）和
    local_kegg_cross_tsv（无表头 KEGG/HMDB）必须一起显式提供；仅补齐唯一映射，
    已有标识冲突报错。双输入全程离线，名称来自映射同目录 pathway_names.tsv。
    """
    print("\nPerforming KEGG pathway enrichment analysis...")

    if annotation_candidates_dir is None and (local_compound_key_tsv is not None or local_kegg_cross_tsv is not None):
        raise ValueError("explicit local structure mapping requires annotation_candidates_dir")

    # 1. 定位输入表
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

        prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                              pvalue_cutoff=pvalue_cutoff, background_scope="mapped_compound",
                              local_compound_key_tsv=local_compound_key_tsv,
                              local_kegg_cross_tsv=local_kegg_cross_tsv)
        input_file = os.path.join(output_dir, "pathway_statistics_background.csv")
    else:
        input_file = _find_input_table(input_dir)
    if input_file is None:
        raise FileNotFoundError(
            "input_dir 内未找到差异特征表（候选: " + ", ".join(_INPUT_FILE_CANDIDATES) + "）"
        )

    df = normalize_annotations(read_table(input_file), require_id=False)
    if df is None or df.empty:
        raise ValueError(f"输入表为空: {input_file}")

    # 2. 格式校验：既无 KEGG ID 列也无 m/z 列，无法派生化合物，判为格式不符
    if _detect_kegg_column(df) is None and _detect_precursor_mz_column(df) is None:
        raise ValueError(
            f"输入表缺少 KEGG compound ID 列（候选: {', '.join(_KEGG_COLUMN_CANDIDATES)}）"
            f"且无 m/z 列: {input_file}"
        )

    # 3. 提取 KEGG compound ID（无 ID 列时按质量映射）
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import database_compound_sets

        source_note = "offline exact complete InChIKey27 candidates; detected/mapped background"
        compound_ids, observed_universe = database_compound_sets(
            df, "kegg_id", output_dir, observed_universe)
    else:
        compound_ids, _used_mass, source_note = _collect_kegg_ids(df, mass_ppm)

    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_kegg_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_kegg_summary.txt")

    # 4. 解析化合物-通路映射
    mapping_tsv = _resolve_compound_pathway_tsv(compound_pathway_tsv)

    # 5. 缺少化合物身份或正式映射时在统计前失败
    if not compound_ids and annotation_candidates_dir is None:
        raise ValueError(f"无可用 KEGG compound ID（{source_note}）；请连接含有效 KEGG ID 的鉴定结果")
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 compound_pathway.tsv 映射资源；请提供正式本地映射文件")

    try:
        query_ids, background_ids, universe_audit = _prepare_ora_sets(
            compound_ids, mapping_tsv, observed_universe
        )
    except ValueError as exc:
        if annotation_candidates_dir is not None:
            import json
            from pathlib import Path
            from src.tools.shared.pathway_resources import mapping_audit

            audit_path = Path(output_dir) / "pathway_input_audit.json"
            audit = json.loads(audit_path.read_text())
            audit.update(mapping_status="no_pathway_mapping", mapping_error=str(exc),
                         observed_universe=[], query_compounds=[], n_mapped_compounds=0,
                         n_query_compounds=0, n_mapped_features=0, n_unmapped_features=len(df),
                         pathway_resource=mapping_audit(mapping_tsv), offline=True)
            audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2))
        raise
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import audit_database_pathways
        audit_database_pathways(df, "kegg_id", output_dir, mapping_tsv,
                                background_ids, min_gs, max_gs)
        import json
        from pathlib import Path
        from src.tools.shared.pathway_resources import mapping_audit

        audit_path = Path(output_dir) / "pathway_input_audit.json"
        audit = json.loads(audit_path.read_text())
        audit.update(observed_universe=background_ids, query_compounds=query_ids,
                     n_mapped_compounds=len(background_ids), n_query_compounds=len(query_ids),
                     mapping_status="mapped" if query_ids else "no_query_hits",
                     pathway_resource=mapping_audit(mapping_tsv), offline=True)
        audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2))
    if not query_ids:
        _write_empty_outcome(
            result_out, summary_out, input_file, source_note,
            "没有输入化合物落在统计背景中（" + _ora_audit_text(universe_audit) + ")",
        )
        return None

    # 6. best-effort 获取通路名称（失败则 Description=通路 ID）
    term2name_file = ""
    if annotation_candidates_dir is not None:
        names_path = os.path.join(os.path.dirname(os.path.abspath(mapping_tsv)), "pathway_names.tsv")
        names = {}
        if os.path.isfile(names_path):
            with open(names_path, encoding="utf-8") as handle:
                for line in handle:
                    fields = line.rstrip("\r\n").split("\t")
                    if len(fields) >= 2:
                        names[fields[0].removeprefix("path:")] = fields[1]
    else:
        names = _get_pathway_names()
    if names:
        fd, term2name_file = tempfile.mkstemp(suffix=".tsv")
        with os.fdopen(fd, "w") as fh:
            for pid, name in names.items():
                fh.write(f"{pid}\t{name}\n")

    # 7. 写 query 与 universe 列表到临时文件，供 R 读取
    compound_file = _write_id_file(query_ids)
    universe_file = _write_id_file(background_ids)

    mapping_tsv_r = mapping_tsv.replace(os.sep, "/")
    compound_file_r = compound_file.replace(os.sep, "/")
    universe_file_r = universe_file.replace(os.sep, "/")
    term2name_file_r = term2name_file.replace(os.sep, "/")
    result_out_r = result_out.replace(os.sep, "/")

    r_script = f"""
{_r_libpaths_prefix()}

library(clusterProfiler)

compound_file <- "{compound_file_r}"
universe_file <- "{universe_file_r}"
result_out <- "{result_out_r}"
mapping_tsv <- "{mapping_tsv_r}"
term2name_file <- "{term2name_file_r}"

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
    write_empty(result_out, "no_compound")
    quit("no", status = 0)
}}

cpd2path <- read.table(mapping_tsv, sep = "\\t", header = FALSE,
                       stringsAsFactors = FALSE, fill = TRUE,
                       quote = "", comment.char = "")
cpd2path <- cpd2path[, 1:2]
colnames(cpd2path) <- c("compound", "pathway")
term2gene <- data.frame(
    pathway = sub("^path:", "", cpd2path$pathway),
    compound = sub("^cpd:", "", cpd2path$compound)
)
term2gene <- unique(term2gene)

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
if (file.exists(term2name_file)) {{
    nm <- read.table(term2name_file, sep = "\\t", header = FALSE,
                     stringsAsFactors = FALSE, quote = "")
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

if (nrow(as.data.frame(res)) == 0) {{
    write_empty(result_out, "no_significant")
    quit("no", status = 0)
}}

enrich_df <- as.data.frame(res)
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

    # 清理临时文件
    if term2name_file:
        try:
            os.unlink(term2name_file)
        except OSError:
            pass
    try:
        os.unlink(compound_file)
    except OSError:
        pass
    try:
        os.unlink(universe_file)
    except OSError:
        pass
    if proc.returncode != 0:
        raise RuntimeError(f"R 脚本执行失败:\n{proc.stdout}\n{proc.stderr}")

    # 8. 读回结果，写 summary txt
    summary_lines = [
        "# pathway_analysis_kegg 摘要",
        f"# 输入: {os.path.basename(input_file)}",
        f"# 来源: {source_note}",
        f"# 参数: pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}",
        f"# 统计背景: {_ora_audit_text(universe_audit)}",
    ]
    result_df = pd.read_csv(result_out)
    if result_df.empty:
        summary_lines.append("无显著通路（或富集结果为空）")
    else:
        if "p.adjust" in result_df.columns:
            sig = result_df[result_df["p.adjust"] <= pvalue_cutoff]
        else:
            sig = result_df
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

    print(f"  [pathway_analysis] 结果已写入: {result_out}")
    print(f"  [pathway_analysis] 摘要已写入: {summary_out}")


# ===========================================================================
# HMDB / Reactome / BioCyc 通路分析（2026-08-26 新增，仅依据各库官方文档/论文）
# ---------------------------------------------------------------------------
# 设计契约：temporary_script/pathway_research/step14_design.md（v0.2）
# 官方事实：temporary_script/pathway_research/{hmdb,reactome,biocyc}_official_facts.md
# 离线映射：database_file/{hmdb,reactome}_pathway.tsv 等（官方数据构建，
#           temporary_script/pathway_research/build_offline_mappings.py + mapping_build_manifest.md）
# 说明：
#   - HMDB：官方定位是代谢物条目数据库，无官方在线富集服务（facts §0）；官方通路体系为 PathBank
#     （HMDB 5.0 官方论文 NAR 2022 50:D622，gkab1062，PathBank 为其引用来源）；本实现离线
#     优先：官方 PathBank 人类子集 -> 化合物→通路映射 -> ORA。
#   - Reactome：官方 Analysis Service 为在线 ORA 主路径（超几何 + B-H FDR，官方论文
#     NAR 2022 50:D687，gkab1028；ChEBI 官方支持，facts §2d）；2026-08-26 实测生产端点 404
#     （facts §3）→ 自动回退官方离线数据 ChEBI2Reactome_All_Levels（release 98，
#     官方下载中心 reactome.org/download-data 链接）本地 ORA。
#   - BioCyc：官方富集能力为 Pathway Tools 本地软件功能（facts §0）；本机 biocyc.org 不可达，
#     映射文件缺失时明确失败；支持参数指定映射文件。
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

# BioCyc：官方 MetaCyc 化合物 ID 格式 CPD-XXXXX（facts §2a 论文实例 CPD-15776）
_BIOCYC_COLUMN_CANDIDATES = [
    "biocyc_id", "biocyc_compound_id", "metacyc_id", "meta_compound_id", "biocyc",
]
_BIOCYC_ID_RE = re.compile(r"^CPD-\d+$")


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


def _write_empty_outcome_db(db: str, result_out: str, summary_out: str,
                            input_file: str, source_note: str, reason: str) -> None:
    """db 版空富集表输出（KEGG 原 _write_empty_outcome 保留不动）。"""
    empty = pd.DataFrame(columns=_RESULT_COLUMNS)
    empty.to_csv(result_out, index=False)
    lines = [
        f"# pathway_analysis_{db} 摘要",
        f"# 输入: {os.path.basename(input_file)}",
        "# 状态: 富集表为空",
        f"# 原因: {reason}",
    ]
    if source_note:
        lines.insert(3, f"# 来源: {source_note}")
    with open(summary_out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def _run_ora_enricher(compound_ids: list[str], mapping_tsv: str,
                      term2name_file: str | None, result_out: str,
                      pvalue_cutoff: float, padj_method: str, qvalue_cutoff: float,
                      min_gs: int, max_gs: int,
                      observed_universe: list[str] | None = None) -> dict[str, int | str]:
    """clusterProfiler::enricher ORA 引擎（与 KEGG 主路径同构，供 HMDB/Reactome 离线/BioCyc 使用）。

    R 失败或无显著结果时按 KEGG 的 EMPTY_REASON 协议写出空表；R 进程非零退出抛 RuntimeError。

    输出契约：成功结果恒为 _RESULT_COLUMNS 九列且按该顺序写出（值保持不变）；
    clusterProfiler as.data.frame(res) 额外的后端特有列（RichFactor/FoldEnrichment/zScore）在
    R 侧即被丢弃，不进入 result CSV；契约列缺失时补 NA 以保持列结构。
    """
    query_ids, background_ids, audit = _prepare_ora_sets(
        compound_ids, mapping_tsv, observed_universe
    )
    compound_file = _write_id_file(query_ids)
    universe_file = _write_id_file(background_ids)
    try:
        mapping_tsv_r = mapping_tsv.replace(os.sep, "/")
        compound_file_r = compound_file.replace(os.sep, "/")
        universe_file_r = universe_file.replace(os.sep, "/")
        term2name_file_r = (term2name_file or "").replace(os.sep, "/")
        result_out_r = result_out.replace(os.sep, "/")
        r_script = f"""
{_r_libpaths_prefix()}

library(clusterProfiler)

compound_file <- "{compound_file_r}"
universe_file <- "{universe_file_r}"
result_out <- "{result_out_r}"
mapping_tsv <- "{mapping_tsv_r}"
term2name_file <- "{term2name_file_r}"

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
    write_empty(result_out, "no_compound")
    quit("no", status = 0)
}}

cpd2path <- read.table(mapping_tsv, sep = "\\t", header = FALSE,
                       stringsAsFactors = FALSE, fill = TRUE,
                       quote = "", comment.char = "")
cpd2path <- cpd2path[, 1:2]
colnames(cpd2path) <- c("compound", "pathway")
term2gene <- data.frame(
    pathway = sub("^path:", "", cpd2path$pathway),
    compound = sub("^cpd:", "", cpd2path$compound)
)
term2gene <- unique(term2gene)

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
                     stringsAsFactors = FALSE, quote = "")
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

if (nrow(as.data.frame(res)) == 0) {{
    write_empty(result_out, "no_significant")
    quit("no", status = 0)
}}

# 统一输出契约：仅保留 res_cols 九列且按该顺序写出；
# 后端特有列（如 clusterProfiler 的 RichFactor/FoldEnrichment/zScore）一律丢弃
enrich_df <- as.data.frame(res)
missing_cols <- setdiff(res_cols, colnames(enrich_df))
if (length(missing_cols) > 0) {{
    for (mc in missing_cols) enrich_df[[mc]] <- NA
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
    finally:
        try:
            os.unlink(compound_file)
        except OSError:
            pass
        try:
            os.unlink(universe_file)
        except OSError:
            pass
    return audit


def _write_db_summary(db: str, summary_out: str, input_file: str, source_note: str,
                      params_line: str, result_out: str, top_n: int,
                      pvalue_cutoff: float) -> None:
    """按 KEGG 摘要格式写 <db> 摘要（显著 = p.adjust <= pvalue_cutoff）。"""
    summary_lines = [
        f"# pathway_analysis_{db} 摘要",
        f"# 输入: {os.path.basename(input_file)}",
        f"# 来源: {source_note}",
        f"# 参数: {params_line}",
    ]
    result_df = pd.read_csv(result_out)
    if result_df.empty:
        summary_lines.append("无显著通路（或富集结果为空）")
    else:
        if "p.adjust" in result_df.columns:
            sig = result_df[result_df["p.adjust"].notna()]
            sig = sig[sig["p.adjust"] <= pvalue_cutoff]
            sig = sig.sort_values("p.adjust", na_position="last")
        else:
            sig = result_df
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

_HMDB_KEY_CACHE: dict | None = None
_HMDB_KEGG_CACHE: dict | None = None


def _load_hmdb_compound_key() -> dict:
    """SMILES -> HMDB ID（官方 PathBank hmdb_compound_key.tsv，惰性加载）。"""
    global _HMDB_KEY_CACHE
    if _HMDB_KEY_CACHE is None:
        d: dict = {}
        p = os.path.join(_DB_FILE_DIR, "hmdb_compound_key.tsv")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) >= 3 and parts[2]:
                        d.setdefault(parts[2], parts[0])  # SMILES -> HMDB
        _HMDB_KEY_CACHE = d
    return _HMDB_KEY_CACHE


def _load_hmdb_kegg_cross() -> dict:
    """KEGG compound ID -> HMDB ID（官方 PathBank 数据中的官方对应，惰性加载）。"""
    global _HMDB_KEGG_CACHE
    if _HMDB_KEGG_CACHE is None:
        d: dict = {}
        p = os.path.join(_DB_FILE_DIR, "hmdb_kegg_cross.tsv")
        if os.path.isfile(p):
            with open(p, encoding="utf-8") as fh:
                for line in fh:
                    parts = line.rstrip("\n").split("\t")
                    if len(parts) == 2:
                        d[parts[0].removeprefix("cpd:")] = parts[1].removeprefix("cpd:")
        _HMDB_KEGG_CACHE = d
    return _HMDB_KEGG_CACHE


def _resolve_hmdb_ids(df: pd.DataFrame) -> tuple[list[str], str]:
    """HMDB 化合物 ID 解析（离线优先，官方 PathBank 数据）：
    1) hmdb_id 列直取；2) SMILES 精确匹配官方 hmdb_compound_key.tsv；
    3) kegg_id 经官方 KEGG↔HMDB 对应 hmdb_kegg_cross.tsv。"""
    df = normalize_annotations(df, require_id=False)
    col = _detect_id_column(df, _HMDB_COLUMN_CANDIDATES)
    if col is not None:
        ids = _extract_ids(df, col, _HMDB_ID_RE, ("HMDB:", "hmdb:"))
        if ids:
            return ids, f"HMDB ID 列: {col}"

    hmdb_by_smiles = _load_hmdb_compound_key()
    if "smiles" in df.columns and hmdb_by_smiles:
        ids, seen = [], set()
        for raw in df["smiles"].astype(object).tolist():
            if raw is None or pd.isna(raw):
                continue
            s = str(raw).strip()
            if not s or s.lower() in ("na", "nan", "none"):
                continue
            h = hmdb_by_smiles.get(s)
            if h and h not in seen:
                seen.add(h)
                ids.append(h)
        if ids:
            return ids, "SMILES 精确匹配官方 PathBank hmdb_compound_key.tsv"

    kegg_col = _detect_kegg_column(df)
    if kegg_col is not None:
        kegg_ids = _extract_kegg_ids(df, kegg_col)
        cross = _load_hmdb_kegg_cross()
        ids, seen = [], set()
        for k in kegg_ids:
            h = cross.get(k)
            if h and h not in seen:
                seen.add(h)
                ids.append(h)
        if ids:
            return ids, f"KEGG ID 列 {kegg_col} 经官方 hmdb_kegg_cross.tsv 映射"

    return [], f"无 HMDB ID 列（候选: {', '.join(_HMDB_COLUMN_CANDIDATES)}）"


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
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

        prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                              pvalue_cutoff=pvalue_cutoff, background_scope="mapped_compound")
        input_file = os.path.join(output_dir, "pathway_statistics_background.csv")
    else:
        input_file = _find_input_table(input_dir)
    if input_file is None:
        raise FileNotFoundError("input_dir 内未找到差异特征表")
    df = normalize_annotations(read_table(input_file), require_id=False)
    if df is None or df.empty:
        raise ValueError(f"输入表为空: {input_file}")

    if (_detect_id_column(df, _HMDB_COLUMN_CANDIDATES) is None
            and "smiles" not in df.columns and _detect_kegg_column(df) is None):
        raise ValueError(
            f"输入表缺少 HMDB compound ID 列（候选: {', '.join(_HMDB_COLUMN_CANDIDATES)}）"
            f"且无 smiles / kegg_id 可映射列: {input_file}"
        )

    compound_ids, source_note = _resolve_hmdb_ids(df)
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import database_compound_sets

        compound_ids, observed_universe = database_compound_sets(
            df, "hmdb_id", output_dir, observed_universe)
    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_hmdb_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_hmdb_summary.txt")

    mapping_tsv = _resolve_db_mapping_tsv("hmdb", hmdb_pathway_tsv)
    if not compound_ids and annotation_candidates_dir is None:
        raise ValueError(f"无可用 HMDB compound ID（{source_note}）；请连接含有效数据库 ID 的鉴定结果")
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 hmdb_pathway.tsv 映射资源；请提供正式映射文件")
    term2name_file = _resolve_names_tsv("hmdb")
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import audit_database_pathways
        audit_database_pathways(df, "hmdb_id", output_dir, mapping_tsv,
                                observed_universe, min_gs, max_gs)
    universe_audit = _run_ora_enricher(
        compound_ids, mapping_tsv, term2name_file, result_out,
        pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
        observed_universe=observed_universe,
    )
    _write_db_summary(
        "hmdb", summary_out, input_file, source_note,
        f"pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}; "
        + _ora_audit_text(universe_audit),
        result_out, top_n, pvalue_cutoff,
    )
    print(f"  [pathway_analysis] HMDB 结果已写入: {result_out}")
    print(f"  [pathway_analysis] HMDB 摘要已写入: {summary_out}")


# ---------- Reactome：官方 Analysis Service 主路径 + 官方离线数据回退 ----------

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
    注意：官方端点 2026-08-26 实测 404（facts §3，主站 API 上下文疑似迁移），
    失败由调用方回退官方离线数据。
    """
    import json as _json
    import ssl as _ssl
    import urllib.parse
    import urllib.request

    body = "#Compounds\n" + "\n".join(f"CHEBI:{c}" for c in chebi_ids)
    url = ("https://reactome.org/AnalysisService/identifiers/?"
           f"species={urllib.parse.quote(species)}&resource=TOTAL&includeDisease=true")
    req = urllib.request.Request(url, data=body.encode("utf-8"),
                                 headers={"Content-Type": "text/plain"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout,
                                    context=_ssl._create_unverified_context()) as resp:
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
    pathways = data.get("pathways") or []
    rows = []
    for p in pathways:
        ent = p.get("entities") or {}
        found = ent.get("found")
        total = ent.get("total")
        rows.append({
            "ID": p.get("stId"),
            "Description": p.get("name"),
            "GeneRatio": f"{found}/{total}" if found is not None and total else "",
            "BgRatio": "",
            "pvalue": ent.get("pValue"),
            "p.adjust": ent.get("fdr"),
            "qvalue": ent.get("fdr"),
            "geneID": "",
            "Count": found if found is not None else "",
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
    """Reactome 通路富集分析（官方 Analysis Service 主路径 + 官方离线数据回退）。

    官方依据：Reactome 官方 Analysis Service 为在线 ORA 服务（超几何检验 + B-H FDR，
    Gillespie et al. NAR 2022, gkab1028；ChEBI 为官方支持标识符，facts §2d）。
    主路径：POST https://reactome.org/AnalysisService/identifiers/（species/resource=TOTAL）；
    2026-08-26 实测生产端点 404（facts §3）→ 自动回退离线 ORA：
      映射 = database_file/reactome_pathway.tsv（官方 ChEBI2Reactome_All_Levels
      release 98，Homo sapiens 子集，reactome.org/download-data 官方链接）。
    输入：差异特征表需含 ChEBI ID 列（chebi / chebi_id / chebi_compound_id / chebiid，
    接受 CHEBI: 前缀或裸数字）。
    输出：pathway_analysis_reactome_result.csv + pathway_analysis_reactome_summary.txt
      （在线主路径时另存 pathway_analysis_reactome_raw.json 官方原始响应）。
    """
    import json as _json

    print("\nPerforming Reactome pathway enrichment analysis...")
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

        prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                              pvalue_cutoff=pvalue_cutoff, background_scope="mapped_compound")
        input_file = os.path.join(output_dir, "pathway_statistics_background.csv")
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
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import database_compound_sets

        chebi_ids, observed_universe = database_compound_sets(
            df, "chebi_id", output_dir, observed_universe)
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
        if resp is not None and resp.get("pathways") is not None:
            with open(os.path.join(output_dir, "pathway_analysis_reactome_raw.json"),
                      "w", encoding="utf-8") as fh:
                _json.dump(resp, fh, ensure_ascii=False, indent=1)
            resp_df = _reactome_response_to_df(resp)
            resp_df.to_csv(result_out, index=False)
            src = (f"Reactome 官方 Analysis Service（species={species}, resource=TOTAL; "
                   f"接口 2026-08-26 可达性见 facts §3）")
            _write_db_summary("reactome", summary_out, input_file, src, params_line,
                              result_out, top_n, pvalue_cutoff)
            print(f"  [pathway_analysis] Reactome 结果已写入: {result_out}（官方在线服务）")
            print(f"  [pathway_analysis] Reactome 摘要已写入: {summary_out}")
            print("  [pathway_analysis] Reactome 官方原始响应: pathway_analysis_reactome_raw.json")
            return None

    # 回退：官方离线数据（ChEBI2Reactome release 98）
    mapping_tsv = _resolve_db_mapping_tsv("reactome", reactome_pathway_tsv)
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 reactome_pathway.tsv 映射资源；请提供正式映射文件")
    from src.tools.shared.pathway_resources import validate_reactome_mapping
    resource_audit = validate_reactome_mapping(mapping_tsv, species, _DB_FILE_DIR)
    term2name_file = _resolve_names_tsv("reactome")
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import audit_database_pathways
        audit_database_pathways(df, "chebi_id", output_dir, mapping_tsv,
                                observed_universe, min_gs, max_gs)
    universe_audit = _run_ora_enricher(
        chebi_ids, mapping_tsv, term2name_file, result_out,
        pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
        observed_universe=observed_universe,
    )
    if online_skipped_for_universe:
        offline_note = (source_note + "；为应用 observed_universe 使用官方离线 ORA，"
                        "跳过无法接受自定义背景的在线服务")
    else:
        offline_note = (source_note + "；官方在线服务不可用，回退官方 ChEBI2Reactome release 98 离线 ORA"
                        if use_online else source_note + "；官方离线数据 ORA")
    _write_db_summary("reactome", summary_out, input_file, offline_note, params_line,
                      result_out, top_n, pvalue_cutoff)
    with open(summary_out, "a", encoding="utf-8") as fh:
        import json
        fh.write("# resource: " + json.dumps(resource_audit, ensure_ascii=False) + "\n")
        fh.write(f"# 统计背景: {_ora_audit_text(universe_audit)}\n")
    print(f"  [pathway_analysis] Reactome 结果已写入: {result_out}（离线回退）")
    print(f"  [pathway_analysis] Reactome 摘要已写入: {summary_out}")


# ---------- BioCyc：官方通路数据映射 + ORA（数据缺失时明确失败） ----------

def _resolve_biocyc_ids(df: pd.DataFrame) -> tuple[list[str], str]:
    """MetaCyc 化合物 ID 解析（官方格式 CPD-XXXXX）。"""
    col = _detect_id_column(df, _BIOCYC_COLUMN_CANDIDATES)
    if col is None:
        return [], f"无 BioCyc/MetaCyc ID 列（候选: {', '.join(_BIOCYC_COLUMN_CANDIDATES)}）"
    ids = _extract_ids(df, col, _BIOCYC_ID_RE, ("CPD:", "cpd:"))
    return ids, f"BioCyc ID 列: {col}"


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
    无法从官方下载（mapping_build_manifest.md 如实记录）→ 默认输出空富集表并说明原因；
    映射文件可经 biocyc_pathway_tsv 参数指定（用户自备官方数据文件）。
    输入：差异特征表需含 BioCyc ID 列（biocyc_id / biocyc_compound_id / metacyc_id /
    meta_compound_id / biocyc，官方格式 CPD-XXXXX）。
    输出：pathway_analysis_biocyc_result.csv + pathway_analysis_biocyc_summary.txt。
    """
    print("\nPerforming BioCyc pathway enrichment analysis...")
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

        prepare_pathway_input(input_dir, annotation_candidates_dir, output_dir,
                              pvalue_cutoff=pvalue_cutoff, background_scope="mapped_compound")
        input_file = os.path.join(output_dir, "pathway_statistics_background.csv")
    else:
        input_file = _find_input_table(input_dir)
    if input_file is None:
        raise FileNotFoundError("input_dir 内未找到差异特征表")
    df = normalize_annotations(read_table(input_file), require_id=False)
    if df is None or df.empty:
        raise ValueError(f"输入表为空: {input_file}")

    if _detect_id_column(df, _BIOCYC_COLUMN_CANDIDATES) is None:
        raise ValueError(
            f"输入表缺少 BioCyc/MetaCyc ID 列"
            f"（候选: {', '.join(_BIOCYC_COLUMN_CANDIDATES)}）: {input_file}"
        )

    compound_ids, source_note = _resolve_biocyc_ids(df)
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import database_compound_sets

        compound_ids, observed_universe = database_compound_sets(
            df, "biocyc_id", output_dir, observed_universe)
    os.makedirs(output_dir, exist_ok=True)
    result_out = os.path.join(output_dir, "pathway_analysis_biocyc_result.csv")
    summary_out = os.path.join(output_dir, "pathway_analysis_biocyc_summary.txt")

    mapping_tsv = _resolve_db_mapping_tsv("biocyc", biocyc_pathway_tsv)
    if not compound_ids and annotation_candidates_dir is None:
        raise ValueError(f"无可用 BioCyc compound ID（{source_note}）；请连接含有效数据库 ID 的鉴定结果")
    if mapping_tsv is None:
        raise FileNotFoundError("未找到 biocyc_pathway.tsv 映射资源；请提供正式映射文件")
    term2name_file = _resolve_names_tsv("biocyc")
    if annotation_candidates_dir is not None:
        from src.tools.pathway_enrichment._input_evidence import audit_database_pathways
        audit_database_pathways(df, "biocyc_id", output_dir, mapping_tsv,
                                observed_universe, min_gs, max_gs)
    universe_audit = _run_ora_enricher(
        compound_ids, mapping_tsv, term2name_file, result_out,
        pvalue_cutoff, padj_method, qvalue_cutoff, min_gs, max_gs,
        observed_universe=observed_universe,
    )
    _write_db_summary(
        "biocyc", summary_out, input_file, source_note,
        f"pvalue_cutoff={pvalue_cutoff}, padj_method={padj_method}, top_n={top_n}; "
        + _ora_audit_text(universe_audit),
        result_out, top_n, pvalue_cutoff,
    )
    print(f"  [pathway_analysis] BioCyc 结果已写入: {result_out}")
    print(f"  [pathway_analysis] BioCyc 摘要已写入: {summary_out}")
