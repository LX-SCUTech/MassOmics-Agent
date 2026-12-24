"""Check the active catalog against MCP and start shared route planning."""
from typing import Any

import config as cfg
from src.runtime_identity import pinned_runtime


def _catalog() -> dict[str, Any]:
    from src.tool_registry import RuntimeCapabilityError, get_runtime_catalog

    try:
        return get_runtime_catalog(cfg.MOA_TOOL_CATALOG_PATH)
    except RuntimeCapabilityError as exc:
        raise CatalogRuntimeError(str(exc)) from exc


def _runtime_registry() -> dict[str, Any]:
    """Load the live MCP registry lazily when checking a planning request."""
    from src.tool_registry import get_tool_registry

    return get_tool_registry()


class CatalogRuntimeError(RuntimeError):
    pass


def validate_catalog_runtime() -> dict[str, Any]:
    """Validate that every supported catalog entry points to a live MCP tool."""
    from src.tool_registry import check_registered_tools

    try:
        registry = _runtime_registry()
    except Exception as exc:
        raise CatalogRuntimeError(f"MCP 注册表加载失败: {type(exc).__name__}: {exc}") from exc
    _, problems = check_registered_tools(_catalog(), registry)
    if problems:
        raise CatalogRuntimeError("MOA catalog 与 MCP 注册表不一致: " + ", ".join(problems))
    return registry


class PlanConstraintError(RuntimeError):
    """保留失败候选、路线问题、错误来源和实际尝试次数。"""

    def __init__(self, violations: list[dict[str, Any]], candidate: dict | None = None,
                 *, phase: str = "", origin: str = "model", attempts: int = 0):
        self.violations = violations
        self.candidate = candidate
        self.phase = phase
        self.origin = origin
        self.attempts = attempts
        parts = []
        for item in violations:
            label = f"Step {item.get('step')}" if item.get("step") else "计划"
            tool = item.get("tool") or item.get("path") or ""
            note = item.get("note") or item.get("type")
            parts.append(f"{label}: {tool} ({note})" if tool else f"{label}: {note}")
        details = "；".join(parts)
        meta = ", ".join(filter(None, [
            f"阶段={phase}" if phase else "",
            f"来源={origin}" if origin else "",
            f"尝试={attempts}次" if attempts else "",
        ]))
        prefix = f"[{meta}] " if meta else ""
        super().__init__(f"{prefix}无法生成满足当前 MCP 能力约束的计划: {details}")


@pinned_runtime()
def plan_with_tool_check(planner, kb, goal, data_path, data_desc, references="", data_inspect="",
                         max_rounds=3, data_profile=None, user_description=None):
    validate_catalog_runtime()
    return planner.orchestrator.run_initial_planning(kb=kb, goal=goal, data_path=data_path,
        data_desc=data_desc, references=references, data_inspect=data_inspect,
        max_rounds=max_rounds, data_profile=data_profile, user_description=user_description)
