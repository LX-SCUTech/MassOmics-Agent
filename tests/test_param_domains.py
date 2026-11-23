"""参数值域表（plan/param_domains.py）单元测试。

背景：run_20260916_161223 因计划传入 polarity="POS"（工具只接受 "positive"）
导致 CAMERA 阶段失败、下游 4 步连锁跳过。本模块是值域校验的单一来源，
这里的用例锁定三件事：
  1. 归一化行为（合法别名 → 规范值；真非法值 → 拒绝，不静默回退）；
  2. 值域表与工具实现的一致性（防止表里写的集合与实现分支脱节）；
  3. 覆盖守卫（有默认值的字符串型"值域参数"必须进表，防止新增工具又漏）。
"""

import pytest

from plan.param_domains import (
    COMMON_PARAM_DOMAINS,
    TOOL_PARAM_DOMAINS,
    check_param,
    check_params_against_schema,
    check_value_type,
    lookup_domain,
    normalize_param,
    normalize_tool_parameters,
)

# ═══════════════════════════════════════════════════════════════════════════════
# 1. 归一化：合法别名
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "value,expected",
    [
        ("positive", "positive"),
        ("POS", "positive"),
        ("Pos", "positive"),
        ("pos", "positive"),
        ("POSITIVE", "positive"),
        ("+", "positive"),
        ("esi+", "positive"),
        ("ESI+", "positive"),
        ("正离子", "positive"),
        ("positive ", "positive"),
        ("  POS  ", "positive"),
        ("negative", "negative"),
        ("NEG", "negative"),
        ("Neg", "negative"),
        ("neg", "negative"),
        ("-", "negative"),
        ("esi-", "negative"),
        ("负离子", "negative"),
    ],
)
def test_polarity_aliases_normalize(value, expected):
    """polarity 的常见别名（含 GNPS 风格 POS/NEG）归一到规范值。"""
    assert normalize_param("redundant_feature_filtering_camera", "polarity", value) == expected


@pytest.mark.parametrize(
    "value,expected", [("POS", "positive"), ("NEG", "negative"), ("positive", "positive")]
)
def test_ion_mode_aliases_normalize(value, expected):
    """库匹配工具的 ion_mode 同义归一化。"""
    assert normalize_param("library_match_ms2deepscore", "ion_mode", value) == expected


def test_engine_aliases_normalize():
    """engine 支持 auto/r/python 与其常见别名。"""
    tool = "redundant_feature_filtering_camera"
    assert normalize_param(tool, "engine", "python") == "python"
    assert normalize_param(tool, "engine", "PY") == "python"
    assert normalize_param(tool, "engine", "r") == "r"
    assert normalize_param(tool, "engine", "auto") == "auto"


def test_keep_case_domain_accepts_uppercase_and_lowercase_alias():
    """大写敏感值（BH/TIC）：原样保留合法值，同时接受显式声明的小写别名。"""
    assert normalize_param("kegg_compound_enrichment", "padj_method", "BH") == "BH"
    assert normalize_param("kegg_compound_enrichment", "padj_method", "bh") == "BH"
    assert normalize_param("kegg_compound_enrichment", "padj_method", "holm") == "holm"
    assert normalize_param("redundant_feature_filtering_ramclust",
                           "normalize_method", "TIC") == "TIC"
    assert normalize_param("redundant_feature_filtering_ramclust",
                           "normalize_method", "tic") == "TIC"


def test_already_valid_value_is_returned_unchanged():
    """合法值不被无谓改写（避免污染 parameter_evidence 的原值）。"""
    for tool, param, value in [
        ("statistical_analysis_mixomics", "scale_method", "autoscale"),
        ("statistical_analysis_dl", "model_type", "rf"),
        ("data_preprocessing_pitracer", "tolerance_mode", "kde"),
    ]:
        assert normalize_param(tool, param, value) == value


@pytest.mark.parametrize("alias", ["pareto", "Pareto", "PARETO", "par", "帕累托"])
def test_scaling_alias_preserves_the_requested_method(alias):
    """An unsupported scaling is never silently replaced by a different method."""
    with pytest.raises(ValueError, match="scale_method"):
        normalize_param("statistical_analysis_mixomics", "scale_method", alias)
    assert normalize_param("statistical_analysis_simca", "scale_method", alias) == "pareto"


def test_scaling_domains_match_each_backend_capabilities():
    assert set(lookup_domain("statistical_analysis_mixomics", "scale_method")["allowed"]) == {"autoscale", "none"}
    assert set(lookup_domain("statistical_analysis_simca", "scale_method")["allowed"]) == {"autoscale", "pareto", "center", "none"}


@pytest.mark.parametrize("tool", ["statistical_analysis_mixomics", "statistical_analysis_simca"])
def test_pca_scope_matches_actual_sample_roles(tool):
    assert check_param(tool, "pca_sample_scope", "sample") is None
    assert check_param(tool, "pca_sample_scope", "sample_qc") is None
    assert check_param(tool, "pca_sample_scope", "all") is not None


# ═══════════════════════════════════════════════════════════════════════════════
# 2. 归一化：真非法值必须拒绝（不静默回退）
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "tool,param,value",
    [
        ("redundant_feature_filtering_camera", "polarity", "POSS"),
        ("redundant_feature_filtering_camera", "polarity", ""),
        ("redundant_feature_filtering_camera", "polarity", "both"),
        ("redundant_feature_filtering_camera", "engine", "julia"),
        ("redundant_feature_filtering_ramclust", "collapse_method", "avg"),
        ("redundant_feature_filtering_ramclust", "cor_method", "kendall"),
        ("statistical_analysis_mixomics", "scale_method", "mean"),
        ("statistical_analysis_dl", "model_type", "xgb"),
        ("kegg_compound_enrichment", "padj_method", "none"),
        ("data_preprocessing_pitracer", "tolerance_mode", "auto"),
        ("data_preprocessing_pitracer", "calibration_mode", "peak"),
        ("data_preprocessing_pitracer", "peak_detector", "centwave"),
        ("data_preprocessing_mzmine", "workflow", "default"),
        ("data_preprocessing_mzmine", "export_ms2_format", "msp"),
        ("enrichment_analysis_mummichog", "modeling", "beta"),
        ("molecular_networking_fbmn", "top_k_mode", "random"),
    ],
)
def test_illegal_values_are_rejected(tool, param, value):
    """非法值抛 ValueError，且报错含参数名与允许值。"""
    with pytest.raises(ValueError) as exc_info:
        normalize_param(tool, param, value)
    message = str(exc_info.value)
    assert param in message
    assert "允许值" in message or "别名" in message


@pytest.mark.parametrize("bad", [None, 1, 1.0, True, ["positive"], {"a": "positive"}])
def test_non_string_polarity_is_rejected(bad):
    """非字符串（含 None）必须拒绝——否则下游 `== "positive"` 会静默走负向分支。"""
    with pytest.raises(ValueError, match="polarity"):
        normalize_param("redundant_feature_filtering_camera", "polarity", bad)


def test_check_param_does_not_raise():
    """check_param 只返回错误描述，不抛异常（供 schema validator 使用）。"""
    assert check_param("redundant_feature_filtering_camera", "polarity", "positive") is None
    err = check_param("redundant_feature_filtering_camera", "polarity", "POSS")
    assert isinstance(err, str) and "polarity" in err


def test_check_param_accepts_aliases_by_design():
    """设计边界：check_param 把「可归一的别名」视为合法（归一化交给清洗步骤）。

    plan/schema.py 的 validator 只拒绝真非法值；合法别名（POS）由
    plan/type_repair 归一化。这样同一份计划 JSON 的多次校验不会改写值，
    同时避免"LLM 写了 POS 就被硬拒"导致的规划失败。
    """
    assert check_param("redundant_feature_filtering_camera", "polarity", "POS") is None
    assert normalize_param("redundant_feature_filtering_camera", "polarity", "POS") == "positive"


def test_normalize_tool_parameters_returns_new_dict():
    """批量归一化返回新字典，不改原字典。"""
    original = {"polarity": "POS", "ppm": 10.0}
    normalized = normalize_tool_parameters("redundant_feature_filtering_camera", original)
    assert normalized["polarity"] == "positive"
    assert normalized["ppm"] == 10.0
    assert original["polarity"] == "POS"          # 原字典未被改写
    assert normalized is not original


# ═══════════════════════════════════════════════════════════════════════════════
# 3. 未受约束的参数原样放行
# ═══════════════════════════════════════════════════════════════════════════════


@pytest.mark.parametrize(
    "tool,param,value",
    [
        ("redundant_feature_filtering_camera", "ppm", 10.0),
        ("redundant_feature_filtering_camera", "file_pattern", "*.csv"),
        ("library_match_cosine", "reference_path", "/some/path.msp"),
        ("totally_unknown_tool", "totally_unknown_param", "anything"),
    ],
)
def test_unconstrained_params_pass_through(tool, param, value):
    """未列入值域表的参数不受约束，原值返回。"""
    assert normalize_param(tool, param, value) == value
    assert check_param(tool, param, value) is None


def test_lookup_domain_priority():
    """工具专属优先于全局通用；均无则 None。"""
    assert lookup_domain("redundant_feature_filtering_camera", "polarity") is not None
    assert lookup_domain("no_such_tool", "polarity") is COMMON_PARAM_DOMAINS["polarity"]
    assert lookup_domain("no_such_tool", "no_such_param") is None


# ═══════════════════════════════════════════════════════════════════════════════
# 4. 一致性：值域表 vs step3 工具实现的硬编码
# ═══════════════════════════════════════════════════════════════════════════════


def test_polarity_domain_matches_step3_implementation():
    """值域表的 allowed 必须与 step3 实现的规范化契约一致。

    step3 工具层保留了自己的 _POLARITY_ALIASES（避免为了一个字符串常量引入
    "工具层 import plan 层"的反向依赖）。这里用行为一致性断言锁住两者，
    防止将来只改一边导致表与实现脱节。
    """
    from src.tools.step3_redundant_feature_filtering import (
        _POLARITY_CANONICAL,
        _POLARITY_ALIASES,
        _normalize_polarity,
    )

    assert tuple(_POLARITY_CANONICAL) == tuple(
        TOOL_PARAM_DOMAINS["redundant_feature_filtering_camera"]["polarity"]["allowed"]
    )

    for alias, expected in _POLARITY_ALIASES.items():
        try:
            got = normalize_param(
                "redundant_feature_filtering_camera", "polarity", alias
            )
        except ValueError:
            pytest.fail(f"值域表拒绝了 step3 认可的别名: {alias!r}")
        assert got == expected, f"别名 {alias!r}: 表={got!r} 实现={expected!r}"
        assert _normalize_polarity(alias) == expected


@pytest.mark.parametrize("bad", ["POSS", "", "both", None, 1])
def test_polarity_rejection_matches_step3_implementation(bad):
    """step3 与值域表对非法值的判定必须一致（都拒绝）。"""
    from src.tools.step3_redundant_feature_filtering import _normalize_polarity

    with pytest.raises(ValueError):
        _normalize_polarity(bad)
    with pytest.raises(ValueError):
        normalize_param("redundant_feature_filtering_camera", "polarity", bad)


# ═══════════════════════════════════════════════════════════════════════════════
# 5. 覆盖守卫：有默认值的字符串型枚举参数必须进表
# ═══════════════════════════════════════════════════════════════════════════════

# 有字符串默认值但**不是**值域参数（路径 / 文件名 / 模式 / 标识），无需入表。
_NON_DOMAIN_PARAMS = {
    "input_dir", "output_dir", "file_pattern", "blank_pattern", "input_mgf",
    "input_feature_table", "metadata_csv", "reference_path", "targets_csv",
    "raw_data_dir", "config_csv", "openms_path", "annotation_csv",
    "id_mapping_csv", "mass2motifs_csv", "network_edges_csv", "network_nodes_csv",
    "spectra_motif_scores_csv", "differential_csv", "input_filename",
    "output_filename", "annotation_col", "species", "qc_tag", "blank_tag",
    "qc_column", "batch_column", "group_column", "injection_column",
    "ionization",
}


def test_known_silent_branch_params_are_covered():
    """本次审计确认的"非法值静默走错分支"参数必须在表内。

    这些参数比 polarity 更危险：R/Python 侧遇到非法值不报错，而是落到 else 分支
    继续算，产出看似正常但语义错误的结果。
    """
    required = {
        "data_preprocessing_pitracer": ["calibration_mode", "tolerance_mode", "peak_detector"],
        "data_preprocessing_mzmine": ["workflow", "mass_detector", "export_ms2_format"],
        "redundant_feature_filtering_ramclust": [
            "collapse_method", "cor_method", "linkage_method", "normalize_method",
        ],
        "enrichment_analysis_mummichog": ["adducts", "modeling"],
        "library_match_ms2deepscore": ["ion_mode"],
        "library_match_blink": ["ion_mode"],
    }
    missing = [
        f"{tool}.{param}"
        for tool, params in required.items()
        for param in params
        if lookup_domain(tool, param) is None
    ]
    assert not missing, f"以下高风险参数未进值域表: {missing}"


def test_padj_method_covered_across_enrichment_tools():
    """padj_method 透传给 R p.adjust，所有相关工具都应有同一份值域。"""
    for tool in (
        "kegg_compound_enrichment", "pathway_analysis_kegg", "pathway_analysis_hmdb",
        "pathway_analysis_reactome", "pathway_analysis_biocyc",
        "enrichment_analysis_gsea", "enrichment_analysis_chemrich",
        "enrichment_analysis_mummichog",
    ):
        assert lookup_domain(tool, "padj_method") is not None, tool


def test_domain_entries_are_wellformed():
    """枚举须有非空 allowed；数值范围须完整且默认值在范围内。"""
    problems = []
    for param, domain in COMMON_PARAM_DOMAINS.items():
        if not domain.get("allowed"):
            problems.append(f"COMMON.{param}: allowed 为空")
        if not isinstance(domain.get("aliases", {}), dict):
            problems.append(f"COMMON.{param}: aliases 非 dict")
    for tool, params in TOOL_PARAM_DOMAINS.items():
        for param, domain in params.items():
            if domain is None:
                problems.append(f"{tool}.{param}: 域为 None")
                continue
            if "allowed" not in domain and {"min", "max"} <= domain.keys():
                assert isinstance(domain["min"], (int, float)), (tool, param, domain)
                assert isinstance(domain["max"], (int, float)), (tool, param, domain)
                assert domain["min"] <= domain["max"], (tool, param, domain)
                if "default" in domain:
                    assert domain["min"] <= domain["default"] <= domain["max"], (tool, param, domain)
                continue
            if not domain.get("allowed"):
                problems.append(f"{tool}.{param}: allowed 为空")
            if not isinstance(domain.get("aliases", {}), dict):
                problems.append(f"{tool}.{param}: aliases 非 dict")
            # 别名不得指向 allowed 之外的值（否则归一化后仍是非法值）
            allowed = set(domain.get("allowed") or ())
            for alias, target in (domain.get("aliases") or {}).items():
                if target not in allowed:
                    problems.append(f"{tool}.{param}: 别名 {alias!r} → {target!r} 不在 allowed 内")
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("alias", ["and", "total", "topk", "global"])
def test_top_k_mode_aliases_normalize_to_mutual(alias):
    """FBMN 的 top_k_mode：'and' 是工具认可的同义写法；total/topk/global 是 LLM 的
    口语化写法，语义最接近官方 MUTUAL（默认），归一到 mutual 而不中断流程。

    2026-09-17 端到端验收实测：LLM 写 'total'，工具抛
    "top_k_mode 必须是 'mutual'/'and' 或 'or'，收到: 'total'"，第 8 步失败。
    """
    assert normalize_param("molecular_networking_fbmn", "top_k_mode", alias) == "mutual"
    assert normalize_param("molecular_networking_gnps", "top_k_mode", alias) == "mutual"


def test_top_k_mode_or_is_preserved():
    """显式的 'or'（旧实现语义逃生门）必须保留，不能被归一到 mutual。"""
    assert normalize_param("molecular_networking_fbmn", "top_k_mode", "or") == "or"


# ═══════════════════════════════════════════════════════════════════════════════
# 5. 参数类型门（MCP 注册表 schema 驱动）
# ═══════════════════════════════════════════════════════════════════════════════

_INT_SCHEMA = {"type": "integer", "default": 5, "title": "Multiple"}


@pytest.mark.parametrize(
    "value",
    [
        5,          # int
        5.0,        # 整数值 float（pydantic lax 接受）
        "5",        # 数值字符串
        "5.0",      # 数值字符串（pydantic 实测接受）
        True,       # bool 是 int 子类，pydantic 实测接受
    ],
)
def test_integer_schema_accepts_what_pydantic_accepts(value):
    """判据必须与 pydantic(lax) 对齐，否则会误拦本来能跑通的计划。"""
    assert check_value_type(_INT_SCHEMA, value, param="multiple") is None


@pytest.mark.parametrize(
    "value",
    [
        1.5,        # run_20260917_144141 现场值：FastMCP 抛 int_from_float
        None,
        "abc",
        "1.5",
        [5],
        {"a": 1},
        float("nan"),
    ],
)
def test_integer_schema_rejects_fractional_and_non_numeric(value):
    error = check_value_type(_INT_SCHEMA, value, param="multiple")
    assert error and "multiple" in error


def test_undeclared_types_are_not_judged():
    """未声明 integer/number/string 的参数不判定。"""
    for schema in ({}, None):
        assert check_value_type(schema, object(), param="x") is None
    assert check_value_type({"type": "array"}, object(), param="x") is not None


def test_optional_number_union_accepts_null():
    """svr_gamma 这类 `float | None` 联合：None 合法，非数值仍非法。"""
    union = {"anyOf": [{"type": "number"}, {"type": "null"}], "default": None, "title": "Svr Gamma"}
    assert check_value_type(union, None, param="svr_gamma") is None
    assert check_value_type(union, 0.01, param="svr_gamma") is None
    assert check_value_type(union, "abc", param="svr_gamma") is not None


def test_batch_check_reports_every_bad_value():
    schema = {"multiple": _INT_SCHEMA, "seed": {"type": "integer"}, "svr_c": {"type": "number"}}
    errors = check_params_against_schema(schema, {"multiple": 1.5, "seed": 123, "svr_c": 1000})
    assert len(errors) == 1 and "multiple" in errors[0]


def test_registry_integer_params_are_all_gated():
    """覆盖守卫：注册表里**全部** integer 参数都必须被通用类型门拦住小数值。

    这正是本次故障的通用修复面——123 个 integer 参数里只有 14 个进过值域表，
    靠人工登记不可持续；类型门由注册表 schema 驱动，不依赖白名单。
    """
    from src.tool_registry import get_tool_registry

    registry = get_tool_registry()
    missed = []
    for tool, info in registry.items():
        for name, schema in (info.get("params") or {}).items():
            if not isinstance(schema, dict) or schema.get("type") != "integer":
                continue
            if check_value_type(schema, 1.5, param=name) is None:
                missed.append(f"{tool}.{name}")
    assert not missed, f"以下 integer 参数未被类型门覆盖: {missed}"
