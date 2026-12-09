"""03+04 consumption through maintained pathway entrypoints, without live LLMs."""
import asyncio
import json

import pandas as pd
import pytest

from src.tools.pathway_enrichment import _enrichment as enrichment

KEY_A = "AAAAAAAAAAAAAA-BBBBBBBBBB-C"
KEY_B = "DDDDDDDDDDDDDD-EEEEEEEEEE-F"
KEY_ISOMER = "AAAAAAAAAAAAAA-GGGGGGGGGG-H"


def inputs(tmp_path):
    stats = tmp_path / "statistics"
    annotations = tmp_path / "annotations"
    stats.mkdir()
    annotations.mkdir()
    pd.DataFrame({
        "feature_namespace": ["run-one"] * 4,
        "feature_id": ["001", "002", "003", "004"],
        "pvalue": [0.001, 0.9, 0.001, 0.8],
        "log2FC": [2., -1., 1., -2.], "mz": [100., 200., 300., 400.],
        "selected": [True, False, False, False], "contrast_id": ["a_vs_b"] * 4,
    }).to_csv(stats / "differential_selection_statistics.csv", index=False)
    pd.DataFrame({
        "feature_namespace": ["run-one"] * 4,
        "feature_id": ["001", "001", "002", "003"],
        "InChIKey": [KEY_A, KEY_A, KEY_B, KEY_B],
        "kegg_id": ["C00001", "C00001", "C00002", "C00002"],
        "chebi_id": ["CHEBI:1", "CHEBI:1", "CHEBI:2", "CHEBI:2"],
        "chemical_class": ["classA"] * 4,
        "tool": ["sourceA", "sourceB", "sourceA", "sourceA"],
        "pvalue": [0.99] * 4,  # annotation metadata must never overwrite statistics
    }).to_csv(annotations / "annotation_candidates.csv", index=False)
    return stats, annotations


def test_mcp_ora_connects_both_outputs_and_uses_joint_selection(tmp_path, monkeypatch):
    from src.mcp_server.registrations.pathway_enrichment import register_pathway_enrichment

    class Registry:
        def __init__(self):
            self.tools = {}

        def tool(self, *, name, **kwargs):
            def register(fn):
                self.tools[name] = fn
                return fn
            return register

    stats, annotations = inputs(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}, "C00003": {"P2"}},
        {"P1": {"C00001", "C00002"}, "P2": {"C00003"}},
    ))
    registry = Registry()
    register_pathway_enrichment(registry)
    asyncio.run(registry.tools["pathway_enrichment_metaboanalyst_ora"](
        str(stats), str(out), {"annotation_candidates_dir": str(annotations), "min_gs": 1}))
    audit = json.loads((out / "pathway_input_audit.json").read_text())
    assert audit["n_background_features"] == 4
    assert audit["n_candidate_rows"] == 4
    assert audit["n_mapped_compounds"] == 2
    assert audit["n_query_compounds"] == 1
    assert audit["selection_source"] == "selected"
    full = pd.read_csv(out / "pathway_statistics_background.csv", dtype={"feature_id": str})
    assert full.feature_id.tolist() == ["001", "002", "003", "004"]
    assert full.pvalue.tolist() == [0.001, 0.9, 0.001, 0.8]
    assert pd.isna(full.loc[3, "kegg_id"])
    result = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
    assert result.hits.tolist() == [1]  # the small pvalue for 003 must not bypass selected=False
    assert "background_mapped=2" in (out / "enrichment_analysis_metaboanalyst_summary.txt").read_text()


def test_gsea_keeps_all_feature_ranks_after_join(tmp_path, monkeypatch):
    stats, annotations = inputs(tmp_path)
    monkeypatch.setattr(enrichment, "_run_r_script", lambda script: False)
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}}, {"P1": {"C00001", "C00002"}}))
    out = tmp_path / "out"
    enrichment.enrichment_analysis_gsea_impl(str(stats), str(out), min_gs=1, n_perm=10,
                                             annotation_candidates_dir=str(annotations))
    ranks = pd.read_csv(out / "gsea_ranks.tsv", sep="\t", dtype=str)
    assert len(ranks) == 4
    assert set(ranks.iloc[:, 0]) == {"001", "002", "003", "004"}


@pytest.mark.parametrize("defect,match", [
    ("namespace", "namespace"), ("subset", "全量|背景"),
    ("contrast", "contrast"), ("missing_namespace", "namespace"),
])
def test_invalid_sources_fail_before_analysis(tmp_path, defect, match):
    stats, annotations = inputs(tmp_path)
    sp = stats / "differential_selection_statistics.csv"
    ap = annotations / "annotation_candidates.csv"
    if defect == "namespace":
        frame = pd.read_csv(ap, dtype=str)
        frame["feature_namespace"] = "other-run"
        frame.to_csv(ap, index=False)
    elif defect == "subset":
        subset = stats / "differential_selection_selected.csv"
        pd.read_csv(sp).iloc[:1].to_csv(subset, index=False)
        stats = subset
    elif defect == "contrast":
        frame = pd.read_csv(sp, dtype=str)
        frame.loc[0, "contrast_id"] = "other-comparison"
        frame.to_csv(sp, index=False)
    else:
        pd.read_csv(sp, dtype=str).drop(columns="feature_namespace").to_csv(sp, index=False)
    with pytest.raises(ValueError, match=match):
        enrichment.enrichment_analysis_metaboanalyst_impl(
            str(stats), str(tmp_path / "out"), annotation_candidates_dir=str(annotations))


def test_isomers_are_retained_and_excluded_from_unambiguous_mapping(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    ap = annotations / "annotation_candidates.csv"
    frame = pd.read_csv(ap, dtype=str)
    frame.loc[1, "InChIKey"] = KEY_ISOMER
    frame.to_csv(ap, index=False)
    prepared = prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))
    assert len(prepared.candidate_annotations) == 4
    assert pd.isna(prepared.full_background.loc[0, "kegg_id"])
    assert prepared.audit["n_excluded_ambiguous_features"] == 1
    assert prepared.audit["n_mapped_compounds"] == 1


def test_explicit_zero_selected_is_legal(tmp_path, monkeypatch):
    stats, annotations = inputs(tmp_path)
    path = stats / "differential_selection_statistics.csv"
    frame = pd.read_csv(path, dtype=str)
    frame["selected"] = False
    frame.to_csv(path, index=False)
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}}, {"P1": {"C00001", "C00002"}}))
    out = tmp_path / "out"
    enrichment.enrichment_analysis_metaboanalyst_impl(str(stats), str(out), min_gs=1,
                                                     annotation_candidates_dir=str(annotations))
    assert pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv").empty
    assert json.loads((out / "pathway_input_audit.json").read_text())["n_background_features"] == 4


def test_current_ora_frontdoor_returns_connection_evidence(tmp_path, monkeypatch):
    from src.mcp_server.registrations.frontdoors import pathway_enrichment_ora_tool
    from src.run_directories import create_run_directory

    stats, annotations = inputs(tmp_path)
    out = create_run_directory(tmp_path / "runs")
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}}, {"P1": {"C00001", "C00002"}}))
    payload = json.loads(asyncio.run(pathway_enrichment_ora_tool(
        str(stats), str(out), "metaboanalyst_style", "kegg",
        {"annotation_candidates_dir": str(annotations), "min_gs": 1})))
    assert payload["tool"] == "pathway_enrichment_ora"
    assert payload["input_connection"]["n_background_features"] == 4
    assert payload["input_connection"]["n_query_compounds"] == 1


@pytest.mark.parametrize("method", ["mummichog", "chemrich"])
def test_other_enrichment_methods_consume_joined_inputs(tmp_path, monkeypatch, method):
    stats, annotations = inputs(tmp_path)
    monkeypatch.setattr(enrichment.shutil, "which", lambda *args: None)
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}}, {"P1": {"C00001", "C00002"}}))
    out = tmp_path / "out"
    params = {"n_perm": 10, "min_gs": 1} if method == "mummichog" else {"min_cluster_size": 1}
    getattr(enrichment, f"enrichment_analysis_{method}_impl")(
        str(stats), str(out), annotation_candidates_dir=str(annotations), **params)
    assert (out / f"enrichment_analysis_{method}_result.csv").is_file()
    assert json.loads((out / "pathway_input_audit.json").read_text())["n_background_features"] == 4


@pytest.mark.parametrize("method", ["topology", "network"])
def test_graph_methods_connect_statistics_and_exact_candidates(tmp_path, method):
    from tests.test_b_pathway_graph import IDS, _resource
    from src.tools.pathway_enrichment import network, topology

    stats, annotations = inputs(tmp_path)
    path = annotations / "annotation_candidates.csv"
    frame = pd.read_csv(path, dtype=str)
    frame["chebi_id"] = [IDS[0], IDS[0], IDS[1], IDS[1]]
    frame.to_csv(path, index=False)
    resource = _resource(tmp_path / "resource")
    out = tmp_path / "out"
    function = topology.topology_analysis if method == "topology" else network.network_analysis
    function(str(stats), str(out), annotation_candidates_dir=str(annotations), **resource)
    audit = json.loads((out / f"pathway_{method}_audit.json").read_text())
    assert (out / f"pathway_{method}_result.csv").is_file()
    connection = json.loads((out / "pathway_input_audit.json").read_text())
    assert connection["n_background_features"] == 4
    assert audit["species"] == "Homo sapiens"


@pytest.mark.parametrize("database,id_column,identifiers", [
    ("hmdb", "hmdb_id", ["HMDB0000001", "HMDB0000002"]),
    ("biocyc", "biocyc_id", ["CPD-1", "CPD-2"]),
    ("reactome", "chebi_id", ["CHEBI:1", "CHEBI:2"]),
])
def test_database_ora_routes_receive_selected_query_and_detected_universe(
    tmp_path, monkeypatch, database, id_column, identifiers,
):
    from src.tools.pathway_enrichment import _database_ora as db

    stats, annotations = inputs(tmp_path)
    path = annotations / "annotation_candidates.csv"
    frame = pd.read_csv(path, dtype=str)
    frame[id_column] = [identifiers[0], identifiers[0], identifiers[1], identifiers[1]]
    frame.to_csv(path, index=False)
    mapping = tmp_path / "mapping.tsv"
    mapping.write_text("1\tP1\n2\tP1\n")
    monkeypatch.setattr(db, "_resolve_db_mapping_tsv", lambda *args: str(mapping))
    monkeypatch.setattr(db, "_resolve_names_tsv", lambda *args: None)
    # Resource validation itself has separate real-resource tests; this test observes dispatch inputs.
    import src.tools.shared.pathway_resources as resources
    monkeypatch.setattr(resources, "validate_reactome_mapping", lambda *args: {})
    captured = {}

    def engine(query, mapping, names, result, *args, observed_universe=None):
        captured.update(query=query, background=observed_universe)
        pd.DataFrame(columns=db._RESULT_COLUMNS).to_csv(result, index=False)
        return {"background_mode": "observed_universe"}

    monkeypatch.setattr(db, "_run_ora_enricher", engine)
    monkeypatch.setattr(db, "_write_db_summary", lambda *args: None)
    params = {"use_online": False} if database == "reactome" else {}
    getattr(db, f"pathway_analysis_{database}_impl")(
        str(stats), str(tmp_path / "out"), annotation_candidates_dir=str(annotations), **params)
    expected = [v.removeprefix("CHEBI:") for v in identifiers]
    assert captured == {"query": expected[:1], "background": expected}


def test_supplied_background_cannot_expand_detection(tmp_path):
    stats, annotations = inputs(tmp_path)
    with pytest.raises(ValueError, match="outside the detected background"):
        enrichment.enrichment_analysis_metaboanalyst_impl(
            str(stats), str(tmp_path / "out"), annotation_candidates_dir=str(annotations),
            observed_universe=["C00001", "C99999"])


def test_namespace_comes_from_each_own_producer_view(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    for root, filename in [(stats, "differential_selection_statistics.csv"),
                           (annotations, "annotation_candidates.csv")]:
        path = root / filename
        pd.read_csv(path, dtype=str).drop(columns="feature_namespace").to_csv(path, index=False)
        (root / "_provenance").mkdir()
        (root / "_provenance/feature_views.json").write_text(json.dumps({
            "views": [{"kind": "statistics_input", "feature_namespace": "run-one"}]}))
    prepared = prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))
    assert len(prepared.full_background) == 4
    assert prepared.full_background.feature_namespace.eq("run-one").all()


def test_statistics_background_must_match_its_declared_full_view(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    (stats / "_provenance").mkdir()
    (stats / "_provenance/feature_views.json").write_text(json.dumps({"views": [{
        "kind": "statistics_full", "feature_namespace": "run-one",
        "feature_ids": ["001", "002", "003", "004", "005"],
    }]}))
    with pytest.raises(ValueError, match="full.*background|background.*view"):
        prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))


def test_explicit_inchikey_only_candidate_file_is_accepted(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    path = annotations / "only_structures.csv"
    pd.read_csv(annotations / "annotation_candidates.csv", dtype=str)[
        ["feature_namespace", "feature_id", "InChIKey"]].to_csv(path, index=False)
    prepared = prepare_pathway_input(str(stats), str(path), str(tmp_path / "out"))
    assert len(prepared.candidate_annotations) == 4


def test_pathway_audit_distinguishes_hit_features_from_unique_structures(tmp_path, monkeypatch):
    stats, annotations = inputs(tmp_path)
    sp = stats / "differential_selection_statistics.csv"
    table = pd.read_csv(sp, dtype=str)
    table["selected"] = [True, True, True, False]
    table.to_csv(sp, index=False)
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}}, {"P1": {"C00001", "C00002"}}))
    out = tmp_path / "out"
    enrichment.enrichment_analysis_metaboanalyst_impl(
        str(stats), str(out), annotation_candidates_dir=str(annotations), min_gs=1)
    audit = pd.read_csv(out / "pathway_mapping_audit.csv")
    row = audit.loc[audit.pathway_id == "P1"].iloc[0]
    assert row.hits_rows == 3
    assert row.hits_unique_identities == 2
    assert row.hits_candidate_rows == 4
    assert pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv").hits.tolist() == [2]


def test_differential_producer_carries_own_namespace_to_full_statistics(tmp_path):
    from tests.test_b_statistics_other import _feature_input, _selection, _two_group_values
    from src.measurement_provenance import load_feature_views, write_feature_views
    from src.tools.statistics.differential.feature_selection import select_differential_features

    values, groups = _two_group_values(tmp_path)
    _, metadata, samples = _feature_input(tmp_path, values, groups)
    write_feature_views(tmp_path, [{"view_id": "own-input", "kind": "preprocessing_linear",
        "feature_namespace": "run-own", "feature_ids": [f"F{i:03d}" for i in range(4)],
        "sample_ids": samples}])
    out = tmp_path / "diff"
    select_differential_features(str(tmp_path), str(out), metadata_csv=metadata, **_selection())
    table = pd.read_csv(out / "differential_selection_statistics.csv")
    assert table.feature_namespace.eq("run-own").all()
    view = next(v for v in load_feature_views(out) if v["kind"] == "statistics_full")
    assert set(view["feature_ids"]) == set(table.feature_id)


def test_native_candidate_publication_preserves_every_row_and_own_provenance(tmp_path):
    from src.measurement_provenance import write_feature_views
    from src.tools.identification.consensus import publish_pathway_candidates
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    source = annotations / "annotation_candidates.csv"
    frame = pd.read_csv(source, dtype=str).drop(columns="feature_namespace")
    source = annotations / "native.csv"
    frame.to_csv(source, index=False)
    write_feature_views(annotations, [{"kind": "ms2_paired", "feature_namespace": "run-one"}])
    publish_pathway_candidates(str(annotations), str(annotations), str(source), tool="GNPS")
    joined = prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))
    assert len(joined.candidate_annotations) == 4
    assert joined.candidate_annotations.identity_status.eq("putative_candidate").all()
    assert joined.candidate_annotations.feature_namespace.eq("run-one").all()


def test_sirius_preserves_all_available_structures_in_candidate_export(tmp_path):
    from src.tools.identification._de_novo import _parse_sirius_summaries

    summary = tmp_path / "summary"
    summary.mkdir()
    pd.DataFrame({"id": ["001", "001"], "rank": [1, 2],
                  "InChIKey": [KEY_A, KEY_ISOMER]}).to_csv(
        summary / "structure_identifications.tsv", sep="\t", index=False)
    features = tmp_path / "features.csv"
    pd.DataFrame({"Feature_ID": ["001"]}).to_csv(features, index=False)
    _parse_sirius_summaries(str(summary), str(features), str(tmp_path))
    assert len(pd.read_csv(tmp_path / "sirius_annotation_result.csv")) == 1
    assert len(pd.read_csv(tmp_path / "sirius_annotation_candidates.csv")) == 2


def test_formal_ora_accepts_executor_artifact_references(tmp_path, monkeypatch):
    from src.artifact_manifest import ArtifactManifest
    from src.mcp_server.registrations.frontdoors import pathway_enrichment_ora_tool
    from src.run_directories import create_run_directory

    stats, annotations = inputs(tmp_path)
    manifest = ArtifactManifest()
    for name, root, module in [("stats", stats, "03"), ("candidates", annotations, "04")]:
        manifest.publish([name], producer_stage="B", tool_name=name, output_dir=str(root),
                         structured={}, module=module)
    arguments = manifest.resolve_parameters({"input_dir": "artifact://stats",
        "parameters": {"annotation_candidates_dir": "artifact://candidates", "min_gs": 1}})
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00001": {"P1"}, "C00002": {"P1"}}, {"P1": {"C00001", "C00002"}}))
    out = create_run_directory(tmp_path / "runs")
    payload = json.loads(asyncio.run(pathway_enrichment_ora_tool(
        output_dir=str(out), backend="metaboanalyst_style", database="kegg", **arguments)))
    assert payload["input_connection"]["n_candidate_rows"] == 4
    assert payload["input_connection"]["n_background_features"] == 4


def test_same_structure_cannot_count_as_two_database_ids(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    path = annotations / "annotation_candidates.csv"
    frame = pd.read_csv(path, dtype=str)
    frame["InChIKey"] = KEY_A
    frame.to_csv(path, index=False)
    with pytest.raises(ValueError, match="conflicting.*identifiers"):
        prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))


def test_producer_joint_selection_view_precedes_singlefactor_significant(tmp_path):
    from src.measurement_provenance import write_feature_views
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    stats, annotations = inputs(tmp_path)
    path = stats / "differential_selection_statistics.csv"
    frame = pd.read_csv(path, dtype=str).drop(columns="selected")
    frame["significant"] = True
    frame.to_csv(path, index=False)
    write_feature_views(stats, [{"kind": "statistics_input", "feature_namespace": "run-one",
        "feature_ids": ["001", "002", "003", "004"]},
        {"kind": "joint_selected", "feature_namespace": "run-one", "feature_ids": ["001"]}])
    result = prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))
    assert result.full_background.loc[result.full_background.is_hit, "feature_id"].tolist() == ["001"]
    assert result.audit["selection_source"] == "producer_view:joint_selected"


def test_exact_structure_mapping_is_automatic_and_checksum_verified(tmp_path, monkeypatch):
    import hashlib
    from src.tools.shared import pathway_resources as resources
    from src.tools.pathway_enrichment._input_evidence import prepare_pathway_input

    database = tmp_path / "database"
    database.mkdir()
    files = {"hmdb_compound_key.tsv": f"HMDB1\t{KEY_A}\tCCO\nHMDB2\t{KEY_B}\tCC\n",
             "hmdb_kegg_cross.tsv": "C00001\tHMDB1\nC00002\tHMDB2\nC00003\tHMDB2\n"}
    manifest = {"files": {}}
    for name, content in files.items():
        (database / name).write_text(content)
        manifest["files"][name] = {"sha256": hashlib.sha256(content.encode()).hexdigest()}
    (database / "identifier_mapping_manifest.json").write_text(json.dumps(manifest))
    actual_resolver = resources.exact_structure_identifiers
    monkeypatch.setattr(resources, "exact_structure_identifiers",
                        lambda keys: actual_resolver(keys, database))
    stats, annotations = inputs(tmp_path)
    path = annotations / "annotation_candidates.csv"
    pd.read_csv(path, dtype=str).drop(columns="kegg_id").to_csv(path, index=False)
    result = prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "out"))
    assert result.full_background.loc[0, "kegg_id"] == "C00001"
    assert pd.isna(result.full_background.loc[1, "kegg_id"])  # conflicting IDs never first-hit
    assert result.audit["exact_structure_mapping"]["status"] == "verified_local_exact_key"
    (database / "hmdb_compound_key.tsv").write_text("altered\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        prepare_pathway_input(str(stats), str(annotations), str(tmp_path / "bad"))


def test_graph_crossref_fills_exact_ids_and_preserves_full_background(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_graph_input
    stats, annotations = inputs(tmp_path)
    candidates = annotations / 'annotation_candidates.csv'
    frame = pd.read_csv(candidates, dtype=str).drop(columns=['chebi_id'])
    frame.to_csv(candidates, index=False)
    xref = tmp_path / 'crossrefs.tsv'
    xref.write_text('cpd:C00001\tchebi:1\ncpd:C00002\tchebi:2\n')
    out = tmp_path / 'out'
    path = prepare_graph_input(str(stats), str(annotations), str(out), kegg_crossrefs_path=xref)
    mapped = pd.read_csv(path, dtype={'feature_id': str})
    assert mapped.feature_id.tolist() == ['001', '002', '003']
    assert mapped.chebi_id.tolist() == ['CHEBI:1', 'CHEBI:2', 'CHEBI:2']
    audit = json.loads((out / 'pathway_input_audit.json').read_text())
    assert audit['n_background_features'] == 4
    assert audit['n_mapped_compounds'] == 2
    assert audit['n_query_compounds'] == 1
    assert audit['kegg_chebi_cross_reference']['n_features_filled'] == 3
    assert len(pd.read_csv(out / 'pathway_statistics_background.csv')) == 4


def test_graph_crossref_rejects_conflicting_candidate_mapping(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_graph_input
    stats, annotations = inputs(tmp_path)
    xref = tmp_path / 'crossrefs.tsv'
    xref.write_text('cpd:C00001\tchebi:999\n')
    with pytest.raises(ValueError, match='conflicts'):
        prepare_graph_input(str(stats), str(annotations), str(tmp_path / 'out'), kegg_crossrefs_path=xref)


def test_graph_crossref_leaves_ambiguous_compounds_unmapped(tmp_path):
    from src.tools.pathway_enrichment._input_evidence import prepare_graph_input
    stats, annotations = inputs(tmp_path)
    candidates = annotations / 'annotation_candidates.csv'
    pd.read_csv(candidates, dtype=str).drop(columns=['chebi_id']).to_csv(candidates, index=False)
    xref = tmp_path / 'crossrefs.tsv'
    xref.write_text('cpd:C00001\tchebi:1\ncpd:C00002\tchebi:2\ncpd:C00002\tchebi:3\n')
    out = tmp_path / 'out'
    path = prepare_graph_input(str(stats), str(annotations), str(out), kegg_crossrefs_path=xref)
    assert pd.read_csv(path, dtype={'feature_id': str}).feature_id.tolist() == ['001']
    audit = json.loads((out / 'pathway_input_audit.json').read_text())
    assert audit['n_mapped_compounds'] == 1
    assert audit['kegg_chebi_cross_reference']['n_features_ambiguous'] == 2
