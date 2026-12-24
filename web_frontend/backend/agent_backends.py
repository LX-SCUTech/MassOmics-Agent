"""网页 A、B 与命令行共用当前项目的规划、执行和工具目录。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def massomics_root(project_root: Path | None = None) -> Path:
    return (project_root or ROOT).resolve()


massomics_b_root = massomics_root


def agent_a_backend() -> str:
    return "massomics"


def agent_b_backend() -> str:
    return "massomics"


def massomics_available(project_root: Path | None = None) -> bool:
    root = massomics_root(project_root)
    return (root / "plan" / "knowledge.py").is_file() and (root / "plan" / "schema.py").is_file()


def massomics_b_available(project_root: Path | None = None) -> bool:
    root = massomics_root(project_root)
    return all((root / item).is_file() for item in (
        "src/executor.py", "src/massomics_adapter.py", "src/mcp_server/server.py", "src/tool_catalog.json",
    ))


def backend_status(project_root: Path | None = None) -> dict[str, Any]:
    root = massomics_root(project_root)
    mo_ok = massomics_available(root)
    b_ok = massomics_b_available(root)
    warnings: list[str] = []
    if not mo_ok:
        warnings.append("当前项目缺少 Agent A 规划模块")
    if not b_ok:
        warnings.append("当前项目缺少 Agent B 执行模块或工具目录")
    return {
        "agent_a_backend": agent_a_backend(),
        "agent_b_backend": agent_b_backend(),
        "massomics_root": str(root),
        "massomics_b_root": str(root),
        "code_root": str(root),
        "massomics_available": mo_ok,
        "massomics_b_available": b_ok,
        "massomics_skills_dir": (root / "skills").is_dir(),
        "massomics_chroma": (root / "data" / "chroma").is_dir(),
        "warnings": warnings,
        "description": {
            "agent_a": "使用 plan 生成分析计划，等待用户确认",
            "agent_b": "核对确认记录后调用当前项目的执行器和 MCP 工具",
            "agent_c": "根据本次执行结果出图并撰写报告",
        },
        "abc_contract": "/api/abc/contract",
    }
