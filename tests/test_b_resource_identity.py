"""Regression proofs for A1 authority and A6 resource/scientific method identity.

Pure Python control paths use real modules; engine/network sentinels mark boundaries
that must never execute. These checks do not claim a real model or R numerical run.
"""
import hashlib
import importlib
import inspect
import json
from pathlib import Path

import pandas as pd
import pytest


MIGRATIONS = {
    "GNPS": "identification._gnps",
    "step10_library_matching": "identification._library_matching",
    "step11_de_novo_identification": "identification._de_novo",
    "step12_molecular_networking": "identification._molecular_networking",
    "step13_enrichment_analysis": "pathway_enrichment._enrichment",
    "step14_pathway_analysis": "pathway_enrichment._database_ora",
}


@pytest.mark.parametrize("legacy,target", MIGRATIONS.items())
def test_old_alias_is_new_authoritative_module(legacy, target):
    old = importlib.import_module("src.tools." + legacy)
    new = importlib.import_module("src.tools." + target)
    assert old is new
    assert Path(new.__file__).parts[-2] in {"identification", "pathway_enrichment"}
    functions = [obj for obj in vars(new).values()
                 if inspect.isfunction(obj) and obj.__module__ == new.__name__]
    assert functions
    assert all(Path(inspect.getsourcefile(fn)).resolve() == Path(new.__file__).resolve()
               for fn in functions)


@pytest.mark.parametrize("method", ["cosine", "jaccard", "spectral_entropy", "spec2vec",
                                     "ms2deepscore", "blink", "msbert"])
def test_independent_matching_scripts_use_single_function(method):
    engine = importlib.import_module("src.tools.identification._library_matching")
    entry = importlib.import_module("src.tools.identification.library_methods." + method)
    assert getattr(entry, method) is getattr(engine, "library_match_" + method + "_impl")


def test_kegg_feature_mapping_never_probes_network_for_existing_ids(monkeypatch, tmp_path):
    from src.tools.pathway_enrichment import _enrichment as module
    def network_must_not_run(*a, **k):
        raise AssertionError("analysis attempted live KEGG mapping")
    monkeypatch.setattr(module, "_kegg_api_request", network_must_not_run)
    frame = pd.DataFrame({"feature_id": ["F1"], "mz": [181.07], "kegg_id": ["C00031"]})
    assert module._feature_kegg_ids(frame, network=True) == {"F1": {"C00031"}}
    frame.loc[0, "kegg_id"] = None
    with pytest.raises(ValueError, match="固定本地资源"):
        module._feature_kegg_ids(frame, network=True, cache_path=str(tmp_path / "cache.json"))
    assert not (tmp_path / "cache.json").exists()
    assert module._feature_kegg_ids(frame) == {"F1": set()}


@pytest.mark.parametrize("online", [False, True])
def test_reactome_rejects_mouse_with_human_resource_before_ora(monkeypatch, tmp_path, online):
    from src.tools.pathway_enrichment import _database_ora as module
    input_path = tmp_path / "input.csv"
    pd.DataFrame({"feature_id": ["F1"], "chebi_id": ["15377"]}).to_csv(input_path, index=False)
    monkeypatch.setattr(module, "_reactome_analysis_service", lambda *a, **k: None)
    def ora_must_not_run(*a, **k):
        raise AssertionError("species mismatch entered numeric backend")
    monkeypatch.setattr(module, "_run_ora_enricher", ora_must_not_run)
    out = tmp_path / "output"
    with pytest.raises(ValueError, match="species mismatch"):
        module.pathway_analysis_reactome_impl(str(input_path), str(out), species="Mus musculus", use_online=online)
    assert not list(out.glob("*result.csv"))


def test_custom_reactome_requires_matching_species_and_digest(tmp_path):
    from src.tools.shared.pathway_resources import validate_reactome_mapping
    mapping = tmp_path / "mouse.tsv"
    mapping.write_text("15377\tR-MMU-1\n")
    with pytest.raises(FileNotFoundError, match="物种/版本清单"):
        validate_reactome_mapping(str(mapping), "Mus musculus", str(tmp_path))
    manifest = Path(str(mapping) + ".manifest.json")
    manifest.write_text(json.dumps({"species": "Mus musculus", "release": "test-fixture",
                                   "sha256": hashlib.sha256(mapping.read_bytes()).hexdigest()}))
    audit = validate_reactome_mapping(str(mapping), "Mus musculus", str(tmp_path))
    assert audit["species"] == "Mus musculus" and audit["release"] == "test-fixture"
    mapping.write_text("15377\tR-MMU-2\n")
    with pytest.raises(ValueError, match="SHA256"):
        validate_reactome_mapping(str(mapping), "Mus musculus", str(tmp_path))


def test_step14_mass_only_does_not_guess_adduct_or_query_network(monkeypatch):
    from src.tools.pathway_enrichment import _database_ora as module
    def network_must_not_run(*a, **k):
        raise AssertionError("mass-only annotation reached live KEGG")
    monkeypatch.setattr(module, "_mass_to_kegg_ids", network_must_not_run)
    with pytest.raises(ValueError, match="固定本地资源"):
        module._collect_kegg_ids(pd.DataFrame({"mz": [181.07]}), 10)


def test_installed_kegg_snapshot_is_checked_and_versioned():
    from src.tools.shared.pathway_resources import kegg_snapshot_audit
    path = Path(__file__).resolve().parents[1] / "database_file/compound_pathway.tsv"
    audit = kegg_snapshot_audit(path)
    assert audit["resource_id"] == "KEGG_LINK_PATHWAY_CPD_SNAPSHOT_20261206"
    assert audit["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert "not organism-specific" in audit["pathway_scope"]


def test_kegg_missing_mapping_is_resource_failure(monkeypatch, tmp_path):
    from src.tools.pathway_enrichment import _database_ora as module
    source = tmp_path / "input.csv"
    pd.DataFrame({"feature_id": ["F1"], "kegg_id": ["C00031"]}).to_csv(source, index=False)
    monkeypatch.setattr(module, "_resolve_compound_pathway_tsv", lambda value: None)
    output = tmp_path / "output"
    with pytest.raises(FileNotFoundError, match="compound_pathway.tsv"):
        module.pathway_analysis_kegg_impl(str(source), str(output))
    assert not list(output.glob("*result.csv"))
