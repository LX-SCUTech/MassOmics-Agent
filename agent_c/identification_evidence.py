"""M04 figures from recorded classifications, assessments and measured spectra."""

from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from src.annotation_contracts import normalize_annotations
from src.table_contracts import read_table, table_sha256
from .scientific_plot_data import _find_col as column

KINDS = {
    "chemical_composition": (
        "Recorded chemical class composition",
        "M04 · 化学分类组成",
        "已有分类及其来源支持何种组成？",
    ),
    "msms_mirror": ("Measured / reference MS/MS mirror", "M04 · MS/MS 镜像", "实测谱与所选参考谱哪些碎片匹配？"),
    "msi_distribution": ("Recorded MSI assessment distribution", "M04 · MSI 等级", "已评定等级及未评定特征各占多少？"),
    "identification_network": (
        "Spectral similarity molecular network",
        "M04 · 分子网络",
        "真实谱相似网络的家族和未注释节点如何分布？",
    ),
}
SOURCES = {
    "family_similarity": ("fbmn_nodes.csv", "network_nodes.csv"),
    "chemical_composition": (
        "feature_annotations.csv",
        "enhanced_nodes.csv",
        "chemical_class_annotations.csv",
        "differential_feature_table_library_match_clean&add.csv",
        "differential_feature_table_library_match.csv",
        "library_matches_all.csv",
        "library_match_cosine_result.csv",
    ),
    "msms_mirror": ("msms_mirror_pairs.csv",),
    "msi_distribution": (
        "msi_assessment.csv",
        "differential_feature_table_library_match_clean&add.csv",
        "differential_feature_table_library_match.csv",
        "library_matches_all.csv",
        "library_match_cosine_result.csv",
    ),
    "identification_network": ("fbmn_nodes.csv", "network_nodes.csv"),
}


def read_frame(path, *, max_rows=200000, text_columns=()):
    if path.stat().st_size > 128 * 1024**2:
        raise ValueError("证据表过大，请选择已保存的数据视图")
    text_columns = ("node_id",) if path.name == "network_layout.csv" else text_columns
    frame = read_table(path, nrows=max_rows + 1, text_columns=text_columns)
    if len(frame) > max_rows:
        raise ValueError(f"证据表超过 {max_rows} 行，请选择已保存的数据视图")
    return frame


def choose_table(paths, names):
    """Only consider the supplied artifacts, in display preference order."""
    for name in names:
        matches = sorted(p for p in paths if p.name == name)
        if len(matches) > 1 and len({table_sha256(p) for p in matches}) > 1:
            raise ValueError(f"{name} 有多个来源，请指定分析步骤")
        if matches:
            return matches[0]
    return None


def selected_ids(config, available, limit):
    ids = list(dict.fromkeys(map(str, available)))
    requested = config.get("feature_ids")
    if requested is None:
        return ids[:limit]
    if not isinstance(requested, list) or not 1 <= len(requested) <= 20:
        raise ValueError("须指定 1 至 20 个特征编号")
    requested = list(map(str, requested))
    if len(set(requested)) != len(requested) or not set(requested).issubset(ids):
        raise ValueError("指定的特征缺失或重复，不能自动替换")
    return requested


def _table(paths, kind):
    names = SOURCES[kind]
    path = choose_table(paths, names)
    if path is None:
        raise ValueError("需要当前生产步骤的 " + " / ".join(names))
    return path, read_frame(path)


def _require(frame, fields):
    if not set(fields) <= set(frame):
        raise ValueError("缺少 M04 证据字段：" + ", ".join(sorted(set(fields) - set(frame))))
    if frame.empty:
        raise ValueError("当前证据表没有记录，不能将无匹配伪装成鉴定成功")


def _truth(value):
    return str(value).strip().casefold() in {"true", "1", "yes"}


def _independent_properties(value):
    aliases = {
        "rt": "rt",
        "retention_time": "rt",
        "retention time": "rt",
        "ri": "ri",
        "retention_index": "ri",
        "msms": "msms",
        "ms/ms": "msms",
        "ms2": "msms",
        "accurate_mass": "ms1",
        "exact_mass": "ms1",
        "mz": "ms1",
        "ms1": "ms1",
        "ccs": "ccs",
        "ion_mobility": "ccs",
        "nmr": "nmr",
    }
    return {aliases[v.strip().casefold()] for v in str(value).split(";") if v.strip().casefold() in aliases}


def _check_pairs(row, spectra, options):
    from src.tools.shared.peak_matching import _greedy_one_to_one, _match_candidates

    mz_power, intensity_power, shifted = options
    weights = []
    for peaks in spectra:
        w = np.array([m ** mz_power * v ** intensity_power if v > 0 else 0 for m, v in peaks])
        norm = np.linalg.norm(w)
        if not np.isfinite(norm) or norm == 0:
            raise ValueError("镜像谱峰权重无效")
        weights.append(w / norm)
    shifts = [0.0]
    if shifted:
        delta = row.query_precursor_mz - row.ref_precursor_mz
        if abs(delta) > row.mz_tol_da:
            shifts.append(delta)
    pairs = _greedy_one_to_one(_match_candidates(*spectra, row.mz_tol_da, *weights, shifts))
    saved = json.loads(row.matched_pairs_json)
    if not isinstance(saved, list) or any(
        not isinstance(p, list) or len(p) != 2 or any(type(i) is not int for i in p) for p in saved
    ):
        raise ValueError("镜像谱匹配峰索引格式错误")
    score = sum(weights[0][i] * weights[1][j] for i, j in pairs)
    if sorted(map(tuple, saved)) != sorted(pairs) or abs(row.cosine_score - score) > 1e-5:
        raise ValueError("保存的余弦分数或匹配碎片与真实谱对不一致，拒绝展示")


def make_view(kind, paths, config, *, related_paths=()):
    path, frame = _table(paths, kind)
    sources, notes = [path], []
    candidates_only = path.name in {
        "differential_feature_table_library_match_clean&add.csv",
        "differential_feature_table_library_match.csv",
        "library_matches_all.csv",
        "library_match_cosine_result.csv",
    }
    if candidates_only:
        frame = normalize_annotations(frame)
    if kind == "family_similarity":
        _require(frame, ["feature_id", "molecular_family"])
        if frame.feature_id.isna().any() or frame.feature_id.duplicated().any():
            raise ValueError("Family nodes must have unique feature IDs")
        edge_path = path.with_name(path.name.replace("_nodes.csv", "_edges.csv"))
        if edge_path not in paths:
            raise ValueError("Family similarity requires edges from the same producer")
        edges = read_frame(edge_path)
        _require(edges, ["source", "target", "cosine"])
        weights = pd.to_numeric(edges.cosine, errors="raise")
        if not np.isfinite(weights).all() or not weights.between(0, 1).all():
            raise ValueError("Cosine similarities must be finite in [0,1]")
        edges = edges.assign(cosine=weights)
        members = frame.set_index(frame.feature_id.astype(str)).molecular_family
        source = edges.source.astype(str).map(members)
        target = edges.target.astype(str).map(members)
        within = source.notna() & source.eq(target) & edges.source.astype(str).ne(edges.target.astype(str))
        averages = edges.loc[within, "cosine"].groupby(source[within]).mean()
        sizes = members.value_counts()
        view = pd.DataFrame({"family": averages.index.astype(str), "size": sizes.loc[averages.index].to_numpy(),
                             "mean_cosine": averages.to_numpy()})
        if view.empty:
            raise ValueError("No non-singleton families with recorded within-family edges")
        view = view.sort_values(["size", "family"], ascending=[False, True])
        from agent_c.family_panel import annotate

        sources.append(edge_path)
        # Only the handoff caller can establish links to other producers.
        related = set(related_paths)
        inputs = [p for p in paths if p.parent == path.parent or p in related]
        view = annotate(view, frame, inputs, sources, notes, config)
        notes.append(f"Showing {len(view)} families by {view.family_order.iloc[0]}. Mean cosine uses recorded within-family edges only. Singletons excluded.")
        return view, sources, notes
    _require(frame, ["feature_id"])
    if frame.feature_id.isna().any() or frame.feature_id.astype(str).str.strip().eq("").any():
        raise ValueError("特征身份必须明确，不将缺失 ID 当成化合物")
    frame["feature_id"] = frame.feature_id.astype(str)
    if kind == "msi_distribution" and candidates_only:
        frame = (
            frame[["feature_id"]]
            .drop_duplicates()
            .assign(msi_level="", assessment_status="unassessed", evidence_reference="Candidate table only")
        )
        notes.append("候选表仅用于定义记录特征范围，全部保持未评定，未列入该表的特征不进入分母。")
    if kind == "chemical_composition" and candidates_only:
        if config.get("classification_method") != "heuristic":
            raise ValueError("候选表没有数据库分类，需明确 classification_method=heuristic 或提供真实分类表")
        from src.tools.identification._molecular_networking import _classify_compound

        names = column(frame, "compound_name", "match", "annotation")
        smiles = column(frame, "smiles", "ref_smiles")
        records = []
        for row in frame.to_dict("records"):
            result, origin, conflict = _classify_compound(
                row.get(names) if names else None, row.get(smiles) if smiles else None
            )
            records.append(
                {
                    "feature_id": row["feature_id"],
                    "chemical_category": result["category"],
                    "classification_source": origin + "_heuristic",
                    "classification_ambiguous": conflict,
                }
            )
        frame = pd.DataFrame(records)
        config = {**config, "classification_level": "category"}
        notes.append("候选类别由本地名称/SMILES规则推断，不能作为在线数据库分类或提升结构鉴定等级。")
    if kind == "chemical_composition":
        level = config.get("classification_level", "class")
        if level not in {"class", "superclass", "subclass", "category"}:
            raise ValueError("classification_level 须为 class/superclass/subclass/category")
        category = column(frame, "chemical_" + level, level, "classyfire_" + level)
        origin = column(frame, "classification_source", "chemical_classification_source")
        if category is None or origin is None:
            raise ValueError("需要同级真实分类列及 classification_source，不能从候选名称假设 HMDB/ClassyFire 分类")
        records = []
        for identity, rows in frame.groupby("feature_id", sort=False):
            pairs = set(
                zip(rows[category].fillna("Unknown").astype(str), rows[origin].fillna("unrecorded").astype(str))
            )
            conflict = any(
                rows.get(c, pd.Series(dtype=object)).map(_truth).any()
                for c in ("classification_ambiguous", "classification_external_conflict")
            )
            cat, source = (
                next(iter(pairs)) if len(pairs) == 1 and not conflict else ("Unknown", "conflicting assignments")
            )
            if not cat.strip() or cat.casefold() in {"unknown", "unclassified", "nan"}:
                cat = "Unknown"
            if not source.strip() or source.casefold() == "unknown":
                source = "unrecorded"
            if cat != "Unknown" and source == "unrecorded":
                cat = "Unknown"
            records.append(
                {
                    "feature_id": identity,
                    "chemical_class": cat,
                    "classification_source": source,
                    "classification_level": level,
                }
            )
        frame = pd.DataFrame(records)
        if not frame.chemical_class.ne("Unknown").any():
            raise ValueError("没有可追溯的有效分类；全 Unknown 不能当作化学分类目的完成")
        notes.append(
            "每个特征仅计一次，分母包含未分类特征；统计的是特征而非去重后的已确证代谢物。分类层级：" + level + "。"
        )
        notes.append("分类按记录来源分别展示；名称/结构启发式与传播结果不称为 HMDB 或 ClassyFire 实测/在线分类。")
        notes.append(
            "百分比以每个来源内的唯一特征为分母；超过12类时保留主要类及Unknown，其余合并Other，仅影响展示，完整逐特征分类仍导出。"
        )
        notes.append(
            f"当前分类表共 {len(frame)} 个唯一特征，其中 Unknown {int(frame.chemical_class.eq('Unknown').sum())} 个。"
        )
        if frame.classification_source.nunique() > 12:
            raise ValueError("分类来源超过12种，请先提供有明确范围的分类表")
    elif kind == "msi_distribution":
        _require(frame, ["msi_level", "assessment_status", "evidence_reference"])
        records = []
        for identity, rows in frame.groupby("feature_id", sort=False):
            level = "Unassessed"
            reason = "No unique reviewed MSI assignment"
            assignments = rows[rows.assessment_status.astype(str).str.casefold().eq("reviewed")]
            parsed = assignments.msi_level.astype(str).str.extract(r"^(?:Level\s*)?([1-4])(?:\.0)?$", flags=re.I)[0]
            if len(assignments) and parsed.notna().all() and parsed.nunique() == 1:
                valid = (
                    assignments.evidence_reference.fillna("").astype(str).str.strip().ne("").all()
                    and "assessed_by" in assignments
                    and assignments.assessed_by.fillna("").astype(str).str.strip().ne("").all()
                )
                if parsed.iloc[0] == "1":
                    valid = valid and all(
                        c in assignments for c in ("standard_id", "same_conditions", "orthogonal_properties")
                    )
                    if valid:
                        valid = all(
                            str(r.standard_id).strip()
                            and pd.notna(r.standard_id)
                            and _truth(r.same_conditions)
                            and len(_independent_properties(r.orthogonal_properties)) >= 2
                            for r in assignments.itertuples()
                        )
                if valid:
                    level, reason = (
                        "Level " + parsed.iloc[0],
                        "Recorded reviewed assessment; not independently verified by C",
                    )
            records.append({"feature_id": identity, "msi_level": level, "assessment_reason": reason})
        frame = pd.DataFrame(records)
        counts = frame.msi_level.value_counts().reindex(
            [f"Level {i}" for i in range(1, 5)] + ["Unassessed"], fill_value=0
        )
        notes.append(
            "记录式 MSI 分布：" + "; ".join(f"{k}: {n} ({n / len(frame):.1%})" for k, n in counts.items()) + "。"
        )
        notes.append("分母为该表中的唯一特征，包含 Level 1–4 和未评定；不是整个原始检出全集，除非上游表覆盖全集。")
        notes.append(
            "仅汇总有审核人及证据引用的记录；Level 1 还需同条件标准品及至少两项独立性质声明。候选匹配分数不自动赋级。"
        )
    elif kind == "msms_mirror":
        _require(
            frame,
            [
                "ref_id",
                "reference_source",
                "cosine_score",
                "query_peaks_json",
                "reference_peaks_json",
                "matched_pairs_json",
                "mz_tol_da",
                "mz_power",
                "intensity_power",
                "use_precursor_shift",
            ],
        )
        if frame.ref_id.isna().any() or frame.ref_id.astype(str).str.strip().eq("").any():
            raise ValueError("缺少参考谱编号")
        if frame.duplicated(["feature_id", "ref_id"]).any():
            raise ValueError("同一候选对应多个谱对，必须明确唯一谱身份，不能混用重复扫描")
        if frame.reference_source.fillna("").str.strip().str.casefold().eq("builtin_sample").any():
            raise ValueError("内置/演示参考库不能作为投稿参考谱证据，请选择真实谱库重新匹配")
        if frame.reference_source.isna().any() or frame.reference_source.astype(str).str.strip().eq("").any():
            raise ValueError("参考谱缺少来源")
        limit = int(config.get("top_n", 6))
        if not 1 <= limit <= 20:
            raise ValueError("镜像谱展示数量须为1至20")
        for key in ("cosine_score", "mz_tol_da", "mz_power", "intensity_power"):
            frame[key] = pd.to_numeric(frame[key], errors="raise")
        if config.get("ref_id") is not None:
            frame = frame[frame.ref_id.astype(str).eq(str(config["ref_id"]))]
            if frame.empty:
                raise ValueError("指定的参考谱没有真实谱对")
        if config.get("automatic_mirror"):
            expected_mass=config.get("candidate_masses",{})
            _require(frame,["query_precursor_mz","ref_precursor_mz"])
            def usable(row):
                expected=expected_mass.get(row.feature_id)
                if expected is None or _truth(row.use_precursor_shift):
                    return False
                try:
                    q,r=float(row.query_precursor_mz),float(row.ref_precursor_mz)
                    peaks=np.asarray(json.loads(row.query_peaks_json),dtype=float)
                    refs=np.asarray(json.loads(row.reference_peaks_json),dtype=float)
                    pairs=json.loads(row.matched_pairs_json)
                    if not np.isfinite([q,r,expected]).all() or min(q,r)<=0 or abs(q-expected)>max(.001,expected*1e-5):
                        return False
                    if abs(q-r)>max(.01,q*2e-5) or not .70<=float(row.cosine_score)<=1.000001:
                        return False
                    if abs(peaks[peaks[:,1].argmax(),0]-q)<.5 or abs(refs[refs[:,1].argmax(),0]-r)<.5:
                        return False
                    return sum(abs(peaks[pair[0],0]-q)>.5 and abs(refs[pair[1],0]-r)>.5
                               for pair in pairs)>=3
                except (ValueError,TypeError,IndexError,KeyError,OverflowError):
                    return False
            frame=frame.loc[[usable(row) for row in frame.itertuples()]].copy()
            if frame.empty:
                raise ValueError("没有与本次候选物前体一致且至少有三个非前体匹配峰的可靠谱对")
            frame=frame.sort_values("cosine_score",ascending=False,kind="stable")
            ids=list(frame.feature_id.unique())[:limit]
            notes.append("自动展示未位移、余弦≥0.70、至少 3 对远离前体的匹配峰且基峰不靠近前体的候选谱对，仅作匹配证据。")
        else:
            ids = selected_ids(config, frame.feature_id, limit)
        frame = frame[frame.feature_id.isin(ids)].copy()
        if config.get("ref_id") is None:
            frame = frame.sort_values(
                ["cosine_score", "ref_id"], ascending=[False, True], kind="stable"
            )
            frame = frame.drop_duplicates("feature_id")
        if frame.empty:
            raise ValueError("指定的特征/参考谱没有真实谱对")
        for row in frame.itertuples():
            spectra = []
            for payload in (row.query_peaks_json, row.reference_peaks_json):
                peaks = np.asarray(json.loads(payload), dtype=float)
                if (
                    peaks.ndim != 2
                    or peaks.shape[1] != 2
                    or len(peaks) == 0
                    or not np.isfinite(peaks).all()
                    or (peaks[:, 0] <= 0).any()
                    or (peaks[:, 1] < 0).any()
                    or peaks[:, 1].max() <= 0
                ):
                    raise ValueError("镜像谱必须包含有限正 m/z 与非负实测强度")
                spectra.append([tuple(pair) for pair in peaks])
            if str(row.use_precursor_shift).strip().casefold() not in {"true", "1", "yes", "false", "0", "no"}:
                raise ValueError("镜像谱未明确是否使用位移匹配")
            options = float(row.mz_power), float(row.intensity_power), _truth(row.use_precursor_shift)
            if not np.isfinite([row.mz_tol_da, *options[:2], row.cosine_score]).all() or row.mz_tol_da <= 0:
                raise ValueError("镜像匹配参数无效")
            precursors = (getattr(row, "query_precursor_mz", None), getattr(row, "ref_precursor_mz", None))
            if options[2] and any(v is None or not np.isfinite(v) or v <= 0 for v in precursors):
                raise ValueError("位移匹配缺少有效前体质量")
            _check_pairs(row, spectra, options)
        notes.append("上方实测谱、下方真实库谱，各自最大峰归一为100%；颜色突出一对一匹配碎片，标出最强的匹配峰 m/z。")
        notes.append(
            "默认每特征选最高分参考谱，分数相同按 ref_id 排序；可显式选择 ref_id。"
            "位移匹配标明 analog，不作精确结构确证。"
        )
    elif kind == "identification_network":
        _require(frame, ["feature_id"])
        if frame.feature_id.duplicated().any():
            raise ValueError("网络节点身份重复")
        edge_name = "fbmn_edges.csv" if path.name == "fbmn_nodes.csv" else "network_edges.csv"
        edge_path = next((p for p in paths if p.parent == path.parent and p.name == edge_name), None)
        if edge_path is None:
            raise ValueError("缺少同一网络生产目录的边表，不借用其他网络")
        edges = read_frame(edge_path)
        if not {"source", "target", "cosine"} <= set(edges):
            raise ValueError("网络边表缺少 source/target/cosine")
        ids = set(frame.feature_id)
        edges[["source", "target"]] = edges[["source", "target"]].astype(str)
        scores = pd.to_numeric(edges.cosine, errors="raise")
        if not np.isfinite(scores).all() or not scores.between(0, 1 + 1e-9).all():
            raise ValueError("网络余弦分数无效")
        if not set(edges.source).union(edges.target) <= ids or (edges.source == edges.target).any():
            raise ValueError("网络边引用未知节点或自身")
        if pd.Series([tuple(sorted(pair)) for pair in edges[["source", "target"]].to_numpy()]).duplicated().any():
            raise ValueError("网络中存在重复无向边")
        layout_path = next((p for p in paths if p.parent == path.parent and p.name == "network_layout.csv"), None)
        if layout_path is not None:
            layout = read_frame(layout_path)
            _require(layout, ["node_id", "x", "y"])
            if layout.node_id.duplicated().any() or set(layout.node_id.astype(str)) != ids:
                raise ValueError("网络布局身份与当前节点不一致")
            if not np.isfinite(layout[["x", "y"]].apply(pd.to_numeric, errors="raise").to_numpy()).all():
                raise ValueError("网络布局坐标无效")
            frame = frame.merge(
                layout.rename(columns={"node_id": "feature_id"})[["feature_id", "x", "y"]],
                on="feature_id",
                validate="one_to_one",
            )
            sources.append(layout_path)
        if len(ids) > 500:
            notes.append("大网络保留全部节点与边，优先沿用上游真实布局；无保存布局时用确定性环形布局，不截断节点。")
        frame["record_type"] = "node"
        edges["record_type"] = "edge"
        frame = pd.concat([frame, edges], ignore_index=True)
        sources.append(edge_path)
        notes.append(
            "连线来自已有 MS/MS 余弦相似度，按连通分量展示谱家族；布局为固定种子的可视化，不是结构确证或因果网络。"
        )
        notes.append(
            "空心节点表示无已记录名称注释；红边仅标记上游明确 significant/differential=true 的特征，"
            "不从非零FC推断显著。"
        )
    return frame, sources, notes


def draw(fig, kind, frame, config):
    import textwrap

    if kind == "family_similarity":
        from agent_c.family_panel import draw as draw_family

        return draw_family(fig, kind, frame, config)
    if kind == "chemical_composition":
        groups = list(frame.groupby("classification_source", sort=True))
        fig.set_size_inches(9, max(4, 3.8 * len(groups)))
        axes = fig.subplots(len(groups), 1, squeeze=False).ravel()
        colors = {value: f"C{i % 10}" for i, value in enumerate(sorted(frame.chemical_class.unique()))}
        colors["Other (display only)"] = "#B5B5B5"
        for ax, (source, rows) in zip(axes, groups):
            counts = rows.chemical_class.value_counts()
            if len(counts) > 12:
                keep = list(counts.drop(labels="Unknown", errors="ignore").head(11).index)
                if "Unknown" in counts:
                    keep.append("Unknown")
                remainder = int(counts.drop(labels=keep).sum())
                counts = counts.loc[keep]
                if remainder:
                    counts.loc["Other (display only)"] = remainder
            wedges, _, _ = ax.pie(
                counts,
                colors=[colors[c] for c in counts.index],
                startangle=90,
                wedgeprops={"width": 0.4, "edgecolor": "white"},
                autopct=lambda pct: f"{pct:.1f}%" if pct >= 3 else "",
                pctdistance=0.79,
            )
            ax.text(0, 0, f"n={len(rows)}\nfeatures", ha="center", va="center", fontsize=9)
            ax.set_title(textwrap.fill(str(source), 36), fontsize=9)
            ax.legend(
                wedges,
                [textwrap.fill(f"{c}: {n} ({n / len(rows):.1%})", 34) for c, n in counts.items()],
                loc="center left",
                bbox_to_anchor=(1.0, 0.5),
                fontsize=7,
                frameon=False,
            )
        for ax in axes[len(groups) :]:
            ax.set_visible(False)
        return
    if kind == "msms_mirror":
        fig.set_size_inches(9, max(4, 3.5 * len(frame)))
        axes = fig.subplots(len(frame), 1, squeeze=False).ravel()
        for ax, row in zip(axes, frame.itertuples()):
            pairs = json.loads(row.matched_pairs_json)
            for side, payload, matched, sign in (
                ("Measured", row.query_peaks_json, {p[0] for p in pairs}, 1),
                ("Reference", row.reference_peaks_json, {p[1] for p in pairs}, -1),
            ):
                peaks = np.asarray(json.loads(payload), dtype=float)
                y = peaks[:, 1] / peaks[:, 1].max() * 100 * sign
                ax.vlines(
                    peaks[:, 0],
                    0,
                    y,
                    colors=["#C34E38" if i in matched else "#8092A3" for i in range(len(peaks))],
                    lw=1,
                )
                # Limit labels and stagger them; full identities/pairs remain in the saved data.
                strongest = sorted(matched, key=lambda i: -abs(y[i]))[:4]
                for n, i in enumerate(strongest):
                    ax.annotate(
                        f"{peaks[i, 0]:.4f}",
                        (peaks[i, 0], y[i]),
                        xytext=(0, sign * (6 + (n % 2) * 12)),
                        textcoords="offset points",
                        ha="center",
                        fontsize=7,
                        va="bottom" if sign > 0 else "top",
                    )
            ax.axhline(0, color="#333333", lw=0.6)
            mode = "shifted / analog" if _truth(row.use_precursor_shift) else "unshifted"
            label = f"{row.feature_id} / {row.ref_id} - cosine={row.cosine_score:.4f}; {len(pairs)} pairs; {mode}"
            ax.set_title(textwrap.fill(label, 100), fontsize=9)
            origin = getattr(row, "ref_library", "")
            accession = getattr(row, "ref_accession", "")
            library = str(origin) if pd.notna(origin) and str(origin).strip() else Path(str(row.reference_source)).name
            provenance = f"{library} {accession if pd.notna(accession) else ''}".strip()
            ax.set(xlabel="m/z", ylabel="Measured (+) / reference (-) %", ylim=(-150, 150))
            ax.text(0.99, 0.98, textwrap.fill(provenance, 85), transform=ax.transAxes, ha="right", va="top", fontsize=7)
        return
    ax = fig.subplots()
    if kind == "msi_distribution":
        levels = [f"Level {i}" for i in range(1, 5)] + ["Unassessed"]
        counts = frame.msi_level.value_counts().reindex(levels, fill_value=0)
        ax.bar(levels, counts, color=["#3B8F71", "#5A9CBA", "#D4AE58", "#B87866", "#999999"])
        for i, n in enumerate(counts):
            ax.text(i, n + max(1, counts.max()) * 0.03, f"{n} ({n / len(frame):.1%})", ha="center", fontsize=8)
        ax.set(ylabel="Unique recorded features", ylim=(0, max(1, counts.max()) * 1.2))
        ax.text(
            0.99, 0.97, f"Denominator: {len(frame)} recorded features", transform=ax.transAxes, ha="right", fontsize=8
        )
    elif kind == "identification_network":
        import networkx as nx
        from matplotlib.lines import Line2D

        nodes = frame[frame.record_type == "node"].copy()
        edges = frame[frame.record_type == "edge"]
        graph = nx.Graph()
        graph.add_nodes_from(nodes.feature_id)
        graph.add_weighted_edges_from((r.source, r.target, float(r.cosine)) for r in edges.itertuples())
        families = sorted(nx.connected_components(graph), key=lambda c: (-len(c), sorted(c)))
        if {"x", "y"} <= set(nodes):
            pos = {r.feature_id: (float(r.x), float(r.y)) for r in nodes.itertuples()}
        else:
            pos = (
                nx.circular_layout(graph)
                if len(graph) > 500
                else nx.spring_layout(graph, seed=20261209, weight="weight")
            )
        family = {node: i for i, group in enumerate(families) for node in group}
        nx.draw_networkx_edges(graph, pos, ax=ax, width=[0.4 + w for _, _, w in graph.edges(data="weight")], alpha=0.4)
        xs, ys, sizes, faces, outlines, widths = [], [], [], [], [], []
        for row in nodes.itertuples():
            identity = row.feature_id
            name = next(
                (
                    str(getattr(row, c))
                    for c in ("compound_name", "match", "annotation")
                    if hasattr(row, c)
                    and pd.notna(getattr(row, c))
                    and str(getattr(row, c)).strip().casefold() not in {"", "unknown", "unannotated", "nan"}
                ),
                "",
            )
            differential = any(_truth(getattr(row, c, "")) for c in ("significant", "differential"))
            xs.append(pos[identity][0])
            ys.append(pos[identity][1])
            sizes.append((12 if len(graph) > 500 else 40) + 5 * min(graph.degree(identity), 10))
            faces.append(f"C{family[identity] % 10}" if name else "white")
            outlines.append("#C12F2F" if differential else f"C{family[identity] % 10}")
            widths.append(1.5 if differential else 0.5)
        ax.scatter(xs, ys, s=sizes, facecolors=faces, edgecolors=outlines, linewidths=widths)
        focus = sorted(graph, key=lambda n: (-graph.degree(n), n))[:12]
        # Place labels in the widest gap between incident edges, away from the node.
        ax.margins(.16)
        for node in focus:
            center = ax.transData.transform(pos[node])
            angles = sorted(np.arctan2(*(ax.transData.transform(pos[n]) - center)[::-1]) for n in graph[node])
            angle = np.pi / 2
            if angles:
                gaps = np.diff(angles + [angles[0] + 2 * np.pi])
                i = int(np.argmax(gaps))
                angle = angles[i] + gaps[i] / 2
            dx, dy = np.cos(angle), np.sin(angle)
            ax.annotate(node, pos[node], xytext=(10 * dx, 10 * dy), textcoords="offset points",
                        ha="center" if abs(dx) < .4 else ("left" if dx > 0 else "right"),
                        va="center", fontsize=7)
        ax.legend(
            handles=[
                Line2D([], [], marker="o", ls="", mfc="white", mec="#555", label="No recorded annotation"),
                Line2D([], [], marker="o", ls="", mfc="#7DA1BC", mec="#555", label="Recorded candidate annotation"),
                Line2D([], [], marker="o", ls="", mfc="white", mec="#C12F2F", label="Recorded differential flag"),
            ],
            loc="best",
            fontsize=7,
        )
        ax.text(
            0.99,
            0.98,
            f"{len(graph)} nodes; {graph.number_of_edges()} edges; {len(families)} components",
            transform=ax.transAxes,
            ha="right",
            fontsize=8,
        )
        ax.axis("off")
