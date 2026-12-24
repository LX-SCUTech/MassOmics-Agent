"""B 原图和后续重绘共用的网络显示数据。"""
import math
import warnings


def recorded_limit(frame, key):
    if key not in frame:
        return None
    values = frame[key].dropna().unique()
    if not len(values):
        return None
    if len(values) != 1 or not math.isfinite(float(values[0])):
        raise ValueError(f"连线表中的 {key} 不一致或无效")
    limit = float(values[0])
    return limit if limit > 0 else None


def pearson_mask(frame):
    values = frame["pearson_r"]
    if "pearson_status" in frame:
        valid = frame["pearson_status"].isin(["ok", "rounded_zero"])
        if (valid != values.notna()).any():
            raise ValueError("Pearson 数值与计算状态不一致")
        return valid
    if values.eq(0).any():
        warnings.warn("旧连线表未记录 Pearson 计算状态，图中不包含含义不明的零值", stacklevel=2)
    return values.notna() & values.ne(0)


def displayed_mass_differences(values):
    if len(values) < 5:
        raise ValueError("有效前体质量差不足 5 个")
    selected = [value for value in values if 0.1 <= value <= 600]
    if not selected:
        raise ValueError("0.1 至 600 Da 的显示范围内没有有效前体质量差")
    return selected


def family_counts(families):
    """Both network tools can give an isolated node its own MF number."""
    from collections import Counter

    counts = Counter(str(f).strip() for f in families)
    if set(counts).intersection({"", "nan", "<NA>", "None"}):
        raise ValueError("家族编号缺失，无法统计家族规模")
    singles = counts.pop("singleton", 0)
    ranked = [(key, n) for key, n in counts.most_common() if n > 1]
    return ranked, singles + sum(n == 1 for n in counts.values())


def fbmn_group_stats(nodes, top_families):
    """Use the recorded means in the selected comparison. Zero is observed."""
    import pandas as pd

    columns = sorted(c for c in nodes if c.startswith("mean_"))
    rows = []
    if len(columns) < 2 or "molecular_family" not in nodes:
        return pd.DataFrame()
    for family, members in nodes.groupby("molecular_family", sort=False):
        if family == "singleton" or ("degree" in members and members.degree.eq(0).all()):
            continue
        means = members[columns].apply(pd.to_numeric, errors="raise")
        if not means.stack().dropna().map(math.isfinite).all():
            raise ValueError("家族组强度包含非有限值")
        stats = means.mean().dropna()
        if len(stats) < 2:
            continue
        span = stats.max() - stats.min()
        for col, mean in stats.items():
            rows.append(dict(molecular_family=family, group=col[5:], mean_intensity=mean,
                             std_intensity=means[col].std(ddof=0), size=len(members),
                             observed=means[col].count(), span=span))
    result = pd.DataFrame(rows)
    if result.empty:
        return result
    result = result.sort_values(["span", "molecular_family"], ascending=[False, True])
    result["rank"] = pd.factorize(result.molecular_family)[0]
    return result[result["rank"] < top_families].copy()


def classification_sources(nodes):
    """Prefer the recorded origin. Confidence alone is not a classification source."""
    import pandas as pd

    def values(key):
        if key not in nodes:
            return pd.Series("", index=nodes.index)
        return nodes[key].astype("string").fillna("").str.strip().str.casefold()

    source = values("chemical_classification_source") if "chemical_classification_source" in nodes else values("classification_source")
    known = ~values("chemical_category").isin(["", "unknown", "unclassified", "unassigned"])
    propagated = source.eq("propagated")
    direct = source.isin(["external", "name", "smiles", "direct"])
    if "chemical_classification_source" not in nodes and "classification_source" not in nodes:
        propagated = values("category_confidence").eq("propagated")
        direct = values("has_direct_annotation").isin(["true", "1", "1.0"]) | values("category_confidence").eq("direct")
    return known & direct & ~propagated, known & propagated


def motif_peaks(raw):
    """Return recorded (mass, probability) pairs only, ordered by probability."""
    import json

    if raw is None or (isinstance(raw, float) and math.isnan(raw)) or raw == "":
        return []
    try:
        data = json.loads(raw) if isinstance(raw, str) else raw
        if not isinstance(data, list):
            raise ValueError
        pairs = [(float(item["mz"]), float(item["probability"])) for item in data]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("碎片或中性丢失概率格式错误") from exc
    if any(not (math.isfinite(m) and m > 0 and 0 <= p <= 1) for m, p in pairs):
        raise ValueError("非法碎片或丢失概率")
    return sorted([(m, p) for m, p in pairs if p > 0], key=lambda x: -x[1])
