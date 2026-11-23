"""从 A 智能体的方案中推断图件契约信息。

当 A 的 PlotSpec 缺少契约字段时，C 侧根据已有信息推断：
- core_conclusion：图件核心结论
- panel_role：面板证据角色（primary/control/orthogonal/mechanism/boundary）
- results_question：这张图回答的 Results 级科学问题

推断逻辑基于 nature-figure 的图件契约设计理念。
"""
from __future__ import annotations

import re
from typing import Any

# 图类型到核心结论的默认映射（代谢组学领域）
PLOT_TYPE_CONCLUSIONS = {
    "pca": "验证样本分组模式",
    "plsda": "评估分组的判别能力",
    "opls_da": "建立正交偏最小二乘判别模型",
    "volcano": "识别差异表达代谢物",
    "vip_bar": "筛选重要特征变量",
    "heatmap": "展示代谢物表达模式",
    "kegg_bubble": "揭示富集的生物学通路",
    "kegg_dotplot": "展示通路富集显著性",
    "kegg_barplot": "比较通路富集程度",
    "network_topology": "发现代谢物关联网络",
    "oplsda_model_metrics": "报告 OPLS-DA 实际模型质量指标，不替代得分图",
    "plsda_model_metrics": "报告 PLS-DA 最终成分质量指标，不替代得分图",
    "pcatest_global": "检验多变量整体结构，不检验组间差异",
    "pcatest_axes": "检验各主轴结构，不检验组间差异",
    "fella_pathway_ranking": "按 FELLA p-score 排序通路；不是 BH-FDR，且无方向",
    "boxplot": "比较代谢物组间分布",
    "violin": "展示代谢物表达分布特征",
    "correlation_heatmap": "揭示代谢物相关性模式",
    "roc": "评估分类模型性能",
}

# 图类型到面板角色的映射
PLOT_TYPE_ROLES = {
    # 主要证据
    "pca": "primary",
    "plsda": "primary",
    "volcano": "primary",

    # 正交验证
    "opls_da": "orthogonal",
    "vip_bar": "orthogonal",
    "heatmap": "orthogonal",
    "roc": "orthogonal",

    # 机制解释
    "kegg_bubble": "mechanism",
    "kegg_dotplot": "mechanism",
    "kegg_barplot": "mechanism",
    "network_topology": "primary",
    "annotated_network": "primary",
    "chemical_class_bar": "primary",
    "annotated_heatmap": "primary",
    "hca_dendrogram": "orthogonal",
    "oplsda_model_metrics": "orthogonal",
    "plsda_model_metrics": "orthogonal",
    "pcatest_global": "primary",
    "pcatest_axes": "primary",
    "fella_pathway_ranking": "mechanism",
    "plsda_permutation": "control",

    # 对照/边界
    "boxplot": "control",
    "violin": "control",
}


def infer_core_conclusion(
    fig: dict[str, Any],
    plan: dict[str, Any],
) -> str:
    """推断图件核心结论。

    优先级：
    1. A 已提供的 core_conclusion
    2. caption/title 的第一句
    3. expected_observation
    4. 从图类型查表
    5. 兜底
    """
    # 1. A 已提供？直接用
    if fig.get("core_conclusion"):
        return str(fig["core_conclusion"]).strip()

    # 2. 从 caption 提取第一句（中文或英文）
    caption = str(fig.get("caption", "")).strip()
    if caption:
        # 中文：按句号分割
        if "。" in caption:
            first_sentence = caption.split("。")[0]
            if 10 < len(first_sentence) < 100:
                return first_sentence
        # 英文：按句号分割
        if ". " in caption:
            first_sentence = caption.split(". ")[0]
            if 20 < len(first_sentence) < 200:
                return first_sentence

    # 3. 从 title 提取（如果是完整句子）
    title = str(fig.get("title", "")).strip()
    if title and len(title) > 15:
        return title

    # 4. 从 expected_observation
    expected = str(fig.get("expected_observation", "")).strip()
    if expected and len(expected) > 10:
        return expected

    # 5. 从图类型查表
    plot_type = str(fig.get("plot_type", "")).lower()
    if plot_type in PLOT_TYPE_CONCLUSIONS:
        return PLOT_TYPE_CONCLUSIONS[plot_type]

    # 6. 从 plot_type 衍生（移除 _plot 后缀）
    plot_stem = plot_type.replace("_plot", "").replace("_", " ")
    if plot_stem:
        return f"展示 {plot_stem} 结果"

    # 7. 兜底
    return "（未指定核心结论）"


def infer_panel_role(
    fig: dict[str, Any],
    plan: dict[str, Any],
    all_figures: list[dict[str, Any]] | None = None,
) -> str:
    """推断面板证据角色。

    角色类型：
    - primary: 主要证据
    - control: 对照/控制
    - orthogonal: 正交验证
    - mechanism: 机制解释
    - boundary: 适用边界
    - perturbation: 扰动实验

    推断规则：
    1. A 已提供的 panel_role
    2. 从图类型查表
    3. 从 source_step 和顺序推断
    4. 从 purpose 关键词提取
    """
    # 1. A 已提供？直接用
    if fig.get("panel_role"):
        role = str(fig["panel_role"]).lower()
        if role in {"primary", "control", "orthogonal", "mechanism", "boundary", "perturbation"}:
            return role

    # 2. 从图类型查表
    plot_type = str(fig.get("plot_type", "")).lower()
    if plot_type in PLOT_TYPE_ROLES:
        return PLOT_TYPE_ROLES[plot_type]

    # 3. 从 source_step 推断（早期步骤通常是主证据）
    source_step = fig.get("source_step", 0)
    if isinstance(source_step, int):
        if source_step <= 2:
            return "primary"
        elif source_step >= 5:
            return "mechanism"

    # 4. 从 purpose 关键词提取
    purpose = str(fig.get("purpose", "")).lower()
    if "对照" in purpose or "control" in purpose or "baseline" in purpose:
        return "control"
    if "验证" in purpose or "validation" in purpose or "confirm" in purpose:
        return "orthogonal"
    if "机制" in purpose or "mechanism" in purpose or "pathway" in purpose:
        return "mechanism"
    if "边界" in purpose or "boundary" in purpose or "limit" in purpose:
        return "boundary"
    if "扰动" in purpose or "perturbation" in purpose or "stress" in purpose:
        return "perturbation"

    # 5. 从顺序推断（如果有多图）
    if all_figures and len(all_figures) > 1:
        try:
            idx = all_figures.index(fig)
            if idx == 0:
                return "primary"
            elif idx == len(all_figures) - 1 and "kegg" in plot_type:
                return "mechanism"
        except ValueError:
            pass

    # 6. 默认为主要证据
    return "primary"


def infer_results_question(
    plan: dict[str, Any],
    fig: dict[str, Any] | None = None,
) -> str:
    """推断 Results 级科学问题。

    优先级：
    1. A 的 results_question
    2. 从 plan.goal 提取
    3. 从 fig.theme 提取
    4. 兜底用 goal
    """
    # 1. A 已提供（图级别或方案级别）
    if fig and fig.get("results_question"):
        return str(fig["results_question"]).strip()
    if plan.get("results_question"):
        return str(plan["results_question"]).strip()

    # 2. 从 goal 提取科学问题
    goal = str(plan.get("goal", "")).strip()
    if not goal:
        return "（未指定研究问题）"

    # 3. 提取问句（包含"是否"、"如何"、"有无"、"差异"等）
    patterns = [
        r"(.{0,100}是否.{0,100})",
        r"(.{0,100}如何.{0,100})",
        r"(.{0,100}有无.{0,100})",
        r"(.{0,100}差异.{0,100})",
        r"(.{0,100}影响.{0,100})",
        r"(.{0,100}关系.{0,100})",
    ]

    for pattern in patterns:
        match = re.search(pattern, goal)
        if match:
            question = match.group(1).strip()
            if 5 < len(question) < 150:  # 长度限制合理范围
                return question

    # 4. 如果是陈述句，转换为问句
    if "分析" in goal:
        # "分析X的Y" → "X的Y是什么"
        cleaned = goal.replace("分析", "").replace("的", " 的 ")
        if len(cleaned) < 50:
            return f"{cleaned.strip()}？"

    # 5. 从图的 theme 提取
    if fig:
        theme = str(fig.get("theme", "")).strip()
        if theme and len(theme) > 10:
            return theme

    # 6. 直接用 goal
    return goal


def enrich_figure_contract(
    fig: dict[str, Any],
    plan: dict[str, Any],
    all_figures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """为单个图件补充契约信息。

    返回包含完整契约的新字典（不修改原始 fig）。
    """
    enriched = dict(fig)

    # 推断缺失的契约字段
    if not enriched.get("core_conclusion"):
        enriched["core_conclusion"] = infer_core_conclusion(fig, plan)

    if not enriched.get("panel_role"):
        enriched["panel_role"] = infer_panel_role(fig, plan, all_figures)

    if not enriched.get("results_question"):
        enriched["results_question"] = infer_results_question(plan, fig)

    # 标记为推断来源
    if "contract_source" not in enriched:
        sources = []
        if fig.get("core_conclusion"):
            sources.append("core_conclusion:plan")
        else:
            sources.append("core_conclusion:inferred")

        if fig.get("panel_role"):
            sources.append("panel_role:plan")
        else:
            sources.append("panel_role:inferred")

        if fig.get("results_question"):
            sources.append("results_question:plan")
        else:
            sources.append("results_question:inferred")

        enriched["contract_source"] = ",".join(sources)

    return enriched


def enrich_all_figures_contract(
    figures: list[dict[str, Any]],
    plan: dict[str, Any],
) -> list[dict[str, Any]]:
    """为所有图件补充契约信息。"""
    return [
        enrich_figure_contract(fig, plan, figures)
        for fig in figures
    ]


def format_contract_summary(
    fig: dict[str, Any],
    language: str = "zh",
) -> str:
    """格式化契约摘要（用于报告显示）。"""
    zh = language.lower().startswith("zh")

    lines = []

    if zh:
        lines.append(f"**核心结论**：{fig.get('core_conclusion', '未指定')}")
        lines.append(f"**证据角色**：{_translate_role(fig.get('panel_role', 'primary'), zh=True)}")
        lines.append(f"**科学问题**：{fig.get('results_question', '未指定')}")
    else:
        lines.append(f"**Core conclusion**: {fig.get('core_conclusion', 'Not specified')}")
        lines.append(f"**Evidence role**: {_translate_role(fig.get('panel_role', 'primary'), zh=False)}")
        lines.append(f"**Results question**: {fig.get('results_question', 'Not specified')}")

    # 显示来源（调试用）
    source = fig.get("contract_source", "")
    if "inferred" in source:
        note = "（部分字段为自动推断）" if zh else "(Some fields inferred)"
        lines.append(f"_{note}_")

    return "\n".join(lines)


def _translate_role(role: str, zh: bool = True) -> str:
    """翻译面板角色。"""
    if zh:
        role_map = {
            "primary": "主要证据",
            "control": "对照/控制",
            "orthogonal": "正交验证",
            "mechanism": "机制解释",
            "boundary": "适用边界",
            "perturbation": "扰动实验",
        }
    else:
        role_map = {
            "primary": "Primary evidence",
            "control": "Control/Baseline",
            "orthogonal": "Orthogonal validation",
            "mechanism": "Mechanistic evidence",
            "boundary": "Boundary condition",
            "perturbation": "Perturbation test",
        }

    return role_map.get(str(role).lower(), role)
