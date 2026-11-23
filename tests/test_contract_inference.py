"""测试契约推断功能。"""
import pytest
from agent_c.contract_inference import (
    enrich_figure_contract,
    infer_core_conclusion,
    infer_panel_role,
    infer_results_question,
)


def test_infer_core_conclusion_from_plot_type():
    """测试从图类型推断核心结论。"""
    fig = {"plot_type": "pca", "title": "PCA Scores"}
    plan = {"goal": "分析代谢物差异"}

    conclusion = infer_core_conclusion(fig, plan)
    assert "分组" in conclusion or "PCA" in conclusion


def test_infer_core_conclusion_from_caption():
    """测试从图注提取核心结论。"""
    fig = {
        "plot_type": "volcano",
        "caption": "火山图展示了45个显著差异代谢物。其他信息。",
    }
    plan = {}

    conclusion = infer_core_conclusion(fig, plan)
    assert "45个显著差异代谢物" in conclusion


def test_infer_panel_role_primary():
    """测试推断主要证据角色。"""
    fig = {"plot_type": "pca", "source_step": 1}
    plan = {}

    role = infer_panel_role(fig, plan)
    assert role == "primary"


def test_infer_panel_role_mechanism():
    """测试推断机制解释角色。"""
    fig = {"plot_type": "kegg_bubble", "source_step": 5}
    plan = {}

    role = infer_panel_role(fig, plan)
    assert role == "mechanism"


def test_infer_panel_role_from_purpose():
    """测试从 purpose 关键词推断角色。"""
    fig = {"plot_type": "boxplot", "purpose": "作为对照验证"}
    plan = {}

    role = infer_panel_role(fig, plan)
    assert role == "control"


def test_infer_results_question_from_goal():
    """测试从 goal 提取科学问题。"""
    plan = {"goal": "分析不同品种茶叶代谢物是否存在显著差异"}

    question = infer_results_question(plan)
    assert "是否存在显著差异" in question


def test_enrich_figure_contract_full():
    """测试完整契约推断。"""
    fig = {
        "figure_id": "Figure 1",
        "plot_type": "volcano",
        "title": "Volcano Plot",
        "source_step": 2,
    }
    plan = {"goal": "识别差异表达的代谢物"}

    enriched = enrich_figure_contract(fig, plan)

    assert "core_conclusion" in enriched
    assert "panel_role" in enriched
    assert "results_question" in enriched
    assert enriched["panel_role"] == "primary"
    assert "contract_source" in enriched


def test_enrich_preserves_existing_contract():
    """测试已有契约字段不被覆盖。"""
    fig = {
        "plot_type": "pca",
        "core_conclusion": "用户指定的结论",
        "panel_role": "control",
    }
    plan = {"goal": "测试目标"}

    enriched = enrich_figure_contract(fig, plan)

    assert enriched["core_conclusion"] == "用户指定的结论"
    assert enriched["panel_role"] == "control"
    assert "plan" in enriched["contract_source"]


def test_multiple_figures_role_inference():
    """测试多图场景下的角色推断。"""
    figures = [
        {"plot_type": "pca", "figure_id": "Figure 1"},
        {"plot_type": "volcano", "figure_id": "Figure 2"},
        {"plot_type": "kegg_bubble", "figure_id": "Figure 3"},
    ]
    plan = {"goal": "代谢组学分析"}

    # 第一张图应该是 primary
    role1 = infer_panel_role(figures[0], plan, figures)
    assert role1 == "primary"

    # 最后一张 kegg 图应该是 mechanism
    role3 = infer_panel_role(figures[2], plan, figures)
    assert role3 == "mechanism"
