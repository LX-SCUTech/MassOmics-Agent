"""Consumer regressions for annotation, enrichment and pathway CSV contracts."""

import pandas as pd
import pytest

from src.annotation_contracts import best_annotations
from src.tools import step12_molecular_networking as networking
from src.tools import step13_enrichment_analysis as enrichment
from src.tools import step14_pathway_analysis as pathway


@pytest.mark.parametrize("id_col,name_col,smiles_col,rank_col", [
    ("feature_id", "match", "ref_smiles", None),
    ("Feature_ID", None, "SMILES", "Candidate_Rank"),
    ("Feature", None, "CanonicalSMILES", "Rank"),
])
def test_molnet_selects_best_candidate_and_preserves_string_ids(
    tmp_path, id_col, name_col, smiles_col, rank_col,
):
    edges, nodes, annotations = (tmp_path / name for name in ("edges.csv", "nodes.csv", "annotations.csv"))
    pd.DataFrame({"source": ["001"], "target": ["002"], "cosine": [0.9]}).to_csv(edges, index=False)
    pd.DataFrame({"feature_id": ["001", "002"], "precursor_mz": [200., 201.]}).to_csv(nodes, index=False)
    data = {id_col: ["001", "001"], smiles_col: ["CCCCCCCCCCCC(=O)O", "[Na+].[Cl-]"], "Score": [.9, .1]}
    if name_col:
        data[name_col] = ["unrecognized compound", "unrecognized compound"]
    if rank_col:
        data[rank_col] = [1, 2]
    pd.DataFrame(data).to_csv(annotations, index=False)
    original = annotations.read_bytes()
    out = tmp_path / "out"
    networking.molecular_networking_molnetenhancer_impl(
        network_edges_csv=str(edges), network_nodes_csv=str(nodes),
        output_dir=str(out), annotation_csv=str(annotations),
    )
    result = pd.read_csv(out / "enhanced_nodes.csv", dtype={"feature_id": str})
    first = result.set_index("feature_id").loc["001"]
    assert first["chemical_category"] == "Lipids and lipid-like molecules"
    assert first["chemical_classification_source"] == "smiles"
    assert bool(first["has_direct_annotation"])
    assert annotations.read_bytes() == original


@pytest.mark.parametrize("smiles_col", ["ref_smiles", "SMILES", "CanonicalSMILES"])
def test_hmdb_accepts_upstream_smiles_aliases(monkeypatch, smiles_col):
    monkeypatch.setattr(pathway, "_load_hmdb_compound_key", lambda: {"CCO": "HMDB0000108"})
    ids, _ = pathway._resolve_hmdb_ids(pd.DataFrame({smiles_col: ["CCO"]}))
    assert ids == ["HMDB0000108"]


@pytest.mark.parametrize("filename", [
    "statistical_analysis_metax_result.csv", "statistical_analysis_sklearn_result.csv",
    "statistical_analysis_simca_result.csv",
])
def test_enrichment_accepts_real_full_statistics(tmp_path, filename):
    (tmp_path / filename).write_text("Feature_ID,pvalue,log2FC\n001,0.01,2.0\n", encoding="utf-8")
    df, selected = enrichment._read_differential_table(str(tmp_path))
    assert df.iloc[0]["feature_id"] == "001"
    assert selected.endswith(filename)


@pytest.mark.parametrize("tool,id_col", [
    (pathway.pathway_analysis_kegg_impl, "kegg_id"),
    (pathway.pathway_analysis_hmdb_impl, "hmdb_id"),
    (pathway.pathway_analysis_reactome_impl, "chebi_id"),
    (pathway.pathway_analysis_biocyc_impl, "biocyc_id"),
])
@pytest.mark.parametrize("invalid", [None, "not-an-id"])
def test_pathway_invalid_target_ids_fail_before_analysis(tmp_path, tool, id_col, invalid):
    pd.DataFrame({id_col: [invalid]}).to_csv(tmp_path / "differential_feature_table.csv", index=False)
    with pytest.raises(ValueError, match="ID"):
        tool(str(tmp_path), str(tmp_path / "out"))


@pytest.mark.parametrize("explicit", [False, True])
def test_metaboanalyst_accepts_selected_compound_query_without_feature_ids(tmp_path, monkeypatch, explicit):
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (
        {"C00031": {"path:A"}, "C00022": {"path:B"}},
        {"path:A": {"C00031"}, "path:B": {"C00022"}},
    ))
    table = tmp_path / "statistical_analysis_metax_differential.csv"
    pd.DataFrame({"kegg_id": ["C00031"], "pvalue": [0.01]}).to_csv(table, index=False)
    out = tmp_path / "out"
    enrichment.enrichment_analysis_metaboanalyst_impl(str(table if explicit else tmp_path), str(out), min_gs=1)
    result = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
    assert result["pathway"].tolist() == ["path:A"]
    assert result.iloc[0]["hits"] == 1


@pytest.mark.parametrize("tool", [
    enrichment.enrichment_analysis_gsea_impl, enrichment.enrichment_analysis_mummichog_impl,
])
def test_background_enrichment_rejects_selected_subset(tmp_path, tool):
    table = tmp_path / "statistical_analysis_metax_differential.csv"
    pd.DataFrame({
        "feature_id": ["001"], "mz": [180.0], "pvalue": [0.01], "log2FC": [2.0],
        "kegg_id": ["C00031"],
    }).to_csv(table, index=False)
    with pytest.raises(ValueError, match="全量"):
        tool(str(table), str(tmp_path / "out"))


def test_metaboanalyst_requires_compound_identifiers(tmp_path):
    pd.DataFrame({"feature_id": ["F1"], "pvalue": [0.01]}).to_csv(
        tmp_path / "differential_feature_table.csv", index=False,
    )
    with pytest.raises(ValueError, match="[Kk][Ee][Gg][Gg].*ID|kegg_id"):
        enrichment.enrichment_analysis_metaboanalyst_impl(str(tmp_path), str(tmp_path / "out"))


def test_metaboanalyst_all_missing_ids_is_not_an_empty_success(tmp_path):
    pd.DataFrame({"feature_id": ["F1"], "pvalue": [0.01], "kegg_id": [None]}).to_csv(
        tmp_path / "differential_feature_table.csv", index=False,
    )
    with pytest.raises(ValueError, match="有效 kegg_id"):
        enrichment.enrichment_analysis_metaboanalyst_impl(str(tmp_path), str(tmp_path / "out"))


def test_chemrich_keeps_pvalue_only_analysis_without_inventing_direction(tmp_path, monkeypatch):
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: ({}, {}))
    pd.DataFrame({
        "Feature": ["001", "002", "003"], "pvalue": [0.001, 0.002, 0.003],
        "chemical_class": ["A", "A", "A"],
    }).to_csv(tmp_path / "differential_feature_table.csv", index=False)
    out = tmp_path / "out"
    enrichment.enrichment_analysis_chemrich_impl(str(tmp_path), str(out), use_network_kegg=False)
    result = pd.read_csv(out / "enrichment_analysis_chemrich_result.csv")
    assert len(result) == 1
    assert result.iloc[0]["pvalue"] < 0.05
    assert "变化方向未评估" in (out / "enrichment_analysis_chemrich_summary.txt").read_text()


def test_kegg_r_input_is_canonical_csv_without_changing_source(tmp_path, monkeypatch):
    source = tmp_path / "kegg_annotation.csv"
    source.write_text("\ufeffFeature_ID\tKEGG\n001\tC00031\n", encoding="utf-8")
    original = source.read_bytes()
    monkeypatch.setattr(enrichment, "_get_rscript", lambda: "Rscript")
    monkeypatch.setattr(enrichment.subprocess, "run", lambda *args, **kwargs: None)
    out = tmp_path / "out"
    enrichment.kegg_compound_enrich_impl(str(tmp_path), str(out))
    consumed = pd.read_csv(out / "kegg_compound_enrich_input.csv", dtype={"feature_id": str})
    assert consumed.iloc[0]["feature_id"] == "001"
    assert consumed.iloc[0]["kegg_id"] == "C00031"
    assert source.read_bytes() == original


def test_best_annotation_uses_rank_before_score_and_rejects_mixed_scales():
    candidates = pd.DataFrame({
        "Feature_ID": ["001", "001"], "Candidate_Rank": [2, 1], "Score": [0.9, 0.1],
        "SMILES": ["CCO", "CCCCCCCCCCCC(=O)O"],
    })
    chosen = best_annotations(candidates)
    assert chosen.iloc[0]["smiles"] == "CCCCCCCCCCCC(=O)O"
    candidates["source"] = ["library_a", "library_b"]
    with pytest.raises(ValueError, match="sources differ"):
        best_annotations(candidates)


def test_conflicting_candidate_aliases_do_not_silently_replace_ids():
    with pytest.raises(ValueError, match="Conflicting.*feature_id"):
        best_annotations(pd.DataFrame({"feature_id": ["001"], "Feature_ID": ["002"], "SMILES": ["CCO"]}))


@pytest.mark.parametrize("id_column", ["id", "peak_id", "row_id", "featureid"])
def test_additional_feature_aliases_preserve_ids_and_reject_conflicts(id_column):
    table = pd.DataFrame({id_column: ["001"], "SMILES": ["CCO"]})
    assert best_annotations(table).iloc[0]["feature_id"] == "001"
    table["feature_id"] = "002"
    with pytest.raises(ValueError, match="Conflicting.*feature_id"):
        best_annotations(table)


@pytest.mark.parametrize("coordinates", ["both", "none", "mz", "rt"])
def test_fbmn_excludes_annotation_and_rt_columns_from_intensity_correlation(tmp_path, monkeypatch, coordinates):
    monkeypatch.setattr(networking, "generate_network_figures", lambda **kwargs: None)
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("".join(
        f"BEGIN IONS\nTITLE={fid}\nPEPMASS=300\nRTINSECONDS=100\n"
        "50 100\n75 200\n100 100\nEND IONS\n" for fid in ("001", "002")
    ))
    table = tmp_path / "features.csv"
    columns = {
        "Feature_ID": ["001", "002"],
        "rt_corrected": [9000., 0.], "compound_name": ["first", "second"],
        "pvalue": [0.01, 0.9], "S1": [1., 2.], "S2": [2., 4.], "S3": [3., 6.],
    }
    if coordinates in {"both", "mz"}:
        columns["mz"] = [310., 310.]
    if coordinates in {"both", "rt"}:
        columns["rt"] = [99., 101.]
    pd.DataFrame(columns).to_csv(table, index=False)
    out = tmp_path / "out"
    networking.molecular_networking_fbmn_impl(
        str(mgf), str(table), str(out), min_matched_peaks=3, min_correlation=0.9,
    )
    edges = pd.read_csv(out / "fbmn_edges.csv", dtype={"source": str, "target": str})
    assert len(edges) == 1
    assert edges.iloc[0]["pearson_r"] == pytest.approx(1.)
    assert {edges.iloc[0]["source"], edges.iloc[0]["target"]} == {"001", "002"}
    nodes = pd.read_csv(out / "fbmn_nodes.csv", dtype={"feature_id": str}).set_index("feature_id")
    assert nodes.loc["002", "precursor_mz"] == (310. if coordinates in {"both", "mz"} else 300.)
    assert nodes.loc["002", "rt"] == (101. if coordinates in {"both", "rt"} else 100.)
