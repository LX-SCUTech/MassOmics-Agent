import asyncio
import ast
import importlib
import inspect
import json
import textwrap
from pathlib import Path

import pytest

from scripts.compat.paper_method_extractor_V4 import KEYWORDS, PIPELINE_STAGES
from src.tool_catalog import (
    CATALOG_ENTRIES,
    STAGE_DEFINITIONS,
    get_catalog_entry,
    get_module_method,
)
from src.tool_registry import get_tool_registry, reset_cache

PROJECT_ROOT = Path(__file__).resolve().parents[1]


# ═══════════════════════════════════════════════════════════════════════════════
# 独立期望清单：全部是手写的当前契约，**不**从 CATALOG_ENTRIES / STAGE_DEFINITIONS /
# 注册表反推，也不用运行输出去构造循环期望。当前目录的事实（已独立核实）：
# 29 条 catalog 条目、全部带 ``module``、support_status 全部 supported、无 unsupported；
# 正式 server 注册 29 个入口 = 2 + 3 + 3 + 12 + 4 + 5；旧 compat KEYWORDS/
# PIPELINE_STAGES 为空（没有 legacy 条目）。catalog keyword 与 MCP 注册名是两套
# 命名（00 转换前置 keyword 为 msconvert/ThermoRawFileParser），因此入口集合
# 使用手写映射 ``EXPECTED_CATALOG_MCP_TOOLS`` 而不是 keyword 集合。
# ═══════════════════════════════════════════════════════════════════════════════

#: 当前五模块 catalog 的 stage 列表（手写；与 catalog 的 stage 键逐项比较）。
#: 当前 28 条只用到其中 6 个 stage，其余 stage 仍保留定义（清单级检查，不按运行输出缩短）。
#: stage 名与注册分组标签（``REGISTERED_MODULE_TOOLS`` 的 ms_preprocessing/pre_statistics 等）
#: 是两套不同命名，本文件不把两者互相映射。
EXPECTED_STAGES = [
    "data_conversion",
    "feature_detection",
    "redundant_filtering",
    "isotope_analysis",
    "peak_alignment",
    "missing_value_imputation",
    "batch_correction",
    "matrix_normalization",
    "statistical_analysis",
    "differential_feature_extraction",
    "library_matching",
    "unknown_identification",
    "network_analysis",
    "enrichment_analysis",
    "pathway_analysis",
]

#: 旧兼容读取（``scripts.compat.paper_method_extractor_V4``）的当前公开形状。
#: 当前目录没有任何不带 ``module`` 的旧条目，因此旧视图必须完全为空。
EXPECTED_LEGACY_STAGE_KEYWORDS = {stage: [] for stage in EXPECTED_STAGES}
EXPECTED_KEYWORDS = []

#: 旧 66 工具时代的公开注册名，现在只作为 ``compatibility.py`` 的 Python 备份保留。
#: 除两个 00 转换前置外，都不再是正式 server 的公开 MCP 入口。
EXPECTED_COMPATIBILITY_BACKUP_TOOLS = {
    "convert_raw_to_mzml_OpenMS_FileConverter",
    "isotope_analysis_openms",
    "feature_filtering_and_missing_value_imputation_knn",
    "statistical_analysis_mixomics",
    "extract_differential_features",
    "spectral_annotation",
    "kegg_compound_enrichment",
    "molecular_networking_gnps",
    "molecular_networking_fbmn",
    "molecular_networking_ms2lda",
    "molecular_networking_molnetenhancer",
    "data_transformation_proteowizard",
    "data_transformation_proteowizard_batch",
    "peak_picking_openms",
    "feature_detection_openms",
    "peak_group_alignment_openms",
    "peak_detection_mzmine_gridmass",
    "peak_detection_mzmine_adap",
    "align_features_mzmine_joint_aligner",
    "deepmass_annotation",
    "redundant_feature_filtering_camera",
    "redundant_feature_filtering_ramclust",
    "redundant_feature_filtering_mzannotation",
    "redundant_feature_filtering_pipeline",
    "isotope_identification_isoxpress",
    "isotope_identification_tarmet",
    "isotope_identification_assayr",
    "peak_alignment_xcms_loess",
    "peak_alignment_xcms_obiwarp",
    "peak_alignment_xcms_loess_peakgroups",
    "peak_alignment_fft",
    "peak_alignment_dtw",
    "missing_value_imputation_missforest",
    "missing_value_imputation_bpca",
    "batch_effect_correction_waveica",
    "batch_effect_correction_metnormalizer",
    "batch_effect_correction_metabogroups",
    "statistical_analysis_metax",
    "statistical_analysis_sklearn",
    "statistical_analysis_dl",
    "enrichment_analysis_metaboanalyst",
    "enrichment_analysis_mummichog",
    "enrichment_analysis_gsea",
    # 05 ChemRICH 现行入口是 ``pathway_enrichment_chemrich``；旧名只是兼容备份。
    "enrichment_analysis_chemrich",
    "csu_ms2_annotation",
    "pathway_analysis_kegg",
    "pathway_analysis_hmdb",
    "pathway_analysis_reactome",
    "pathway_analysis_biocyc",
    "preprocess_feature_matrix",
    "normalize_quantitative_matrix",
    "statistical_analysis_simca",
    "statistical_analysis_metaboanalyst",
    "library_match_jaccard",
    "library_match_cosine",
    "library_match_spectral_entropy",
    "library_match_spec2vec",
    "library_match_ms2deepscore",
    "library_match_blink",
    "library_match_msbert",
    "sirius_annotation",
    "cfm_id_annotation",
    "csu_ms2_annotation",
    "metdna_annotation",
    "e_sgmn_annotation",
    "neims_annotation",
}

#: 从旧兼容包装**恢复为正式 MCP 前置**的入口：只有两个 00 转换前置。
#: 注意：它们有兼容包装函数（``*_tool`` 里的 ``_format_tool_result`` 调用），
#: 但**不属于**下方 66 个历史兼容备份名的清单；兼容模块里它们只是被
#: ``register_data_conversion`` 显式注册的两个当前前置。
EXPECTED_RESUSCITATED_LEGACY_TOOLS = {
    "convert_raw_to_mzml_msconvert",
    "convert_raw_to_mzml_ThermoRawFileParser",
}

#: catalog 条目 keyword → 当前正式 MCP 注册名。28 条恰好是一一对应。
#: keyword 与 MCP 名是两套命名：00 转换前置的 keyword 是 ``msconvert`` /
#: ``ThermoRawFileParser``，而正式入口是 ``convert_raw_to_mzml_*``；
#: 其余 keyword 与入口同名。``_tool_owner`` 与公开集合都按此手写映射校验。
EXPECTED_CATALOG_MCP_TOOLS = {
    "msconvert": "convert_raw_to_mzml_msconvert",
    "ThermoRawFileParser": "convert_raw_to_mzml_ThermoRawFileParser",
    "ms_preprocessing_xcms": "ms_preprocessing_xcms",
    "ms_preprocessing_mzmine": "ms_preprocessing_mzmine",
    "ms_preprocessing_openms": "ms_preprocessing_openms",
    "pre_statistics_general_pipeline": "pre_statistics_general_pipeline",
    "pre_statistics_qc_pipeline": "pre_statistics_qc_pipeline",
    "pre_statistics_batch_pipeline": "pre_statistics_batch_pipeline",
    "statistics_univariate_two_group": "statistics_univariate_two_group",
    "statistics_univariate_multi_group": "statistics_univariate_multi_group",
    "statistics_unsupervised_pca": "statistics_unsupervised_pca",
    "statistics_unsupervised_hca": "statistics_unsupervised_hca",
    "statistics_differential_selection": "statistics_differential_selection",
    "statistics_supervised_pls_da": "statistics_supervised_pls_da",
    "statistics_supervised_opls_da": "statistics_supervised_opls_da",
    "statistics_validation_plsda_fold": "statistics_validation_plsda_fold",
    "statistics_longitudinal_two_factor_anova": "statistics_longitudinal_two_factor_anova",
    "statistics_longitudinal_mixed_effects": "statistics_longitudinal_mixed_effects",
    "statistics_visualization_volcano": "statistics_visualization_volcano",
    "statistics_visualization_heatmap": "statistics_visualization_heatmap",
    "identification_annotation_consensus": "identification_annotation_consensus",
    "identification_gnps": "identification_gnps",
    "identification_sirius": "identification_sirius",
    "identification_cfmid": "identification_cfmid",
    "pathway_enrichment_gsea": "pathway_enrichment_gsea",
    "pathway_enrichment_mummichog": "pathway_enrichment_mummichog",
    "pathway_enrichment_topology": "pathway_enrichment_topology",
    "pathway_enrichment_network": "pathway_enrichment_network",
    "pathway_enrichment_ora": "pathway_enrichment_ora",
}

#: 每个 catalog 条目 keyword → 所属 stage（手写当前契约；顺序即 catalog 顺序）。
EXPECTED_CATALOG_ENTRIES = {
    # 00 转换前置。
    "msconvert": "data_conversion",
    "ThermoRawFileParser": "data_conversion",
    # 01 完整软件预处理。
    "ms_preprocessing_xcms": "feature_detection",
    "ms_preprocessing_mzmine": "feature_detection",
    "ms_preprocessing_openms": "feature_detection",
    # 02 预统计（当前 catalog 把 02 归入 statistical_analysis stage）。
    "pre_statistics_general_pipeline": "statistical_analysis",
    "pre_statistics_qc_pipeline": "statistical_analysis",
    "pre_statistics_batch_pipeline": "statistical_analysis",
    # 03 统计。
    "statistics_univariate_two_group": "statistical_analysis",
    "statistics_univariate_multi_group": "statistical_analysis",
    "statistics_unsupervised_pca": "statistical_analysis",
    "statistics_unsupervised_hca": "statistical_analysis",
    "statistics_differential_selection": "differential_feature_extraction",
    "statistics_supervised_pls_da": "statistical_analysis",
    "statistics_supervised_opls_da": "statistical_analysis",
    "statistics_validation_plsda_fold": "statistical_analysis",
    "statistics_longitudinal_two_factor_anova": "statistical_analysis",
    "statistics_longitudinal_mixed_effects": "statistical_analysis",
    "statistics_visualization_volcano": "statistical_analysis",
    "statistics_visualization_heatmap": "statistical_analysis",
    # 04 鉴定。
    "identification_annotation_consensus": "library_matching",
    "identification_gnps": "library_matching",
    "identification_sirius": "library_matching",
    "identification_cfmid": "library_matching",
    # 05 富集 / 通路。
    "pathway_enrichment_gsea": "enrichment_analysis",
    "pathway_enrichment_mummichog": "enrichment_analysis",
    "pathway_enrichment_topology": "enrichment_analysis",
    "pathway_enrichment_network": "enrichment_analysis",
    "pathway_enrichment_ora": "enrichment_analysis",
}

#: 正式 server（``src.mcp_server.server.mcp``）公开注册契约：29 = 2 + 3 + 3 + 12 + 4 + 5。
EXPECTED_SERVER_GROUPS = {
    "data_conversion": [
        "convert_raw_to_mzml_msconvert",
        "convert_raw_to_mzml_ThermoRawFileParser",
    ],
    "ms_preprocessing": [
        "ms_preprocessing_xcms",
        "ms_preprocessing_mzmine",
        "ms_preprocessing_openms",
    ],
    "pre_statistics": [
        "pre_statistics_qc_pipeline",
        "pre_statistics_general_pipeline",
        "pre_statistics_batch_pipeline",
    ],
    "statistics": [
        "statistics_univariate_two_group",
        "statistics_univariate_multi_group",
        "statistics_unsupervised_pca",
        "statistics_unsupervised_hca",
        "statistics_differential_selection",
        "statistics_supervised_pls_da",
        "statistics_supervised_opls_da",
        "statistics_validation_plsda_fold",
        "statistics_longitudinal_two_factor_anova",
        "statistics_longitudinal_mixed_effects",
        "statistics_visualization_volcano",
        "statistics_visualization_heatmap",
    ],
    "identification": [
        "identification_gnps",
        "identification_sirius",
        "identification_cfmid",
        "identification_annotation_consensus",
    ],
    "pathway_enrichment": [
        "pathway_enrichment_ora",
        "pathway_enrichment_gsea",
        "pathway_enrichment_mummichog",
        "pathway_enrichment_topology",
        "pathway_enrichment_network",
    ],
}
EXPECTED_PUBLIC_TOOLS = {
    name for names in EXPECTED_SERVER_GROUPS.values() for name in names
}
#: ``EXPECTED_CATALOG_MCP_TOOLS`` 的 value 端（catalog 声明的 MCP 名），
#: 不是 key 端（catalog keyword）。只有入口集合才与公开注册集合比较。
EXPECTED_CATALOG_MCP_NAMES = set(EXPECTED_CATALOG_MCP_TOOLS.values())
EXPECTED_CATALOG_SIZE = 29

#: 公开入口 → catalog 条目 keyword（由两组手写契约交叉得到，不读取 CATALOG_ENTRIES）。
EXPECTED_TOOL_OWNERS = {
    tool: keyword for keyword, tool in EXPECTED_CATALOG_MCP_TOOLS.items()
}

#: catalog 中允许声明的实现文件：正式工具实现目录或注册门面模块。
EXPECTED_IMPLEMENTATION_ROOTS = ("src/tools/", "src/mcp_server/registrations/")


def _tool_owner(name):
    # 唯一归属按手写契约定位，再回到 catalog 中核对唯一的 ``mcp_tools`` 声明。
    keyword = EXPECTED_TOOL_OWNERS[name]
    owners = [entry for entry in CATALOG_ENTRIES if name in entry["mcp_tools"]]
    assert len(owners) == 1, (name, [entry["keyword"] for entry in owners])
    assert owners[0]["keyword"] == keyword, (name, owners[0]["keyword"], keyword)
    assert owners[0]["mcp_tools"] == [name], (name, owners[0]["mcp_tools"])
    # keyword 与入口名的区分：除两个转换前置外 keyword 恰等于入口名，
    # 转换前置的 keyword 不得被误当作 MCP 入口。
    if name in EXPECTED_RESUSCITATED_LEGACY_TOOLS:
        assert keyword != name, name
        assert keyword not in EXPECTED_PUBLIC_TOOLS, keyword
        # 转换前置虽然在兼容模块有格式化包装，但不是历史备份名。
        assert name not in EXPECTED_COMPATIBILITY_BACKUP_TOOLS, name
    else:
        assert keyword == name, (name, keyword)
    return owners[0]


def _call_tool(name):
    """返回正式 FastMCP 实例注册的入口函数（旧兼容函数不是 MCP 入口）。"""
    from src.mcp_server.server import mcp

    return mcp._tool_manager._tools[name].fn


def _parse_registration_module(relative_path):
    source_path = PROJECT_ROOT / relative_path
    return ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))


def _registration_modules_value(tree):
    """返回 ``REGISTRATION_MODULES`` 的 AST 值节点，同时识别 Assign 与 AnnAssign。

    当前 ``registrations/__init__.py`` 使用带注解的模块级赋值
    ``REGISTRATION_MODULES: tuple[tuple[str, Callable[...]], ...] = (...)``；
    只识别 ``ast.Assign`` 会漏掉它。模块级只允许出现一次声明。
    """
    declarations = []
    for statement in tree.body:
        targets = []
        if isinstance(statement, ast.Assign):
            targets = statement.targets
        elif isinstance(statement, ast.AnnAssign):
            targets = [statement.target]
        for target in targets:
            if isinstance(target, ast.Name) and target.id == "REGISTRATION_MODULES":
                assert statement.value is not None, "REGISTRATION_MODULES must have a value"
                declarations.append(statement.value)
    assert len(declarations) == 1, f"expected one REGISTRATION_MODULES declaration, got {len(declarations)}"
    return declarations[0]


def _registration_pairs(value):
    """把 ``((label, register), ...)`` 或 ``((label, register, ...), ...)`` 解析成 ``(label, callable_name)``。

    每项必须是非空 tuple，前置元素为字符串标签，第一个 ``ast.Name`` 是注册函数名；
    其余元素（如 ``lambda`` 包装）只允许存在，不参与标签提取。
    """
    assert isinstance(value, (ast.Tuple, ast.List)), type(value).__name__
    pairs = []
    for index, element in enumerate(value.elts):
        assert isinstance(element, ast.Tuple), (index, type(element).__name__)
        assert len(element.elts) >= 2, (index, "registration tuples need label and callable")
        label, *_rest = element.elts
        assert isinstance(label, ast.Constant) and isinstance(label.value, str), (index, label)
        functions = [node for node in _rest if isinstance(node, ast.Name)]
        assert functions, (index, "registration tuple needs a callable name")
        pairs.append((label.value, functions[0].id))
    return pairs


def _function_references(function):
    """静态收集函数体内引用的名字（``Name`` 与 ``Attribute`` 尾名）。

    用于判断入口/宿主包装器是否把调用委托给 catalog 声明的 producer
    （例如 ``run``、``run_qc_pipeline``、或门面内部的 impl 调用）。
    """
    source = inspect.getsource(function)
    tree = ast.parse(textwrap.dedent(source))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    return names


def _relative_source_path(function):
    return Path(inspect.getsourcefile(function)).resolve().relative_to(PROJECT_ROOT).as_posix()


def _assert_registration_delegates_to_producer(name, registered_fn, producer, method):
    """核对 FastMCP 注册入口与 catalog producer 的真实前门关系（不要求对象同一）。

    依据 catalog 的 ``module_methods`` 声明路径，两种真实关系任一成立即可：

    - 直接注册：注册对象就是声明的 producer（``src/tools`` 实现被直接注册）；
    - 注册门面/宿主包装：注册对象来自 ``src/mcp_server/registrations/``，且函数体
      引用声明的 producer callable（如 pre_statistics 宿主包装调用
      ``run_qc_pipeline``，frontdoors 门面调用对应实现）。
    """
    declared_file = method["file"]
    declared_callable = method["callable"]
    registered_file = _relative_source_path(registered_fn)
    if registered_fn is producer:
        assert registered_file == declared_file, (name, registered_file, declared_file)
        return
    # 注册包装器必须是注册门面模块中的函数，而不是任意其他文件里的同名函数。
    assert registered_file.startswith("src/mcp_server/registrations/"), (name, registered_file)
    assert registered_file.endswith(".py"), (name, registered_file)
    # 包装器必须真实委托给 catalog 声明的 producer（静态引用即可，允许经宿主包装）。
    assert declared_callable in _function_references(registered_fn), (
        name, declared_callable, registered_file,
    )


def _compatibility_wrapper_names(tree):
    """兼容模块中历史包装函数会返回 ``_format_tool_result("<旧工具名>", ...)``。"""
    names = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id == "_format_tool_result"):
            continue
        if not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            names.append(first.value)
    return names


def _compatibility_registration_names(tree):
    """Read the legacy names returned by register_compatibility, before deduplication."""
    declarations = [node for node in tree.body
                   if isinstance(node, ast.FunctionDef) and node.name == "register_compatibility"]
    assert len(declarations) == 1
    names = []
    for statement in declarations[0].body:
        if isinstance(statement, ast.Return) and isinstance(statement.value, (ast.List, ast.Tuple)):
            for element in statement.value.elts:
                assert isinstance(element, ast.Constant) and isinstance(element.value, str)
                names.append(element.value)
    assert names
    return names


# ═══════════════════════════════════════════════════════════════════════════════
# 语义 catalog：唯一性、stage 归属、旧兼容读取边界、当前公开入口明确集合
# ═══════════════════════════════════════════════════════════════════════════════


def test_handwritten_contract_lists_are_internally_consistent():
    # 手写契约彼此交叉校验：29 条 keyword ↔ 29 个 MCP 名 ↔ 29 个注册分组入口。
    assert len(EXPECTED_CATALOG_ENTRIES) == EXPECTED_CATALOG_SIZE == 29
    assert len(EXPECTED_CATALOG_MCP_TOOLS) == EXPECTED_CATALOG_SIZE
    # key 是 catalog keyword，value 是 MCP 名。
    assert set(EXPECTED_CATALOG_ENTRIES) == set(EXPECTED_CATALOG_MCP_TOOLS)
    assert len(EXPECTED_CATALOG_MCP_NAMES) == EXPECTED_CATALOG_SIZE
    assert len(EXPECTED_TOOL_OWNERS) == EXPECTED_CATALOG_SIZE
    assert set(EXPECTED_TOOL_OWNERS) == EXPECTED_PUBLIC_TOOLS
    # 与公开集合比较的是 MCP 名集合（value 端），不是 keyword 集合（key 端）。
    assert EXPECTED_CATALOG_MCP_NAMES == EXPECTED_PUBLIC_TOOLS
    assert set(EXPECTED_CATALOG_MCP_TOOLS) != EXPECTED_PUBLIC_TOOLS
    # 65 个唯一历史兼容备份名：纯历史包装，既不是公开入口，也不含两个转换前置；
    # 两个转换前置是另行显式恢复的正式前置。
    assert len(EXPECTED_COMPATIBILITY_BACKUP_TOOLS) == 65
    assert len(EXPECTED_COMPATIBILITY_BACKUP_TOOLS | EXPECTED_RESUSCITATED_LEGACY_TOOLS) == 67
    assert "csu_ms2_annotation" in EXPECTED_COMPATIBILITY_BACKUP_TOOLS
    assert EXPECTED_RESUSCITATED_LEGACY_TOOLS.isdisjoint(
        EXPECTED_COMPATIBILITY_BACKUP_TOOLS
    )
    assert (EXPECTED_CATALOG_MCP_NAMES - EXPECTED_RESUSCITATED_LEGACY_TOOLS).isdisjoint(
        EXPECTED_COMPATIBILITY_BACKUP_TOOLS
    )
    assert EXPECTED_COMPATIBILITY_BACKUP_TOOLS.isdisjoint(EXPECTED_PUBLIC_TOOLS)
    # keyword 与 MCP 名确实是两套命名（只有两个转换前置不同名）。
    assert {
        keyword for keyword, tool in EXPECTED_CATALOG_MCP_TOOLS.items() if keyword != tool
    } == {"msconvert", "ThermoRawFileParser"}


def test_mzmine_ms2_requires_explicit_official_workflow():
    from src.type_planner import output_artifacts
    from plan.type_repair import _params_enabling_conditional_outputs

    # 旧的步骤级 ``MZMine-Pipeline`` 条目已退役，其 export_ms2 条件现由 01 完整
    # MZmine 前置入口（``ms_preprocessing_mzmine``）承接；条件语义必须保持不变。
    entry = get_catalog_entry("feature_detection", "ms_preprocessing_mzmine")
    assert entry["keyword"] == "ms_preprocessing_mzmine"
    assert entry["mcp_tools"] == ["ms_preprocessing_mzmine"]
    for params in ({"export_ms2": True}, {"workflow": "legacy", "export_ms2": True}):
        assert "mgf_file" not in output_artifacts(entry, params)
        assert _params_enabling_conditional_outputs(
            entry, params, {"mzml_directory"},
            [{"artifact_type": "mgf_file", "step": 2, "tool": "FBMN"}],
        ) is None
    # The current B catalog declares this public producer's output as a feature
    # table only. Its underlying implementation may have conditional MS2 output,
    # but A must not infer an undeclared MCP output artifact.
    assert "mgf_file" not in output_artifacts(entry, {"workflow": "official", "export_ms2": True})


def test_catalog_stages_match_current_five_module_contract():
    assert list(STAGE_DEFINITIONS) == EXPECTED_STAGES
    for stage, definition in STAGE_DEFINITIONS.items():
        assert set(definition) == {"name_cn", "name_en", "mandatory", "mcp_category"}
        assert isinstance(definition["mandatory"], bool)
        assert definition["mcp_category"]


def test_catalog_has_exactly_the_current_28_module_entries():
    # 当前 28 个条目全部带 module 元数据；少数 compatibility 名称保留旧 keyword。
    assert len(CATALOG_ENTRIES) == EXPECTED_CATALOG_SIZE == 29
    assert [entry["keyword"] for entry in CATALOG_ENTRIES] == list(EXPECTED_CATALOG_ENTRIES)
    assert {
        entry["keyword"]: entry["stage"] for entry in CATALOG_ENTRIES
    } == EXPECTED_CATALOG_ENTRIES
    for entry in CATALOG_ENTRIES:
        assert "module" in entry, entry["keyword"]
        assert len(entry["mcp_tools"]) == 1, entry["keyword"]
        assert entry["mcp_tools"][0] == EXPECTED_CATALOG_MCP_TOOLS[entry["keyword"]], entry["keyword"]
    assert {name for entry in CATALOG_ENTRIES for name in entry["mcp_tools"]} == EXPECTED_PUBLIC_TOOLS


def test_legacy_compat_views_are_empty_and_do_not_restore_old_tools():
    legacy = [entry for entry in CATALOG_ENTRIES if "module" not in entry]
    assert legacy == []

    # 旧兼容读取（脚本侧 KEYWORDS / PIPELINE_STAGES）看不到任何旧条目。
    # 这里只断言 stage 集合本身（空清单 + 与 catalog 的 stage 集合一致），
    # 不对 ``PIPELINE_STAGES`` 的条目形状做假设。
    assert KEYWORDS == EXPECTED_KEYWORDS == []
    assert set(PIPELINE_STAGES) == set(STAGE_DEFINITIONS) == set(EXPECTED_STAGES)
    assert {
        stage: definition.get("keywords") for stage, definition in PIPELINE_STAGES.items()
    } == EXPECTED_LEGACY_STAGE_KEYWORDS
    for definition in PIPELINE_STAGES.values():
        assert not definition.get("keywords")

    # 已退役的旧关键字（含旧 MZmine 步骤名、旧 unsupported stub 与旧 05 ChemRICH 名）
    # 一个都不出现在任何公开视图里。
    for retired in ("MZMine-Pipeline", "MZMine-GirdMass", "MZMine-ADAP", "XCMS-Centwave",
                    "ChemRICH", "MS-Finder", "MetDNA", "E-SGMN", "NEIMS"):
        assert retired not in KEYWORDS
        assert retired not in EXPECTED_PUBLIC_TOOLS
        assert retired not in EXPECTED_CATALOG_ENTRIES
        assert retired not in EXPECTED_CATALOG_MCP_TOOLS
        assert retired not in EXPECTED_CATALOG_MCP_NAMES
        for definition in PIPELINE_STAGES.values():
            assert retired not in (definition.get("keywords") or [])
        # 旧关键字在任何 stage 下都不能再被解析成条目（别名/注册名也不行）。
        with pytest.raises(KeyError):
            get_catalog_entry("feature_detection", retired)


def test_catalog_keywords_and_aliases_are_unique_pairs():
    pairs = [(entry["stage"], entry["keyword"]) for entry in CATALOG_ENTRIES]
    assert len(pairs) == len(set(pairs))
    assert len({entry["keyword"] for entry in CATALOG_ENTRIES}) == len(CATALOG_ENTRIES)
    for entry in CATALOG_ENTRIES:
        assert len(entry["aliases"]) == len(set(entry["aliases"]))
        assert len(entry["mcp_tools"]) == len(set(entry["mcp_tools"]))
        assert entry["mcp_tools"]


def test_every_catalog_entry_has_exactly_one_stage_matching_the_manifest():
    classified = {
        entry["keyword"]: entry["stage"] for entry in CATALOG_ENTRIES
    }
    assert classified == EXPECTED_CATALOG_ENTRIES
    # 每个条目的 stage 都是已声明的 stage，且每个条目只出现一次。
    assert len(classified) == len(CATALOG_ENTRIES) == EXPECTED_CATALOG_SIZE
    assert set(classified.values()) <= set(EXPECTED_STAGES)
    # stage 归属与注册分组标签是两套命名；这里只断言 catalog 侧的手写清单。
    assert set(EXPECTED_CATALOG_ENTRIES.values()) <= set(EXPECTED_STAGES)


def test_unsupported_entries_are_exactly_none():
    unsupported = [
        entry for entry in CATALOG_ENTRIES if entry["support_status"] == "unsupported"
    ]
    assert unsupported == []
    for entry in CATALOG_ENTRIES:
        assert entry["support_status"] == "supported", entry["keyword"]
        # 不再存在无注册入口的空壳条目（旧 unsupported stub 不会回来）。
        assert entry["mcp_tools"], entry["keyword"]
        assert get_catalog_entry(entry["stage"], entry["keyword"])["mcp_tools"], entry["keyword"]


def test_supported_mappings_match_live_registry_and_category():
    reset_cache()
    registry = get_tool_registry()

    for entry in CATALOG_ENTRIES:
        expected_category = STAGE_DEFINITIONS[entry["stage"]]["mcp_category"]
        assert entry["mcp_tools"], entry["keyword"]
        for tool_name in entry["mcp_tools"]:
            assert tool_name in registry, (entry["keyword"], tool_name)
            assert registry[tool_name]["category"] == expected_category
            assert entry["primary_input"]["parameter"] in registry[tool_name]["params"]
            assert entry["primary_output"]["parameter"] in registry[tool_name]["params"]
            if "required_parameters" in entry:
                assert set(entry["required_parameters"]) == set(registry[tool_name]["required"])


def test_catalog_does_not_copy_mcp_parameter_defaults():
    for entry in CATALOG_ENTRIES:
        assert "defaults" not in entry
        assert "parameters" not in entry
        for endpoint in [entry["primary_input"], entry["primary_output"]]:
            assert "default" not in endpoint


def test_catalog_entries_only_use_declared_fields():
    import src.tool_catalog as tool_catalog

    required = {
        "keyword", "stage", "aliases", "support_status", "mcp_tools",
        "primary_input", "primary_output",
    }
    # 允许字段直接取自当前 loader 的声明，避免测试清单落后于 schema 演进。
    loader_allowed = required | {
        "additional_inputs", "additional_outputs", "conditional_outputs",
        "input_dependent_outputs", "backend", "commercial_software", "limitations",
        "module_methods",
    } | set(tool_catalog._OPTIONAL_ENTRY_FIELDS)
    for entry in CATALOG_ENTRIES:
        # 未声明的字段（例如被恢复的旧 ``tool``/``mcp_name``）不得偷偷出现在条目里。
        assert required <= set(entry), entry.get("keyword")
        assert set(entry) <= loader_allowed, (entry.get("keyword"), set(entry) - loader_allowed)
        # 当前 28 条都声明模块实现，并带 ``module``；这些字段必须真的出现。
        # （``required_parameters``/``requires_external_runtime`` 是可选字段，
        #  缺省时由 loader 按默认语义解释，因此这里只在出现时校验类型。）
        for field in ("module", "module_methods", "entry_kind"):
            assert field in entry, (entry["keyword"], field)
        assert entry.get("entry_kind") == "module_method", entry.get("keyword")
        if "implementation_status" in entry:
            assert entry["implementation_status"] in {
                "implemented", "requires_external_runtime"
            }, entry.get("keyword")
        if "requires_external_runtime" in entry:
            assert isinstance(entry["requires_external_runtime"], bool), entry.get("keyword")
        if "required_parameters" in entry:
            assert isinstance(entry["required_parameters"], list), entry.get("keyword")
            assert len(entry["required_parameters"]) == len(set(entry["required_parameters"]))
        assert set(entry["module_methods"]) == set(entry["mcp_tools"]), entry.get("keyword")
        method = entry["module_methods"][entry["mcp_tools"][0]]
        assert set(method) == {"callable", "file"}, entry["keyword"]
        # 实现可位于正式工具目录，也可位于注册门面 ``frontdoors.py`` /
        # ``compatibility.py``（当前 7 条前置/门面入口如此声明）。
        assert method["file"].startswith(EXPECTED_IMPLEMENTATION_ROOTS), entry["keyword"]
        assert method["file"].endswith(".py"), entry["keyword"]
        assert (PROJECT_ROOT / method["file"]).is_file(), (entry["keyword"], method["file"])


# ═══════════════════════════════════════════════════════════════════════════════
# 正式 server 公开入口：明确集合、catalog 唯一归属、与真实 FastMCP 注册一致
# ═══════════════════════════════════════════════════════════════════════════════


def test_formal_server_registers_exactly_the_public_catalog_frontdoors():
    from src.mcp_server.server import REGISTERED_MODULE_TOOLS, mcp

    # 每组返回值与分组契约一致（顺序即装配顺序），总数固定为 29。
    assert REGISTERED_MODULE_TOOLS == EXPECTED_SERVER_GROUPS
    assert [len(names) for names in REGISTERED_MODULE_TOOLS.values()] == [2, 3, 3, 12, 4, 5]
    assert sum(len(names) for names in REGISTERED_MODULE_TOOLS.values()) == 29

    registered = set(mcp._tool_manager._tools)
    assert registered == EXPECTED_PUBLIC_TOOLS
    assert len(registered) == EXPECTED_CATALOG_SIZE

    # 旧兼容 MCP 入口名不得被恢复注册：66 个历史备份名一个都不出现在正式 server；
    # 两个转换前置是显式恢复的正式前置，不属于这批历史备份。
    exposed_legacy = registered & EXPECTED_COMPATIBILITY_BACKUP_TOOLS
    assert exposed_legacy == set()
    assert EXPECTED_RESUSCITATED_LEGACY_TOOLS.isdisjoint(EXPECTED_COMPATIBILITY_BACKUP_TOOLS)
    assert EXPECTED_RESUSCITATED_LEGACY_TOOLS == set(EXPECTED_SERVER_GROUPS["data_conversion"])
    assert EXPECTED_RESUSCITATED_LEGACY_TOOLS <= registered

    # 每个公开入口在 catalog 中恰好由一个条目声明（无隐式新增、无重复归属）。
    for name in EXPECTED_PUBLIC_TOOLS:
        entry = _tool_owner(name)
        assert entry["support_status"] == "supported", name
        assert entry["stage"] == EXPECTED_CATALOG_ENTRIES[entry["keyword"]], name
        # 注册分组顺序与 catalog 无关；只要求每个入口恰好出现在一个注册分组。
        assert sum(name in names for names in EXPECTED_SERVER_GROUPS.values()) == 1, name


def test_registration_groups_match_the_contract_in_assembly_order():
    from src.mcp_server.registrations import REGISTRATION_MODULES

    assert [label for label, _ in REGISTRATION_MODULES] == list(EXPECTED_SERVER_GROUPS)
    assert all(callable(register) for _, register in REGISTRATION_MODULES)
    assert all(register.__name__ != "register_compatibility" for _, register in REGISTRATION_MODULES)
    assert EXPECTED_RESUSCITATED_LEGACY_TOOLS == set(EXPECTED_SERVER_GROUPS["data_conversion"])


def test_registration_modules_structure_is_explicitly_declared():
    # ``REGISTRATION_MODULES`` 当前以带注解的元组常量声明；结构检查必须能从
    # Assign 与 AnnAssign 两种形式读取同一份显式装配清单。
    tree = _parse_registration_module("src/mcp_server/registrations/__init__.py")
    pairs = _registration_pairs(_registration_modules_value(tree))
    assert [label for label, _ in pairs] == list(EXPECTED_SERVER_GROUPS)
    # 组顺序中的 identification / pathway_enrichment 由组合注册函数装配
    # （前置 frontdoor 在前、组方法在后），不是直接 ``register_<label>``。
    assert dict(pairs) == {
        "data_conversion": "register_data_conversion",
        "ms_preprocessing": "register_preprocessing_frontdoors",
        "pre_statistics": "register_pre_statistics",
        "statistics": "register_statistics",
        "identification": "_identification",
        "pathway_enrichment": "_pathway",
    }


def test_only_the_two_conversion_presteps_are_resuscitated_legacy_tools():
    tree = _parse_registration_module("src/mcp_server/registrations/__init__.py")
    # 装配阶段列表显式启用各当前模块和受限 compatibility 前置；不启用
    # register_compatibility 的历史全量注册路径。
    register_names = {name for _, name in _registration_pairs(_registration_modules_value(tree))}
    # 历史全量兼容注册路径不得出现在装配清单的任何位置（含组合函数内部）；
    # 模块允许导入它作为 Python 备份，但不得调用它。
    assert "register_compatibility" not in register_names
    called_names = {
        node.func.id for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "register_compatibility" not in called_names

    resuscitation_tree = _parse_registration_module(
        "src/mcp_server/registrations/compatibility.py"
    )
    # 兼容模块中每个 ``_format_tool_result("<名字>", ...)`` 包装的精确集合：
    #   65 个唯一历史备份名 + 两个当前转换前置 = 67 个兼容文件中的格式化包装。
    # 两组成员互不相交，不能把转换前置重复计入「旧备份清单之外的额外覆盖」。
    wrappers = set(_compatibility_wrapper_names(resuscitation_tree))
    formatter_names = _compatibility_wrapper_names(resuscitation_tree)
    assert len(formatter_names) == len(wrappers), "duplicate _format_tool_result wrapper names"
    assert wrappers == EXPECTED_COMPATIBILITY_BACKUP_TOOLS | EXPECTED_RESUSCITATED_LEGACY_TOOLS
    assert wrappers & EXPECTED_COMPATIBILITY_BACKUP_TOOLS == EXPECTED_COMPATIBILITY_BACKUP_TOOLS
    assert wrappers & EXPECTED_RESUSCITATED_LEGACY_TOOLS == EXPECTED_RESUSCITATED_LEGACY_TOOLS
    assert len(wrappers) == 67
    assert len(formatter_names) == 67
    legacy_registered = _compatibility_registration_names(resuscitation_tree)
    assert len(set(legacy_registered)) == len(legacy_registered) == 67
    assert set(legacy_registered) == wrappers
    assert legacy_registered.count("csu_ms2_annotation") == 1

    # 被恢复的两个前置入口确实是兼容模块导出的可调用协程格式化包装。
    from src.mcp_server.registrations import compatibility

    for name in EXPECTED_RESUSCITATED_LEGACY_TOOLS:
        wrapper = getattr(compatibility, name + "_tool")
        assert inspect.iscoroutinefunction(wrapper), name
    # 两个转换前置是公开正式前置，因此 FastMCP 注册的可调用对象就是该兼容包装；
    # 它们与 65 个唯一纯历史备份包装是两套不同的注册事实。
    assert wrappers & EXPECTED_PUBLIC_TOOLS == EXPECTED_RESUSCITATED_LEGACY_TOOLS
    assert (wrappers - EXPECTED_RESUSCITATED_LEGACY_TOOLS).isdisjoint(EXPECTED_PUBLIC_TOOLS)


def test_legacy_compatibility_wrappers_remain_importable_backups():
    from src.mcp_server.registrations import compatibility

    for name in EXPECTED_COMPATIBILITY_BACKUP_TOOLS:
        wrapper = getattr(compatibility, name + "_tool")
        assert callable(wrapper), name

    # 旧 66 工具名一个都不得被本测试再次注册或改名成新公开入口。
    for name in EXPECTED_COMPATIBILITY_BACKUP_TOOLS:
        assert name not in EXPECTED_PUBLIC_TOOLS
        assert name not in EXPECTED_CATALOG_ENTRIES
        assert name not in EXPECTED_CATALOG_MCP_NAMES
        assert name not in EXPECTED_CATALOG_MCP_TOOLS
        assert name not in EXPECTED_TOOL_OWNERS


def test_the_two_conversion_presteps_are_catalog_entries():
    from src.mcp_server.server import mcp

    registered = set(mcp._tool_manager._tools)
    for name in EXPECTED_SERVER_GROUPS["data_conversion"]:
        assert name in registered
        entry = _tool_owner(name)
        # 与其余 26 个入口一样，转换前置也是带 module 的 catalog 条目；
        # 其 keyword 是 ``msconvert`` / ``ThermoRawFileParser``，与入口名不同。
        assert "module" in entry
        assert entry["module"] == "00_data_conversion"
        assert entry["mcp_tools"] == [name]
        assert entry["keyword"] == {
            "convert_raw_to_mzml_msconvert": "msconvert",
            "convert_raw_to_mzml_ThermoRawFileParser": "ThermoRawFileParser",
        }[name]
        assert entry["stage"] == "data_conversion"
        assert entry["stage"] == EXPECTED_CATALOG_ENTRIES[entry["keyword"]]
        assert entry["support_status"] == "supported"


# ═══════════════════════════════════════════════════════════════════════════════
# 五模块（00/01/02/03/04/05）条目：目录与真实注册一致、callable 一致、
# 返回结构化结果、不覆盖文件、不声明外部运行时已可用。
# 测试只用纯 Python 方法，不调用外部后端。
# ═══════════════════════════════════════════════════════════════════════════════


def test_catalog_entries_cover_exactly_the_server_frontdoors():
    entry_keywords = [entry["keyword"] for entry in CATALOG_ENTRIES]
    entry_tools = [name for entry in CATALOG_ENTRIES for name in entry["mcp_tools"]]
    # 每个条目一个注册入口；catalog keyword 与 MCP 名保留各自语义。
    assert len(entry_keywords) == len(entry_tools) == EXPECTED_CATALOG_SIZE
    assert len(set(entry_tools)) == len(entry_tools)
    assert entry_keywords == list(EXPECTED_CATALOG_ENTRIES)
    # catalog keyword 与 MCP 名语义不同（00 转换前置即为例）：按手写映射逐条配对，
    # 不能把 keyword 集合当成入口集合。
    assert {entry["keyword"]: entry["mcp_tools"][0] for entry in CATALOG_ENTRIES} == (
        EXPECTED_CATALOG_MCP_TOOLS
    )
    assert set(entry_keywords) != EXPECTED_PUBLIC_TOOLS
    assert set(entry_tools) == EXPECTED_PUBLIC_TOOLS
    # 分组标签（``REGISTERED_MODULE_TOOLS``）与 catalog 的 stage 是两套命名，
    # 但两组都必须覆盖完全相同的 29 个入口。
    assert {name for names in EXPECTED_SERVER_GROUPS.values() for name in names} == set(entry_tools)


def test_catalog_entries_match_live_registry_and_importable_callables():
    from src import tool_catalog

    reset_cache()
    registry = get_tool_registry()
    for entry in CATALOG_ENTRIES:
        for name in entry["mcp_tools"]:
            assert name in registry, name
            assert entry["primary_input"]["parameter"] in registry[name]["params"]
            assert entry["primary_output"]["parameter"] in registry[name]["params"]
            assert set(entry["required_parameters"]) == set(registry[name]["required"])
            method = entry["module_methods"][name]
            # catalog ``module_methods`` 声明的是真实 producer callable，必须可导入。
            module = importlib.import_module(method["file"][:-3].replace("/", "."))
            producer = getattr(module, method["callable"])
            assert inspect.isfunction(producer), (name, method["callable"])
            # FastMCP 注册的是入口/宿主包装器（pre_statistics 注册包装、
            # frontdoors 门面、statistics 注册包装等）；它与 producer 允许不同，
            # 这里只核对一致性关系，不要求对象同一。
            registered_fn = _call_tool(name)
            assert inspect.isfunction(registered_fn), name
            _assert_registration_delegates_to_producer(name, registered_fn, producer, method)
        assert entry["stage"] in STAGE_DEFINITIONS
        assert tool_catalog.get_module_method(entry["mcp_tools"][0]) == entry["module_methods"][
            entry["mcp_tools"][0]
        ]


def test_every_public_frontdoor_is_callable_from_the_formal_server():
    from src.mcp_server.server import mcp

    tools = mcp._tool_manager._tools
    for name in EXPECTED_PUBLIC_TOOLS:
        assert name in tools, name
        assert callable(tools[name].fn), name


def _invoke_tool(name, **kwargs):
    result = _call_tool(name)(**kwargs)
    if inspect.isawaitable(result):
        return asyncio.run(result)
    return result


def test_two_group_registration_returns_structured_statistics():
    from scipy import stats

    table = {
        "columns": ["f1", "f2"],
        "rows": [[10.0, 1.0], [11.0, 2.0], [13.0, 1.5],
                 [1.0, 3.0], [1.5, 4.0], [0.5, 3.5]],
    }
    raw = _invoke_tool("statistics_univariate_two_group",
        table=table,
        feature_ids=["f1", "f2"],
        rows=["a", "a", "a", "b", "b", "b"],
        sample_ids=[f"s{i}" for i in range(6)],
        feature_namespace="unit:test",
        contrast_id="a_vs_b",
    )
    payload = json.loads(raw)

    assert payload["tool"] == "statistics_univariate_two_group"
    assert payload["external_runtime_claimed"] is False
    result = payload["result"]["table"]
    assert result["type"] == "table"
    assert result["columns"][:4] == ["feature_id", "statistic", "pvalue", "padj"]
    # 组 a 为 group1、组 b 为 group2；Welch t 方向为 group2 减 group1。
    expected = stats.ttest_ind([1.0, 1.5, 0.5], [10.0, 11.0, 13.0], equal_var=False)
    row = dict(zip(result["columns"], result["rows"][0]))
    assert row["feature_id"] == "f1"
    assert row["test_method"] == "welch_t"
    assert abs(row["statistic"] - expected.statistic) < 1e-12
    assert abs(row["pvalue"] - expected.pvalue) < 1e-12
    assert payload["meta"]["pls_called"] is False


def test_pca_registration_rejects_rescaling_a_scaled_view():
    with pytest.raises(ValueError, match="不得再次标度"):
        _invoke_tool("statistics_unsupervised_pca",
            table={"columns": ["f1", "f2"], "rows": [[1.0, 2.0], [2.0, 1.0], [3.0, 4.0]]},
            feature_ids=["f1", "f2"],
            view="scaled",
            scale="uv",
            feature_namespace="unit:test",
        )


def test_annotation_consensus_registration_preserves_scores_and_msi():
    candidates = [
        {"feature_id": "f1", "feature_namespace": "ns", "tool": "sirius",
         "InChIKey": "AAAAAAAAAAAAAA-BBBBBBBBBB-C", "score": 0.9, "msi_level": 2},
        {"feature_id": "f1", "feature_namespace": "ns", "tool": "gnps",
         "InChIKey": "AAAAAAAAAAAAAA-BBBBBBBBBB-C", "score": 7.5, "msi_level": 3},
    ]
    payload = json.loads(_invoke_tool("identification_annotation_consensus",
        candidates=candidates, tools=["sirius", "gnps"],
    ))

    result = payload["result"]
    long_table = result["candidates_long"]["table"]
    scores = [dict(zip(long_table["columns"], row))["score"] for row in long_table["rows"]]
    # 不同工具的原始分数分别保留，不跨工具平均；MSI 逐行原样携带。
    assert scores == [0.9, 7.5]
    assert result["msi_level"] == [2, 3]
    agreement = result["tool_agreement"]
    agreement_rows = [dict(zip(agreement["columns"], row)) for row in agreement["rows"]]
    assert agreement_rows and all(row["msi_changed_by_agreement"] is False for row in agreement_rows)
    assert payload["consensus_source"] == "src.annotation_contracts.build_annotation_consensus"


def test_registrations_refuse_to_create_or_reuse_run_directories(tmp_path):
    missing = tmp_path / "not-allocated"

    # ORA 前置在校验运行目录后才检查具体科学输入。
    with pytest.raises(FileNotFoundError, match="output_dir"):
        _invoke_tool("pathway_enrichment_ora",
            input_dir=str(tmp_path), output_dir=str(missing), backend="clusterprofiler",
            database="kegg",
        )
    assert not missing.exists()

    allocated = tmp_path / "allocated"
    allocated.mkdir()
    existing = allocated / "scores.csv"
    existing.write_text("x\n", encoding="utf-8")
    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        _invoke_tool("statistics_unsupervised_pca",
            table={"columns": ["f1", "f2"], "rows": [[1.0, 2.0], [2.0, 1.0], [3.0, 4.0]]},
            feature_ids=["f1", "f2"],
            view="linear",
            scale="none",
            feature_namespace="unit:test",
            output_dir=str(allocated),
            scores_csv="scores.csv",
        )
    assert existing.read_text(encoding="utf-8") == "x\n"
    # 拒绝覆盖后没有额外创建任何输出文件。
    assert sorted(path.name for path in allocated.iterdir()) == ["scores.csv"]


def test_runtime_identity_protects_the_registration_files():
    from src import runtime_identity

    protected = runtime_identity.protected_paths()
    assert any(path.endswith("src/mcp_server/registrations/statistics.py") for path in protected)
    assert any(path.endswith("src/mcp_server/server.py") for path in protected)
    assert protected == tuple(sorted(protected))
