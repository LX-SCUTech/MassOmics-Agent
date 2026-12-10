import importlib
import inspect
import json

import pandas as pd
import pytest

from src import runtime_identity
from src.annotation_contracts import (
    annotation_consensus,
    build_annotation_consensus,
    normalize_annotation_candidates,
)
from src.result_tables import (
    join_statistics_annotations,
    mapped_compound_universe,
    resolve_result_table,
    validate_result_table,
)
from src.table_contracts import validate_feature_keys
from src.tool_catalog import (
    CATALOG_ENTRIES,
    get_catalog_entry,
    get_implementation_status,
    get_module_entries,
    get_module_method,
    legacy_stage_keywords,
)


def test_feature_keys_preserve_leading_zero_and_require_namespace_identity():
    frame = pd.DataFrame({"feature_id": ["001", "002"], "value": [1.0, 2.0]})

    checked = validate_feature_keys(frame, namespace="xcms:run-a")

    assert checked.feature_id.tolist() == ["001", "002"]
    assert checked.feature_namespace.tolist() == ["xcms:run-a", "xcms:run-a"]
    with pytest.raises(ValueError, match="duplicate"):
        validate_feature_keys(pd.DataFrame({"feature_id": ["001", "001"]}), namespace="xcms:run-a")
    with pytest.raises(ValueError, match="namespace"):
        validate_feature_keys(frame)


def test_annotation_consensus_preserves_candidates_scores_and_does_not_upgrade_msi():
    candidates = pd.DataFrame({
        "feature_id": ["001", "001", "002"],
        "feature_namespace": ["xcms:run-a"] * 3,
        "tool": ["sirius", "gnps", "sirius"],
        "candidate_id": ["s-1", "g-1", "s-2"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C", "AAAAAAAAAAAAAA-BBBBBBBBBB-C", None],
        "score": [0.91, 7.2, 0.82],
        "msi_level": [2, 3, 2],
    })

    result = annotation_consensus(candidates)

    assert len(result.candidates) == 3
    assert result.candidates.score.tolist() == [0.91, 7.2, 0.82]
    assert result.candidates.msi_level.tolist() == [2, 3, 2]
    states = result.feature_consensus.set_index("feature_id").consensus_status.to_dict()
    assert states == {"001": "agreement", "002": "unresolved"}


def test_annotation_consensus_reports_conflicts_without_collapsing_candidates():
    candidates = pd.DataFrame({
        "feature_id": ["f1", "f1"], "feature_namespace": ["ns", "ns"],
        "tool": ["a", "b"], "InChIKey": [
            "AAAAAAAAAAAAAA-BBBBBBBBBB-C", "DDDDDDDDDDDDDD-EEEEEEEEEE-F"
        ], "score": [0.9, 0.8],
    })

    result = annotation_consensus(candidates)

    assert len(result.candidates) == 2
    assert result.feature_consensus.consensus_status.tolist() == ["conflict"]


def test_annotation_consensus_distinguishes_full_inchikeys_with_same_connectivity_block():
    candidates = pd.DataFrame({
        "feature_id": ["f1", "f1"], "feature_namespace": ["ns", "ns"],
        "tool": ["a", "b"],
        # The 14-character connectivity blocks match; stereochemical layers differ.
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C", "AAAAAAAAAAAAAA-CCCCCCCCCC-D"],
    })

    result = annotation_consensus(candidates)

    assert result.feature_consensus.consensus_status.tolist() == ["conflict"]


def test_mapped_compound_universe_rejects_truncated_inchikey_by_default():
    annotations = pd.DataFrame({
        "feature_namespace": ["ns"], "feature_id": ["f1"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB"],
    })

    with pytest.raises(ValueError, match="complete 27-character"):
        mapped_compound_universe(annotations, id_column="InChIKey")


def test_annotation_consensus_requires_complete_identity_for_agreement():
    candidates = pd.DataFrame({
        "feature_id": ["f1", "f1"], "feature_namespace": ["ns", "ns"],
        "tool": ["a", "b"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C", "AAAAAAAAAAAAAA-BBBBBBBBBB"],
    })

    result = annotation_consensus(candidates)

    assert result.feature_consensus.consensus_status.tolist() == ["unresolved"]


def test_same_tool_duplicate_candidates_do_not_create_tool_agreement():
    candidates = pd.DataFrame({
        "feature_id": ["f1", "f1"], "feature_namespace": ["ns", "ns"],
        "tool": ["sirius", "sirius"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C"] * 2,
    })

    result = annotation_consensus(candidates)

    assert len(result.candidates) == 2
    assert result.feature_consensus.consensus_status.tolist() == ["single_source"]


def test_candidate_normalization_keeps_long_rows_and_requires_identity_optionally():
    candidates = pd.DataFrame({
        "Feature": ["001", "001"], "Match": ["isomer A", "isomer B"],
        "CanonicalSMILES": ["C", "CC"], "score": [0.9, 0.8],
    })

    normalized = normalize_annotation_candidates(candidates, require_identity=True)

    assert normalized.feature_id.tolist() == ["001", "001"]
    assert normalized.compound_name.tolist() == ["isomer A", "isomer B"]
    assert normalized.smiles.tolist() == ["C", "CC"]
    assert normalized.score.tolist() == [0.9, 0.8]
    with pytest.raises(ValueError, match="require InChIKey"):
        normalize_annotation_candidates(pd.DataFrame({"feature_id": ["f1"]}), require_identity=True)
    with pytest.raises(ValueError, match="require InChIKey"):
        normalize_annotation_candidates(
            pd.DataFrame({"feature_id": ["f1"], "candidate_id": ["cand-1"]}),
            require_identity=True,
        )


def test_build_annotation_consensus_requires_distinct_named_tools():
    candidates = pd.DataFrame({
        "feature_id": ["f1", "f1", "f2"], "feature_namespace": ["ns"] * 3,
        "tool": ["sirius", "gnps", "sirius"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C"] * 3,
        "score": [0.8, 7.0, 0.4], "msi_level": [2, 3, 2],
    })

    result = build_annotation_consensus(candidates, tools=["sirius", "gnps"])

    assert len(result["candidates_long"]) == 3
    assert result["agreements"].feature_id.tolist() == ["f1"]
    assert result["conflicts"].empty
    assert result["candidates_long"].score.tolist() == [0.8, 7.0, 0.4]
    assert result["candidates_long"].msi_level.tolist() == [2, 3, 2]
    with pytest.raises(ValueError, match="outside the requested tools"):
        build_annotation_consensus(candidates, tools=["sirius"])


def test_requested_tool_without_candidate_does_not_create_agreement():
    candidates = pd.DataFrame({
        "feature_id": ["f1"], "feature_namespace": ["ns"],
        "tool": ["sirius"], "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C"],
    })

    # The caller requested a two-tool comparison, so silently returning a
    # single-source result would hide that one requested tool is absent.
    with pytest.raises(ValueError, match="requested tools"):
        build_annotation_consensus(candidates, tools=["sirius", "gnps"])


def test_annotation_consensus_rejects_case_insensitive_tool_provenance_conflict():
    candidates = pd.DataFrame({
        "feature_id": ["f1"], "feature_namespace": ["ns"],
        "Tool": ["sirius"], "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C"],
    })

    with pytest.raises(ValueError, match="conflicts"):
        annotation_consensus(candidates, tools=["gnps"])


def test_statistics_annotation_join_preserves_background_without_candidate_row_inflation():
    statistics = pd.DataFrame({
        "feature_namespace": ["ns", "ns", "ns"], "feature_id": ["f1", "f2", "f3"],
        "pvalue": [0.01, 0.2, 0.3], "log2fc": [1.0, 0.0, -1.0],
    })
    annotations = pd.DataFrame({
        "feature_namespace": ["ns", "ns", "ns", "ns"],
        "feature_id": ["f1", "f1", "f2", "outside"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C", "AAAAAAAAAAAAAA-BBBBBBBBBB-C", None, None],
        "kegg_id": ["C00001", "C00001", None, "C00002"], "tool": ["a", "b", "a", "a"],
    })

    result = join_statistics_annotations(statistics, annotations)

    assert len(result.full_background) == 3
    assert result.full_background.feature_id.tolist() == ["f1", "f2", "f3"]
    assert result.full_background.set_index("feature_id").annotation_status.to_dict() == {
        "f1": "annotated", "f2": "ambiguous", "f3": "unidentified"
    }
    assert len(result.candidate_annotations) == 3
    universe = mapped_compound_universe(result.candidate_annotations, id_column="kegg_id")
    assert universe.compound_id.tolist() == ["C00001"]
    assert len(result.candidate_annotations) == result.audit["n_candidate_rows"] == 3
    assert result.audit["n_background_features"] == 3
    assert result.audit["n_structurally_identified_features"] == 1
    assert result.audit["n_unmatched_annotation_rows"] == 1
    assert result.audit["n_unmapped_features"] == 2
    assert result.audit["n_mapped_compounds"] == 1
    assert result.audit["n_candidates_per_compound"] == {2: 1}
    assert result.audit["identity_key"] == "inchikey27"
    assert result.audit["candidate_rows_are_not_background_counts"] is True


def test_mapped_compound_universe_counts_same_compound_once_across_features():
    annotations = pd.DataFrame({
        "feature_namespace": ["ns", "ns", "ns"],
        "feature_id": ["f1", "f2", "f2"],
        "kegg_id": ["C00001", "C00001", "C00001"],
    })

    universe = mapped_compound_universe(annotations, id_column="kegg_id")

    assert universe.to_dict("records") == [
        {"feature_namespace": "ns", "compound_id": "C00001"}
    ]


def test_mapping_audit_uses_complete_inchikey_without_feature_count_inflation():
    statistics = pd.DataFrame({
        "feature_namespace": ["ns"] * 3, "feature_id": ["f1", "f2", "f3"],
    })
    identity = "AAAAAAAAAAAAAA-BBBBBBBBBB-C"
    annotations = pd.DataFrame({
        "feature_namespace": ["ns"] * 4,
        "feature_id": ["f1", "f1", "f2", "f3"],
        "InChIKey": [identity, identity, identity, None],
        "kegg_id": ["C00001"] * 4,
    })

    result = join_statistics_annotations(statistics, annotations)

    assert result.audit["identity_key"] == "inchikey27"
    assert result.audit["n_background_features"] == 3
    assert result.audit["n_candidate_rows"] == 4
    assert result.audit["n_mapped_compounds"] == 1
    assert result.audit["n_unmapped_features"] == 1
    assert result.audit["n_candidates_per_compound"] == {3: 1}
    assert result.audit["n_features_per_compound"] == {2: 1}
    universe = mapped_compound_universe(
        annotations, id_column="InChIKey", identity_key="inchikey27"
    )
    assert universe.compound_id.tolist() == [identity]


def test_join_marks_conflicting_exact_identities_without_collapsing_them():
    statistics = pd.DataFrame({"feature_namespace": ["ns"], "feature_id": ["f1"]})
    annotations = pd.DataFrame({
        "feature_namespace": ["ns", "ns"], "feature_id": ["f1", "f1"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C", "DDDDDDDDDDDDDD-EEEEEEEEEE-F"],
    })

    result = join_statistics_annotations(statistics, annotations)

    assert result.full_background.annotation_status.tolist() == ["conflict"]
    assert len(result.candidate_annotations) == 2


def test_join_rejects_cross_namespace_and_ambiguous_compound_mapping():
    statistics = pd.DataFrame({"feature_namespace": ["ns"], "feature_id": ["f1"]})
    annotations = pd.DataFrame({
        "feature_namespace": ["other"], "feature_id": ["f1"], "kegg_id": ["C00001"]
    })
    with pytest.raises(ValueError, match="namespace"):
        join_statistics_annotations(statistics, annotations)

    ambiguous = pd.DataFrame({
        "feature_namespace": ["ns", "ns"], "feature_id": ["f1", "f1"],
        "kegg_id": ["C00001", "C00002"],
    })
    with pytest.raises(ValueError, match="ambiguous"):
        mapped_compound_universe(ambiguous, id_column="kegg_id")

    cross_namespace = pd.DataFrame({
        "feature_namespace": ["ns-a", "ns-b"], "feature_id": ["f1", "f1"],
        "kegg_id": ["C00001", "C00001"],
    })
    with pytest.raises(ValueError, match="namespace"):
        mapped_compound_universe(cross_namespace, id_column="kegg_id")
    assert mapped_compound_universe(cross_namespace, id_column="kegg_id", namespace="ns-a").compound_id.tolist() == [
        "C00001"
    ]


def test_same_feature_id_in_distinct_namespaces_remains_two_background_features():
    statistics = pd.DataFrame({
        "feature_namespace": ["xcms:run-a", "xcms:run-b"],
        "feature_id": ["001", "001"],
    })
    annotations = pd.DataFrame({
        "feature_namespace": ["xcms:run-a"], "feature_id": ["001"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C"],
    })

    result = join_statistics_annotations(statistics, annotations)

    states = result.full_background.set_index("feature_namespace").annotation_status.to_dict()
    assert states == {"xcms:run-a": "annotated", "xcms:run-b": "unidentified"}
    assert result.audit["n_background_features"] == 2


def test_annotation_candidate_and_pathway_result_roles(tmp_path):
    candidate_path = tmp_path / "annotation_candidates.csv"
    pd.DataFrame({
        "feature_id": ["f1", "f1"],
        "InChIKey": ["AAAAAAAAAAAAAA-BBBBBBBBBB-C", "DDDDDDDDDDDDDD-EEEEEEEEEE-F"],
    }).to_csv(candidate_path, index=False)
    validate_result_table(candidate_path, "annotation_candidates")
    assert resolve_result_table(tmp_path, role="annotation_candidates") == str(candidate_path.resolve())

    empty_success = tmp_path / "pathway_enrichment_result.csv"
    pd.DataFrame({
        "pathway_id": [None], "pvalue": [None], "status": ["success"],
        "reason": ["no pathways met the declared threshold"],
    }).to_csv(empty_success, index=False)
    validate_result_table(empty_success, "pathway_result")
    assert resolve_result_table(tmp_path, role="pathway_result") == str(empty_success.resolve())


@pytest.mark.parametrize("identity_column", ["candidate_id", "ref_id"])
def test_annotation_candidates_role_rejects_nonchemical_ids_without_identity(tmp_path, identity_column):
    candidate_path = tmp_path / f"{identity_column}-only.csv"
    pd.DataFrame({
        "feature_id": ["f1"],
        identity_column: ["tool-row-17"],
    }).to_csv(candidate_path, index=False)

    with pytest.raises(ValueError, match="缺少结构或化合物标识"):
        validate_result_table(candidate_path, "annotation_candidates")

    nonempty_success = tmp_path / "pathway-success.csv"
    pd.DataFrame({
        "pathway_id": ["R-HSA-1430728", "R-HSA-196854"],
        "pvalue": [0.001, 0.02], "status": ["success", "success"],
        "reason": ["ORA completed", "ORA completed"],
    }).to_csv(nonempty_success, index=False)
    validate_result_table(nonempty_success, "pathway_result")

    blocked = tmp_path / "blocked.csv"
    pd.DataFrame({
        "pathway_id": [None], "pvalue": [None], "status": ["blocked"],
        "reason": ["Reactome mapping resource unavailable"],
    }).to_csv(blocked, index=False)
    validate_result_table(blocked, "pathway_result")

    missing_status = tmp_path / "missing-status.csv"
    pd.DataFrame({"pathway_id": [], "pvalue": []}).to_csv(missing_status, index=False)
    with pytest.raises(ValueError, match="状态与原因"):
        validate_result_table(missing_status, "pathway_result")

    unobservable_empty = tmp_path / "unobservable-empty.csv"
    pd.DataFrame(columns=["pathway_id", "pvalue", "status", "reason"]).to_csv(
        unobservable_empty, index=False
    )
    with pytest.raises(ValueError, match="无法区分无命中"):
        validate_result_table(unobservable_empty, "pathway_result")

    mixed_status = tmp_path / "mixed-status.csv"
    pd.DataFrame({
        "pathway_id": ["R-HSA-1", None], "pvalue": [0.01, None],
        "status": ["success", "blocked"], "reason": ["done", "missing resource"],
    }).to_csv(mixed_status, index=False)
    with pytest.raises(ValueError, match="不能混合多个 status"):
        validate_result_table(mixed_status, "pathway_result")

    invalid_status = tmp_path / "invalid-status.csv"
    pd.DataFrame({
        "pathway_id": [None], "pvalue": [None],
        "status": ["unknown"], "reason": ["unspecified"],
    }).to_csv(invalid_status, index=False)
    with pytest.raises(ValueError, match="status 必须是"):
        validate_result_table(invalid_status, "pathway_result")

    partial_success = tmp_path / "partial-success.csv"
    pd.DataFrame({
        "pathway_id": ["R-HSA-1", None], "pvalue": [0.01, 0.02],
        "status": ["success", "success"], "reason": ["done", "done"],
    }).to_csv(partial_success, index=False)
    with pytest.raises(ValueError, match="必须同时包含 pathway ID 和 pvalue"):
        validate_result_table(partial_success, "pathway_result")


# ═══════════════════════════════════════════════════════════════════════════════
# B 阶段 MCP 注册契约：单服务、名称唯一、签名与目录一致、运行保护。
# 只检查结构事实（注册、导入、签名、文件集合），不执行分析，也不声明
# R/CLI/模型/数据库已可用。
# ═══════════════════════════════════════════════════════════════════════════════

NEW_MODULE_TOOLS = {
    "ms_preprocessing": [
        "ms_preprocessing_xcms", "ms_preprocessing_mzmine", "ms_preprocessing_openms",
    ],
    "pre_statistics": [
        "pre_statistics_general_pipeline",
        "pre_statistics_qc_pipeline",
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
        "identification_annotation_consensus",
        "identification_gnps", "identification_sirius", "identification_cfmid",
    ],
    "pathway_enrichment": [
        "pathway_enrichment_gsea",
        "pathway_enrichment_mummichog",
        "pathway_enrichment_topology",
        "pathway_enrichment_network",
        "pathway_enrichment_ora",
    ],
}

#: 历史 76 个 MCP 名称；保留原 Python 导出与签名，不再公开注册。
LEGACY_TOOL_NAMES = (
    "lcms_source_signal_survey", "lcms_signal_diagnostics",
    "convert_raw_to_mzml_ThermoRawFileParser", "convert_raw_to_mzml_msconvert",
    "convert_raw_to_mzml_OpenMS_FileConverter", "isotope_analysis_openms",
    "data_preprocessing_xcms", "feature_filtering_and_missing_value_imputation_knn",
    "statistical_analysis_mixomics", "extract_differential_features", "spectral_annotation",
    "kegg_compound_enrichment", "molecular_networking_gnps", "molecular_networking_fbmn",
    "molecular_networking_ms2lda", "molecular_networking_molnetenhancer",
    "data_transformation_proteowizard", "data_transformation_proteowizard_batch",
    "peak_picking_openms", "feature_detection_openms", "peak_group_alignment_openms",
    "data_preprocessing_openms", "peak_detection_mzmine_gridmass",
    "peak_detection_mzmine_adap", "data_preprocessing_mzmine",
    "align_features_mzmine_joint_aligner", "deepmass_annotation", "data_preprocessing_kpic",
    "data_preprocessing_pitracer", "data_preprocessing_tracmass", "data_preprocessing_peakonly",
    "redundant_feature_filtering_camera", "redundant_feature_filtering_ramclust",
    "redundant_feature_filtering_mzannotation", "redundant_feature_filtering_pipeline",
    "isotope_identification_isoxpress", "isotope_identification_tarmet",
    "isotope_identification_assayr", "peak_alignment_xcms_loess",
    "peak_alignment_xcms_obiwarp", "peak_alignment_xcms_loess_peakgroups",
    "peak_alignment_fft", "peak_alignment_dtw", "missing_value_imputation_missforest",
    "missing_value_imputation_bpca", "batch_effect_correction_waveica",
    "batch_effect_correction_metnormalizer", "batch_effect_correction_metabogroups",
    "statistical_analysis_metax", "statistical_analysis_sklearn", "statistical_analysis_dl",
    "enrichment_analysis_metaboanalyst", "enrichment_analysis_mummichog",
    "enrichment_analysis_gsea", "enrichment_analysis_chemrich", "pathway_analysis_kegg",
    "pathway_analysis_hmdb", "pathway_analysis_reactome", "pathway_analysis_biocyc",
    "preprocess_feature_matrix", "normalize_quantitative_matrix", "statistical_analysis_simca",
    "statistical_analysis_metaboanalyst", "library_match_jaccard", "library_match_cosine",
    "library_match_spectral_entropy", "library_match_spec2vec", "library_match_ms2deepscore",
    "library_match_blink", "library_match_msbert", "sirius_annotation", "cfm_id_annotation",
    "csu_ms2_annotation", "metdna_annotation", "e_sgmn_annotation", "neims_annotation",
)


@pytest.fixture(scope="module")
def server_module():
    return importlib.import_module("src.mcp_server.server")


def _registered(server_module) -> dict:
    return dict(server_module.mcp._tool_manager._tools)


def _schema_names(tool) -> list[str]:
    return list((tool.parameters or {}).get("properties", {}))


def test_single_fastmcp_instance_registers_only_active_catalog_names_once(server_module):
    from mcp.server.fastmcp import FastMCP

    assert isinstance(server_module.mcp, FastMCP)
    tools = _registered(server_module)
    expected = {name for entry in CATALOG_ENTRIES for name in entry["mcp_tools"]}
    assert len(LEGACY_TOOL_NAMES) == 76
    # 用户最新公开策略：旧 B 名称保留 Python 备份，只注册新版五模块。
    assert set(LEGACY_TOOL_NAMES) & set(tools) == {
        "convert_raw_to_mzml_msconvert", "convert_raw_to_mzml_ThermoRawFileParser",
    }
    assert set(tools) == expected
    assert len(tools) == len(expected) == 29


def test_registration_modules_return_exactly_the_expected_names(server_module):
    groups = server_module.REGISTERED_MODULE_TOOLS
    expected = {}
    for entry in CATALOG_ENTRIES:
        label = entry["module"].split("_", 1)[1]
        expected.setdefault(label, set()).update(entry["mcp_tools"])
    assert {label: set(names) for label, names in groups.items()} == expected
    assert sum(map(len, groups.values())) == len(_registered(server_module))


def test_legacy_python_backups_have_explicit_owners_and_server_exports(server_module):
    from src.mcp_server.registrations import compatibility, ms_preprocessing
    from src.mcp_server.registrations._legacy_result import _format_tool_result

    groups = server_module.REGISTERED_TOOL_GROUPS
    assert "compatibility" not in groups
    assert set(LEGACY_TOOL_NAMES) & set(_registered(server_module)) == {
        "convert_raw_to_mzml_msconvert", "convert_raw_to_mzml_ThermoRawFileParser",
    }
    for owner in (ms_preprocessing, compatibility):
        owned = [getattr(owner, name + "_tool", None) for name in LEGACY_TOOL_NAMES]
        owned = [fn for fn in owned if callable(fn) and fn.__module__ == owner.__name__]
        assert len(owned) == (9 if owner is ms_preprocessing else 67)
        for fn in owned:
            assert getattr(server_module, fn.__name__) is fn
    assert server_module._format_tool_result is _format_tool_result


def test_registering_the_same_instance_twice_is_rejected():
    from mcp.server.fastmcp import FastMCP

    from src.mcp_server.registrations import register_all

    probe = FastMCP("probe")
    register_all(probe)
    with pytest.raises(ValueError, match="duplicate MCP tool name"):
        register_all(probe)


def test_new_registrations_do_not_import_the_server_module():
    """注册文件只接收 mcp 实例，不导入 server（否则形成注册→服务器循环依赖）。"""
    import ast
    from pathlib import Path

    import src.mcp_server.registrations as package

    directory = Path(package.__file__).parent
    checked = 0
    for path in sorted(directory.glob("*.py")):
        checked += 1
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            modules = []
            if isinstance(node, ast.ImportFrom) and node.module:
                modules.append(node.module)
            elif isinstance(node, ast.Import):
                modules.extend(alias.name for alias in node.names)
            for module in modules:
                assert module != "src.mcp_server.server", (path.name, module)
    assert checked >= 6


def test_new_tool_names_match_importable_module_functions_and_catalog(server_module):
    tools = _registered(server_module)
    catalog_modules = {
        "ms_preprocessing": "01_ms_preprocessing",
        "pre_statistics": "02_pre_statistics",
        "statistics": "03_statistics",
        "identification": "04_identification",
        "pathway_enrichment": "05_pathway_enrichment",
    }
    for module, names in NEW_MODULE_TOOLS.items():
        entries = get_module_entries(catalog_modules[module])
        assert [name for entry in entries for name in entry["mcp_tools"]] == names, module
        for entry in entries:
            assert entry["entry_kind"] == "module_method"
            assert entry["implementation_status"] in {"implemented", "requires_external_runtime"}
            method = get_module_method(entry["mcp_tools"][0])
            assert method is not None
            file_module = method["file"].removesuffix(".py").replace("/", ".")
            loaded = importlib.import_module(file_module)
            function = getattr(loaded, method["callable"])
            assert inspect.isfunction(function), (file_module, method["callable"])
            # 工具封装真正导入的正是目录声明的那个函数。
            registered_fn = tools[entry["mcp_tools"][0]].fn
            assert function is registered_fn or method["callable"] in inspect.getsource(registered_fn)


def test_new_tool_signatures_keep_required_and_defaulted_parameters(server_module):
    tools = _registered(server_module)
    qc = tools["pre_statistics_qc_pipeline"]
    assert _schema_names(qc) == [
        "input_dir", "output_dir", "metadata_csv", "contrast_id", "recipe",
        "presence_basis", "missing_value_basis", "zero_policy", "scaling", "qc_rlsc_frac",
        "qc_rlsc_it", "injection_order_column", "presence_filter", "min_presence",
        "presence_scope", "knn_neighbors", "missing_value_policy",
        "exclude_constant_features", "batch_column", "role_column", "pca_n_components",
    ]
    assert set(qc.parameters["required"]) == {"input_dir", "output_dir", "metadata_csv", "contrast_id"}
    batch = tools["pre_statistics_batch_pipeline"]
    assert set(batch.parameters["required"]) == {
        "input_dir", "output_dir", "metadata_csv", "contrast_id", "batch_column",
        "batch_effect_assumption", "batch_effect_evidence",
    }
    two_group = tools["statistics_univariate_two_group"]
    assert set(two_group.parameters["required"]) == {
        "table", "feature_ids", "rows", "feature_namespace", "contrast_id",
    }
    assert two_group.parameters["properties"]["view"]["default"] == "linear"
    assert "view" in tools["statistics_unsupervised_pca"].parameters["required"]
    assert "view" in tools["statistics_unsupervised_hca"].parameters["required"]
    differential = tools["statistics_differential_selection"]
    assert "matrix_schema" not in differential.parameters["required"]
    assert "fc_definition" in differential.parameters["required"]
    consensus = tools["identification_annotation_consensus"]
    assert set(consensus.parameters["required"]) == {"candidates", "tools"}
    for name in (
        "pathway_enrichment_gsea", "pathway_enrichment_mummichog",
    ):
        assert set(tools[name].parameters["required"]) == {"input_dir", "output_dir"}
    assert set(tools["pathway_enrichment_ora"].parameters["required"]) == {
        "input_dir", "output_dir", "backend", "database",
    }


def test_legacy_names_keep_their_primary_signatures(server_module):
    def parameters(name):
        return inspect.signature(getattr(server_module, name + "_tool")).parameters

    assert list(parameters("data_preprocessing_xcms"))[:3] == [
        "input_dir", "output_dir", "file_pattern",
    ]
    assert {name for name, parameter in parameters("convert_raw_to_mzml_msconvert").items()
            if parameter.default is inspect.Parameter.empty} == {
        "input_dir", "output_dir",
    }
    assert "input_mgf" in parameters("molecular_networking_gnps")
    assert "differential_csv" in parameters("extract_differential_features")


def test_legacy_catalog_names_are_retired_from_active_planning():
    with pytest.raises(KeyError):
        get_catalog_entry("feature_detection", "XCMS-Centwave")
    legacy = legacy_stage_keywords()
    legacy_keywords = {keyword for keywords in legacy.values() for keyword in keywords}
    assert legacy_keywords == {
        entry["keyword"] for entry in CATALOG_ENTRIES if "module" not in entry
    }
    new_keywords = {entry["keyword"] for entry in CATALOG_ENTRIES if entry.get("module")}
    assert not new_keywords.intersection(
        {keyword for keywords in legacy.values() for keyword in keywords}
    )
    assert new_keywords == {name for names in NEW_MODULE_TOOLS.values() for name in names} | {
        "msconvert", "ThermoRawFileParser",
    }


def test_implementation_status_separates_supported_from_external_runtime():
    assert get_implementation_status("pre_statistics_qc_pipeline") == "implemented"
    assert get_implementation_status("pathway_enrichment_gsea") == "requires_external_runtime"
    with pytest.raises(KeyError):
        get_implementation_status("data_preprocessing_xcms")
    assert get_implementation_status("ms_preprocessing_xcms") == "requires_external_runtime"
    gsea_entry = get_catalog_entry("enrichment_analysis", "pathway_enrichment_gsea")
    assert gsea_entry["requires_external_runtime"] is True
    mu_entry = get_catalog_entry("enrichment_analysis", "pathway_enrichment_mummichog")
    assert mu_entry["requires_external_runtime"] is True
    ora_entry = get_catalog_entry("enrichment_analysis", "pathway_enrichment_ora")
    assert ora_entry["requires_external_runtime"] is True
    for name in ("pathway_enrichment_metaboanalyst_ora", "pathway_enrichment_chemrich"):
        with pytest.raises(KeyError):
            get_implementation_status(name)


def test_runtime_identity_protects_registration_files_and_module_methods():
    protected = runtime_identity.protected_paths()
    assert protected == tuple(sorted(protected))
    registration_files = [path for path in protected if "mcp_server/registrations/" in path]
    assert [path.rsplit("/", 1)[-1] for path in registration_files] == [
        "__init__.py", "_legacy_result.py", "_result.py", "compatibility.py", "frontdoors.py",
        "identification.py", "ms_preprocessing.py", "pathway_enrichment.py",
        "pre_statistics.py", "statistics.py",
    ]
    for relative in (
        "src/mcp_server/server.py",
        "src/tool_catalog.json",
        "src/tool_catalog.py",
        "src/tools/pre_statistics/qc_pipeline.py",
        "src/tools/pre_statistics/batch_pipeline.py",
        "src/tools/statistics/univariate/two_group.py",
        "src/tools/statistics/univariate/multi_group.py",
        "src/tools/statistics/unsupervised/pca.py",
        "src/tools/statistics/unsupervised/hca.py",
        "src/tools/statistics/differential/feature_selection.py",
        "src/tools/statistics/validation/permutation_design.py",
        "src/tools/statistics/validation/plsda_fold.py",
        "src/tools/statistics/longitudinal/two_factor_anova.py",
        "src/tools/statistics/longitudinal/mixed_effects.py",
        "src/tools/statistics/visualization/plots.py",
        "src/tools/identification/consensus.py",
        "src/tools/pathway_enrichment/ora.py",
        "src/tools/pathway_enrichment/gsea.py",
        "src/tools/pathway_enrichment/mummichog.py",
        "src/tools/pathway_enrichment/chemrich.py",
    ):
        assert any(path.endswith(relative) for path in protected), relative
    assert not any("/tests/" in path or "outputspace" in path for path in protected)
    assert not any("__pycache__" in path for path in protected)


def test_runtime_identity_detects_added_and_removed_registration_files(tmp_path, monkeypatch):
    package = tmp_path / "registrations"
    package.mkdir()
    (package / "a.py").write_text("A = 1\n", encoding="utf-8")
    monkeypatch.setattr(runtime_identity, "_REGISTRATIONS_DIR", package)
    assert [path.name for path in runtime_identity.registration_source_paths()] == ["a.py"]
    (package / "b.py").write_text("B = 2\n", encoding="utf-8")
    assert [path.name for path in runtime_identity.registration_source_paths()] == ["a.py", "b.py"]

    # 基线之外新增/删除文件都会被 assert_runtime_unchanged 识别为接口变化。
    monkeypatch.setattr(runtime_identity, "_SOURCE_BASELINE", runtime_identity._source_fingerprints())
    (package / "b.py").unlink()
    with pytest.raises(runtime_identity.RuntimeCapabilityError, match="b.py"):
        runtime_identity.assert_runtime_unchanged()


def test_runtime_identity_protects_method_file_edit_addition_and_removal(tmp_path, monkeypatch):
    implementation = tmp_path / "method.py"
    implementation.write_text("VALUE = 1\n", encoding="utf-8")
    monkeypatch.setattr(runtime_identity, "_MODULE_METHOD_PATHS", (implementation,))
    baseline_paths = runtime_identity._source_paths()
    baseline = runtime_identity._source_fingerprints(baseline_paths)
    monkeypatch.setattr(runtime_identity, "_SOURCE_BASELINE", baseline)
    runtime_identity.assert_runtime_unchanged()

    implementation.write_text("VALUE = 2\n", encoding="utf-8")
    with pytest.raises(runtime_identity.RuntimeCapabilityError, match="method.py"):
        runtime_identity.assert_runtime_unchanged()

    implementation.write_text("VALUE = 1\n", encoding="utf-8")
    added = tmp_path / "new_method.py"
    added.write_text("VALUE = 3\n", encoding="utf-8")
    monkeypatch.setattr(runtime_identity, "_MODULE_METHOD_PATHS", (implementation, added))
    with pytest.raises(runtime_identity.RuntimeCapabilityError, match="new_method.py"):
        runtime_identity.assert_runtime_unchanged()

    monkeypatch.setattr(runtime_identity, "_MODULE_METHOD_PATHS", (implementation,))
    baseline = runtime_identity._source_fingerprints(runtime_identity._source_paths())
    monkeypatch.setattr(runtime_identity, "_SOURCE_BASELINE", baseline)
    added.unlink()
    monkeypatch.setattr(runtime_identity, "_MODULE_METHOD_PATHS", (implementation, added))
    with pytest.raises(runtime_identity.RuntimeCapabilityError, match="new_method.py"):
        runtime_identity.assert_runtime_unchanged()


def test_catalog_rejects_module_methods_not_listed_in_mcp_tools(tmp_path):
    from src.tool_catalog import load_tool_catalog

    catalog = json.loads((runtime_identity._ROOT / "tool_catalog.json").read_text(encoding="utf-8"))
    entry = next(e for e in catalog["tools"] if e["keyword"] == "pre_statistics_qc_pipeline")
    entry["module_methods"] = {"other_tool": {"callable": "run_qc_pipeline",
                                              "file": "src/tools/pre_statistics/qc_pipeline.py"}}
    broken = tmp_path / "catalog.json"
    broken.write_text(json.dumps(catalog), encoding="utf-8")
    with pytest.raises(ValueError, match="not in mcp_tools"):
        load_tool_catalog(broken)


def test_legacy_pathway_wrappers_forward_observed_universe(server_module, monkeypatch, tmp_path):
    import asyncio

    from src.mcp_server.registrations import compatibility

    calls = {}
    producer_names = {
        "pathway_analysis_kegg": "pathway_analysis_kegg_impl",
        "pathway_analysis_hmdb": "pathway_analysis_hmdb_impl",
        "pathway_analysis_reactome": "pathway_analysis_reactome_impl",
        "pathway_analysis_biocyc": "pathway_analysis_biocyc_impl",
    }
    observed = ["C00001", "C00002"]
    for tool_name, producer_name in producer_names.items():
        def capture(**kwargs):
            calls[tool_name] = kwargs

        monkeypatch.setattr(compatibility, producer_name, capture)
        asyncio.run(getattr(compatibility, tool_name + "_tool")(
            input_dir=str(tmp_path), output_dir=str(tmp_path / tool_name),
            observed_universe=observed,
        ))
        assert calls[tool_name]["observed_universe"] == observed
