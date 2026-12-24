"""Agent C 根据 B 的最终执行记录和产物总清单核对科学事实，按用户要求作图并撰写报告。"""
from agent_c.b_handoff import handoff_summary
from agent_c.contract import CONTRACT_VERSION, contract_document
from agent_c.results_inventory import inventory_results
from agent_c.runner import run_agent_c

__all__ = [
    "CONTRACT_VERSION",
    "contract_document",
    "handoff_summary",
    "inventory_results",
    "run_agent_c",
]
