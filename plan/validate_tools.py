"""Validate MassOmics semantic tools against MOA's canonical catalog."""

import copy
import json
import re
from pathlib import Path
from typing import Any, Iterable

from pydantic import ValidationError

import config as cfg
from plan import type_repair
from plan.tool_decisions import decision_errors, mark_changed_decisions, refresh_tool_decisions
from plan.param_domains import check_param, check_params_against_schema
from plan.schema import PlanDocument, classify_group_requirement
from src.artifact_manifest import is_valid_mgf
from src.plot_contract import compile_registered_plot_specs
from src.type_planner import artifact_compatible as _artifact_compatible
from src.type_planner import output_artifacts


def _catalog() -> dict[str, Any]:
    from src.tool_registry import RuntimeCapabilityError, get_runtime_catalog

    try:
        return get_runtime_catalog(cfg.MOA_TOOL_CATALOG_PATH)
    except RuntimeCapabilityError as exc:
        raise CatalogRuntimeError(str(exc)) from exc


def _entries() -> list[dict[str, Any]]:
    return list(_catalog().get("tools", []))


def _runtime_registry() -> dict[str, Any]:
    """Load the live MCP registry lazily to keep pure compiler imports cheap."""
    from src.tool_registry import get_tool_registry

    return get_tool_registry()


class CatalogRuntimeError(RuntimeError):
    pass


def validate_catalog_runtime() -> dict[str, Any]:
    """Validate that every supported catalog entry points to a live MCP tool."""
    try:
        registry = _runtime_registry()
    except Exception as exc:
        raise CatalogRuntimeError(f"MCP 注册表加载失败: {type(exc).__name__}: {exc}") from exc
    catalog = _catalog()
    stages = catalog.get("stages", {})
    problems = []
    for entry in catalog.get("tools", []):
        if entry.get("support_status") != "supported":
            continue
        for mcp_tool in entry.get("mcp_tools") or []:
            if mcp_tool not in registry:
                problems.append(f"{entry['stage']}/{entry['keyword']} -> {mcp_tool}")
                continue
            expected_category = stages[entry["stage"]]["mcp_category"]
            if registry[mcp_tool].get("category") != expected_category:
                problems.append(
                    f"{mcp_tool} category={registry[mcp_tool].get('category')} expected={expected_category}"
                )
            registered_params = set(registry[mcp_tool].get("params", {}))
            unknown_resources = sorted(set(entry.get("resource_parameters") or []) - registered_params)
            if unknown_resources:
                problems.append(f"{mcp_tool} resource_parameters 包含未注册参数: {unknown_resources}")
            endpoints = [entry["primary_input"], *(entry.get("additional_inputs") or []), entry["primary_output"]]
            for endpoint in endpoints:
                if endpoint["parameter"] not in registered_params:
                    problems.append(f"{mcp_tool} 缺少参数 {endpoint['parameter']}")
            declared_required = {
                endpoint["parameter"]
                for endpoint in endpoints
            } | {"metadata_csv"}
            if "required_parameters" in entry:
                declared_signature = set(entry["required_parameters"])
                required_signature = set(registry[mcp_tool].get("required", []))
                if declared_signature != required_signature:
                    problems.append(
                        f"{mcp_tool} catalog required_parameters 与 MCP 签名不一致: "
                        f"missing={sorted(required_signature - declared_signature)}, "
                        f"extra={sorted(declared_signature - required_signature)}"
                    )
                unknown_declared = sorted(declared_signature - registered_params)
                if unknown_declared:
                    problems.append(
                        f"{mcp_tool} catalog 声明了未注册参数: {unknown_declared}"
                    )
                declared_required |= declared_signature
            undeclared_required = [
                name
                for name in registry[mcp_tool].get("required", [])
                if name not in declared_required
                and "default" not in registry[mcp_tool].get("params", {}).get(name, {})
            ]
            if undeclared_required:
                problems.append(
                    f"{mcp_tool} 的必需参数未在工具目录声明: {undeclared_required}"
                )
    if problems:
        raise CatalogRuntimeError("MOA catalog 与 MCP 注册表不一致: " + ", ".join(problems))
    return registry


def _mcp_entry(stage: str, name: str) -> dict[str, Any] | None:
    registry = _runtime_registry()
    for entry in _entries():
        if entry.get("stage") != stage or entry.get("support_status") != "supported":
            continue
        if name in entry.get("mcp_tools", []) and name in registry:
            return entry
    return None


class UnsupportedToolParameterError(ValueError):
    """Raised when a step sets parameters a live MCP tool does not accept."""


def _parameter_values_for(original_params: dict, tool: str, entry: dict, mapped: str) -> Any:
    """Locate a step's parameters regardless of which tool name the planner keyed them by。

    规划提示词要求 tool_parameters 的 key 用 MCP 名，而 compile_semantic_plan 会把 tools
    归一为 catalog keyword；这里同时接受 MCP 名 / keyword / 别名，避免参数被静默丢弃。
    """
    if not isinstance(original_params, dict):
        return None
    candidates = [
        tool,
        entry.get("keyword"),
        mapped,
        *(entry.get("aliases") or []),
        *(entry.get("mcp_tools") or []),
    ]
    for key in candidates:
        if key and key in original_params:
            return original_params[key]
    return None


def _supervised_parameter_names(public_name: str) -> set[str]:
    """Read the real adapter's finite forwarding contract for nested options."""
    import inspect

    if public_name == "statistics_supervised_pls_da":
        from src.tools.statistics.supervised.pls_da import (
            FORWARDED_PARAMETERS, run_pls_da as producer,
        )
    else:
        from src.tools.statistics.supervised.opls_da import (
            FORWARDED_PARAMETERS, run_opls_da as producer,
        )
    accepted = set(FORWARDED_PARAMETERS) | {
        name for name, parameter in inspect.signature(producer).parameters.items()
        if parameter.kind not in {
            inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD,
        }
    }
    return accepted - {"input_dir", "output_dir", "metadata_csv"}


def to_mcp_plan(plan: dict) -> dict:
    """Convert a compiled semantic plan to a plan whose tools are live MCP names."""
    binding_errors = _network_input_claim_errors(plan)
    if binding_errors:
        raise UnsupportedToolParameterError('; '.join(row['note'] for row in binding_errors))
    converted = copy.deepcopy(plan)
    from plan.tool_decisions import step_fingerprint
    from plan.type_repair import step_params
    from src.module_handoff import executor_owned_parameters
    original_steps = {s.get("step_number"): s for s in plan.get("steps", [])}
    try:
        registry = _runtime_registry()
    except Exception:
        registry = {}
    for step in converted.get("steps", []):
        stage = step.get("stage", "")
        original_params = step.get("tool_parameters") or {}
        mapped_tools = []
        mapped_params = {}
        for tool in step.get("tools", []) or []:
            entry = _find_any_supported(tool)
            if not entry or entry.get("stage") != stage:
                mapped_tools.append(tool)
                if tool in original_params:
                    mapped_params[tool] = copy.deepcopy(original_params[tool])
                continue
            mcp_tools = entry.get("mcp_tools") or []
            mapped = mcp_tools[0] if len(mcp_tools) == 1 else tool
            mapped_tools.append(mapped)
            evidence_names = {tool, entry.get('keyword'), *entry.get('aliases', []), *mcp_tools}
            for evidence in step.get('parameter_evidence') or []:
                if evidence.get('tool') in evidence_names:
                    evidence['tool'] = mapped
            values = _parameter_values_for(original_params, tool, entry, mapped)
            if isinstance(values, dict):
                if mapped in {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}:
                    nested = values.get("parameters", {})
                    if not isinstance(nested, dict):
                        raise UnsupportedToolParameterError(
                            f"Step {step.get('step_number')} {mapped}: parameters must be an object"
                        )
                    unknown_nested = sorted(set(nested) - _supervised_parameter_names(mapped))
                    if unknown_nested:
                        raise UnsupportedToolParameterError(
                            f"Step {step.get('step_number')} {mapped}: "
                            f"unaccepted nested producer parameters: {unknown_nested}"
                        )
                allowed = set(registry.get(mapped, {}).get("params", {}))
                executor_owned = executor_owned_parameters(entry, registry.get(mapped, {}), values)
                unknown = sorted(set(values) - allowed)
                if unknown:
                    raise UnsupportedToolParameterError(
                        f"Step {step.get('step_number')} {mapped}: 未注册参数 {unknown}；"
                        f"该工具接受的参数: {sorted(allowed)}"
                    )
                # 通用值域检查（plan/param_domains）：唯一来源表驱动，覆盖
                # scale_method/polarity/engine/ion_mode/model_type 等已登记值域的参数。
                # 可归一的别名视为合法（归一化在 type_repair 完成）。
                for _name, _value in values.items():
                    _error = check_param(mapped, _name, _value)
                    if _error:
                        raise UnsupportedToolParameterError(
                            f"Step {step.get('step_number')} {mapped}: {_error}"
                        )
                # 参数值类型检查（注册表 schema 驱动，run_20260917_144141）：
                # 值域表只覆盖枚举类参数，integer 参数被写成小数时没有任何一环拦住，
                # 会在执行期由 FastMCP 抛 int_from_float。此处的检查是规划期的兜底，
                # 正常情况下 type_repair.sanitize_tool_parameters 已确定性回退默认值。
                _type_errors = check_params_against_schema(
                    registry.get(mapped, {}).get("params", {}), values
                )
                if _type_errors:
                    raise UnsupportedToolParameterError(
                        f"Step {step.get('step_number')} {mapped}: " + "；".join(_type_errors)
                    )
                mapped_params[mapped] = {
                    key: copy.deepcopy(value) for key, value in values.items()
                    if key not in executor_owned
                }
                original_step = original_steps.get(step.get("step_number"), {})
                for row in (converted.get("method_trace") or {}).get("tool_decisions") or []:
                    if (row.get("step_number") != step.get("step_number")
                            or type_repair.find_entry(stage, str(row.get("selected_tool") or "")) != entry
                            or row.get("status") == "stale"
                            or row.get("parameters", {}) != step_params(original_step, entry)
                            or (row.get("step_fingerprint") and row["step_fingerprint"] != step_fingerprint(original_step))):
                        continue
                    removed = {key: copy.deepcopy(value) for key, value in values.items() if key in executor_owned}
                    row["parameters"] = copy.deepcopy(mapped_params[mapped])
                    if removed:
                        row.setdefault("binding_transformations", []).append({
                            "kind": "executor_owned_bindings", "removed_from_parameters": removed,
                            "reason": "Executor resolves run-specific inputs, outputs and metadata; scientific parameters unchanged"})
                    replacement = row.get("replacement")
                    if isinstance(replacement, dict) and replacement.get("parameters") == values:
                        replacement["parameters"] = copy.deepcopy(mapped_params[mapped])
                    row["_refresh_binding_fingerprint"] = True
        step["tools"] = mapped_tools
        step["tool_parameters"] = mapped_params
        selected = step.get("selected_output_tool")
        if selected:
            entry = _find_any_supported(selected)
            if entry and entry.get("stage") == stage and len(entry.get("mcp_tools") or []) == 1:
                step["selected_output_tool"] = entry["mcp_tools"][0]
        for row in (converted.get("method_trace") or {}).get("tool_decisions") or []:
            if row.get("step_number") == step.get("step_number") and row.pop("_refresh_binding_fingerprint", False):
                row["step_fingerprint"] = step_fingerprint(step)
    return converted


def defined_tools() -> set[str]:
    return {entry["keyword"] for entry in _entries() if entry.get("support_status") == "supported"}


def _find(stage: str, name: str) -> dict[str, Any] | None:
    for entry in _entries():
        names = [entry.get("keyword"), *(entry.get("aliases") or []), *(entry.get("mcp_tools") or [])]
        if entry.get("stage") == stage and any(name == candidate for candidate in names):
            return entry
    return None


def normalize_tool(name: str, stage: str = "") -> str | None:
    entry = _find(stage, name.strip()) if stage else next(
        (item for item in _entries() if name.strip() == item.get("keyword")
         or name.strip() in item.get("aliases", [])
         or name.strip() in item.get("mcp_tools", [])),
        None,
    )
    return entry["keyword"] if entry and entry.get("support_status") == "supported" else None


_STAGE_ALIASES = {
    "formatconversion": "data_conversion",
    "rawconversion": "data_conversion",
    "dataconversion": "data_conversion",
    "数据转换": "data_conversion",
    "格式转换": "data_conversion",
    "preprocessing": "feature_detection",
    "datapreprocessing": "feature_detection",
    "peakdetection": "feature_detection",
    "peakpicking": "feature_detection",
    "featureextraction": "feature_detection",
    "differentialfeatureextraction": "differential_feature_extraction",
    "差异特征提取": "differential_feature_extraction",
    "峰检测": "feature_detection",
    "峰提取": "feature_detection",
    "redundantfeaturefiltering": "redundant_filtering",
    "redundancyfiltering": "redundant_filtering",
    "冗余峰过滤": "redundant_filtering",
    "isotopeidentification": "isotope_analysis",
    "isotopeannotation": "isotope_analysis",
    "同位素分析": "isotope_analysis",
    "alignment": "peak_alignment",
    "retentiontimealignment": "peak_alignment",
    "peakalignment": "peak_alignment",
    "保留时间对齐": "peak_alignment",
    "missingvalueimputation": "missing_value_imputation",
    "imputation": "missing_value_imputation",
    "缺失值填补": "missing_value_imputation",
    "matrixpreprocessing": "missing_value_imputation",
    "显式矩阵预处理": "missing_value_imputation",
    "batcheffectcorrection": "batch_correction",
    "batchcorrection": "batch_correction",
    "批次校正": "batch_correction",
    "matrixnormalization": "matrix_normalization",
    "quantitativematrixnormalization": "matrix_normalization",
    "internalstandardnormalization": "matrix_normalization",
    "定量矩阵归一化": "matrix_normalization",
    "spectralmatching": "library_matching",
    "librarymatching": "library_matching",
    "谱库匹配": "library_matching",
    "denovoidentification": "unknown_identification",
    "unknownidentification": "unknown_identification",
    "未知物鉴定": "unknown_identification",
    "molecularnetworking": "network_analysis",
    "molecularnetworkanalysis": "network_analysis",
    "分子网络": "network_analysis",
    "pathwayanalysis": "pathway_analysis",
    "通路分析": "pathway_analysis",
    "differentialanalysis": "statistical_analysis",
    "machinelearning": "statistical_analysis",
    "machinelearninganalysis": "statistical_analysis",
    "mlanalysis": "statistical_analysis",
    "differentialfeatureanalysis": "statistical_analysis",
    "univariateanalysis": "statistical_analysis",
    "multivariateanalysis": "statistical_analysis",
    "差异分析": "statistical_analysis",
    "datanormalization": "statistical_analysis",
    "normalization": "statistical_analysis",
    "preprocessingnormalization": "statistical_analysis",
    "univariatestatistics": "statistical_analysis",
    "multivariatestatistics": "statistical_analysis",
    "statistics": "statistical_analysis",
    "statisticaltest": "statistical_analysis",
    "differentialstatistics": "statistical_analysis",
    "differentialmetaboliteanalysis": "statistical_analysis",
    "pca": "statistical_analysis",
    "plsda": "statistical_analysis",
    "vip": "statistical_analysis",
    "ttest": "statistical_analysis",
    "fdr": "statistical_analysis",
    "paretoscaling": "statistical_analysis",
    "biomarkerselection": "statistical_analysis",
    "performanceevaluation": "statistical_analysis",
    "统计分析": "statistical_analysis",
    "pathwayenrichment": "enrichment_analysis",
    "functionalenrichment": "enrichment_analysis",
    "metabolitesetenrichment": "enrichment_analysis",
    "overrepresentationanalysis": "enrichment_analysis",
    "enrichment": "enrichment_analysis",
    "通路富集": "enrichment_analysis",
}

_ANNOTATION_STAGE_ALIASES = {
    "msannotation": "library_matching",
    "msmsannotation": "library_matching",
    "msms": "library_matching",
    "spectralannotation": "library_matching",
    "spectrallibrarysearch": "library_matching",
    "librarysearch": "library_matching",
    "databasesearch": "library_matching",
    "libraryannotation": "library_matching",
    "metaboliteannotation": "unknown_identification",
    "metaboliteidentification": "unknown_identification",
    "compoundannotation": "unknown_identification",
    "compoundidentification": "unknown_identification",
    "structureannotation": "unknown_identification",
    "structureidentification": "unknown_identification",
    "formulaannotation": "unknown_identification",
    "denovoannotation": "unknown_identification",
}

_ANNOTATION_LIBRARY_TERMS = {
    "msannotation", "msmsannotation", "spectralannotation", "spectrallibrary",
    "librarymatching", "libraryannotation", "ms/ms", "谱图注释", "谱库匹配",
    "波谱库", "质谱注释", "spectrallibrarysearch", "librarysearch", "database_search",
}
_ANNOTATION_STRUCTURE_TERMS = {
    "metaboliteannotation", "metaboliteidentification", "compoundannotation",
    "compoundidentification", "structureannotation", "unknownidentification",
    "denovo", "formulaannotation", "代谢物注释", "化合物注释", "结构鉴定",
    "未知物定性", "structureidentification", "formulaidentification",
}

_SEMANTIC_TOOL_ALIASES = {
    "proteowizard": "ProteoWizard",
    "msconvert": "msconvert",
    "xcms": "XCMS-Centwave",
    "mzmine": "MZMine-ADAP",
    "openms": "OpenMS-PeakPicking",
    "camera": "CAMERA",
    "ramclust": "RAMClust",
    "mzannotation": "mzAnnotation",
    "isoxpress": "IsoXpress",
    "knn": "kNN",
    "missforest": "MissForest",
    "bpca": "Bayesian PCA",
    "waveica": "WaveICA",
    "metnormalizer": "MetNormalizer",
    "metabogroups": "MetaboGroupS",
    "mixomics": "mixOmics",
    "metax": "metaX",
    "sklearn": "scikit-learn",
    "simca": "SIMCA",
    "randomforest": "DeepLearning-based",
    "randomforestclassifier": "DeepLearning-based",
    "cosine": "Cosine",
    "spectralentropy": "Spectral entropy",
    "spec2vec": "Spec2Vec",
    "ms2deepscore": "MS2DeepScore",
    "msbert": "MS-BERT",
    "cfmid": "CFM-ID",
    "sirius": "SIRIUS",
    "deepmass": "DeepMASS",
    "gnps": "GNPS",
    "fbmn": "FBMN",
    "ms2lda": "MS2LDA",
    "molnetenhancer": "MolNetEnhancer",
    "metaboanalyst": "MetaboAnalyst",
    "mummichog": "pathway_enrichment_mummichog",
    "gsea": "GSEA",
    "chemrich": "ChemRICH",
    "hmdb": "HMDB",
    "kegg": "KEGG",
    "reactome": "Reactome",
    "biocyc": "BioCyc",
}


_GENERIC_ANNOTATION_TERMS = {"annotation", "identification", "注释", "定性"}

_STAT_METHOD_TERMS = {
    "paretoscaling", "autoscaling", "normalization", "归一化", "帕累托缩放",
    "ttest", "welchttest", "mannwhitney", "wilcoxon", "t检验",
    "benjaminihochberg", "benjaminihochbergfdr", "bhfdr", "fdr",
    "pca", "主成分分析", "plsda", "偏最小二乘判别", "vip",
    "multithresholdfilter", "thresholdfilter", "性能评估", "performanceevaluation",
}

_STAT_PARAMETER_KEYS = {
    "ncomp_pca", "ncomp_plsda", "test_method", "vip_threshold",
    "pvalue_threshold", "padj_threshold", "log2fc_threshold", "use_fdr",
    "seed", "ratio_pairs", "model_type", "n_estimators", "max_depth",
    "cv_folds", "cv_repeats", "importance_threshold", "top_n_features",
    "transform_method", "center", "pca_sample_scope", "group_mapping", "comparison_groups", "vip_strict",
    "n_permutations", "scale_method", "top_n_heatmap",
    "pred_components", "ortho_components", "allow_python_fallback",
    "component_selection", "max_components", "validation_scope", "inner_folds",
    "preprocessing_config", "preprocessing_input_dir", "input_type", "matrix_schema",
    "use_fc_threshold", "effect_size_method",
}


def _compact(value: Any) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value or "").casefold())


_FIXED_PRE_STATISTICS_RECIPES = {
    "prestatisticsqcpipeline", "prestatisticsbatchpipeline", "prestatisticsgeneralpipeline",
}


def _canonical_stage(stage: Any) -> str:
    value = str(stage or "").strip()
    compact = _compact(value)
    if compact in _STAGE_ALIASES:
        return _STAGE_ALIASES[compact]
    # Accept catalog stage names with harmless formatting/numbering added by
    # an LLM (for example, "Stage 2: Statistical Analysis").
    catalog_stages = list(_catalog().get("stages", {}))
    for canonical in catalog_stages:
        canonical_compact = _compact(canonical)
        if compact == canonical_compact or canonical_compact in compact:
            return canonical
    for alias, target in _STAGE_ALIASES.items():
        if alias in compact:
            return target
    return value


def _annotation_stage(step: dict[str, Any], current_stage: str) -> str:
    """Resolve generic annotation intent to one supported catalog stage."""
    original = _compact(step.get("stage"))
    canonical_stage_names = set(_catalog().get("stages", {}))
    explicit_canonical = current_stage in canonical_stage_names and (
        original == _compact(current_stage) or _compact(current_stage) in original
    )
    if explicit_canonical:
        return current_stage
    text = " ".join([
        str(step.get("stage") or ""),
        str(step.get("description") or ""),
        " ".join(str(tool) for tool in step.get("tools") or []),
    ])
    compact = _compact(text)
    if any(_compact(term) in compact for term in _ANNOTATION_LIBRARY_TERMS):
        return "library_matching"
    if any(_compact(term) in compact for term in _ANNOTATION_STRUCTURE_TERMS):
        return "unknown_identification"
    # Once the planner has already emitted a canonical annotation stage, a
    # generic word such as "annotation" must not override that explicit
    # choice. Specific MS/MS/structure terms above still refine ambiguous
    # user-facing stages.
    if current_stage in {"library_matching", "unknown_identification"}:
        return current_stage
    if any(_compact(term) in compact for term in _GENERIC_ANNOTATION_TERMS):
        return "library_matching"
    if original in _ANNOTATION_STAGE_ALIASES:
        return _ANNOTATION_STAGE_ALIASES[original]
    return current_stage


def _find_any_supported(name: Any) -> dict[str, Any] | None:
    compact_name = _compact(name)
    alias = _SEMANTIC_TOOL_ALIASES.get(compact_name)
    if alias:
        compact_name = _compact(alias)
    for entry in _entries():
        if entry.get("support_status") != "supported":
            continue
        names = [entry.get("keyword"), *(entry.get("aliases") or []), *(entry.get("mcp_tools") or [])]
        if any(compact_name == _compact(candidate) for candidate in names):
            return entry
    return None


def _find_any_catalog_entry(name: Any) -> dict[str, Any] | None:
    """Find supported or unsupported catalog entries without hiding status."""
    compact_name = _compact(name)
    for entry in _entries():
        names = [entry.get("keyword"), *(entry.get("aliases") or []), *(entry.get("mcp_tools") or [])]
        if any(compact_name == _compact(candidate) for candidate in names):
            return entry
    return None


_MODULE_BY_STAGE = {
    "data_conversion": "00_data_conversion",
    "feature_detection": "01_ms_preprocessing",
    "redundant_filtering": "01_ms_preprocessing",
    "isotope_analysis": "01_ms_preprocessing",
    "peak_alignment": "01_ms_preprocessing",
    "missing_value_imputation": "02_pre_statistics",
    "batch_correction": "02_pre_statistics",
    "matrix_normalization": "02_pre_statistics",
    "statistical_analysis": "03_statistics",
    "differential_feature_extraction": "03_statistics",
    "library_matching": "04_identification",
    "unknown_identification": "04_identification",
    "network_analysis": "04_identification",
    "enrichment_analysis": "05_pathway_enrichment",
    "pathway_analysis": "05_pathway_enrichment",
}


def _module_for_entry(entry: dict[str, Any] | None) -> str | None:
    if not entry:
        return None
    return entry.get("module") or _MODULE_BY_STAGE.get(str(entry.get("stage") or ""))


def _inferred_step_module(step: dict[str, Any], stage: str | None = None) -> str | None:
    """Resolve a module from registered methods, then from the compatible stage map."""
    names = [*(step.get("tools") or []), *((step.get("tool_parameters") or {}).keys())]
    modules = {
        module
        for name in names
        for module in [_module_for_entry(_find_any_catalog_entry(name))]
        if module
    }
    if len(modules) == 1:
        return next(iter(modules))
    if len(modules) > 1:
        return None
    return _MODULE_BY_STAGE.get(stage or str(step.get("stage") or ""))


def _module_selection_errors(plan: dict[str, Any]) -> list[dict[str, Any]]:
    """Validate five-module identity and the single-choice boundaries for 01/02."""
    errors: list[dict[str, Any]] = []
    feature_tools: list[tuple[dict[str, Any], str]] = []
    pre_statistics_tools: list[tuple[dict[str, Any], str]] = []
    restricted_module_tools: dict[str, list[tuple[dict[str, Any], str]]] = {
        "00_data_conversion": [],
        "03_statistics": [],
    }
    submodule_tools: dict[str, list[tuple[dict[str, Any], str, dict[str, Any]]]] = {}
    unprepared_outputs: dict[str, bool] = {}
    for step in plan.get("steps", []):
        if not isinstance(step, dict):
            continue
        number = step.get("step_number")
        stage = str(step.get("stage") or "")
        tools = [str(name) for name in step.get("tools") or []]
        entries = [_find_any_catalog_entry(name) for name in tools]
        modules = {
            module for module in (_module_for_entry(entry) for entry in entries) if module
        }
        declared = str(step.get("module") or "")

        def add(note: str, tool: str = "") -> None:
            errors.append({
                "step": number,
                "status": "error",
                "type": "module_selection",
                "tool": tool or ", ".join(tools),
                "note": note,
            })

        if len(modules) > 1:
            add("同一步包含多个不同模块的工具；请拆成独立步骤并保留产物依赖。")
        inferred = next(iter(modules)) if len(modules) == 1 else _MODULE_BY_STAGE.get(stage)
        if declared and inferred and declared != inferred:
            add(f"声明模块 {declared} 与实际模块 {inferred} 不一致。")
        for tool, entry in zip(tools, entries):
            module = _module_for_entry(entry)
            if module in restricted_module_tools:
                restricted_module_tools[module].append((step, tool))
            if entry and entry.get("stage") == "feature_detection":
                feature_tools.append((step, tool))
            if entry and entry.get("module") == "02_pre_statistics":
                pre_statistics_tools.append((step, tool))
            if entry and entry.get("module") == "03_statistics":
                submodule = str(entry.get("submodule") or "")
                if submodule:
                    submodule_tools.setdefault(submodule, []).append((step, tool, entry))
        pre_statistics = [entry for entry in entries
                          if entry and entry.get("module") == "02_pre_statistics"]
        if len(pre_statistics) > 1:
            add("02 统计分析前预处理每个步骤只能选择一个完整配方。")
        if pre_statistics and len(tools) > len(pre_statistics):
            add("02 统计分析前预处理配方不能放在同一步的 03 统计工具中。")

        # Follow the actual feature-table branch. An independent imported CSV
        # does not inherit the preprocessing requirement of another branch.
        unprepared = any(unprepared_outputs.get(name, False)
                         for name in _as_output_names(step.get("input_filename")))
        if unprepared and "03_statistics" in modules:
            add("01 特征提取接入 03 统计分支时，必须先接一个 02 六步预处理配方。")
        if any(entry and entry.get("stage") == "feature_detection" for entry in entries):
            unprepared = True
        elif pre_statistics:
            unprepared = False
        for name in _as_output_names(step.get("output_filename")):
            unprepared_outputs[name] = unprepared

    if len(feature_tools) > 1:
        errors.append({
            "step": feature_tools[1][0].get("step_number"),
            "status": "error",
            "type": "module_selection",
            "tool": ", ".join(tool for _, tool in feature_tools),
            "note": "01 质谱数据预处理最多选择一个特征提取工具。",
        })
    if len(pre_statistics_tools) > 1:
        errors.append({
            "step": pre_statistics_tools[1][0].get("step_number"),
            "status": "error",
            "type": "module_selection",
            "tool": ", ".join(tool for _, tool in pre_statistics_tools),
            "note": "02 统计分析前预处理最多选择一个六步配方。",
        })
    for module, rows in restricted_module_tools.items():
        if len(rows) > 1:
            phase = module[:2]
            errors.append({
                "step": rows[1][0].get("step_number"),
                "status": "error",
                "type": "module_selection",
                "tool": ", ".join(tool for _, tool in rows),
                "note": f"{phase} 阶段只能选择一个工具并执行一次。",
            })
    for submodule, methods in submodule_tools.items():
        if len(methods) < 2:
            continue
        contrasts = []
        for step, tool, entry in methods:
            parameters = _parameter_values_for(
                step.get("tool_parameters") or {}, tool, entry,
                (entry.get("mcp_tools") or [tool])[0],
            )
            if (set(entry.get("mcp_tools") or []) & {
                    "statistics_supervised_pls_da", "statistics_supervised_opls_da"}
                    and isinstance(parameters, dict)):
                nested = parameters.get("parameters")
                value = nested.get("contrast_id") if isinstance(nested, dict) else None
            else:
                value = parameters.get("contrast_id") if isinstance(parameters, dict) else None
            contrasts.append(str(value).strip() if value is not None else "")
        if not all(contrasts):
            errors.append({
                "step": methods[1][0].get("step_number"),
                "status": "error",
                "type": "module_selection",
                "tool": ", ".join(tool for _, tool, _ in methods),
                "note": (f"03 statistics 的 {submodule} 子模块选择多种方法时，"
                         "每种方法都必须声明 contrast_id；新版监督工具填写在"
                         " tool_parameters[工具名].parameters.contrast_id。"),
            })
    return errors


def _resolve_semantic_tool(name: Any, stage: str) -> str | None:
    entry = _find_any_supported(name)
    if entry and entry.get("stage") == stage:
        return entry["keyword"]
    alias = _SEMANTIC_TOOL_ALIASES.get(_compact(name))
    if alias:
        entry = _find_any_supported(alias)
        if entry and entry.get("stage") == stage:
            return entry["keyword"]
    return None


def _stage_from_tools(step: dict[str, Any], current_stage: str) -> str:
    stages = {
        entry["stage"]
        for name in step.get("tools") or []
        for entry in [_find_any_supported(name)]
        if entry
    }
    if len(stages) == 1:
        inferred = next(iter(stages))
        if inferred != current_stage:
            return inferred
    return current_stage


def _annotation_tool(step: dict[str, Any], stage: str) -> str | None:
    """Map method-level annotation names to an executable catalog keyword."""
    candidates: list[dict[str, Any]] = []
    for name in [*(step.get("tools") or []), *((step.get("tool_parameters") or {}).keys())]:
        entry = _find_any_supported(name)
        if entry and entry.get("stage") == stage:
            candidates.append(entry)
    if candidates:
        return candidates[0]["keyword"]
    # An explicitly named catalog tool that is currently unsupported must
    # remain visible to validate_tool() so the user gets an actionable
    # fallback report instead of an invisible default substitution.
    for name in [*(step.get("tools") or []), *((step.get("tool_parameters") or {}).keys())]:
        entry = _find_any_catalog_entry(name)
        if entry and entry.get("stage") == stage and entry.get("support_status") != "supported":
            return None
    return None


def _should_merge_stat_step(step: dict[str, Any]) -> bool:
    original_stage = str(step.get("stage") or "").strip()
    if original_stage != "statistical_analysis":
        return _canonical_stage(original_stage) == "statistical_analysis"
    # Supported calls can absorb compatible method-only descriptors. Whether
    # two steps belong to one invocation is checked separately by the compiler.
    if step.get("mode", "sequential") != "comparison":
        entries = [_find_any_catalog_entry(tool) for tool in step.get("tools") or []]
        if any(entry is None for entry in entries):
            # Preserve unknown names for fail-closed validation rather than
            # dropping them while compiling a mixed statistical step.
            return False
        has_unsupported = any(
            entry and entry.get("support_status") != "supported" for entry in entries
        )
        has_stat_tool = any(
            entry and entry.get("stage") == "statistical_analysis"
            and entry.get("support_status") == "supported"
            for entry in entries
        )
        if has_stat_tool and not has_unsupported:
            return True
    for tool in step.get("tools") or []:
        entry = _find_any_supported(tool)
        if entry and entry.get("stage") == "statistical_analysis":
            return False
    text = " ".join([
        str(step.get("description") or ""),
        " ".join(str(tool) for tool in step.get("tools") or []),
    ])
    compact = _compact(text)
    return any(_compact(term) in compact for term in _STAT_METHOD_TERMS)


def _as_output_names(value: Any) -> list[str]:
    value = type_repair.normalize_reference_value(value)
    if isinstance(value, list):
        return [str(item) for item in value if str(item)]
    return [str(value)] if value else []


_NETWORK_TOOLS = {"GNPS", "FBMN", "MS2LDA"}
_NETWORK_ENHANCER_TOOLS = {"MolNetEnhancer"}
_DIFFERENTIAL_ENRICHMENT_TOOLS = {
    "MetaboAnalyst", "mummichog", "pathway_enrichment_mummichog",
    "pathway_enrichment_ora", "pathway_enrichment_gsea",
}


def _step_tools(step: dict[str, Any]) -> set[str]:
    return {
        str(tool)
        for tool in step.get("tools") or []
        if _find_any_supported(tool) is not None
    }


def _last_output_from_stages(
    steps: list[dict[str, Any]],
    stages: set[str],
    artifact_type: str | None = None,
) -> str | None:
    for step in reversed(steps):
        if str(step.get("stage") or "") in stages:
            if artifact_type is not None:
                selected = step.get("selected_output_tool")
                tools = [selected] if selected else step.get("tools", [])
                artifacts = {
                    artifact
                    for tool in tools
                    for entry in [_find_any_supported(tool)]
                    if entry is not None
                    for artifact in output_artifacts(entry, _entry_parameters(step, entry))
                }
                if not any(_artifact_compatible(actual, artifact_type) for actual in artifacts):
                    continue
            names = _as_output_names(step.get("output_filename"))
            if names:
                return names[0]
    return None


def _last_output_with_artifact(steps: list[dict[str, Any]], wanted: Iterable[str]) -> str | None:
    """返回最近的、产物类型能满足 `wanted` 的上游 output_filename。

    与 `_last_output_from_stages` 的差别：这里看**类型**而不是 stage 名字，避免把特征表
    当成 MGF 接给 library_matching / network_analysis / differential_feature_extraction。
    """
    from .type_repair import potential_output_types

    wanted = list(wanted)
    for position in range(len(steps) - 1, -1, -1):
        step = steps[position]
        if not isinstance(step, dict):
            continue
        names = _as_output_names(step.get("output_filename"))
        if not names:
            continue
        types = potential_output_types(steps, position)
        if any(_artifact_compatible(actual, expected) for expected in wanted for actual in types):
            return names[0]
    return None


def _rewire_unresolvable_inputs(steps: list[dict[str, Any]]) -> None:
    """Repair only generated outputspace placeholders, preserving named inputs.

    A may emit a synthetic ``<outputspace>/mgf_file``-style path where an
    artifact reference belongs. Those unmistakable placeholders can bind to a
    unique compatible producer. Arbitrary unknown names remain untouched so
    contract validation can reject them instead of silently changing intent.
    """
    for index, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        entry = next(
            (item for item in (_find_any_supported(tool) for tool in step.get("tools") or [])
             if item is not None),
            None,
        )
        if entry is None:
            continue
        endpoints = type_repair.endpoints(entry, _entry_parameters(step, entry))
        names = _as_output_names(step.get("input_filename"))
        if not names:
            continue
        prior = steps[:index]
        declared = {
            name for earlier in prior
            for name in _as_output_names((earlier or {}).get("output_filename"))
        } - {""}
        changed = False
        for position, name in enumerate(names):
            if name in declared or Path(name).expanduser().exists():
                continue
            if "/outputspace/" not in name.replace("\\", "/"):
                continue
            if position >= len(endpoints):
                break
            replacement = _last_output_with_artifact(prior, {endpoints[position]["artifact_type"]})
            if replacement is None:
                continue
            names[position] = replacement
            changed = True
        if changed:
            step["input_filename"] = names[0] if len(names) == 1 else names


def _repair_cross_branch_dependencies(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep spectra/network and statistical/enrichment flows as independent branches."""
    repairs = []
    for index, step in enumerate(steps):
        tools = _step_tools(step)
        if not tools:
            continue
        # Resolve current public dispatch entries before applying network port
        # rules; the public tool name alone does not identify a GNPS operation.
        network_backends = set()
        from src.type_planner import effective_entry
        for tool in tools:
            entry = _find_any_supported(tool)
            if entry and entry.get('keyword') == 'identification_gnps':
                try:
                    network_backends.add(effective_entry(entry, _entry_parameters(step, entry)).get('backend_tool'))
                except ValueError:
                    pass  # Invalid dispatch is reported by contract validation.
        prior = steps[:index]
        if ((str(step.get("stage") or "") == "network_analysis" and tools & _NETWORK_TOOLS)
              or network_backends & {"GNPS", "FBMN", "MS2LDA"}):
            spectra_source = _last_output_with_artifact(prior, {"mgf_file"})
            feature_source = _last_output_with_artifact(prior, {"feature_table_directory"})
            if spectra_source is None:
                # 没有真正的 MGF 上游时不再退化成"拿特征表当 MGF"；
                # 留给校验器按输入契约报错，由 LLM 修订或删除该步骤。
                continue
            if "FBMN" in tools or "FBMN" in network_backends:
                if feature_source is None:
                    continue
                # The chosen matrix defines node abundance scope. Preserve a
                # valid explicit producer instead of silently substituting the
                # newest corrected matrix. One dual-output producer may supply
                # both MGF and the quantitative table.
                declared_inputs = _as_output_names(step.get("input_filename"))
                prior_outputs = {name for producer in prior
                                 for name in _as_output_names(producer.get("output_filename"))}
                declared_types = {}
                for position, producer in enumerate(prior):
                    if not isinstance(producer, dict):
                        continue
                    for name in _as_output_names(producer.get("output_filename")):
                        if name in declared_inputs:
                            declared_types[name] = type_repair.potential_output_types(prior, position)
                def supports(name, expected):
                    return any(_artifact_compatible(actual, expected)
                               for actual in declared_types.get(name, set()))

                if (len(declared_inputs) == 2
                        and not supports(declared_inputs[0], "mgf_file")
                        and supports(declared_inputs[1], "mgf_file")
                        and supports(declared_inputs[0], "feature_table_directory")):
                    # Unique type-correct permutation: do not reuse the MGF
                    # producer for both ports and discard the selected matrix.
                    declared_inputs = list(reversed(declared_inputs))
                selected = [spectra_source, feature_source]
                for position, expected in enumerate(("mgf_file", "feature_table_directory")):
                    candidate = (declared_inputs[position] if position < len(declared_inputs)
                                 else declared_inputs[0] if len(declared_inputs) == 1 else None)
                    if supports(candidate, expected) or (candidate and candidate not in prior_outputs):
                        selected[position] = candidate
                spectra_source, feature_source = selected
                step["input_filename"] = [spectra_source, feature_source]
            else:
                names = _as_output_names(step.get("input_filename"))
                prior_outputs = {name for producer in prior
                                 for name in _as_output_names(producer.get("output_filename"))}
                if len(names) == 1 and names[0] not in prior_outputs:
                    continue  # Preserve external identity; validation checks its contract.
                if len(names) == 1 and any(
                    names[0] in _as_output_names(producer.get("output_filename"))
                    and any(_artifact_compatible(actual, "mgf_file")
                            for actual in type_repair.potential_output_types(prior, position))
                    for position, producer in enumerate(prior)
                ):
                    continue
                step["input_filename"] = spectra_source
        elif str(step.get("stage") or "") == "network_analysis" and tools & _NETWORK_ENHANCER_TOOLS:
            network_source = _last_output_from_stages(prior, {"network_analysis"}, "network_edges_csv")
            annotation_source = _last_output_from_stages(
                prior, {"library_matching", "unknown_identification"}
            )
            if network_source is not None and annotation_source is not None:
                # One network directory supplies both edge and node tables;
                # the annotation branch supplies the third required CSV.
                step["input_filename"] = [
                    network_source,
                    network_source,
                    annotation_source,
                ]
        elif str(step.get("stage") or "") == "library_matching":
            entries = type_repair.step_entries(step)
            names = _as_output_names(step.get("input_filename"))
            if len(entries) != 1 or len(names) != 1:
                continue
            expected = entries[0]["primary_input"]["artifact_type"]
            if expected not in {"spectra_directory", "mgf_file"}:
                continue
            flow, _ = type_repair.resolve_flow(prior)
            declared = {name: item["output_types"] for item in flow
                        for name in _as_output_names(prior[item["position"]].get("output_filename"))}
            actual = declared.get(names[0])
            # Keep valid selections and external inputs. Repair a known wrong
            # branch only when its compatible source is unambiguous.
            if actual is None or any(_artifact_compatible(t, expected) for t in actual):
                continue
            candidates = [name for name, types in declared.items()
                          if any(_artifact_compatible(t, expected) for t in types)]
            if len(candidates) == 1:
                step["input_filename"] = candidates[0]
                repairs.append({"type": "bind_spectra_input", "step": step.get("step_number"),
                                "tool": entries[0]["keyword"], "from": names[0],
                                "to": candidates[0], "artifact_type": expected})
        elif str(step.get("stage") or "") == "enrichment_analysis" and tools & _DIFFERENTIAL_ENRICHMENT_TOOLS:
            entries = type_repair.step_entries(step)
            if len(entries) != 1:
                continue
            try:
                entry = effective_entry(entries[0], _entry_parameters(step, entries[0]))
            except ValueError:
                continue  # Missing/invalid dispatch selectors require explicit repair.
            endpoint = entry["primary_input"]
            expected = endpoint["artifact_type"]
            names = _as_output_names(step.get("input_filename"))
            flow, _ = type_repair.resolve_flow(prior)
            declared = {name: item["output_types"] for item in flow
                        for name in _as_output_names(prior[item["position"]].get("output_filename"))}
            if len(names) != 1 or names[0] not in declared:
                continue
            if any(_artifact_compatible(actual, expected) for actual in declared[names[0]]):
                continue
            required_fields = set(endpoint.get("required_fields") or [])
            for item in reversed(flow):
                if not any(_artifact_compatible(actual, expected) for actual in item["output_types"]):
                    continue
                producer = item["step"]
                producer_entries = item["entries"]
                if producer.get("mode") == "comparison":
                    selected = _find_any_supported(producer.get("selected_output_tool") or "")
                    producer_entries = [selected] if selected else []
                try:
                    output_fields = set().union(*(
                        set(effective_entry(source, _entry_parameters(producer, source))
                            .get("primary_output", {}).get("required_fields") or [])
                        for source in producer_entries))
                except ValueError:
                    continue
                if not required_fields <= output_fields:
                    continue
                outputs = _as_output_names(producer.get("output_filename"))
                if outputs:
                    step["input_filename"] = outputs[0]
                    break
    return repairs


def _map_reference(value: Any, aliases: dict[str, str]) -> Any:
    if isinstance(value, list):
        return [_map_reference(item, aliases) for item in value]
    if isinstance(value, str):
        return aliases.get(value, value)
    return value


def _registered_stat_tools(step: dict[str, Any]) -> set[str]:
    return {entry["keyword"]
            for name in [*(step.get("tools") or []), *((step.get("tool_parameters") or {}).keys())]
            for entry in [_find_any_supported(name)]
            if entry and entry.get("stage") == "statistical_analysis"}


def _registered_default(mcp_name: str, parameter: str) -> Any:
    """Read one MCP-registered default; an unavailable registry is not fatal here."""
    try:
        registry = _runtime_registry()
    except Exception:  # noqa: BLE001 - pure compiler paths may run without MCP
        return None
    defaults = (registry.get(mcp_name) or {}).get("defaults") or {}
    return defaults.get(parameter) if isinstance(defaults, dict) else None


def _normalize_simca_capacity(parameters: dict[str, Any]) -> None:
    """Unify the legacy ``ncomp_plsda`` alias and apply the backend's real default.

    Capacity is a scientific choice: an explicit value always wins. The legacy
    alias is accepted only when it does not contradict an explicit
    ``pred_components``; a conflict is left visible for the shared validator
    instead of being silently overwritten. When PLS-DA has no explicit capacity,
    the *registered* default of the selected backend is used, never a hardcoded
    two-component choice, and never another backend's default.
    """
    alias = parameters.get("ncomp_plsda")
    if alias is not None:
        if "pred_components" in parameters and parameters["pred_components"] != alias:
            return  # keep both so the shared parameter validator reports the conflict
        parameters["pred_components"] = alias
        parameters.pop("ncomp_plsda", None)
    # An omitted capacity stays omitted. MCP applies this backend's registered
    # default at invocation; semantic compilation must not inject a new value.


def _uses_fixed_pre_statistics_recipe(step: dict[str, Any]) -> bool:
    """Detect fixed 02 recipes, whose fields are their own contracts.

    Their PCA text names a recipe stage, not a PCA capacity choice: inserting
    an unsupported ``ncomp_pca`` here would be stripped again downstream and
    would mark an already-reviewed step stale on every compile.
    """
    tool_names = {_compact(name) for name
                  in [*(step.get("tools") or []), *((step.get("tool_parameters") or {}).keys())]}
    return bool(tool_names & _FIXED_PRE_STATISTICS_RECIPES)


def _stat_tools_and_parameters(group: list[dict[str, Any]], *,
                               selected_tool: str | None = None) -> tuple[list[str], dict[str, Any]]:
    candidates: list[str] = []
    parameters: dict[str, Any] = {}
    explicit_parameters: set[str] = set()
    for step in group:
        step_tools = _registered_stat_tools(step)
        if selected_tool and step_tools and selected_tool not in step_tools:
            continue
        for tool in step.get("tools") or []:
            entry = _find_any_supported(tool)
            if entry and entry.get("stage") == "statistical_analysis":
                candidates.append(entry["keyword"])
        for tool_name, values in (step.get("tool_parameters") or {}).items():
            if not isinstance(values, dict):
                continue
            entry = _find_any_supported(tool_name)
            if entry and entry.get("stage") == "statistical_analysis":
                candidates.append(entry["keyword"])
                if selected_tool and entry["keyword"] != selected_tool:
                    continue
            elif selected_tool and step_tools:
                # Method-level parameters can supplement a chosen call, but
                # another backend's explicit parameters never become shared.
                continue
            for key, value in values.items():
                if (entry and entry.get("stage") == "statistical_analysis") or key in _STAT_PARAMETER_KEYS:
                    parameters[key] = value
                    if entry and entry.get("stage") == "statistical_analysis":
                        explicit_parameters.add(key)

        text = " ".join([
            str(step.get("description") or ""),
            str(step.get("stage") or ""),
            " ".join(str(tool) for tool in step.get("tools") or []),
        ])
        compact = _compact(text)
        if (any(term in compact for term in ("randomforest", "randomforestclassifier"))
                and (not step_tools or "DeepLearning-based" in step_tools)):
            candidates.append("DeepLearning-based")
            if selected_tool in {None, "DeepLearning-based"}:
                parameters.setdefault("model_type", "rf")
        if any(term in compact for term in ("ttest", "welchttest", "t检验")):
            parameters.setdefault("test_method", "t")
        elif any(term in compact for term in ("mannwhitney", "wilcoxon")):
            parameters.setdefault("test_method", "mannwhitney")
        if any(term in compact for term in ("benjaminihochberg", "bhfdr", "fdr")):
            parameters.setdefault("use_fdr", True)
        if (any(term in compact for term in ("pca", "主成分分析"))
                and not _uses_fixed_pre_statistics_recipe(step)
                and not any(name.startswith("statistics_") for name in step_tools)):
            parameters.setdefault("ncomp_pca", 5)

    # Mentioning PLS identifies a method, not a hidden capacity choice. Capacity
    # comes from an explicit user value or the selected backend's registered default.
    chosen = list(dict.fromkeys(candidates))
    effective_tools = [selected_tool] if selected_tool else chosen
    current_tool = selected_tool if selected_tool and selected_tool.startswith("statistics_") else None
    registered_parameters = (_runtime_registry().get(current_tool, {}).get("params", {})
                             if current_tool else {})
    if current_tool and "parameters" not in registered_parameters:
        for key in ("test_method", "use_fdr"):
            if key not in explicit_parameters and key not in registered_parameters:
                parameters.pop(key, None)
    if current_tool and current_tool not in {
        "statistics_supervised_pls_da", "statistics_supervised_opls_da",
        "statistics_univariate_two_group", "statistics_univariate_multi_group",
    }:
        for key in ("test_method", "use_fdr"):
            if key not in explicit_parameters:
                parameters.pop(key, None)
    if "mixOmics" in effective_tools:
        for key in ("test_method", "ratio_pairs"):
            if key not in explicit_parameters:
                parameters.pop(key, None)
    if effective_tools == ["SIMCA"]:
        _normalize_simca_capacity(parameters)
        if parameters.get("test_method") in {"t", "mannwhitney"}:
            parameters["test_method"] = {"t": "welch_t", "mannwhitney": "mannwhitney_u"}[parameters["test_method"]]
        if "ratio_pairs" not in explicit_parameters:
            parameters.pop("ratio_pairs", None)
    if current_tool and "parameters" in registered_parameters:
        nested = copy.deepcopy(parameters.get("parameters") or {})
        for key in _STAT_PARAMETER_KEYS:
            if key not in parameters or key in registered_parameters:
                continue
            if (key in explicit_parameters and key in nested
                    and parameters[key] != nested[key]):
                # Preserve both explicit, contradictory choices. The invalid
                # outer key must reach validation and explicit planner repair.
                continue
            nested.setdefault(key, parameters.pop(key))
        if (current_tool in {"statistics_supervised_pls_da", "statistics_supervised_opls_da",
                             "statistics_univariate_two_group", "statistics_univariate_multi_group"}
                and nested.get("test_method") in {"t", "mannwhitney"}):
            nested["test_method"] = {"t": "welch_t", "mannwhitney": "mannwhitney_u"}[nested["test_method"]]
        if nested:
            parameters["parameters"] = nested
    elif current_tool and parameters.get("test_method") in {"t", "mannwhitney"}:
        parameters["test_method"] = {
            "t": "welch_t", "mannwhitney": "mannwhitney_u"}[parameters["test_method"]]
    return chosen, parameters


def _module_rules_enabled(plan: dict[str, Any]) -> bool:
    # The explicit version survives compilation and PlanDocument round trips.
    # Before compilation, module declarations also opt an unversioned plan in.
    if "tool_selection_version" in plan:
        return int(plan.get("tool_selection_version") or 0) >= 1
    return any(isinstance(step, dict) and bool(step.get("module"))
               for step in (plan.get("steps") or []))


def compile_semantic_plan(plan: dict, *, preserve_step_numbers: bool = False) -> dict:
    """Compile user-facing method descriptions into executable catalog steps.

    Method-only descriptions such as PCA, t-tests and FDR can supplement one
    backend invocation. Separate registered calls retain their own inputs,
    parameters and output references, even when their backend names match.
    """
    compiled = copy.deepcopy(plan)
    compiled["tool_selection_version"] = int(_module_rules_enabled(plan))
    raw_steps = compiled.get("steps")
    if not isinstance(raw_steps, list):
        return compiled

    # A may describe preprocessing + normalization as one sequential action.
    # Each registered tool still needs its own catalog stage and artifact edge.
    # Comparison mode remains one explicit comparison and is never split here.
    expanded_steps = []
    used_outputs = {name for step in raw_steps if isinstance(step, dict)
                    for name in _as_output_names(step.get("output_filename"))}
    for step in raw_steps:
        if not isinstance(step, dict):
            expanded_steps.append(step)
            continue
        tools = step.get("tools") or []
        entries = [_find_any_supported(tool) for tool in tools]
        if (step.get("mode", "sequential") != "sequential" or len(tools) < 2
                or any(entry is None for entry in entries)
                or len({entry["stage"] for entry in entries}) < 2):
            expanded_steps.append(step)
            continue
        previous_input = copy.deepcopy(step.get("input_filename") or "")
        for index, (tool, entry) in enumerate(zip(tools, entries)):
            child = copy.deepcopy(step)
            child["stage"] = entry["stage"]
            child["tools"] = [tool]
            child["selected_output_tool"] = None
            child["input_filename"] = previous_input
            values = _parameter_values_for(step.get("tool_parameters") or {}, tool, entry,
                                           (entry.get("mcp_tools") or [tool])[0])
            child["tool_parameters"] = {tool: copy.deepcopy(values)} if values else {}
            child["parameter_evidence"] = [
                item for item in step.get("parameter_evidence") or []
                if item.get("tool") in {tool, entry["keyword"], *(entry.get("mcp_tools") or [])}
            ]
            if index < len(tools) - 1:
                name = f"__step_{step.get('step_number')}_sequential_tool_{index + 1}"
                while name in used_outputs:
                    name += "_intermediate"
                used_outputs.add(name)
                child["output_filename"] = name
                child["expected_output"] = entry["primary_output"]["artifact_type"]
                child["quality_check"] = ""
            child["input_contract"] = {}
            child["output_contract"] = {}
            previous_input = copy.deepcopy(child.get("output_filename") or "")
            expanded_steps.append(child)
        compiled.setdefault("method_trace", {}).setdefault("selection_basis", []).append(
            f"步骤{step.get('step_number')}顺序工具跨多个注册阶段，按原顺序拆分并保留参数与产物引用"
        )
    raw_steps = expanded_steps
    new_steps: list[dict[str, Any]] = []
    old_to_new: dict[int, int] = {}
    output_aliases: dict[str, str] = {}
    pending: list[dict[str, Any]] = []

    def flush_stat_group() -> None:
        if not pending:
            return
        first, last = pending[0], pending[-1]
        tools, _ = _stat_tools_and_parameters(pending)
        parameters = {tool: values for tool in tools
                      if (values := _stat_tools_and_parameters(pending, selected_tool=tool)[1])}
        output = last.get("output_filename") or "statistical_results"
        merged = copy.deepcopy(first)
        assumptions: list[str] = []
        for item in pending:
            raw_assumptions = item.get("assumptions") or []
            if isinstance(raw_assumptions, str):
                raw_assumptions = [raw_assumptions]
            for assumption in raw_assumptions:
                if isinstance(assumption, str) and assumption not in assumptions:
                    assumptions.append(assumption)
        execution_assumption = "已选择的统计方法及其差异检验、校正和筛选由所选统计工具执行，具体模型以工具参数为准。"
        if execution_assumption not in assumptions:
            assumptions.append(execution_assumption)
        merged.update({
            "stage": "statistical_analysis",
            "description": "；".join(
                str(item.get("description") or "").strip()
                for item in pending if str(item.get("description") or "").strip()
            ) or "Automated statistical analysis",
            "input_filename": copy.deepcopy(first.get("input_filename") or ""),
            "output_filename": copy.deepcopy(output),
            "tools": tools,
            "tool_parameters": copy.deepcopy(parameters),
            "mode": "comparison" if len(tools) > 1 else "sequential",
            "selected_output_tool": first.get("selected_output_tool") if len(tools) > 1 else None,
            "expected_output": last.get("expected_output") or "statistical analysis results",
            "quality_check": last.get("quality_check") or first.get("quality_check") or "",
            "input_contract": {},
            "output_contract": {},
            "assumptions": assumptions,
        })
        if not merged.get("module"):
            merged["module"] = _inferred_step_module(merged, "statistical_analysis") or ""
        new_steps.append(merged)
        new_number = len(new_steps)
        for item in pending:
            old_number = int(item.get("step_number") or 0)
            if old_number:
                old_to_new[old_number] = new_number
            for name in _as_output_names(item.get("output_filename")):
                output_aliases[name] = str(output) if isinstance(output, str) else str(output[0])
        pending.clear()

    for step in raw_steps:
        if not isinstance(step, dict):
            new_steps.append(step)
            continue
        original_stage = str(step.get("stage") or "").strip()
        canonical_stage = _canonical_stage(original_stage)
        # A non-annotation stage alias such as isotope_annotation has already
        # resolved to a catalog stage; do not let the word "annotation" in
        # that alias trigger metabolite/library inference.
        if canonical_stage == original_stage or canonical_stage not in set(_catalog().get("stages", {})):
            canonical_stage = _annotation_stage(step, canonical_stage)
        canonical_stage = _stage_from_tools(step, canonical_stage)
        if original_stage and canonical_stage != original_stage:
            trace = compiled.setdefault("method_trace", {})
            if not isinstance(trace, dict):
                trace = {}
                compiled["method_trace"] = trace
            basis = trace.setdefault("selection_basis", [])
            if not isinstance(basis, list):
                basis = []
                trace["selection_basis"] = basis
            explanation = (
                f"Step {step.get('step_number')}: 旧 stage {original_stage!r} 依照工具目录/兼容名称"
                f"转换为 {canonical_stage!r}。"
            )
            if explanation not in basis:
                basis.append(explanation)
        if canonical_stage == "statistical_analysis" and _should_merge_stat_step(step):
            # A staged boundary must survive compilation: merging across it
            # would execute a later method before its diagnostic/replan point.
            if pending:
                registered_boundary = bool(_registered_stat_tools(step)) and any(
                    _registered_stat_tools(item) for item in pending)
                source = step.get("input_filename") or ""
                known_sources = [pending[0].get("input_filename") or "",
                                 *(item.get("output_filename") or "" for item in pending)]
                # A descriptor may refer to the earlier method result or its
                # original matrix. An unrelated real source is not that call.
                distinct_source = bool(source) and source not in known_sources
                pending_tools, existing_parameters = _stat_tools_and_parameters(pending)
                explicit_values = {
                    key: value for values in (step.get("tool_parameters") or {}).values()
                    if isinstance(values, dict) for key, value in values.items()
                }
                conflicting_parameters = any(
                    key in existing_parameters and existing_parameters[key] != value
                    for key, value in explicit_values.items()
                ) if len(pending_tools) <= 1 else bool(explicit_values)
                if (step.get("phase", "") != pending[0].get("phase", "")
                        or registered_boundary or distinct_source or conflicting_parameters):
                    flush_stat_group()
            pending.append(step)
            continue
        flush_stat_group()
        normalized = copy.deepcopy(step)
        normalized["stage"] = canonical_stage
        normalized_tools: list[str] = []
        tool_aliases: dict[str, str] = {}
        for tool in normalized.get("tools") or []:
            resolved = _resolve_semantic_tool(tool, canonical_stage)
            if resolved:
                normalized_tools.append(resolved)
                if str(tool) != resolved:
                    # 工具名被归一为 catalog keyword 时，参数键必须一起改名：
                    # 否则 to_mcp_plan 按新名字取参数会取空，参数被静默丢弃。
                    tool_aliases[str(tool)] = resolved
            else:
                normalized_tools.append(tool)
        if canonical_stage in {"library_matching", "unknown_identification"}:
            annotation_tool = _annotation_tool(step, canonical_stage)
            if annotation_tool and len(normalized_tools) <= 1:
                normalized_tools = [annotation_tool]
        normalized["tools"] = normalized_tools
        if not normalized.get("module"):
            normalized["module"] = _inferred_step_module(normalized, canonical_stage) or ""
        if normalized.get("mode") == "comparison" and len(normalized_tools) == 1:
            # Group comparisons (e.g. five-group PLS-DA) still use one tool.
            # The executor's comparison mode means multiple tool implementations.
            normalized["mode"] = "sequential"
            normalized["selected_output_tool"] = None
        if tool_aliases:
            parameters = normalized.get("tool_parameters")
            if isinstance(parameters, dict) and parameters:
                normalized["tool_parameters"] = {
                    tool_aliases.get(str(key), key): value for key, value in parameters.items()
                }
            evidence = normalized.get("parameter_evidence")
            if isinstance(evidence, list):
                for item in evidence:
                    if isinstance(item, dict) and str(item.get("tool")) in tool_aliases:
                        item["tool"] = tool_aliases[str(item["tool"])]
        if normalized.get("selected_output_tool"):
            selected = _find_any_supported(normalized["selected_output_tool"])
            if selected and selected.get("stage") == canonical_stage:
                normalized["selected_output_tool"] = selected["keyword"]
        new_steps.append(normalized)
        old_number = int(step.get("step_number") or 0)
        if old_number:
            old_to_new[old_number] = len(new_steps)
    flush_stat_group()

    # Multi-agent planning finalizes numbers only after review. In particular,
    # recompiling a runtime plan must never change completed execution keys.
    if preserve_step_numbers:
        used_numbers = set()
        next_number = max((int(step.get('step_number') or 0) for step in raw_steps), default=0) + 1
        for step in new_steps:
            number = int(step.get('step_number') or 0)
            if number <= 0 or number in used_numbers:
                number = next_number
                next_number += 1
            step['step_number'] = number
            used_numbers.add(number)
        old_to_new = {old: new_steps[index - 1]['step_number'] for old, index in old_to_new.items()}
        for row in (compiled.get('method_trace') or {}).get('tool_decisions', []):
            row['step_number'] = old_to_new.get(row.get('step_number'), row.get('step_number'))

    for step in new_steps:
        if not isinstance(step, dict):
            continue
        step["input_filename"] = _map_reference(type_repair.normalize_reference_value(step.get("input_filename")), output_aliases)
        step["output_filename"] = _map_reference(type_repair.normalize_reference_value(step.get("output_filename")), output_aliases)
    for item in [*(compiled.get("visualizations") or []), *(compiled.get("figure_requirements") or [])]:
        if isinstance(item, dict):
            source = int(item.get("source_step") or 0)
            item["source_step"] = old_to_new.get(source, source)
    for item in compiled.get("plot_specs") or []:
        if isinstance(item, dict):
            source = int(item.get("source_step") or 0)
            item["source_step"] = old_to_new.get(source, source)
            item["source_artifact"] = output_aliases.get(item.get("source_artifact"), item.get("source_artifact"))

    compiled["steps"] = new_steps
    repairs = _repair_cross_branch_dependencies(compiled["steps"])
    _record_planning_repairs(compiled, repairs)
    _rewire_unresolvable_inputs(compiled["steps"])
    if not preserve_step_numbers:
        for number, step in enumerate(compiled["steps"], start=1):
            step["step_number"] = number
    mark_changed_decisions(plan, compiled)
    # The semantic compiler owns the final executable tool list.  Refresh
    # structured decisions after splitting, merging, alias normalization and
    # deterministic repairs so their identity/parameters stay aligned.
    refresh_tool_decisions(compiled)
    return compiled


def validate_tool(tool: str, stage: str = "") -> dict:
    entry = _find(stage, tool)
    if entry and entry.get("support_status") == "supported":
        return {"original": tool, "tool": entry["keyword"], "status": "ok", "note": ""}
    if entry:
        return {"original": tool, "tool": entry["keyword"], "status": "fallback", "note": "MOA 已登记但当前不支持执行"}
    known = _find_any_supported(tool)
    if known:
        note = (f"工具 {tool} 已注册在 {known['stage']}，与当前 stage={stage} 不一致；"
                "请按真实动作拆分跨阶段步骤，保留原参数及数据依赖。")
    else:
        choices = [name for item in _entries()
                   if item.get("stage") == stage and item.get("support_status") == "supported"
                   for name in item.get("mcp_tools") or []]
        note = (f"未匹配到 MOA 规范语义工具 {tool}；当前 stage={stage} 的注册工具为 "
                + ", ".join(choices) + "。请依据方法与输入类型选择，不得发明工具名。")
    return {"original": tool, "tool": tool, "status": "fallback", "note": note}


class PlanConstraintError(RuntimeError):
    """受控的计划约束失败：保留可序列化诊断、失败候选与处理阶段元数据。

    ``phase``/``origin``/``attempts`` 都有默认值，兼容既有
    ``PlanConstraintError(violations, candidate=...)`` 调用。``origin`` 区分
    模型候选错误（``model``）与确定性后处理产生的错误（``postprocess``），
    ``phase`` 记录入口阶段（initial/method_review/evidence_revision/
    user_revision/contract_revision），避免 CLI/Web 把它们统称 JSON 解析失败。
    """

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
            note = item.get("note")
            parts.append(f"{label}: {tool} ({note})" if tool else f"{label}: {note}")
        details = "；".join(parts)
        meta = ", ".join(filter(None, [
            f"阶段={phase}" if phase else "",
            f"来源={origin}" if origin else "",
            f"尝试={attempts}次" if attempts else "",
        ]))
        prefix = f"[{meta}] " if meta else ""
        super().__init__(f"{prefix}无法生成满足当前 MCP 能力约束的计划: {details}")


def _profile_artifacts(profile: dict[str, Any] | None) -> set[str]:
    if not profile:
        return set()
    stage = str(profile.get("stage") or "")
    kinds = set(profile.get("kinds") or [])
    values = set()
    roles = profile.get("sample_roles") or {}
    if (roles.get("status") == "observed" and roles.get("value")
            and roles.get("source") and Path(roles["source"]).is_file()):
        values.add("sample_metadata_csv")
    if stage == "raw" or any(kind in kinds for kind in ("lcms_vendor_file", "lcms_vendor_dir")):
        values.add("raw_mass_spectrometry_directory")
        if profile.get("raw_vendors") == ["thermo"]:
            values.add("thermo_raw_directory")
    if stage == "converted" or "mzml" in kinds or any(kind.startswith("converted_") for kind in kinds):
        values.add("converted_mass_spectrometry_directory")
        for kind, artifact in (("converted_mzml", "mzml_directory"),
                               ("mzml", "mzml_directory"),
                               ("converted_mzxml", "mzxml_directory"),
                               ("converted_cdf", "cdf_directory")):
            if kind in kinds:
                values.add(artifact)
    if (not kinds and stage in {"table", "matrix", "peak"}) or kinds.intersection({"table_peak", "table_matrix", "feature_table"}) or any("feature_table" in kind for kind in kinds):
        values.add("feature_table_directory")
    if "table_quantitative_matrix" in kinds:
        values.add("quantitative_matrix")
    if "library_mgf" in kinds:
        values.update({"mgf_file", "spectra_directory"})
    if "table_statistics" in kinds:
        values.add("statistical_result_directory")
    if "table_annotated_statistics" in kinds:
        values.update({"statistical_result_directory", "annotated_feature_directory"})
    if "table_ranked" in kinds:
        values.add("ranked_feature_directory")
    if "table_importance" in kinds:
        values.add("feature_importance_directory")
    if "table_annotation" in kinds:
        values.add("compound_annotation_directory")
    mapping = profile.get("matrix_mapping") or {}
    if mapping.get("status") == "declared" and mapping.get("input_type") == "quantitative_matrix":
        values.discard("feature_table_directory")
        values.add("quantitative_matrix")
    if "table_long_peaks" in kinds:
        values.add("peak_table_directory")
    if "table_annotated_matrix" in kinds:
        values.update({"feature_table_directory", "compound_annotation_directory"})
    return values


def enrich_plan_contracts(plan: dict) -> dict:
    enriched = copy.deepcopy(plan)
    for step in enriched.get("steps", []):
        entries = [
            entry for tool in step.get("tools", []) or []
            if (entry := _find(step.get("stage", ""), tool)) is not None
            and entry.get("support_status") == "supported"
        ]
        if not entries:
            continue
        input_types = {type_repair.endpoints(entry, _entry_parameters(step, entry))[0]["artifact_type"] for entry in entries}
        output_types = {entry["primary_output"]["artifact_type"] for entry in entries}
        if len(input_types) == 1:
            step.setdefault("input_contract", {})["artifact_type"] = next(iter(input_types))
            step["input_contract"]["required_fields"] = sorted({
                field for entry in entries for field in entry["primary_input"].get("required_fields", [])
            })
        if len(output_types) == 1:
            step.setdefault("output_contract", {})["artifact_type"] = next(iter(output_types))
            step["output_contract"]["required_fields"] = sorted(set.intersection(*(
                set(entry["primary_output"].get("required_fields", [])) for entry in entries
            )))
    return enriched


def _external_mgf_input_error(input_name: str) -> str | None:
    path = Path(input_name).expanduser()
    if path.is_dir():
        candidates = list(path.glob("*.mgf"))
        if candidates and any(_external_mgf_input_error(str(candidate)) is None for candidate in candidates):
            return None
        return "目录没有可读取的 MS/MS MGF"
    if not path.is_file():
        return "外部 MGF 路径不存在"
    try:
        if is_valid_mgf(str(path)):
            return None
    except OSError:
        pass
    return "输入不是包含前体及碎片峰的 MGF，metadata/特征表不能代替 MS2"


def _entry_parameters(step: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    configured = step.get("tool_parameters") or {}
    if not isinstance(configured, dict):
        return {}
    names = [entry.get("keyword"), *(entry.get("mcp_tools") or []), *(entry.get("aliases") or [])]
    for name in names:
        params = configured.get(name)
        if isinstance(params, dict):
            return params
    return {}


_PEAK_ONLY_TYPES = frozenset({
    "peak_table_directory",
    "filtered_peak_table_directory",
    "rt_corrected_peak_table_directory",
})
_MATRIX_REQUESTS = frozenset({
    "feature_table_directory",
    "filtered_feature_table_directory",
    "aligned_feature_table_directory",
    "imputed_feature_table_directory",
    "batch_corrected_feature_table_directory",
})


def _producer_hint(producer: tuple[int, str] | None) -> str:
    """把"谁产出了这个不兼容的产物 + 它的契约说明"写进报错，供 LLM 精准修订。"""
    if not producer:
        return ""
    number, tools = producer
    notes: list[str] = []
    for name in [item.strip() for item in str(tools).split(",") if item.strip()]:
        entry = _find_any_catalog_entry(name)
        if not entry:
            continue
        note = (entry.get("primary_output") or {}).get("contract_note")
        if note:
            notes.append(f"{entry.get('keyword')}: {note}")
    text = f"该产物由步骤 {number}（{tools}）产出。"
    if notes:
        text += " 产出方契约: " + "；".join(notes)
    return text


def _peak_branch_hint(actual_types: Iterable[str], expected: str) -> str:
    """逐运行峰表分支无论怎么接都到不了矩阵消费者时，直接给出可执行的替代方案。"""
    if expected in _MATRIX_REQUESTS and set(actual_types) <= _PEAK_ONLY_TYPES:
        return (
            "该分支只产出逐运行峰表，无法到达缺失值填补/批次校正/统计/FBMN；"
            "请使用当前目录的 ms_preprocessing_xcms、ms_preprocessing_mzmine 或 "
            "ms_preprocessing_openms 从 mzML 生成跨样本特征表；"
            "统计分析还须经过02固定六步预处理并消费其发布视图。"
        )
    return ""


def _producer_candidates(expected: str, limit: int = 8) -> str:
    """列出能产出该类型的 catalog 工具，避免 LLM 只能靠猜。"""
    names: list[str] = []
    for entry in _entries():
        if entry.get("support_status") != "supported":
            continue
        produced = {entry["primary_output"]["artifact_type"]}
        produced.update(item["artifact_type"] for item in entry.get("input_dependent_outputs") or [])
        produced.update(item["artifact_type"] for item in entry.get("conditional_outputs") or [])
        if not any(_artifact_compatible(actual, expected) for actual in produced):
            continue
        mcp_names = entry.get("mcp_tools") or []
        names.append(f"{entry['keyword']}({mcp_names[0] if mcp_names else ''})")
    if not names:
        return ""
    return f" 可产出 {expected} 的工具: {', '.join(names[:limit])}。"


def _tool_identity(name: Any) -> str:
    """把 tool 名/别名/MCP 名归并为同一身份，便于证据与步骤工具对齐。"""
    entry = _find_any_supported(name)
    if entry:
        return _compact(entry.get("keyword"))
    return _compact(name)


def _user_group_requirement(plan: dict[str, Any]) -> str:
    """从程序构建的来源记录判定用户显式分组要求（independent/merge/""）。

    只认 ``user_input`` / ``user_feedback``：``program_validation`` 与 metadata
    事实不算用户要求，模型自述的 user_provided 也不在这里，因而不能凭自称获得优先。
    """
    trace = plan.get("method_trace") or {}
    records = trace.get("input_provenance") or []
    for item in reversed(records):
        if not isinstance(item, dict) or item.get("kind") not in {"user_input", "user_feedback"}:
            continue
        requirement = classify_group_requirement(str(item.get("text") or ""))
        # These records originate from the caller, never the planner response.
        if requirement:
            return requirement
    return ""


def _normalized_mapping(value: Any) -> dict[str, str] | None:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return None
    if not isinstance(value, dict):
        return None
    return {str(key): str(item).strip() for key, item in value.items()}


def _group_mapping_evidence(plan: dict[str, Any], step: dict[str, Any], tool: str,
                            mapping: Any) -> tuple[bool, str]:
    """Require a parameter-specific rationale bound to a real source and value.

    A literature claim must cite a source the program actually supplied or
    retrieved *and* carry the same candidate mapping; a model-authored source
    string, or a value that differs from the submitted mapping, is not a basis.
    An exploratory (``inferred``) claim must cite a concrete current-data
    diagnostic, never a paper or an empty self-assertion.
    """
    trace = plan.get("method_trace") or {}
    literature_sources: set[str] = set()
    diagnostic_sources: set[str] = set()
    for record in trace.get("input_provenance") or []:
        if not isinstance(record, dict):
            continue
        kind = str(record.get("kind") or "")
        text = str(record.get("text") or "").strip()
        if kind == "user_reference":
            literature_sources.add(text)
            literature_sources.update(value.rstrip(".。),）") for value in re.findall(r"(/[^\s,;，；]+)", text))
        elif kind == "reference_content":
            literature_sources.update(re.findall(r"10\.\d{4,9}/[\w.\-]+", text))
        elif kind in {"data_fact", "scientific_diagnostic"}:
            diagnostic_sources.add(text)
    for ref in step.get("evidence_refs") or []:
        if not isinstance(ref, dict):
            continue
        if ref.get("support") in {"retrieved", "selected", "verified"}:
            literature_sources.update(str(ref.get(key) or "") for key in ("source_id", "source_path"))
        if ref.get("support") == "verified" and str(ref.get("evidence_kind") or "") not in {"", "unknown"}:
            diagnostic_sources.update(str(ref.get(key) or "") for key in ("source_id", "source_path"))
    literature_sources.discard("")
    diagnostic_sources.discard("")
    candidate = _normalized_mapping(mapping)
    if candidate is None:
        return False, ""
    for evidence in step.get("parameter_evidence") or []:
        if not isinstance(evidence, dict) or evidence.get("parameter") != "group_mapping":
            continue
        if evidence.get("tool") and _tool_identity(evidence["tool"]) != _tool_identity(tool):
            continue
        if not str(evidence.get("rationale") or "").strip():
            continue
        if _normalized_mapping(evidence.get("value")) != candidate:
            continue
        source = str(evidence.get("source") or "").strip()
        kind = str(evidence.get("source_kind") or "")
        if kind == "literature" and source in literature_sources:
            return True, kind
        if kind == "inferred" and source and source in diagnostic_sources:
            return True, kind
    return False, ""


def _skill_declared_group_mapping(applied_skill: Any) -> dict | None:
    """读取程序选定 skill 真实声明的 group_mapping；不可用时返回 None。"""
    name = str(applied_skill or "").strip()
    if not name:
        return None
    try:
        from plan.planner_extension import parse_skill_requirements
        from plan.skill_loader import load_skill_text
    except Exception:  # noqa: BLE001 - skill 解析不可用不构成合并依据
        return None
    text = load_skill_text(name)
    if not text:
        return None
    try:
        for requirement in parse_skill_requirements(text):
            if (str(requirement.get("parameter") or "") == "group_mapping"
                    and isinstance(requirement.get("requested_value"), dict)):
                return requirement["requested_value"]
    except Exception:  # noqa: BLE001
        return None
    return None


def _mapping_matches_skill(mapping: dict, declared: dict, groups=None) -> bool:
    """Compare complete partitions, including implicit identity mappings."""
    if not isinstance(mapping, dict) or not isinstance(declared, dict):
        return False
    names = list(groups) if groups is not None else sorted(set(mapping) | set(declared))
    if not names:
        return False
    def partition(values):
        buckets = {}
        for group in names:
            buckets.setdefault(str(values.get(group, group)).strip(), set()).add(group)
        return {frozenset(members) for members in buckets.values()}
    return partition(mapping) == partition(declared)


def _metadata_control_groups(data_profile: dict[str, Any] | None) -> set[str]:
    """控制组只来自 metadata 的显式角色信息，绝不按组名里的 pool/QC 字面猜。"""
    profile = data_profile or {}
    controls = {
        str(item).strip() for item in profile.get("control_groups") or [] if str(item).strip()
    }
    role_map = profile.get("group_roles") or {}
    if isinstance(role_map, dict):
        controls.update(
            str(group).strip() for group, role in role_map.items()
            if str(role).strip().lower() in {"qc", "blank", "pool", "solvent", "quality control"}
        )
    return controls


def _user_merge_groups(plan: dict[str, Any], groups: list[str]) -> list[str]:
    """Actual metadata groups named by the newest explicit user merge clause.

    ``classify_group_requirement`` only says *that* a merge was requested; this
    binds the permission to the concrete groups the user named, so a generic
    "允许合并" cannot authorize an arbitrary different mapping.
    """
    trace = plan.get("method_trace") or {}
    records = [
        row for row in trace.get("input_provenance") or []
        if isinstance(row, dict) and row.get("kind") in {"user_input", "user_feedback"}
    ]
    for record in reversed(records):
        text = str(record.get("text") or "")
        if classify_group_requirement(text) != "merge":
            continue
        merged: list[str] = []
        for clause in re.split(r"[。；;.!?！？\n]", text):
            if not clause.strip() or classify_group_requirement(clause) != "merge":
                continue
            for group in _mentioned_groups(clause, groups):
                if group not in merged:
                    merged.append(group)
        return merged
    return []


def _group_mapping_error(plan: dict[str, Any], step: dict[str, Any], tool: str,
                         raw_mapping: Any, groups: list[str],
                         data_profile: dict[str, Any] | None) -> dict | None:
    """校验单个 group_mapping；返回错误项或 None（合法）。

    区分"意外碰撞/非法结构"与"有依据的有意合并"：部分映射把两组并到同一标签、
    即使目标标签未在原始组中列出，只要用户原文明确要求或方法/文献给出
    group_mapping 证据，就视为有意合并；无依据时保持原组独立。
    """
    original = raw_mapping
    try:
        mapping = raw_mapping
        if isinstance(mapping, str):
            mapping = json.loads(mapping) if mapping.strip() else {}
        if not isinstance(mapping, dict):
            raise ValueError("group_mapping 必须为对象")
    except (TypeError, ValueError) as exc:
        return {
            "step": step.get("step_number"), "status": "error", "tool": tool,
            "type": "study_design_contract", "original": original,
            "note": (
                f"metadata要求保留{len(groups)}个生物分组{groups}：group_mapping 无法解析（{exc}）。"
                '该参数必须是 {"原组":"分析组"} 对象或该对象的JSON字符串，'
                '不能填列名"Group"或分组数组；若直接使用metadata原分组，请省略group_mapping。'
            ),
        }
    normalized = {str(key): value for key, value in mapping.items()}
    unknown_sources = sorted(key for key in normalized if key not in groups)
    if unknown_sources:
        return {
            "step": step.get("step_number"), "status": "error", "tool": tool,
            "type": "study_design_contract", "original": original,
            "note": f"metadata生物分组为{groups}；group_mapping 含未知源组 {unknown_sources}。",
        }
    labels: dict[str, str] = {}
    for group in groups:
        target = normalized.get(group, group)
        if not isinstance(target, str) or not target.strip():
            return {
                "step": step.get("step_number"), "status": "error", "tool": tool,
                "type": "study_design_contract", "original": original,
                "note": (f"metadata要求保留{len(groups)}个生物分组{groups}："
                         f"组 {group!r} 映射到空标签 {target!r}。"),
            }
        labels[group] = target.strip()
    controls = _metadata_control_groups(data_profile)
    leaked = sorted(controls.intersection(normalized) | controls.intersection(labels.values()))
    if leaked:
        return {
            "step": step.get("step_number"), "status": "error", "tool": tool,
            "type": "study_design_contract", "original": original,
            "note": (f"metadata角色显示 {leaked} 为 QC/blank 控制样本，不能进入监督模型Y；"
                     "请从 group_mapping 移除控制组。"),
        }
    distinct = sorted(set(labels.values()))
    if len(distinct) < 2:
        return {
            "step": step.get("step_number"), "status": "error", "tool": tool,
            "type": "study_design_contract", "original": original,
            "note": (f"metadata要求保留{len(groups)}个生物分组{groups}：group_mapping "
                     f"映射后只剩 {distinct}，不足两组，无法进行监督判别分析。"),
        }
    requirement = _user_group_requirement(plan)
    if len(distinct) == len(groups) and requirement != "independent":
        return None
    if all(str(key) == str(value) for key, value in normalized.items()):
        return None
    if requirement == "independent":
        return {
            "step": step.get("step_number"), "status": "error", "tool": tool,
            "type": "study_design_contract", "original": original,
            "note": (f"metadata生物分组{groups}；group_mapping 合并为 {distinct}，"
                     "与用户原文明确要求的各组独立/不合并冲突。请恢复原组独立。"),
        }
    if requirement == "merge":
        requested = _user_merge_groups(plan, groups)
        buckets = {}
        for group in groups:
            buckets.setdefault(labels[group], set()).add(group)
        merged = [bucket for bucket in buckets.values() if len(bucket) > 1]
        if len(requested) >= 2 and merged == [set(requested)]:
            return None
        return {
            "step": step.get("step_number"), "status": "error", "tool": tool,
            "type": "study_design_contract", "original": original,
            "note": f"用户明确合并范围 {requested} 与候选分析映射分区 {merged} 不一致；不得用文献覆盖明确用户范围。",
        }
    allowed, _basis = _group_mapping_evidence(plan, step, tool, normalized)
    if not allowed:
        declared = _skill_declared_group_mapping(
            (plan.get("method_trace") or {}).get("applied_skill")
        )
        allowed = bool(declared is not None and _mapping_matches_skill(normalized, declared, groups))
    if allowed:
        return None
    return {
        "step": step.get("step_number"), "status": "error", "tool": tool,
        "type": "study_design_contract", "original": original,
        "note": (f"metadata分组{groups} 被 group_mapping 折叠为 {distinct}，但缺少可追溯依据："
                 "用户原文未要求合并，且没有方法 Skill/文献的 group_mapping 证据；"
                 "模型自述 user_provided 不构成依据。请保留原组独立，或补充真实用户要求/方法依据。"),
    }


def explicit_statistical_requests(plan: dict) -> dict:
    """Read a small existing statistical contract from trusted caller records only."""
    requests = {}
    for record in (plan.get("method_trace") or {}).get("input_provenance") or []:
        if record.get("kind") not in {"user_input", "user_feedback"}:
            continue
        text = str(record.get("text") or "")
        capacity = re.search(r"(?:固定|使用|采用)\s*(\d+)\s*个?\s*(?:预测)?成分", text)
        permutations = re.search(r"(\d+)\s*次\s*置换", text)
        vip = re.search(r"VIP\s*(>=|>|≥)\s*(\d+(?:\.\d+)?)", text, re.I)
        if capacity:
            requests["capacity"] = int(capacity[1])
        if permutations:
            requests["n_permutations"] = int(permutations[1])
        if vip:
            requests.update(vip_threshold=float(vip[2]), vip_strict=vip[1] == ">")
    return requests


def _explicit_statistical_request_errors(plan: dict) -> list[dict]:
    """Reject lost explicit user parameters; never silently bind or change values."""
    requested = explicit_statistical_requests(plan)
    if not requested:
        return []
    errors = []
    registry = _runtime_registry()
    for step in plan.get("steps") or []:
        for tool in step.get("tools") or []:
            entry = _find_any_supported(str(tool))
            if not entry or entry.get("keyword") not in {
                    "SIMCA", "mixOmics", "statistics_supervised_pls_da"}:
                continue
            params = _entry_parameters(step, entry)
            current_pls = entry.get("keyword") == "statistics_supervised_pls_da"
            if current_pls:
                params = params.get("parameters") or {}
                if not isinstance(params, dict):
                    continue  # The parameter schema reports this malformed object.
            if params.get("model_type") == "oplsda":
                continue
            name = entry["mcp_tools"][0]
            defaults = (registry.get(name) or {}).get("defaults") or {}
            if current_pls:
                from src.tools.ropls_plsda import run_ropls_plsda
                import inspect
                defaults = {name: parameter.default
                            for name, parameter in inspect.signature(run_ropls_plsda).parameters.items()
                            if parameter.default is not inspect.Parameter.empty}
            expected = {("pred_components" if current_pls or entry["keyword"] == "SIMCA" else "ncomp_plsda")
                        if key == "capacity" else key: value for key, value in requested.items()}
            for parameter, value in expected.items():
                actual = params.get(parameter, defaults.get(parameter))
                same = actual == value
                if parameter != "vip_strict":
                    try:
                        same = float(actual) == float(value)
                    except (TypeError, ValueError):
                        same = False
                if not same:
                    errors.append({"step": step.get("step_number"), "tool": tool,
                        "status": "error", "type": "explicit_user_parameter", "parameter": parameter,
                        "note": f"真实用户明确要求 {parameter}={value!r}，但当前有效值为 {actual!r}。"
                                "请在实际tool_parameters中保留明确值与严格运算符；能力冲突须报告，不能静默改值。"})
    return errors


def _metadata_role_errors(plan: dict, data_profile: dict[str, Any] | None) -> list[dict]:
    """Check the same semantic metadata prerequisites used by B and kNN."""
    from src.metadata_roles import validate_preprocessing_roles, validate_batch_preprocessing_metadata
    from src.table_contracts import read_table

    source = ((data_profile or {}).get("sample_roles") or {}).get("source")
    errors = []
    for step in plan.get("steps", []):
        for tool in step.get("tools", []):
            entry = type_repair.find_entry(step.get("stage", ""), tool)
            if not entry or entry.get("keyword") not in {"kNN", "pre_statistics_qc_pipeline",
                                                          "pre_statistics_batch_pipeline",
                                                          "pre_statistics_general_pipeline"}:
                continue
            parameters = type_repair.step_params(step, entry)
            path = parameters.get("metadata_csv") or source
            if not path or not Path(path).is_file():
                continue
            try:
                role_parameters = ({**parameters, "neighbor_scope": "sample_only"}
                                   if entry.get("keyword") in {"pre_statistics_qc_pipeline",
                                                               "pre_statistics_general_pipeline"}
                                   else parameters)
                metadata = read_table(path)
                if entry.get("keyword") == "pre_statistics_batch_pipeline":
                    validate_batch_preprocessing_metadata(metadata, parameters)
                else:
                    validate_preprocessing_roles(metadata, role_parameters)
            except ValueError as exc:
                errors.append({"step": step.get("step_number"), "status": "error",
                               "type": "metadata_role_contract", "tool": tool, "note": str(exc)})
    return errors


def _observed_polarity(data_profile: dict[str, Any] | None) -> str:
    fact = (data_profile or {}).get("polarity")
    if isinstance(fact, dict) and fact.get("status") == "observed":
        values = fact.get("value")
        if isinstance(values, str):
            values = [values]
        modes = {str(value).strip().casefold() for value in values or [] if str(value).strip()}
        if len(modes) == 1:
            return next(iter(modes))
    return ""


def _library_mode_error(step: dict, tool: str, path: Path,
                        data_profile: dict[str, Any] | None) -> dict | None:
    """Reject an ion-mode/platform-incompatible local manifest without substitution."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict):
        return None
    manifest_mode = str(manifest.get("ion_mode") or "").strip().casefold()
    if not manifest_mode:
        return None
    observed = _observed_polarity(data_profile)
    if observed and manifest_mode != observed:
        return {
            "step": step.get("step_number"), "status": "error",
            "type": "external_reference_resource", "tool": tool, "original": str(path),
            "note": (f"谱库清单 {path.name} 的 ion_mode={manifest_mode!r} 与当前观测离子模式 "
                     f"{observed!r} 不符；不得把正离子库用于负离子数据（反之亦然）。"
                     "请依据已发现且适配的本地库修订选择，不得静默替换谱库。"),
        }
    platform = str((data_profile or {}).get("platform") or "").strip().casefold()
    library_platform = str(manifest.get("platform") or manifest.get("name") or "").casefold()
    if platform in {"gcms", "gc-ms", "gcei", "gc-ei"} and not re.search(r"gc.?ei|gc.?ms|electron ion", library_platform):
        return {
            "step": step.get("step_number"), "status": "error",
            "type": "external_reference_resource", "tool": tool, "original": str(path),
            "note": (f"当前平台为 GC-EI（{platform}），不能使用 LC-MS/MS 谱库清单 {path.name}"
                     f"（ion_mode={manifest_mode!r}）；请选择真实适配的本地库或明确缺失。"),
        }
    return None


def _external_reference_resource_error(step: dict, tool: str, values: dict,
                                       data_profile: dict[str, Any] | None = None) -> dict | None:
    """Check an explicitly chosen installed spectrum library without substituting it."""
    reference = values.get("reference_path")
    if step.get("stage") != "library_matching" or not reference:
        return None
    if isinstance(reference, str) and Path(reference).is_file():
        path = Path(reference)
        if path.suffix.lower() == ".json":
            return _library_mode_error(step, tool, path, data_profile)
        return None
    return {
        "step": step.get("step_number"), "status": "error", "type": "external_reference_resource",
        "tool": tool, "original": reference,
        "note": f"显式参考谱库文件不存在或不是文件: {reference}。"
                "reference_path 必须使用实际可读的 MSP/MGF 或 JSON 清单路径；"
                "请依据已安装资源事实或用户提供的文件修订选择，不得编造路径或静默替换谱库。",
    }


def _presence_count_claim_errors(step: dict, data_profile: dict | None) -> list[dict]:
    """Check explicit current minimum-count promises against real filter semantics."""
    from src.tool_capabilities import feature_presence_facts

    errors = []
    for tool, values in (step.get('tool_parameters') or {}).items():
        entry = type_repair.find_entry(step.get('stage', ''), tool)
        if not entry or not isinstance(values, dict):
            continue
        if not ({'preprocess_feature_matrix', 'pre_statistics_qc_pipeline', 'pre_statistics_batch_pipeline',
                 'pre_statistics_general_pipeline'}
                & set(entry.get('mcp_tools', []))) or not values.get('presence_filter', True):
            continue
        facts = feature_presence_facts(values, data_profile)
        if facts['scope'] != 'any_group' or not facts['minimum_present']:
            continue
        for evidence in step.get('parameter_evidence') or []:
            if evidence.get('parameter') != 'min_presence' or evidence.get('source_kind') not in {'inferred', 'tool_default', 'user_provided'}:
                continue
            rationale = str(evidence.get('rationale') or '')
            claims = []
            for match in re.finditer(r'(?:至少|≥|>=|at\s+least)\s*(\d+)\s*/\s*(\d+)', rationale, re.I):
                if re.search(r'(?:不代表|不要求|并非|不是|不等于|≠).{0,8}$', rationale[max(0, match.start()-18):match.start()]):
                    continue
                claims.append((int(match.group(1)), int(match.group(2))))
            for match in re.finditer(r'(\d+)\s*个(?:重复|样本)[^。；;\n]{0,12}(?:检出|存在|非缺失)\s*(\d+)\s*个', rationale):
                if '要求' in rationale[:match.start()] or '至少' in rationale[:match.start()]:
                    claims.append((int(match.group(2)), int(match.group(1))))
            for present, total in claims:
                actual = {row['required'] for row in facts['minimum_present'].values() if row['total'] == total}
                if actual and present not in actual:
                    errors.append({'step': step.get('step_number'), 'status': 'error', 'tool': tool,
                        'type': 'presence_count_claim',
                        'note': f"min_presence={facts['threshold']} uses fraction>=threshold after missing interpretation; "
                                f"observed n={total} requires {sorted(actual)} present, not the promised {present}/{total}. "
                                'A must make the threshold and stated count consistent; no automatic threshold change.'})
    return errors


def _network_input_claim_errors(plan: dict) -> list[dict]:
    """Do not discard an explicit, compatible port selection as mere lineage."""
    errors = []
    prior_names = set()
    for step in plan.get('steps') or []:
        fbmn = False
        fbmn_tool = 'FBMN'
        from src.type_planner import effective_entry
        for tool in step.get('tools') or []:
            entry = _find_any_supported(tool) or {}
            if entry.get('keyword') == 'FBMN':
                fbmn = True
            elif entry.get('keyword') == 'identification_gnps':
                try:
                    if effective_entry(entry, _entry_parameters(step, entry)).get('backend_tool') == 'FBMN':
                        fbmn = True
                        fbmn_tool = entry['keyword']
                except ValueError:
                    pass
        if fbmn:
            inputs = _as_output_names(step.get('input_filename'))
            for position, parameter in enumerate(('input_mgf', 'input_feature_table')):
                if position >= len(inputs):
                    continue
                claims = [values[parameter] for values in (step.get('tool_parameters') or {}).values()
                          if isinstance(values, dict) and parameter in values]
                claims += [item.get('value') for item in step.get('parameter_evidence') or []
                           if item.get('parameter') == parameter and item.get('source_kind') in {'inferred', 'user_provided'}]
                for claim in claims:
                    if isinstance(claim, str) and claim in prior_names and inputs[position] in prior_names and claim != inputs[position]:
                        errors.append({'step': step.get('step_number'), 'status': 'error', 'tool': fbmn_tool,
                            'type': 'input_binding_claim',
                            'note': f"{parameter} is bound by input_filename to {inputs[position]!r}, "
                                    f"but the explicit parameter/source evidence selects {claim!r}. "
                                    'Make the role binding and source claim consistent. min_correlation=0 only disables edge filtering; nodes still consume the chosen matrix.'})
        prior_names.update(_as_output_names(step.get('output_filename')))
    return errors


def _statistical_sample_capacity_errors(step: dict, data_profile: dict | None) -> list[dict]:
    """Check the declared ropls stratified-fold contract, without choosing H/F."""
    fact = (data_profile or {}).get("replicates") or {}
    counts = fact.get("value") if fact.get("status") == "observed" else None
    if not isinstance(counts, dict) or not counts:
        return []
    errors = []
    for tool, params in (step.get("tool_parameters") or {}).items():
        entry = type_repair.find_entry(step.get("stage", ""), tool)
        if not entry or not isinstance(params, dict):
            continue
        public_pls = "statistics_supervised_pls_da" in (entry.get("mcp_tools") or [])
        if public_pls:
            params = params.get("parameters") or {}
            if not isinstance(params, dict):
                continue
        elif entry.get("keyword") != "SIMCA":
            continue
        if not public_pls and params.get("model_type", "auto") == "oplsda":
            continue
        mapped = {}
        from src.tool_capabilities import parse_group_mapping, resolve_statistical_model
        try:
            mapping = parse_group_mapping(params.get("group_mapping"),
                list(counts) + list(_metadata_control_groups(data_profile)))
        except ValueError:
            continue  # the shared parameter validation reports the malformed map
        for group, count in counts.items():
            if str(group).strip().casefold() in {"bk", "qc"} or group in _metadata_control_groups(data_profile):
                continue
            if params.get("comparison_groups") is not None and group not in params["comparison_groups"]:
                continue
            if isinstance(count, bool) or not isinstance(count, int) or count <= 0:
                return []
            target = mapping.get(group, group)
            mapped[target] = mapped.get(target, 0) + count
        if len(mapped) < 2 or (not public_pls and resolve_statistical_model(params, group_count=len(mapped)) == "oplsda"):
            continue
        folds = params.get("cv_folds", 3)
        if isinstance(folds, int) and folds > min(mapped.values()):
            errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                           "type": "statistical_sample_capacity",
                           "note": f"ropls PLS-DA cv_folds={folds} exceeds observed smallest analysis group "
                                   f"n={min(mapped.values())}; each stratified test fold must cover every class. "
                                   "A must choose a feasible fold count or another applicable analysis; "
                                   "do not merge groups or silently reduce folds to bypass this contract."})
    return errors


def _statistical_parameter_errors(step: dict, data_profile: dict | None = None,
                                  prior_outputs=()) -> list[dict]:
    errors = []
    for tool in step.get("tools") or []:
        entry = _find_any_supported(str(tool))
        if not entry:
            continue
        names = entry.get("mcp_tools") or []
        public_name = next((name for name in names if name in {
            "statistics_supervised_pls_da", "statistics_supervised_opls_da"}), None)
        if public_name:
            outer = _parameter_values_for(step.get("tool_parameters") or {},
                                          entry["keyword"], entry, public_name) or {}
            values = outer.get("parameters", {}) if isinstance(outer, dict) else None
            if (not isinstance(values, dict) or "model_type" in outer or "model_type" in values):
                errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                               "type": "statistical_parameter_contract",
                               "note": "现行监督工具由名称固定模型身份；parameters 必须是对象且不得注入 model_type。"})
                continue
            # The adapters accept **parameters but enforce their own finite
            # forwarding lists. Reuse those lists at the planning boundary.
            accepted = _supervised_parameter_names(public_name)
            unknown = sorted(set(values) - accepted)
            if unknown:
                errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                               "type": "statistical_parameter_contract",
                               "note": f"unaccepted nested producer parameters: {unknown}; "
                                       f"allowed={sorted(accepted)}"})
            # Internal validation copy only; the public request is never rewritten.
            if public_name == "statistics_supervised_opls_da" and values.get("use_fc_threshold") is None:
                errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                               "type": "statistical_parameter_contract", "parameter": "use_fc_threshold",
                               "note": "新版 OPLS-DA 入口要求在 parameters 中显式声明 use_fc_threshold；"
                                       "请由 A 依据实际比较选择阈值策略，不自动补写。"})
            values = {**values, "model_type": "plsda" if public_name.endswith("_pls_da") else "oplsda"}
        elif "statistical_analysis_simca" in names:
            values = _parameter_values_for(step.get("tool_parameters") or {},
                                          entry["keyword"], entry, "statistical_analysis_simca")
        else:
            continue
        if (isinstance(values, dict) and "ncomp_plsda" in values
                and "pred_components" in values
                and values["ncomp_plsda"] != values["pred_components"]):
            errors.append({
                "step": step.get("step_number"), "status": "error", "tool": tool,
                "type": "statistical_parameter_contract", "parameter": "pred_components",
                "note": ("pred_components 与 ncomp_plsda 是同一预测容量的等价写法，当前分别给出 "
                         f"{values['pred_components']!r} 与 {values['ncomp_plsda']!r}，不能静默覆盖；"
                         "请只保留一个明确值并说明依据。"),
            })
            continue
        from src.tool_capabilities import statistical_capability_issues, resolve_statistical_model
        groups = list((data_profile or {}).get("biological_groups") or [])
        from src.tool_capabilities import analysis_group_count, select_comparison_groups
        observed = groups + list(_metadata_control_groups(data_profile))
        try:
            groups = select_comparison_groups(groups, (values or {}).get("comparison_groups"))
            count = analysis_group_count(groups, (values or {}).get("group_mapping"), observed_groups=observed) if groups else None
        except ValueError as exc:
            errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                           "type": "statistical_parameter_contract", "note": str(exc)})
            continue
        from src.table_contracts import bound_statistical_numeric_facts
        numeric = bound_statistical_numeric_facts(step, values or {}, data_profile,
                                                  prior_outputs=prior_outputs)
        if numeric.get("status") == "binding_conflict":
            errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                           "type": "matrix_input_contract", "parameter": "matrix_schema",
                           "note": str(numeric.get("reason")) + "; current materialized matrix: "
                                   + str(numeric.get("materialized_input") or numeric.get("source_path"))
                                   + "; matrix_schema belongs to this artifact, not the original raw input. "
                                   + "Use its canonical sidecar (or None to read that sidecar): "
                                   + str(numeric.get("current_matrix_schema")),
                           "current_matrix_schema": numeric.get("current_matrix_schema")})
        for issue in statistical_capability_issues(values, group_count=count, numeric_facts=numeric,
                transform_constraints=(data_profile or {}).get("transform_constraints")):
            errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                           "type": issue["status"] if issue["status"] == "data_precondition" else "statistical_parameter_contract", "note": issue["note"],
                           "parameter": issue["parameter"], "biological_groups": groups,
                           "analysis_group_count": count,
                           "resolved_model": resolve_statistical_model(values, group_count=count)})
    return errors


_STAT_CLAUSE_SPLIT_RE = re.compile(r"[，,。；;\n]+")
_STAT_CANCELLATION_MARKER_RE = re.compile(
    r"(?<![不A-Za-z])(?:只需要|只需|只要|仅仅|只|仅)"
    r"|(?<![不])(?:不再|不进行|不采用|不使用|不需要|不做|不要|无需|取消|禁止|排除|不用)"
    r"|(?<![A-Za-z])(?:only|without|skip|no)(?![A-Za-z])",
    re.I,
)
_STAT_CANCELLATION_TERM_RE = re.compile(
    r"(?P<term>"
    r"(?<![A-Za-z])O?PLS(?:[\s_-]*DA)?(?![A-Za-z])"
    r"|正交\s*偏最小二乘判别(?:分析)?"
    r"|偏最小二乘判别(?:分析)?"
    r"|(?<![A-Za-z])PCA(?![A-Za-z])"
    r"|主成分分析"
    r"|无监督(?:分析|学习)?"
    r"|(?<![A-Za-z])unsupervised(?![A-Za-z])"
    r"|监督(?:分析|模型|学习)?"
    r"|(?<![A-Za-z])supervised(?![A-Za-z])"
    r"|统计(?:分析)?"
    r"|(?<![A-Za-z])statistical\s+analysis(?![A-Za-z])"
    r")",
    re.I,
)
_PAIR_SCOPE_RE = re.compile(
    r"(?<![不A-Za-z])(?:只需要|只需|仅需|只要|只|仅|only)\s*"
    r"(?:比较|对比|分析|做|进行|compare|restrict\s+to)\s*"
    r"([^，,。；;\n]*)",
    re.I,
)
_ONLY_MARKERS = {"只", "仅", "只需", "只要", "只需要", "仅仅", "only"}
# "只/仅/不做" must directly introduce the analysis name. A parameter or
# descriptor in between ("仅使用默认参数做PLS-DA") is not an exclusion.
_STAT_DIRECTIVE_LEAD_RE = re.compile(
    r"^\s*(?:(?:做|进行|完成|运行|跑|执行|采用|使用|要|需要|需|run|do|perform|execute|use)\s*)*",
    re.I,
)


def _statistical_term_kind(term: str) -> str:
    text = str(term or "").strip()
    folded = re.sub(r"[\s_-]+", "", text.casefold())
    if "pca" in folded or "主成分" in text:
        return "pca"
    if "无监督" in text or "unsupervised" in folded:
        return "unsupervised"
    if "监督" in text or "supervised" in folded:
        return "supervised"
    if "统计" in text:
        return "statistics"
    if "正交" in text or folded.startswith("opls"):
        return "oplsda"
    if "偏最小二乘" in text or "pls" in folded:
        return "plsda"
    return ""


def _statistical_term_kinds(text: str) -> list[str]:
    kinds: list[str] = []
    for match in _STAT_CANCELLATION_TERM_RE.finditer(text):
        kind = _statistical_term_kind(match.group("term"))
        if kind and kind not in kinds:
            kinds.append(kind)
    return kinds


def _mentioned_groups(text: str, groups: list[str]) -> list[str]:
    """Return actual metadata labels mentioned in text, in textual order."""
    positioned: list[tuple[int, str]] = []
    for group in groups:
        token = str(group).strip()
        if not token:
            continue
        if re.fullmatch(r"[A-Za-z0-9_.+-]+", token):
            pattern = r"(?<![A-Za-z0-9])" + re.escape(token) + r"(?![A-Za-z0-9])"
            found = list(re.finditer(pattern, text, re.I))
        else:
            found = list(re.finditer(re.escape(token), text, re.I))
        if found:
            positioned.append((found[0].start(), token))
    positioned.sort()
    mentioned: list[str] = []
    for _, token in positioned:
        if token not in mentioned:
            mentioned.append(token)
    return mentioned


def _statistical_cancellation_events(
    plan: dict, groups: list[str],
) -> tuple[dict[str, dict], bool, list[str] | None]:
    """Parse explicit per-model cancellations from host-held user provenance only."""
    trace = plan.get("method_trace") or {}
    records = [
        row for row in trace.get("input_provenance") or []
        if isinstance(row, dict) and row.get("kind") in {"user_input", "user_feedback"}
    ]
    cancellations: dict[str, dict] = {}
    only_plsda = False
    pair_scope: list[str] | None = None

    def cancel(model: str, reason: str, clause: str, source_text: str, kind: str) -> None:
        if model not in cancellations:
            cancellations[model] = {
                "kind": kind,
                "text": clause,
                "source_text": source_text,
                "reason": reason,
            }

    # Newest user directive wins. A record without any explicit statistical
    # directive is not an instruction to restore defaults, so older records are
    # still consulted; the first record that states one ends the search.
    for record in reversed(records):
        text = str(record.get("text") or "").strip()
        if not text:
            continue
        record_kind = str(record.get("kind") or "")
        directive_found = False
        for clause in _STAT_CLAUSE_SPLIT_RE.split(text):
            clause = clause.strip()
            if not clause:
                continue
            markers = list(_STAT_CANCELLATION_MARKER_RE.finditer(clause))
            for index, marker in enumerate(markers):
                if (marker.group(0) in {"取消", "跳过", "排除", "禁止"}
                        and re.search(r"(?:不要|无需|不得|不能|禁止|不应)\s*$", clause[:marker.start()])):
                    continue  # "不要取消 OPLS" preserves that analysis.
                segment_end = markers[index + 1].start() if index + 1 < len(markers) else len(clause)
                segment = clause[marker.end():segment_end]
                lead = _STAT_DIRECTIVE_LEAD_RE.match(segment)
                if lead and lead.end():
                    segment = segment[lead.end():]
                if not _STAT_CANCELLATION_TERM_RE.match(segment):
                    # A parameter or descriptor sits between the marker and the
                    # analysis name ("仅使用默认参数做PLS-DA"): not an exclusion.
                    continue
                kinds = set(_statistical_term_kinds(segment))
                if not kinds:
                    continue
                directive_found = True
                marker_text = marker.group(0).casefold()
                if marker_text in _ONLY_MARKERS:
                    present = {"plsda", "oplsda"} & kinds
                    if "plsda" in present and "oplsda" not in present:
                        only_plsda = True
                    if present == {"plsda"}:
                        cancel("oplsda", "only_plsda", clause, text, record_kind)
                    elif present == {"oplsda"}:
                        cancel("plsda", "only_oplsda", clause, text, record_kind)
                    elif not present and ("pca" in kinds or "unsupervised" in kinds):
                        # Only PCA / only unsupervised: both supervised models are out.
                        for model in ("plsda", "oplsda"):
                            cancel(model, "only_pca", clause, text, record_kind)
                else:
                    if "plsda" in kinds:
                        cancel("plsda", "no_plsda", clause, text, record_kind)
                    if "oplsda" in kinds:
                        cancel("oplsda", "no_oplsda", clause, text, record_kind)
                    if "supervised" in kinds or "statistics" in kinds:
                        reason = "no_supervised" if "supervised" in kinds else "no_statistics"
                        cancel("plsda", reason, clause, text, record_kind)
                        cancel("oplsda", reason, clause, text, record_kind)
            for match in _PAIR_SCOPE_RE.finditer(clause):
                mentioned = _mentioned_groups(match.group(1), groups)
                if len(mentioned) < 2:
                    continue
                pair_scope = [group for group in groups if group in mentioned]
                directive_found = True
        if directive_found:
            break
    return cancellations, only_plsda, pair_scope


def _nested_comparison_groups(value: Any) -> bool:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return False
    return isinstance(value, (list, tuple)) and any(
        isinstance(item, (list, tuple, dict)) for item in value
    )


def _comparison_group_issues(plan: dict, groups: list[str] | None = None) -> list[dict]:
    from src.tool_capabilities import select_comparison_groups

    issues = []
    for step in plan.get("steps") or []:
        if not isinstance(step, dict):
            continue
        parameters = step.get("tool_parameters") or {}
        if not isinstance(parameters, dict):
            continue
        for tool, values in parameters.items():
            if not isinstance(values, dict):
                continue
            entry = _find_any_supported(str(tool))
            names = (entry or {}).get("mcp_tools") or []
            public_name = next((name for name in names if name in {
                "statistics_supervised_pls_da", "statistics_supervised_opls_da"}), None)
            option_sets = [values]
            notes = []
            if public_name:
                nested = values.get("parameters", {})
                if not isinstance(nested, dict):
                    notes.append("现行监督工具 parameters 必须是对象。")
                else:
                    option_sets.append(nested)
                    if "model_type" in values or "model_type" in nested:
                        notes.append("现行监督工具由名称固定模型身份，不接受 model_type。")
                    if "comparison_groups" in values:
                        notes.append("现行 OPLS-DA 的 comparison_groups 必须放入 parameters 对象。")
                    if public_name == "statistics_supervised_pls_da" and "comparison_groups" in nested:
                        notes.append("全组 PLS-DA 不接受 comparison_groups；组对必须使用 OPLS-DA。")
                    if public_name == "statistics_supervised_opls_da" and groups:
                        try:
                            selected = select_comparison_groups(groups, nested.get("comparison_groups"))
                            if len(selected) != 2:
                                raise ValueError("OPLS-DA requires exactly two biological groups; specify comparison_groups")
                        except ValueError as exc:
                            notes.append(str(exc))
            if any(_nested_comparison_groups(options.get("comparison_groups")) for options in option_sets):
                notes.append("comparison_groups 必须是两个原始组名字符串，例如 [\"A\", \"B\"]；"
                             "不能把所有组对嵌套成二维列表。每个组对单独一步。")
            issues.extend({"step": step.get("step_number"), "tool": str(tool), "note": note}
                          for note in notes)
    return issues


def default_statistical_workflow_facts(plan: dict, data_profile: dict | None) -> dict:
    """Return the current task's statistical coverage policy as structured facts.

    This is the single source shared by planning context and validation. Only
    host-held ``user_input`` / ``user_feedback`` provenance can cancel a
    required model; references, drafts and model claims never can. Facts are
    execution requirements, not fitted model results.
    """
    from itertools import combinations
    from src.tool_capabilities import select_comparison_groups

    profile = data_profile or {}
    controls = _metadata_control_groups(profile)
    biological = select_comparison_groups(profile.get("biological_groups") or [])
    groups = sorted({str(group).strip() for group in biological if str(group).strip()} - controls)
    trace = plan.get("method_trace") or {}
    records = [
        row for row in trace.get("input_provenance") or []
        if isinstance(row, dict) and row.get("kind") in {"user_input", "user_feedback"}
    ]
    cancellations, only_plsda, pair_scope = _statistical_cancellation_events(plan, groups)

    all_pairs = [list(pair) for pair in combinations(groups, 2)]
    if pair_scope:
        all_pairs_for_policy = [
            pair for pair in all_pairs if set(pair).issubset(set(pair_scope))
        ]
    else:
        all_pairs_for_policy = list(all_pairs)
    pairwise_cancelled = "oplsda" in cancellations
    required_pairs = [] if pairwise_cancelled else all_pairs_for_policy
    requires_global_plsda = bool(
        "plsda" not in cancellations
        and (len(groups) > 2 or (len(groups) == 2 and only_plsda))
    )
    required_call_count = int(requires_global_plsda) + len(required_pairs)
    required_keys = {tuple(pair) for pair in required_pairs}
    excluded_pairs = [pair for pair in all_pairs if tuple(pair) not in required_keys]

    steps = plan.get("steps") or []
    deferred = (
        plan.get("execution_strategy") == "staged_autonomous_replanning"
        and not any(isinstance(step, dict) and step.get("stage") == "statistical_analysis"
                    for step in steps)
    )
    if not records:
        policy_basis = "legacy_no_user_provenance"
    elif len(groups) < 2:
        policy_basis = "insufficient_biological_groups"
    else:
        policy_basis = "user_provenance"

    return {
        "policy_applies": bool(records) and len(groups) >= 2,
        "policy_basis": policy_basis,
        "deferred": deferred,
        "biological_groups": groups,
        "excluded_control_groups": sorted(controls),
        "cancellations": {
            "plsda": cancellations.get("plsda"),
            "oplsda": cancellations.get("oplsda"),
        },
        "only_plsda_requested": only_plsda,
        "global_plsda_cancelled": "plsda" in cancellations,
        "pairwise_oplsda_cancelled": pairwise_cancelled,
        "requires_global_plsda": requires_global_plsda,
        "required_pairs": required_pairs,
        "excluded_pairs": excluded_pairs,
        "pair_scope": pair_scope,
        "required_call_count": required_call_count,
        "comparison_groups_hint": (
            "每个组对单独一步；comparison_groups 只能是两个原始组名字符串，"
            "例如 [\"A\", \"B\"]，不能把所有组对嵌套成二维列表。"
            "全组模型与全部组对使用同一上游矩阵，各自独立 output_filename。"
        ),
        "comparison_groups_issues": _comparison_group_issues(plan, groups),
    }


def _statistical_workflow_models(
    plan: dict, groups: list[str],
) -> list[dict[str, Any]]:
    from src.tool_capabilities import resolve_statistical_model, select_comparison_groups

    models: list[dict[str, Any]] = []
    for position, step in enumerate(plan.get("steps") or []):
        if not isinstance(step, dict):
            continue
        for tool in step.get("tools") or []:
            entry = _find_any_supported(str(tool))
            if not entry:
                continue
            names = entry.get("mcp_tools") or []
            public_name = next((name for name in names if name in {
                "statistics_supervised_pls_da", "statistics_supervised_opls_da"}), None)
            if public_name:
                outer = _parameter_values_for(step.get("tool_parameters") or {},
                                              entry["keyword"], entry, public_name) or {}
                params = outer.get("parameters", {}) if isinstance(outer, dict) else None
                if not isinstance(params, dict) or "model_type" in outer or "model_type" in params:
                    continue
                model = "plsda" if public_name == "statistics_supervised_pls_da" else "oplsda"
                try:
                    selected = select_comparison_groups(groups, params.get("comparison_groups")) if model == "oplsda" else groups
                except ValueError:
                    continue
                scope = frozenset(selected)
            elif "statistical_analysis_simca" in names:
                params = _parameter_values_for(step.get("tool_parameters") or {},
                                              entry["keyword"], entry, "statistical_analysis_simca") or {}
                try:
                    selected = select_comparison_groups(groups, params.get("comparison_groups"))
                except ValueError:
                    continue  # the parameter guard supplies the precise error
                model = resolve_statistical_model(params, group_count=len(set(selected)))
                scope = frozenset(selected)
            elif any(name in names for name in ("statistical_analysis_mixomics", "statistical_analysis_metax",
                                                "statistical_analysis_sklearn")):
                model, scope = "plsda", frozenset(groups)
            else:
                continue
            models.append({"position": position, "step": step, "model": model, "scope": scope})
    return models


def _default_statistical_workflow_errors(plan: dict, data_profile: dict | None) -> list[dict]:
    """Enforce shared statistical coverage facts, never model claims."""
    facts = default_statistical_workflow_facts(plan, data_profile)
    if not facts["policy_applies"] or facts["deferred"]:
        return []
    groups = facts["biological_groups"]
    models = _statistical_workflow_models(plan, groups)
    errors = []

    def fail(note):
        errors.append({"step": 0, "status": "error", "type": "default_statistical_workflow",
                       "tool": "statistical_analysis", "note": note})

    for issue in facts["comparison_groups_issues"]:
        step = issue.get("step")
        fail(f"默认规则：{issue['note']}" + (f"（步骤 {step}）" if step else ""))

    full = [row for row in models
            if row["model"] == "plsda" and row["scope"] == frozenset(groups)]
    if facts["requires_global_plsda"]:
        if len(full) != 1:
            if len(groups) > 2:
                fail("默认规则：有效生物组数>2，必须先且只做一次全组 PLS-DA，"
                     "再依次完成全部两两 OPLS-DA。")
            else:
                fail("用户明确只做 PLS-DA：必须且只做一次覆盖全部生物组的 PLS-DA。")
    elif (len(groups) == 2 and not facts["global_plsda_cancelled"]
          and any(row["model"] == "plsda" for row in models)):
        fail("默认规则：有效生物组数恰好2时只做 OPLS-DA，不默认增加 PLS-DA；明确用户要求除外。")

    global_row = full[0] if facts["requires_global_plsda"] and len(full) == 1 else None
    if global_row and global_row["step"].get("mode", "sequential") != "sequential":
        fail("默认全组 PLS-DA 必须使用 sequential 模式。")

    outputs = set()
    reference_input = global_row["step"].get("input_filename") if global_row else None
    for pair in facts["required_pairs"]:
        matches = [row for row in models
                   if row["model"] == "oplsda" and row["scope"] == frozenset(pair)]
        if len(matches) != 1:
            fail(f"默认规则：组对 {list(pair)} 必须恰有一次独立 OPLS-DA；"
                 "使用 comparison_groups 指定原组。")
            continue
        row = matches[0]
        step = row["step"]
        if reference_input is None:
            reference_input = step.get("input_filename")
        elif step.get("input_filename") != reference_input:
            fail(f"组对 {list(pair)} 必须与其他必需模型使用相同上游矩阵。")
        if step.get("mode", "sequential") != "sequential":
            fail(f"组对 {list(pair)} 必须按 sequential 顺序执行。")
        if global_row and (row["position"] <= global_row["position"]
                           or step.get("input_filename") != global_row["step"].get("input_filename")):
            fail(f"组对 {list(pair)} 必须排在全组 PLS-DA 之后，并使用相同上游矩阵，不能把模型结果当输入。")
        output = json.dumps(step.get("output_filename"), sort_keys=True)
        if (not step.get("output_filename") or output in outputs
                or (global_row and step.get("output_filename")
                    == global_row["step"].get("output_filename"))):
            fail(f"组对 {list(pair)} 必须有独立且唯一的 output_filename。")
        outputs.add(output)
    return errors


def _preprocessing_state_errors(step, data_profile=None, prior_outputs=()):
    from src.measurement_provenance import bound_preprocessing_state_facts
    from src.tool_capabilities import preprocessing_state_precondition_issues
    errors = []
    for tool in step.get("tools") or []:
        entry = _find_any_supported(str(tool))
        explicit_name = "preprocess_feature_matrix"
        if entry and explicit_name in (entry.get("mcp_tools") or []):
            from src.tool_capabilities import feature_matrix_preprocessing_issues

            values = _parameter_values_for(step.get("tool_parameters") or {}, entry["keyword"], entry, explicit_name) or {}
            facts = bound_preprocessing_state_facts(step, values, data_profile, prior_outputs=prior_outputs)
            errors.extend({**issue, "step": step.get("step_number"), "status": "error",
                           "type": "data_precondition", "tool": tool}
                          for issue in feature_matrix_preprocessing_issues(values, state_facts=facts))
            continue
        name = "feature_filtering_and_missing_value_imputation_knn"
        current_recipe = bool(entry and entry.get("module") == "02_pre_statistics")
        if not entry or (not current_recipe and name not in (entry.get("mcp_tools") or [])):
            continue
        if current_recipe:
            from src.tool_capabilities import pre_statistics_recipe_precondition_issues
            name = entry["mcp_tools"][0]
            guard = pre_statistics_recipe_precondition_issues
        else:
            guard = preprocessing_state_precondition_issues
        values = _parameter_values_for(step.get("tool_parameters") or {}, entry["keyword"], entry, name) or {}
        facts = bound_preprocessing_state_facts(step, values, data_profile, prior_outputs=prior_outputs)
        issues = (guard(values, state_facts=facts, tool_name=name) if current_recipe
                  else guard(values, state_facts=facts))
        errors.extend({**issue, "step": step.get("step_number"), "status": "error",
                       "type": "data_precondition", "tool": tool} for issue in issues)
    return errors


def _library_mass_parameter_errors(step: dict) -> list[dict]:
    """Enforce dependent precursor-mass settings on public library-search routes."""
    from src.tools.precursor_chemistry import validate_ppm_tolerance

    errors = []
    for tool in step.get("tools") or []:
        entry = _find_any_supported(str(tool))
        if not entry:
            continue
        for mcp in entry.get("mcp_tools") or []:
            values = _parameter_values_for(step.get("tool_parameters") or {}, str(tool), entry, mcp)
            if not isinstance(values, dict):
                continue
            # Public GNPS dispatch wraps library search under one MCP frontdoor;
            # its scientific matcher parameters live in the nested object.
            public_library_search = (
                mcp == "identification_gnps" and values.get("operation") == "library_search"
            )
            if not (mcp.startswith("library_match_") or public_library_search):
                continue
            scientific = values.get("parameters", values) if public_library_search else values
            if not isinstance(scientific, dict):
                continue
            if "precursor_mass_policy" not in scientific:
                # No parameter declaration uses the registered mass-policy default;
                # it is not a malformed parameter mapping.
                continue
            if scientific.get("precursor_mass_policy") != "theoretical":
                continue
            try:
                validate_ppm_tolerance(scientific.get("precursor_ppm_tolerance"))
            except (TypeError, ValueError) as error:
                errors.append({
                    "step": step.get("step_number"), "status": "error", "tool": tool,
                    "type": "library_mass_parameter_contract",
                    "note": "precursor_mass_policy=theoretical requires an explicit valid "
                            "precursor_ppm_tolerance. A must declare a supported scientific "
                            f"tolerance or revise the policy; no tolerance is invented: {error}",
                })
    return errors


def _auxiliary_input_errors(plan: dict) -> list[dict]:
    """Check explicit model/candidate inputs without choosing scientific parameters."""
    prior = {}
    errors = []
    for step in plan.get("steps") or []:
        for tool in step.get("tools") or []:
            entry = _find_any_supported(str(tool))
            if not entry:
                continue
            values = _parameter_values_for(step.get("tool_parameters") or {}, str(tool), entry,
                                           (entry.get("mcp_tools") or [str(tool)])[0]) or {}
            if not isinstance(values, dict):
                continue
            nested = values.get("parameters") or {}
            scientific = {**values, **nested} if isinstance(nested, dict) else values
            key = entry["keyword"]
            needed = []
            if key == "statistics_differential_selection" and scientific.get("selection_rule") == "statistics_and_vip":
                needed.append(("vip_input_dir", "VIP", "supervised"))
            if scientific.get("annotation_candidates_dir"):
                needed.append(("annotation_candidates_dir", "annotation", "identification"))
            for parameter, label, source_kind in needed:
                reference = scientific.get(parameter)
                note = None
                if not isinstance(reference, str) or not reference.strip():
                    note = f"{label} requires an explicit {parameter} referring to its real upstream output"
                elif reference.startswith("artifact://"):
                    producers = prior.get(reference.removeprefix("artifact://"), [])
                    if len(producers) != 1 or len(producers[0].get("tools") or []) != 1:
                        note = f"{label} input must reference one unambiguous preceding producer: {reference}"
                    else:
                        producer = producers[0]
                        source_entry = _find_any_supported(str(producer["tools"][0])) or {}
                        if source_kind == "supervised" and source_entry.get("submodule") != "supervised":
                            note = f"VIP input must come from a supervised model: {reference}"
                        elif source_kind == "identification" and not str(source_entry.get("module") or "").startswith("04"):
                            note = f"annotation input must come from identification: {reference}"
                        elif source_kind == "supervised":
                            model_values = _parameter_values_for(producer.get("tool_parameters") or {}, producer["tools"][0],
                                source_entry, (source_entry.get("mcp_tools") or [producer["tools"][0]])[0]) or {}
                            model_science = model_values.get("parameters") or model_values
                            if not isinstance(model_science, dict):
                                continue  # malformed parameter object is reported by its own contract
                            if model_science.get("contrast_id") != scientific.get("contrast_id"):
                                note = "VIP model and differential selection require the same explicit contrast_id"
                elif not Path(reference).is_dir():
                    note = f"{label} input directory does not exist: {reference}"
                if note:
                    errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                                   "type": "auxiliary_input_contract", "note": note})
        aliases = {output.removeprefix("artifact://") for output in _as_output_names(step.get("output_filename"))}
        if step.get("step_number") is not None:
            aliases.add(f"__step_{step['step_number']}_tool_1")
        for output in aliases:
            prior.setdefault(output, []).append(step)
    return errors


def _differential_selection_errors(plan: dict) -> list[dict]:
    """Reject values the real differential-selection producer would reject.

    ``statistics_differential_selection`` is a frontdoor tool with a flat
    signature, so the generic ``parameters`` contract check never sees it and
    ``fc_definition="log2"`` passed both planning boundaries before failing at
    execution. Its value domains (FC_DEFINITIONS/FDR_METHODS/TEST_METHODS/
    SELECTION_RULES) and the use_fdr<->fdr_method switch rule have exactly one
    authority: the producer's pure ``_validate_request``, which is called as-is
    on every request whose required fields are present. Enums are never copied
    here and no scientific value is defaulted or rewritten into the plan.

    The pure validator declares selection_rule/vip_threshold/vip_strict as
    required, but the real entry point ``select_differential_features`` gives
    them defaults, so omitting them is legal. Those defaults are read from the
    real entry's ``inspect.signature`` (never hardcoded, never written back) to
    complete the temporary call; a value declared in the plan always wins.

    The required-field gate mirrors the existing producer-contract check: it
    returns before calling the validator when a field without a real default is
    absent, and reports it with that check's exact wording so the plan sees one
    message, not two. This check therefore never raises TypeError.

    Catch only ``ValueError``: a ``TypeError`` would mean this wiring is wrong
    and must stay visible instead of masquerading as a plan error.
    """
    import inspect

    from src.tools.statistics.differential import feature_selection

    entry = next((item for item in _entries()
                  if item.get("keyword") == "statistics_differential_selection"
                  and item.get("support_status") == "supported"), None)
    if entry is None:
        return []
    producer = feature_selection.select_differential_features
    request = feature_selection._validate_request
    signature = inspect.signature(request).parameters
    defaults = inspect.signature(producer).parameters
    # 真实入口未绑定输入不属于科学请求；其余字段以真实入口为准。
    bound = {entry["primary_input"]["parameter"], "output_dir",
             *(item["parameter"] for item in entry.get("additional_inputs") or [])}
    required = [name for name in signature if name not in bound and not (
        name in defaults and defaults[name].default is not inspect.Parameter.empty)]
    fallbacks = {name: defaults[name].default for name in signature
                 if name not in bound and name in defaults
                 and defaults[name].default is not inspect.Parameter.empty}

    errors: list[dict] = []
    for step in plan.get("steps") or []:
        if not isinstance(step, dict):
            continue
        for tool in step.get("tools") or []:
            found = _find_any_supported(str(tool))
            if not found or found.get("keyword") != entry["keyword"]:
                continue
            values = _parameter_values_for(step.get("tool_parameters") or {}, str(tool), found,
                                           entry["mcp_tools"][0])
            if values is None:
                values = {}
            if not isinstance(values, dict):
                continue  # 通用检查已报告“parameters 必须是对象”
            absent = [name for name in required if name not in values]
            if absent:
                # 与现有 required 检查同一措辞，避免同一缺失被报两次。
                errors.append({
                    "step": step.get("step_number"), "status": "error", "tool": tool,
                    "type": "dispatch_contract",
                    "note": f"explicit scientific parameters required: {absent}",
                })
                continue
            arguments = {name: values.get(name, fallbacks.get(name)) for name in signature}
            try:
                request(**arguments)
            except ValueError as exc:
                errors.append({
                    "step": step.get("step_number"), "status": "error", "tool": tool,
                    "type": "dispatch_contract", "note": str(exc),
                })
    return errors


def _scientific_operation_errors(plan: dict) -> list[dict]:
    """Reject concrete execution claims absent from the actual plan's operations.

    This checks claimed operations, never requires adopting a paper's recipe.
    Explicit non-adoption/limitations remain valid scientific decisions.
    """
    registry = _runtime_registry()
    bound = []
    for step in plan.get("steps") or []:
        for tool in step.get("tools") or []:
            entry = _find_any_supported(str(tool))
            for name in (entry or {}).get("mcp_tools") or []:
                params = _entry_parameters(step, entry)
                if name in {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}:
                    params = params.get("parameters") or {}
                bound.append((step, tool, name, {
                    **((registry.get(name) or {}).get("defaults") or {}), **params}))
    knn = [p for _, _, n, p in bound if n == "feature_filtering_and_missing_value_imputation_knn"]
    matrix = [p for _, _, n, p in bound if n == "preprocess_feature_matrix"]
    from src.tools.pre_statistics._pipeline import STEP_METHODS
    from src.tools.pre_statistics.qc_pipeline import RECIPE as QC_RECIPE
    from src.tools.pre_statistics.batch_pipeline import RECIPE as BATCH_RECIPE
    from src.tools.pre_statistics.general_pipeline import RECIPE as GENERAL_RECIPE

    recipes = {"pre_statistics_qc_pipeline": QC_RECIPE,
               "pre_statistics_batch_pipeline": BATCH_RECIPE,
               "pre_statistics_general_pipeline": GENERAL_RECIPE}
    fixed_methods = [STEP_METHODS[recipes[n]] for _, _, n, p in bound
                     if n in recipes and p.get("recipe") == recipes[n]]
    operations = {
        "constant_background_subtraction": any(p.get("background_subtract") not in (None, 0) for p in knn),
        "qc_zero_ratio_filter": any(p.get("preprocessing_mode") == "fixed_background_qc" for p in knn),
        "total_area_normalization": (any(p.get("normalization_method") == "total_area" for p in matrix)
                                     or any(m.get(2) == "total_area" for m in fixed_methods)),
        "qc_response_correction": (any(n == "batch_effect_correction_metnormalizer" for _, _, n, _ in bound)
                                   or any(m.get(3) == "qc_rlsc_lowess_v1" for m in fixed_methods)),
    }
    patterns = {
        "constant_background_subtraction": r"(?:执行|进行|首先|模拟|对应|完成|采用|使用|应用|implement|perform|apply).{0,90}(?:固定背景|(?:背景|空白)(?:值)?\s*(?:扣除|减|subtract|[（(]\s*-\s*\d)|减去(?:背景|\s*\d+(?:\.\d+)?\s*(?:的)?背景)|background subtract|MS\s*\[.{0,30}\]\s*-)",
        "qc_zero_ratio_filter": r"(?:执行|进行|模拟|对应|完成|采用|使用|过滤|filter|apply).{0,90}(?:QC.{0,25}(?:零比例|零值比例|==\s*0)|rowMeans\s*\(\s*QC|QC.zero.ratio)",
        "total_area_normalization": r"(?:执行|进行|完成|采用|使用|apply|perform).{0,60}(?:总峰?面积归一化|total.area.normalization|TIC归一化)",
        "qc_response_correction": r"(?:执行|进行|完成|采用|使用|perform|apply).{0,65}(?:QC响应校正|QC漂移校正|基于QC的漂移校正|MetNormalizer|metNor\s*\()",
    }
    errors = []
    for step, tool, name, params in bound:
        value = params.get("background_subtract")
        if (name == "feature_filtering_and_missing_value_imputation_knn"
                and isinstance(value, (int, float)) and not isinstance(value, bool) and value < 0):
            errors.append({"step": step.get("step_number"), "tool": tool, "status": "error",
                "type": "scientific_operation_contract", "parameter": "background_subtract",
                "note": f"background_subtract={value!r}为负常数；该参数执行x-c，负值会变成加法。"
                        "背景扣除要求显式非负常数。由A依据来源选择实际要扣除的c或明确不同方法，程序不自动改符号。"})
    # Only a single selected producer with a known role-removal contract is proof.
    blank_removed_outputs: dict[str, set[bool]] = {}
    for source, _tool, name, params in bound:
        if len(source.get("tools") or []) != 1:
            continue
        removed = (name == "feature_filtering_and_missing_value_imputation_knn"
                   and params.get("preprocessing_mode") == "fixed_background_qc")
        aliases = _as_output_names(source.get("output_filename"))
        if source.get("step_number") is not None:
            aliases.append(f"__step_{source['step_number']}_tool_1")
        for alias in aliases:
            key = alias.removeprefix("artifact://").rstrip("/\\")
            blank_removed_outputs.setdefault(key, set()).add(removed)
    for step in plan.get("steps") or []:
        for evidence in step.get("parameter_evidence") or []:
            if not isinstance(evidence, dict) or evidence.get("source_kind") != "tool_default":
                continue
            parameter = evidence.get("parameter")
            if parameter not in {"preprocessing_mode", "background_subtract"}:
                continue
            entry = _find_any_supported(str(evidence.get("tool") or ""))
            names = (entry or {}).get("mcp_tools") or []
            if len(names) != 1:
                continue
            defaults = (registry.get(names[0]) or {}).get("defaults") or {}
            if parameter in defaults and evidence.get("value") != defaults[parameter]:
                errors.append({"step": step.get("step_number"), "status": "error",
                    "type": "scientific_operation_contract", "parameter": parameter,
                    "note": f"parameter_evidence把{parameter}={evidence.get('value')!r}称为tool_default，"
                            f"但注册默认是{defaults[parameter]!r}。请保留实际科学选择并如实说明来源，"
                            "或按证据修改参数；background_subtract=0只减0，不会自动计算背景。"})
        text = str(step.get("description") or "")
        # Clauses explicitly stating source-only facts or non-adoption are not execution claims.
        clauses = []
        for clause in re.split(r"[。；;\n]", text):
            # A source-only statement followed by an explicit alternative is not
            # a promise to execute the cited method. Inspect the actual decision.
            if re.match(r"\s*(?:由于|虽然)?(?:文献|论文|原文).{0,16}(?:使用|采用|步骤|方法|代码)", clause):
                parts = re.split(r"但是|但|因此|所以|这里|本步|我们", clause, maxsplit=1)
                clause = parts[-1] if len(parts) > 1 else ""
            if not re.search(r"不执行|未执行|不进行|未进行|不采用|未采用|不能|不支持|未实现|无法|不等于|不等同|仅作参考|仅为文献|文献事实|does not|not implement|not applied|not adopted", clause, re.I):
                clauses.append(clause)
        for owner, tool, name, params in bound:
            if (owner is not step or name != "feature_filtering_and_missing_value_imputation_knn"
                    or params.get("preprocessing_mode") == "fixed_background_qc"):
                continue
            references = {value.removeprefix("artifact://").rstrip("/\\")
                          for value in _as_output_names(step.get("input_filename"))}
            claimed = any(re.search(
                r"(?:执行|进行|采用|使用|应用|perform|apply|use).{0,45}(?:空白.{0,30}(?:比值|强度比)|blank.{0,20}ratio)|"
                r"(?:空白过滤|blank\s+filter).{0,25}(?:使用|采用|use)", clause, re.I)
                for clause in clauses)
            if (claimed and references and all(blank_removed_outputs.get(value) == {True}
                                               for value in references)):
                errors.append({"step": step.get("step_number"), "tool": tool, "status": "error",
                    "type": "scientific_operation_contract", "parameter": "background_ratio_filter",
                    "note": "本步声称执行空白比值过滤，但声明的唯一输入来自 fixed_background_qc，"
                            "其成功输出已排除 blank 列。原始 metadata 中仍有空白记录不代表当前矩阵含空白。"
                            "由 A 核对来源并明确选择可满足该操作的输入或不采用该操作；"
                            "程序不自动改参数、不补回原表或更换输入。"})
        for operation, pattern in patterns.items():
            if not operations[operation] and any(re.search(pattern, c, re.I) for c in clauses):
                qc_definition = (
                    "标准模式qc_detection_min按有限且符合状态口径的QC单元计数；legacy_finite把有限0也计入，"
                    "与QC强度零值比例不等价。样本数或阈值离散步长不能证明两种定义等价。"
                    "可以保留该替代，但需明确不执行原零比例规则并说明口径差异。"
                    if operation == "qc_zero_ratio_filter" else "")
                errors.append({"step": step.get("step_number"), "status": "error",
                    "type": "scientific_operation_contract", "parameter": operation,
                    "note": f"步骤description承诺 {operation}，但实际steps及有效参数未执行该操作。"
                            "文字不能补出工具调用。请按证据选择支持的工具/参数，或明确说明未采用及替代限制；"
                            "不要求照搬论文，不得把KNN/TIC/RSD过滤称为固定背景或QC响应校正。" + qc_definition})
    for step, tool, name, params in bound:
        if name not in {"statistical_analysis_simca", "statistics_supervised_pls_da",
                        "statistics_supervised_opls_da"}:
            continue
        claims = [str(step.get("description") or "")]
        for evidence in step.get("parameter_evidence") or []:
            if (isinstance(evidence, dict) and evidence.get("parameter") in {"vip_threshold", "vip_strict"}
                    and (not evidence.get("tool")
                         or _tool_identity(evidence["tool"]) == _tool_identity(tool)
                         or (name in {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}
                             and evidence.get("tool") == name))):
                rationale = str(evidence.get("rationale") or "")
                # An explicit difference explanation may quote the original
                # operator while selecting another one. Do not force adoption.
                if not re.search(r"但是|但|偏离|不同|替代|改为|however|instead|deviat", rationale, re.I):
                    claims.append(rationale)
                    # Source citations may carry the operator while the reason
                    # explicitly adopts that cited rule. A citation alone is
                    # not an execution claim, and explained deviations remain allowed.
                    if (evidence.get("source_kind") in {"literature", "skill", "user_provided"}
                            or re.search(r"沿用|采用(?:参考|原文|文献)|与(?:参考|原文|文献).{0,12}一致|adopt|follow", rationale, re.I)):
                        claims.append(str(evidence.get("source") or ""))
        matches = re.findall(r"VIP\s*(>=|>|≥)\s*(\d+(?:\.\d+)?)", "\n".join(claims), re.I)
        if any(params.get("vip_threshold") != float(value)
               or bool(params.get("vip_strict", False)) != (operator == ">")
               for operator, value in matches):
            errors.append({"step": step.get("step_number"), "tool": tool, "status": "error",
                "type": "scientific_operation_contract", "parameter": "vip_strict",
                "note": (f"当前有效参数 vip_threshold={params.get('vip_threshold')!r}，"
                         f"vip_strict={params.get('vip_strict', False)!r}；"
                         "description/parameter_evidence的文字承诺为 "
                         + ", ".join(f"VIP{operator}{value}" for operator, value in matches)
                         + "，与实际工具参数不一致。严格 > 对应注册布尔参数 vip_strict=true，"
                         ">= 对应 vip_strict=false；阈值使用vip_threshold。由A明确选择："
                         "采用原承诺则在tool_parameters显式写对应参数；选择不同规则则同步说明偏差及科学理由，"
                         "不要只重复VIP数值而遗漏运算符。")})
    return errors


def _dispatch_plan_errors(plan: dict) -> list[dict]:
    from src.type_planner import effective_entry
    from src.tool_catalog import producer_parameter_contracts
    from plan.type_repair import step_params
    from plan.param_domains import check_param

    errors = []
    for step in plan.get("steps", []):
        for tool in step.get("tools") or []:
            entry = _find_any_supported(str(tool))
            if not entry:
                continue
            values = step_params(step, entry)
            registry = _runtime_registry()
            if not any("parameters" in registry.get(name, {}).get("params", {})
                       for name in entry.get("mcp_tools") or []):
                continue
            try:
                selected = effective_entry(entry, values)
                nested = values.get("parameters", {})
                if nested is None:
                    nested = {}
                if not isinstance(nested, dict):
                    raise ValueError("producer parameters must be an object")
                contracts = [contract for contract in producer_parameter_contracts(entry)
                             if all(values.get(key) == value
                                    for key, value in contract["when"].items())]
                if len(contracts) != 1:
                    raise ValueError("one explicit producer parameter contract is required")
                contract = contracts[0]
                unknown = sorted(set(nested) - set(contract["parameters"]))
                if unknown and not contract["accepts_extra_parameters"]:
                    raise ValueError(f"unaccepted nested producer parameters: {unknown}; "
                                     f"allowed={list(contract['parameters'])}")
                required = [key for key, spec in contract["parameters"].items()
                            if spec["required"] and key not in nested]
                if required:
                    raise ValueError(f"required nested producer parameters: {required}")
                invalid_arrays = []
                for name, value in nested.items():
                    domain_error = check_param(entry['keyword'], name, value)
                    if domain_error:
                        raise ValueError(domain_error)
                    annotation = str(contract["parameters"].get(name, {}).get("annotation", ""))
                    if annotation in {"tuple", "<class 'tuple'>"} and not isinstance(value, (list, tuple)):
                        invalid_arrays.append(name)
                if invalid_arrays:
                    raise ValueError(f"producer tuple parameters must be arrays: {invalid_arrays}")
                if (entry["keyword"] == "ms_preprocessing_xcms"
                        and nested.get("grouping_scope") == "metadata_groups"
                        and not nested.get("metadata_csv")):
                    raise ValueError("grouping_scope='metadata_groups' requires parameters.metadata_csv")
                missing = [name for name in selected.get("parameters_required", []) if name not in nested]
                if missing:
                    raise ValueError(f"explicit scientific parameters required: {missing}")
                controlled = {selected["primary_input"]["parameter"], "output_dir"}
                controlled.update(item["parameter"] for item in selected.get("additional_inputs", []))
                if controlled.intersection(nested):
                    raise ValueError("producer parameters cannot override executor-bound inputs")
                for name in selected.get("resource_parameters", []):
                    path = nested.get(name)
                    if path and name.endswith(("_csv", "_tsv", "_path", "_dir")) and not Path(path).exists():
                        raise ValueError(f"explicit producer resource does not exist: {name}={path}")
            except (TypeError, ValueError, ImportError, AttributeError) as exc:
                errors.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                               "type": "dispatch_contract", "note": str(exc)})
    errors.extend(_differential_selection_errors(plan))
    errors.extend(_auxiliary_input_errors(plan))
    return errors


def validate_plan(plan: dict, data_profile: dict[str, Any] | None = None,
                  *, preserve_step_numbers: bool = False) -> list[dict]:
    module_rules_active = _module_rules_enabled(plan)
    plan = (compile_semantic_plan(plan, preserve_step_numbers=True) if preserve_step_numbers
            else compile_semantic_plan(plan))
    report = (decision_errors(plan) + _metadata_role_errors(plan, data_profile)
              + _default_statistical_workflow_errors(plan, data_profile))
    if module_rules_active:
        report.extend(_module_selection_errors(plan))
    report.extend(_explicit_statistical_request_errors(plan))
    report.extend(_scientific_operation_errors(plan))
    report.extend(_dispatch_plan_errors(plan))
    report.extend(_network_input_claim_errors(plan))
    from src.tool_capabilities import feature_matrix_chain_issues
    report.extend(feature_matrix_chain_issues(plan.get("steps"), data_profile))
    catalog = _catalog()
    current_artifacts = _profile_artifacts(data_profile)
    declared_outputs: dict[str, set[str]] = {}
    declared_producers: dict[str, tuple[int, str]] = {}
    declared_output_fields: dict[str, set[str]] = {}
    groups = list((data_profile or {}).get("biological_groups") or [])
    for step in plan.get("steps", []):
        stage = step.get("stage", "")
        report.extend(_preprocessing_state_errors(step, data_profile, declared_outputs))
        report.extend(_presence_count_claim_errors(step, data_profile))
        if stage == "statistical_analysis":
            report.extend(_statistical_sample_capacity_errors(step, data_profile))
            report.extend(_statistical_parameter_errors(step, data_profile, declared_outputs))
        if stage == "matrix_normalization":
            from src.tool_capabilities import matrix_normalization_capability_issues

            for tool in step.get("tools") or []:
                entry = _find_any_supported(tool)
                if entry and "normalize_quantitative_matrix" in entry.get("mcp_tools", []):
                    values = _parameter_values_for(step.get("tool_parameters") or {},
                                                  entry["keyword"], entry, "normalize_quantitative_matrix")
                    report.extend({**issue, "step": step.get("step_number"), "status": "error",
                                   "type": "parameter_branch_contract", "tool": tool}
                                  for issue in matrix_normalization_capability_issues(values))
        if stage == "library_matching":
            report.extend(_library_mass_parameter_errors(step))
        if not step.get("tools"):
            report.append({"step": step.get("step_number"), "status": "error", "tool": "",
                           "note": "Tool selection unresolved; A must compare feasible candidates"})
        if stage == "statistical_analysis" and groups:
            for tool, parameters in (step.get("tool_parameters") or {}).items():
                scientific = parameters.get("parameters", {}) if isinstance(parameters, dict) else {}
                if not isinstance(scientific, dict):
                    scientific = {}
                mapping = (parameters.get("group_mapping") or scientific.get("group_mapping")) \
                    if isinstance(parameters, dict) else None
                if mapping is None:
                    continue
                error = _group_mapping_error(plan, step, tool, mapping, groups, data_profile)
                if error:
                    report.append(error)
        if stage not in catalog.get("stages", {}):
            report.append({
                "step": step.get("step_number"), "status": "fallback", "original": stage,
                "tool": stage, "note": "未匹配到 MOA 阶段",
            })
        mode = step.get("mode", "sequential")
        if mode not in {"sequential", "comparison"}:
            report.append({
                "step": step.get("step_number"), "status": "fallback", "original": mode,
                "tool": mode, "note": "非法执行模式",
            })
        entries = []
        for tool in step.get("tools", []) or []:
            item = validate_tool(tool, stage)
            item.update(step=step.get("step_number"), description=step.get("description", ""))
            report.append(item)
            entry = _find(stage, tool)
            if entry and entry.get("support_status") == "supported":
                entries.append(entry)
        if not entries:
            continue

        mode = step.get("mode", "sequential")
        input_names = _as_output_names(step.get("input_filename"))
        referenced_inputs = {
            artifact_type
            for name in input_names
            for artifact_type in declared_outputs.get(name, set())
        }
        step_input = referenced_inputs if declared_outputs else (referenced_inputs or set(current_artifacts))
        outputs: list[str] = []
        output_fields: set[str] = set()
        for entry in entries:
            try:
                from src.type_planner import effective_entry
                entry = effective_entry(entry, _entry_parameters(step, entry))
            except ValueError:
                continue
            resource_error = _external_reference_resource_error(
                step, entry["keyword"], _entry_parameters(step, entry), data_profile)
            if resource_error:
                report.append(resource_error)
            if "feature_filtering_and_missing_value_imputation_knn" in (entry.get("mcp_tools") or []):
                from src.tools.step6_missing_value_imputation import inactive_preprocessing_parameters

                inactive = inactive_preprocessing_parameters(_entry_parameters(step, entry))
                if inactive:
                    report.append({
                        "step": step.get("step_number"), "status": "error", "type": "parameter_branch_contract",
                        "tool": entry["keyword"], "original": inactive,
                        "note": "Standard preprocessing does not consume these nondefault parameters: "
                                + ", ".join(inactive) + ". Choose explicit fixed_background_qc only if "
                                "supported by current blank/QC facts; otherwise revise the parameters."
                    })
            if ("data_preprocessing_mzmine" in (entry.get("mcp_tools") or [])
                    or entry.get("legacy_tool") == "data_preprocessing_mzmine"):
                from src.tool_capabilities import inactive_legacy_parameters

                values = _entry_parameters(step, entry)
                values = values.get("parameters", values)
                inactive = inactive_legacy_parameters(str(values.get("workflow", "legacy")), values)
                if inactive:
                    report.append({
                        "step": step.get("step_number"), "status": "error", "type": "parameter_branch_contract",
                        "tool": entry["keyword"], "original": inactive,
                        "note": "MZmine official does not consume these legacy-only nondefault parameters: "
                                + ", ".join(inactive) + ". A must revise the method/parameters explicitly. "
                                "Official uses min_absolute_height/min_feature_height, scan-to-scan mass tolerance, "
                                "resolver peak duration/search range, and group_mz_tol/group_rt_tol. "
                                "Do not silently map unrelated height or RT settings."
                    })
            if "convert_raw_to_mzml_msconvert" in (entry.get("mcp_tools") or []):
                values = _parameter_values_for(step.get("tool_parameters") or {},
                    entry["keyword"], entry, "convert_raw_to_mzml_msconvert") or {}
                level = str(values.get("ms_level") or "1-").strip()
                consumers = [other for other in plan.get("steps", [])
                             if set(_as_output_names(other.get("input_filename")))
                             & set(_as_output_names(step.get("output_filename")))]
                needs_ms1 = any(other.get("stage") == "feature_detection" for other in consumers)
                needs_ms2 = any(other.get("stage") in {"network_analysis", "library_matching"}
                                for other in plan.get("steps", []))
                if (needs_ms1 and level in {"2", "2-"}) or (needs_ms2 and level == "1"):
                    report.append({"step": step.get("step_number"), "status": "error",
                        "type": "input_contract", "tool": entry["keyword"], "original": level,
                        "note": "ms_level filters retained scans: downstream LC-MS peak extraction requires MS1 and network/library analysis requires MS2. Preserve both with '1-' or '1-2'; this is distinct from peak_picking_ms_level."})
            endpoints = type_repair.endpoints(entry, _entry_parameters(step, entry))
            output_fields.update(entry.get("primary_output", {}).get("required_fields", []))
            if input_names and len(endpoints) > len(input_names):
                report.append({
                    "step": step.get("step_number"),
                    "status": "error",
                    "type": "input_contract",
                    "original": input_names,
                    "tool": entry["keyword"],
                    "note": (
                        f"输入数量不足：工具 {entry['keyword']} 需要 "
                        f"{len(endpoints)} 个输入，计划只声明 {len(input_names)} 个"
                    ),
                })
            for endpoint_index, endpoint in enumerate(endpoints):
                input_name = input_names[endpoint_index] if endpoint_index < len(input_names) else ""
                if endpoint_index >= len(input_names):
                    if endpoint_index == 0 and not input_names and step_input:
                        actual_types = step_input
                    else:
                        continue
                else:
                    input_name = input_names[endpoint_index]
                    actual_types = declared_outputs.get(input_name, set()) or (
                        step_input if endpoint_index == 0 and not declared_outputs else set()
                    )
                expected = endpoint["artifact_type"]
                required_fields = set(endpoint.get("required_fields") or [])
                if input_name in declared_output_fields and required_fields:
                    missing_fields = sorted(required_fields - declared_output_fields[input_name])
                    if missing_fields:
                        report.append({
                            "step": step.get("step_number"), "status": "error",
                            "type": "input_contract", "original": input_name,
                            "tool": entry["keyword"],
                            "note": (f"输入 {input_name} 的上游目录未承诺必需字段 {missing_fields}；"
                                     f"{endpoint.get('contract_note', '')}"),
                        })
                if (entry.get("backend_tool", entry["keyword"]) in {"Reactome", "BioCyc"} and input_name
                        and Path(input_name).is_file()):
                    from src.table_contracts import column_key, read_table

                    keys = {column_key(c) for c in read_table(input_name, nrows=0)}
                    required_ids = ({"chebi", "chebi_id", "chebi_compound_id", "chebiid"}
                                    if entry.get("backend_tool", entry["keyword"]) == "Reactome" else
                                    {"biocyc_id", "biocyc_compound_id", "metacyc_id", "meta_compound_id", "biocyc"})
                    if not keys & required_ids:
                        report.append({"step": step.get("step_number"), "status": "error",
                                       "type": "input_contract", "original": input_name, "tool": entry["keyword"],
                                       "note": f"需要真实目标数据库 ID: {sorted(required_ids)}"})
                if declared_outputs and not actual_types and input_name and not Path(input_name).expanduser().exists():
                    report.append({
                        "step": step.get("step_number"), "status": "error",
                        "type": "input_contract", "original": input_name,
                        "tool": entry["keyword"],
                        "note": f"输入 {input_name} 未声明为任何上游产物，且路径不存在",
                    })
                if (
                    expected == "mgf_file"
                    and endpoint_index < len(input_names)
                    and (input_name not in declared_outputs or Path(input_name).expanduser().exists())
                ):
                    error = _external_mgf_input_error(input_name)
                    if error:
                        report.append({"step": step.get("step_number"), "status": "error",
                                       "type": "input_contract", "original": input_name,
                                       "tool": entry["keyword"],
                                       "note": f"参数 {endpoint['parameter']}: {error}"})
                if actual_types and not any(
                    _artifact_compatible(actual, expected) for actual in actual_types
                ):
                    report.append({
                        "step": step.get("step_number"),
                        "status": "error",
                        "type": "input_contract",
                        "original": sorted(actual_types),
                        "tool": entry["keyword"],
                        "note": (
                            f"输入 {input_name} artifact {sorted(actual_types)} "
                            f"与参数 {endpoint['parameter']} 要求 {expected} 不兼容。"
                            f"{endpoint.get('contract_note', '')}"
                            f"{_producer_hint(declared_producers.get(input_name))}"
                            f"{_peak_branch_hint(actual_types, expected)}"
                            f"{_producer_candidates(expected)}"
                        ),
                    })
            parameters = _entry_parameters(step, entry)
            outputs.extend(output_artifacts(entry, parameters, input_artifacts=step_input))
            if mode == "sequential":
                current_artifacts = set(outputs)
        if mode == "comparison":
            selected = step.get("selected_output_tool")
            if selected:
                selected_entry = _find(stage, selected)
                current_artifacts = {
                    *output_artifacts(selected_entry, (step.get("tool_parameters") or {}).get(selected, {}),
                                      input_artifacts=step_input)
                } if selected_entry else set(outputs)
            else:
                current_artifacts = set(outputs)
        output_names = _as_output_names(step.get("output_filename"))
        for name in output_names:
            declared_outputs[name] = set(current_artifacts)
            declared_output_fields[name] = set(output_fields)
            declared_producers[name] = (
                int(step.get("step_number") or 0),
                ", ".join(str(tool) for tool in step.get("tools") or []),
            )
    return report


def validate_mcp_plan(plan: dict, data_profile: dict[str, Any] | None = None) -> list[dict]:
    """Fail-closed validation for plans whose tools are actual MCP names."""
    registry = validate_catalog_runtime()
    report = (decision_errors(plan, registry) + _metadata_role_errors(plan, data_profile)
              + _default_statistical_workflow_errors(plan, data_profile))
    report.extend(_explicit_statistical_request_errors(plan))
    report.extend(_scientific_operation_errors(plan))
    report.extend(_dispatch_plan_errors(plan))
    report.extend(_network_input_claim_errors(plan))
    from src.tool_capabilities import feature_matrix_chain_issues
    report.extend(feature_matrix_chain_issues(plan.get("steps"), data_profile))
    groups = list((data_profile or {}).get("biological_groups") or [])
    prior_outputs = set()
    for step in plan.get("steps", []):
        stage = step.get("stage", "")
        report.extend(_preprocessing_state_errors(step, data_profile, prior_outputs))
        report.extend(_presence_count_claim_errors(step, data_profile))
        if stage == "statistical_analysis":
            report.extend(_statistical_parameter_errors(step, data_profile, prior_outputs))
            if groups:
                for tool, parameters in (step.get("tool_parameters") or {}).items():
                    scientific = parameters.get("parameters", {}) if isinstance(parameters, dict) else {}
                    if not isinstance(scientific, dict):
                        scientific = {}
                    mapping = (parameters.get("group_mapping") or scientific.get("group_mapping")) \
                        if isinstance(parameters, dict) else None
                    if mapping is None:
                        continue
                    error = _group_mapping_error(plan, step, tool, mapping, groups, data_profile)
                    if error:
                        report.append(error)
        output = step.get("output_filename")
        prior_outputs.update([output] if isinstance(output, str) else output or [])
        if stage not in _catalog().get("stages", {}):
            report.append({"step": step.get("step_number"), "status": "error", "tool": stage,
                           "note": "未匹配到 MOA 阶段"})
            continue
        tools = step.get("tools") or []
        if not tools:
            report.append({"step": step.get("step_number"), "status": "error", "tool": "",
                           "note": "步骤没有工具"})
            continue
        mode = step.get("mode", "sequential")
        if mode not in {"sequential", "comparison"}:
            report.append({"step": step.get("step_number"), "status": "error", "tool": str(mode),
                           "note": "非法执行模式"})
        if mode == "comparison" and len(tools) < 2:
            report.append({"step": step.get("step_number"), "status": "error", "tool": ", ".join(tools),
                           "note": "comparison 至少需要两个 MCP 工具"})
        entries = []
        allowed_tools = sorted(
            name
            for item in _entries()
            if item.get("stage") == stage and item.get("support_status") == "supported"
            for name in item.get("mcp_tools", [])
        )
        for tool in tools:
            entry = _mcp_entry(stage, tool)
            if not entry:
                report.append({"step": step.get("step_number"), "status": "error", "tool": tool,
                               "note": f"工具不是当前运行时已注册的 MCP 工具；合法工具: "
                                       f"{allowed_tools}"})
                continue
            entries.append(entry)
        selected = step.get("selected_output_tool")
        if selected and selected not in tools:
            report.append({"step": step.get("step_number"), "status": "error", "tool": selected,
                           "note": "selected_output_tool 不在 tools 中"})
        if (mode == "comparison" and step is not plan.get("steps", [])[-1]
                and not selected and not step.get("trial")):
            report.append({"step": step.get("step_number"), "status": "error", "type": "input_contract",
                           "tool": ", ".join(tools),
                           "note": "comparison有下游时必须由A选择selected_output_tool，或提交完整有界trial；"
                                   "仅列候选不表示试处理，不能将未选中的候选输出送入正式统计"})
        params = step.get("tool_parameters") or {}
        if not isinstance(params, dict):
            report.append({"step": step.get("step_number"), "status": "error", "tool": "tool_parameters",
                           "note": "tool_parameters 必须是对象"})
        else:
            for name in params:
                if name not in tools:
                    report.append({"step": step.get("step_number"), "status": "error", "tool": name,
                                   "note": "tool_parameters 引用了未选中的 MCP 工具"})
                elif name not in registry:
                    report.append({"step": step.get("step_number"), "status": "error", "tool": name,
                                   "note": "MCP 工具未注册"})
                elif not isinstance(params[name], dict):
                    report.append({"step": step.get("step_number"), "status": "error", "tool": name,
                                   "note": "MCP 工具参数必须是对象"})
                else:
                    resource_error = _external_reference_resource_error(step, name, params[name], data_profile)
                    if resource_error:
                        report.append(resource_error)
                    if name == "normalize_quantitative_matrix":
                        from src.tool_capabilities import matrix_normalization_capability_issues

                        report.extend({**issue, "step": step.get("step_number"),
                                       "status": "error", "type": "parameter_branch_contract", "tool": name}
                                      for issue in matrix_normalization_capability_issues(params[name]))
                    if name == "feature_filtering_and_missing_value_imputation_knn":
                        from src.tools.step6_missing_value_imputation import inactive_preprocessing_parameters

                        inactive = inactive_preprocessing_parameters(params[name])
                        if inactive:
                            report.append({
                                "step": step.get("step_number"), "status": "error",
                                "type": "parameter_branch_contract", "tool": name, "original": inactive,
                                "note": "Standard preprocessing ignores nondefaults: " + ", ".join(inactive)
                                        + ". A must choose the supported preprocessing branch explicitly."
                            })
                    if name == "data_preprocessing_mzmine" or (name == "ms_preprocessing_mzmine"):
                        from src.tool_capabilities import inactive_legacy_parameters

                        producer_values = params[name].get("parameters", params[name])
                        inactive = inactive_legacy_parameters(
                            str(producer_values.get("workflow", "legacy")), producer_values)
                        if inactive:
                            report.append({
                                "step": step.get("step_number"), "status": "error",
                                "type": "parameter_branch_contract", "tool": name, "original": inactive,
                                "note": "MZmine official ignores legacy-only nondefaults: " + ", ".join(inactive)
                                        + ". Revise explicitly using min_absolute_height/min_feature_height, "
                                          "resolver peak duration/search range, and group_mz_tol/group_rt_tol."
                            })
                    unknown = sorted(set(params[name]) - set(registry[name].get("params", {})))
                    if unknown:
                        report.append({"step": step.get("step_number"), "status": "error", "tool": name,
                                       "note": f"包含未注册参数: {unknown}"})
                    for parameter, value in params[name].items():
                        error = check_param(name, parameter, value)
                        if error:
                            report.append({"step": step.get("step_number"), "status": "error", "tool": name,
                                           "type": "tool_parameter_value", "note": error})
                    entry = _mcp_entry(stage, name)
                    if entry:
                        from src.module_handoff import executor_owned_parameters
                        try:
                            forbidden = executor_owned_parameters(entry, registry[name], params[name])
                        except ValueError:
                            continue
                        controlled = sorted(set(params[name]).intersection(forbidden))
                        if controlled:
                            report.append({"step": step.get("step_number"), "status": "error", "tool": name,
                                           "note": f"包含执行器托管参数: {controlled}"})
        if len(entries) != len(tools):
            continue
        if len({entry["stage"] for entry in entries}) != 1:
            report.append({"step": step.get("step_number"), "status": "error", "tool": ", ".join(tools),
                           "note": "同一步骤中的 MCP 工具必须属于同一阶段"})
    try:
        from src.massomics_adapter import adapt_plot_specs

        adapt_plot_specs(plan)
    except ValueError as exc:
        report.append({
            "step": 0,
            "status": "error",
            "tool": "plot_specs",
            "note": str(exc),
        })
    from plan.figure_requirements import validate_figure_dependencies

    report.extend(validate_figure_dependencies(plan))
    return report


def apply_mapping(plan: dict, report: list[dict]) -> dict:
    for step in plan.get("steps", []):
        stage = step.get("stage", "")
        mapped = []
        for tool in step.get("tools", []) or []:
            item = validate_tool(tool, stage)
            mapped.append(item["tool"] if item["status"] == "ok" else tool)
        step["tools"] = mapped
    return plan


def _sanitize_plot_specs(compiled: dict[str, Any]) -> list[dict[str, Any]]:
    """剔除不满足绘图契约的 plot_spec，并记录原因（不让整份计划因此失败）。

    `validate_mcp_plan` 里的 `adapt_plot_specs` 会对 plot_specs 做**硬校验**（字段角色、
    图表类型、输出文件名等）。绘图契约属于"展示层"，一旦模板与校验器不一致（历史 bug：
    mixOmics 热图模板的 field_mapping 是空 dict），整份计划会以
    「Step 0: plot_specs ...」失败，而这个错误 LLM 无从修订。这里逐条试校验，
    不合规的剔除并写进 method_trace，计划继续走。
    """
    from src.massomics_adapter import adapt_plot_specs

    specs = compiled.get("plot_specs")
    if not isinstance(specs, list) or not specs:
        return []
    kept: list[Any] = []
    dropped: list[dict[str, Any]] = []
    for spec in specs:
        if not isinstance(spec, dict):
            dropped.append({"plot_id": "", "reason": "plot_spec 不是对象"})
            continue
        try:
            adapt_plot_specs({"goal": compiled.get("goal", ""), "steps": [], "plot_specs": [copy.deepcopy(spec)]})
        except Exception as exc:  # noqa: BLE001 - 契约不合规即降级
            dropped.append({"plot_id": str(spec.get("plot_id") or ""), "reason": str(exc)})
            continue
        kept.append(spec)
    if dropped:
        compiled["plot_specs"] = kept
    return dropped


def _record_planning_repairs(compiled: dict[str, Any], repairs: list[dict[str, Any]]) -> dict[str, Any]:
    """把确定性修复写进 method_trace，保证规划阶段的方法学变更可追溯。"""
    if not repairs:
        return compiled
    trace = compiled.setdefault("method_trace", {})
    if not isinstance(trace, dict):
        trace = {}
        compiled["method_trace"] = trace
    transformations = trace.setdefault("execution_transformations", [])
    if not isinstance(transformations, list):
        transformations = []
        trace["execution_transformations"] = transformations
    for decision in trace.get("tool_decisions") or []:
        if any(repair.get("step") == decision.get("step_number") for repair in repairs):
            decision["status"] = "stale"
            decision["stale_reason"] = "Deterministic contract repair; A must review current parameters and bindings"
    for repair in repairs:
        if repair.get("type") == "bind_spectra_input":
            transformations.append({
                "kind": "execution_adjustment",
                "summary": f"步骤 {repair['step']} {repair['tool']}: 谱图输入从 {repair['from']} 连接到 {repair['to']}",
                "reason": f"原产物类型不兼容；按工具合同 {repair['artifact_type']} 只有一个已规划的兼容上游，不改变分析方法",
            })
            continue
        if repair.get("type") == "drop_plot_spec":
            transformations.append({
                "kind": "unavailable_dependency",
                "summary": (
                    f"剔除不满足绘图契约的 plot_spec {repair.get('plot_id')}: {repair.get('reason')}"
                ),
                "reason": "绘图契约（字段角色/图表类型/输出文件名）不合规，保留会让整份计划无法生成",
            })
            continue
        if repair.get("type") == "drop_unknown_parameters":
            transformations.append({
                "kind": "unavailable_dependency",
                "summary": (
                    f"步骤 {repair.get('step')} {repair.get('tool')}: 移除工具不接受的参数 "
                    f"{repair.get('dropped')}（该工具有效参数以注册表为准）"
                ),
                "reason": "规划模型给出的参数名不在 MCP 工具注册参数表内，无法传入执行器",
            })
            continue
        if repair.get("type") == "normalize_parameter_values":
            normalized = repair.get("normalized") or {}
            pairs = "、".join(
                f"{name}: {detail['from']!r} → {detail['to']!r}"
                for name, detail in normalized.items()
            )
            transformations.append({
                "kind": "parameter_override",
                "summary": (
                    f"步骤 {repair.get('step')} {repair.get('tool')}: 参数值域归一化（{pairs}）"
                ),
                "reason": (
                    "规划模型使用了枚举参数的非规范写法（如电离模式 POS），"
                    "按工具契约归一化为规范值；不归一化会被工具拒绝或静默走错分支"
                ),
            })
            continue
        transformations.append({
            "kind": "parameter_override",
            "summary": (
                f"步骤 {repair.get('step')} {repair.get('tool')}: 为满足下游输入类型，"
                f"确定性开启条件产物开关 {json.dumps(repair.get('added'), ensure_ascii=False)}"
            ),
            "reason": "catalog 的 conditional_outputs 声明了该开关；不补开关会导致下游缺输入",
        })
    return compiled


def _prepare_candidate(plan: PlanDocument, data_profile: dict[str, Any] | None,
                       *, defer_tool_decisions: bool = False, preserve_step_numbers: bool = False):
    """编译 → 确定性修复 → 契约补全 → MCP 转换；返回 (enriched, mcp_plan, failures)。"""
    raw = json.loads(plan.to_json())
    compiled = (compile_semantic_plan(raw, preserve_step_numbers=True) if preserve_step_numbers
                else compile_semantic_plan(raw))
    repairs = type_repair.sanitize_tool_parameters(compiled.get("steps") or [])
    repairs.extend(
        type_repair.enable_required_conditional_outputs(compiled.get("steps") or [])
    )
    # Conditional MS2 exports may only become available in the preceding pass.
    # Re-evaluate bindings against those actual enabled outputs before validation.
    repairs.extend(_repair_cross_branch_dependencies(compiled.get("steps") or []))
    if repairs:
        compiled = _record_planning_repairs(compiled, repairs)
    enriched = enrich_plan_contracts(compiled)
    dropped_specs = _sanitize_plot_specs(enriched)
    if dropped_specs:
        enriched = _record_planning_repairs(enriched, [
            {"type": "drop_plot_spec", "plot_id": item["plot_id"], "reason": item["reason"]}
            for item in dropped_specs
        ])
    report = (validate_plan(enriched, data_profile=data_profile, preserve_step_numbers=True)
              if preserve_step_numbers else validate_plan(enriched, data_profile=data_profile))
    # Figure dependencies are independent of tool-decision approval. Report
    # them in the same revision as semantic errors, rather than revealing them
    # only after the final decision review has consumed the revision budget.
    from plan.figure_requirements import validate_figure_dependencies

    report.extend(validate_figure_dependencies(enriched))
    failures = [item for item in report if item["status"] != "ok"
                and not (defer_tool_decisions and item.get("type") == "tool_decision")]
    if failures:
        return enriched, None, failures
    try:
        mcp_plan = compile_registered_plot_specs(to_mcp_plan(enriched))
        # 模板是在上一步才生成的，因此守卫必须在这里再跑一次：
        # 模板与绘图契约不一致时（历史 bug：热图 field_mapping 为空）不能让整份计划失败。
        template_drops = _sanitize_plot_specs(mcp_plan)
        if template_drops:
            mcp_plan = _record_planning_repairs(mcp_plan, [
                {"type": "drop_plot_spec", "plot_id": item["plot_id"], "reason": item["reason"]}
                for item in template_drops
            ])
        mcp_report = validate_mcp_plan(mcp_plan, data_profile=data_profile)
    except UnsupportedToolParameterError as exc:
        return enriched, None, [{
            "step": 0, "status": "error", "type": "tool_parameters",
            "tool": "tool_parameters", "original": "", "note": str(exc),
        }]
    if mcp_report:
        if defer_tool_decisions:
            mcp_report = [item for item in mcp_report if item.get("type") != "tool_decision"]
        if mcp_report:
            return enriched, None, mcp_report
    return enriched, mcp_plan, []


def _apply_skill_postprocess(plan: PlanDocument, applied_skill: str | list[str] | None,
                             *, phase: str = "postprocess", kb=None) -> PlanDocument:
    """把 skill 后处理（参数注入 + 类型图校验的工具选择 + 完整性注入）补到计划上。

    原先这些后处理只在 `Planner.generate` 的开头/中间执行：`revise` 之后不会补回，
    generate 里随后的证据重写（grounding LLM 调用）新增的步骤也拿不到 skill 参数。
    这里保证"每个候选计划"都满足同一组不变量；三个后处理都是幂等的。

    后处理是确定性的：若前置候选合法、注入后却不再满足严格模型校验，必须抛
    ``PlanConstraintError(origin="postprocess")``，不能吞掉、不能返回旧计划，
    也不能重新让模型修订（模型修订会被同样的确定性注入再次覆盖）。可选后处理
    模块不可用（ImportError）才降级返回原计划；注入/后处理函数实际执行抛出的
    异常必须向上传播，不能吞掉后假装成功。
    """
    skills = list(dict.fromkeys([value for value in (applied_skill if isinstance(applied_skill, list)
                                                       else [applied_skill]) if value]))
    if not skills:
        return plan
    try:
        from plan.planner_extension import inject_skill_parameters
        from plan.planner_postprocess import (
            apply_tool_correction,
            ensure_skill_workflow_completeness,
        )
    except ImportError:  # noqa: BLE001 - 后处理模块缺失时沿用降级，不阻断规划
        return plan
    payload = json.loads(plan.to_json())
    before_postprocess = json.loads(json.dumps(payload))
    if kb is None:
        payload = inject_skill_parameters(payload, skills)
        payload = apply_tool_correction(payload, skills)
        payload = ensure_skill_workflow_completeness(payload, skills)
    else:
        from plan.skill_loader import load_skill_text
        from plan.planner_extension import extract_skill_parameters
        admitted = set(kb.available_skills())
        skill_texts = {}
        for skill in skills:
            text = load_skill_text(skill, knowledge_policy=kb.knowledge_policy(),
                source_review_manifest=getattr(kb, 'source_review_manifest', None)) if skill in admitted else ''
            if not text:
                raise PlanConstraintError([{'type': 'skill_gate', 'status': 'error', 'skill': skill,
                    'note': 'Selected Skill is unavailable or rejected by the current knowledge gate.'}],
                    candidate=payload, phase=phase, origin='postprocess')
            skill_texts[skill] = text
        declarations = {skill: extract_skill_parameters(text, skill) for skill, text in skill_texts.items()}
        payload = inject_skill_parameters(payload, skills, skill_texts=skill_texts)
        payload = apply_tool_correction(payload, skills, skill_declarations=declarations)
        payload = ensure_skill_workflow_completeness(payload, skills, skill_texts=skill_texts)
    payload.setdefault("method_trace", {})
    if isinstance(payload["method_trace"], dict):
        payload["method_trace"]["applied_skill"] = skills[0]
        payload["method_trace"]["applied_skills"] = skills
    mark_changed_decisions(before_postprocess, payload)
    try:
        return PlanDocument(**payload)
    except ValidationError as exc:
        from plan.planner import Planner

        violations = Planner._schema_violations(exc, payload)
        for item in violations:
            item["skill"] = skills[0]
            item["skills"] = skills
        raise PlanConstraintError(
            violations, candidate=payload, phase=phase, origin="postprocess",
        ) from exc


def _legacy_plan_with_tool_check(planner, kb, goal, data_path, data_desc,
                         references: str = "", data_inspect: str = "", max_rounds: int = 3,
                         data_profile: dict[str, Any] | None = None,
                         user_description: str | None = None,
                         _catalog_validated: bool = False):
    if not _catalog_validated:
        validate_catalog_runtime()
    from src.tool_capabilities import explicit_transform_constraints
    data_profile = {**(data_profile or {}), "transform_constraints": explicit_transform_constraints(
        data_desc if user_description is None else user_description, goal)}
    plan = planner.generate(
        data_path, data_desc, goal, references=references,
        data_inspect=data_inspect, data_profile=data_profile,
        user_description=user_description,
    )
    applied_skill = (json.loads(plan.to_json()).get("method_trace") or {}).get("applied_skill")
    applied_skills = (json.loads(plan.to_json()).get("method_trace") or {}).get("applied_skills") or []
    plan = _apply_skill_postprocess(plan, [*([applied_skill] if applied_skill else []), *applied_skills], phase="initial")
    def prepare(current, outer_round):
        planner._planning_outer_round = outer_round
        enriched, compiled, failures = _prepare_candidate(current, data_profile)
        recorder = getattr(planner, "_record_planning_attempt", None)
        if callable(recorder):
            recorder(phase="compiled_contract", candidate=enriched, violations=failures,
                     status="rejected" if failures else "validated")
        return enriched, compiled, failures

    def requires_full_revision(failures):
        return any(
            str(item.get("type") or "").startswith(("figure_", "visualization_"))
            or item.get("type") in {"default_statistical_workflow", "host_contract", "phase_contract"}
            or item.get("tool") in {"scientific_figure_dependencies", "plot_specs"}
            for item in failures)

    # Each outer round has exactly one hard-error revision entry. A narrow
    # request exhausting its candidate budget propagates, never falls through
    # into another uncounted full-plan repair of the same error.
    enriched, mcp_plan, failures = prepare(plan, 0)
    for round_index in range(max_rounds + 1):
        hard = [item for item in failures if item.get("type") != "tool_decision"]
        if not hard and failures and callable(getattr(planner, "review_tool_decisions", None)):
            print("  [A] 正在审阅编译后的工具选择与决策记录……", flush=True)
            review_args = {"allow_revision": False} if round_index == max_rounds else {}
            plan = planner.review_tool_decisions(PlanDocument(**enriched), **review_args)
            enriched, mcp_plan, failures = prepare(plan, round_index)
            hard = [item for item in failures if item.get("type") != "tool_decision"]
        if not failures and mcp_plan is not None:
            report = validate_plan(enriched, data_profile=data_profile)
            return PlanDocument(**mcp_plan), report
        if round_index == max_rounds:
            break
        planner._planning_outer_round = round_index + 1
        plan = PlanDocument(**enriched)
        if (hard and not requires_full_revision(failures)
                and callable(getattr(planner, "repair_compiled_contracts", None))):
            print("  [A] 正在修订具体输入输出契约……", flush=True)
            plan = planner.repair_compiled_contracts(plan, failures)
        else:
            details = json.dumps(failures, ensure_ascii=False)
            plan = planner.revise(plan, "请修订不可执行的工具、stage 或输入输出契约: " + details,
                                  origin="validation")
            plan = planner.reground(plan, goal, data_desc, data_profile)
            plan = _apply_skill_postprocess(plan, [*([applied_skill] if applied_skill else []), *applied_skills], phase="contract_revision")
        enriched, mcp_plan, failures = prepare(plan, round_index + 1)
    if failures:
        raise PlanConstraintError(failures, candidate=enriched, phase="contract",
                                  origin="contract", attempts=max_rounds)
    report = validate_plan(enriched, data_profile=data_profile)
    return PlanDocument(**mcp_plan), report


def plan_with_tool_check(planner, kb, goal, data_path, data_desc,
                         references: str = "", data_inspect: str = "", max_rounds: int = 3,
                         data_profile: dict[str, Any] | None = None,
                         user_description: str | None = None):
    """Compatibility facade with a single orchestration owner."""
    validate_catalog_runtime()
    orchestrator = getattr(planner, "orchestrator", None)
    if orchestrator is not None:
        return orchestrator.run_initial_planning(
            kb=kb, goal=goal, data_path=data_path, data_desc=data_desc,
            references=references, data_inspect=data_inspect, max_rounds=max_rounds,
            data_profile=data_profile, user_description=user_description,
        )
    return _legacy_plan_with_tool_check(
        planner, kb, goal, data_path, data_desc, references=references,
        data_inspect=data_inspect, max_rounds=max_rounds, data_profile=data_profile,
        user_description=user_description, _catalog_validated=True,
    )
