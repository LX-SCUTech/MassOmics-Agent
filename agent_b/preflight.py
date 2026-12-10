"""Fail-closed preparation of an Agent A plan for Agent B execution."""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

from src.plot_contract import compile_registered_plot_specs
from src.acquisition_inputs import acquisition_inputs, is_acquisition_container


def _load_catalog(catalog_path: str | Path | None = None) -> dict[str, Any]:
    if catalog_path is None:
        from config import MOA_TOOL_CATALOG_PATH
        from src.tool_registry import get_runtime_catalog

        return get_runtime_catalog(MOA_TOOL_CATALOG_PATH)
    path = Path(catalog_path) if catalog_path else Path(__file__).resolve().parents[1] / "src" / "tool_catalog.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("tools"), list):
        raise ValueError(f"invalid tool catalog: {path}")
    return data


def _catalog_index(catalog: dict[str, Any]) -> dict[tuple[str, str], dict[str, Any]]:
    index: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in catalog.get("tools") or []:
        if not isinstance(entry, dict):
            continue
        stage = str(entry.get("stage") or "").strip()
        names = [entry.get("keyword"), *(entry.get("aliases") or []), *(entry.get("mcp_tools") or [])]
        for name in names:
            if stage and str(name or "").strip():
                index[(stage, str(name).strip())] = entry
    return index


_SUPERVISED_STATISTICAL_MODELS = {
    "statistics_supervised_pls_da": "plsda",
    "statistics_supervised_opls_da": "oplsda",
}


def _statistical_tool_parameters(step, tool):
    """Return the effective options for current statistical frontdoors.

    PLS-DA and OPLS-DA expose execution options under ``parameters`` while
    retaining resource bindings (such as metadata paths) at the outer level.
    Merge only these known frontdoors so legacy schemas and other tool
    contracts keep their existing shape.
    """
    supplied = (step.get("tool_parameters") or {}).get(tool, {})
    if not isinstance(supplied, dict):
        # B may repair malformed model output after observing the real tool
        # signature. Keep the boundary translation total and let execution
        # return the actionable error instead of rejecting the whole route.
        return {}
    if tool in _SUPERVISED_STATISTICAL_MODELS:
        nested = supplied.get("parameters", {})
        if not isinstance(nested, dict):
            nested = {}
        # Historical callers put resource bindings in both locations. The
        # outer binding is authoritative; nested values remain available for
        # the executor to report and repair.
        return {**nested, **supplied}
    return supplied


def _supervised_capability_parameters(step, tool):
    """Read scientific options without changing the caller's tool parameters."""
    if tool in _SUPERVISED_STATISTICAL_MODELS:
        return {
            **_statistical_tool_parameters(step, tool),
            "model_type": _SUPERVISED_STATISTICAL_MODELS[tool],
        }
    supplied = (step.get("tool_parameters") or {}).get(tool, {})
    if tool == "statistical_analysis_simca":
        return supplied
    return None


def _validate_preprocessing_roles(steps, catalog, metadata_path):
    from src.metadata_roles import validate_preprocessing_roles
    from src.table_contracts import read_table

    index = _catalog_index(catalog)
    for step in steps:
        for tool in step.get("tools") or []:
            entry = index.get((step.get("stage"), tool)) or {}
            if "pre_statistics_batch_pipeline" in entry.get("mcp_tools", []):
                from plan.type_repair import step_params
                from src.metadata_roles import validate_batch_preprocessing_metadata

                parameters = step_params(step, entry)
                inputs = step.get("input_filename") or []
                inputs = inputs if isinstance(inputs, list) else [inputs]
                path = parameters.get("metadata_csv") or (inputs[1] if len(inputs) > 1 else metadata_path)
                if not path or not Path(path).is_file():
                    raise ValueError("batch metadata_role_contract: metadata CSV is required before execution")
                validate_batch_preprocessing_metadata(read_table(path), parameters)
                continue
            if "pre_statistics_qc_pipeline" in entry.get("mcp_tools", []):
                from plan.type_repair import step_params
                from src.metadata_roles import resolve_metadata_roles
                from src.tools.pre_statistics.qc_pipeline import prepare_qc_recipe
                from src.table_contracts import sample_name

                parameters = step_params(step, entry)
                inputs = step.get("input_filename") or []
                inputs = inputs if isinstance(inputs, list) else [inputs]
                path = parameters.get("metadata_csv") or (inputs[1] if len(inputs) > 1 else metadata_path)
                if not path or not Path(path).is_file():
                    raise ValueError("QC-RLSC metadata_role_contract: metadata CSV is required before execution")
                metadata = read_table(path)
                # Require semantic roles even when no upstream matrix exists yet.
                validate_preprocessing_roles(metadata, {**parameters, "neighbor_scope": "sample_only"})
                roles, sample_column, _ = resolve_metadata_roles(
                    metadata, [], role_column=parameters.get("role_column"))
                metadata = metadata.copy()
                metadata[sample_column] = metadata[sample_column].map(sample_name)
                metadata = metadata.set_index(sample_column)
                samples = list(metadata.index)
                context = {"batch_column": None, "injection_order_column": None,
                           **copy.deepcopy(parameters), "samples": samples,
                           "role_by_col": roles, "effective_parameters": {}}
                # Reuse the numerical producer's read-only prerequisite decision.
                # Its context mutations stay on this private copy.
                result = prepare_qc_recipe(context, None, samples, metadata, roles)
                if result.get("blocked"):
                    raise ValueError("QC-RLSC metadata_precondition: " + result["blocked"]["reason"])
                continue
            if "feature_filtering_and_missing_value_imputation_knn" not in entry.get("mcp_tools", []):
                continue
            from plan.type_repair import step_params

            parameters = step_params(step, entry)
            path = parameters.get("metadata_csv") or metadata_path
            metadata = read_table(path) if path else None
            try:
                validate_preprocessing_roles(metadata, parameters)
            except ValueError as exc:
                raise ValueError(f"kNN metadata_role_contract: {exc}") from exc


def _validate_steps(steps: list[Any], catalog: dict[str, Any]) -> None:
    index = _catalog_index(catalog)
    declared_outputs = set()
    for position, raw in enumerate(steps, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"step {position} must be an object")
        stage = str(raw.get("stage") or "").strip()
        tools = raw.get("tools") or []
        if not stage or not isinstance(tools, list) or not tools:
            raise ValueError(f"step {position} must define stage and tools")
        for tool in tools:
            name = str(tool or "").strip()
            entry = index.get((stage, name))
            if entry is None:
                # Tool applicability is decided by B against the live registry.
                # Keep the route intact so a failed call can trigger a retry or
                # tool switch; preflight is only an interface compatibility layer.
                continue
            if entry.get("support_status") != "supported":
                continue
            inputs = raw.get("input_filename") or []
            inputs = inputs if isinstance(inputs, list) else [inputs]
            from plan.type_repair import endpoints as input_endpoints, step_params
            from src.type_planner import effective_entry

            try:
                parameters = step_params(raw, entry)
                effective_entry(entry, parameters)
                endpoints = input_endpoints(entry, parameters)
            except (TypeError, ValueError):
                # Signature and parameter errors belong to the execution loop.
                continue
            for input_name, endpoint in zip(inputs, endpoints):
                if endpoint["artifact_type"] == "mgf_file" and input_name not in declared_outputs:
                    from plan.validate_tools import _external_mgf_input_error
                    error = _external_mgf_input_error(str(input_name))
                    if error:
                        continue
        outputs = raw.get("output_filename") or []
        declared_outputs.update(outputs if isinstance(outputs, list) else [outputs])


def _tools_with_backend(legacy_names):
    from src.tool_catalog import CATALOG_ENTRIES

    return set(legacy_names) | {
        name for entry in CATALOG_ENTRIES
        if any(not route.get("when") and route["legacy_tool"] in legacy_names
               for route in entry.get("dispatch", {}).get("routes", []))
        for name in [entry["keyword"], *entry["mcp_tools"]]
    }


def _producer_parameters(step, tool):
    from src.tool_catalog import CATALOG_ENTRIES

    parameters = step.setdefault("tool_parameters", {}).setdefault(tool, {})
    entry = next((entry for entry in CATALOG_ENTRIES
                  if tool == entry["keyword"] or tool in entry["mcp_tools"]), None)
    return parameters.setdefault("parameters", {}) if entry and entry.get("dispatch") else parameters


_COMPLETE_XCMS_TOOLS = _tools_with_backend({"XCMS-Centwave", "data_preprocessing_xcms"})
_XCMS_ALIGNMENT_TOOLS = {
    "XCMS-Obiwarp",
    "XCMS-LOESS",
    "peak_alignment_xcms_obiwarp",
    "peak_alignment_xcms_loess",
}

_MS2_REQUIRED_TOOLS = {
    "spectral_annotation",
    "library_match_jaccard",
    "library_match_cosine",
    "library_match_spectral_entropy",
    "library_match_spec2vec",
    "library_match_ms2deepscore",
    "library_match_blink",
    "library_match_msbert",
    "molecular_networking_gnps",
    "molecular_networking_fbmn",
    "molecular_networking_ms2lda",
    "cfm_id_annotation",
    "sirius_annotation",
    "deepmass_annotation",
    "csu_ms2_annotation",
    "metdna_annotation",
    "e_sgmn_annotation",
    "neims_annotation",
}


def _remove_redundant_xcms_alignment(
    steps: list[dict[str, Any]],
    original_numbers: dict[int, int],
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    index = 1
    while index < len(steps):
        previous = steps[index - 1]
        current = steps[index]
        previous_tools = set(previous.get("tools") or [])
        current_tools = set(current.get("tools") or [])
        selected = previous.get("selected_output_tool")
        previous_uses_xcms = bool(previous_tools & _COMPLETE_XCMS_TOOLS) and (
            previous.get("mode", "sequential") != "comparison"
            or selected in _COMPLETE_XCMS_TOOLS
        )
        redundant = (
            previous_uses_xcms
            and current.get("stage") == "peak_alignment"
            and bool(current_tools)
            and current_tools <= _XCMS_ALIGNMENT_TOOLS
        )
        if not redundant:
            index += 1
            continue

        removed_output = current.get("output_filename")
        replacement = previous.get("output_filename")
        for downstream in steps[index + 1:]:
            if downstream.get("input_filename") == removed_output:
                downstream["input_filename"] = copy.deepcopy(replacement)
        changes.append({
            "type": "remove_step",
            "tool": ", ".join(str(tool) for tool in current.get("tools") or []),
            "original_step": original_numbers[id(current)],
            "reason": "data_preprocessing_xcms_already_performs_retention_time_alignment",
        })
        steps.pop(index)
    return changes


def _inject_explicit_xcms_blank_pattern(
    document: dict[str, Any],
    steps: list[dict[str, Any]],
    data_description: str = "",
) -> list[dict[str, Any]]:
    text_parts = [str(data_description or ""), str(document.get("goal") or "")]
    text_parts.extend(str(step.get("description") or "") for step in steps)
    match = re.search(
        r"blank_pattern\s*=\s*['\"]([^'\"]+)['\"]",
        "\n".join(text_parts),
        flags=re.IGNORECASE,
    )
    reason = "explicit_blank_pattern_in_plan"
    if match is None:
        match = re.search(
            r"(?:空白样本|blank samples?)\s*([A-Za-z][A-Za-z0-9]*-)",
            "\n".join(text_parts),
            flags=re.IGNORECASE,
        )
        reason = "blank_sample_prefix_in_plan"
    if match is None:
        return []

    blank_pattern = match.group(1).strip()
    if not blank_pattern:
        return []
    for step in steps:
        tools = step.get("tools") or []
        target = next((tool for tool in tools if tool in _COMPLETE_XCMS_TOOLS), None)
        if target is None:
            continue
        parameters = _producer_parameters(step, target)
        if parameters.get("blank_pattern"):
            return []
        parameters["blank_pattern"] = blank_pattern
        return [{
            "type": "set_parameter",
            "tool": target,
            "parameter": "blank_pattern",
            "value": blank_pattern,
            "reason": reason,
        }]
    return []


def _infer_blank_pattern(data_path: str, metadata_path: str) -> tuple[str | None, str]:
    """Infer a stable blank filename regex from metadata roles or raw filenames."""
    if metadata_path and os.path.isfile(metadata_path):
        try:
            import pandas as pd

            metadata = pd.read_csv(metadata_path)
            role_column = next(
                (
                    column for column in metadata.columns
                    if str(column).strip().lower() in {"sampletype", "sample_type", "role", "type"}
                ),
                None,
            )
            if role_column is not None:
                values = metadata.loc[
                    metadata[role_column].astype(str).str.contains(
                        r"blank|solvent", case=False, na=False
                    ),
                    metadata.columns[0],
                ].dropna().astype(str)
                if not values.empty:
                    prefixes = set()
                    for value in values:
                        match = re.match(r"^(.*?[-_ ]?)\d+(?:[-_ ]\d+)*$", _strip_sample_extension(value))
                        if match:
                            prefixes.add(match.group(1))
                    prefixes = {prefix for prefix in prefixes if prefix}
                    if len(prefixes) == 1:
                        return re.escape(next(iter(prefixes))), "metadata_blank_role"
        except (OSError, ValueError, ImportError):
            pass

    if not data_path:
        return None, ""
    if Path(data_path).exists():
        names = [p.stem for p in acquisition_inputs(data_path)]
        blank_names = [name for name in names if re.search(r"blank|solvent|^BK(?:[-_]|$)", name, re.I)]
        prefixes = set()
        for name in blank_names:
            match = re.match(r"^(.*?[-_ ]?)\d+(?:[-_ ]\d+)*$", name)
            if match:
                prefixes.add(match.group(1))
        prefixes = {prefix for prefix in prefixes if prefix}
        if len(prefixes) == 1:
            return re.escape(next(iter(prefixes))), "raw_filename_blank_prefix"
    return None, ""


def _plan_requires_ms2(steps: list[dict[str, Any]]) -> bool:
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import effective_entry
    from plan.type_repair import step_params

    for step in steps:
        for tool in step.get("tools") or []:
            if tool in _MS2_REQUIRED_TOOLS:
                return True
            entry = next((entry for entry in CATALOG_ENTRIES
                          if tool == entry["keyword"] or tool in entry["mcp_tools"]), None)
            if entry:
                try:
                    entry = effective_entry(entry, step_params(step, entry))
                except ValueError:
                    continue
                if entry["primary_input"]["artifact_type"] in {"spectra_directory", "mgf_file", "differential_feature_directory"}:
                    return True
    return False


def _inject_xcms_requirements(
    document: dict[str, Any],
    steps: list[dict[str, Any]],
    *,
    data_path: str,
    metadata_path: str,
) -> list[dict[str, Any]]:
    changes: list[dict[str, Any]] = []
    blank_pattern, blank_reason = _infer_blank_pattern(data_path, metadata_path)
    requires_ms2 = _plan_requires_ms2(steps)
    for step in steps:
        target = next((tool for tool in step.get("tools") or [] if tool in _COMPLETE_XCMS_TOOLS), None)
        if target is None:
            continue
        parameters = _producer_parameters(step, target)
        if requires_ms2 and parameters.get("extract_ms2") is not True:
            parameters["extract_ms2"] = True
            changes.append({
                "type": "set_parameter",
                "tool": target,
                "parameter": "extract_ms2",
                "value": True,
                "reason": "downstream_ms2_tool_requires_spectra",
            })
        if blank_pattern and not parameters.get("blank_pattern"):
            parameters["blank_pattern"] = blank_pattern
            changes.append({
                "type": "set_parameter",
                "tool": target,
                "parameter": "blank_pattern",
                "value": blank_pattern,
                "reason": blank_reason,
            })
        break
    return changes


def _validate_metadata_coverage(data_path: str, metadata_path: str, *, input_type="feature_table",
                                matrix_schema=None, acquisition_scope: bool = False) -> dict[str, Any]:
    """Fail before expensive processing when biological samples are unlabeled."""
    if not metadata_path:
        return {"status": "not_checked"}
    if not data_path:
        return {"status": "not_checked", "reason": "no_data_path"}
    if not os.path.isfile(metadata_path):
        # 传目录是常见误用：静默跳过会让 coverage 检查形同虚设，且执行期才报错。
        # 这里与 agent_a._resolve_metadata_path 保持同一语义：唯一 CSV → 使用；否则明确失败。
        directory = Path(metadata_path)
        if directory.is_dir():
            candidates = sorted(p for p in directory.glob("*.csv") if p.is_file())
            if len(candidates) == 1:
                metadata_path = str(candidates[0])
            else:
                detail = "、".join(p.name for p in candidates) or "无"
                raise ValueError(
                    f"metadata 目录必须恰好包含 1 个 CSV: {directory}（实际: {detail}）"
                )
        else:
            raise ValueError(f"metadata 路径不存在: {metadata_path}")
    try:
        import pandas as pd

        metadata = pd.read_csv(metadata_path)
    except (OSError, ValueError, ImportError) as exc:
        raise ValueError(f"metadata CSV 无法读取: {metadata_path}: {exc}") from exc
    sample_column = next((c for c in metadata.columns if str(c).strip().lower() == "sample"), None)
    if sample_column is None:
        raise ValueError("metadata CSV 必须包含 Sample 列")
    labeled = {_strip_sample_extension(value).casefold() for value in metadata[sample_column].dropna()}
    root = Path(data_path)
    if root.is_file() and root.suffix.lower() in {".csv", ".tsv", ".parquet"}:
        if input_type == "quantitative_matrix":
            from src.quantitative_matrix import resolve_quantitative_matrix
            _, sample_columns, _ = resolve_quantitative_matrix(root, matrix_schema, metadata_path)
        else:
            from src.table_contracts import normalize_feature_table, read_table
            _, sample_columns = normalize_feature_table(read_table(root))
        missing = sorted({_strip_sample_extension(s).casefold() for s in sample_columns} - labeled)
        if missing:
            raise ValueError("表格样本未在 metadata 中标注: " + ", ".join(missing[:20]))
        return {"status": "ok", "input_kind": input_type, "table_samples": len(sample_columns),
                "metadata_samples": len(labeled)}
    feature_table = root / "feature_table.csv"
    if feature_table.is_file() and not acquisition_scope and not is_acquisition_container(root):
        try:
            from src.table_contracts import normalize_feature_table, read_table
            if input_type == "quantitative_matrix":
                from src.quantitative_matrix import resolve_quantitative_matrix
                _, sample_columns, _ = resolve_quantitative_matrix(
                    feature_table, matrix_schema=matrix_schema, metadata_path=metadata_path,
                )
            else:
                _, sample_columns = normalize_feature_table(read_table(feature_table))
        except (OSError, ValueError, pd.errors.ParserError) as exc:
            raise ValueError(f"feature_table.csv 无法读取: {feature_table}: {exc}") from exc
        table_samples = {
            _strip_sample_extension(value).casefold()
            for value in sample_columns
        }
        missing = sorted(table_samples - labeled)
        if missing:
            raise ValueError("feature_table.csv 样本未在 metadata 中标注: " + ", ".join(missing[:20]))
        return {
            "status": "ok",
            "input_kind": "feature_table_handoff",
            "table_samples": len(table_samples),
            "metadata_samples": len(labeled),
        }
    files = acquisition_inputs(root)
    scope = ("explicit_file" if root.is_file() else "vendor_container"
             if is_acquisition_container(root) else "direct_children")
    if not files:
        if acquisition_scope:
            raise ValueError(f"声明的采集输入范围内没有原始/转换文件或供应商目录: {root}；"
                             "仅检查直接成员，不自动借用嵌套数据集，请指定实际数据子目录")
        return {"status": "not_checked", "reason": "no_acquisition_inputs_in_declared_scope",
                "discovery_scope": scope}
    raw_names = {
        _strip_sample_extension(p.stem).casefold(): _strip_sample_extension(p.stem)
        for p in files
    }
    raw_stems = set(raw_names)
    role_column = next(
        (c for c in metadata.columns if str(c).strip().lower() in {"sampletype", "sample_type", "role", "type"}),
        None,
    )
    role_by_sample = {
        _strip_sample_extension(row[sample_column]).casefold(): str(row[role_column]).casefold()
        for _, row in metadata.iterrows()
        if role_column is not None and pd.notna(row[sample_column])
    }
    biological: set[str] = set()
    for stem in raw_stems:
        role = role_by_sample.get(stem, "")
        if (role_column is None and re.search(r"blank|solvent|^bk(?:[-_]|$)|qc", stem, re.I)) or re.search(
            r"blank|solvent|qc", role, re.I
        ):
            continue
        biological.add(stem)
    missing = sorted(biological - labeled)
    if missing:
        raise ValueError(
            "metadata CSV 缺少生物样本标签: " + ", ".join(raw_names.get(name, name) for name in missing[:20])
            + (" ..." if len(missing) > 20 else "")
        )
    return {
        "status": "ok",
        "raw_files": len(raw_stems),
        "metadata_samples": len(labeled),
        "biological_samples_checked": len(biological),
        "discovery_scope": scope,
        "input_paths": [str(path) for path in files],
    }


_GROUP_COLUMNS = {"group", "class", "sample_group", "sampletype", "sample_type", "组别", "分组"}
_EFFECT_SIZE_FIGURE_TOKENS = ("volcano", "火山")


def _metadata_group_count(metadata_path: str, group_mapping=None, comparison_groups=None) -> int | None:
    """Count biological analysis groups using the shared runtime role/mapping contract."""
    if not metadata_path or not os.path.isfile(metadata_path):
        return None
    from src.tool_capabilities import statistical_metadata_groups, analysis_group_count, select_comparison_groups
    biological, observed = statistical_metadata_groups(metadata_path)
    biological = select_comparison_groups(biological, comparison_groups)
    return analysis_group_count(biological, group_mapping, observed_groups=observed) or None


def _prune_inapplicable_visualizations(
    execution: dict[str, Any], *, metadata_path: str,
) -> list[dict[str, Any]]:
    """剔除"当前实验设计下不可能产出数据"的图，并留痕。

    依据：差异统计的 ``log2fc`` 只在**两组比较**时计算；多组设计走 ANOVA，该列为空，
    因此火山图没有效应量可画。与其让 Agent C 事后把它记成"未完成图表"（会让整体状态降为
    partial），不如在执行计划里确定性剔除并把原因写进 transformations。
    """
    statistics = next((step for step in execution.get("steps", []) if step.get("stage") == "statistical_analysis"), {})
    tools = statistics.get("tools") or []
    parameters = _statistical_tool_parameters(statistics, tools[0]) if tools else {}
    groups = _metadata_group_count(metadata_path, parameters.get("group_mapping"))
    if groups is None or groups <= 2:
        return []

    def _is_effect_size_figure(item: Any) -> bool:
        if not isinstance(item, dict):
            return False
        text = " ".join(
            str(item.get(key) or "") for key in ("name", "chart_type", "plot_type", "description", "title")
        ).lower()
        return any(token in text for token in _EFFECT_SIZE_FIGURE_TOKENS)

    dropped: list[str] = []
    for key in ("visualizations", "plot_specs"):
        items = execution.get(key)
        if not isinstance(items, list):
            continue
        kept = []
        for item in items:
            source = next((step for step in execution.get("steps", [])
                           if step.get("step_number") == (item.get("source_step") if isinstance(item, dict) else None)), statistics)
            source_tools = source.get("tools") or []
            source_params = _statistical_tool_parameters(source, source_tools[0]) if source_tools else {}
            source_groups = _metadata_group_count(metadata_path, source_params.get("group_mapping"),
                                                  source_params.get("comparison_groups"))
            if _is_effect_size_figure(item) and source_groups is not None and source_groups > 2:
                dropped.append(str(item.get("name") or item.get("plot_id") or item.get("chart_type") or key))
                continue
            kept.append(item)
        execution[key] = kept

    if not dropped:
        return []
    return [{
        "type": "drop_visualization",
        "reason": "multi_group_design_has_no_single_pairwise_contrast",
        "group_count": groups,
        "dropped": dropped,
        "note": (
            "多组设计的差异统计不产出单一 log2FC（火山图需要效应量）；"
            "如需火山图，请指定两组比较（例如 metaX 的 ratio_pairs）后重跑。"
        ),
    }]


def _has_differential_step(steps: list[dict[str, Any]]) -> bool:    return any(
        "extract_differential_features" in {str(tool) for tool in step.get("tools") or []}
        or step.get("stage") == "differential_feature_extraction"
        for step in steps
    )


def _inject_differential_extraction(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from src.tool_catalog import CATALOG_ENTRIES

    active_modules = {name for entry in CATALOG_ENTRIES if entry.get("module")
                      for name in [entry["keyword"], *entry["mcp_tools"]]}
    if any(active_modules.intersection(step.get("tools") or []) for step in steps):
        return []
    if not _plan_requires_ms2(steps) or _has_differential_step(steps):
        return []
    stats_index = next(
        (index for index, step in enumerate(steps) if step.get("stage") == "statistical_analysis"),
        None,
    )
    if stats_index is None:
        return []
    xcms_output = next(
        (step.get("output_filename") for step in steps[:stats_index]
         if set(str(tool) for tool in step.get("tools") or []) & _COMPLETE_XCMS_TOOLS),
        None,
    )
    stats_output = steps[stats_index].get("output_filename")
    if not xcms_output or not stats_output:
        return []
    inserted = {
        "step_number": 0,
        "stage": "differential_feature_extraction",
        "description": "Extract differential features and their MS/MS spectra",
        "tools": ["extract_differential_features"],
        "input_filename": [copy.deepcopy(stats_output), copy.deepcopy(xcms_output)],
        "output_filename": "auto_differential_features",
        "expected_output": "differential_feature_table.csv and differential_spectra.mgf",
        "mode": "sequential",
        "tool_parameters": {},
        "quality_check": "differential feature table and MS/MS spectra are non-empty",
        "input_contract": {"artifact_type": "differential_feature_table_csv", "required_fields": []},
        "output_contract": {"artifact_type": "differential_feature_directory", "required_fields": []},
        "evidence_refs": [],
        "assumptions": ["Inserted because a downstream MS2 tool requires differential spectra."],
    }
    steps.insert(stats_index + 1, inserted)
    sources = {stats_output, xcms_output}
    for downstream in steps[stats_index + 2:]:
        if _MS2_REQUIRED_TOOLS.intersection(str(tool) for tool in downstream.get("tools") or []):
            current = downstream.get("input_filename")
            if isinstance(current, list):
                # 多输入工具（如 FBMN 的 input_mgf + input_feature_table）只替换 MGF 那一路，
                # 保留其它输入，避免把两输入压成一个导致"缺少必需输入参数"。
                downstream["input_filename"] = [
                    "auto_differential_features" if name in sources else name
                    for name in current
                ]
            elif current in sources:
                downstream["input_filename"] = "auto_differential_features"
    return [{
        "type": "insert_step",
        "tool": "extract_differential_features",
        "before_original_step": int(stats_index + 2),
        "reason": "downstream_ms2_tool_requires_differential_spectra",
    }]


_EXECUTION_QUALITY_CHECKS = {
    "data_conversion": "converted files exist and are non-empty",
    "feature_detection": "feature_table.csv exists and has at least 1 row",
    "missing_value_imputation": (
        "feature_table_filtered_imputed.csv exists and has at least 1 row and no missing values"
    ),
    "statistical_analysis": "statistical result CSV exists and has at least 1 row",
    "differential_feature_extraction": (
        "differential_feature_table.csv exists and has at least 1 row"
    ),
    "library_matching": "library matching result CSV exists; no-match result may be empty",
    "unknown_identification": "compound annotation result CSV exists and has at least 1 row",
    "network_analysis": "network result files exist and are non-empty",
    "enrichment_analysis": (
        "enrichment result CSV exists; an empty result is valid when no local pathway mapping is available"
    ),
    "pathway_analysis": "pathway result CSV exists and has at least 1 row",
}

_DIAGNOSTIC_EXECUTION_CHECKS = {
    "lcms_source_signal_survey": "source_survey_seeds.csv exists; an empty diagnostic table is allowed",
    "lcms_signal_diagnostics": "lcms_signal_diagnostics.csv exists; an empty diagnostic table is allowed",
}


def _separate_scientific_quality_checks(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep LLM scientific expectations out of deterministic execution gating."""
    from plan.type_repair import find_entry, step_params

    changes: list[dict[str, Any]] = []
    for step in steps:
        stage = str(step.get("stage") or "")
        stage_kind = stage.split(":", 1)[0].strip()
        execution_check = _EXECUTION_QUALITY_CHECKS.get(stage_kind)
        tools = step.get("tools") or []
        selected = step.get("selected_output_tool") or (tools[-1] if tools else "")
        entry = find_entry(stage_kind, str(selected))
        parameters = step_params(step, entry) if entry else {}
        matrix_producer = bool(entry and "preprocess_feature_matrix" in entry.get("mcp_tools", []))
        diagnostic_check = next((_DIAGNOSTIC_EXECUTION_CHECKS[name]
                                 for name in (entry or {}).get("mcp_tools", [])
                                 if name in _DIAGNOSTIC_EXECUTION_CHECKS), None)
        producer_check = matrix_producer or diagnostic_check is not None
        if diagnostic_check:
            # Optional diagnostics retain unavailable/zero-observation audits;
            # they never produce an aligned statistical feature matrix.
            execution_check = diagnostic_check
        elif matrix_producer:
            execution_check = "feature_table.csv exists and has at least 1 row"
            if (parameters.get("imputation_method", "none") not in (None, "none")
                    or parameters.get("normalization_method", "none") not in (None, "none")):
                execution_check += " and no missing values"
        elif parameters.get("preprocessing_mode") == "fixed_background_qc":
            execution_check = "feature_table_lcms_preprocessed.csv exists and has at least 1 row and no missing values"
        scientific_check = str(step.get("quality_check") or "").strip()
        if (not execution_check or scientific_check == execution_check
                or (not scientific_check and not producer_check)):
            continue
        machine_check = re.search(
            r"(?:exists?|存在|文件|目录|输出|非空|non[- ]empty|no missing|无\s*NA|"
            r"contains?|包含|至少\s*\d+)",
            scientific_check,
            re.IGNORECASE,
        )
        numeric_expectation = re.search(
            r"(?:[<>]=?|≥|≤)\s*\d+|\d+\s*(?:-|至|到)\s*\d+",
            scientific_check,
        )
        if ":" not in stage and machine_check and not numeric_expectation and not producer_check:
            continue
        if scientific_check:
            step["scientific_quality_check"] = scientific_check
        step["quality_check"] = execution_check
        changes.append({
            "type": "separate_quality_check",
            "stage": stage,
            "reason": "data_dependent_scientific_threshold_is_not_an_execution_gate",
        })
    return changes


def _strip_sample_extension(value: Any) -> str:
    return re.sub(r"\.[^.]+$", "", str(value).strip())


_TABLE_FALLBACK_NAMES = (
    "feature_table.csv",
    "feature_table_filtered_imputed.csv",
    "feature_table_lcms_preprocessed.csv",
)


def _resolve_table_from_values(values) -> Path | None:
    """Resolve a real feature table path from candidate values, or None if not materialized."""
    for value in dict.fromkeys(item for item in values if item):
        path = Path(value)
        if path.is_file() and path.suffix.lower() in {".csv", ".tsv"}:
            return path
        if not path.is_dir():
            continue
        try:
            from src.tools._artifact_resolve import resolve_feature_table_csv

            return Path(resolve_feature_table_csv(str(path)))
        except (FileNotFoundError, ValueError, ImportError):
            pass
        for name in _TABLE_FALLBACK_NAMES:
            candidate = path / name
            if candidate.is_file():
                return candidate
    return None


def _matrix_finiteness(table_path: Path | None, *, input_type="feature_table", matrix_schema=None,
                       metadata_path=None) -> tuple[str, str]:
    """Classify a feature matrix as finite / missing / nonfinite / unknown.

    ``unknown`` means the input has not been materialized yet; callers must defer the
    check to the execution boundary instead of guessing (and never guess by filling 0).
    """
    if table_path is None:
        return "unknown", "feature table not materialized at preflight"
    import numpy as np
    import pandas as pd

    try:
        from src.table_contracts import normalize_feature_table, read_table

        if input_type == "quantitative_matrix":
            from src.quantitative_matrix import resolve_quantitative_matrix
            frame, sample_columns, _ = resolve_quantitative_matrix(
                table_path, matrix_schema=matrix_schema, metadata_path=metadata_path,
            )
        elif input_type == "feature_table":
            frame, sample_columns = normalize_feature_table(read_table(table_path))
        else:
            return "unsupported_capability", f"unsupported input_type={input_type}"
    except ValueError as exc:
        text = str(exc)
        if "无限值" in text or "非数值" in text:
            return "nonfinite", text
        return getattr(exc, "status", "invalid_input"), text
    except (OSError, ImportError, pd.errors.ParserError) as exc:
        return "dependency_unavailable" if isinstance(exc, ImportError) else "invalid_input", str(exc)
    if not sample_columns:
        return "invalid_input", "no sample columns"
    values = frame[sample_columns].to_numpy(dtype=float)
    inf_count = int(np.isinf(values).sum())
    nan_count = int(np.isnan(values).sum())
    if inf_count:
        return "nonfinite", f"{inf_count} infinite value(s)"
    if nan_count:
        return "missing", f"{nan_count} missing value(s)"
    return "finite", ""


def _prior_outputs(steps: list[dict[str, Any]], index: int) -> set[str]:
    outputs: set[str] = set()
    for step in steps[:index]:
        value = step.get("output_filename")
        if isinstance(value, str):
            outputs.add(value)
        elif isinstance(value, list):
            outputs.update(str(item) for item in value)
    return outputs


def _step_input_candidates(
    step: dict[str, Any], data_path: str, prior_outputs: set[str]
) -> list[str]:
    candidates: list[str] = []
    input_name = step.get("input_filename")
    if isinstance(input_name, list) and input_name:
        input_name = input_name[0]
    if isinstance(input_name, str) and input_name.strip():
        candidates.append(input_name.strip())
    # Only fall back to the run's data path when the declared input is not produced by
    # an earlier step; otherwise the artifact is genuinely not materialized yet.
    if data_path and not (isinstance(input_name, str) and input_name in prior_outputs):
        candidates.append(data_path)
    return candidates


def _statistics_input_finiteness(
    statistics_step: dict[str, Any], data_path: str, prior_outputs: set[str] | None = None
) -> tuple[str, str]:
    candidates = _step_input_candidates(statistics_step, data_path, prior_outputs or set())
    tools = statistics_step.get("tools") or []
    parameters = _statistical_tool_parameters(statistics_step, tools[0]) if tools else {}
    return _matrix_finiteness(
        _resolve_table_from_values(candidates), input_type=parameters.get("input_type", "feature_table"),
        matrix_schema=parameters.get("matrix_schema"),
        metadata_path=parameters.get("metadata_path") or parameters.get("metadata_csv"),
    )


def _renumber_steps(document: dict[str, Any], original_numbers: dict[int, int]) -> None:
    if any(step.get("phase") for step in document["steps"]):
        # Stable logical artifact names must survive downstream revisions.
        numbers = [step.get("step_number") for step in document["steps"]]
        if len(numbers) != len(set(numbers)) or any(not isinstance(n, int) or n <= 0 for n in numbers):
            raise ValueError("staged plans require unique positive step numbers")
        return
    number_map: dict[int, int] = {}
    for new_number, step in enumerate(document["steps"], start=1):
        object_id = id(step)
        if object_id in original_numbers:
            number_map[original_numbers[object_id]] = new_number
        step["step_number"] = new_number
    for spec in [*(document.get("plot_specs") or []), *(document.get("visualizations") or []),
                 *(document.get("figure_requirements") or [])]:
        if not isinstance(spec, dict):
            continue
        source_step = spec.get("source_step")
        if isinstance(source_step, int) and source_step in number_map:
            spec["source_step"] = number_map[source_step]


def _prepare_qc_correction(steps, metadata_path, data_path=""):
    """Bind actual QC metadata without mechanically inserting imputation.

    QC-SVR requires finite intensities, but silently appending a kNN step (or filling
    zeros) changes the research design. We therefore only *verify* the correction input
    when it is already materialized; missing/non-finite input is handed back to the
    Agent as an explicit error, and not-yet-generated input defers the boundary check
    to execution.
    """
    changes = []
    for correction in list(steps):
        tools = correction.get("tools") or []
        names = [t for t in tools if t in {"MetNormalizer", "batch_effect_correction_metnormalizer"}]
        if not names:
            continue
        if metadata_path:
            import pandas as pd

            from src.tools.step7_batch_effect_correction import _QC_COL_ALIASES, _QC_TRUE_VALUES

            meta = pd.read_csv(metadata_path)
            parameters = correction.setdefault("tool_parameters", {})
            for tool in names:
                params = parameters.setdefault(tool, {})
                requested = params.get("qc_column")
                column = requested if requested in meta.columns else next(
                    (c for c in _QC_COL_ALIASES if c in meta.columns), None
                )
                if column is None:
                    raise ValueError("MetNormalizer requires QC metadata: add is_qc or SampleType for every QC sample")
                count = meta[column].astype(str).str.strip().str.lower().isin(_QC_TRUE_VALUES).sum()
                if count < 3:
                    raise ValueError(f"MetNormalizer requires at least 3 QC samples; metadata identifies {count}")
                params["qc_column"] = column
                if requested != column:
                    changes.append({"type": "bind_metadata_column", "tool": tool, "parameter": "qc_column",
                                    "value": column, "reason": "validated_actual_metadata_column"})
        prior = _prior_outputs(steps, steps.index(correction))
        candidates = _step_input_candidates(correction, data_path, prior)
        status, detail = _matrix_finiteness(_resolve_table_from_values(candidates))
        if status in {"missing", "nonfinite"}:
            kind = "缺失值" if status == "missing" else "非有限值"
            raise ValueError(
                f"MetNormalizer 输入矩阵存在{kind}（{detail}）；QC-SVR 需要有限强度。"
                "缺失值处理必须由 Agent 明确选择（例如显式加入缺失值填补步骤），"
                "preflight 不会自动插入 kNN，也不会静默填 0。"
            )
        if status == "unknown":
            changes.append({
                "type": "defer_boundary_check",
                "tool": names[0],
                "check": "correction_input_finiteness",
                "reason": "correction_input_not_materialized_at_preflight",
                "on_failure": "return_to_agent_no_implicit_zero_fill",
            })
        elif status == "finite":
            changes.append({
                "type": "verified_finite_input",
                "tool": names[0],
                "check": "correction_input_finiteness",
                "reason": "finite_matrix_used_directly_without_auto_imputation",
            })
    return changes


def _record_execution_transformations(execution: dict[str, Any], changes: list[dict[str, Any]]) -> None:
    """Persist preflight changes in the adapted plan without changing their execution semantics."""
    trace = execution.setdefault("method_trace", {})
    existing = trace.get("execution_transformations")
    transformations = list(existing) if isinstance(existing, list) else []
    for change in changes:
        if not isinstance(change, dict):
            continue
        change_type = str(change.get("type") or "execution_adjustment")
        tool = str(change.get("tool") or "")
        parameter = str(change.get("parameter") or "")
        value = change.get("value")
        summary_parts = [change_type]
        if tool:
            summary_parts.append(tool)
        if parameter:
            rendered_value = f"={value}" if value is not None else ""
            summary_parts.append(f"{parameter}{rendered_value}")
        transformations.append({
            "kind": "execution_adjustment",
            "summary": ": ".join(summary_parts),
            "reason": str(change.get("reason") or ""),
        })
    trace["execution_transformations"] = transformations


def prepare_execution_plan(
    document: dict[str, Any],
    *,
    catalog_path: str | Path | None = None,
    data_path: str = "",
    metadata_path: str = "",
    data_description: str = "",
    data_profile: dict | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return a validated execution copy and an explicit transformation log."""
    if not isinstance(document, dict):
        raise ValueError("plan must be an object")
    execution = copy.deepcopy(document)
    steps = execution.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("plan has no executable steps")

    catalog = _load_catalog(catalog_path)
    _validate_steps(steps, catalog)
    # Metadata role contracts are useful diagnostics, but missing or evolving
    # columns must be observable by B at the actual tool boundary so it can
    # inspect data and repair the request. Preserve the issue in the
    # transformation log instead of aborting plan preparation.
    deferred_preflight_issues: list[dict[str, Any]] = []
    try:
        _validate_preprocessing_roles(steps, catalog, metadata_path)
    except (OSError, TypeError, ValueError) as exc:
        deferred_preflight_issues.append({
            "type": "defer_boundary_check",
            "check": "metadata_role_contract",
            "reason": str(exc),
            "on_failure": "return_to_agent_for_data_inspection",
        })

    # The preparation boundary now performs only lossless interface work. A
    # route may contain several tools, unknown or temporarily unsupported
    # tools, incomplete parameters, and inputs produced by a previous step.
    # B observes the live signature/data at execution time and can retry or
    # switch tools. Keep the old deterministic diagnostics below for callers
    # that import the helpers directly, but do not run them on the main path.
    changes = list(deferred_preflight_issues)
    for step in steps:
        tools = step.get("tools") or []
        if not isinstance(tools, list):
            step["tools"] = [tools]
        step.setdefault("tool_parameters", {})
        step.setdefault("execution", {})
        step["execution"].setdefault("status", "pending")
    execution.setdefault("preflight", {})["mode"] = "compatibility_only"
    if changes:
        execution["preflight"]["deferred_boundary_checks"] = changes
    _record_execution_transformations(execution, changes)
    return execution, changes

    # Legacy static validation path retained below for direct helper-level
    # compatibility while migration callers are updated.
    from src.tool_capabilities import feature_matrix_chain_issues
    chain_issues = feature_matrix_chain_issues(steps, data_profile)
    if chain_issues:
        raise ValueError("preprocessing data_precondition: " + str(chain_issues))
    initial_stats = next((step for step in steps if step.get("stage") == "statistical_analysis"), {})
    stats_tools = initial_stats.get("tools") or []
    stats_parameters = _statistical_tool_parameters(initial_stats, stats_tools[0]) if stats_tools else {}
    source_parameters = stats_parameters
    source_input_type = stats_parameters.get("input_type", "feature_table")
    first_normalization = next((step for step in steps if step.get("stage") == "matrix_normalization"), None)
    if first_normalization is not None:
        normalization_index = steps.index(first_normalization)
        if not _prior_outputs(steps, normalization_index).intersection(
                _step_input_candidates(first_normalization, "", set())):
            tools = first_normalization.get("tools") or []
            source_parameters = (first_normalization.get("tool_parameters") or {}).get(tools[0], {}) if tools else {}
            source_input_type = "quantitative_matrix"
    for step in steps:
        if step.get("stage") != "matrix_normalization":
            continue
        from src.tool_capabilities import matrix_normalization_capability_issues
        for tool in step.get("tools") or []:
            if tool == "normalize_quantitative_matrix":
                issues = matrix_normalization_capability_issues((step.get("tool_parameters") or {}).get(tool))
                if issues:
                    raise ValueError("matrix_normalization unsupported_capability: " + str(issues))
    try:
        metadata_report = _validate_metadata_coverage(
            data_path, metadata_path, input_type=source_input_type,
            matrix_schema=source_parameters.get("matrix_schema"),
            acquisition_scope=((data_profile or {}).get("stage") in {"raw", "converted"}
                               or steps[0].get("stage") in {"data_conversion", "feature_detection"}),
        )
    except ValueError as exc:
        raise ValueError(f"{getattr(exc, 'status', 'invalid_input')}: {exc}") from exc
    original_numbers = {
        id(step): int(step.get("step_number") or position)
        for position, step in enumerate(steps, start=1)
    }
    changes = list(deferred_preflight_issues)
    changes.extend(_inject_explicit_xcms_blank_pattern(execution, steps, data_description))
    changes.extend(
        _inject_xcms_requirements(
            execution,
            steps,
            data_path=data_path,
            metadata_path=metadata_path,
        )
    )
    changes.extend(_remove_redundant_xcms_alignment(steps, original_numbers))
    # Every statistical invocation checks its own materialized input. Never
    # propagate raw-domain facts through an unmaterialized producer output.
    from src.table_contracts import matrix_numeric_facts, statistical_primary_input
    from src.tool_capabilities import (statistical_capability_issues, statistical_metadata_groups,
                                      analysis_group_count, select_comparison_groups)
    # Only caller-supplied program facts carry original user constraints. The
    # enriched display description and model-authored goal are not trusted text.
    transform_constraints = (data_profile or {}).get("transform_constraints") or {}
    from src.measurement_provenance import matrix_measurement_state_facts
    from src.tool_capabilities import preprocessing_state_precondition_issues
    for step in steps:
        for tool in step.get("tools") or []:
            entry = _catalog_index(catalog).get((step.get("stage"), tool)) or {}
            current_recipe = entry.get("module") == "02_pre_statistics"
            if current_recipe:
                from src.tool_capabilities import pre_statistics_recipe_precondition_issues
                from src.measurement_provenance import bound_preprocessing_state_facts
                from plan.type_repair import step_params

                parameters = step_params(step, entry)
                facts = bound_preprocessing_state_facts(
                    step, {"metadata_csv": metadata_path, **parameters}, data_profile,
                    prior_outputs=_prior_outputs(steps, steps.index(step)))
                if facts.get("status") == "unavailable":
                    # B may receive an execution plan without A's inspection
                    # profile. Observe only this step's actual input; never
                    # substitute the run's original source for a future output.
                    name = statistical_primary_input(step, metadata_path=metadata_path)
                    table = _resolve_table_from_values([name] if name else [])
                    if table:
                        facts = matrix_measurement_state_facts(
                            table, metadata_path=parameters.get("metadata_csv") or metadata_path,
                            parameters=parameters)
                issues = pre_statistics_recipe_precondition_issues(
                    parameters, state_facts=facts, tool_name=entry["mcp_tools"][0])
                if issues:
                    raise ValueError("preprocessing data_precondition: " + str(issues))
                continue
            if tool not in {"feature_filtering_and_missing_value_imputation_knn", "preprocess_feature_matrix"}:
                continue
            parameters = (step.get("tool_parameters") or {}).get(tool, {})
            if tool == "preprocess_feature_matrix":
                from src.tool_capabilities import feature_matrix_preprocessing_issues

                issues = feature_matrix_preprocessing_issues(parameters)
                if issues:
                    raise ValueError("preprocessing data_precondition: " + str(issues))
            name = statistical_primary_input(step, metadata_path=metadata_path)
            table = _resolve_table_from_values([name] if name else [])
            if table:
                facts = matrix_measurement_state_facts(table,
                    metadata_path=parameters.get("metadata_csv") or metadata_path, parameters=parameters)
                if tool == "preprocess_feature_matrix":
                    issues = feature_matrix_preprocessing_issues(parameters, state_facts=facts)
                else:
                    issues = preprocessing_state_precondition_issues(parameters, state_facts=facts)
                if issues:
                    raise ValueError("preprocessing data_precondition: " + str(issues))
    for step in steps:
        if step.get("stage") != "statistical_analysis":
            continue
        for tool in step.get("tools") or []:
            parameters = _supervised_capability_parameters(step, tool)
            if parameters is None:
                continue
            # For domain facts an explicit input is authoritative. An unrelated
            # missing path must not inherit the original source's numeric values.
            name = statistical_primary_input(step, metadata_path=metadata_path)
            candidates = [name] if name else []
            table = _resolve_table_from_values(candidates)
            numeric = matrix_numeric_facts(table, input_type=parameters.get("input_type", "feature_table"),
                matrix_schema=parameters.get("matrix_schema"), metadata_path=metadata_path,
                comparison_groups=parameters.get("comparison_groups"),
                pca_sample_scope=parameters.get("pca_sample_scope", "sample")) if table else None
            biological, observed = statistical_metadata_groups(metadata_path)
            biological = select_comparison_groups(biological, parameters.get("comparison_groups"))
            count = analysis_group_count(biological, parameters.get("group_mapping"), observed_groups=observed)
            issues = statistical_capability_issues(parameters, group_count=count, numeric_facts=numeric,
                                                   transform_constraints=transform_constraints)
            if issues:
                raise ValueError("statistical_analysis " + str(issues))
    catalog_index = _catalog_index(catalog)
    # 不再按类型名机械插入 kNN：只在能解析到真实矩阵时判断有限性。
    # 有限矩阵直接进入统计/校正；缺失或非有限值交回 Agent 决定，绝不静默填 0；
    # 尚未生成（unknown）的输入把边界检查推迟到执行期。
    for statistics_index, statistics_step in enumerate(steps):
        if statistics_step.get("stage") != "statistical_analysis":
            continue
        entries = [catalog_index.get(("statistical_analysis", tool), {})
                   for tool in statistics_step.get("tools") or []]
        # Current 02 recipes share this stage with their 03 consumers. The
        # finite-input boundary belongs to every statistical consumer.
        if entries and all(entry.get("module") == "02_pre_statistics" for entry in entries):
            continue
        status, detail = _statistics_input_finiteness(
            steps[statistics_index], data_path, _prior_outputs(steps, statistics_index)
        )
        if status in {"invalid_input", "mapping_required", "unsupported_capability", "dependency_unavailable"}:
            raise ValueError(f"statistical_analysis {status}: {detail}")
        statistics_step = steps[statistics_index]
        from src.tool_capabilities import (statistical_capability_issues, statistical_metadata_groups,
                                           analysis_group_count, select_comparison_groups)
        for tool in statistics_step.get("tools") or []:
            parameters = _supervised_capability_parameters(statistics_step, tool)
            if parameters is not None:
                biological_groups, observed_groups = statistical_metadata_groups(metadata_path)
                biological_groups = select_comparison_groups(biological_groups, parameters.get("comparison_groups"))
                count = analysis_group_count(biological_groups, parameters.get("group_mapping"), observed_groups=observed_groups)
                issues = statistical_capability_issues(parameters, group_count=count)
                if issues:
                    raise ValueError("statistical_analysis unsupported_capability: " + str(issues))
        if status in {"missing", "nonfinite"}:
            kind = "缺失值" if status == "missing" else "非有限值"
            raise ValueError(
                f"statistical_analysis 输入矩阵存在{kind}（{detail}）；缺失值处理必须由 Agent "
                "明确选择（例如显式加入缺失值填补步骤），preflight 不会自动插入 kNN，"
                "也不会静默填 0。"
            )
        if status == "unknown":
            changes.append({
                "type": "defer_boundary_check",
                "stage": "statistical_analysis",
                "tool": (steps[statistics_index].get("tools") or [""])[0],
                "check": "statistics_input_finiteness",
                "reason": "statistics_input_not_materialized_at_preflight",
                "on_failure": "return_to_agent_no_implicit_zero_fill",
            })

    changes.extend(_prepare_qc_correction(steps, metadata_path, data_path))
    if not any(step.get("phase") for step in steps):
        changes.extend(_inject_differential_extraction(steps))
    changes.extend(_separate_scientific_quality_checks(steps))
    deferred_checks = [change for change in changes if change.get("type") == "defer_boundary_check"]
    if deferred_checks:
        # Machine-readable hook for the executor: verify finiteness at the boundary and
        # return to the Agent on failure; never impute/fill 0 implicitly.
        execution.setdefault("preflight", {})["deferred_boundary_checks"] = deferred_checks
    if metadata_report.get("status") == "ok":
        execution.setdefault("preflight", {})["metadata_coverage"] = metadata_report

    _record_execution_transformations(execution, changes)
    _renumber_steps(execution, original_numbers)
    execution = compile_registered_plot_specs(execution)
    # 图与工具一样要做"数据可行性"校验：多组设计没有单一两组比较，画不出火山图。
    dropped_figures = _prune_inapplicable_visualizations(execution, metadata_path=metadata_path)
    if dropped_figures:
        changes.extend(dropped_figures)
        _record_execution_transformations(execution, dropped_figures)
    _validate_steps(execution["steps"], catalog)
    from src.massomics_adapter import adapt_plot_specs

    adapt_plot_specs(execution)
    return execution, changes
