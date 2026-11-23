from scripts.compat.paper_method_extractor_V4 import KEYWORDS, PIPELINE_STAGES
from src.tool_catalog import (
    CATALOG_ENTRIES,
    STAGE_DEFINITIONS,
    get_catalog_entry,
)
from src.tool_registry import get_tool_registry, reset_cache


EXPECTED_STAGE_KEYWORDS = {
    "data_conversion": [
        "ProteoWizard", "ThermoRawFileParser", "msconvert", "OpenMS FileConverter",
        "Bruker timsconvert",
    ],
    "feature_detection": [
        "XCMS-Centwave", "MZMine-GirdMass", "MZMine-ADAP", "MZMine-Pipeline",
        "OpenMS-PeakPicking", "OpenMS-FeatureFinderMetabo", "KPIC", "PITracer", "TracMass",
        "PeakOnly", "LCMS-Signal-Diagnostics", "LCMS-Source-Signal-Survey",
    ],
    "redundant_filtering": ["CAMERA", "RAMClust", "mzAnnotation"],
    "isotope_analysis": ["IsoXpress", "OpenMS-IsotopeTools", "TarMet", "AssayR"],
    "peak_alignment": [
        "XCMS-Obiwarp", "XCMS-LOESS", "MZMine-JointAligner", "OpenMS-PeakGroup",
        "FFT-based", "DTW-based",
    ],
    "missing_value_imputation": ["kNN", "MissForest", "Bayesian PCA"],
    "batch_correction": ["WaveICA", "MetNormalizer", "MetaboGroupS"],
    "matrix_normalization": ["Internal-standard ratio"],
    "statistical_analysis": [
        "metaX", "mixOmics", "scikit-learn", "SIMCA", "DeepLearning-based",
    ],
    "differential_feature_extraction": ["extract_differential_features"],
    "library_matching": [
        "Jaccard", "Cosine", "Spectral entropy", "Spec2Vec", "MS2DeepScore", "BLINK",
        "MS-BERT",
    ],
    "unknown_identification": [
        "CFM-ID", "SIRIUS", "MS-Finder", "DeepMASS", "CSU-MS2", "MetDNA", "E-SGMN",
        "NEIMS",
    ],
    "network_analysis": ["GNPS", "FBMN", "MS2LDA", "MolNetEnhancer"],
    "enrichment_analysis": ["MetaboAnalyst", "mummichog", "GSEA", "ChemRICH"],
    "pathway_analysis": ["HMDB", "KEGG", "Reactome", "BioCyc"],
}
EXPECTED_KEYWORDS = [
    keyword
    for stage_keywords in EXPECTED_STAGE_KEYWORDS.values()
    for keyword in stage_keywords
]


def test_mzmine_ms2_requires_explicit_official_workflow():
    from src.type_planner import output_artifacts
    from plan.type_repair import _params_enabling_conditional_outputs

    entry = get_catalog_entry("feature_detection", "MZMine-Pipeline")
    for params in ({"export_ms2": True}, {"workflow": "legacy", "export_ms2": True}):
        assert "mgf_file" not in output_artifacts(entry, params)
        assert _params_enabling_conditional_outputs(
            entry, params, {"mzml_directory"},
            [{"artifact_type": "mgf_file", "step": 2, "tool": "FBMN"}],
        ) is None
    assert "mgf_file" in output_artifacts(entry, {"workflow": "official", "export_ms2": True})


def test_catalog_has_exactly_66_unique_keywords():
    keywords = [entry["keyword"] for entry in CATALOG_ENTRIES]

    assert len(keywords) == 70
    assert len(set(keywords)) == 70
    assert keywords == EXPECTED_KEYWORDS
    assert KEYWORDS == keywords
    assert "MZMine-GirdMass" in keywords
    assert "MZMine-Pipeline" in keywords


def test_every_keyword_has_exactly_one_pipeline_stage():
    classified = [
        keyword
        for stage in PIPELINE_STAGES.values()
        for keyword in stage["keywords"]
    ]

    assert len(classified) == len(KEYWORDS)
    assert set(classified) == set(KEYWORDS)
    assert {
        stage: definition["keywords"]
        for stage, definition in PIPELINE_STAGES.items()
    } == EXPECTED_STAGE_KEYWORDS


def test_unsupported_keywords_are_explicit_and_exact():
    unsupported = {
        entry["keyword"]
        for entry in CATALOG_ENTRIES
        if entry["support_status"] == "unsupported"
    }

    # These three registered stubs unconditionally raise ToolRestrictedError;
    # they cannot be offered as executable graph nodes.
    assert unsupported == {"Bruker timsconvert", "MS-Finder", "MetDNA", "E-SGMN", "NEIMS"}
    for keyword in unsupported:
        stage = next(entry["stage"] for entry in CATALOG_ENTRIES if entry["keyword"] == keyword)
        assert get_catalog_entry(stage=stage, keyword=keyword)["mcp_tools"] == []


def test_supported_mappings_match_live_registry_and_category():
    reset_cache()
    registry = get_tool_registry()

    for entry in CATALOG_ENTRIES:
        if entry["support_status"] == "unsupported":
            continue
        expected_category = STAGE_DEFINITIONS[entry["stage"]]["mcp_category"]
        assert entry["mcp_tools"], entry["keyword"]
        for tool_name in entry["mcp_tools"]:
            assert tool_name in registry, (entry["keyword"], tool_name)
            assert registry[tool_name]["category"] == expected_category
            assert entry["primary_input"]["parameter"] in registry[tool_name]["params"]
            assert entry["primary_output"]["parameter"] in registry[tool_name]["params"]


def test_catalog_does_not_copy_mcp_parameter_defaults():
    for entry in CATALOG_ENTRIES:
        assert "defaults" not in entry
        assert "parameters" not in entry
        for endpoint in [entry["primary_input"], entry["primary_output"]]:
            assert "default" not in endpoint
