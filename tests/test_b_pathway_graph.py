"""Independent numerical and resource-boundary checks for real SBML graph methods.

Small-chain fixtures test arithmetic only; the separate formal-archive test proves
consumption of the installed fixed Reactome resource, not biological accuracy.
"""
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pandas as pd
import pytest

from src.tools.pathway_enrichment import network, topology

PATHWAY = "R-HSA-123"
IDS = ["CHEBI:15377", "CHEBI:30616", "CHEBI:15378", "CHEBI:16526"]


def _sbml(*, reversible=False, has_part=False, ambiguous=False, bad_reference=False, modifier=False):
    species = []
    for i, chebi in enumerate(IDS):
        qualifier = "hasPart" if has_part and i == 1 else "is"
        extra = '<rdf:li rdf:resource="https://identifiers.org/chebi:999"/>' if ambiguous and i == 1 else ""
        species.append(f'''<species id="s{i}" metaid="m{i}" name="label{i}" compartment="c">
        <annotation><rdf:RDF><rdf:Description rdf:about="#m{i}"><bqbiol:{qualifier}><rdf:Bag>
        <rdf:li rdf:resource="https://identifiers.org/chebi:{chebi}"/>{extra}
        </rdf:Bag></bqbiol:{qualifier}></rdf:Description></rdf:RDF></annotation></species>''')
    reactions = []
    for i in range(3):
        destination = "missing" if bad_reference and i == 0 else f"s{i+1}"
        modifier_xml = '<listOfModifiers><modifierSpeciesReference species="s3"/></listOfModifiers>' if modifier and i == 0 else ""
        reactions.append(f'''<reaction id="r{i}" reversible="{'true' if reversible and i == 1 else 'false'}">
        <listOfReactants><speciesReference species="s{i}" stoichiometry="{2 if modifier and i == 0 else 1}" constant="true"/></listOfReactants>
        <listOfProducts><speciesReference species="{destination}" stoichiometry="1" constant="true"/></listOfProducts>
        {modifier_xml}</reaction>''')
    return f'''<sbml xmlns="http://www.sbml.org/sbml/level3/version1/core" level="3" version="1"
    xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    xmlns:bqbiol="http://biomodels.net/biology-qualifiers/">
    <model id="pathway_123" name="synthetic arithmetic chain"><listOfCompartments><compartment id="c"/></listOfCompartments>
    <listOfSpecies>{''.join(species)}</listOfSpecies><listOfReactions>{''.join(reactions)}</listOfReactions></model></sbml>'''.encode()


def _resource(tmp_path, **options):
    tmp_path.mkdir(parents=True, exist_ok=True)
    raw = _sbml(**options)
    archive = tmp_path / "fixture.tgz"
    with tarfile.open(archive, "w:gz") as handle:
        info = tarfile.TarInfo(PATHWAY + ".sbml")
        info.size = len(raw)
        handle.addfile(info, io.BytesIO(raw))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({
        "schema_version": 1, "provider": "Reactome", "resource_id": "numeric-fixture",
        "species": "Homo sapiens", "release": "synthetic-test", "license": "test fixture",
        "source_url": "https://download.reactome.org/98/homo_sapiens.3.1.sbml.tgz",
        "archive": {"path": str(archive), "format": "gzip-compressed tar", "bytes": archive.stat().st_size,
                    "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()},
    }))
    return dict(species="Homo sapiens", pathway_id=PATHWAY,
                archive_path=str(archive), manifest_path=str(manifest))


def _input(tmp_path, rows=None):
    if rows is None:
        rows = [{"feature_id": f"F{i}", "chebi_id": chebi, "is_hit": i == 1}
                for i, chebi in enumerate(IDS)]
    path = tmp_path / "observed.csv"
    pd.DataFrame(rows).to_csv(path, index=False)
    return str(path)


def test_directed_chain_independent_centrality_and_impact(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    out = tmp_path / "topology"
    topology.topology_analysis(_input(tmp_path), str(out), **kwargs)
    values = pd.read_csv(out / "pathway_topology_centrality.csv").set_index("chebi_id")
    assert values.loc[IDS[0], "centrality"] == 0
    assert values.loc[IDS[1], "centrality"] == pytest.approx(1 / 3)
    assert values.loc[IDS[2], "centrality"] == pytest.approx(1 / 3)
    assert values.loc[IDS[3], "centrality"] == 0
    result = pd.read_csv(out / "pathway_topology_result.csv").iloc[0]
    assert result["impact"] == pytest.approx(0.5)
    assert result["status"] == "computed"
    assert not {"pvalue", "p.adjust", "fdr"} & set(result.index)
    audit = json.loads((out / "pathway_topology_audit.json").read_text())
    assert audit["role"] == "pathway_topology"
    assert audit["input_unique_compounds"] == 4 and audit["mapped_unique_compounds"] == 4
    assert audit["species"] == "Homo sapiens" and audit["archive_sha256"]
    assert audit["flux_inference"] is False


def test_network_preserves_real_reaction_sides_and_reversible(tmp_path):
    kwargs = _resource(tmp_path / "resource", reversible=True)
    out = tmp_path / "network"
    network.network_analysis(_input(tmp_path), str(out), **kwargs)
    edges = pd.read_csv(out / "pathway_network_edges.csv")
    assert len(edges) == 8
    assert {"reactant", "product", "reverse_reactant", "reverse_product"} <= set(edges["role"])
    assert set(edges["stoichiometry"]) == {1.0}
    assert (edges["reaction_id"] == "r1").sum() == 4
    assert not ((edges["source"] == "reaction:r0") & (edges["target"] == "species:s0")).any()
    nodes = pd.read_csv(out / "pathway_network_nodes.csv")
    assert nodes["node_id"].is_unique and len(nodes) == 7
    assert set(nodes["node_type"]) == {"species", "reaction"}
    assert json.loads((out / "pathway_network_audit.json").read_text())["role"] == "pathway_network"


def test_projected_direction_is_not_symmetrized(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    out = tmp_path / "topology"
    topology.topology_analysis(_input(tmp_path), str(out), **kwargs)
    edges = pd.read_csv(out / "pathway_topology_edges.csv")
    assert set(zip(edges.source, edges.target)) == set(zip(IDS, IDS[1:]))


def test_duplicate_ions_and_same_candidate_do_not_inflate_impact(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    rows = [{"feature_id": "F1", "chebi_id": IDS[1], "is_hit": True}] * 3
    rows += [{"feature_id": "adduct2", "chebi_id": IDS[1], "is_hit": True}]
    rows += [{"feature_id": "control", "chebi_id": IDS[2], "is_hit": False}]
    out = tmp_path / "topology"
    topology.topology_analysis(_input(tmp_path, rows), str(out), **kwargs)
    result = pd.read_csv(out / "pathway_topology_result.csv").iloc[0]
    assert result.impact == pytest.approx(0.5)
    audit = json.loads((out / "pathway_topology_audit.json").read_text())
    assert audit["input_rows"] == 5 and audit["input_unique_features"] == 3
    assert audit["input_unique_compounds"] == 2 and audit["hit_unique_compounds"] == 1


@pytest.mark.parametrize("bad", [None, "not-a-chebi", "CHEBI:1;CHEBI:2"])
def test_missing_or_ambiguous_input_identity_rejected_before_output(tmp_path, bad):
    kwargs = _resource(tmp_path / "resource")
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="ChEBI"):
        topology.topology_analysis(_input(tmp_path, [{"feature_id": "F", "chebi_id": bad, "is_hit": True}]), str(out), **kwargs)
    assert not out.exists()


def test_conflicting_candidates_for_one_feature_rejected(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    rows = [{"feature_id": "F", "chebi_id": c, "is_hit": True} for c in IDS[:2]]
    with pytest.raises(ValueError, match="conflicting"):
        topology.topology_analysis(_input(tmp_path, rows), str(tmp_path / "out"), **kwargs)


@pytest.mark.parametrize("failure", ["species", "sha256", "format", "pathway"])
def test_resource_identity_failures_before_any_output(tmp_path, failure):
    kwargs = _resource(tmp_path / "resource")
    if failure == "species":
        kwargs["species"] = "Mus musculus"
    elif failure == "pathway":
        kwargs["pathway_id"] = "R-HSA-999"
    else:
        path = Path(kwargs["manifest_path"])
        manifest = json.loads(path.read_text())
        manifest["archive"][failure] = "bad-value"
        path.write_text(json.dumps(manifest))
    out = tmp_path / "out"
    with pytest.raises((ValueError, FileNotFoundError)):
        network.network_analysis(_input(tmp_path), str(out), **kwargs)
    assert not out.exists()


def test_has_part_never_becomes_exact_identity(tmp_path):
    kwargs = _resource(tmp_path / "resource", has_part=True)
    out = tmp_path / "out"
    network.network_analysis(_input(tmp_path), str(out), **kwargs)
    nodes = pd.read_csv(out / "pathway_network_nodes.csv", keep_default_na=False)
    node = nodes.loc[nodes.node_id == "species:s1"].iloc[0]
    assert node.chebi_id == "" and "hasPart" in node.mapping_status
    mappings = pd.read_csv(out / "pathway_network_mapping.csv")
    assert mappings.loc[mappings.chebi_id == IDS[1], "mapping_status"].tolist() == ["outside_pathway"]


@pytest.mark.parametrize("options", [{"ambiguous": True}, {"bad_reference": True}])
def test_invalid_resource_semantics_rejected(tmp_path, options):
    kwargs = _resource(tmp_path / "resource", **options)
    with pytest.raises(ValueError):
        topology.topology_analysis(_input(tmp_path), str(tmp_path / "out"), **kwargs)
    assert not (tmp_path / "out").exists()


def test_zero_centrality_denominator_is_explicit_undefined(tmp_path):
    kwargs = _resource(tmp_path / "resource", has_part=True)
    out = tmp_path / "out"
    # Removing the middle exact identity leaves only C->D, so all betweenness is zero.
    topology.topology_analysis(_input(tmp_path), str(out), **kwargs)
    result = pd.read_csv(out / "pathway_topology_result.csv").iloc[0]
    assert result.status == "undefined_impact" and pd.isna(result.impact)
    audit = json.loads((out / "pathway_topology_audit.json").read_text())
    assert audit["impact"] is None and audit["centrality_sum"] == 0


def test_no_hits_is_distinct_from_missing_resources(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    rows = [{"feature_id": str(i), "chebi_id": chebi, "is_hit": False} for i, chebi in enumerate(IDS)]
    out = tmp_path / "out"
    topology.topology_analysis(_input(tmp_path, rows), str(out), **kwargs)
    result = pd.read_csv(out / "pathway_topology_result.csv").iloc[0]
    assert result.status == "no_hit" and result.impact == 0


def test_unknown_keyword_and_conflicting_archive_alias_rejected(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    path = _input(tmp_path)
    with pytest.raises(TypeError, match="unknown"):
        topology.topology_analysis(path, str(tmp_path / "out"), silently_ignore=True, **kwargs)
    with pytest.raises(ValueError, match="conflicting"):
        network.network_analysis(path, str(tmp_path / "out"), pathway_relations="different.tgz", **kwargs)
    assert not (tmp_path / "out").exists()


def test_available_requires_explicit_valid_resources(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    assert topology.is_available() is False and network.is_available() is False
    assert topology.is_available(**kwargs) is True and network.is_available(**kwargs) is True


def test_installed_archive_glycolysis_uses_exact_mapping_and_never_extracts(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[1]
    resource_dir = root / "database_file/pathways/reactome/v98/topology"
    archive = resource_dir / "homo_sapiens.3.1.sbml.range-assembled.tgz"
    manifest = resource_dir / "resource_manifest.json"
    before = hashlib.sha256(archive.read_bytes()).hexdigest()
    def extraction_is_forbidden(*args, **kwargs):
        raise AssertionError("Archive filesystem extraction is forbidden")
    monkeypatch.setattr(tarfile.TarFile, "extractall", extraction_is_forbidden)
    monkeypatch.setattr(tarfile.TarFile, "extract", extraction_is_forbidden)
    kwargs = dict(species="Homo sapiens", pathway_id="R-HSA-70171",
                  archive_path=str(archive), manifest_path=str(manifest))
    input_path = _input(tmp_path, [{"feature_id": "public-resource-ATP", "chebi_id": "CHEBI:30616", "is_hit": True}])
    topology.topology_analysis(input_path, str(tmp_path / "topology"), **kwargs)
    network.network_analysis(input_path, str(tmp_path / "network"), **kwargs)
    audit = json.loads((tmp_path / "topology/pathway_topology_audit.json").read_text())
    assert audit["model_name"] == "Glycolysis"
    assert audit["model_species"] == 59 and audit["model_reactions"] == 23
    assert audit["exact_chebi_species"] == 32 and audit["projection_nodes"] == 30
    assert audit["mapped_unique_compounds"] == 1 and audit["status"] == "computed"
    assert 0 < audit["impact"] <= 1
    assert audit["archive_sha256"] == before == hashlib.sha256(archive.read_bytes()).hexdigest()


def test_resource_identity_preflight_never_opens_tar_or_creates_outputs(tmp_path, monkeypatch):
    from src.tools.pathway_enrichment._reaction_graph import validate_resource_identity
    kwargs = _resource(tmp_path / "resource")
    def opening_tar_is_forbidden(*args, **kwargs):
        raise AssertionError("Identity preflight must not open or parse tar/XML")
    monkeypatch.setattr(tarfile, "open", opening_tar_is_forbidden)
    source = validate_resource_identity(**kwargs)
    assert source["species"] == "Homo sapiens" and source["pathway_id"] == PATHWAY
    assert source["release"] == "synthetic-test" and len(source["archive_sha256"]) == 64
    assert "model_species" not in source and "member_sha256" not in source
    assert sorted(p.name for p in tmp_path.iterdir()) == ["resource"]


def test_modifiers_preserve_role_without_creating_projected_flux(tmp_path):
    kwargs = _resource(tmp_path / "resource", modifier=True)
    path = _input(tmp_path)
    network.network_analysis(path, str(tmp_path / "network"), **kwargs)
    edges = pd.read_csv(tmp_path / "network/pathway_network_edges.csv")
    modifier = edges.loc[edges.role == "modifier"]
    assert len(modifier) == 1 and modifier.iloc[0].source == "species:s3"
    assert modifier.iloc[0].target == "reaction:r0" and pd.isna(modifier.iloc[0].stoichiometry)
    assert edges.loc[(edges.reaction_id == "r0") & (edges.role == "reactant"), "stoichiometry"].tolist() == [2]
    topology.topology_analysis(path, str(tmp_path / "topology"), **kwargs)
    projection = pd.read_csv(tmp_path / "topology/pathway_topology_edges.csv")
    assert set(zip(projection.source, projection.target)) == set(zip(IDS, IDS[1:]))
    assert projection.loc[projection.reaction_id == "r0", "source_stoichiometry"].tolist() == [2]


def test_numeric_namespaces_remain_distinct_and_all_outside_fails(tmp_path):
    kwargs = _resource(tmp_path / "resource")
    rows = [{"feature_namespace": ns, "feature_id": "001", "chebi_id": chem, "is_hit": flag}
            for ns, chem, flag in [("01", IDS[1], True), ("1", IDS[2], False)]]
    topology.topology_analysis(_input(tmp_path, rows), str(tmp_path / "mapped"), **kwargs)
    mapping = pd.read_csv(tmp_path / "mapped/pathway_topology_mapping.csv", dtype=str)
    assert mapping.feature_namespace.tolist() == ["01", "1"]
    assert mapping.feature_id.tolist() == ["001", "001"]
    with pytest.raises(ValueError, match="No observed ChEBI"):
        network.network_analysis(_input(tmp_path, [{"feature_id": "F", "chebi_id": "CHEBI:99999999", "is_hit": True}]),
                                 str(tmp_path / "unmapped"), **kwargs)
    assert not (tmp_path / "unmapped").exists()


@pytest.mark.parametrize("method", ["topology", "network"])
@pytest.mark.parametrize("suffix", ["result.csv", "audit.json", "summary.txt"])
@pytest.mark.parametrize("kind", ["regular", "symlink", "dangling_symlink", "directory"])
def test_graph_output_preflight_preserves_all_existing_targets(tmp_path, method, suffix, kind):
    kwargs = _resource(tmp_path / "resource")
    source = _input(tmp_path)
    output = tmp_path / "out"
    output.mkdir()
    target = output / f"pathway_{method}_{suffix}"
    sentinel = tmp_path / "outside.txt"
    sentinel.write_bytes(b"existing outside output sentinel\n")
    if kind == "regular":
        target.write_bytes(b"existing result must survive\n")
    elif kind == "symlink":
        target.symlink_to(sentinel)
    elif kind == "dangling_symlink":
        target.symlink_to(tmp_path / "not_created.txt")
    else:
        target.mkdir()
    protected = [Path(source), Path(kwargs["archive_path"]), Path(kwargs["manifest_path"]), sentinel]
    before = {str(path): path.read_bytes() for path in protected}
    target_before = target.read_bytes() if target.is_file() else None
    call = topology.topology_analysis if method == "topology" else network.network_analysis
    with pytest.raises(FileExistsError):
        call(source, str(output), **kwargs)
    assert {str(path): path.read_bytes() for path in protected} == before
    assert list(output.iterdir()) == [target]
    assert not (tmp_path / "not_created.txt").exists()
    if target_before is not None:
        assert target.read_bytes() == target_before
    if "symlink" in kind:
        assert target.is_symlink()


@pytest.mark.parametrize("method", ["topology", "network"])
def test_graph_rerun_refuses_to_overwrite_any_artifact(tmp_path, method):
    kwargs = _resource(tmp_path / "resource")
    source = _input(tmp_path)
    output = tmp_path / "out"
    call = topology.topology_analysis if method == "topology" else network.network_analysis
    call(source, str(output), **kwargs)
    before = {p.name: p.read_bytes() for p in output.iterdir()}
    with pytest.raises(FileExistsError):
        call(source, str(output), **kwargs)
    assert {p.name: p.read_bytes() for p in output.iterdir()} == before


@pytest.mark.parametrize("method", ["topology", "network"])
@pytest.mark.parametrize("suffix", ["audit.json", "summary.txt"])
def test_graph_exclusive_creation_rejects_symlink_inserted_after_preflight(tmp_path, monkeypatch, method, suffix):
    import os
    kwargs = _resource(tmp_path / "resource")
    source = _input(tmp_path)
    output = tmp_path / "out"
    sentinel = tmp_path / "outside.txt"
    sentinel.write_bytes(b"outside sentinel must survive concurrent insertion\n")
    target_name = f"pathway_{method}_{suffix}"
    original_open = os.open
    injected = []
    def insert_symlink_before_exclusive_open(path, flags, *args, **options):
        if path == target_name and "dir_fd" in options:
            assert flags & os.O_EXCL and flags & os.O_NOFOLLOW
            os.symlink(str(sentinel), path, dir_fd=options["dir_fd"])
            injected.append(path)
        return original_open(path, flags, *args, **options)
    monkeypatch.setattr(os, "open", insert_symlink_before_exclusive_open)
    call = topology.topology_analysis if method == "topology" else network.network_analysis
    with pytest.raises(FileExistsError):
        call(source, str(output), **kwargs)
    assert injected == [target_name]
    assert sentinel.read_bytes() == b"outside sentinel must survive concurrent insertion\n"
    assert (output / target_name).is_symlink()
    # Earlier reservations remain empty; no graph contents are written before all names are reserved.
    assert all(p.is_symlink() or p.stat().st_size == 0 for p in output.iterdir())


def _tea_kgml_resource(tmp_path):
    resource = tmp_path / 'tea_resource'
    resource.mkdir()
    kgml = resource / 'csin00941.kgml'
    kgml.write_text('''<?xml version="1.0"?>
<!DOCTYPE pathway SYSTEM "https://www.kegg.jp/kegg/xml/KGML_v0.7.2_.dtd">
<pathway name="path:csin00941" org="csin" number="00941" title="Flavonoid biosynthesis">
<entry id="1" name="cpd:C00001" type="compound"/>
<entry id="2" name="cpd:C00002" type="compound"/>
<entry id="3" name="cpd:C00003" type="compound"/>
<entry id="4" name="csin:1" type="gene" reaction="rn:R00001"/>
<entry id="5" name="csin:2" type="gene" reaction="rn:R00002"/>
<reaction id="4" name="rn:R00001" type="irreversible"><substrate id="1" name="cpd:C00001"/><product id="2" name="cpd:C00002"/></reaction>
<reaction id="5" name="rn:R00002" type="reversible"><substrate id="2" name="cpd:C00002"/><product id="3" name="cpd:C00003"/></reaction>
<relation entry1="1" entry2="3" type="ECrel"/>
</pathway>''')
    cross = resource / 'cross.tsv'
    cross.write_text('cpd:C00001\tchebi:1\ncpd:C00002\tchebi:2\ncpd:C00003\tchebi:3\n')
    import hashlib
    def record(path):
        return {'path': path.name, 'bytes': path.stat().st_size,
                'sha256': hashlib.sha256(path.read_bytes()).hexdigest()}
    manifest = resource / 'manifest.json'
    manifest.write_text(json.dumps({'schema_version': 1, 'provider': 'KEGG',
        'resource_id': 'KEGG:csin00941', 'species': 'Camellia sinensis',
        'pathway_id': 'csin00941', 'release': 'download-20261208',
        'license': 'KEGG terms', 'source_url': 'https://rest.kegg.jp/get/csin00941/kgml',
        'archive': {**record(kgml), 'format': 'KGML'}, 'crossrefs': record(cross)}))
    return dict(species='Camellia sinensis', pathway_id='csin00941',
                archive_path=str(kgml), manifest_path=str(manifest))


def test_tea_kgml_real_reactions_and_direction(tmp_path):
    kwargs = _tea_kgml_resource(tmp_path)
    path = tmp_path / 'observed.csv'
    pd.DataFrame([{'feature_id': 'tea1', 'chebi_id': 'CHEBI:2', 'is_hit': True}]).to_csv(path, index=False)
    out = tmp_path / 'tea_output'
    topology.topology_analysis(str(path), str(out), **kwargs)
    edges = pd.read_csv(out / 'pathway_topology_edges.csv')
    assert set(zip(edges.source, edges.target)) == {('CHEBI:1', 'CHEBI:2'), ('CHEBI:2', 'CHEBI:3'), ('CHEBI:3', 'CHEBI:2')}
    result = pd.read_csv(out / 'pathway_topology_result.csv').iloc[0]
    assert result['impact'] == pytest.approx(1.0)
    audit = json.loads((out / 'pathway_topology_audit.json').read_text())
    assert audit['provider'] == 'KEGG' and audit['flux_inference'] is False
    assert 'KGML' in audit['method'] and 'bqbiol:is' not in audit['projection']
    network.network_analysis(str(path), str(tmp_path / 'tea_network'), **kwargs)
    network_audit = json.loads((tmp_path / 'tea_network/pathway_network_audit.json').read_text())
    assert network_audit['mapped_unique_compounds'] == 1


@pytest.mark.parametrize('field,value', [('species', 'Homo sapiens'), ('pathway_id', 'csin00944')])
def test_tea_kgml_rejects_species_pathway_mismatch(tmp_path, field, value):
    kwargs = _tea_kgml_resource(tmp_path)
    kwargs[field] = value
    assert not topology.is_available(**kwargs)


def test_tea_kgml_crossref_tamper_is_rejected(tmp_path):
    kwargs = _tea_kgml_resource(tmp_path)
    (tmp_path / 'tea_resource/cross.tsv').write_text('cpd:C00001\tchebi:999\n')
    assert not network.is_available(**kwargs)
