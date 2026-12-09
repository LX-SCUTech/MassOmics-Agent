"""Conditional scientific inputs are explicit, separate from producer CSV compatibility.

Forty annotation→pathway pairs each test missing external IDs and an explicitly
joined synthetic ID mapping. R is stopped at the subprocess boundary: its received
compound list is asserted and a labelled fixture result exercises output reading.
Twelve statistical→enrichment pairs use producer schemas and real Python methods;
external KEGG mapping is either absent or separately joined. No biological mapping
or external statistical/identification model accuracy is claimed by these fixtures.
"""

import importlib.util
import hashlib
import json
import re
import socket
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from agent_b.artifact_bridge import prepare_tool_args
from src.annotation_contracts import normalize_annotations
from src.result_tables import resolve_result_table
from src.table_contracts import read_table
from src.tools import step8_statistical_analysis as statistics
from src.tools import step13_enrichment_analysis as enrichment
from src.tools import step14_pathway_analysis as pathway
from tests.test_annotation_edge_matrix import ANNOTATION_PRODUCERS, LIBRARIES, _annotation_output

STATISTICS_PRODUCERS = {
    "metax": "statistical_analysis_metax_result.csv",
    "mixomics": "differential_feature_table.csv",
    "sklearn": "statistical_analysis_sklearn_result.csv",
    "simca": "statistical_analysis_simca_result.csv",
}
ENRICHMENT_CONSUMERS = ("metaboanalyst", "mummichog", "gsea")
PATHWAY_CONSUMERS = {
    "hmdb": ("hmdb_id", ["HMDB0000001", "HMDB0000002"]),
    "kegg": ("kegg_id", ["C00001", "C00002"]),
    "reactome": ("chebi_id", ["100", "200"]),
    "biocyc": ("biocyc_id", ["CPD-100", "CPD-200"]),
}


@pytest.fixture(autouse=True)
def _isolated_external_boundaries(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Conditional edge matrix cannot use network or real subprocesses")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(pathway, "_load_hmdb_compound_key", lambda: {})
    monkeypatch.setattr(pathway, "_load_hmdb_kegg_cross", lambda: {})
    monkeypatch.setattr(pathway, "_mass_to_kegg_ids", lambda *args, **kwargs: ([], False))
    monkeypatch.setattr(pathway, "_get_pathway_names", lambda: {})
    monkeypatch.setattr(pathway, "_resolve_names_tsv", lambda db: None)
    monkeypatch.setattr(pathway, "_DB_FILE_DIR", str(tmp_path / "unavailable_external_database"))
    monkeypatch.setattr(enrichment, "_run_r_script", lambda script: False)
    original_spec = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *args, **kwargs:
                        None if name == "mummichog" else original_spec(name, *args, **kwargs))
    original_which = enrichment.shutil.which
    monkeypatch.setattr(enrichment.shutil, "which", lambda name, *args, **kwargs:
                        None if name == "mummichog" else original_which(name, *args, **kwargs))


def _join_external_feature_mapping(source, mapping, output):
    """Explicit external preprocessing, not functionality attributed to an upstream tool."""
    raw = normalize_annotations(read_table(source))
    external = read_table(mapping)
    joined = raw.merge(external, on="feature_id", how="left", validate="many_to_one")
    assert len(joined) == len(raw)
    joined.to_csv(output, index=False)


@pytest.mark.parametrize("producer", ANNOTATION_PRODUCERS)
def test_native_annotation_smiles_reaches_hmdb_when_external_structure_mapping_exists(tmp_path, monkeypatch, producer):
    """No ID column is added; the explicitly supplied structure dictionary is external evidence."""
    from tests.test_annotation_edge_matrix import LIPID_SMILES

    raw_dir = tmp_path / "raw_annotation"
    _annotation_output(producer, raw_dir)
    monkeypatch.setattr(pathway, "_load_hmdb_compound_key", lambda: {LIPID_SMILES: "HMDB0000001"})
    mapping = tmp_path / "external_hmdb_pathways.tsv"
    mapping.write_text("cpd:HMDB0000001\tpath:TEST_PATHWAY\n")
    received = []

    class ReachedRBoundary(Exception):
        pass

    def observe_r_input(cmd, **kwargs):
        script = Path(cmd[1]).read_text()
        compound_file = re.search(r'compound_file <- "([^"]+)"', script).group(1)
        received.extend(Path(compound_file).read_text().splitlines())
        raise ReachedRBoundary

    monkeypatch.setattr(pathway, "_get_rscript", lambda: "Rscript-fixture")
    monkeypatch.setattr(pathway.subprocess, "run", observe_r_input)
    args = prepare_tool_args("pathway_analysis_hmdb", {
        "input_dir": str(raw_dir), "output_dir": str(tmp_path / "out"),
        "hmdb_pathway_tsv": str(mapping), "min_gs": 1,
    }, run_output_dir=str(tmp_path / "run"))
    with pytest.raises(ReachedRBoundary):
        pathway.pathway_analysis_hmdb_impl(**args)
    assert received == ["HMDB0000001"]


@pytest.mark.parametrize("producer", (*LIBRARIES, "sirius"))
def test_native_precursor_mass_alias_requires_explicit_kegg_mapping(tmp_path, monkeypatch, producer):
    """Measured m/z stays intact; mass-only inputs cannot trigger online ID guessing."""
    raw_dir = tmp_path / "raw_annotation"
    _annotation_output(producer, raw_dir)
    native = resolve_result_table(raw_dir, role="annotation")
    original = Path(native).read_bytes()
    frame = normalize_annotations(read_table(native))
    mz_column = pathway._detect_precursor_mz_column(frame)
    assert mz_column is not None
    assert set(pd.to_numeric(frame[mz_column])) == {300.}

    def forbidden_lookup(*args, **kwargs):
        raise AssertionError("Unconfirmed mass-only inputs must not invoke a KEGG lookup")

    mapping = tmp_path / "external_kegg_pathways.tsv"
    mapping.write_text("cpd:C00001\tpath:TEST_PATHWAY\n")
    monkeypatch.setattr(pathway, "_mass_to_kegg_ids", forbidden_lookup)
    monkeypatch.setattr(pathway, "_get_rscript", lambda: "Rscript-fixture")
    args = prepare_tool_args("pathway_analysis_kegg", {
        "input_dir": str(raw_dir), "output_dir": str(tmp_path / "out"),
        "compound_pathway_tsv": str(mapping), "min_gs": 1,
    }, run_output_dir=str(tmp_path / "run"))
    with pytest.raises(ValueError, match="固定本地资源.*离子模式.*物种"):
        pathway.pathway_analysis_kegg_impl(**args)
    assert Path(native).read_bytes() == original
    assert not (tmp_path / "out" / "pathway_analysis_kegg_result.csv").exists()


@pytest.mark.parametrize("producer", ["cfm_id", "deepmass"])
def test_mass_mapping_does_not_invent_mass_for_structure_only_outputs(tmp_path, monkeypatch, producer):
    raw_dir = tmp_path / "raw_annotation"
    _annotation_output(producer, raw_dir)

    def no_invented_lookup(*args, **kwargs):
        raise AssertionError("Structure-only output has no precursor m/z to look up")

    monkeypatch.setattr(pathway, "_mass_to_kegg_ids", no_invented_lookup)
    with pytest.raises(ValueError, match="m/z"):
        pathway.pathway_analysis_kegg_impl(str(raw_dir), str(tmp_path / "out"))


@pytest.mark.parametrize("producer", ANNOTATION_PRODUCERS)
@pytest.mark.parametrize("consumer", PATHWAY_CONSUMERS)
@pytest.mark.parametrize("has_external_mapping", [False, True], ids=["native-no-mapping", "external-ID-join"])
def test_annotation_pathway_conditional_matrix(tmp_path, monkeypatch, producer, consumer, has_external_mapping):
    raw_dir = tmp_path / "raw_annotation"
    _annotation_output(producer, raw_dir)
    native = resolve_result_table(raw_dir, role="annotation")
    original = Path(native).read_bytes()
    input_path = raw_dir
    id_column, compound_ids = PATHWAY_CONSUMERS[consumer]
    run = tmp_path / "run"
    out = tmp_path / "out"
    args = {"input_dir": str(input_path), "output_dir": str(out), "min_gs": 1}
    if consumer == "reactome":
        args["use_online"] = False
    if has_external_mapping:
        args["observed_universe"] = compound_ids
        feature_ids = normalize_annotations(read_table(native))["feature_id"].drop_duplicates().tolist()
        mapping = tmp_path / "external_identification_mapping.csv"
        pd.DataFrame({"feature_id": feature_ids, id_column: compound_ids}).to_csv(mapping, index=False)
        input_path = tmp_path / "explicitly_joined_annotation.csv"
        _join_external_feature_mapping(native, mapping, input_path)
        args["input_dir"] = str(input_path)
        pathways = tmp_path / "external_compound_pathways.tsv"
        pathways.write_text("".join(f"cpd:{cid}\tpath:TEST_PATHWAY\n" for cid in compound_ids))
        parameter = "compound_pathway_tsv" if consumer == "kegg" else f"{consumer}_pathway_tsv"
        args[parameter] = str(pathways)
        if consumer == "reactome":
            # Explicitly synthetic mapping identity, checked by the real validator.
            Path(str(pathways) + ".manifest.json").write_text(json.dumps({
                "species": "Homo sapiens", "release": "synthetic-edge-fixture",
                "sha256": hashlib.sha256(pathways.read_bytes()).hexdigest(),
            }))
        calls = []

        def r_boundary_fixture(cmd, **kwargs):
            assert cmd[0] == "Rscript-fixture"
            script = Path(cmd[1]).read_text()
            compound_file = re.search(r'compound_file <- "([^"]+)"', script).group(1)
            observed = Path(compound_file).read_text().splitlines()
            assert set(observed) == set(compound_ids)
            universe_file = re.search(r'universe_file <- "([^"]+)"', script).group(1)
            assert set(Path(universe_file).read_text().splitlines()) == set(compound_ids)
            calls.append(observed)
            result_path = re.search(r'result_out <- "([^"]+)"', script).group(1)
            # Fixture output tests downstream parsing, not the R enrichment algorithm.
            pd.DataFrame([{
                "ID": "TEST_PATHWAY", "Description": "synthetic R-boundary fixture",
                "GeneRatio": "2/2", "BgRatio": "2/2", "pvalue": 0.5, "p.adjust": 0.5,
                "qvalue": 0.5, "geneID": "/".join(compound_ids), "Count": 2,
            }]).to_csv(result_path, index=False)
            return subprocess.CompletedProcess(cmd, 0, "DONE\n", "")

        monkeypatch.setattr(pathway, "_get_rscript", lambda: "Rscript-fixture")
        monkeypatch.setattr(pathway.subprocess, "run", r_boundary_fixture)
    tool_name = f"pathway_analysis_{consumer}"
    handoff = prepare_tool_args(tool_name, args, run_output_dir=str(run))
    implementation = getattr(pathway, f"{tool_name}_impl")
    if not has_external_mapping:
        with pytest.raises(ValueError, match="ID|标识|smiles|m/z|KEGG 质量映射缺少固定本地资源"):
            implementation(**handoff)
        assert not (out / f"{tool_name}_result.csv").exists()
    else:
        implementation(**handoff)
        assert len(calls) == 1
        result = pd.read_csv(out / f"{tool_name}_result.csv")
        assert result["geneID"].tolist() == ["/".join(compound_ids)]
        assert "synthetic R-boundary fixture" in result["Description"].tolist()
        assert (out / f"{tool_name}_summary.txt").is_file()
    assert Path(native).read_bytes() == original


def _statistics_output(producer, output):
    """Actual shared result builder; SIMCA's extra/reordered columns mirror its writer."""
    info = pd.DataFrame({
        "feature_id": [f"{i:03}" for i in range(1, 9)],
        "mz": np.arange(101., 109.), "rt_med": np.arange(11., 19.),
    })
    result = statistics._build_diff_table(
        info, np.arange(8.), [.001] * 4 + [.8] * 4, [.002] * 4 + [.9] * 4,
        [4., 3., 2., 1., -1., -2., -3., -4.], [2.] * 8, [True] * 4 + [False] * 4,
    )
    if producer == "simca":
        result["loading_p1"] = 0.1
        result["pcorr"] = 0.2
        result = result[["feature_id", "vip", "loading_p1", "pcorr", "mz", "rt_med",
                         "log2fc", "pvalue", "padj", "significant"]]
    result.to_csv(output, index=False)


@pytest.mark.parametrize("producer", STATISTICS_PRODUCERS)
@pytest.mark.parametrize("consumer", ENRICHMENT_CONSUMERS)
@pytest.mark.parametrize("has_external_mapping", [False, True], ids=["native-no-mapping", "external-KEGG-join"])
def test_statistics_enrichment_conditional_matrix(tmp_path, monkeypatch, producer, consumer, has_external_mapping):
    original_dir = tmp_path / "statistical_producer"
    original_dir.mkdir()
    native = original_dir / STATISTICS_PRODUCERS[producer]
    _statistics_output(producer, native)
    original = native.read_bytes()
    compound_ids = [f"C{i:05}" for i in range(1, 9)]
    compound_pathways = {cid: {"path:A" if i < 4 else "path:B"} for i, cid in enumerate(compound_ids)}
    pathway_compounds = {"path:A": set(compound_ids[:4]), "path:B": set(compound_ids[4:])}
    monkeypatch.setattr(enrichment, "_load_compound_pathway", lambda: (compound_pathways, pathway_compounds))
    selected = original_dir
    if has_external_mapping:
        mapping = tmp_path / "external_kegg_identification.csv"
        pd.DataFrame({"feature_id": [f"{i:03}" for i in range(1, 9)],
                      "kegg_id": compound_ids}).to_csv(mapping, index=False)
        selected = tmp_path / "explicitly_joined_statistics.csv"
        _join_external_feature_mapping(native, mapping, selected)
    output = tmp_path / "out"
    args = {"input_dir": str(selected), "output_dir": str(output), "min_gs": 2}
    if consumer != "metaboanalyst":
        args.update(use_network_kegg=False, n_perm=8)
    tool_name = f"enrichment_analysis_{consumer}"
    handoff = prepare_tool_args(tool_name, args, run_output_dir=str(tmp_path / "run"))
    implementation = getattr(enrichment, f"{tool_name}_impl")
    if not has_external_mapping:
        with pytest.raises(ValueError, match="KEGG|kegg|映射|标识"):
            implementation(**handoff)
        assert not (output / f"{tool_name}_result.csv").exists()
    else:
        implementation(**handoff)
        result = pd.read_csv(output / f"{tool_name}_result.csv")
        assert not result.empty
        assert set(result["pathway"]) <= {"path:A", "path:B"}
        assert (output / f"{tool_name}_summary.txt").is_file()
        if consumer == "gsea":
            ranks = pd.read_csv(output / "gsea_ranks.tsv", sep="\t", dtype={"feature": str})
            assert set(ranks["feature"]) == {f"{i:03}" for i in range(1, 9)}
            assert len(ranks) == 8  # All features, including nonsignificant background.
    assert native.read_bytes() == original
