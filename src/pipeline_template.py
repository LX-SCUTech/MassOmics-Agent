"""管线模板与参数约束：`PIPELINE_TEMPLATE` 与 `validate_params_against_template`。

从 `multi_agent.py` 独立抽出（单一来源，`multi_agent` 为兼容再导出），
供 M3 参数校验 / M4 参数组装独立消费，避免依赖 V3.6 多 Agent 模块。

`PIPELINE_TEMPLATE`：12 步标准代谢组学工作流模板。LLM/方案可在用户约束内
调整顺序或跳过，但工具选择与参数受此模板约束。
"""

from __future__ import annotations

from typing import Any

# 12-step pipeline template — the standard metabolomics workflow.
# LLM can reorder/skip within user constraints, but tool choices and
# parameters are bounded by this template.
PIPELINE_TEMPLATE: dict[str, Any] = {
    "stages": [
        {
            "id": 1,
            "name": "Format Conversion",
            "mandatory": True,
            "skip_condition": "input files are already .mzML or .mzXML",
            "valid_tools": ["convert_raw_to_mzml_msconvert", "data_transformation_proteowizard"],
            "output_category": "data_conversion",
            "key_params": {},
        },
        {
            "id": 2,
            "name": "Peak Detection & Alignment",
            "mandatory": True,
            "skip_condition": "input is already a feature table (CSV with mz/rt columns)",
            "valid_tools": [
                "data_preprocessing_xcms", "data_preprocessing_mzmine",
                "data_preprocessing_openms", "data_preprocessing_kpic",
            ],
            "output_category": "data_preprocessing",
            "key_params": {
                "polarity": {"default": "positive", "allowed": ["positive", "negative"]},
            },
        },
        {
            "id": 3,
            "name": "Redundant Feature Filtering",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["redundant_feature_filtering_camera"],
            "output_category": "redundant_feature_filtering",
            "key_params": {
                # 声明电离模式值域。注意: key_params **不参与** validate_params_against_template
                # 的校验（该函数只读 tool_overrides / 全局 parameter_constraints），此处声明的
                # 作用是让 src/executor.py 的 _assemble_parameters 有默认值可补，并与
                # tool_overrides 中的同名声明显式对齐。
                "polarity": {"default": "positive", "allowed": ["positive", "negative"]},
                "mode": {"default": "standalone", "allowed": ["standalone", "ramclust"]},
                "min_frac": {"default": 0.5, "min": 0.3, "max": 0.8},
            },
        },
        {
            "id": 4,
            "name": "Missing Value Imputation",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["feature_filtering_and_missing_value_imputation_knn"],
            "output_category": "missing_value_imputation",
            "key_params": {
                "prevalence_threshold": {"default": 0.2, "min": 0.1, "max": 0.5},
                "knn_neighbors": {"default": 5, "min": 3, "max": 10},
            },
        },
        {
            "id": 5,
            "name": "Statistical Analysis",
            "mandatory": True,
            "skip_condition": None,
            # statistical_analysis_metaboanalyst 待 MS3 step8 开发后补回
            "valid_tools": ["statistical_analysis_mixomics"],
            "output_category": "statistical_analysis",
            "key_params": {
                "use_fdr": {"default": True},
                "pvalue_threshold": {"default": 0.05, "min": 0.01, "max": 0.10},
                "padj_threshold": {"default": 0.05, "min": 0.01, "max": 0.10},
                "log2fc_threshold": {"default": 1.0, "min": 0.5, "max": 2.0},
                "vip_threshold": {"default": 1.0, "min": 0.8, "max": 2.0},
                "n_components_pca": {"default": 2, "allowed": [2, 3]},
            },
        },
        {
            "id": 6,
            "name": "Differential Feature Extraction",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["extract_differential_features"],
            "output_category": "differential_feature_extraction",
            "key_params": {
                "use_fdr": {"default": True},
                "pvalue_threshold": {"default": 0.05},
                "padj_threshold": {"default": 0.05},
                "log2fc_threshold": {"default": 1.0},
            },
        },
        {
            "id": 7,
            "name": "Spectral Library Matching",
            "mandatory": True,
            "skip_condition": None,
            # spectral_matching_msdial/sirius 未注册，spectral_annotation 为主力；
            # library_match_* / sirius 待 MS3 step10/11 开发后补回
            "valid_tools": ["spectral_annotation"],
            "output_category": "library_matching",
            "key_params": {
                "ion_mode": {"default": "positive", "allowed": ["positive", "negative"]},
                "mz_tolerance": {"default": 0.01, "min": 0.005, "max": 0.05},
            },
        },
        {
            "id": 8,
            "name": "GNPS Molecular Networking",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["molecular_networking_gnps"],
            "output_category": "networking",
            "key_params": {
                "min_cosine": {"default": 0.7, "min": 0.6, "max": 0.8},
                "min_matched_peaks": {"type": "integer", "min": 1, "default": 4},
                "top_k": {"default": 10, "min": 5, "max": 20},
            },
        },
        {
            "id": 9,
            "name": "FBMN Molecular Networking",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["molecular_networking_fbmn"],
            "output_category": "networking",
            "key_params": {
                "min_cosine": {"default": 0.7, "min": 0.6, "max": 0.8},
                "min_matched_peaks": {"type": "integer", "min": 1, "default": 4},
                "top_k": {"default": 10, "min": 5, "max": 20},
                "min_correlation": {"default": 0.0, "min": 0.0, "max": 0.5},
            },
        },
        {
            "id": 10,
            "name": "MolNetEnhancer Annotation",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["molecular_networking_molnetenhancer"],
            "output_category": "networking",
            "key_params": {},
        },
        {
            "id": 11,
            "name": "Enrichment Analysis",
            "mandatory": True,
            "skip_condition": None,
            "valid_tools": ["kegg_compound_enrichment"],
            "output_category": "enrichment_analysis",
            "key_params": {
                "pvalue_cutoff": {"default": 0.05, "min": 0.01, "max": 0.10},
                "qvalue_cutoff": {"default": 0.05, "min": 0.01, "max": 0.10},
            },
        },
        {
            "id": 12,
            "name": "Pathway Analysis",
            "mandatory": True,
            "skip_condition": None,
            # 2026-08-26: 补回 pathway_analysis_kegg 并新增 HMDB/Reactome/BioCyc 三库来源
            # （step14_pathway_analysis.py 四库通路富集，官方数据见 database_file/）
            "valid_tools": [
                "pathway_analysis_kegg",
                "pathway_analysis_hmdb",
                "pathway_analysis_reactome",
                "pathway_analysis_biocyc",
            ],
            "output_category": "pathway_analysis",
            "key_params": {},
        },
    ],
    "parameter_constraints": {
        "xcms_centwave_ppm": {"min": 5, "max": 30, "default": 15, "unit": "ppm"},
        "xcms_centwave_peakwidth": {
            "default": [5, 20], "min_low": 2, "max_high": 60, "unit": "seconds"},
        "xcms_centwave_snthresh": {"default": 10, "min": 3, "max": 30},
        "xcms_centwave_prefilter": {"default": [3, 100], "peaks_min": 2, "peaks_max": 5, "intensity_min": 50},
        "xcms_centwave_noise": {"default": 1000, "min": 100, "max": 10000},
        "min_cosine": {"min": 0.6, "max": 0.8, "default": 0.7},
        "min_matched_peaks": {"type": "integer", "min": 1, "default": 4},
        "top_k": {"default": 10, "min": 5, "max": 20},
        "pvalue_threshold": {"min": 0.01, "max": 0.10, "default": 0.05},
        "padj_threshold": {"min": 0.01, "max": 0.10, "default": 0.05},
        "log2fc_threshold": {"min": 0.5, "max": 2.0, "default": 1.0},
        "vip_threshold": {"min": 0.8, "max": 2.0, "default": 1.0},
        "prevalence_threshold": {"min": 0.1, "max": 0.5, "default": 0.2},
        "knn_neighbors": {"min": 3, "max": 10, "default": 5},
        # ——— Tool-specific parameter overrides ———
        # Keyed by (tool_name, param_name). These take precedence over the
        # global constraints above when the tool matches. This is essential
        # because the same parameter name can have different valid ranges
        # depending on which tool uses it (e.g., min_cosine for molecular
        # networking vs. spectral library matching).
        "tool_overrides": {
            # These are algorithm domains, not a shortlist of recommended settings.
            # Preserve scientifically valid explicit choices through B adaptation.
            "molecular_networking_fbmn": {
                "min_cosine": {"type": "number", "min": 0, "max": 1, "default": 0.7},
                "top_k": {"type": "integer", "min": 0, "default": 10},
            },
            "molecular_networking_gnps": {
                "min_cosine": {"type": "number", "min": 0, "max": 1, "default": 0.7},
                "top_k": {"type": "integer", "min": 0, "default": 10},
            },
            "statistical_analysis_mixomics": {
                "pvalue_threshold": {"type": "number", "min": 0, "max": 1, "default": 0.05},
                "padj_threshold": {"type": "number", "min": 0, "max": 1, "default": 0.05},
                "vip_threshold": {"type": "number", "min": 0, "default": 1.0},
                "log2fc_threshold": {"type": "number", "min": 0, "default": 1.0},
            },
            # Library top_k counts reported identities per query, whereas
            # networking top_k counts graph neighbors. Keep their ranges separate.
            **{
                tool: {
                    "top_k": {"default": 3, "min": 1},
                    # 库匹配工具同时接受电离模式（见 plan/param_domains.py）。
                    # 注意: 此处必须与 top_k 写在**同一个 dict 字面量**里——
                    # tool_overrides 的直接子键是工具名，同一工具写两个 **{...}
                    # 会让后者整体覆盖前者（后写覆盖前写），静默丢掉 top_k 约束。
                    "ion_mode": {"default": "positive", "allowed": ["positive", "negative"]},
                }
                for tool in ("library_match_ms2deepscore", "library_match_blink")
            },
            **{
                tool: {"top_k": {"default": 3, "min": 1}}
                for tool in (
                    "library_match_cosine", "library_match_jaccard",
                    "library_match_spectral_entropy", "library_match_spec2vec",
                    "library_match_msbert",
                )
            },
            # 电离模式值域。**这里是唯一会生效的位置**：validate_params_against_template
            # 的 stage_name 形参未被使用，stages[].key_params 也不参与校验（只用于补默认值），
            # 约束查找只认 tool_overrides 与全局 parameter_constraints。
            # 参考 run_20260916_161223：polarity="POS" 因 stage 3 未声明该参数而
            # 一路放行，CAMERA 的 R 侧 findAdducts() 报 polarity mode unknown，
            # 第 3 步失败、下游 4 步连锁跳过。
            **{
                tool: {"polarity": {"default": "positive", "allowed": ["positive", "negative"]}}
                for tool in (
                    "redundant_feature_filtering_camera",
                    "redundant_feature_filtering_mzannotation",
                    "redundant_feature_filtering_pipeline",
                )
            },
            # XCMS CentWave preprocessing — keys must match the actual tool
            # parameter names (the legacy `xcms_centwave_*` global entries
            # below never matched any param and are kept as dead entries).
            "data_preprocessing_xcms": {
                "ppm": {"min": 5, "max": 30, "default": 15, "unit": "ppm"},
                "snthresh": {"default": 10, "min": 3, "max": 30},
                "noise": {"default": 1000, "min": 100, "max": 10000},
                "refine_min_prop": {"default": 0.75, "min": 0, "max": 1},
                "refine_expand_rt": {"default": 2, "min": 0, "max": 30},
            },
            # KPIC2 官方 R 包峰检测，参数须与 data_preprocessing_kpic_impl
            # 签名/默认值对齐（step2_peak_detection.py）。
            "data_preprocessing_kpic": {
                "level": {"min": 10, "max": 1e6, "default": 1000},
                "mztol": {"min": 0.001, "max": 1.0, "default": 0.1},
                "gap": {"min": 0, "max": 20, "default": 3},
                "width": {"min": 1, "max": 120, "default": 5},
                "min_snr": {"min": 1, "max": 50, "default": 4},
            },
            # 批次校正 MetNormalizer。`multiple` 是"取与目标峰最相关的 top-N 个 QC 峰"
            # 的峰数（签名 int = 5，见 src/mcp_server/server.py:3596；工具自带 skill
            # skills/software-params/metnormalizer/shen-2016-metnormalizer/SKILL.md
            # 记录论文用 top five），必须是整数。
            # 参考 run_20260917_144141：计划写 multiple=1.5，min/max 区间判定抓不到
            # （1.5 落在 1–20 内），四道门全部放行，FastMCP 抛 int_from_float，
            # 第 5 步未执行、下游 3 步因 artifact 链断裂跳过。故这里显式声明
            # type=integer，由 validate_params_against_template 的 type 分支回退默认值。
            "batch_effect_correction_metnormalizer": {
                "multiple": {"type": "integer", "min": 1, "max": 20, "default": 5},
            },
            # Spectral library matching tools — lower cosine is acceptable
            # for library search compared to molecular networking
            "spectral_annotation": {
                "min_cosine": {"min": 0.3, "max": 0.9, "default": 0.5},
                "precursor_ppm": {"min": 10, "max": 500, "default": 100},
                "fragment_tol": {"min": 0.005, "max": 0.1, "default": 0.05},
            },
            "spectral_matching_msdial": {
                "min_cosine": {"min": 0.3, "max": 0.9, "default": 0.5},
                "mz_tolerance": {"min": 0.005, "max": 0.05, "default": 0.01},
            },
            "spectral_matching_sirius": {
                "min_cosine": {"min": 0.3, "max": 0.9, "default": 0.5},
            },
        },
    },
}


def _matches_declared_type(declared: Any, value: Any) -> bool:
    """约束里声明的 ``type`` 是否接受该值；未声明 type 时不做判定（返回 True）。

    判定实现与 MCP 注册表 schema 校验共用一处（``plan.param_domains.check_value_type``），
    避免模板层与计划层对"什么算合法整数"给出两套答案。
    """
    if not declared:
        return True
    from plan.param_domains import check_value_type

    return check_value_type({"type": declared}, value) is None


def validate_params_against_template(stage_name: str, tool_name: str, params: dict) -> dict:
    """验证 LLM 生成的参数是否在模板约束范围内。

    约束查找优先级：
      1. tool_overrides[tool_name][param_name]  — tool 专属约束
      2. parameter_constraints[param_name]       — 全局默认约束
      3. 若都未定义则跳过该参数

    Returns:
        dict: {
            "violations": [{"param": str, "value": any, "constraint": str}],
            "warnings": [str],
            "is_valid": bool,
        }
    """
    violations = []
    warnings: list[str] = []

    template_params = PIPELINE_TEMPLATE.get("parameter_constraints", {})
    tool_overrides = template_params.get("tool_overrides", {})

    def _resolve_constraint(param_name: str) -> dict:
        """Look up the effective constraint for a parameter, tool-first."""
        # Step 1: Check tool-specific override
        if tool_name and tool_name in tool_overrides:
            tool_constraint = tool_overrides[tool_name].get(param_name)
            if tool_constraint is not None:
                return tool_constraint
        # Step 2: Fall back to global constraint
        return template_params.get(param_name, {})

    for pname, pvalue in params.items():
        constraint = _resolve_constraint(pname)
        if not constraint:
            continue  # No constraint defined → skip silently

        # Check declared type — must run before the range check: a fractional
        # value can sit inside [min, max] (multiple=1.5 ∈ [1, 20]) yet be
        # rejected by the tool signature, so ranges alone cannot catch it.
        # run_20260917_144141: multiple=1.5 → FastMCP int_from_float.
        if not _matches_declared_type(constraint.get("type"), pvalue):
            violations.append({
                "param": pname,
                "value": pvalue,
                "constraint": f"type {constraint.get('type')}",
                "suggested": constraint.get("default"),
            })
            continue

        # Compare the same numeric value that MCP accepts, including JSON strings.
        # A string "6" must never be treated as a different scientific choice from 6.
        if isinstance(pvalue, str) and (
            constraint.get("type") in {"integer", "int", "number", "float"}
            or "min" in constraint or "max" in constraint
        ):
            try:
                pvalue = float(pvalue)
            except ValueError:
                violations.append({"param": pname, "value": pvalue,
                                   "constraint": "numeric value", "suggested": constraint.get("default")})
                continue
        # Check numeric range
        if isinstance(pvalue, (int, float)) and not isinstance(pvalue, bool):
            lo, hi = constraint.get("min"), constraint.get("max")
            if lo is not None and pvalue < lo:
                violations.append({
                    "param": pname,
                    "value": pvalue,
                    "constraint": f"minimum {lo}",
                    "suggested": constraint.get("default"),
                })
            elif hi is not None and pvalue > hi:
                violations.append({
                    "param": pname,
                    "value": pvalue,
                    "constraint": f"maximum {hi}",
                    "suggested": constraint.get("default"),
                })

        # Check allowed values
        allowed = constraint.get("allowed", [])
        if allowed and pvalue not in allowed:
            violations.append({
                "param": pname,
                "value": pvalue,
                "constraint": f"one of {allowed}",
                "suggested": allowed[0] if allowed else constraint.get("default"),
            })

    return {
        "violations": violations,
        "warnings": warnings,
        "is_valid": len(violations) == 0,
    }
