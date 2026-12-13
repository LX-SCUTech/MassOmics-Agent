"""Deterministic identities and resumable supervised invocation records."""
from __future__ import annotations

import hashlib
import json
import re
from itertools import combinations
from pathlib import Path

from plan.schema import SupervisedScope


def contrast_identity(groups):
    encoded = json.dumps(list(groups), ensure_ascii=False, separators=(",", ":"))
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", "_vs_".join(groups)).strip("._")[:64] or "groups"
    return f"{slug}__{hashlib.sha256(encoded.encode()).hexdigest()[:8]}"


def invocation_key(step_number, tool_name, contrast_id):
    return json.dumps([step_number, tool_name, contrast_id], ensure_ascii=False, separators=(",", ":"))


def planned_invocations(step_number, tools, groups, scope=None):
    selected = SupervisedScope.model_validate(scope or {})
    rows = []
    ordered = list(dict.fromkeys(groups))
    pairs = selected.selected_pairs if selected.opls_da_mode == "selected_pairs" else list(combinations(ordered, 2))
    pairs = list(dict.fromkeys(pairs))
    if any(first not in ordered or second not in ordered for first, second in pairs):
        from src.module_handoff import GroupSelectionError
        raise GroupSelectionError(f"selected supervision groups are absent from biological metadata; "
                                  f"可选组 {ordered}，请用 supervised_scope.selected_pairs 修正")
    for tool in tools:
        if tool == "statistics_supervised_pls_da":
            cohorts = [ordered] if selected.include_pls_da else []
        elif tool == "statistics_supervised_opls_da":
            cohorts = pairs if selected.opls_da_mode != "none" else []
        else:
            continue
        for cohort in cohorts:
            identity = contrast_identity(cohort)
            rows.append({"pairwise": cohorts is pairs, "tool_name": tool, "groups": list(cohort), "contrast_id": identity,
                         "invocation_key": invocation_key(step_number, tool, identity)})
    return rows


def execution_signature(tool_name, groups, parameters, upstream_identities):
    values = {name: value for name, value in parameters.items()
              if name not in {"output_dir", "table", "data", "rows", "candidates"}}
    payload = [tool_name, list(groups), values, upstream_identities]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str,
                                     separators=(",", ":")).encode()).hexdigest()


def reusable_invocation(receipt, signature):
    if receipt.get("status") != "success" or receipt.get("execution_signature") != signature:
        return False
    output = Path(receipt.get("output_dir") or "")
    paths = receipt.get("output_paths") or []
    return output.is_dir() and bool(paths) and all(Path(path).exists() for path in paths)


def biological_groups(metadata_path):
    from src.tool_capabilities import statistical_metadata_groups

    biological, _observed = statistical_metadata_groups(metadata_path)
    return list(dict.fromkeys(biological))


def stage_signature(stage, effective, manifest):
    """Bind the approved route, actual options and current input identities."""
    from agent_b.plan_facts import _public_parameters

    planned = stage.extra.get("_logical_parameters", stage.parameters)
    inputs = dict(planned)
    binding = stage.extra.get("module_input_binding") or {}
    if binding.get("source"):
        inputs["binding_source"] = binding["source"]
    inputs.update({f"source_{i}": source for i, source in
                   enumerate(stage.extra.get("dependency_sources", []))})
    for key, value in effective.items():
        if key != "output_dir" and key.endswith(("_csv", "_dir", "_path", "_file")):
            inputs.setdefault(key, value)
    payload = {"plan": _public_parameters(planned), "required_outputs": stage.extra.get("required_output_options"), "effective": _public_parameters(effective),
               "binding": stage.extra.get("module_input_binding"),
               "dependencies": stage.extra.get("depends_on"), "sources": stage.extra.get("dependency_sources")}
    return execution_signature(stage.tool, [], payload, upstream_identities(inputs, manifest))


def upstream_identities(parameters, manifest=None):
    identities = []
    for name, value in sorted(parameters.items()):
        if isinstance(value, dict):
            identities.extend(upstream_identities(value, manifest))
            continue
        if name in {"output_dir", "contrast_id"} or not isinstance(value, str) or not value or not (
                name.endswith(("_dir", "_file", "_csv", "_path", "_mgf", "_source"))
                or name.startswith("source_") or value.startswith(("artifact://", "/", "./", "../"))):
            continue
        identity = manifest.identity(value) if manifest is not None else None
        if identity is not None:
            identities.append(identity)
            continue
        path = Path(value)
        if path.exists():
            paths = [path] if path.is_file() else sorted(item for item in path.iterdir() if item.is_file())
            identities.extend({"path": str(item.resolve()), "size": item.stat().st_size,
                               "mtime_ns": item.stat().st_mtime_ns} for item in paths)
    return identities
