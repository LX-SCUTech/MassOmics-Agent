"""Public registration/schema boundary for genuine pathway graph methods."""
import asyncio
import json

import pytest

NAMES = ("pathway_enrichment_topology", "pathway_enrichment_network")


def test_graph_methods_are_registered_with_explicit_resource_identity():
    from src.mcp_server.server import mcp
    from src.tool_catalog import CATALOG_ENTRIES

    tools = mcp._tool_manager._tools
    for name in NAMES:
        assert name in tools
        assert set(tools[name].parameters["required"]) == {
            "input_dir", "output_dir", "species", "pathway_id", "archive_path", "manifest_path",
        }
        entry = next(e for e in CATALOG_ENTRIES if name in e["mcp_tools"])
        assert entry["module"] == "05_pathway_enrichment"
        assert entry["implementation_status"] == "implemented"
        assert entry["primary_output"]["artifact_type"] in {
            "pathway_topology_directory", "pathway_network_directory",
        }


@pytest.mark.parametrize("name,method", [(NAMES[0], "topology"), (NAMES[1], "network")])
def test_graph_registration_forwards_explicit_identity_without_substitution(tmp_path, monkeypatch, name, method):
    from src.mcp_server.server import mcp
    import importlib

    module = importlib.import_module("src.tools.pathway_enrichment." + method)
    seen = {}
    def producer(**kwargs):
        seen.update(kwargs)
        return {"status": "success", "method": method, "species": kwargs["species"]}
    monkeypatch.setattr(module, method + "_analysis", producer)
    params = dict(input_dir="observations.csv", output_dir=str(tmp_path), species="Homo sapiens",
                  pathway_id="R-HSA-70171", archive_path="fixed.tgz", manifest_path="fixed.json")
    value = json.loads(asyncio.run(mcp._tool_manager._tools[name].fn(**params)))
    assert seen == params
    assert value["execution_kind"] == "python_callable"
    assert value["tool"] == name


@pytest.mark.parametrize("name,method", [(NAMES[0], "topology"), (NAMES[1], "network")])
def test_graph_registration_preserves_resource_failure(tmp_path, monkeypatch, name, method):
    from src.mcp_server.server import mcp
    import importlib

    module = importlib.import_module("src.tools.pathway_enrichment." + method)
    def blocked(**kwargs):
        raise ValueError("species mismatch")
    monkeypatch.setattr(module, method + "_analysis", blocked)
    with pytest.raises(ValueError, match="species mismatch"):
        asyncio.run(mcp._tool_manager._tools[name].fn(
            input_dir="observations.csv", output_dir=str(tmp_path), species="Mus musculus",
            pathway_id="R-HSA-70171", archive_path="fixed.tgz", manifest_path="fixed.json"))
    assert not list(tmp_path.iterdir())
