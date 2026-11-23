import re

def requests_permutation_view(request: dict) -> bool:
    """Share A/C's interpretation of each actual supervised validation view."""
    from agent_c.compat.plot_contract import score_plot_specs, supervised_method_names

    kind = str(request.get("chart_type") or request.get("plot_type") or "")
    if kind in {spec.plot_type for spec in score_plot_specs() if spec.plot_type.endswith("_permutation")}:
        return True
    text = " ".join(str(request.get(key) or "")
                    for key in ("name", "title", "description", "purpose"))
    return bool(re.search(r"permutation|置换", text, re.I)
                and bool(supervised_method_names(kind + " " + text)))



def _same_parameter_value(tool: str, parameter: str, left, right) -> bool:
    if left == right:
        return True
    # MCP validates numeric strings as numbers. Do not report a scientific
    # deviation merely because the planner serialized 0.02 as "0.02".
    try:
        from src.tool_registry import get_tool_registry
        schema = get_tool_registry().get(tool, {}).get("params", {}).get(parameter, {})
        branches = schema.get("anyOf") or [schema]
        if any(branch.get("type") == "boolean" for branch in branches):
            values = {"true": True, "false": False}
            normalized_left = values.get(left.casefold(), left) if isinstance(left, str) else left
            normalized_right = values.get(right.casefold(), right) if isinstance(right, str) else right
            return normalized_left == normalized_right
        if any(branch.get("type") == "object" for branch in branches):
            import json
            normalized_left = json.loads(left) if isinstance(left, str) else left
            normalized_right = json.loads(right) if isinstance(right, str) else right
            return normalized_left == normalized_right
        numeric = any(branch.get("type") in {"number", "integer"} for branch in branches)
        if numeric and not isinstance(left, bool) and not isinstance(right, bool):
            return float(left) == float(right)
    except (ImportError, TypeError, ValueError):
        pass
    return False
