"""Fixed local pathway-resource identity checks shared by module 05."""

import hashlib
import json
from pathlib import Path


def mapping_audit(mapping_tsv):
    """Describe the exact local mapping used; never fetch or infer resources."""
    path = Path(mapping_tsv).resolve()
    return {"mapping_path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def exact_structure_identifiers(keys, database_dir=None):
    """Resolve complete structural keys through checksum-verified local exports.

    Chemical correspondence only; no species/pathway presence or identification
    confidence is inferred. Multiple IDs remain unresolved, never first-hit.
    """
    from collections import defaultdict

    root = Path(database_dir) if database_dir else Path(__file__).resolve().parents[4] / "database_file"
    manifest_path = root / "identifier_mapping_manifest.json"
    if not manifest_path.is_file():
        return {}, {"status": "unavailable", "reason": "no local identifier mapping manifest"}
    manifest = json.loads(manifest_path.read_text())
    files = {}
    for name in ("hmdb_compound_key.tsv", "hmdb_kegg_cross.tsv"):
        path = root / name
        expected = manifest.get("files", {}).get(name, {}).get("sha256")
        if not path.is_file() or not expected:
            raise FileNotFoundError(f"declared exact identifier mapping unavailable: {path}")
        evidence = mapping_audit(path)
        if evidence["sha256"] != expected:
            raise ValueError(f"exact identifier mapping checksum mismatch: {path}")
        files[name] = evidence
    selected = set(keys)
    key_hmdb = defaultdict(set)
    with (root / "hmdb_compound_key.tsv").open(encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) >= 2 and fields[1] in selected:
                key_hmdb[fields[1]].add(fields[0])
    hmdb_kegg = defaultdict(set)
    with (root / "hmdb_kegg_cross.tsv").open(encoding="utf-8") as handle:
        for line in handle:
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) == 2:
                hmdb_kegg[fields[1]].add(fields[0].removeprefix("cpd:"))
    identifiers = {}
    for key, hmdb_ids in key_hmdb.items():
        if len(hmdb_ids) != 1:
            continue
        hmdb = next(iter(hmdb_ids))
        identifiers[key] = {"hmdb_id": hmdb}
        kegg_ids = hmdb_kegg[hmdb]
        if len(kegg_ids) == 1:
            identifiers[key]["kegg_id"] = next(iter(kegg_ids))
    return identifiers, {"status": "verified_local_exact_key", "files": files,
        "manifest": str(manifest_path), "n_requested_structures": len(selected),
        "n_resolved_structures": len(identifiers),
        "scope": "exact complete InChIKey27 chemical correspondence only; no name/mass lookup"}


def validate_reactome_mapping(mapping_tsv, species, database_dir):
    """Require declared species, release and an exact mapping checksum."""
    path = Path(mapping_tsv).resolve()
    default = Path(database_dir).resolve() / "reactome_pathway.tsv"
    manifest_path = (Path(database_dir) / "reactome_v98_manifest.json" if path == default
                     else Path(str(path) + ".manifest.json"))
    if not manifest_path.is_file():
        raise FileNotFoundError(f"Reactome 映射缺少物种/版本清单: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    declared_species = manifest.get("species")
    if not declared_species or str(species).strip().casefold() != str(declared_species).strip().casefold():
        raise ValueError(f"Reactome species mismatch: requested={species!r}, resource={declared_species!r}")
    release = manifest.get("release")
    if not release:
        raise ValueError("Reactome 映射清单缺少 release")
    expected = manifest.get("sha256") or manifest.get("outputs", {}).get(path.name, {}).get("sha256")
    audit = mapping_audit(path)
    if not expected or audit["sha256"] != expected:
        raise ValueError(f"Reactome 映射 SHA256 与清单不符: {path}")
    return {**audit, "species": declared_species, "release": str(release), "manifest": str(manifest_path.resolve())}


def kegg_snapshot_audit(mapping_tsv):
    """Verify the installed generic KEGG snapshot against its recorded digest."""
    path = Path(mapping_tsv).resolve()
    provenance_path = path.parent / "download_provenance.json"
    if not provenance_path.is_file():
        raise FileNotFoundError(f"KEGG 固定映射缺少来源清单: {provenance_path}")
    provenance = json.loads(provenance_path.read_text(encoding="utf-8"))
    resources = [row for row in provenance.get("pathway_resources", [])
                 if Path(row.get("derived_path", "")).name == path.name]
    if len(resources) != 1:
        raise ValueError(f"KEGG 固定映射清单条目不唯一: {path}")
    resource = resources[0]
    audit = mapping_audit(path)
    if not resource.get("id") or audit["sha256"] != resource.get("derived_sha256"):
        raise ValueError(f"KEGG 固定映射 SHA256 与清单不符: {path}")
    return {**audit, "resource_id": resource["id"], "upstream_version": resource.get("upstream_version"),
            "pathway_scope": resource.get("pathway_scope"), "manifest": str(provenance_path)}
