"""从 B 结果抽取生物学解释所需的事实：统计、化合物注释、通路富集。

C 只读取 B 已产出的注释；没有注释时只给特征/模式层面的事实与缺口清单，不做任何 m/z 鉴定。
"""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path
from typing import Any

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"

_SKIP_DIRS = {
    "agent_c_output", "edited_plots", "merged_figures", "_abc_handoff", "_handoff_input",
    "__pycache__", ".git", "converted_mzml", "ThermoRawFileParser", "raw", "bio_evidence",
}
_MAX_DEPTH = 4
MAX_ENTITIES = 20
MAX_FEATURE_FACTS = 60
MAX_PATHWAYS = 6
TOP_PATTERN_N = 30

_ANNOTATION_NAMES = (
    "annotation_table.csv", "annotated_features.csv", "library_matches.csv", "enhanced_nodes.csv",
    "sirius_annotation_result.csv", "csu_ms2_annotation_result.csv",
)
_FEATURE_COLS = ("feature_id", "feature", "featureid", "row_id", "peak_id", "id", "cluster index", "scan")
_NAME_COLS = ("compound_name", "metabolite_name", "metabolite", "match", "name", "library_name")
_INCHIKEY_COLS = ("inchikey", "ref_inchikey", "inchi_key")
_KEGG_COLS = ("kegg_id", "kegg")
_SCORE_COLS = ("cosine_score", "score", "mqscore", "similarity")
_FORMULA_COLS = ("formula", "ref_formula", "molecular_formula")
_REF_ID_COLS = ("ref_id",)
_CAS_LIKE = re.compile(r"^\d{2,7}-\d{2}-\d$")
_KEGG_CPD = re.compile(r"^C\d{5}$")
_KEGG_MAP = re.compile(r"^(?:path:)?(map|ko|[a-z]{3,4})(\d{5})$")


def _key(name: str) -> str:
    return str(name).strip().casefold().replace(" ", "_")


def _pick(columns: list[str], aliases: tuple[str, ...]) -> str | None:
    keyed = {_key(c): c for c in columns}
    for alias in aliases:
        hit = keyed.get(_key(alias))
        if hit is not None:
            return hit
    return None


def _num(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and not math.isfinite(value):
        return ""
    s = str(value).strip()
    return "" if s.casefold() in {"na", "nan", "none", "null"} else s


def _iter_files(root: Path):
    stack = [(root, 0)]
    while stack:
        current, depth = stack.pop()
        try:
            entries = sorted(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir():
                if depth < _MAX_DEPTH and entry.name not in _SKIP_DIRS and not entry.name.startswith("."):
                    stack.append((entry, depth + 1))
            elif entry.is_file():
                yield entry


def _rank_path(root: Path, path: Path) -> tuple[int, int, str]:
    rel = path.relative_to(root)
    contract_copy = any(part.startswith("_") for part in rel.parts[:-1])
    return (int(contract_copy), len(rel.parts), str(rel))


def find_result_file(root: Path, names: tuple[str, ...]) -> Path | None:
    hits = [p for p in _iter_files(root) if p.name in names]
    if not hits:
        return None
    order = {name: i for i, name in enumerate(names)}
    return sorted(hits, key=lambda p: (order[p.name], *_rank_path(root, p)))[0]


def _rel(root: Path, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _read_csv(path: Path | None):
    if path is None:
        return None
    try:
        import pandas as pd

        return pd.read_csv(path)
    except Exception:
        return None


def _feature_col(df) -> str | None:
    return _pick(list(df.columns), _FEATURE_COLS) or (df.columns[0] if len(df.columns) else None)


# ---------------------------------------------------------------- local tables
def _load_tsv_map(name: str) -> dict[str, str]:
    path = KNOWLEDGE_DIR / name
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    with path.open(encoding="utf-8") as fh:
        for row in csv.reader(fh, delimiter="\t"):
            if len(row) >= 2 and not row[0].startswith("#"):
                out[row[0].strip()] = row[1].strip()
    return out


_TABLE_CACHE: dict[str, Any] = {}


def kegg_pathway_names() -> dict[str, str]:
    if "pathway" not in _TABLE_CACHE:
        raw = _load_tsv_map("kegg_pathway_names.tsv")
        _TABLE_CACHE["pathway"] = {k.replace("path:", ""): v for k, v in raw.items()}
    return _TABLE_CACHE["pathway"]


def kegg_compound_names() -> dict[str, list[str]]:
    if "compound" not in _TABLE_CACHE:
        raw = _load_tsv_map("kegg_compound_names.tsv")
        _TABLE_CACHE["compound"] = {
            k.replace("cpd:", ""): [n.strip() for n in v.split(";") if n.strip()] for k, v in raw.items()
        }
    return _TABLE_CACHE["compound"]


def kegg_compound_pathways() -> dict[str, list[str]]:
    if "cpd_path" not in _TABLE_CACHE:
        out: dict[str, list[str]] = {}
        path = KNOWLEDGE_DIR / "compound_pathway.tsv"
        if path.is_file():
            with path.open(encoding="utf-8") as fh:
                for row in csv.reader(fh, delimiter="\t"):
                    if len(row) >= 2 and not row[0].startswith("#"):
                        out.setdefault(row[0].replace("cpd:", ""), []).append(row[1].replace("path:", ""))
        _TABLE_CACHE["cpd_path"] = out
    return _TABLE_CACHE["cpd_path"]


def normalize_pathway_id(value: str) -> str:
    m = _KEGG_MAP.match(_text(value))
    return f"map{m.group(2)}" if m else _text(value)


def kegg_pathway_classes() -> dict[str, str]:
    """Official BRITE class for each map, written by ``build_kegg_tables --from-downloads``."""
    if "pathway_class" not in _TABLE_CACHE:
        raw = _load_tsv_map("kegg_pathway_class.tsv")
        _TABLE_CACHE["pathway_class"] = {k.replace("path:", ""): v for k, v in raw.items()}
    return _TABLE_CACHE["pathway_class"]


def _pathway_category_by_number(pathway_id: str) -> str:
    """Number-range fallback used until ``kegg_pathway_class.tsv`` is installed."""
    m = re.match(r"^map(\d{5})$", pathway_id or "")
    if not m:
        return "unknown"
    n = int(m.group(1))
    if 1100 <= n < 1300:
        return "global_map"
    if 970 <= n < 980 or 3000 <= n < 3100:
        return "genetic_information"
    if n < 2000:
        return "metabolism"
    if n < 5000:
        return "organismal_or_cellular"
    if n < 6000:
        return "human_disease"
    return "drug"


def pathway_category(pathway_id: str) -> str:
    """Prefer the official BRITE class; otherwise fall back to the map-number range."""
    pid = normalize_pathway_id(pathway_id)
    official = kegg_pathway_classes().get(pid)
    if official:
        return official
    return _pathway_category_by_number(pid)


_CATEGORY_LABEL = {
    "metabolism": "代谢通路",
    "global_map": "全局概览图",
    "genetic_information": "遗传信息处理",
    "environmental_information": "环境信息处理（膜转运、信号转导）",
    "cellular_processes": "细胞过程",
    "organismal_or_cellular": "机体系统（动物生理通路）",
    "human_disease": "人类疾病通路",
    "drug": "药物通路",
    "unknown": "类别未知",
}


# ---------------------------------------------------------------- statistics
def _parse_summary(root: Path) -> dict[str, Any]:
    info: dict[str, Any] = {}
    for path in _iter_files(root):
        if not path.name.endswith(".txt"):
            continue
        if not ("summary" in path.name or path.name == "experimental_design_note.txt"):
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        m = re.search(r"^\s*Contrast:\s*(.+?)\s+vs\.?\s+(.+?)(?:\s*\(|$)", text, re.M | re.I)
        if m and "contrast" not in info:
            info["contrast"] = [m.group(1).strip(), m.group(2).strip()]
            info["contrast_source"] = _rel(root, path)
        m = re.search(r"^\s*groups:\s*(.+)$", text, re.M)
        if m and "groups" not in info:
            info["groups"] = [g.strip() for g in m.group(1).split("|") if g.strip()]
            info["groups_source"] = _rel(root, path)
        for key in ("significant features", "selected features", "n_features", "n_samples"):
            m = re.search(rf"^\s*{key}:\s*(\d+)", text, re.M)
            if m and key not in info:
                info[key] = int(m.group(1))
        m = re.search(r"^\s*Differential metabolites:\s*(\d+)", text, re.M)
        if m and "selected features" not in info:
            info["selected features"] = int(m.group(1))
    return info


def _sample_groups(metadata_csv: str | Path | None) -> dict[str, str]:
    df = _read_csv(Path(metadata_csv)) if metadata_csv else None
    if df is None or df.empty:
        return {}
    cols = list(df.columns)
    s_col = _pick(cols, ("sample", "sample_id", "sample_name", "filename", "file"))
    g_col = _pick(cols, ("group", "class", "condition", "treatment"))
    if not s_col or not g_col:
        return {}
    return {_text(s): _text(g) for s, g in zip(df[s_col], df[g_col]) if _text(s) and _text(g)}


def _group_of(sample: str, groups: dict[str, str]) -> str:
    if sample in groups:
        return groups[sample]
    return re.sub(r"[-_]\d+$", "", sample)


def _group_means(root: Path, metadata_csv) -> tuple[dict[str, dict[str, float]], str]:
    path = find_result_file(root, ("heatmap_differential_matrix.csv", "heatmap_top_vip_matrix.csv"))
    df = _read_csv(path)
    if df is None or df.empty:
        return {}, ""
    df = df.set_index(df.columns[0])
    groups = _sample_groups(metadata_csv)
    by_group: dict[str, list[str]] = {}
    for col in df.columns:
        g = _group_of(str(col), groups)
        if g.upper() in {"QC", "BLANK", "BK_QC"} or str(col).upper().find("QC") >= 0:
            continue
        by_group.setdefault(g, []).append(col)
    if len(by_group) < 2:
        return {}, ""
    out: dict[str, dict[str, float]] = {}
    for feature, row in df.iterrows():
        means = {}
        for g, cols in by_group.items():
            vals = [_num(row[c]) for c in cols]
            vals = [v for v in vals if v is not None]
            if vals:
                means[g] = sum(vals) / len(vals)
        if means:
            out[str(feature)] = means
    return out, _rel(root, path)


def _load_stats(root: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    stats: dict[str, dict[str, Any]] = {}
    sources: list[str] = []
    for names in (
        ("differential_feature_table.csv", "differential_metabolites.csv", "volcano_results.csv"),
        ("vip_scores.csv",),
    ):
        path = find_result_file(root, names)
        df = _read_csv(path)
        if df is None or df.empty:
            continue
        sources.append(_rel(root, path))
        cols = list(df.columns)
        fcol = _feature_col(df)
        vip = _pick(cols, ("vip", "VIP"))
        fc = _pick(cols, ("log2fc", "log2FC", "log2_fc", "log2foldchange"))
        pv = _pick(cols, ("pvalue", "p_value", "p.value"))
        padj = _pick(cols, ("padj", "p.adjust", "fdr", "qvalue"))
        mz = _pick(cols, ("mz", "m/z", "mzmed", "precursor_mz"))
        rt = _pick(cols, ("rt_med", "rt", "rtmed", "retention_time"))
        for _, row in df.iterrows():
            fid = _text(row[fcol])
            if not fid:
                continue
            rec = stats.setdefault(fid, {"feature_id": fid})
            for key, col in (("vip", vip), ("log2fc", fc), ("pvalue", pv), ("padj", padj), ("mz", mz), ("rt", rt)):
                if col and rec.get(key) is None:
                    rec[key] = _num(row[col])
    return stats, sources


# ---------------------------------------------------------------- annotation
def _annotation_candidates(root: Path) -> list[Path]:
    hits = []
    for path in _iter_files(root):
        if path.suffix.lower() != ".csv":
            continue
        name = path.name.casefold()
        parent = path.parent.as_posix().casefold()
        if path.name in _ANNOTATION_NAMES or "library_match" in name or (
            name.endswith("_result.csv") and ("library" in parent or "annotation" in parent or "match" in name)
        ) or ("annotation" in parent and "audit" not in name and "rejection" not in name):
            if "candidate_" in name or "query_audit" in name:
                continue
            hits.append(path)
    return sorted(hits, key=lambda p: (0 if "clean&add" in p.name else 1, *_rank_path(root, p)))


def _candidate_audit_status(root: Path) -> dict[str, str]:
    """Only an explicit ``verified``/``confirmed`` audit row upgrades a library hit."""
    status: dict[str, str] = {}
    for path in _iter_files(root):
        if not path.name.endswith("_candidate_audit.csv"):
            continue
        df = _read_csv(path)
        if df is None or df.empty:
            continue
        cols = list(df.columns)
        fcol = _feature_col(df)
        scol = _pick(cols, ("quality_status", "evidence_status", "annotation_status", "candidate_status", "status"))
        rcol = _pick(cols, ("rejected", "is_rejected"))
        for _, row in df.iterrows():
            fid = _text(row[fcol])
            if not fid:
                continue
            rejected = rcol and _text(row[rcol]).casefold() in {"1", "true", "yes"}
            value = _text(row[scol]).casefold() if scol else ""
            if rejected:
                status.setdefault(fid, "rejected")
            elif value in {"verified", "confirmed"}:
                status[fid] = "verified"
            else:
                status.setdefault(fid, "unverified")
    return status


def _usable_name(name: str, ref_id: str) -> bool:
    """Names usable as literature queries; IDs, CAS numbers and systematic IUPAC strings are not."""
    if not name or name == ref_id:
        return False
    if _CAS_LIKE.match(name) or re.fullmatch(r"[A-Za-z]*\d+", name):
        return False
    if len(name) > 48 or sum(name.count(ch) for ch in "([") >= 2:
        return False
    return len(name) >= 3


def load_annotations(root: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    annotations: dict[str, dict[str, Any]] = {}
    sources: list[str] = []
    audit = _candidate_audit_status(root)
    for path in _annotation_candidates(root):
        df = _read_csv(path)
        if df is None or df.empty:
            continue
        cols = list(df.columns)
        name_col = _pick(cols, _NAME_COLS)
        if not name_col:
            continue
        fcol = _pick(cols, _FEATURE_COLS)
        if not fcol or fcol == name_col:
            continue
        ik = _pick(cols, _INCHIKEY_COLS)
        kg = _pick(cols, _KEGG_COLS)
        sc = _pick(cols, _SCORE_COLS)
        fm = _pick(cols, _FORMULA_COLS)
        ref = _pick(cols, _REF_ID_COLS)
        used = False
        for _, row in df.iterrows():
            fid = _text(row[fcol])
            name = _text(row[name_col])
            ref_id = _text(row[ref]) if ref else ""
            kegg = _text(row[kg]) if kg else ""
            if not fid or (not name and not kegg):
                continue
            score = _num(row[sc]) if sc else None
            rec = {
                "feature_id": fid,
                "name": name,
                "searchable": _usable_name(name, ref_id),
                "inchikey": _text(row[ik]) if ik else "",
                "kegg_id": kegg if _KEGG_CPD.match(kegg) else "",
                "formula": _text(row[fm]) if fm else "",
                "score": score,
                "source": _rel(root, path),
                "status": audit.get(fid, "unverified_library_match"),
            }
            old = annotations.get(fid)
            if old is None or (score or 0) > (old.get("score") or 0):
                if old:
                    for k in ("kegg_id", "inchikey", "formula"):
                        rec[k] = rec[k] or old.get(k, "")
                annotations[fid] = rec
            else:
                for k in ("kegg_id", "inchikey", "formula"):
                    old[k] = old.get(k) or rec[k]
            used = True
        if used:
            sources.append(_rel(root, path))
    kegg_names = kegg_compound_names()
    for rec in annotations.values():
        if not rec["name"] and rec["kegg_id"]:
            # A bare KEGG ID without a spectral match comes from mass/formula lookup in B.
            rec["status"] = "ms1_kegg_putative"
            rec["searchable"] = False
            if rec["kegg_id"] in kegg_names:
                rec["name"] = kegg_names[rec["kegg_id"]][0]
                rec["name_from"] = "kegg_compound_names"
    return annotations, sources


# ---------------------------------------------------------------- enrichment
def load_enrichment(root: Path) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    sources: list[str] = []
    names = kegg_pathway_names()
    kegg = find_result_file(root, ("kegg_compound_enrich.csv", "enrichment_results.csv"))
    df = _read_csv(kegg)
    if df is not None and not df.empty:
        cols = list(df.columns)
        idc = _pick(cols, ("ID", "pathway", "pathway_id"))
        desc = _pick(cols, ("Description", "pathway_name", "name"))
        pv = _pick(cols, ("pvalue", "p_value"))
        padj = _pick(cols, ("p.adjust", "padj", "fdr", "qvalue"))
        hits = _pick(cols, ("geneID", "compounds", "hits"))
        ratio = _pick(cols, ("GeneRatio", "overlap_ratio"))
        for _, row in df.iterrows():
            pid = normalize_pathway_id(_text(row[idc]) if idc else _text(row[desc]))
            label = _text(row[desc]) if desc else ""
            if not label or label == pid or _KEGG_MAP.match(label):
                label = names.get(pid, "")
            rows.append({
                "pathway_id": pid,
                "name": label,
                "pvalue": _num(row[pv]) if pv else None,
                "padj": _num(row[padj]) if padj else None,
                "ratio": _text(row[ratio]) if ratio else "",
                "compounds": [c for c in re.split(r"[/;,\s]+", _text(row[hits])) if c] if hits else [],
                "features": [],
                "method": "kegg_compound_ora",
                "source": _rel(root, kegg),
            })
        sources.append(_rel(root, kegg))
    mum = find_result_file(root, ("enrichment_analysis_mummichog_result.csv",))
    df = _read_csv(mum)
    if df is not None and not df.empty:
        cols = list(df.columns)
        idc = _pick(cols, ("pathway", "pathway_id", "ID"))
        for _, row in df.iterrows():
            pid = normalize_pathway_id(_text(row[idc]))
            rows.append({
                "pathway_id": pid,
                "name": names.get(pid, ""),
                "pvalue": _num(row.get("pvalue")),
                "padj": _num(row.get("padj")),
                "ratio": f"{_text(row.get('overlap_size'))}/{_text(row.get('pathway_size'))}",
                "compounds": [c for c in _text(row.get("overlap_empirical_compounds")).split(";") if c],
                "features": [c for c in _text(row.get("overlap_features")).split(";") if c],
                "method": "mummichog",
                "source": _rel(root, mum),
            })
        sources.append(_rel(root, mum))
    return rows, sources


# ---------------------------------------------------------------- receipt
def _stage_status(root: Path) -> list[dict[str, str]]:
    path = root / "agent_b_receipt.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for stage in data.get("stages") or []:
        if isinstance(stage, dict) and stage.get("stage"):
            out.append({"stage": str(stage["stage"]), "status": str(stage.get("status") or "")})
    return out


def _fmt(value: float | None, digits: int = 3) -> str:
    if value is None:
        return "NA"
    if value != 0 and abs(value) < 1e-3:
        return f"{value:.2e}"
    return f"{value:.{digits}f}"


def _direction(rec: dict[str, Any], contrast: list[str] | None, means: dict[str, float] | None) -> str:
    if means and len(means) >= 2:
        ordered = sorted(means.items(), key=lambda kv: kv[1], reverse=True)
        if len(ordered) == 2:
            return f"{ordered[0][0]} 组均值高于 {ordered[1][0]} 组"
        return f"{ordered[0][0]} 组均值最高，{ordered[-1][0]} 组最低"
    fc = rec.get("log2fc")
    if fc is None:
        return ""
    if contrast:
        a, b = contrast
        return f"log2FC={_fmt(fc, 2)}（{a} vs {b}，{a if fc > 0 else b} 较高）"
    return f"log2FC={_fmt(fc, 2)}（对比方向未声明）"


def build_bio_targets(
    results_dir: str | Path,
    *,
    metadata_csv: str | Path | None = None,
) -> dict[str, Any]:
    """Collect deterministic, citable result facts (R*) for biological interpretation."""
    root = Path(results_dir)
    summary = _parse_summary(root)
    contrast = summary.get("contrast")
    stats, stat_sources = _load_stats(root)
    means, means_source = _group_means(root, metadata_csv)
    annotations, ann_sources = load_annotations(root)
    pathways, enr_sources = load_enrichment(root)
    cpd_paths = kegg_compound_pathways()
    path_names = kegg_pathway_names()

    facts: list[dict[str, Any]] = []

    def add(kind: str, text: str, source: str, **extra: Any) -> str:
        rid = f"R{len(facts) + 1}"
        facts.append({"id": rid, "kind": kind, "text": text, "source": source, **extra})
        return rid

    from web_frontend.backend.agent_c.report_audit import design_audit, design_fact_text

    audit = design_audit(results_dir=root, metadata_csv=metadata_csv)
    audited = design_fact_text(audit)
    if audited:
        add("design", audited, audit.get("summary_path") or "")
    else:
        design_bits = []
        if summary.get("groups"):
            design_bits.append("监督分析组 " + " / ".join(summary["groups"]))
        if contrast:
            design_bits.append(f"对比 {contrast[0]} vs {contrast[1]}")
        for key, label in (("n_samples", "样本数"), ("n_features", "特征数"),
                           ("significant features", "显著特征"), ("selected features", "入选差异特征")):
            if summary.get(key) is not None:
                design_bits.append(f"{label} {summary[key]}")
        if design_bits:
            add("design", "；".join(design_bits), summary.get("groups_source") or summary.get("contrast_source") or "")

    ranked = sorted(
        stats.values(),
        key=lambda r: (-(r.get("vip") or 0), -(abs(r.get("log2fc") or 0))),
    )
    top = [r for r in ranked if r.get("vip") is not None][:TOP_PATTERN_N]
    if top and means:
        tally: dict[str, int] = {}
        for rec in top:
            m = means.get(rec["feature_id"])
            if m:
                g = max(m.items(), key=lambda kv: kv[1])[0]
                tally[g] = tally.get(g, 0) + 1
        if tally:
            parts = "，".join(f"{g} {n} 个" for g, n in sorted(tally.items(), key=lambda kv: -kv[1]))
            add(
                "pattern",
                f"VIP 前 {len(top)} 个特征里，组均值最高落在：{parts}。"
                "这只说明这些特征的最高组均值所在组，不表示该组整体丰度更高，也不表示加工阶段或环境条件不同。",
                means_source,
                n=len(top),
                tally=tally,
            )

    features: list[dict[str, Any]] = []
    annotated_ranked = [r for r in ranked if r["feature_id"] in annotations]
    for fid, ann in annotations.items():
        if fid not in stats:
            annotated_ranked.append({"feature_id": fid})
    seen: set[str] = set()
    for rec in annotated_ranked:
        fid = rec["feature_id"]
        if fid in seen or len(seen) >= MAX_FEATURE_FACTS:
            continue
        seen.add(fid)
        ann = annotations[fid]
        direction = _direction(rec, contrast, means.get(fid))
        status_label = {
            "verified": "审计已核验",
            "rejected": "审计已拒绝",
            "ms1_kegg_putative": "仅 KEGG 质量/分子式推定，无谱图匹配",
        }.get(ann["status"], "谱库候选，未核验")
        parts = [f"{fid}"]
        if rec.get("mz") is not None:
            parts.append(f"m/z {_fmt(rec['mz'], 4)}")
        label = ann["name"] or ann["kegg_id"]
        if ann["name"] and ann["kegg_id"]:
            label = f"{ann['name']}（KEGG {ann['kegg_id']}）"
        bits = [f"注释候选 {label}（{status_label}"
                + (f"，score {_fmt(ann['score'], 3)}" if ann.get("score") is not None else "") + "）"]
        if rec.get("vip") is not None:
            bits.append(f"VIP {_fmt(rec['vip'], 2)}")
        if direction:
            bits.append(direction)
        if rec.get("padj") is not None:
            bits.append(f"padj {_fmt(rec['padj'])}")
        kegg_paths = [p for p in cpd_paths.get(ann["kegg_id"], []) if p.startswith("map")] if ann["kegg_id"] else []
        rid = add("feature", " ".join(parts) + "：" + "；".join(bits), ann["source"], feature_id=fid)
        features.append({
            **{k: rec.get(k) for k in ("feature_id", "mz", "rt", "vip", "log2fc", "pvalue", "padj")},
            "direction": direction,
            "annotation": ann,
            "kegg_pathways": kegg_paths[:15],
            "result_ref": rid,
        })

    entities: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}
    kegg_names = kegg_compound_names()
    # Library hits that also carry a KEGG compound ID are preferred as biological metabolites.
    entity_order = sorted(
        features,
        key=lambda f: (
            not f["annotation"].get("kegg_id"),
            -(f["annotation"].get("score") or 0),
            -(f.get("vip") or 0),
        ),
    )
    for feat in entity_order:
        ann = feat["annotation"]
        if ann["status"] == "rejected" or not ann.get("searchable"):
            continue
        key = (ann.get("inchikey") or "")[:14] or ann["name"].casefold()
        ent = by_name.get(key)
        if ent is None:
            if len(entities) >= MAX_ENTITIES:
                continue
            synonyms = [n for n in kegg_names.get(ann["kegg_id"], []) if n.casefold() != ann["name"].casefold()]
            ent = {
                "entity_id": f"E{len(entities) + 1}",
                "kind": "compound",
                "name": ann["name"],
                "synonyms": synonyms[:4],
                "kegg_id": ann["kegg_id"],
                "inchikey": ann.get("inchikey", ""),
                "feature_ids": [],
                "result_refs": [],
                "status": ann["status"],
            }
            by_name[key] = ent
            entities.append(ent)
        ent["feature_ids"].append(feat["feature_id"])
        ent["result_refs"].append(feat["result_ref"])

    def _sig(p: dict[str, Any]) -> float:
        return p["padj"] if p.get("padj") is not None else (p.get("pvalue") if p.get("pvalue") is not None else 1.0)

    pathways_sorted = sorted(pathways, key=_sig)
    picked = [p for p in pathways_sorted if _sig(p) < 0.05][:MAX_PATHWAYS * 2]
    for p in picked:
        p["category"] = pathway_category(p["pathway_id"])
        label = p["name"] or "（通路名缺失）"
        cpd_label = []
        for c in p["compounds"][:8]:
            names = kegg_names.get(c)
            cpd_label.append(f"{c} {names[0]}" if names else c)
        p["result_ref"] = add(
            "pathway",
            f"{p['pathway_id']} {label}［{_CATEGORY_LABEL.get(p['category'], p['category'])}］：命中 {p['ratio'] or len(p['compounds'])}，"
            f"p {_fmt(p.get('pvalue'))}，校正 p {_fmt(p.get('padj'))}（{p['method']}）"
            + (f"；命中化合物 {', '.join(cpd_label)}" if cpd_label else ""),
            p["source"],
            pathway_id=p["pathway_id"],
            category=p["category"],
        )
        p["kind"] = "pathway"
    metabolic = [p for p in picked if p["category"] == "metabolism"][:MAX_PATHWAYS]
    for p in metabolic:
        if p["name"]:
            entities.append({
                "entity_id": f"E{len(entities) + 1}",
                "kind": "pathway",
                "name": p["name"],
                "synonyms": [],
                "kegg_id": p["pathway_id"],
                "feature_ids": p.get("features") or [],
                "result_refs": [p["result_ref"]],
                "status": "enrichment",
            })

    stages = _stage_status(root)
    identity_status = "annotated" if any(e["kind"] == "compound" for e in entities) else "no_identity"
    gap = None
    if identity_status == "no_identity":
        relevant = [s for s in stages if re.search(
            r"annot|library|match|enrich|pathway|network|fbmn|differential", s["stage"], re.I)]
        missing = []
        if not annotations:
            missing.append("MS2 谱库匹配（化合物身份）")
        if not pathways:
            missing.append("KEGG 化合物富集或 mummichog 通路分析")
        gap = {
            "reason": "结果目录中没有可用的化合物注释" if not annotations else "注释候选均不可用于检索（名称缺失或为编号）",
            "missing_analyses": missing,
            "b_stages": relevant,
            "annotations_seen": len(annotations),
        }
        add("identity_gap", gap["reason"] + "；" + "；".join(
            f"{s['stage']}={s['status']}" for s in relevant) if relevant else gap["reason"], "agent_b_receipt.json")

    return {
        "results_dir": str(root),
        "identity_status": identity_status,
        "design": summary,
        "features": features,
        "entities": entities,
        "pathways": picked,
        "pathways_total": len(pathways),
        "result_facts": facts,
        "identity_gap": gap,
        "stats_sources": stat_sources,
        "annotation_sources": ann_sources,
        "enrichment_sources": enr_sources,
        "kegg_tables": {
            "pathway_names": len(path_names),
            "compound_names": len(kegg_names),
            "compound_pathways": len(cpd_paths),
        },
    }


__all__ = ["build_bio_targets", "find_result_file", "kegg_pathway_names", "kegg_compound_names",
           "kegg_compound_pathways", "load_annotations", "load_enrichment"]
