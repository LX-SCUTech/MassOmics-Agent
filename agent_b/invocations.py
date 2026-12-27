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


def planned_invocations(step_number, tools, groups, scope=None, *, controls=()):
    selected = SupervisedScope.model_validate(scope or {})
    rows = []
    ordered = list(dict.fromkeys(groups))
    analysis = selected.analysis_groups(ordered, controls) if selected.group_mapping else ordered
    pairs = selected.selected_pairs if selected.opls_da_mode == "selected_pairs" else list(combinations(ordered, 2))
    pairs = list(dict.fromkeys(pairs))
    if any(first not in ordered or second not in ordered for first, second in pairs):
        from src.module_handoff import GroupSelectionError
        raise GroupSelectionError(f"selected supervision groups are absent from biological metadata; "
                                  f"可选组 {ordered}，请修改计划并重新确认组对")
    for tool in tools:
        if tool == "statistics_supervised_pls_da":
            cohorts = [analysis] if selected.include_pls_da else []
        elif tool == "statistics_supervised_opls_da":
            if selected.group_mapping:
                raise ValueError("组对分析不支持分组映射，请重新确认计划")
            cohorts = pairs if selected.opls_da_mode != "none" else []
        else:
            continue
        for cohort in cohorts:
            identity = contrast_identity(cohort)
            rows.append({"pairwise": cohorts is pairs, "tool_name": tool, "groups": list(cohort), "contrast_id": identity,
                         "invocation_key": invocation_key(step_number, tool, identity)})
            if selected.group_mapping:
                rows[-1].update(original_groups=ordered, group_mapping=selected.group_mapping)
    return rows


def execution_signature(tool_name, groups, parameters, upstream_identities):
    values = {name: value for name, value in parameters.items()
              if name not in {"output_dir", "table", "data", "rows", "candidates"}}
    payload = [tool_name, list(groups), values, upstream_identities]
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str,
                                     separators=(",", ":")).encode()).hexdigest()


def output_identities(receipt, run_dir=None):
    from src.artifact_manifest import _file_identity

    return [_file_identity(str(Path(run_dir or ".") / path)) for path in receipt.get("output_paths") or []]


def result_hashes(receipt, run_dir=None):
    """Fingerprint published scientific tables and audits only, never raw acquisitions."""
    from src.table_contracts import table_sha256

    hashes = {}
    for raw in receipt.get("output_paths") or ():
        path = Path(run_dir or ".") / raw
        if path.suffix.lower() in {".csv", ".tsv", ".json"} and not path.is_dir():
            hashes[str(path.resolve())] = table_sha256(path)
    return hashes


def reusable_invocation(receipt, signature, *, run_dir=None):
    if receipt.get("status") != "success" or receipt.get("execution_signature") != signature:
        return False
    output_dir = receipt.get("output_dir") or (receipt.get("effective_parameters") or {}).get("output_dir")
    if not output_dir:
        return False
    base = Path(run_dir or ".")
    if run_dir and receipt.get("reused_from_run_dir"):
        from src.active_artifacts import allowed_run_roots
        raw_source = Path(receipt["reused_from_run_dir"])
        if raw_source.is_symlink():
            return False
        source = raw_source.resolve()
        if (source not in allowed_run_roots(base)[1:] or not receipt.get("output_identities")
                or not (source / "plan_final.json").is_file()):
            return False
        base = source
    root = (base / output_dir).resolve()
    if not root.is_dir() or (run_dir and not root.is_relative_to(base.resolve())):
        return False
    paths = {(base / path).resolve() for path in receipt.get("output_paths") or []} - {root}
    if not paths or any(not path.is_file() or not path.is_relative_to(root) for path in paths):
        return False
    if "output_identities" in receipt and receipt["output_identities"] != output_identities(receipt, base):
        return False
    return "result_sha256" not in receipt or receipt["result_sha256"] == result_hashes(receipt, base)


def biological_groups(metadata_path):
    from src.tool_capabilities import statistical_metadata_groups

    biological, _observed = statistical_metadata_groups(metadata_path)
    return list(dict.fromkeys(biological))


class InsufficientGroups(ValueError):
    """The confirmed supervised comparison has fewer than two biological groups."""


def stage_invocations(stage, metadata, *, required_tool=None, matrix_input=None):
    from src.tool_capabilities import statistical_metadata_groups

    tools = stage.extra.get("step_tools") or [stage.tool]
    if required_tool and (not isinstance(tools, (list, tuple)) or required_tool not in tools
                          or (stage.tool and stage.tool != required_tool)):
        raise ValueError(f"监督分析工具身份缺失或不一致，无法确认 {required_tool}")
    scope = stage.extra.get("supervised_scope") or {}
    controls = set()
    model_samples = {}
    if scope.get("group_mapping") or matrix_input:
        groups, observed = statistical_metadata_groups(metadata, sample_facts=model_samples)
        controls = set(observed) - set(groups)
    else:
        groups = biological_groups(metadata)
    rows = planned_invocations(stage.extra.get("massomics_step_number", 0),
                               tools, groups, scope, controls=controls)
    if required_tool:
        selected = SupervisedScope.model_validate(scope)
        if ((required_tool == "statistics_supervised_pls_da" and not selected.include_pls_da)
                or (required_tool == "statistics_supervised_opls_da" and selected.opls_da_mode == "none")):
            raise ValueError(f"已确认的比较范围未启用 {required_tool}")
        observed = list(dict.fromkeys(groups))
        if len(observed) < 2:
            raise InsufficientGroups(f"{required_tool} 需要至少两个生物组，当前有 {len(observed)} 个 {observed}，无法比较")
        if not any(row["tool_name"] == required_tool for row in rows):
            raise ValueError(f"监督分析工具 {required_tool} 未生成已确认的比较任务")
    if matrix_input and matrix_input.get("selected_samples"):
        for row in rows:
            scope_groups = set(row.get("original_groups") or row["groups"])
            included, excluded = [], dict(matrix_input["excluded_samples"])
            for sample in matrix_input["selected_samples"]:
                group, role = model_samples[sample]
                if role != "sample":
                    excluded[sample] = role
                elif group not in scope_groups:
                    excluded[sample] = "未选入本次比较"
                else:
                    included.append(sample)
            row["model_samples"] = included
            row["model_exclusions"] = excluded
    return rows


def stage_signature(stage, effective, manifest):
    """Bind the approved route, actual options and current input identities."""
    from agent_b.plan_facts import _public_parameters

    planned = stage.extra.get("_logical_parameters", stage.parameters)
    inputs = dict(planned)
    for ref, path in stage.extra.get("external_files", {}).items():
        inputs[f"source_{ref}"] = path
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
    if stage.tool == "ms_preprocessing_xcms" or stage.tool.startswith("pre_statistics_"):
        payload["measurement_contract"] = "linear_area_with_blank_evidence_v2"
    if stage.tool.startswith("pre_statistics_"):
        payload["background_contract"] = "explicit_blank_only_v1"
    if stage.tool in {"ms_preprocessing_openms", "peak_group_alignment_openms"}:
        payload["sample_binding"] = "centroid_map_identity_v1"
    if stage.tool == "pre_statistics_qc_pipeline":
        payload["qc_contract"] = "observed_qc_paired_holdout_v4"
    if stage.tool == "identification_gnps":
        payload["spectra_contract"] = "paired_view_and_metadata_roles_v2"
    if (stage.tool == "identification_gnps" and effective.get("operation") == "library_search"
            or stage.tool == "pathway_enrichment_ora"):
        from src.runtime_identity import producer_version
        payload["producer_version"] = producer_version(stage.tool)
        inputs.update({f"source_library_{i}": path for i, path in enumerate(effective.get("library_paths") or [])})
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
            paths = [path] if path.is_file() else sorted(item for item in path.rglob("*") if item.is_file())
            identities.extend({"path": str(item.resolve()), "size": item.stat().st_size,
                               "mtime_ns": item.stat().st_mtime_ns} for item in paths)
    return identities


def check_model_audit(directory, contrast_id):
    from src.tools.statistics.supervised._adapter import ANSWER_FILE

    audit = json.loads((Path(directory) / ANSWER_FILE).read_text(encoding="utf-8"))
    if not isinstance(audit, dict) or audit.get("status") != "ok" or audit.get("contrast_id") != contrast_id:
        raise ValueError(f"监督模型审计与预期 contrast_id 不一致 {contrast_id}")


def model_aliases(stage, row):
    return [f"{name}__{row['contrast_id']}" for name in stage.extra.get("publish_artifacts", [])]


def register_model(stage, row, output_dir, manifest):
    if manifest is None:
        return
    aliases = model_aliases(stage, row)
    manifest.register_step_model(stage.extra.get("massomics_step_number", 0),
        {**row, "output_dir": output_dir, "logical_name": aliases[0] if aliases else "",
         "view_kind": "statistics_input"},
        aliases=stage.extra.get("step_model_aliases", stage.extra.get("publish_artifacts", [])))


def restore_model(stage, row, receipt, manifest, run_dir, *, effective=None):
    """Use the same input fingerprint, files and model audit before publishing a comparison."""
    if any(receipt.get(key) != value for key, value in row.items()):
        return False
    params = effective if effective is not None else receipt.get("effective_parameters") or {}
    if (params.get("parameters") or {}).get("group_mapping") != row.get("group_mapping"):
        return False
    if not reusable_invocation(receipt, stage_signature(stage, params, manifest), run_dir=run_dir):
        return False
    directory = receipt["output_dir"]
    try:
        check_model_audit(directory, row["contrast_id"])
    except (ValueError, OSError):
        return False
    if manifest is not None:
        manifest.publish(model_aliases(stage, row), producer_stage=stage.stage, tool_name=stage.tool,
            output_dir=directory, structured=receipt.get("structured") or {"files_created": receipt["output_paths"]},
            contrast_id=row["contrast_id"], module=stage.extra.get("module", ""),
            submodule=stage.extra.get("submodule", ""), parameters=params)
        register_model(stage, row, directory, manifest)
    return True


def reusable_comparison_evidence(stage):
    receipts = stage.extra.get("resume_invocations") or {}
    return [{key: receipts[k].get(key) for key in ("contrast_id", "groups", "effective_parameters", "metrics")}
            for k in stage.extra.get("verified_invocations", [])]


def retain_verified_models(stage, manifest, retained):
    """Withdraw superseded comparisons from the live manifest and reuse count."""
    verified = stage.extra.get("verified_invocations", [])
    if manifest is not None:
        for key in set(verified) - set(retained):
            row = stage.extra["resume_invocations"][key]
            manifest.unpublish_step_model(stage.extra["massomics_step_number"], key,
                                          aliases=model_aliases(stage, row))
    verified[:] = retained


def invalidate_comparison(receipt, reason):
    return {key: receipt[key] for key in ("pairwise", "tool_name", "groups", "contrast_id", "invocation_key")} | {
        "status": "pending", "error": reason}


def prime_models(stage, fact, manifest, run_dir, *, affected):
    """Retain audited comparisons and revoke stale receipts before a decision can fail."""
    from agent_b.plan_facts import refresh_invocations

    receipts = fact["invocations"]
    number = fact["step_number"]
    metadata = stage.parameters.get("metadata_csv") or (stage.parameters.get("parameters") or {}).get("metadata_csv")
    if not metadata:
        raise ValueError(f"步骤 {number} 缺少监督分析样本分组文件")
    rows = stage_invocations(stage, metadata)
    permission = (stage.extra.get("supervised_scope") or {}).get("permission") or {}
    conditional = permission.get("mode") == "conditional"
    selected = [row for row in rows if row["tool_name"] == stage.tool]
    verified = []
    if conditional and not affected and selected:
        from agent_b.group_review import exploratory_row
        original = selected[0]
        receipt = receipts.get(original["invocation_key"], {})
        if restore_model(stage, original, receipt, manifest, run_dir):
            verified.append(original["invocation_key"])
            try:
                if not fact.get("group_review"):
                    raise ValueError("Missing group review")
                adjusted, _ = exploratory_row(stage, original, run_dir, manifest=manifest, saved=fact["group_review"])
                stage.extra["group_review"] = fact["group_review"]
                if adjusted:
                    rows.append(adjusted)
                    selected.append(adjusted)
            except (OSError, KeyError, ValueError, TypeError):
                # The original remains usable. Reassess only against the current evidence.
                stage.extra["review_pending"] = True
        else:
            affected = True
    expected = [row["invocation_key"] for row in rows]
    changed = expected != fact.get("expected_invocations")
    fact["expected_invocations"] = expected
    for row in selected:
        key = row["invocation_key"]
        receipt = receipts.get(key, {})
        if key in verified or receipt.get("status") != "success":
            continue
        if not affected and restore_model(stage, row, receipt, manifest, run_dir):
            verified.append(key)
            continue
        fact.setdefault("execution_history", []).append(receipt)
        receipts[key] = invalidate_comparison(row, "上游输入、执行指纹、产物或模型审计已失效")
        changed = True
    if changed:
        refresh_invocations(fact)
    stage.extra["pending_invocations"] = [row for row in selected if row["invocation_key"] not in verified]
    stage.extra["pending_comparisons"] = [
        {"groups": row["groups"], "contrast_id": row["contrast_id"]}
        for row in selected if row["invocation_key"] not in verified]
    stage.extra["verified_invocations"] = verified
    stage.extra["resume_invocations"] = receipts
    return bool(selected) and not stage.extra.get("review_pending") and len(verified) == len(selected), changed
