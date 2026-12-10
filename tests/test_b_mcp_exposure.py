"""B public exposure: only actual new five-module script frontdoors.

The stdio fixture replaces the external XCMS boundary and the ORA library loader
only. GNPS-derived local networking and ORA statistics execute their real producers.
"""
from __future__ import annotations

import asyncio
import functools
import hashlib
import importlib
import inspect
import json
import os
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
RESTORED_CONVERSION_NAMES = {"convert_raw_to_mzml_msconvert", "convert_raw_to_mzml_ThermoRawFileParser"}
EXPECTED = RESTORED_CONVERSION_NAMES | {
    "ms_preprocessing_xcms", "ms_preprocessing_mzmine", "ms_preprocessing_openms",
    "pre_statistics_general_pipeline",
    "pre_statistics_qc_pipeline", "pre_statistics_batch_pipeline",
    "statistics_univariate_two_group", "statistics_univariate_multi_group",
    "statistics_unsupervised_pca", "statistics_unsupervised_hca",
    "statistics_supervised_pls_da", "statistics_supervised_opls_da",
    "statistics_validation_plsda_fold", "statistics_differential_selection",
    "statistics_longitudinal_two_factor_anova", "statistics_longitudinal_mixed_effects",
    "statistics_visualization_volcano", "statistics_visualization_heatmap",
    "identification_gnps", "identification_sirius", "identification_cfmid",
    "identification_annotation_consensus", "pathway_enrichment_ora",
    "pathway_enrichment_gsea", "pathway_enrichment_topology",
    "pathway_enrichment_network", "pathway_enrichment_mummichog",
}
RETAINED_SCHEMA_HASHES = {'identification_annotation_consensus': '8b55eb221922c1fa78c761c01a1321003eb38079184bdd57b98f9167d7f004ce',
 'pathway_enrichment_gsea': '2ee684158c5c15d6807b578be76b78e1132abdf8fa0b5cc4a0f0c9040da34630',
 'pathway_enrichment_mummichog': 'e33bf5c1066fa7463227f68ffec4d5acc90ee48ec48e5b83263625e74158a9eb',
 'pathway_enrichment_network': 'bb7ed28bd31d6afbb0e9976d976787cafe10063930e078a3c71223880dd1d00b',
 'pathway_enrichment_topology': '259291045e9cafd89b586e89905f33626ca0be93275592acd7e950cb1eb1b467',
 'pre_statistics_batch_pipeline': '138260563aa13fa67a70f414eff959fdaa0e7751096be75704fb8c349d64d3dc',
 'pre_statistics_qc_pipeline': '233272a2ee6817af06ef839a70ea3b2db4ee7bc689a3f88735ffe4d1b207a2b0',
 'statistics_differential_selection': 'e6209029de6a95a939b0e0fefb8dd058a25f183369fb7612c2c2b31a29b6d3ab',
 'statistics_longitudinal_mixed_effects': 'ead71d68f192801237f27ba006cc0809ffc7ad77335c8f6e80de6e1d40a1ad9b',
 'statistics_longitudinal_two_factor_anova': 'c2f8f4669e53b10a0d40ae4a6b6f6913847d2de0bee9f411aa062944645bf1c5',
 'statistics_supervised_opls_da': '8dba9317c9497132af2aaabf9f6bb38ead29d7f0f5b69140fc464c650deca3c1',
 'statistics_supervised_pls_da': '9c86999dbb46a22a9dff1a6823803ce41ceec199260636cf4a4f236b6651f7f3',
 'statistics_univariate_multi_group': '1ee84312a471334e9d7a1db2577e280cb3cd08889d0acc8d82b9a534d367e61f',
 'statistics_univariate_two_group': 'c02db9d2a850e76209802e722ae2a8d702e01b9bd78cd5b38dde069deab62b41',
 'statistics_unsupervised_hca': 'd751fa7f818efa32c95d0cb843127516f2681a8a9a3877eeac71962ebe2bab13',
 'statistics_unsupervised_pca': 'eb35b752f345b9efdbd4e96dc820dffe024818602a56677620da8a2d0837ab40',
 'statistics_validation_plsda_fold': '534dc9fd6f4af51568c47d7b7e490504d70771e2407e58ae91328e7e1491df3c',
 'statistics_visualization_heatmap': '9f1be2741bfcc8c1197d39471c578469a464c14de5b22210baf7ebe5fe0abf35',
 'statistics_visualization_volcano': 'b3834612867dce35c3c90ba94df1629bec8b873b86468d7abd295a9825ffe824'}
RETIRED_NAMES = ['align_features_mzmine_joint_aligner',
 'batch_effect_correction_metabogroups',
 'batch_effect_correction_metnormalizer',
 'batch_effect_correction_waveica',
 'cfm_id_annotation',
 'convert_raw_to_mzml_OpenMS_FileConverter',
 'csu_ms2_annotation',
 'data_preprocessing_kpic',
 'data_preprocessing_mzmine',
 'data_preprocessing_openms',
 'data_preprocessing_peakonly',
 'data_preprocessing_pitracer',
 'data_preprocessing_tracmass',
 'data_preprocessing_xcms',
 'data_transformation_proteowizard',
 'data_transformation_proteowizard_batch',
 'deepmass_annotation',
 'e_sgmn_annotation',
 'enrichment_analysis_chemrich',
 'enrichment_analysis_gsea',
 'enrichment_analysis_metaboanalyst',
 'enrichment_analysis_mummichog',
 'extract_differential_features',
 'feature_detection_openms',
 'feature_filtering_and_missing_value_imputation_knn',
 'isotope_analysis_openms',
 'isotope_identification_assayr',
 'isotope_identification_isoxpress',
 'isotope_identification_tarmet',
 'kegg_compound_enrichment',
 'lcms_signal_diagnostics',
 'lcms_source_signal_survey',
 'library_match_blink',
 'library_match_cosine',
 'library_match_jaccard',
 'library_match_ms2deepscore',
 'library_match_msbert',
 'library_match_spec2vec',
 'library_match_spectral_entropy',
 'metdna_annotation',
 'missing_value_imputation_bpca',
 'missing_value_imputation_missforest',
 'molecular_networking_fbmn',
 'molecular_networking_gnps',
 'molecular_networking_molnetenhancer',
 'molecular_networking_ms2lda',
 'neims_annotation',
 'normalize_quantitative_matrix',
 'pathway_analysis_biocyc',
 'pathway_analysis_hmdb',
 'pathway_analysis_kegg',
 'pathway_analysis_reactome',
 'pathway_enrichment_chemrich',
 'pathway_enrichment_metaboanalyst_ora',
 'peak_alignment_dtw',
 'peak_alignment_fft',
 'peak_alignment_xcms_loess',
 'peak_alignment_xcms_loess_peakgroups',
 'peak_alignment_xcms_obiwarp',
 'peak_detection_mzmine_adap',
 'peak_detection_mzmine_gridmass',
 'peak_group_alignment_openms',
 'peak_picking_openms',
 'preprocess_feature_matrix',
 'redundant_feature_filtering_camera',
 'redundant_feature_filtering_mzannotation',
 'redundant_feature_filtering_pipeline',
 'redundant_feature_filtering_ramclust',
 'sirius_annotation',
 'spectral_annotation',
 'statistical_analysis_dl',
 'statistical_analysis_metaboanalyst',
 'statistical_analysis_metax',
 'statistical_analysis_mixomics',
 'statistical_analysis_simca',
 'statistical_analysis_sklearn',
 'statistics_validation_subject_permutation']


def _run(coroutine):
    return asyncio.run(coroutine)


def _allocated(tmp_path):
    from src.run_directories import create_run_directory
    return create_run_directory(tmp_path)


def test_exact_public_names_and_active_catalog_are_one_source():
    from src.mcp_server.server import mcp, REGISTERED_TOOL_GROUPS
    from src.tool_catalog import CATALOG_ENTRIES
    names = {tool.name for tool in _run(mcp.list_tools())}
    assert names == EXPECTED
    assert names == {n for e in CATALOG_ENTRIES for n in e["mcp_tools"]}
    raw = json.loads((ROOT / "src/tool_catalog.json").read_text())
    assert names == {n for e in raw["tools"] for n in e["mcp_tools"]}
    assert {k: len(v) for k, v in REGISTERED_TOOL_GROUPS.items()} == {
        "data_conversion": 2, "ms_preprocessing": 3, "pre_statistics": 3, "statistics": 12,
        "identification": 4, "pathway_enrichment": 5}
    statistics = [e for e in CATALOG_ENTRIES if e["module"] == "03_statistics"]
    assert {e["submodule"] for e in statistics} == {
        "univariate", "unsupervised", "supervised", "validation", "differential",
        "longitudinal", "visualization"}


def test_retained_schemas_preserve_existing_fields_and_allow_candidate_connection():
    from src.mcp_server.server import mcp
    tools = {tool.name: tool for tool in _run(mcp.list_tools())}
    for name, expected in RETAINED_SCHEMA_HASHES.items():
        schema = json.loads(json.dumps(tools[name].inputSchema))
        connection_parameter = {
            "pathway_enrichment_network": "annotation_candidates_dir",
            "pathway_enrichment_topology": "annotation_candidates_dir",
            # Previously added independent VIP input is also optional; all
            # original fields retain their exact recorded schema below.
            "statistics_differential_selection": "vip_input_dir",
        }.get(name)
        if connection_parameter:
            candidate = schema["properties"].pop(connection_parameter)
            assert candidate["default"] is None
            assert {item["type"] for item in candidate["anyOf"]} == {"string", "null"}
            assert connection_parameter not in schema.get("required", [])
        observed = hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()
        assert observed == expected, name


def test_retired_semantic_catalog_names_are_not_resolved():
    from src.tool_catalog import CATALOG_ENTRIES, get_catalog_entry
    for entry in CATALOG_ENTRIES:
        for retired in ("XCMS-Centwave", "MZMine-Pipeline", "Cosine", "MetaboAnalyst",
                        "ChemRICH", "statistics_validation_subject_permutation"):
            with pytest.raises(KeyError):
                get_catalog_entry(entry["stage"], retired)


def test_legacy_python_functions_remain_available():
    from src.mcp_server import server
    from src.tools.identification import library_matching
    from src.tools.statistics.validation.permutation_design import assess_subject_permutation_eligibility
    for name in ("data_preprocessing_xcms_tool", "data_preprocessing_openms_tool",
                 "data_preprocessing_mzmine_tool", "library_match_cosine_tool"):
        assert callable(getattr(server, name))
    assert callable(library_matching.cosine)
    assert callable(assess_subject_permutation_eligibility)


def _dispatch_cases():
    # Static JSON read keeps collection independent of server assembly/imports.
    entries = json.loads((ROOT / "src/tool_catalog.json").read_text())["tools"]
    return [(e["keyword"], route) for e in entries for route in e.get("dispatch", {}).get("routes", [])]


@pytest.mark.parametrize("name,route", _dispatch_cases(),
                         ids=lambda value: value if isinstance(value, str) else str(value["when"]))
def test_every_consolidated_route_calls_its_real_owner_once(name, route, tmp_path, monkeypatch):
    from src.mcp_server.registrations import frontdoors
    target = route["implementation"]
    module = importlib.import_module(target["module"])
    producer = getattr(module, target["callable"])
    observed = []

    @functools.wraps(producer)
    def fixture(**kwargs):
        binding = inspect.signature(producer).bind(**kwargs)
        binding.apply_defaults()
        observed.append(dict(binding.arguments))
        (Path(kwargs["output_dir"]) / "fixture_owner.json").write_text(json.dumps(target))
        return {"fixture_boundary": True}

    monkeypatch.setattr(module, target["callable"], fixture)
    inputs = {endpoint["parameter"]: str(tmp_path / endpoint["parameter"])
              for endpoint in [route["primary_input"], *route["additional_inputs"]]}
    if "annotation_csv" in inputs:
        inputs["annotation_csv"] = None
    output = _allocated(tmp_path)
    arguments = {**inputs, "output_dir": str(output), **route["when"]}
    payload = json.loads(_run(getattr(frontdoors, name + "_tool")(**arguments)))
    assert len(observed) == 1
    assert payload["tool"] == name
    assert payload["implementation"] == target["module"] + "." + target["callable"]
    assert payload["backend_identity"]["backend_tool"] == route["backend_tool"]
    for key, value in inputs.items():
        assert observed[0][key] == value
    if name == "identification_gnps":
        assert payload["backend_identity"]["remote_GNPS"] is False


@pytest.mark.parametrize("kwargs", [
    {"operation": "library_match", "input_dir": "input"},
    {"operation": "spec2vec", "input_dir": "input"},
    {"operation": "msbert", "input_dir": "input"},
    {"operation": "fbmn", "input_mgf": "query.mgf"},
    {"operation": "classical_network", "input_mgf": "query.mgf", "method": "cosine"},
    {"operation": "library_match", "method": "cosine", "input_mgf": "query.mgf"},
    {"operation": "library_match", "method": "unknown", "input_dir": "input"},
    {"operation": "not_a_real_operation"},
])
def test_gnps_rejects_missing_or_inapplicable_inputs_before_backend(kwargs, tmp_path, monkeypatch):
    from src.mcp_server.registrations import frontdoors
    def forbidden(*args, **kwargs):
        raise AssertionError("backend must not run")
    monkeypatch.setattr(frontdoors, "_invoke", forbidden)
    with pytest.raises((ValueError, TypeError)):
        _run(frontdoors.identification_gnps_tool(output_dir=str(_allocated(tmp_path)), **kwargs))


def test_ora_rejects_unsupported_pair_and_preprocessing_parameter_override(tmp_path, monkeypatch):
    from src.mcp_server.registrations import frontdoors
    def forbidden(*args, **kwargs):
        raise AssertionError("backend must not run")
    monkeypatch.setattr(frontdoors, "_invoke", forbidden)
    with pytest.raises(ValueError, match="dispatch"):
        _run(frontdoors.pathway_enrichment_ora_tool("input", str(_allocated(tmp_path)),
                                                   "metaboanalyst_style", "hmdb"))
    with pytest.raises(ValueError, match="cannot override"):
        _run(frontdoors.ms_preprocessing_xcms_tool("input", str(_allocated(tmp_path)),
                                                  {"input_dir": "other"}))


def test_shared_route_resolver_is_conservative_and_returns_a_copy():
    from src.tool_catalog import CATALOG_ENTRIES, resolve_dispatch_route
    entry = next(e for e in CATALOG_ENTRIES if e["keyword"] == "identification_gnps")
    assert resolve_dispatch_route(entry, {}, strict=False) is None
    with pytest.raises(ValueError):
        resolve_dispatch_route(entry, {})
    route = resolve_dispatch_route(entry, {"operation": "classical_network"})
    route["when"]["operation"] = "changed"
    assert resolve_dispatch_route(entry, {"operation": "classical_network"})["when"]["operation"] == "classical_network"


def _stdio_fixture_main():
    # All patches are local test boundaries, visibly identified in the results.
    from contextlib import redirect_stdout
    with redirect_stdout(sys.stderr):
        from src.tools.ms_preprocessing import xcms
        from src.tools.pathway_enrichment import _enrichment
        from src.tools.identification import _gnps
        _gnps.generate_network_figures = lambda **kwargs: None

        @functools.wraps(xcms.data_preprocessing_xcms_impl)
        def fixture_xcms(input_dir, output_dir, **parameters):
            (Path(output_dir) / "fixture_preprocessing.json").write_text(json.dumps({
                "input_dir": input_dir, "parameters": parameters,
                "execution": "local fixture boundary; XCMS/R not executed"}))
        xcms.data_preprocessing_xcms_impl = fixture_xcms
        pathways = {"fixture_A": {"C00001", "C00002", "C00003"},
                    "fixture_B": {"C00004", "C00005", "C00006"}}
        _enrichment._load_compound_pathway = lambda: (
            {c: {p} for p, members in pathways.items() for c in members}, pathways)
        from src.mcp_stdio_bootstrap import main
    raise SystemExit(main(["--label", "exposure-local-fixtures"]))


def test_real_stdio_publication_local_calls_and_retired_name_rejection(tmp_path):
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from scipy.stats import hypergeom
    import pandas as pd

    inputs = _allocated(tmp_path)
    mgf = "BEGIN IONS\nTITLE=F1\nFEATURE_ID=F1\nPEPMASS=301\nRTINSECONDS=120\n50 100\n75 200\n100 150\n150 80\n200 60\nEND IONS\n"
    (inputs / "differential_spectra.mgf").write_text(mgf + mgf.replace("F1", "F2"))
    pd.DataFrame({"feature_id": ["F1"], "mz": [301.0], "rt_med": [120.0]}).to_csv(
        inputs / "differential_feature_table.csv", index=False)
    statistics = inputs / "statistical_analysis_metax_result.csv"
    pd.DataFrame({"feature_id": [f"F{i}" for i in range(6)],
                  "pvalue": [0.001, 0.002, 0.9, 0.9, 0.9, 0.9],
                  "kegg_id": [f"C0000{i}" for i in range(1, 7)]}).to_csv(statistics, index=False)
    outputs = {name: _allocated(tmp_path) for name in ("preprocessing", "matching", "ora")}


    async def exercise():
        env = {**os.environ, "PYTHONPATH": str(ROOT), "MPLBACKEND": "Agg"}
        params = StdioServerParameters(command=sys.executable,
                                      args=[str(Path(__file__).resolve()), "--stdio-fixture"],
                                      env=env, cwd=str(ROOT))
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                listed = await session.list_tools()
                assert {tool.name for tool in listed.tools} == EXPECTED
                results = {}
                calls = {
                    "ms_preprocessing_xcms": {"input_dir": str(inputs), "output_dir": str(outputs["preprocessing"]), "parameters": {"ppm": 7.5}},
                    "identification_gnps": {"operation": "classical_network", "input_mgf": str(inputs / "differential_spectra.mgf"), "output_dir": str(outputs["matching"]), "parameters": {"min_matched_peaks": 3, "filter_precursor_window": False}},
                    "pathway_enrichment_ora": {"input_dir": str(statistics), "output_dir": str(outputs["ora"]), "backend": "metaboanalyst_style", "database": "kegg", "parameters": {"min_gs": 3}},
                    "statistics_univariate_two_group": {"table": [{"f1": 1.0}, {"f1": 1.5}, {"f1": 2.0}, {"f1": 5.0}, {"f1": 6.0}, {"f1": 7.0}], "feature_ids": ["f1"], "rows": ["A", "A", "A", "B", "B", "B"], "feature_namespace": "fixture", "contrast_id": "A_vs_B"},
                }
                for name, arguments in calls.items():
                    response = await session.call_tool(name, arguments)
                    assert not response.isError, (name, response)
                    results[name] = json.loads(next(c.text for c in response.content if c.type == "text"))
                for name in RETIRED_NAMES:
                    response = await session.call_tool(name, {})
                    assert response.isError, name
                    results[name] = {"isError": response.isError, "content": [c.text for c in response.content if c.type == "text"]}
                for operation in ("library_match", "spec2vec", "msbert"):
                    response = await session.call_tool("identification_gnps", {
                        "operation": operation, "output_dir": str(outputs["matching"]),
                        "input_dir": str(inputs)})
                    assert response.isError, operation
                    results["blocked_operation:" + operation] = {"isError": response.isError}
                return listed, results

    listed, results = _run(exercise())
    assert json.loads((outputs["preprocessing"] / "fixture_preprocessing.json").read_text())["parameters"]["ppm"] == 7.5
    matches = pd.read_csv(outputs["matching"] / "network_edges.csv")
    assert len(matches) >= 1
    ora = pd.read_csv(outputs["ora"] / "enrichment_analysis_metaboanalyst_result.csv")
    assert ora.iloc[0]["raw_p"] == pytest.approx(hypergeom.sf(1, 6, 3, 2), rel=1e-6)
    evidence = os.environ.get("MOA_EXPOSURE_EVIDENCE")
    if evidence:
        directory = Path(evidence)
        (directory / "stdio-list-tools.json").write_text(json.dumps({t.name: {"parameters": t.inputSchema, "description": t.description} for t in listed.tools}, indent=2))
        (directory / "stdio-call-results.json").write_text(json.dumps(results, indent=2))
        (directory / "stdio-fixture-evidence.json").write_text(json.dumps({"outputs": {k: str(v) for k, v in outputs.items()}, "ora_raw_p": float(ora.iloc[0]["raw_p"]), "local_network_edges": len(matches), "plot_boundary": "fixture; C plotting not executed", "external_software_executed": False, "resource_loader": "local fixture"}, indent=2))


if __name__ == "__main__" and sys.argv[1:] == ["--stdio-fixture"]:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    _stdio_fixture_main()
