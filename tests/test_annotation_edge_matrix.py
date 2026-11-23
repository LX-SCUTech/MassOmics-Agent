"""Ten annotation schemas × three real network producers through B's handoff.

Library results use the production writer; SIRIUS and DeepMASS use their real
result parsers. CFM-ID rows follow its writer schema and parsed CLI ranks, without
executing Docker. Networks and MolNet consumers run locally; only plots are stubbed.
SIRIUS native compound IDs require a supplied, provenance-known feature mapping.
These tests prove CSV/ID handoff, not external model predictions or database mapping.
"""

import socket

import networkx as nx
import pandas as pd
import pytest

from agent_b.artifact_bridge import prepare_tool_args
from src.table_contracts import read_table
from src.tools import GNPS
from src.tools import step10_library_matching as library
from src.tools import step11_de_novo_identification as identification
from src.tools import step12_molecular_networking as networking

LIBRARIES = ("jaccard", "cosine", "spectral_entropy", "spec2vec", "ms2deepscore", "blink", "msbert")
ANNOTATION_PRODUCERS = (*LIBRARIES, "sirius", "deepmass", "cfm_id")
NETWORK_PRODUCERS = ("gnps", "fbmn", "enhanced")
LIPID_SMILES = "CCCCCCCCCCCC(=O)O"
OTHER_SMILES = "[Na+].[Cl-]"


@pytest.fixture(autouse=True)
def _offline_without_plotting(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("Annotation handoff matrix must not access the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    monkeypatch.setattr(GNPS, "generate_network_figures", lambda **kwargs: None)
    monkeypatch.setattr(networking, "generate_network_figures", lambda **kwargs: None)


def _annotation_output(producer, root):
    root.mkdir()
    if producer in LIBRARIES:
        rows = []
        for fid in ("001", "002"):
            query = library._Spectrum(fid, 300., [(50., 100.), (75., 200.)])
            for score, smiles in ((.9, LIPID_SMILES), (.1, OTHER_SMILES)):
                reference = library._Spectrum(
                    f"ref_{score}", 300., [(50., 100.), (75., 200.)],
                    name="unrecognized reference", smiles=smiles,
                )
                rows.append(library._make_row(query, reference, score, 2, producer))
        library._write_result_csv(str(root / f"library_match_{producer}_result.csv"), rows)
        return None
    if producer == "sirius":
        summaries = root / "summaries"
        summaries.mkdir()
        rows = []
        for fid in ("001", "002"):
            for rank, score, smiles in ((2, .9, OTHER_SMILES), (1, .1, LIPID_SMILES)):
                rows.append({
                    "id": f"1_input_{fid}", "rank": rank, "SiriusScore": score,
                    "molecularFormula": "C12H24O2", "adduct": "[M+H]+", "ionMass": 300.,
                    "SMILES": smiles,
                })
        pd.DataFrame(rows).to_csv(summaries / "structure_identifications.tsv", sep="\t", index=False)
        feature_table = root / "source_features.csv"
        pd.DataFrame({"feature_id": ["001", "002"], "mz": [300., 300.]}).to_csv(feature_table, index=False)
        identification._parse_sirius_summaries(str(summaries), str(feature_table), str(root))
        mapping = root / "source_id_mapping.csv"
        pd.DataFrame({
            "feature_id": ["001", "002"], "compound_id": ["1_input_001", "1_input_002"],
        }).to_csv(mapping, index=False)
        return mapping
    if producer == "deepmass":
        for fid in ("001", "002"):
            pd.DataFrame({
                "Title": ["low candidate", "high candidate"],
                "MolecularFormula": ["NaCl", "C12H24O2"],
                "CanonicalSMILES": [OTHER_SMILES, LIPID_SMILES],
                "Consensus Score": [.1, .9],
            }).to_csv(root / f"{fid}.csv", index=True)
        identification._aggregate_top_results(str(root))
        return None
    # Same column order and row assembly as cfm_id_annotation_impl's final writer.
    # CLI parsing is real; invoking Docker/trained CFM scoring is outside this proof.
    cli = f"2 0.9 low {OTHER_SMILES}\n1 0.1 high {LIPID_SMILES}\n"
    rows = [[fid, str(rank), str(score), candidate, smiles, cli.strip()]
            for fid in ("001", "002")
            for rank, score, candidate, smiles in identification._parse_cfmid_output(cli)]
    pd.DataFrame(rows, columns=[
        "Feature_ID", "Candidate_Rank", "Score", "Candidate_ID", "SMILES", "CFM_ID_raw",
    ]).to_csv(root / "cfm_id_annotation_result.csv", index=False)
    return None


def _network_output(producer, root, run):
    root.mkdir()
    mgf = root / "source.mgf"
    mgf.write_text("".join(
        f"BEGIN IONS\nTITLE={fid}\nPEPMASS=300\nRTINSECONDS=100\nCHARGE=1+\n"
        "50 100\n75 200\n100 100\nEND IONS\n" for fid in ("001", "002")
    ), encoding="utf-8")
    tool = "molecular_networking_gnps" if producer == "gnps" else "molecular_networking_fbmn"
    result_dir = root / "result"
    args = {"input_mgf": str(mgf), "output_dir": str(result_dir), "min_matched_peaks": 3}
    if producer != "gnps":
        table = root / "features.csv"
        pd.DataFrame({"feature_id": ["001", "002"], "S1": [1., 2.],
                      "S2": [2., 4.], "S3": [3., 6.]}).to_csv(table, index=False)
        args["input_feature_table"] = str(table)
    args = prepare_tool_args(tool, args, run_output_dir=str(run))
    implementation = (GNPS.molecular_networking_gnps_impl if producer == "gnps"
                      else networking.molecular_networking_fbmn_impl)
    implementation(**args)
    if producer == "enhanced":
        enhanced = root / "enhanced"
        args = prepare_tool_args("molecular_networking_molnetenhancer", {
            "network_edges_csv": str(result_dir), "network_nodes_csv": str(result_dir),
            "annotation_csv": None, "output_dir": str(enhanced),
        }, run_output_dir=str(run))
        networking.molecular_networking_molnetenhancer_impl(**args)
        assert (enhanced / "enhanced_edges.csv").is_file()
        return enhanced
    return result_dir


@pytest.mark.parametrize("annotation_producer", ANNOTATION_PRODUCERS)
@pytest.mark.parametrize("network_producer", NETWORK_PRODUCERS)
def test_annotation_network_edge_matrix(tmp_path, annotation_producer, network_producer):
    run = tmp_path / "run"
    run.mkdir()
    annotations = tmp_path / "annotations"
    mapping = _annotation_output(annotation_producer, annotations)
    before = {path: path.read_bytes() for path in annotations.rglob("*.csv")}
    network = _network_output(network_producer, tmp_path / "network", run)
    out = tmp_path / "consumer"
    args = {
        "network_edges_csv": str(network), "network_nodes_csv": str(network),
        "annotation_csv": str(annotations), "output_dir": str(out),
    }
    if mapping is not None:
        args["id_mapping_csv"] = str(mapping)
    handoff = prepare_tool_args("molecular_networking_molnetenhancer", args, run_output_dir=str(run))
    result = networking.molecular_networking_molnetenhancer_impl(**handoff)
    nodes = read_table(out / "enhanced_nodes.csv").set_index("feature_id")
    assert set(nodes.index) == {"001", "002"}
    assert set(nodes["chemical_category"]) == {"Lipids and lipid-like molecules"}
    assert set(nodes["chemical_classification_source"]) == {"smiles"}
    assert nodes["has_direct_annotation"].all()
    assert result["n_direct_annotated"] == 2
    assert result["n_bridged"] == (2 if annotation_producer == "sirius" else 0)
    graph = nx.read_graphml(out / "enhanced_network.graphml")
    assert set(graph.nodes) == {"001", "002"}
    assert graph.number_of_edges() == 1
    edges = read_table(out / "enhanced_edges.csv")
    assert len(edges) == 1
    assert edges.iloc[0]["cosine"] == pytest.approx(1.)
    assert set(edges.iloc[0][["source", "target"]]) == {"001", "002"}
    assert all(path.read_bytes() == original for path, original in before.items())
