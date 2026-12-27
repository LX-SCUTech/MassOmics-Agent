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

from src.active_artifacts import allowed_run_roots, current_artifact_paths, is_invalidated_artifact, relative_to_allowed_root
from src.tools.shared.pathway_resources.names import kegg_compound_names, kegg_pathway_names
from src.result_tables import FULL_STATISTICS_NAMES, PATHWAY_RESULT_NAMES, validate_result_table
from .report_audit import design_records
from agent_c.report_view import load_report_facts

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"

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
_LEGACY_PATHWAY_RESULT_NAMES = ("kegg_compound_enrich.csv", "enrichment_results.csv")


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


class _BioContext:
    """Resolve published artifacts consistently from inventory or allowed run roots."""

    def __init__(self, root: Path, inventory: dict[str, Any] | None = None):
        self.root = root.resolve()
        self.inventory = inventory if isinstance(inventory, dict) else None
        plan = self.inventory.get("plan") if self.inventory else None
        self.allowed_roots = allowed_run_roots(self.root, plan)
        self.by_path: dict[Path, dict[str, Any]] = {}
        self.files: list[Path] = []
        if self.inventory is not None and isinstance(self.inventory.get("files"), list):
            seen: set[Path] = set()
            for item in self.inventory["files"]:
                if not isinstance(item, dict) or not item.get("path"):
                    continue
                if item.get("owner") == "external_upload":
                    continue
                raw = Path(item["path"])
                if raw.is_symlink():
                    continue
                resolved = raw.resolve()
                if not resolved.is_file() or is_invalidated_artifact(resolved):
                    continue
                try:
                    relative_to_allowed_root(self.root, resolved, allowed_roots=self.allowed_roots)
                except ValueError:
                    continue
                self.by_path[resolved] = item
                if resolved not in seen:
                    seen.add(resolved)
                    self.files.append(resolved)
            self.files.sort()
        else:
            self.files = sorted(current_artifact_paths(self.root, plan=plan))
        self._manifest_cache: dict[str, Any] | None = None

    def details(self, path: Path) -> dict[str, str]:
        resolved = path.resolve()
        item = self.by_path.get(resolved)
        if item is not None:
            out: dict[str, str] = {}
            for key in ("contrast_id", "attempt_id", "intensity_scale", "owner"):
                if item.get(key):
                    out[key] = str(item[key])
            if item.get("namespace"):
                out["feature_namespace"] = str(item["namespace"])
            return out
        return _manifest_details(self.root, resolved, self._get_manifest())

    def _get_manifest(self) -> dict[str, Any]:
        if self._manifest_cache is None:
            try:
                self._manifest_cache = json.loads((self.root / "artifact_manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self._manifest_cache = {}
        return self._manifest_cache


def _manifest_details(root: Path, resolved: Path, manifest: dict[str, Any]) -> dict[str, str]:
    for record in manifest.get("artifacts", []):
        if any((root / value).resolve() == resolved for value in record.get("files", [])):
            details = {
                key: str(record[key]) for key in ("contrast_id", "attempt_id")
                if record.get(key)
            }
            namespaces = {
                str(view.get("feature_namespace"))
                for view in record.get("feature_views", [])
                if view.get("feature_namespace")
            }
            if len(namespaces) == 1:
                details["feature_namespace"] = next(iter(namespaces))
            for view in record.get("feature_views", []):
                if (isinstance(view, dict) and view.get("path")
                        and (root / view["path"]).resolve() == resolved
                        and view.get("intensity_scale")):
                    details["intensity_scale"] = str(view["intensity_scale"])
                    break
            return details
    return {}


def _iter_files(root: Path, ctx: _BioContext | None = None):
    if ctx is not None:
        yield from ctx.files
        return
    yield from sorted(current_artifact_paths(root))


def _rank_path(root: Path, path: Path, ctx: _BioContext | None = None) -> tuple[int, int, str]:
    allowed = ctx.allowed_roots if ctx is not None else allowed_run_roots(root)
    try:
        owner, rel = relative_to_allowed_root(root, path, allowed_roots=allowed)
        is_reused = int(owner != Path(root).resolve())
    except ValueError:
        rel = Path(path.name)
        is_reused = 1
    contract_copy = any(part.startswith("_") for part in rel.parts[:-1])
    return (int(contract_copy), len(rel.parts), f"{is_reused}:{rel.as_posix()}")


def find_result_file(root: Path, names: tuple[str, ...], *, ctx: _BioContext | None = None) -> Path | None:
    hits = [p for p in _iter_files(root, ctx) if p.name in names]
    if not hits:
        return None
    order = {name: i for i, name in enumerate(names)}
    return sorted(hits, key=lambda p: (order[p.name], *_rank_path(root, p, ctx)))[0]


def _result_files(root: Path, names: tuple[str, ...], *, ctx: _BioContext | None = None) -> list[Path]:
    order = {name: i for i, name in enumerate(names)}
    return sorted(
        (path for path in _iter_files(root, ctx) if path.name in order),
        key=lambda path: (order[path.name], *_rank_path(root, path, ctx)),
    )


def _artifact_details(root: Path, path: Path, ctx: _BioContext | None = None) -> dict[str, str]:
    if ctx is not None:
        return ctx.details(path)
    try:
        manifest = json.loads((root / "artifact_manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return _manifest_details(root, path.resolve(), manifest)


def _pathway_method(name: str) -> str:
    if name in _LEGACY_PATHWAY_RESULT_NAMES:
        return "kegg_compound_ora"
    if name == "enrichment_analysis_mummichog_result.csv":
        return "mummichog"
    if name.startswith("pathway_analysis_"):
        return name.removeprefix("pathway_analysis_").removesuffix("_result.csv") + "_ora"
    if name.startswith("enrichment_analysis_"):
        return name.removeprefix("enrichment_analysis_").removesuffix("_result.csv")
    return "pathway_enrichment"


def _pathway_outcome(path: Path, dataframe) -> dict[str, Any]:
    summary = path.with_name(path.name.replace("_result.csv", "_summary.txt"))
    try:
        text = summary.read_text(encoding="utf-8", errors="replace") if summary.is_file() else ""
    except OSError:
        text = ""
    normalized = text.casefold()
    if dataframe is not None and not dataframe.empty:
        status = "present"
        reason = ""
    elif (re.search(r"\bstatus:\s*no_hit\b", normalized)
          and re.search(r"(?m)^result_rows:\s*0\s*$", normalized)
          and re.search(r"(?m)^implementation:\s*(?:R fgsea |Python algorithm-equivalent GSEA )", text)):
        status = "no_hits"
        reason = "排序与通路检验已完成，没有可报告的通路结果"
    elif any(token in normalized for token in ("未找到", "不可用", "not found", "missing resource")):
        status = "blocked"
        reason = next((line.split(":", 1)[-1].strip(" #") for line in text.splitlines()
                       if any(token in line.casefold() for token in ("原因:", "reason:"))), "资源或条件不可用")
    elif "无显著通路" in text or "no significant" in normalized:
        status = "no_hits"
        reason = "没有显著通路结果"
    elif text:
        status = "no_hits"
        reason = next((line.split(":", 1)[-1].strip(" #") for line in text.splitlines()
                       if any(token in line.casefold() for token in ("原因:", "reason:", "note:"))), "未报告通路结果")
    else:
        status = "unverified"
        reason = "空结果表缺少可核对的摘要"
    return {
        "method": _pathway_method(path.name),
        "source": str(path),
        "summary_source": str(summary) if summary.is_file() else "",
        "status": status,
        "reason": reason,
    }


def _rel(root: Path, path: Path | None, ctx: _BioContext | None = None) -> str:
    if path is None:
        return ""
    root_dir = Path(root).resolve()
    allowed = ctx.allowed_roots if ctx is not None else allowed_run_roots(root_dir)
    try:
        owner, rel = relative_to_allowed_root(root_dir, path, allowed_roots=allowed)
        return rel.as_posix() if owner == root_dir else f"{owner.name}/{rel.as_posix()}"
    except ValueError:
        try:
            return path.relative_to(root).as_posix()
        except ValueError:
            return str(path)


def _read_csv(path: Path | None):
    if path is None:
        return None
    try:
        import pandas as pd

        # Identifiers may be zero-padded; scientific values use _num below.
        return pd.read_csv(path, dtype=str)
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
    """Unverified number-range fallback used when the official class table is absent."""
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
    """Use official BRITE data when available, otherwise return an explicitly unverified fallback."""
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
def _sample_groups(metadata_csv: str | Path | None) -> dict[str, str]:
    df = _read_csv(Path(metadata_csv)) if metadata_csv else None
    if df is None or df.empty:
        return {}
    cols = list(df.columns)
    s_col = _pick(cols, ("sample", "sample_id", "sample_name", "filename", "file"))
    g_col = _pick(cols, ("analysisgroup", "group", "class", "condition", "treatment"))
    r_col = _pick(cols, ("role", "sample_type", "type"))
    if not s_col or not g_col:
        return {}
    out: dict[str, str] = {}
    for _, row in df.iterrows():
        sample = _text(row[s_col])
        group = _text(row[g_col])
        role = _text(row[r_col]).casefold() if r_col else ""
        if not sample or not group:
            continue
        if role and role not in {"sample", "biological", "bio"}:
            continue
        if group.upper() in {"QC", "BLANK", "BK_QC"}:
            continue
        out[sample] = group
    return out


def _group_of(sample: str, groups: dict[str, str]) -> str:
    if sample in groups:
        return groups[sample]
    # Sample-name suffixes are not a grouping contract. Keep the direction
    # unknown until an explicit metadata mapping is available.
    return ""


def _pick_group_matrix_candidates(root: Path, ctx: _BioContext | None) -> list[tuple[Path, str]]:
    """Only verified linear intensity views support abundance summaries."""
    if ctx and ctx.by_path:
        selected = []
        for path, item in ctx.by_path.items():
            kinds = set(item.get("kinds", [])) | {item.get("kind")}
            if not kinds.intersection({"preprocessing_linear", "statistics_input"}):
                continue
            if (item.get("intensity_scale") != "linear" or item.get("pre_imputation") is True
                    or item.get("view_conflicts") or "preprocessing_model" in kinds):
                continue
            if any(str(op).casefold() in {"log2", "log10", "uv", "pareto", "zscore", "autoscale"}
                   for op in item.get("transform_history") or []):
                continue
            selected.append((path, "linear"))
        return selected
    return [(p, "linear") for p in _result_files(root, ("statistical_input_features.csv", "feature_table_linear.csv"), ctx=ctx)
            if _artifact_details(root, p, ctx).get("intensity_scale") == "linear"]


def _resolve_producer_metadata(root: Path, matrix_path: Path, ctx: _BioContext | None) -> Path | None:
    """Locate sample/group metadata bound to the same producer owner as the formal matrix."""
    matrix_owner = _artifact_details(root, matrix_path, ctx).get("owner")
    candidates = _result_files(root, ("ropls_metadata.csv", "sample_role_metadata.csv", "metadata.csv"), ctx=ctx)
    if matrix_owner:
        owned = [p for p in candidates if _artifact_details(root, p, ctx).get("owner") == matrix_owner]
        return owned[0] if len(owned) == 1 else None
    return candidates[0] if len(candidates) == 1 else None


def _group_means(
    root: Path,
    metadata_csv,
    *,
    ctx: _BioContext | None = None,
    preferred_contrasts: set[str] | None = None,
    mappings=None,
) -> tuple[dict[Any, dict[str, Any]], str, dict[str, Any]]:
    candidates = _pick_group_matrix_candidates(root, ctx)
    if preferred_contrasts:
        candidates = sorted(
            candidates,
            key=lambda pair: (
                0 if _artifact_details(root, pair[0], ctx).get("contrast_id") in preferred_contrasts else 1,
                1 if "pre_imputation" in pair[0].name else 0,
                1 if pair[1] == "heatmap_matrix" else 0,
            ),
        )
    if not candidates:
        return {}, "", {"scale": "", "conflict": None, "sources": []}
    external_groups = _sample_groups(metadata_csv)
    plan = (ctx.inventory or {}).get("plan", {}) if ctx else {}
    roles = plan.get("sample_roles") or {}
    recorded = {k: g for k, g in (plan.get("sample_groups") or {}).items() if roles.get(k) == "sample"}
    out: dict[Any, dict[str, Any]] = {}
    used_sources: list[str] = []
    primary_source = ""
    primary_scale = ""
    conflict_info: dict[str, Any] | None = None
    _non_sample_cols = {"mz", "rt", "rt_med", "rtmed", "feature_id", "feature", "row_id", "id",
                        "pvalue", "p_value", "padj", "fdr", "vip", "log2fc", "fc"}
    for path, scale in candidates:
        df = _read_csv(path)
        if df is None or df.empty:
            continue
        producer_meta = _resolve_producer_metadata(root, path, ctx)
        producer_groups = recorded or (_sample_groups(producer_meta) if producer_meta else {})
        if external_groups and producer_groups:
            disagreements = {
                s: {"external": external_groups[s], "producer": producer_groups[s]}
                for s in set(external_groups) & set(producer_groups)
                if external_groups[s] != producer_groups[s]
            }
            if disagreements:
                conflict_info = {
                    "reason": "外部 metadata 与统计生产者元数据对生物样本分组不一致",
                    "samples": disagreements,
                    "producer_source": "plan_final.json" if recorded else _rel(root, producer_meta, ctx),
                }
                continue
        groups = producer_groups or external_groups
        if not groups:
            continue
        fcol = _feature_col(df)
        if not fcol:
            continue
        by_group: dict[str, list[str]] = {}
        for col in df.columns:
            col_s = str(col)
            if col == fcol or col_s.casefold() in _non_sample_cols:
                continue
            g = _group_of(col_s, groups)
            if not g or g.upper() in {"QC", "BLANK", "BK_QC"}:
                continue
            by_group.setdefault(g, []).append(col)
        if len(by_group) < 2:
            continue
        if any((df[cols].apply(lambda col: col.map(_num)) < 0).any().any() for cols in by_group.values()):
            continue
        details = _artifact_details(root, path, ctx)
        ns = details.get("feature_namespace", "")
        cid = details.get("contrast_id", "")
        rel_src = _rel(root, path, ctx)
        used_sources.append(rel_src)
        if not primary_source:
            primary_source = rel_src
            primary_scale = scale
        for _, row in df.iterrows():
            fid = _text(row[fcol])
            if not fid:
                continue
            means: dict[str, float] = {}
            counts: dict[str, int] = {}
            for g, cols in by_group.items():
                vals = [_num(row[c]) for c in cols]
                vals = [v for v in vals if v is not None]
                if vals:
                    means[g] = sum(vals) / len(vals)
                    counts[g] = len(vals)
            if means:
                entry = {"means": means, "n": counts, "scale": scale, "source": rel_src}
                out[(ns, cid, fid)] = entry if (ns, cid, fid) not in out else None
                if cid and ctx and ctx.by_path and "preprocessing_linear" in ctx.by_path[path].get("kinds", []):
                    out[(ns, "", fid)] = entry if (ns, "", fid) not in out else None
                for (namespace, contrast), design in (mappings or {}).items():
                    if ns != namespace or (cid and cid != contrast and
                            "preprocessing_linear" not in ctx.by_path.get(path, {}).get("kinds", [])):
                        continue
                    key = (ns, contrast, fid)
                    if not design.keys() <= groups.keys() or not design.keys() <= set(df.columns):
                        out[key] = None
                        continue
                    pooled, support = {}, {}
                    for sample, target in design.items():
                        value = _num(row[sample])
                        if value is not None:
                            support[target] = support.get(target, 0) + 1
                            pooled[target] = pooled.get(target, 0) + value
                    out[key] = (dict(entry, means={g: v / support[g] for g, v in pooled.items()}, n=support)
                                if pooled and (key not in out or cid == contrast) else None)
                if not ns and fid not in out:
                    out[fid] = entry
    return out, primary_source, {
        "scale": primary_scale,
        "conflict": conflict_info,
        "sources": used_sources,
    }


def _load_stats(root: Path, *, ctx: _BioContext | None = None) -> tuple[dict[str, dict[str, Any]], list[str], dict[str, str]]:
    stats: dict[str, dict[str, Any]] = {}
    sources: list[str] = []
    candidates = []
    for path in _result_files(root, FULL_STATISTICS_NAMES, ctx=ctx):
        try:
            validate_result_table(path, "statistics")
        except (OSError, ValueError):
            continue
        candidates.append(path)
    full_path = candidates[0] if candidates else None
    paths = candidates if len(candidates) > 1 else ([full_path] if full_path else [])
    # Supplemental VIP evidence can fill the same comparison only. Different model
    # scopes without their own selection table are descriptive, never extra markers.
    contrasts = {_artifact_details(root, path, ctx).get("contrast_id") for path in paths}
    for vip_path in _result_files(root, ("vip_scores.csv",), ctx=ctx):
        if not contrasts or _artifact_details(root, vip_path, ctx).get("contrast_id") in contrasts:
            paths.append(vip_path)
    for path in paths:
        if path is None:
            continue
        df = _read_csv(path)
        if df is None or df.empty:
            continue
        rel_src = _rel(root, path, ctx)
        sources.append(rel_src)
        cols = list(df.columns)
        fcol = _feature_col(df)
        vip = _pick(cols, ("vip", "VIP"))
        fc = _pick(cols, ("log2fc", "log2FC", "log2_fc", "log2foldchange"))
        pv = _pick(cols, ("pvalue", "p_value", "p.value"))
        padj = _pick(cols, ("padj", "p.adjust", "fdr", "qvalue"))
        mz = _pick(cols, ("mz", "m/z", "mzmed", "precursor_mz"))
        rt = _pick(cols, ("rt_med", "rt", "rtmed", "retention_time"))
        details = _artifact_details(root, path, ctx)
        contrast_id = details.get("contrast_id", "")
        attempt_id = details.get("attempt_id", "")
        feature_namespace = details.get("feature_namespace", "")
        for _, row in df.iterrows():
            fid = _text(row[fcol])
            if not fid:
                continue
            key = "::".join(part for part in (feature_namespace, contrast_id, attempt_id, fid) if part) or fid
            rec = stats.setdefault(key, {"feature_id": fid, "contrast_id": contrast_id,
                                         "attempt_id": attempt_id, "feature_namespace": feature_namespace,
                                         "source": rel_src})
            if "selected" in row:
                rec["selected"] = str(row["selected"]).lower() in {"true", "1"}
            for metric_key, col in (("vip", vip), ("log2fc", fc), ("pvalue", pv), ("padj", padj), ("mz", mz), ("rt", rt)):
                if col and rec.get(metric_key) is None:
                    rec[metric_key] = _num(row[col])
    if len(candidates) > 1:
        return stats, sources, {
            "status": "present_multiple",
            "source": ", ".join(sources),
            "reason": "多份全量统计表已按命名空间、比较和尝试分别保留，未任取一份覆盖其他结果",
        }
    return stats, sources, {
        "status": "present" if full_path is not None else "absent",
        "source": _rel(root, full_path, ctx) if full_path is not None else "",
        "reason": "" if full_path is not None else "未找到有效的全量统计表；筛选子集不会作为全量背景",
    }


# ---------------------------------------------------------------- annotation
def _annotation_candidates(root: Path, *, ctx: _BioContext | None = None) -> list[Path]:
    hits = []
    for path in _iter_files(root, ctx):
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
    canonical = [p for p in _iter_files(root, ctx) if p.name == "annotation_candidates.csv"]
    # Propagated network labels summarize the upstream hits. They are not an
    # independent library or a new comparison, even when their namespace is absent.
    hits = canonical + [p for p in hits if p.parent not in {c.parent for c in canonical}
                        and not (canonical and p.name == "enhanced_nodes.csv")]
    return sorted(hits, key=lambda p: (0 if "clean&add" in p.name else 1, *_rank_path(root, p, ctx)))


def _candidate_audit_status(root: Path, *, ctx: _BioContext | None = None) -> dict[str, str]:
    """Only an explicit ``verified``/``confirmed`` audit row upgrades a library hit."""
    status: dict[str, str] = {}
    for path in _iter_files(root, ctx):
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


def load_annotations(root: Path, *, ctx: _BioContext | None = None) -> tuple[dict[str, dict[str, Any]], list[str]]:
    annotations: dict[str, dict[str, Any]] = {}
    sources: list[str] = []
    audit = _candidate_audit_status(root, ctx=ctx)
    for path in _annotation_candidates(root, ctx=ctx):
        if path.name in {"result_candidates_long.csv", "result_conflicts.csv"}:
            continue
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
        details = _artifact_details(root, path, ctx)
        context = (details.get("contrast_id", ""), details.get("attempt_id", ""),
                   details.get("feature_namespace", ""))
        rel_src = _rel(root, path, ctx)
        resolutions = {}
        if path.name == "annotation_candidates.csv":
            from src.annotation_contracts import structure_identities, structure_resolution
            keys = structure_identities(df)
            resolutions = {str(fid): structure_resolution(values) for fid, values in keys.groupby(df[fcol])}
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
                "source": rel_src,
                "status": audit.get(fid, "unverified_library_match"),
                "contrast_id": context[0], "attempt_id": context[1],
                "feature_namespace": context[2],
                "annotation_context": context,
            }
            if fid in resolutions:
                identity, resolution = resolutions[fid]
                rec.update(inchikey=identity or "", structure_resolution=resolution,
                           chemical_class=_text(row.get("chemical_class")))
                if not identity:
                    rec.update(name="", kegg_id="", formula="", searchable=False, status="multiple_candidates")
            old = annotations.get(fid)
            old_context = (old or {}).get("annotation_context")
            if old is not None and old_context is not None and old_context != context:
                contexts = list(old.get("contexts") or [dict(old)])
                contexts.append(rec)
                old["contexts"] = contexts
                old["status"] = "multiple_contexts"
                old["searchable"] = False
                old["name"] = ""
                old["kegg_id"] = ""
                old["annotation_context"] = "multiple"
            elif old is None or (score or 0) > (old.get("score") or 0):
                rec["annotation_context"] = context
                annotations[fid] = rec
            used = True
        if used:
            sources.append(rel_src)
    # Consensus rows carry independent identities, scores and MSI evidence.
    # A selected legacy annotation must not conceal their unresolved conflict.
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    conflicts: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for path in _result_files(root, ("result_candidates_long.csv", "result_conflicts.csv"), ctx=ctx):
        frame = _read_csv(path)
        if frame is None or "feature_id" not in frame.columns:
            continue
        source = _rel(root, path, ctx)
        details = _artifact_details(root, path, ctx)
        for _, row in frame.iterrows():
            fid = _text(row["feature_id"])
            if not fid:
                continue
            evidence = {str(key): _text(value) for key, value in row.items()}
            row_ns = evidence.get("feature_namespace") or details.get("feature_namespace", "")
            rec_details = dict(details)
            if row_ns:
                rec_details["feature_namespace"] = row_ns
            record = {"evidence": evidence, "source": source, **rec_details}
            target = grouped if path.name == "result_candidates_long.csv" else conflicts
            target.setdefault((row_ns, fid), []).append(record)
        if not frame.empty:
            sources.append(source)
    by_fid: dict[str, list[dict[str, Any]]] = {}
    for (row_ns, fid), candidates in grouped.items():
        def evidence_group(record):
            return (record.get("feature_namespace") or record["evidence"].get("feature_namespace", ""),
                    record.get("contrast_id", ""), record.get("attempt_id", ""),
                    str(Path(record["source"]).parent))

        ns_conflicts = conflicts.get((row_ns, fid), [])
        for candidate in candidates:
            candidate["conflicts"] = [conflict for conflict in ns_conflicts
                                      if evidence_group(conflict) == evidence_group(candidate)]
        evidence = candidates[0]["evidence"]
        ambiguous = len(candidates) > 1 or bool(ns_conflicts)
        names = list(evidence)
        name_col = _pick(names, _NAME_COLS)
        name = evidence.get(name_col, "") if not ambiguous else ""
        kegg = evidence.get(_pick(names, _KEGG_COLS), "") if not ambiguous else ""
        contrast_id = candidates[0].get("contrast_id", "")
        attempt_id = candidates[0].get("attempt_id", "")
        ann_rec = {
            "feature_id": fid, "name": name, "searchable": not ambiguous and _usable_name(name, ""),
            "inchikey": evidence.get(_pick(names, _INCHIKEY_COLS), "") if not ambiguous else "",
            "kegg_id": kegg if _KEGG_CPD.match(kegg) else "",
            "formula": evidence.get(_pick(names, _FORMULA_COLS), "") if not ambiguous else "",
            "score": None, "source": candidates[0]["source"],
            "status": "conflicting_candidates" if ns_conflicts else "multiple_candidates" if ambiguous else "unverified_consensus_candidate",
            "candidates": candidates, "conflicts": ns_conflicts,
            "contrast_id": contrast_id, "attempt_id": attempt_id, "feature_namespace": row_ns,
            "annotation_context": (contrast_id, attempt_id, row_ns or "consensus"),
        }
        by_fid.setdefault(fid, []).append(ann_rec)
    for fid, ns_records in by_fid.items():
        if len(ns_records) == 1:
            annotations[fid] = ns_records[0]
        else:
            annotations[fid] = {
                "feature_id": fid, "name": "", "searchable": False,
                "inchikey": "", "kegg_id": "", "formula": "",
                "score": None, "source": ns_records[0]["source"],
                "status": "multiple_contexts",
                "candidates": [c for rec in ns_records for c in rec.get("candidates", [])],
                "conflicts": [c for rec in ns_records for c in rec.get("conflicts", [])],
                "contexts": ns_records,
                "annotation_context": "multiple",
            }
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
def load_enrichment(root: Path, *, ctx: _BioContext | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    rows: list[dict[str, Any]] = []
    sources: list[str] = []
    names = kegg_pathway_names()
    result_names = tuple(dict.fromkeys((*PATHWAY_RESULT_NAMES, *_LEGACY_PATHWAY_RESULT_NAMES)))
    for result_path in _result_files(root, result_names, ctx=ctx):
        df = _read_csv(result_path)
        rel = _rel(root, result_path, ctx)
        sources.append(rel)
        if df is None:
            continue
        cols = list(df.columns)
        idc = _pick(cols, ("ID", "pathway", "pathway_id", "Description", "pathway_name", "name"))
        desc = _pick(cols, ("Description", "pathway_name", "name"))
        pv = _pick(cols, ("pvalue", "p_value", "pval", "p-value", "Raw p", "raw_p"))
        padj = _pick(cols, ("p.adjust", "padj", "fdr", "qvalue", "adjusted_pvalue", "holm_p"))
        hits = _pick(cols, ("geneID", "compounds", "overlap_empirical_compounds", "overlap_features (id)"))
        count = _pick(cols, ("Count", "hits", "overlap_size"))
        ratio = _pick(cols, ("GeneRatio", "overlap_ratio"))
        # The official mummichog table exports its empirical adjusted P as p-value.
        if result_path.name == "enrichment_analysis_mummichog_result.csv" and "p-value" in cols:
            pv = None
            padj = "p-value"
        feature_hits = _pick(cols, ("overlap_features", "features"))
        outcome = _pathway_outcome(result_path, df)
        summary_path = result_path.with_name(result_path.name.replace("_result.csv", "_summary.txt"))
        try:
            summary_text = summary_path.read_text(encoding="utf-8") if summary_path.is_file() else ""
        except OSError:
            summary_text = ""
        degenerate_run = bool(re.search(r"\bdegenerate[=:]\s*(?:true|yes|1)\b", summary_text, re.I))
        details = _artifact_details(root, result_path, ctx)
        for _, record in df.iterrows():
            pid = normalize_pathway_id(_text(record[idc]) if idc else "")
            if not pid:
                continue
            label = _text(record[desc]) if desc else ""
            if not label or label == pid or _KEGG_MAP.match(label):
                label = names.get(pid, "")
            if hits:
                compounds = [value for value in re.split(r"[/;,\s]+", _text(record[hits])) if value]
            else:
                compounds = []
            ratio_value = _text(record[ratio]) if ratio else ""
            if not ratio_value and "overlap_size" in cols and "pathway_size" in cols:
                ratio_value = f"{_text(record['overlap_size'])}/{_text(record['pathway_size'])}"
            rows.append({
                "pathway_id": pid,
                "name": label,
                "pvalue": _num(record[pv]) if pv else None,
                "padj": _num(record[padj]) if padj else None,
                "ratio": ratio_value,
                "hit_count": _num(record[count]) if count else None,
                "degenerate": degenerate_run or (
                    "degenerate" in cols and _text(record["degenerate"]).casefold() in {"true", "yes", "1"}),
                "degeneracy_reason": _text(record["degeneracy_reason"]) if "degeneracy_reason" in cols else "",
                "compounds": compounds,
                "features": [value for value in re.split(r"[/;,\s]+", _text(record[feature_hits])) if value]
                if feature_hits else [],
                "method": outcome["method"],
                "source": rel,
                "contrast_id": details.get("contrast_id", ""),
                "attempt_id": details.get("attempt_id", ""),
            })
    return rows, sources


def load_pathway_graphs(root: Path, *, ctx: _BioContext | None = None) -> list[dict[str, Any]]:
    """Read current graph results separately from enrichment significance."""
    names = ("pathway_topology_result.csv", "pathway_network_result.csv")
    current = set(_iter_files(root, ctx))
    graphs = []
    numeric = {"impact", "mapping_coverage", "input_unique_features", "input_unique_compounds",
               "mapped_unique_compounds", "hit_unique_compounds", "hit_mapped_compounds"}
    identity = ("role", "method", "status", "species", "pathway_id", "release",
                "centrality_definition", "impact_status", "archive_sha256", "member_sha256")
    for path in _result_files(root, names, ctx=ctx):
        role = path.name.removesuffix("_result.csv")
        audit_path = path.with_name(role + "_audit.json")
        graph = {"role": role, "source": _rel(root, path, ctx),
                 "audit_source": _rel(root, audit_path, ctx), **_artifact_details(root, path, ctx),
                 "status": "unverified", "impact": None, "flux_inference": False}
        try:
            frame = _read_csv(path)
            if frame is None or len(frame) != 1:
                raise ValueError("Graph result must contain exactly one pathway row")
            row = frame.iloc[0]
            if audit_path not in current:
                raise ValueError("Current graph audit is missing")
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
            if not isinstance(audit, dict):
                raise ValueError("Graph audit is not an object")
            for key in (*identity, *sorted(numeric)):
                if key not in frame.columns or key not in audit:
                    raise ValueError(f"Graph evidence missing {key}")
                if key in numeric:
                    actual, expected = _num(row[key]), _num(audit[key])
                    equal = actual is expected if actual is None or expected is None else math.isclose(
                        actual, expected, rel_tol=1e-12, abs_tol=1e-15)
                else:
                    equal = _text(row[key]) == _text(audit[key])
                if not equal:
                    raise ValueError(f"Graph CSV/audit disagree on {key}")
            if audit["role"] != role or audit["status"] not in {"computed", "no_hit", "undefined_impact"}:
                raise ValueError("Unsupported graph role or status")
            if audit.get("flux_inference") is not False or audit.get("pvalue_computed") is not False:
                raise ValueError("Graph evidence must declare its flux/significance boundaries")
            if not all(re.fullmatch(r"[a-f0-9]{64}", str(audit[key]))
                       for key in ("archive_sha256", "member_sha256")):
                raise ValueError("Graph resource digests are missing or invalid")
            impact = _num(audit["impact"])
            if audit["impact_status"] == "computed":
                if role != "pathway_topology" or impact is None or not 0 <= impact <= 1:
                    raise ValueError("Invalid topology impact")
            elif impact is not None:
                raise ValueError("Undefined or network impact must remain absent")
            graph.update({key: audit[key] for key in identity})
            graph.update({key: _num(audit[key]) for key in numeric})
            graph.update({key: audit.get(key) for key in (
                "direction_semantics", "projection", "impact_definition", "resource_id",
                "license", "source_url", "manifest_readiness")})
            graph["reason"] = ""
        except (OSError, ValueError, TypeError, KeyError) as exc:
            graph.update(status="unverified", impact=None, reason=str(exc))
        graphs.append(graph)
    return graphs


def pathway_graph_text(graph: dict[str, Any]) -> str:
    """A citable graph observation with its scientific interpretation boundary."""
    text = (f"比较 {graph.get('contrast_id') or '未声明'}；"
            f"{graph.get('pathway_id') or '未核验通路'}；"
            f"{graph.get('method') or graph['role']}；状态 {graph['status']}")
    if graph["status"] == "unverified":
        return text + f"；{graph.get('reason', '')}；不提供已核验 impact 或生物学结论。"
    return (text + f"；impact {_fmt(graph.get('impact'))}（{graph.get('impact_status')}）"
            f"；centrality {graph.get('centrality_definition') or '未计算'}"
            f"；映射比例 {_fmt(graph.get('mapping_coverage'))}"
            f"；{graph.get('species')}，release {graph.get('release')}"
            f"；模型反应方向不能推断样本 flux；未计算富集显著性。")


def load_enrichment_outcomes(root: Path, *, ctx: _BioContext | None = None) -> list[dict[str, Any]]:
    """Report each current enrichment result's recorded state without inferring from an empty CSV."""
    outcomes = []
    result_names = tuple(dict.fromkeys((*PATHWAY_RESULT_NAMES, *_LEGACY_PATHWAY_RESULT_NAMES)))
    for path in _result_files(root, result_names, ctx=ctx):
        df = _read_csv(path)
        outcome = _pathway_outcome(path, df)
        outcome.update(_artifact_details(root, path, ctx))
        outcome["source"] = _rel(root, path, ctx)
        outcome["summary_source"] = _rel(root, Path(outcome["summary_source"]), ctx) if outcome["summary_source"] else ""
        outcomes.append(outcome)
    return outcomes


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


def _direction(rec: dict[str, Any], means: dict[str, float] | None) -> str:
    if means and len(means) == 2:
        ordered = sorted(means.items(), key=lambda kv: kv[1], reverse=True)
        return f"{ordered[0][0]} 组均值高于 {ordered[1][0]} 组"
    fc = rec.get("log2fc")
    if fc is None:
        return ""
    # Group order alone does not establish the numerator of this feature's ratio.
    return f"log2FC={_fmt(fc, 2)}（对比方向未声明）"


def _record_context(record: dict[str, Any]) -> tuple[str, str, str]:
    return tuple(str(record.get(key) or "") for key in ("contrast_id", "attempt_id", "feature_namespace"))


def _annotation_context(record: dict[str, Any]) -> tuple[str, str, str]:
    context = record.get("annotation_context")
    if isinstance(context, (tuple, list)) and len(context) == 3:
        return tuple(str(value or "") for value in context)
    return tuple(str(record.get(key) or "") for key in ("contrast_id", "attempt_id", "feature_namespace"))


def _annotation_for_record(annotations: dict[str, dict[str, Any]], record: dict[str, Any]) -> dict[str, Any] | None:
    """Select an annotation only when feature_namespace and declared contrast match the statistic."""
    annotation = annotations.get(record.get("feature_id"))
    if annotation is None:
        return None
    target_contrast, _target_attempt, target_ns = _record_context(record)
    contexts = annotation.get("contexts") or [annotation]
    exact = [
        item for item in contexts
        if _annotation_context(item)[2] == target_ns
        and (not _annotation_context(item)[0] or _annotation_context(item)[0] == target_contrast)
        and (_annotation_context(item)[0] == target_contrast or _annotation_context(item)[2] != "")
    ]
    if exact:
        same_contrast = [item for item in exact if _annotation_context(item)[0] == target_contrast]
        if len(same_contrast) == 1:
            return same_contrast[0]
        if len(exact) == 1:
            return exact[0]
    unscoped_consensus = [
        item for item in contexts
        if _annotation_context(item) == ("", "", "consensus")
    ]
    if unscoped_consensus and len(contexts) == 1:
        return unscoped_consensus[0]
    generic = [item for item in contexts if _annotation_context(item) == ("", "", "")]
    if generic:
        return generic[0]
    if not any((target_contrast, target_ns)) and len(contexts) == 1:
        return contexts[0]
    return None


def _lookup_group_summary(
    group_map: dict[Any, dict[str, Any]],
    context: tuple[str, str, str],
    fid: str,
) -> dict[str, Any] | None:
    contrast_id, _attempt_id, feature_namespace = context
    for key in ((feature_namespace, contrast_id, fid), (feature_namespace, "", fid)):
        if key in group_map:
            return group_map[key]
    if not feature_namespace and fid in group_map:
        return group_map[fid]
    return None


def build_bio_targets(
    results_dir: str | Path,
    *,
    metadata_csv: str | Path | None = None,
    snapshot: dict[str, Any] | None = None,
    inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Collect deterministic, citable result facts (R*) for biological interpretation."""
    root = Path(results_dir)
    ctx = _BioContext(root, inventory=inventory)
    if snapshot is None:
        try:
            snapshot = load_report_facts(root)
        except (FileNotFoundError, ValueError):
            # Standalone evidence assembly may run before a C delivery exists.
            # The formal runner passes its bound snapshot explicitly. Keeping an
            # empty snapshot here preserves B-derived facts without inventing a
            # report or reading an unrelated historical directory.
            snapshot = {}
    stats, stat_sources, statistics_status = _load_stats(root, ctx=ctx)
    preferred_contrasts = {r.get("contrast_id") for r in stats.values() if r.get("contrast_id")}
    mappings = {}
    catalog = {item["id"]: item for item in ctx.by_path.values() if "id" in item}
    for record in [*snapshot.get("models", []), *snapshot.get("statistics", [])]:
        if record.get("group_mapping") and record.get("contrast_id"):
            table = record.get("scores") or (record.get("sources") or [None])[0]
            namespace = catalog.get(table, {}).get("namespace")
            if namespace:
                key = (namespace, record["contrast_id"])
                design = record.get("sample_groups") or {}
                if mappings.setdefault(key, design) != design:
                    raise ValueError("模型与统计样本分组不一致")
    means, means_source, group_meta = _group_means(root, metadata_csv, ctx=ctx,
                                                   preferred_contrasts=preferred_contrasts, mappings=mappings)
    annotations, ann_sources = load_annotations(root, ctx=ctx)
    pathways, enr_sources = load_enrichment(root, ctx=ctx)
    enrichment_outcomes = load_enrichment_outcomes(root, ctx=ctx)
    pathway_graphs = load_pathway_graphs(root, ctx=ctx)
    cpd_paths = kegg_compound_pathways()
    path_names = kegg_pathway_names()

    facts: list[dict[str, Any]] = []

    def add(kind: str, text: str, source: str, **extra: Any) -> str:
        rid = f"R{len(facts) + 1}"
        facts.append({"id": rid, "kind": kind, "text": text, "source": source, **extra})
        return rid

    design = list(design_records(snapshot))
    for record in design:
        add("design", **record)

    records_by_context: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for record in stats.values():
        records_by_context.setdefault(_record_context(record), []).append(record)
    for context, context_records in records_by_context.items():
        ranked_context = sorted(
            context_records,
            key=lambda r: (-(r.get("vip") or 0), -(abs(r.get("log2fc") or 0))),
        )
        top = [r for r in ranked_context if r.get("vip") is not None][:TOP_PATTERN_N]
        if top and means:
            tally: dict[str, int] = {}
            for rec in top:
                summary = _lookup_group_summary(means, context, rec["feature_id"])
                m = summary["means"] if summary else None
                if m and len(m) == 2:
                    g = max(m.items(), key=lambda kv: kv[1])[0]
                    tally[g] = tally.get(g, 0) + 1
            if tally:
                parts = "，".join(f"{g} {n} 个" for g, n in sorted(tally.items(), key=lambda kv: -kv[1]))
                label = f"比较 {context[0]}；" if context[0] else ""
                add(
                    "pattern",
                    f"{label}VIP 前 {len(top)} 个特征里，组均值最高落在：{parts}。"
                    "这只说明这些特征的最高组均值所在组，不表示该组整体丰度更高，也不表示加工阶段或环境条件不同。",
                    means_source,
                    n=len(top),
                    tally=tally,
                    contrast_id=context[0],
                    attempt_id=context[1],
                    feature_namespace=context[2],
                )

    features: list[dict[str, Any]] = []
    annotated_ranked: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for context in sorted(records_by_context):
        ranked_context = sorted(
            records_by_context[context],
            key=lambda r: (-(r.get("vip") or 0), -(abs(r.get("log2fc") or 0))),
        )
        for record in ranked_context:
            annotation = _annotation_for_record(annotations, record)
            if annotation is not None:
                annotated_ranked.append((record, annotation))
    matched_feature_ids = {record["feature_id"] for record, _ in annotated_ranked}
    for fid, ann in annotations.items():
        if fid not in matched_feature_ids:
            annotated_ranked.append((
                {"feature_id": fid, "contrast_id": ann.get("contrast_id", ""),
                 "attempt_id": ann.get("attempt_id", ""), "feature_namespace": ann.get("feature_namespace", "")},
                ann,
            ))
    from itertools import zip_longest

    objective = str(snapshot.get("objective") or "").casefold()
    def by_focus(pair):
        rec, ann = pair
        terms = (ann.get("name"), ann.get("chemical_class"), rec["feature_id"])
        return not any(term and str(term).casefold() in objective for term in terms)

    def profile(pair):
        rec, _ = pair
        summary = _lookup_group_summary(means, _record_context(rec), rec["feature_id"])
        values = summary["means"] if summary else {}
        return max(values, key=values.get) if values else ""

    # Interleave distinct measured patterns with statistical and spectral evidence.
    buckets = {}
    for pair in annotated_ranked:
        buckets.setdefault(profile(pair), []).append(pair)
    patterns = [p for batch in zip_longest(*buckets.values()) for p in batch if p]
    focused = [p for p in annotated_ranked if not by_focus(p)]
    spectral = sorted(annotated_ranked, key=lambda p: (not p[1].get("inchikey"), -(p[1].get("score") or 0)))
    statistical = sorted(annotated_ranked, key=lambda p: p[0]["padj"] if p[0].get("padj") is not None else 1)
    ranked = [p for batch in zip_longest(annotated_ranked, statistical, spectral, patterns) for p in batch if p]
    annotated_ranked = focused + sorted(ranked, key=lambda p: p[0].get("selected") is not True)
    by_task = {}
    for rec, ann in annotated_ranked:
        if matched_feature_ids and not rec.get("source") and by_focus((rec, ann)):
            continue
        context = _record_context(rec)
        by_task.setdefault(context, {}).setdefault(rec["feature_id"], (rec, ann))
    balanced = zip_longest(*(items.values() for items in by_task.values()))
    for rec, ann in (pair for batch in balanced for pair in batch if pair):
        fid = rec["feature_id"]
        context = _record_context(rec)
        if len(features) >= MAX_FEATURE_FACTS:
            break
        group_summary = _lookup_group_summary(means, context, fid)
        feat_means = group_summary["means"] if group_summary else None
        direction = _direction(rec, feat_means)
        status_label = {
            "verified": "审计已核验",
            "rejected": "审计已拒绝",
            "ms1_kegg_putative": "仅 KEGG 质量/分子式推定，无谱图匹配",
        }.get(ann["status"], "谱库候选，未核验")
        parts = [f"{fid}"]
        if rec.get("mz") is not None:
            parts.append(f"m/z {_fmt(rec['mz'], 4)}")
        label = ann["name"] or ann["kegg_id"] or "多项候选（详见独立候选证据）"
        if ann["name"] and ann["kegg_id"]:
            label = f"{ann['name']}（KEGG {ann['kegg_id']}）"
        bits = [f"注释候选 {label}（{status_label}"
                + (f"，score {_fmt(ann['score'], 3)}" if ann.get("score") is not None else "") + "）"]
        if rec.get("selected") is not True:
            bits.append("描述性观察，未核实为联合入选特征")
        if rec.get("vip") is not None:
            bits.append(f"VIP {_fmt(rec['vip'], 2)}")
        if direction:
            bits.append(direction)
        if rec.get("padj") is not None:
            bits.append(f"padj {_fmt(rec['padj'])}")
        kegg_paths = [p for p in cpd_paths.get(ann["kegg_id"], []) if p.startswith("map")] if ann["kegg_id"] else []
        contrast_id, attempt_id, feature_namespace = context
        prefix = f"比较 {contrast_id}；" if contrast_id else ""
        rid = add(
            "feature", prefix + " ".join(parts) + "：" + "；".join(bits),
            rec.get("source") or ann["source"], feature_id=fid,
            contrast_id=contrast_id, attempt_id=attempt_id,
            feature_namespace=feature_namespace,
            annotation_source=ann.get("source", ""),
        )
        feat_item = {
            **{k: rec.get(k) for k in ("feature_id", "mz", "rt", "vip", "log2fc", "pvalue", "padj",
                                      "contrast_id", "attempt_id", "feature_namespace", "source")},
            "direction": direction, "selected": rec.get("selected"),
            "annotation": ann,
            "kegg_pathways": kegg_paths[:15],
            "result_ref": rid,
        }
        if group_summary:
            feat_item["group_means"] = group_summary["means"]
            feat_item["group_n"] = group_summary["n"]
            feat_item["group_scale"] = group_summary["scale"]
            feat_item["group_means_source"] = group_summary["source"]
        features.append(feat_item)
        for candidate in ann.get("candidates") or []:
            evidence = candidate["evidence"]
            label = evidence.get("compound_name") or evidence.get("inchikey") or "未命名候选"
            msi = {key: value for key, value in evidence.items() if _key(key) in {"msi", "msi_level", "msi_status"}}
            candidate["result_ref"] = add(
                "annotation_candidate",
                f"特征 {fid}；比较 {candidate.get('contrast_id') or '未声明'}；"
                f"候选 {label}；工具 {evidence.get('tool', '未声明')}；"
                f"原始 MSI {json.dumps(msi, ensure_ascii=False)}；"
                f"冲突记录 {len(candidate.get('conflicts') or [])}；各工具分数单独保留，MSI 未重新升级。"
                f"原始证据 {json.dumps(evidence, ensure_ascii=False)}",
                candidate["source"], feature_id=fid,
                feature_namespace=evidence.get("feature_namespace", ""),
                contrast_id=candidate.get("contrast_id", ""),
                attempt_id=candidate.get("attempt_id", ""),
            )

    entities: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}
    kegg_names = kegg_compound_names()
    # Library hits that also carry a KEGG compound ID are preferred as biological metabolites.
    entity_order = sorted(
        features,
        key=lambda f: (
            by_focus((f, f["annotation"])), not f["annotation"].get("kegg_id"),
            -(f["annotation"].get("score") or 0),
            -(f.get("vip") or 0),
        ),
    )
    for feat in entity_order:
        ann = feat["annotation"]
        if ann["status"] == "rejected" or not ann.get("searchable"):
            continue
        key = ann.get("inchikey") or (ann["name"].casefold(), feat["feature_id"])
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

    grouped_pathways: dict[str, list[dict[str, Any]]] = {}
    for pathway in pathways:
        group = pathway.get("contrast_id") or str(Path(pathway["source"]).parent)
        grouped_pathways.setdefault(group, []).append(pathway)
    picked = []
    pathway_comparisons = []
    for group, records in grouped_pathways.items():
        ordered = sorted(records, key=_sig)
        selected = ordered[:MAX_PATHWAYS * 2]
        for item in selected:
            item["program_significant"] = not item.get("degenerate", False) and _sig(item) < 0.05
        picked.extend(selected)
        pathway_comparisons.append({
            "contrast_id": records[0].get("contrast_id", ""),
            "result_group": group,
            "pathways_total": len(records),
            "selected_pathways": len(selected),
            "program_significant_pathways": sum(bool(item.get("program_significant")) for item in selected),
            "methods": sorted({p["method"] for p in records}),
        })
    for p in picked:
        p["category"] = pathway_category(p["pathway_id"])
        label = p["name"] or "（通路名缺失）"
        cpd_label = []
        for c in p["compounds"][:8]:
            names = kegg_names.get(c)
            cpd_label.append(f"{c} {names[0]}" if names else c)
        p["result_ref"] = add(
            "pathway",
            (f"比较 {p['contrast_id']}；" if p.get("contrast_id") else "")
            + f"{p['pathway_id']} {label}［{_CATEGORY_LABEL.get(p['category'], p['category'])}］：命中 {p['ratio'] or p.get('hit_count') or len(p['compounds'])}，"
            f"p {_fmt(p.get('pvalue'))}，校正 p {_fmt(p.get('padj'))}（{p['method']}）"
            + ("；置换分布退化，不能判为显著" if p.get("degenerate") else "")
            + (f"；命中化合物 {', '.join(cpd_label)}" if cpd_label else ""),
            p["source"],
            pathway_id=p["pathway_id"],
            category=p["category"],
            contrast_id=p.get("contrast_id", ""),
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

    for graph in pathway_graphs:
        graph["result_ref"] = add("pathway_graph", pathway_graph_text(graph), graph["source"],
                                  audit_source=graph["audit_source"],
                                  contrast_id=graph.get("contrast_id", ""))

    stages = _stage_status(root)
    identity_status = "annotated" if any(e["kind"] == "compound" for e in entities) else "no_identity"
    gap = None
    if identity_status == "no_identity":
        relevant = [s for s in stages if re.search(
            r"annot|library|match|enrich|pathway|network|fbmn|differential", s["stage"], re.I)]
        missing = []
        if not annotations:
            missing.append("MS2 谱库匹配（化合物身份）")
        if not pathways and not enrichment_outcomes:
            missing.append("通路富集分析")
        elif not pathways and any(item["status"] == "blocked" for item in enrichment_outcomes):
            missing.append("通路分析因数据或资源条件受阻")
        gap = {
            "reason": "结果目录中没有可用的化合物注释" if not annotations else "注释候选均不可用于检索（名称缺失或为编号）",
            "missing_analyses": missing,
            "pathway_outcomes": enrichment_outcomes,
            "b_stages": relevant,
            "annotations_seen": len(annotations),
        }
        add("identity_gap", gap["reason"] + "；" + "；".join(
            f"{s['stage']}={s['status']}" for s in relevant) if relevant else gap["reason"], "agent_b_receipt.json")

    return {
        "results_dir": str(root),
        "identity_status": identity_status,
        "objective": snapshot.get("objective") or snapshot.get("plan_goal") or "",
        "design": design,
        "features": features,
        "feature_scope": {"shown": len(features), "population": snapshot.get("annotations", []),
                          "basis": "Illustrative subset by stated focus, selection, VIP, adjusted P, spectral evidence and group maxima. Use population counts only for coverage."},
        "entities": entities,
        "pathways": picked,
        "pathways_total": len(pathways),
        "pathway_comparisons": pathway_comparisons,
        "statistics_status": statistics_status,
        "grouping_status": {
            "status": "conflict" if group_meta.get("conflict") and not means else ("present" if means else "unknown"),
            "source": means_source,
            "scale": group_meta.get("scale", ""),
            "reason": (
                group_meta["conflict"]["reason"]
                if group_meta.get("conflict") and not means
                else ("" if means else "没有明确 metadata 映射，未根据样本名猜测分组方向")
            ),
        },
        "grouping_conflict": group_meta.get("conflict"),
        "enrichment_outcomes": enrichment_outcomes,
        "pathway_graphs": pathway_graphs,
        "result_facts": facts,
        "identity_gap": gap,
        "stats_sources": stat_sources,
        "annotation_sources": ann_sources,
        "annotation_candidates": [candidate for ann in annotations.values() for candidate in ann.get("candidates", [])],
        "annotation_conflicts": (
            [conflict for ann in annotations.values() for conflict in ann.get("conflicts", [])]
            + [{"feature_id": ann["feature_id"], "reason": "same feature ID in distinct annotation contexts; check comparison, attempt and namespace",
                "contexts": ann.get("contexts", [])}
               for ann in annotations.values() if ann.get("status") == "multiple_contexts"]
        ),
        "enrichment_sources": enr_sources,
        "kegg_tables": {
            "pathway_names": len(path_names),
            "compound_names": len(kegg_names),
            "compound_pathways": len(cpd_paths),
        },
    }


__all__ = ["build_bio_targets", "find_result_file", "kegg_pathway_names", "kegg_compound_names",
           "kegg_compound_pathways", "load_annotations", "load_enrichment", "load_enrichment_outcomes",
           "load_pathway_graphs", "pathway_graph_text"]
