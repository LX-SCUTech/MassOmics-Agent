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
    assert not _artifact_compatible("library_match_directory", "mgf_file")
    assert _artifact_compatible("differential_feature_directory", "mgf_file")


def test_graph_requires_all_inputs_and_tracks_all_catalog_entries():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    graph = TypePlanner(CATALOG_ENTRIES)
    assert set(graph.nodes) == {entry["keyword"] for entry in CATALOG_ENTRIES}
    assert "FBMN" not in graph.available({"mgf_file"})
    assert "FBMN" in graph.available({"mgf_file", "feature_table_directory"})
    assert "MolNetEnhancer" not in graph.available({"molecular_network_directory"})
    assert "MolNetEnhancer" in graph.available({"molecular_network_directory", "library_match_directory"})


def test_graph_routes_mzml_without_raw_converter_or_unproven_ms2():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    graph = TypePlanner(CATALOG_ENTRIES)
    reachable = graph.reachable({"mzml_directory"})
    assert "XCMS-Centwave" in reachable
    assert "ThermoRawFileParser" not in reachable
    assert "FBMN" not in reachable


def test_ms2_output_requires_explicit_export_parameters():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import output_artifacts

    entry = get_catalog_entry("feature_detection", "XCMS-Centwave")
    assert "mgf_file" not in output_artifacts(entry, {})
    assert "mgf_file" in output_artifacts(entry, {"extract_ms2": True})
    assert "mgf_file" not in output_artifacts(entry, {"extract_ms2": "false"})


def test_planner_context_excludes_thermo_converter_for_mzml():
    from plan.planner import Planner

    planner = object.__new__(Planner)
    planner._data_profile = {"stage": "converted", "kinds": ["converted_mzml"]}
    context = planner._tool_catalog_ctx()
    assert "convert_raw_to_mzml_ThermoRawFileParser" not in context
    assert "data_preprocessing_xcms" in context
    assert "mzml_directory" in context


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


def test_ms2_edge_requires_export_on_referenced_producer():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import output_artifacts

    entry = get_catalog_entry("feature_detection", "XCMS-Centwave")
    assert "mgf_file" not in output_artifacts(entry, {})
    assert "mgf_file" in output_artifacts(entry, {"extract_ms2": True})


def test_unknown_upstream_name_cannot_borrow_previous_output():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["mixOmics"],
         "input_filename": "input", "output_filename": "statistics"},
        {"step_number": 2, "stage": "library_matching", "tools": ["Cosine"],
         "input_filename": "made_up_features", "output_filename": "matches"},
    ]}
    assert any(row["status"] == "error" for row in validate_plan(plan, {"stage": "table"}))


def test_graph_keeps_conditional_paths_separate_from_guaranteed_paths():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    graph = TypePlanner(CATALOG_ENTRIES)
    assert "FBMN" not in graph.reachable({"mzml_directory"})
    assert "FBMN" in graph.reachable({"mzml_directory"}, allow_conditional=True)


def test_openms_mzxml_to_mzml_depends_on_output_parameter():
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    entry = get_catalog_entry("data_conversion", "FileConverter")
    graph = TypePlanner([entry])
    assert "OpenMS FileConverter" in graph.available({"mzxml_directory"})
    assert "OpenMS FileConverter" not in graph.available({"raw_mass_spectrometry_directory"})
    assert "mzml_directory" not in output_artifacts(entry, {})
    assert "mzml_directory" in output_artifacts(entry, {"output_format": "mzML"})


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


@pytest.mark.parametrize("tool", ["XCMS-Obiwarp", "MZMine-JointAligner"])
def test_raw_alignment_requires_mzml_not_csv(tool):
    from src.tool_catalog import get_catalog_entry
    from src.type_planner import TypePlanner

    graph = TypePlanner([get_catalog_entry("peak_alignment", tool)])
    assert tool not in graph.available({"feature_table_directory"})
    assert tool in graph.available({"mzml_directory"})


def test_motif_output_does_not_supply_network_edges_or_nodes():
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    motifs = output_artifacts(get_catalog_entry("network_analysis", "MS2LDA"))
    graph = TypePlanner(CATALOG_ENTRIES)
    assert "MolNetEnhancer" not in graph.available(motifs | {"library_match_directory"})
    assert "MolNetEnhancer" in graph.available({"molecular_network_directory", "library_match_directory"})


def test_importance_allows_selected_spectra_but_not_statistical_enrichment():
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    importance = output_artifacts(get_catalog_entry("statistical_analysis", "DeepLearning-based"))
    graph = TypePlanner(CATALOG_ENTRIES)
    assert "extract_differential_features" in graph.available(importance | {"mgf_file"})
    assert not {"MetaboAnalyst", "mummichog", "GSEA", "ChemRICH"} & graph.available(importance)
    assert {"MetaboAnalyst", "mummichog", "GSEA"} <= graph.available({"statistical_result_directory"})


def test_selected_subset_does_not_claim_enrichment_background():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    assert not {"MetaboAnalyst", "mummichog", "GSEA"} & TypePlanner(CATALOG_ENTRIES).available(
        {"differential_feature_directory"}
    )


def test_pure_annotations_require_statistics_for_chemrich_but_allow_pathway_mapping():
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    available = TypePlanner(CATALOG_ENTRIES).available({"compound_annotation_directory", "library_match_directory"})
    assert "ChemRICH" not in available
    assert "HMDB" in available


def test_compiler_reports_why_importance_cannot_feed_mummichog():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "statistical_analysis", "tools": ["DeepLearning-based"],
         "input_filename": "input", "output_filename": "importance"},
        {"step_number": 2, "stage": "enrichment_analysis", "tools": ["mummichog"],
         "input_filename": "importance", "output_filename": "enrichment"},
    ]}
    errors = [row for row in validate_plan(plan, {"stage": "table"}) if row["status"] == "error"]
    assert any("pvalue" in row["note"] and row["tool"] == "mummichog" for row in errors)


def test_comparison_selected_importance_cannot_borrow_other_tools_statistics():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "statistical_analysis", "mode": "comparison",
         "tools": ["mixOmics", "DeepLearning-based"], "selected_output_tool": "DeepLearning-based",
         "input_filename": "input", "output_filename": "statistics"},
        {"step_number": 2, "stage": "enrichment_analysis", "tools": ["mummichog"],
         "input_filename": "statistics", "output_filename": "enrichment"},
    ]}
    assert any(row["status"] == "error" and row["tool"] == "mummichog"
               for row in validate_plan(plan, {"stage": "table"}))


def test_motif_step_does_not_replace_valid_network_branch():
    from plan.validate_tools import compile_semantic_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "network_analysis", "tools": ["GNPS"],
         "input_filename": "spectra", "output_filename": "network"},
        {"step_number": 2, "stage": "network_analysis", "tools": ["MS2LDA"],
         "input_filename": "spectra", "output_filename": "motifs"},
        {"step_number": 3, "stage": "library_matching", "tools": ["Cosine"],
         "input_filename": "spectra", "output_filename": "annotations"},
        {"step_number": 4, "stage": "network_analysis", "tools": ["MolNetEnhancer"],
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


def test_enriched_plan_exposes_required_statistical_fields():
    from plan.validate_tools import enrich_plan_contracts

    plan = {"steps": [{"stage": "enrichment_analysis", "tools": ["ChemRICH"]}]}
    enriched = enrich_plan_contracts(plan)
    assert enriched["steps"][0]["input_contract"]["required_fields"] == ["pvalue"]


def test_annotated_quantitative_matrix_remains_usable_for_statistics(tmp_path):
    table = tmp_path / "features.csv"
    table.write_text("feature_id,mz,rt_med,SMILES,S1,S2\nf1,100,20,CCO,10,12\n")
    _, profile = detect(str(table))
    assert "feature_table_directory" in _profile_artifacts(profile)


@pytest.mark.parametrize("tool", ["MZMine-GirdMass", "MZMine-ADAP", "KPIC", "PITracer", "TracMass", "PeakOnly"])
def test_per_run_detection_never_guarantees_an_aligned_matrix(tool):
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    from src.type_planner import TypePlanner, output_artifacts

    outputs = output_artifacts(get_catalog_entry("feature_detection", tool))
    graph = TypePlanner(CATALOG_ENTRIES)
    assert "CAMERA" in graph.available(outputs)
    assert "FFT-based" in graph.available(outputs)
    assert not {"kNN", "RAMClust", "mixOmics", "WaveICA", "IsoXpress"} & graph.available(outputs)
    assert "FBMN" not in graph.available(outputs | {"mgf_file"})


@pytest.mark.parametrize("tool", ["FFT-based", "DTW-based", "XCMS-LOESS", "CAMERA", "mzAnnotation"])
def test_matrix_preservation_depends_on_actual_input(tool):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner, output_artifacts

    entry = next(item for item in CATALOG_ENTRIES if item["keyword"] == tool)
    graph = TypePlanner(CATALOG_ENTRIES)
    for input_kind, can_analyze in [("peak_table_directory", False), ("feature_table_directory", True)]:
        outputs = output_artifacts(entry, input_artifacts={input_kind})
        assert ("mixOmics" in graph.available(outputs)) is can_analyze


def test_compiler_keeps_raw_peak_lineage_through_rt_correction():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["KPIC"],
         "input_filename": "input", "output_filename": "peaks"},
        {"step_number": 2, "stage": "peak_alignment", "tools": ["FFT-based"],
         "input_filename": "peaks", "output_filename": "corrected"},
        {"step_number": 3, "stage": "statistical_analysis", "tools": ["mixOmics"],
         "input_filename": "corrected", "output_filename": "statistics"},
    ]}
    errors = [row for row in validate_plan(plan, {"stage": "converted", "kinds": ["mzml"]})
              if row["status"] == "error"]
    assert len(errors) == 1 and errors[0]["tool"] == "mixOmics"


def test_compiler_preserves_real_matrix_through_rt_correction():
    from plan.validate_tools import validate_plan

    plan = {"steps": [
        {"step_number": 1, "stage": "feature_detection", "tools": ["XCMS-Centwave"],
         "input_filename": "input", "output_filename": "matrix"},
        {"step_number": 2, "stage": "peak_alignment", "tools": ["FFT-based"],
         "input_filename": "matrix", "output_filename": "corrected"},
        {"step_number": 3, "stage": "statistical_analysis", "tools": ["mixOmics"],
         "input_filename": "corrected", "output_filename": "statistics"},
    ]}
    assert all(row["status"] == "ok" for row in validate_plan(plan, {"stage": "converted", "kinds": ["mzml"]}))


@pytest.mark.parametrize("tool", ["MetDNA", "E-SGMN", "NEIMS"])
def test_unimplemented_tools_are_not_executable_graph_nodes(tool):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner, runtime_available
    from plan.validate_tools import validate_tool

    entry = next(item for item in CATALOG_ENTRIES if item["keyword"] == tool)
    assert not runtime_available(entry)
    assert tool not in TypePlanner(CATALOG_ENTRIES).reachable({"mgf_file", "feature_table_directory"})
    assert validate_tool(tool, "unknown_identification")["status"] != "ok"


def test_detected_long_table_cannot_start_matrix_tools(tmp_path):
    from src.tool_catalog import CATALOG_ENTRIES
    from src.type_planner import TypePlanner

    path = tmp_path / "peaks.csv"
    path.write_text("feature_id,mz,rt,sample,intensity\nF1,100,10,S1,20\nF1,100,12,S2,30\n")
    _, profile = detect(str(path))
    available = TypePlanner(CATALOG_ENTRIES).available(_profile_artifacts(profile))
    assert "FFT-based" in available
    assert "mixOmics" not in available


@pytest.mark.parametrize("tool,header", [("Reactome", "Feature_ID,SMILES"), ("BioCyc", "feature_id,chebi_id")])
def test_external_pathway_input_requires_its_database_identifiers(tool, header, tmp_path):
    from plan.validate_tools import validate_plan

    path = tmp_path / "annotations.csv"
    path.write_text(header + "\n001,CCO\n")
    _, profile = detect(str(path))
    plan = {"steps": [{"step_number": 1, "stage": "pathway_analysis", "tools": [tool],
                       "input_filename": str(path), "output_filename": "pathways"}]}
    assert any(row["status"] == "error" and row["type"] == "input_contract"
               for row in validate_plan(plan, profile))
