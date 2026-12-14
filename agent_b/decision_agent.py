"""Single-step model decision loop for data-aware, recoverable tool execution."""
from __future__ import annotations

import json
from typing import Any, Callable, Literal

from pydantic import BaseModel, Field

from plan.agents.base import BasePlanningAgent


def merge_parameters(base, updates):
    """Merge scientific options without discarding already bound producer inputs."""
    result = {**base, **updates}
    if isinstance(base.get("parameters"), dict) and "parameters" in updates:
        if not isinstance(updates["parameters"], dict):
            raise ValueError("parameters must be an object")
        result["parameters"] = {**base["parameters"], **updates["parameters"]}
    return result


def normalize_decision_parameters(supplied: dict, tool_info: dict,
                                  contracts: list[dict], current: dict | None = None, *,
                                  executor_owned_parameters=()) -> dict:
    """Place only declared producer options inside an MCP wrapper argument."""
    outer = tool_info.get("params") or {}
    owned = {name.removeprefix("parameters.") for name in executor_owned_parameters}
    nested = supplied.get("parameters")
    if isinstance(nested, dict) and owned.intersection(nested):
        raise ValueError(f"producer parameters cannot contain bound resource fields: {sorted(owned.intersection(nested))}")
    if "parameters" not in outer:
        result = dict(supplied)
        if "parameters" in result:
            nested = result.pop("parameters")
            if not isinstance(nested, dict):
                raise ValueError("parameters must be an object")
            for name, value in nested.items():
                if name in result and result[name] != value:
                    raise ValueError(f"conflicting flat/nested producer parameter: {name}")
                result[name] = value
        return result
    selected = [contract for contract in contracts if all(
        supplied.get(key, (current or {}).get(key)) == value
        for key, value in (contract.get("when") or {}).items())]
    if nested is not None and not isinstance(nested, dict):
        raise ValueError("parameters must be an object")
    inner = dict(nested or {})
    reserved = {name for contract in selected or contracts for name in contract.get("reserved_parameters", [])}
    forbidden = set(inner) & reserved
    if forbidden:
        raise ValueError(f"producer parameters cannot contain bound resource fields: {sorted(forbidden)}")
    result = dict(supplied)
    if "parameters" in inner:
        raise ValueError("parameters cannot contain another parameters object")
    for name in set(inner) & set(outer):
        value = inner.pop(name)
        if name in result and (type(result[name]) is not type(value) or result[name] != value):
            raise ValueError(f"conflicting flat/nested producer parameter: {name}")
        result[name] = value
    if "parameters" in result:
        result["parameters"] = inner
    if len(selected) != 1:
        return result
    allowed = set(selected[0].get("parameters") or {}) - set(outer)
    unknown = set(inner) - allowed
    if unknown:
        raise ValueError(f"unknown producer parameters: {sorted(unknown)}")
    for name in set(result) & allowed:
        value = result.pop(name)
        if name in inner and (type(inner[name]) is not type(value) or inner[name] != value):
            raise ValueError(f"conflicting flat/nested producer parameter: {name}")
        inner[name] = value
    if inner or "parameters" in result:
        result["parameters"] = inner
    return result


class StepAction(BaseModel):
    action: Literal["inspect_data", "read_tool_manual", "execute", "retry",
                    "switch_tool", "insert_step", "reorder_steps", "skip_scientific"]
    tool_name: str = ""
    parameters: dict[str, Any] = Field(default_factory=dict)
    input_sources: dict[str, str] = Field(default_factory=dict)
    reason: str = ""


class SingleStepDecisionAgent(BasePlanningAgent):
    role = "single_step_decision"
    allowed_fields = frozenset({"goal", "constraints", "step", "alternative_tools", "selected_tool",
                                "alternative_tool_parameters",
                                "attempted_tool_names",
                                "ambiguous_inputs", "data_facts", "tool_contract", "tool_manual", "last_result",
                                "route_context", "repeated_error_hint", "current_parameters",
                                "data_probe_path", "dependency_sources", "executor_owned_parameters"})
    system_prompt = (
        "Decide one action for the current analysis step using supplied data facts and tool contract. "
        "When switching tools, choose only from alternative_tools and never revisit attempted_tool_names. "
        "Return one StepAction. Do not alter scientific data. If evidence shows scientific infeasibility, "
        "choose skip_scientific and explain the objective reason. If the current step, tool signature and "
        "inputs are clear and no prior error exists, choose execute immediately; request inspection or a "
        "manual only when an unknown table structure or an observed tool error needs that evidence."
        " The executor materializes inputs after your decision. Parameters listed in "
        "executor_owned_parameters (including table, rows, feature_ids, sample_ids, feature_namespace, "
        "input_dir, metadata_csv and output_dir when applicable) are supplied by the executor: "
        "never provide or replace them. Execute with only scientific options; use parameters={} "
        "when current scientific options are already correct. Do not repeatedly inspect the same data. "
        "Match the MCP outer argument shape exactly: when scientific options belong to an outer "
        "parameters object, return StepAction.parameters={parameters:{scientific_option:value}}. "
        "Use the selected producer contract to explicitly decide its required scientific options if absent. "
        "For each active ambiguous_inputs port explicitly choose one listed reference in the separate "
        "StepAction.input_sources map using exact port names and artifact:// references. "
        "Use producer and file evidence, check full background versus selected subset. Never guess a path. "
        "When dispatch is declared, choose one complete when combination as outer parameters; "
        "use dependency_sources to pick a compatible route. The executor binds its declared inputs. "
        "inspect_data accepts path/input_dir/metadata_csv; use data_probe_path for the current upstream input."
    )

    def decide(self, context: dict[str, Any]) -> StepAction:
        return self.ask(context,
            instruction="StepAction JSON schema:\n" + json.dumps(StepAction.model_json_schema(), ensure_ascii=False),
            validator=StepAction.model_validate)

    def run_step(self, context: dict[str, Any], *, inspect: Callable[[str], dict],
                 manual: Callable[[str], list[dict]], execute: Callable[[str, dict], dict],
                 on_success: Callable[[dict[str, Any]], None] | None = None,
                 max_actions: int = 40) -> dict[str, Any]:
        """Drive one step; retries are model-directed with a broad loop guard."""
        state = dict(context)
        identical_failures: dict[str, int] = {}
        history: list[dict[str, Any]] = []
        for _ in range(max(1, max_actions)):
            action = self.decide(state)
            if action.action == "inspect_data":
                path = next((action.parameters.get(key) for key in
                             ("path", "input_dir", "metadata_csv") if action.parameters.get(key)), "")
                if not path:
                    state["data_facts"] = {"status": "missing_input",
                        "reason": "inspect_data requires path, input_dir, or metadata_csv"}
                else:
                    state["data_facts"] = inspect(str(path))
            elif action.action == "read_tool_manual":
                step = state.get("step") if isinstance(state.get("step"), dict) else {}
                tool = action.tool_name or str(step.get("tool_name") or "")
                state["tool_manual"] = manual(tool)
            elif action.action in {"execute", "retry", "switch_tool"}:
                step = state.get("step") if isinstance(state.get("step"), dict) else {}
                tool = action.tool_name or str(step.get("tool_name") or "")
                outcome = execute(tool, action.parameters)
                history.append({"action": action.action, "tool_name": tool,
                                "parameters": action.parameters, "outcome": outcome})
                if outcome.get("success") is True:
                    if on_success is not None:
                        on_success({"tool_name": tool, "effective_parameters": outcome.get(
                            "effective_parameters", action.parameters),
                            "method_identity": outcome.get("method_identity", tool),
                            "input_paths": outcome.get("input_paths", []),
                            "output_paths": outcome.get("output_paths", []),
                            "metrics": outcome.get("metrics", {})})
                    return {"status": "success", "history": history, "outcome": outcome}
                error_key = json.dumps([tool, action.parameters, outcome.get("error")],
                                       sort_keys=True, ensure_ascii=False, default=str)
                identical_failures[error_key] = identical_failures.get(error_key, 0) + 1
                state["last_result"] = outcome
                if identical_failures[error_key] >= 3:
                    state["repeated_error_hint"] = (
                        "相同工具、参数和错误已连续出现三次；请更换参数或工具，并按工具名查阅手册。")
            elif action.action in {"insert_step", "skip_scientific"}:
                return {"status": "route_change", "action": action.model_dump(mode="json"),
                        "history": history}
        return {"status": "action_budget_exhausted", "history": history,
                "last_result": state.get("last_result")}
