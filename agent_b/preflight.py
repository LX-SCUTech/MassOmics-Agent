"""Prepare an execution copy of the Agent A plan.
   负责在 Agent B 正式执行前，对 Agent A 交付的计划进行检查和整理。"""

from __future__ import annotations

import copy
import json
import os
import re
from pathlib import Path
from typing import Any

from plan.schema import require_current_route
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


def _validate_steps(steps: list[Any]) -> None:
    for position, raw in enumerate(steps, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"step {position} must be an object")
        stage = str(raw.get("stage") or "").strip()
        tools = raw.get("tools") or []
        if not stage or not isinstance(tools, list) or not tools:
            raise ValueError(f"step {position} must define stage and tools")


def prepare_execution_plan(
    document: dict[str, Any],
    *,
    catalog_path: str | Path | None = None,
    data_path: str = "",
    metadata_path: str = "",
    data_description: str = "",
    data_profile: dict | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Copy the route and initialize execution status. The adapter derives required exports.

    Input paths, descriptions and profiles remain accepted for existing callers.
    Tools check sample roles at execution time.
    """
    if not isinstance(document, dict):
        raise ValueError("plan must be an object")
    require_current_route(document)
    execution = copy.deepcopy(document)
    steps = execution.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("plan has no executable steps")

    _validate_steps(steps)
    # Check that the configured tool catalog is available before adapting the plan.
    _load_catalog(catalog_path)
    for step in steps:
        step.setdefault("tool_parameters", {})
        step.setdefault("execution", {})
        step["execution"].setdefault("status", "pending")
    execution.setdefault("preflight", {})["mode"] = "compatibility_only"
    return execution, []


# Historical acceptance tests call the following helpers directly.
# They are outside the execution preparation path.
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


def _complete_xcms_tools():
    from src.tool_catalog import CATALOG_ENTRIES

    return {
        name for entry in CATALOG_ENTRIES
        if any(not route.get("when") and route.get("backend_tool") == "XCMS-Centwave"
               for route in entry.get("dispatch", {}).get("routes", []))
        for name in [entry["keyword"], *entry["mcp_tools"]]
    }


_XCMS_ALIGNMENT_TOOLS = {
    "XCMS-Obiwarp",
    "XCMS-LOESS",
    "peak_alignment_xcms_obiwarp",
    "peak_alignment_xcms_loess",
}

def _remove_redundant_xcms_alignment(
    steps: list[dict[str, Any]],
    original_numbers: dict[int, int],
) -> list[dict[str, Any]]:
    complete_xcms_tools = _complete_xcms_tools()
    changes: list[dict[str, Any]] = []
    index = 1
    while index < len(steps):
        previous = steps[index - 1]
        current = steps[index]
        previous_tools = set(previous.get("tools") or [])
        current_tools = set(current.get("tools") or [])
        selected = previous.get("selected_output_tool")
        previous_uses_xcms = bool(previous_tools & complete_xcms_tools) and (
            previous.get("mode", "sequential") != "comparison"
            or selected in complete_xcms_tools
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
            "reason": "ms_preprocessing_xcms_already_performs_retention_time_alignment",
        })
        steps.pop(index)
    return changes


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
        selected = step.get("selected_output_tool") or (tools[0] if len(tools) == 1 else "")
        entry = find_entry(stage_kind, str(selected)) if selected else None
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
            from src.tools.shared.artifact_resolve import resolve_feature_table_csv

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
