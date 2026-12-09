"""Real reaction-graph producers retain their separate scientific role in C."""
import importlib.util
import json
from pathlib import Path

import pytest

from src.tools.pathway_enrichment import network, topology
from web_frontend.backend.agent_c import bio_targets
from web_frontend.backend.agent_c.bio_interpretation import compact_pack
from web_frontend.backend.agent_c.report_audit import load_boundaries, format_pathway_markdown

_spec = importlib.util.spec_from_file_location("graph_fixture", Path(__file__).with_name("test_b_pathway_graph.py"))
_fixture = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixture)


def _produce(root, method="topology", *, name="current", contrast="case_vs_control", rows=None):
    resource = root / "resource"
    kwargs = _fixture._resource(resource)
    out = root / name
    producer = topology.topology_analysis if method == "topology" else network.network_analysis
    producer(_fixture._input(root, rows), str(out), **kwargs)
    return {"output_dir": str(out), "contrast_id": contrast, "attempt_id": name}


def _manifest(root, *records):
    (root / "replan_trace.json").write_text("{}")
    (root / "artifact_manifest.json").write_text(json.dumps({"artifacts": records}))


@pytest.mark.parametrize("method", ["topology", "network"])
def test_real_graph_reaches_c_without_enrichment_or_flux_claims(tmp_path, method):
    record = _produce(tmp_path, method)
    _manifest(tmp_path, record)
    graphs = bio_targets.load_pathway_graphs(tmp_path)
    assert len(graphs) == 1
    graph = graphs[0]
    assert graph["role"] == "pathway_" + method
    assert graph["status"] == "computed"
    assert graph["contrast_id"] == "case_vs_control" and graph["attempt_id"] == "current"
    assert graph["species"] == "Homo sapiens" and graph["release"] == "synthetic-test"
    assert graph["archive_sha256"] and graph["member_sha256"]
    assert graph["mapping_coverage"] == 1
    assert graph["impact"] == (pytest.approx(.5) if method == "topology" else None)
    assert "pvalue" not in graph and graph["flux_inference"] is False
    assert bio_targets.load_enrichment(tmp_path) == ([], [])
    pack = bio_targets.build_bio_targets(tmp_path)
    assert pack["pathway_graphs"][0]["result_ref"]
    assert compact_pack(pack)["pathway_graphs"] == pack["pathway_graphs"]
    fact = next(f for f in pack["result_facts"] if f["kind"] == "pathway_graph")
    assert "case_vs_control" in fact["text"] and "flux" in fact["text"]
    boundary = load_boundaries(tmp_path, {})["pathway"]
    assert boundary["status"] == "graph_only" and boundary["n_pathways"] is None
    assert len(boundary["graphs"]) == 1
    markdown = format_pathway_markdown({"boundaries": {"pathway": boundary}})
    assert "未找到通路分析结果" not in markdown
    assert "case_vs_control" in markdown and "flux" in markdown and graph["source"] in markdown


def test_graphs_keep_comparisons_and_exclude_stale_attempts(tmp_path):
    old = _produce(tmp_path, name="phase_attempts/old")
    first = _produce(tmp_path, name="first", contrast="one")
    second = _produce(tmp_path, "network", name="second", contrast="two")
    _manifest(tmp_path, first, second)
    graphs = bio_targets.load_pathway_graphs(tmp_path)
    assert {g["contrast_id"] for g in graphs} == {"one", "two"}
    assert all("old" not in g["source"] for g in graphs)
    boundary = load_boundaries(tmp_path, {})["pathway"]
    assert len(boundary["graphs"]) == 2 and boundary["n_pathways"] is None


@pytest.mark.parametrize("damage", ["missing_audit", "wrong_identity", "wrong_impact"])
def test_graph_audit_missing_or_inconsistent_never_publishes_verified_impact(tmp_path, damage):
    record = _produce(tmp_path)
    _manifest(tmp_path, record)
    audit = Path(record["output_dir"]) / "pathway_topology_audit.json"
    data = json.loads(audit.read_text())
    if damage == "missing_audit":
        audit.rename(audit.with_suffix(".unavailable"))
    else:
        data["pathway_id" if damage == "wrong_identity" else "impact"] = "wrong" if damage == "wrong_identity" else .99
        audit.write_text(json.dumps(data))
    graph = bio_targets.load_pathway_graphs(tmp_path)[0]
    assert graph["status"] == "unverified" and graph["impact"] is None
    assert graph["reason"]


def test_undefined_topology_impact_remains_undefined(tmp_path):
    record = _produce(tmp_path)
    _manifest(tmp_path, record)
    out = Path(record["output_dir"])
    # The genuine producer's zero denominator state is covered in its own suite;
    # this boundary fixture verifies that C never turns an absent value into zero.
    import pandas as pd
    path = out / "pathway_topology_result.csv"
    table = pd.read_csv(path)
    table.loc[0, ["impact", "impact_status", "status"]] = [None, "undefined_impact", "undefined_impact"]
    table.to_csv(path, index=False)
    audit = out / "pathway_topology_audit.json"
    data = json.loads(audit.read_text())
    data.update(impact=None, impact_status="undefined_impact", status="undefined_impact", centrality_sum=0)
    audit.write_text(json.dumps(data))
    graph = bio_targets.load_pathway_graphs(tmp_path)[0]
    assert graph["impact"] is None and graph["status"] == "undefined_impact"


def test_actual_evidence_assembler_preserves_graph_fields(tmp_path):
    from web_frontend.backend.agent_c.bio_literature import build_bio_evidence
    record = _produce(tmp_path)
    _manifest(tmp_path, record)
    targets = bio_targets.build_bio_targets(tmp_path)
    pack = build_bio_evidence(tmp_path, tmp_path / "report", mode="off")
    assert pack["pathway_graphs"] == targets["pathway_graphs"]
    assert pack["statistics_status"] == targets["statistics_status"]
    assert compact_pack(pack)["pathway_graphs"] == targets["pathway_graphs"]
    saved = json.loads(Path(pack["path"]).read_text())
    assert saved["pathway_graphs"][0]["archive_sha256"]
