import pytest

from plan.inspect_data import detect
from plan.validate_tools import _artifact_compatible, _profile_artifacts


def test_thermo_signature_is_detected_from_contents(tmp_path):
    (tmp_path / "sample.raw").write_bytes(b"\x01\xa1" + "Finnigan".encode("utf-16-le") + b"\x00" * 32)
    _, profile = detect(str(tmp_path))
    assert "thermo_raw_directory" in _profile_artifacts(profile)


def test_filename_cannot_claim_thermo_vendor(tmp_path):
    (tmp_path / "Thermo_Finnigan.raw").write_bytes(b"unknown vendor")
    _, profile = detect(str(tmp_path))
    assert "thermo_raw_directory" not in _profile_artifacts(profile)


def test_mixed_raw_vendors_cannot_use_thermo_only_converter(tmp_path):
    (tmp_path / "thermo.raw").write_bytes(b"\x01\xa1" + "Finnigan".encode("utf-16-le"))
    (tmp_path / "unknown.raw").write_bytes(b"unknown vendor")
    _, profile = detect(str(tmp_path))
    assert "thermo_raw_directory" not in _profile_artifacts(profile)


@pytest.mark.parametrize("kind", ["converted_cdf", "converted_mzxml"])
def test_other_converted_formats_are_not_mzml(kind):
    assert "mzml_directory" not in _profile_artifacts({"stage": "converted", "kinds": [kind]})


@pytest.mark.parametrize("actual,expected", [
    ("feature_table_directory", "mgf_file"),
    ("filtered_feature_table_directory", "spectra_directory"),
    ("statistical_result_directory", "annotated_compound_directory"),
    ("feature_table_directory", "differential_feature_directory"),
    ("converted_mass_spectrometry_directory", "mzml_directory"),
])
def test_no_unproven_artifact_promotion(actual, expected):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner
    graph = TypePlanner(CATALOG_ENTRIES)
    assert not any(
        entry["keyword"] for entry in graph.entries
        if entry["primary_input"]["artifact_type"] == expected
        and graph.available({actual})
        and entry["keyword"] in graph.available({actual})
    )


def test_imputation_does_not_imply_redundancy_filtering():
    assert not _artifact_compatible("imputed_feature_table_directory", "filtered_feature_table_directory")
    assert _artifact_compatible("filtered_feature_table_directory", "feature_table_directory")
    # A differential directory carries feature-level MS2 spectra, not a library table.
    assert not _artifact_compatible("differential_feature_directory", "library_match_directory")
    assert _artifact_compatible("differential_feature_directory", "mgf_file")


def test_graph_requires_all_registered_variants_and_tracks_all_catalog_entries():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    graph = TypePlanner(CATALOG_ENTRIES)
    assert set(graph.nodes) == {entry["keyword"] for entry in CATALOG_ENTRIES}
    # Two-group statistics: one processed matrix view is the only required input.
    assert "statistics_univariate_two_group" in graph.available({"processed_matrix"})
    # This graph answers artifact reachability. Required method arguments such
    # as feature_namespace are checked later by the callable/schema contract.
    assert "statistics_longitudinal_two_factor_anova" in graph.available({"longitudinal_observation_table"})
    # Multi-group statistics need >=3 groups, which is a parameter/runtime fact, not an artifact.
    assert "statistics_univariate_multi_group" in graph.available({"processed_matrix"})


def test_graph_routes_mzml_to_current_preprocessing_frontdoors(monkeypatch):
    # Runtime readiness is covered separately; this test checks the catalog's
    # artifact topology even when the host lacks XCMS/MZmine/OpenMS runtimes.
    monkeypatch.setattr("src.type_planner.runtime_available", lambda entry, parameters=None: True)
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    graph = TypePlanner(CATALOG_ENTRIES)
    reachable = graph.reachable({"mzml_directory"})
    for keyword in ("ms_preprocessing_xcms", "ms_preprocessing_mzmine", "ms_preprocessing_openms"):
        assert keyword in reachable
    # No RAW converter is reachable from already-converted mzML.
    assert not {"msconvert", "ThermoRawFileParser"} & reachable
    # Current supervised PLS/OPLS catalog inputs are feature-table directories;
    # parameter and 02-chain checks are handled by planning validation.


def test_ms2_output_requires_nested_export_parameters():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import output_artifacts

    entry = get_catalog_entry("feature_detection", "ms_preprocessing_xcms")
    # Frontdoors expose one nested ``parameters`` object; the conditional output
    # is keyed by the dotted path ``parameters.extract_ms2``.
    assert entry["required_parameters"] == ["input_dir", "output_dir"]
    assert "mgf_file" not in output_artifacts(entry, {})
    assert "mgf_file" in output_artifacts(entry, {"parameters": {"extract_ms2": True}})
    # A flat switch or an exact-typed string is not the registered producer parameter.
    assert "mgf_file" not in output_artifacts(entry, {"extract_ms2": True})
    assert "mgf_file" not in output_artifacts(entry, {"parameters": {"extract_ms2": "false"}})


def test_planner_context_lists_only_current_registered_names():
    from plan.planner import Planner

    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "converted", "kinds": ["converted_mzml"]}
    context = planner._tool_catalog_ctx()
    assert "convert_raw_to_mzml_ThermoRawFileParser" not in context
    assert "data_preprocessing_xcms" not in context
    assert "ms_preprocessing_xcms" in context


def test_mixed_table_and_mgf_profile_keeps_both_inputs(tmp_path):
    (tmp_path / "features.csv").write_text("feature_id,mz,rt,S1\nf1,123.45,2,10\n")
    (tmp_path / "spectra.mgf").write_text("BEGIN IONS\nFEATURE_ID=f1\nPEPMASS=123.45\n55 10\nEND IONS\n")
    _, profile = detect(str(tmp_path))
    assert {"feature_table_directory", "mgf_file"} <= _profile_artifacts(profile)


def test_metadata_and_invalid_mgf_do_not_create_data_artifacts(tmp_path):
    (tmp_path / "metadata.csv").write_text("Sample,Group\nS1,A\n")
    (tmp_path / "spectra.mgf").write_text("not spectra")
    _, profile = detect(str(tmp_path))
    assert not ({"feature_table_directory", "mgf_file", "spectra_directory"} & _profile_artifacts(profile))


def test_mzmine_ms2_export_needs_official_workflow_and_switch():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import output_artifacts

    entry = get_catalog_entry("feature_detection", "ms_preprocessing_mzmine")
    assert entry["required_parameters"] == ["input_dir", "output_dir"]
    assert "mgf_file" not in output_artifacts(entry, {})
    # Both conditions live inside the nested parameters object.
    assert "mgf_file" not in output_artifacts(entry, {"parameters": {"export_ms2": True}})
    assert "mgf_file" not in output_artifacts(entry, {"parameters": {"workflow": "official"}})
    assert "mgf_file" in output_artifacts(
        entry, {"parameters": {"workflow": "official", "export_ms2": True}})


def test_unknown_upstream_name_cannot_borrow_previous_output():
    from plan.validate_tools import compile_semantic_plan, validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "library_matching", "tools": ["identification_sirius"],
         "input_filename": "input", "output_filename": "annotations"},
        {"step_number": 2, "stage": "enrichment_analysis", "tools": ["pathway_enrichment_topology"],
         "input_filename": "made_up_features", "output_filename": "topology"},
    ]}
    # The unknown reference is not silently rebound to the only prior output.
    assert compile_semantic_plan(plan)["steps"][1]["input_filename"] == "made_up_features"
    assert any(row["status"] == "error" and row["type"] == "input_contract"
               for row in validate_plan(plan, {"stage": "table"}))


def test_graph_keeps_conditional_paths_separate_from_guaranteed_paths():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    graph = TypePlanner(CATALOG_ENTRIES)
    # An MZmine feature table alone is not spectra; the conditional MGF export
    # (workflow=official + export_ms2) must not silently become a guaranteed edge.
    assert "identification_gnps" not in graph.reachable({"feature_table_directory"})
    assert "identification_gnps" not in graph.reachable(
        {"feature_table_directory"}, allow_conditional=True)
    # Conditional graph traversal has no operation argument; explicit route
    # selection is evaluated through available() instead.
    assert "identification_gnps" in graph.available(
        {"mgf_file"}, parameters_by_tool={"identification_gnps": {"operation": "classical_network"}})


def test_current_dispatch_routes_resolve_by_explicit_selector():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import TypePlanner, effective_entry, output_artifacts

    gnps = get_catalog_entry("library_matching", "identification_gnps")
    fbmn = effective_entry(gnps, {"operation": "fbmn"})
    assert fbmn["backend_tool"] == "FBMN"
    assert fbmn["primary_input"]["artifact_type"] == "mgf_file"
    assert "feature_table_csv" in {item["artifact_type"] for item in fbmn["additional_inputs"]}

    ora = get_catalog_entry("enrichment_analysis", "pathway_enrichment_ora")
    kegg = effective_entry(ora, {"backend": "clusterprofiler", "database": "kegg"})
    assert kegg["backend_tool"] == "KEGG"
    assert kegg["primary_input"]["artifact_type"] == "annotated_compound_directory"

    graph = TypePlanner([gnps])
    assert "identification_gnps" not in graph.available({"mgf_file"})
    assert "identification_gnps" in graph.available(
        {"mgf_file", "feature_table_csv"}, parameters_by_tool={"identification_gnps": {"operation": "fbmn"}})
    assert "molecular_network_directory" in output_artifacts(
        gnps, {"operation": "fbmn"}, input_artifacts={"mgf_file", "feature_table_csv"})


@pytest.mark.parametrize("actual,expected", [
    ("feature_table_directory", "spectra_directory"),
    ("converted_mass_spectrometry_directory", "mzml_directory"),
    ("compound_annotation_directory", "annotated_feature_directory"),
    ("statistical_result_directory", "annotated_compound_directory"),
])
def test_compiler_rejects_unproven_types_like_graph(actual, expected):
    from src.type_planner import _strict_compatible

    assert not _artifact_compatible(actual, expected)
    assert _artifact_compatible(actual, expected) == _strict_compatible(actual, expected)


def test_statistics_consume_only_the_published_preprocessed_matrix():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import TypePlanner

    planned = {"statistics_univariate_two_group", "statistics_unsupervised_pca"}
    graph = TypePlanner([get_catalog_entry("statistical_analysis", name) for name in planned])
    # A raw feature table is not the 03 input view for these matrix consumers.
    assert not planned & graph.available({"feature_table_directory"})
    assert planned <= graph.available({"processed_matrix"})
    # The publisher's view is compatible with processed_matrix (type_planner),
    # and metadata must still be present for every planned tool to be available.
    assert planned <= graph.available({"preprocessed_feature_table_directory", "sample_metadata_csv"})
    assert "statistics_supervised_pls_da" in TypePlanner(
        [get_catalog_entry("statistical_analysis", "statistics_supervised_pls_da")]
    ).available({"feature_table_directory"})


def test_annotation_candidates_do_not_supply_enhanced_network_nodes():
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    consensus = output_artifacts(get_catalog_entry("library_matching", "identification_annotation_consensus"))
    graph = TypePlanner(CATALOG_ENTRIES)
    # Candidate long tables are not network edges; MolNetEnhancer needs edges first.
    assert "identification_gnps" not in graph.available(
        consensus | {"annotation_csv"}, parameters_by_tool={"identification_gnps": {"operation": "annotation_propagation"}})
    assert "identification_gnps" in graph.available(
        {"network_edges_csv", "network_nodes_csv", "annotation_csv"},
        parameters_by_tool={"identification_gnps": {"operation": "annotation_propagation"}})
    assert "enhanced_molecular_network_directory" in output_artifacts(
        get_catalog_entry("library_matching", "identification_gnps"),
        {"operation": "annotation_propagation"},
        input_artifacts={"network_edges_csv", "network_nodes_csv", "annotation_csv"})


def test_selected_differential_subset_does_not_claim_statistical_background():
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    selection = output_artifacts(get_catalog_entry("differential_feature_extraction", "statistics_differential_selection"))
    assert selection == {"statistical_result_directory"}
    graph = TypePlanner(CATALOG_ENTRIES)
    # The summary table lives in a new output directory of the same artifact type.
    assert "pathway_enrichment_mummichog" in graph.available(selection)
    # A long differential feature directory is a spectra selection, not ORA background.
    assert "pathway_enrichment_ora" not in graph.available({"differential_feature_directory"})


def test_selected_subset_does_not_claim_enrichment_background():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    assert "pathway_enrichment_ora" not in TypePlanner(CATALOG_ENTRIES).available(
        {"differential_feature_directory"}
    )


def test_compound_annotations_route_ora_but_not_pvalue_enrichment():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    available = TypePlanner(CATALOG_ENTRIES).available({"compound_annotation_directory"})
    assert "pathway_enrichment_ora" not in available
    # ORA consumes a statistical-result route; compound annotations feed the
    # topology/network enrichment tools.
    assert {"pathway_enrichment_network", "pathway_enrichment_topology"} <= available
    # mummichog/GSEA need a full statistical background with pvalues, not annotations.
    assert "pathway_enrichment_mummichog" not in available
    assert "pathway_enrichment_gsea" not in available


def test_compiler_reports_why_importance_cannot_feed_mummichog():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
         "input_filename": "input", "output_filename": "importance"},
        {"step_number": 2, "stage": "enrichment_analysis", "tools": ["pathway_enrichment_mummichog"],
         "input_filename": "importance", "output_filename": "enrichment"},
    ]}
    errors = [row for row in validate_plan(plan, {"stage": "table"})
              if row["status"] == "error" and row["tool"] == "pathway_enrichment_mummichog"]
    assert errors
    assert any(row["type"] == "input_contract" and "pvalue" in row["note"] for row in errors)


def test_differential_selection_requires_pvalue_background_not_supervised_model():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_supervised_pls_da"],
         "input_filename": "input", "output_filename": "model"},
        {"step_number": 2, "stage": "differential_feature_extraction",
         "tools": ["statistics_differential_selection"],
         "input_filename": "model", "output_filename": "selection"},
    ]}
    assert any(row["status"] == "error" and row["tool"] == "statistics_differential_selection"
               for row in validate_plan(plan, {"stage": "table"}))


def test_network_enhancer_step_does_not_replace_valid_network_branch():
    from plan.validate_tools import compile_semantic_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "network_analysis", "tools": ["identification_gnps"],
         "tool_parameters": {"identification_gnps": {"operation": "classical_network"}},
         "input_filename": "spectra", "output_filename": "network"},
        {"step_number": 2, "stage": "library_matching", "tools": ["identification_sirius"],
         "input_filename": "spectra", "output_filename": "annotations"},
        {"step_number": 4, "stage": "network_analysis", "tools": ["identification_gnps"],
         "tool_parameters": {"identification_gnps": {"operation": "annotation_propagation"}},
         "input_filename": ["network", "network", "annotations"], "output_filename": "enhanced"},
    ]}
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][-1]["input_filename"] == ["network", "network", "annotations"]


@pytest.mark.parametrize("header,expected,excluded", [
    ("Feature_ID,SMILES", "compound_annotation_directory", "annotated_feature_directory"),
    ("feature_id,mz,rt_med,pvalue,log2fc", "statistical_result_directory", "feature_table_directory"),
    ("Feature_ID,CanonicalSMILES,p_value,log2FC", "annotated_feature_directory", "feature_table_directory"),
    ("feature_id,kegg_id,log2fc", "ranked_feature_directory", "statistical_result_directory"),
    ("feature_id,mz,importance,significant", "feature_importance_directory", "statistical_result_directory"),
])
def test_external_csv_roles_are_detected_before_peak_matrix(header, expected, excluded, tmp_path):
    table = tmp_path / "input.csv"
    table.write_text(header + "\n" + ",".join("1" for _ in header.split(",")) + "\n")
    _, profile = detect(str(table))
    artifacts = _profile_artifacts(profile)
    assert expected in artifacts
    assert excluded not in artifacts


def test_graph_and_compiler_share_every_catalog_type_compatibility_rule():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import _strict_compatible

    types = {endpoint["artifact_type"] for entry in CATALOG_ENTRIES
             for endpoint in [entry["primary_input"], entry["primary_output"], *entry.get("additional_inputs", [])]}
    assert all(_strict_compatible(actual, expected) == _artifact_compatible(actual, expected)
               for actual in types for expected in types)


def test_enriched_plan_exposes_mummichog_required_statistical_field():
    from plan.validate_tools import enrich_plan_contracts

    plan = {"steps": [{"stage": "enrichment_analysis", "tools": ["pathway_enrichment_mummichog"]}]}
    enriched = enrich_plan_contracts(plan)
    assert enriched["steps"][0]["input_contract"]["required_fields"] == ["pvalue"]


def test_enriched_plan_exposes_gsea_ranked_field():
    from plan.validate_tools import enrich_plan_contracts

    plan = {"steps": [{"stage": "enrichment_analysis", "tools": ["pathway_enrichment_gsea"]}]}
    enriched = enrich_plan_contracts(plan)
    assert enriched["steps"][0]["input_contract"]["required_fields"] == ["log2fc"]


def test_annotated_quantitative_matrix_remains_usable_for_statistics(tmp_path):
    table = tmp_path / "features.csv"
    table.write_text("feature_id,mz,rt_med,SMILES,S1,S2\nf1,100,20,CCO,10,12\n")
    _, profile = detect(str(table))
    assert "feature_table_directory" in _profile_artifacts(profile)


@pytest.mark.parametrize("tool", ["ms_preprocessing_mzmine", "ms_preprocessing_openms"])
def test_framed_preprocessing_is_not_reachable_without_spectrometry(tool):
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    entry = get_catalog_entry("feature_detection", tool)
    graph = TypePlanner(CATALOG_ENTRIES)
    outputs = output_artifacts(entry)
    assert outputs == {"feature_table_directory"}
    assert tool not in graph.available({"feature_table_directory"})
    # The direct output is still the statistical input matrix before 02 preprocessing.
    for consumer in ("pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline"):
        assert consumer in graph.available(outputs | {"sample_metadata_csv"})


@pytest.mark.parametrize("tool", ["statistics_univariate_two_group", "statistics_unsupervised_pca"])
def test_statistics_never_accept_a_long_peak_table_or_feature_directory(tool):
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner

    entry = get_catalog_entry("statistical_analysis", tool)
    assert entry["primary_input"]["artifact_type"] == "processed_matrix"
    graph = TypePlanner(CATALOG_ENTRIES)
    for input_kind in ("peak_table_directory", "feature_table_directory"):
        assert tool not in graph.available({input_kind})
    assert tool in graph.available({"preprocessed_feature_table_directory"})
    assert tool in graph.available({"processed_matrix"})


def test_compiler_reports_feature_lineage_that_skips_pre_statistics():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_mzmine"],
         "input_filename": "input", "output_filename": "features", "module": "01_ms_preprocessing"},
        {"step_number": 2, "stage": "statistical_analysis", "tools": ["statistics_univariate_two_group"],
         "input_filename": "features", "output_filename": "statistics", "module": "03_statistics"},
    ]}
    # A feature table needs the 02 six-step recipe before 03 statistics; the
    # module branch rule must report a precise error instead of silently binding.
    errors = [row for row in validate_plan(plan, {"stage": "converted", "kinds": ["mzml"]})
              if row["status"] == "error"]
    assert any(row["type"] == "module_selection" and "02 六步预处理配方" in row["note"]
               for row in errors)


def test_compiler_binds_mzmine_feature_table_to_feature_table_consumer():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["ms_preprocessing_mzmine"],
         "input_filename": "input", "output_filename": "features"},
        {"step_number": 2, "stage": "differential_feature_extraction",
         "tools": ["statistics_differential_selection"],
         "input_filename": "features", "output_filename": "selection"},
    ]}
    # The framed MZmine output is a feature_table_directory and reaches the
    # differential-selection input contract; the missing explicit scientific
    # parameters are reported, not the artifact type.
    errors = [row for row in validate_plan(plan, {"stage": "converted", "kinds": ["mzml"]})
              if row["status"] == "error"]
    assert errors
    assert not any("artifact" in row["note"] and "feature_table_directory" in row["note"]
                   for row in errors)


def test_statistics_plan_from_imported_table_does_not_claim_processed_matrix():
    from plan.validate_tools import compile_semantic_plan, validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["statistics_univariate_two_group"],
         "input_filename": "input", "output_filename": "statistics"},
    ]}
    compiled = compile_semantic_plan(plan)
    assert compiled["steps"][0]["tools"] == ["statistics_univariate_two_group"]
    # The imported table is detected as feature_table_directory, never as the
    # published processed_matrix view; the mismatch is reported through the
    # statistical parameter contract rather than discarded as a lineage detail.
    report = validate_plan(plan, {"stage": "table"})
    assert any(row["status"] == "error" and row["tool"] == "statistics_univariate_two_group"
               for row in report)


@pytest.mark.parametrize("tool", ["MS2LDA", "DeepLearning-based", "SIMCA"])
def test_retired_backend_and_legacy_names_are_not_executable_graph_nodes(tool):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner
    from plan.validate_tools import validate_tool

    all_names = {name for entry in CATALOG_ENTRIES
                 for name in [entry["keyword"], *entry.get("aliases", []), *entry.get("mcp_tools", [])]}
    assert tool not in all_names
    assert tool not in TypePlanner(CATALOG_ENTRIES).nodes
    assert validate_tool(tool, "unknown_identification")["status"] != "ok"


def test_detected_long_table_cannot_start_statistical_or_pre_statistics_tools(tmp_path):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    path = tmp_path / "peaks.csv"
    path.write_text("feature_id,mz,rt,sample,intensity\nF1,100,10,S1,20\nF1,100,12,S2,30\n")
    _, profile = detect(str(path))
    available = TypePlanner(CATALOG_ENTRIES).available(_profile_artifacts(profile))
    # The long table is a peak table, not the processed matrix 03 consumes.
    assert "statistics_univariate_two_group" not in available
    assert "pre_statistics_qc_pipeline" not in available


@pytest.mark.parametrize("tool,database,backend,header", [
    ("Reactome", "reactome", "reactome", "Feature_ID,SMILES"),
    ("BioCyc", "biocyc", "clusterprofiler", "feature_id,chebi_id"),
])
def test_external_pathway_input_requires_its_database_identifiers(tool, database, backend, header, tmp_path):
    from plan.validate_tools import validate_plan

    path = tmp_path / "annotations.csv"
    path.write_text(header + "\n001,CCO\n")
    _, profile = detect(str(path))
    plan = {"steps": [{"step_number": 1, "stage": "enrichment_analysis",
                       "tools": ["pathway_enrichment_ora"],
                       "tool_parameters": {"pathway_enrichment_ora": {
                           "backend": backend, "database": database}},
                       "input_filename": str(path), "output_filename": "pathways"}]}
    assert any(row["status"] == "error" and row["type"] == "input_contract"
               for row in validate_plan(plan, profile))


@pytest.mark.parametrize("required", [True, False])
def test_additional_artifacts_follow_actual_registry_required_arguments(monkeypatch, required):
    from src import tool_registry
    from src.type_planner import TypePlanner

    entry = {
        "keyword": "fixture-tool", "support_status": "supported", "mcp_tools": ["fixture_mcp"],
        "primary_input": {"parameter": "input_dir", "artifact_type": "fixture_primary"},
        "additional_inputs": [{"parameter": "metadata_csv", "artifact_type": "sample_metadata_csv"}],
        "primary_output": {"parameter": "output_dir", "artifact_type": "fixture_output"},
    }
    schema = {"params": {"input_dir": {}, "metadata_csv": {}},
              "required": ["input_dir", "metadata_csv"] if required else ["input_dir"]}
    monkeypatch.setattr(tool_registry, "get_tool_registry", lambda: {"fixture_mcp": schema})
    graph = TypePlanner([entry])
    assert ("fixture-tool" in graph.available({"fixture_primary"})) is (not required)
    assert "fixture-tool" in graph.available({"fixture_primary", "sample_metadata_csv"})
    assert ("sample_metadata_csv" in graph._inputs(entry)) is required
    assert "fixture-tool" not in graph.available({"sample_metadata_csv"})


@pytest.mark.parametrize("schema", [None, {"params": {}, "required": []}, {"params": {"metadata_csv": {}}}])
def test_unknown_additional_argument_contract_remains_required(monkeypatch, schema):
    from src import tool_registry
    from src.type_planner import TypePlanner

    entry = {
        "keyword": "fixture-tool", "support_status": "supported", "mcp_tools": ["fixture_mcp"],
        "primary_input": {"parameter": "input_dir", "artifact_type": "fixture_primary"},
        "additional_inputs": [{"parameter": "metadata_csv", "artifact_type": "sample_metadata_csv"}],
        "primary_output": {"parameter": "output_dir", "artifact_type": "fixture_output"},
    }
    monkeypatch.setattr(tool_registry, "get_tool_registry", lambda: {"fixture_mcp": schema} if schema else {})
    graph = TypePlanner([entry])
    assert "fixture-tool" not in graph.available({"fixture_primary"})
    assert "fixture-tool" in graph.available({"fixture_primary", "sample_metadata_csv"})


@pytest.mark.parametrize("keyword,stage", [
    ("pre_statistics_qc_pipeline", "statistical_analysis"),
    ("statistics_differential_selection", "differential_feature_extraction"),
])
def test_metadata_required_by_current_schemas_stays_required(keyword, stage):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    entry = next(item for item in CATALOG_ENTRIES if item["keyword"] == keyword)
    graph = TypePlanner([entry])
    primary = entry["primary_input"]["artifact_type"]
    assert keyword not in graph.available({primary})
    assert keyword in graph.available({primary, "sample_metadata_csv"})


def test_supervised_pls_metadata_is_an_optional_registered_argument():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    entry = next(item for item in CATALOG_ENTRIES
                 if item["keyword"] == "statistics_supervised_pls_da")
    graph = TypePlanner([entry])
    primary = entry["primary_input"]["artifact_type"]
    assert "statistics_supervised_pls_da" in graph.available({primary})
    assert "statistics_supervised_pls_da" in graph.available({primary, "sample_metadata_csv"})


def test_processed_matrix_accepts_only_published_preprocessing_directory():
    from src.type_planner import artifact_compatible
    assert artifact_compatible("preprocessed_feature_table_directory", "processed_matrix")
    for artifact in ("feature_table_directory", "peak_table_directory", "quantitative_matrix", "mzml_directory"):
        assert not artifact_compatible(artifact, "processed_matrix")
