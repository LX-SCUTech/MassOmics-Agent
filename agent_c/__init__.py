"""Agent C：可视化与报告。消费 A 的方案 + B 的 results_dir，不跑分析工具。"""
from agent_c.b_handoff import handoff_summary
from agent_c.contract import CONTRACT_VERSION, contract_document
from agent_c.paper_reproduction import (
    checklist_inventory,
    list_repro_recipes,
    load_repro_recipe,
    recipe_to_canonical_plan,
)
from agent_c.plan_adapter import (
    is_massomics_plan_document,
    normalize_massomics_plan,
)
from agent_c.plan_parser import load_plan, parse_plan, resolve_plot_type
from agent_c.results_inventory import inventory_results
from agent_c.runner import run_agent_c

__all__ = [
    "CONTRACT_VERSION",
    "contract_document",
    "handoff_summary",
    "is_massomics_plan_document",
    "normalize_massomics_plan",
    "parse_plan",
    "load_plan",
    "resolve_plot_type",
    "inventory_results",
    "run_agent_c",
    "list_repro_recipes",
    "load_repro_recipe",
    "recipe_to_canonical_plan",
    "checklist_inventory",
]
