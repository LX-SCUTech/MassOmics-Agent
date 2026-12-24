"""Read GNPS evidence for C. Display guidance never changes B's candidate set."""

import math

import pandas as pd

from src.annotation_contracts import best_annotations, normalize_annotations


def guidance(config):
    try:
        limit = float((config or {}).get("library_ppm_limit", 10))
    except (ValueError, TypeError):
        limit = math.nan
    if not math.isfinite(limit) or limit <= 0:
        return "前体偏差参考值无效，未使用。实际检索条件以 B 的记录为准。"
    return f"选图参考值为前体偏差 ±{limit:g} ppm、余弦分数 0.70。实际检索条件以 B 的记录为准，不据参考值剔除候选。"


def library_rows(frame):
    """Keep all rows. In the GNPS summary only cosine_score is a library score."""
    rows = normalize_annotations(frame)
    if "cosine_score" not in rows and "score" in rows and "library_source" in rows:
        rows["cosine_score"] = rows["score"]
    if "ion_mode_match" not in rows and "ion_mode" in rows and "library_source" in rows:
        rows["ion_mode_match"] = rows["ion_mode"]
    return rows


def panel_annotations(rows, notes):
    """Display one label per feature without counting other hits as observations."""
    multiple = rows.feature_id.duplicated(keep=False)
    if not multiple.any():
        return rows.set_index("feature_id")
    views = [rows.loc[~multiple]]
    for fid, hits in rows.loc[multiple].groupby("feature_id", sort=False):
        if "cosine_score" not in hits or "library_source" not in hits:
            notes.append(f"{fid} 有多个注释，缺少可比较的谱库分数，保留特征编号。")
            continue
        try:
            top = best_annotations(hits.assign(score=hits.cosine_score))
        except ValueError as exc:
            notes.append(f"{fid} 的多个候选无法唯一确定展示名称，保留特征编号。{exc}")
        else:
            views.append(top)
    notes.append("同一特征的多个谱库候选保留在来源表中，面板仅显示可唯一选出的代表名称，每个样本只计一次。")
    return pd.concat(views).set_index("feature_id")


def _mode(value):
    text = str(value).strip().casefold()
    if text in {"pos", "positive", "+", "p"}:
        return "positive"
    if text in {"neg", "negative", "-", "n"}:
        return "negative"
    return None


def review(row, measured, *, observed_mode=None):
    """Compare recorded polarities only. GNPS ion_mode_match is a library polarity."""
    try:
        m, r = float(measured), float(row.get("library_precursor_mz"))
        if not (math.isfinite(m) and math.isfinite(r) and m > 0 and r > 0):
            raise ValueError
        ppm = (m - r) * 1e6 / r
    except (ValueError, TypeError):
        ppm = math.nan
    reference = _mode(row.get("ion_mode_match", row.get("ion_mode")))
    observed = _mode(observed_mode) or _mode(row.get("polarity")) or _mode(row.get("query_ionmode"))
    if observed and reference and observed != reference:
        return ppm, "polarity mismatch"
    score = row.get("cosine_score", row.get("score"))
    if pd.notna(score):
        try:
            if not 0 <= float(score) <= 1:
                return ppm, "invalid cosine"
        except (ValueError, TypeError):
            return ppm, "invalid cosine"
    if math.isnan(ppm):
        return ppm, "unverified mass"
    return ppm, "recorded"
