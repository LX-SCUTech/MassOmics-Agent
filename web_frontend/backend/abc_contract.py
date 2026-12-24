"""网页汇总各阶段公开说明，并提供会话入口。"""
from agent_b.contract import contract_document as execution
from agent_c.contract import contract_document as reporting
from plan.contract import contract_document as planning

CONTRACT_VERSION = "1.3"
CONTRACT_ID = "massagent.abc.v1"


def contract_document() -> dict:
    a, b, c = planning(), execution(), reporting()
    canonical = b.pop("canonical_files")
    a["cli"] = "python main.py"
    a["cli_scope"] = "交互式新分析。已有网页会话请在网页中生成、修订并确认计划。"
    b["cli"] = "python -m web_frontend.backend.abc_run --skip-a --data <会话输入目录> --outputspace <会话输出目录> --stop-after b"
    c["http"] = ["GET /api/agent-c/contract", "GET /api/sessions/{session_id}/agent-c/report（只读查看报告）"]
    return {
        "contract_id": CONTRACT_ID,
        "contract_version": CONTRACT_VERSION,
        "principle": "网页负责会话、计划确认和流程控制，不把三者合成一个 Agent。",
        "flow": [a["role"], b["role"], c["role"]],
        "agents": {"A": a, "B": b, "C": c},
        "handoffs": [
            {"from": "A", "to": "B", "artifact": b["input"][0]},
            {"from": "B", "to": "C", "artifact": "同一次运行的 " + " 和 ".join(b["output"])},
        ],
        "canonical_files": canonical,
        "http": [
            "GET /api/abc/contract",
            "GET /api/agent-backends",
            "GET /api/agent-c/contract",
            "GET /api/sessions/{session_id}/agent-c/report（只读查看报告）",
        ],
    }


__all__ = ["CONTRACT_ID", "CONTRACT_VERSION", "contract_document"]
