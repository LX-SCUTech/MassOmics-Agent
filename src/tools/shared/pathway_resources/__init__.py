"""Fixed local pathway-resource identity checks shared by module 05."""

from collections import defaultdict
import hashlib
import json
import re
from pathlib import Path


def mapping_audit(mapping_tsv):
    """Describe the exact local mapping used; never fetch or infer resources."""
    path = Path(mapping_tsv).resolve()
    return {"mapping_path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def _mapping_rows(path, width):
    with path.open(encoding="utf-8-sig") as handle:
        for number, line in enumerate(handle, 1):
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != width:
                raise ValueError(f"{path}:{number} 应为 {width} 列无表头映射")
            yield number, [value.strip() for value in fields]


def exact_structure_identifiers(keys, database_dir=None, *, compound_key_tsv=None, kegg_cross_tsv=None):
    """Resolve exact keys through the same two-way checks for both local sources."""
    from src.table_contracts import normalize_inchikey

    requested = set(keys)
    if compound_key_tsv is not None or kegg_cross_tsv is not None:
        if compound_key_tsv is None or kegg_cross_tsv is None:
            raise ValueError("local_compound_key_tsv and local_kegg_cross_tsv are required together")
        compounds, cross = Path(compound_key_tsv), Path(kegg_cross_tsv)
        audit = {"status": "explicit_local_exact_key",
                 "files": {"compound_key": mapping_audit(compounds), "kegg_cross": mapping_audit(cross)}}
    else:
        root = Path(database_dir) if database_dir else Path(__file__).resolve().parents[4] / "database_file"
        manifest_path = root / "identifier_mapping_manifest.json"
        if not manifest_path.is_file():
            return {}, {"status": "unavailable", "reason": "no local identifier mapping manifest",
                        "ambiguous_structures": {}}
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        compounds, cross = root / "hmdb_compound_key.tsv", root / "hmdb_kegg_cross.tsv"
        files = {}
        for path in (compounds, cross):
            expected = manifest.get("files", {}).get(path.name, {}).get("sha256")
            if not path.is_file() or not expected:
                raise FileNotFoundError(f"declared exact identifier mapping unavailable: {path}")
            evidence = mapping_audit(path)
            if evidence["sha256"] != expected:
                raise ValueError(f"exact identifier mapping checksum mismatch: {path}")
            files[path.name] = evidence
        audit = {"status": "verified_local_exact_key", "files": files, "manifest": str(manifest_path)}

    # Reverse lookups must include keys outside this sample to detect collisions.
    key_hmdb, hmdb_keys = defaultdict(set), defaultdict(set)
    hmdb_kegg, kegg_hmdb = defaultdict(set), defaultdict(set)
    missing = 0
    for number, (hmdb, raw_key, _) in _mapping_rows(compounds, 3):
        if not re.fullmatch(r"HMDB[0-9]+", hmdb):
            raise ValueError(f"{compounds}:{number} 无效 HMDB 编号")
        if raw_key.casefold() in {"", "na", "nan", "none", "null", "n/a"}:
            missing += 1
            continue
        key = normalize_inchikey(raw_key)
        if not key:
            raise ValueError(f"{compounds}:{number} 无效的完整 InChIKey")
        if key in requested:
            key_hmdb[key].add(hmdb)
        hmdb_keys[hmdb].add(key)
    for number, (raw_kegg, hmdb) in _mapping_rows(cross, 2):
        kegg = raw_kegg.removeprefix("cpd:")
        if not re.fullmatch(r"C[0-9]{5}", kegg) or not re.fullmatch(r"HMDB[0-9]+", hmdb):
            raise ValueError(f"{cross}:{number} 无效的 KEGG/HMDB 编号")
        hmdb_kegg[hmdb].add(kegg)
        kegg_hmdb[kegg].add(hmdb)

    identifiers, ambiguous = {}, {}
    for key, hmdb_ids in key_hmdb.items():
        kegg_ids = {k for h in hmdb_ids for k in hmdb_kegg[h]}
        linked_hmdb = hmdb_ids | {h for k in kegg_ids for h in kegg_hmdb[k]}
        linked_keys = {s for h in linked_hmdb for s in hmdb_keys[h]}
        if len(linked_hmdb) != 1 or len(linked_keys) != 1 or len(kegg_ids) > 1:
            ambiguous[key] = {"hmdb_ids": sorted(linked_hmdb), "kegg_ids": sorted(kegg_ids),
                              "linked_structure_keys": sorted(linked_keys)}
            continue
        identifiers[key] = {"hmdb_id": next(iter(hmdb_ids))}
        if kegg_ids:
            identifiers[key]["kegg_id"] = next(iter(kegg_ids))
    audit.update(n_requested_structures=len(requested), n_resolved_structures=len(identifiers),
                 ambiguous_structures=ambiguous, n_missing_structure_keys=missing,
                 scope="unique complete InChIKey27 correspondence; no name/mass/SMILES inference")
    return identifiers, audit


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
    if not isinstance(declared_species, str) or not declared_species.strip():
        raise ValueError("Reactome 映射清单缺少有效 species")
    declared_species = declared_species.strip()
    if str(species).strip().casefold() != declared_species.casefold():
        raise ValueError(f"Reactome species mismatch: requested={species!r}, resource={declared_species!r}")
    release = manifest.get("release")
    if type(release) not in (str, int) or not release or not str(release).strip():
        raise ValueError("Reactome 映射清单缺少 release")
    release = str(release).strip()
    if path == default and (declared_species.casefold() != "homo sapiens" or release != "98"):
        raise ValueError("默认 Reactome v98 映射的物种或版本与安装声明不符")
    expected = manifest.get("sha256") or manifest.get("outputs", {}).get(path.name, {}).get("sha256")
    audit = mapping_audit(path)
    if not expected or audit["sha256"] != expected:
        raise ValueError(f"Reactome 映射 SHA256 与清单不符: {path}")
    return {**audit, "species": declared_species, "release": release, "manifest": str(manifest_path.resolve())}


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
