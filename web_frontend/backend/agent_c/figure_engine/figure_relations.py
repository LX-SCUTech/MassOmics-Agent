"""只比较这次同时存在的图。结果可以是不一致，不能写成互相证明。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def _fact_value(figure: dict[str, Any], fact_type: str) -> Any:
    for item in figure.get("facts") or []:
        if item.get("fact_type") == fact_type:
            return item.get("value")
    return None


def _first_of_type(figures: list[dict[str, Any]], figure_type: str) -> dict[str, Any] | None:
    for figure in figures:
        if figure.get("figure_type") == figure_type:
            return figure
    return None


def _score_pair(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    left_ids = list(_fact_value(left, "sample_ids") or [])
    right_ids = list(_fact_value(right, "sample_ids") or [])
    left_n = _fact_value(left, "sample_count")
    right_n = _fact_value(right, "sample_count")
    statements = []
    consistent: bool | None = None
    if left_n is not None and right_n is not None:
        same_n = left_n == right_n
        consistent = same_n
        statements.append(
            f"PCA 样本数 {left_n}，PLS-DA 样本数 {right_n}。"
            + ("两者相同。" if same_n else "两者不同。")
        )
    if left_ids and right_ids:
        same_ids = set(left_ids) == set(right_ids)
        consistent = same_ids
        statements.append("两张得分表的样本名单相同。" if same_ids else "两张得分表的样本名单不一致。")
    if consistent is None:
        statements.append("两张图都缺少可比较的样本名单。")
    statements.append("这只比较样本是否被两张图同时覆盖，不表示 PCA 与 PLS-DA 互相证明。")
    return {
        "pair": ["pca", "plsda"],
        "figures": [left.get("figure_id") or "", right.get("figure_id") or ""],
        "task": "compare_sample_coverage",
        "consistent": consistent,
        "statements": statements,
    }


def _feature_pair(vip: dict[str, Any], heatmap: dict[str, Any]) -> dict[str, Any]:
    top = [str(item.get("feature") or "") for item in (_fact_value(vip, "top_vip") or []) if item.get("feature")]
    present = {str(item) for item in (_fact_value(heatmap, "feature_ids") or [])}
    statements = []
    if not top or not present:
        statements.append("缺少 VIP 前列特征或热图行名，不能比较这两张图。")
        consistent = None
    else:
        missing = [name for name in top if name not in present]
        consistent = not missing
        if missing:
            statements.append("VIP 前列特征有不在热图矩阵中的编号：" + "、".join(missing) + "。")
        else:
            statements.append("VIP 前列特征都出现在热图行名中。热图往往只包含其中一部分特征。")
    statements.append("名单是否重合不能写成 VIP 与热图互相证明，也不能写成差异已经显著。")
    return {
        "pair": ["vip_bar", "heatmap_vip"],
        "figures": [vip.get("figure_id") or "", heatmap.get("figure_id") or ""],
        "task": "compare_feature_lists",
        "consistent": consistent,
        "statements": statements,
    }


def compare_figure_facts(figures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Register a pair only when both figures were extracted."""
    pca = _first_of_type(figures, "pca")
    plsda = _first_of_type(figures, "plsda")
    vip = _first_of_type(figures, "vip_bar")
    heatmap = _first_of_type(figures, "heatmap_vip")
    rows = []
    if pca is not None and plsda is not None:
        rows.append(_score_pair(pca, plsda))
    if vip is not None and heatmap is not None:
        rows.append(_feature_pair(vip, heatmap))
    return rows


def format_relations_markdown(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    lines = ["## 跨图对照", ""]
    for row in rows:
        left, right = row["pair"]
        state = {True: "一致", False: "不一致", None: "无法比较"}[row.get("consistent")]
        lines.append(f"### {left} 与 {right}：{state}")
        lines.append("")
        for statement in row.get("statements") or []:
            lines.append(f"- {statement}")
        lines.append("")
    return "\n".join(lines)


def write_figure_relations(
    figures: list[dict[str, Any]],
    output_dir: str | Path,
) -> Path:
    path = Path(output_dir) / "figure_relations.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(compare_figure_facts(figures), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return path
