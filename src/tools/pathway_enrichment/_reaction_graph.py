"""Fixed Reactome SBML and tea KEGG KGML reaction graphs and an explicitly declared ChEBI projection.

This is structural analysis of modelled reaction directions, not sample flux,
kinetics, enrichment significance or an implementation of another software tool.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from contextlib import ExitStack
import re
import tarfile
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import networkx as nx
import pandas as pd

from src.result_tables import resolve_result_table
from src.table_contracts import read_table

from ._input_evidence import (
    normalize_chebi as _chebi_id,
    preflight_pathway_outputs,
    prepare_graph_input,
    publish_audit,
)

SBML = "http://www.sbml.org/sbml/level3/version1/core"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
BIO = "http://biomodels.net/biology-qualifiers/"
NS = {"s": SBML, "rdf": RDF, "b": BIO}
REPOSITORY = Path(__file__).resolve().parents[3]
CENTRALITY = "directed_unweighted_shortest_path_betweenness_normalized_endpoints_excluded"
DIRECTION_NOTE = "SBML modelled biological direction and reversible flag; no sample-specific flux inference"
PROJECTION_NOTE = (
    "One node per unique exact bqbiol:is ChEBI; compartments collapsed; each real reaction "
    "projects every exact reactant to every exact product. Reverse pairs only for reversible=true. "
    "Self loops removed; parallel reaction evidence retained, simple directed adjacency for centrality. "
    "Modifiers, complexes and hasPart-only identities cannot create projected metabolite edges. "
    "No currency-metabolite removal; stoichiometry is evidence, not shortest-path distance."
)


class PathwayResourceUnavailable(NotImplementedError):
    """A required explicit reaction resource or scientific input is unavailable."""


def _sha(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _require_resource_arguments(species, pathway_id, archive_path, manifest_path):
    missing = [name for name, value in (("species", species), ("pathway_id", pathway_id),
               ("archive_path", archive_path), ("manifest_path", manifest_path)) if not value]
    if missing:
        raise PathwayResourceUnavailable("缺少显式反应资源参数: " + ", ".join(missing))
    if not re.fullmatch(r"(?:R-HSA-[1-9]\d*|csin\d{5})", str(pathway_id)):
        raise ValueError("Only explicit human Reactome R-HSA or tea KEGG csin pathway_id is supported")


def resolve_archive_alias(archive_path, pathway_relations):
    if archive_path and pathway_relations and Path(archive_path).resolve() != Path(pathway_relations).resolve():
        raise ValueError("conflicting archive_path and pathway_relations")
    return archive_path or pathway_relations


def _chebi_uri(uri):
    """Recognize only explicit official ChEBI URI forms, not labels or hasPart."""
    uri = str(uri)
    if "chebi" not in uri.casefold():
        return None
    parsed = urlsplit(uri)
    if parsed.scheme in {"http", "https"} and parsed.netloc.casefold() in {"identifiers.org", "www.identifiers.org"}:
        identifier = unquote(parsed.path.strip("/"))
        match = re.fullmatch(r"chebi[:/](?:CHEBI:)?([1-9]\d*)", identifier, re.IGNORECASE)
        if match:
            return "CHEBI:" + match.group(1)
    if parsed.scheme in {"http", "https"} and parsed.netloc.casefold() in {"ebi.ac.uk", "www.ebi.ac.uk"}:
        if parsed.path == "/chebi/searchId.do":
            values = parse_qs(parsed.query).get("chebiId", [])
            if len(values) == 1:
                return _chebi_id(values[0])
        match = re.fullmatch(r"/chebi/(?:searchId\.do/)?(CHEBI:[1-9]\d*)", unquote(parsed.path), re.IGNORECASE)
        if match:
            return _chebi_id(match.group(1))
    raise ValueError(f"Unsupported ChEBI annotation URI: {uri!r}")


def _identity(species):
    exact, parts, exact_uris = set(), set(), []
    metaid = species.get("metaid")
    for description in species.findall("s:annotation/rdf:RDF/rdf:Description", NS):
        if not metaid or description.get(f"{{{RDF}}}about") != "#" + metaid:
            continue
        for qualifier in ("is", "hasPart"):
            for li in description.findall(f"b:{qualifier}/rdf:Bag/rdf:li", NS):
                uri = li.get(f"{{{RDF}}}resource", "")
                identifier = _chebi_uri(uri)
                if identifier:
                    (exact if qualifier == "is" else parts).add(identifier)
                    if qualifier == "is":
                        exact_uris.append(uri)
    if len(exact) > 1:
        raise ValueError(f"Ambiguous exact ChEBI identities on SBML species {species.get('id')}")
    return (next(iter(exact)) if exact else "", sorted(set(exact_uris)), sorted(parts))


def _parse_model(raw, pathway_id):
    if len(raw) > 64 * 1024 * 1024 or re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", raw, re.IGNORECASE):
        raise ValueError("Unsupported or unsafe SBML XML declarations/size")
    try:
        xml = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("Malformed SBML XML") from exc
    if xml.tag != f"{{{SBML}}}sbml" or xml.get("level") != "3" or xml.get("version") != "1":
        raise ValueError("Only SBML Level 3 Version 1 core is supported")
    models = xml.findall("s:model", NS)
    if len(models) != 1 or models[0].get("id") != "pathway_" + pathway_id.rsplit("-", 1)[1]:
        raise ValueError("SBML model identifier does not match requested pathway_id")
    model = models[0]
    compartments = {el.get("id") for el in model.findall("s:listOfCompartments/s:compartment", NS)}
    species = {}
    for el in model.findall("s:listOfSpecies/s:species", NS):
        identifier, compartment = el.get("id"), el.get("compartment", "")
        if not identifier or identifier in species or compartment not in compartments:
            raise ValueError("Missing/duplicate species identity or unknown compartment in SBML")
        chebi, uris, parts = _identity(el)
        species[identifier] = {
            "id": identifier, "name": el.get("name", ""), "compartment": compartment,
            "chebi_id": chebi, "exact_uris": uris, "has_part_chebi": parts,
            "mapping_status": "exact_bqbiol_is" if chebi else "hasPart_only" if parts else "no_exact_chebi",
            "sbo_term": el.get("sboTerm", ""),
        }
    if not species:
        raise ValueError("SBML has no species")
    reactions, reaction_ids = [], set()
    for el in model.findall("s:listOfReactions/s:reaction", NS):
        identifier, reversible = el.get("id"), el.get("reversible")
        if not identifier or identifier in reaction_ids or reversible not in {"true", "false", "1", "0"}:
            raise ValueError("Missing/duplicate reaction identity or explicit reversible flag")
        reaction_ids.add(identifier)
        reaction = {"id": identifier, "name": el.get("name", ""), "reversible": reversible in {"true", "1"},
                    "reactants": [], "products": [], "modifiers": []}
        for side, container, tag in (("reactants", "listOfReactants", "speciesReference"),
                ("products", "listOfProducts", "speciesReference"),
                ("modifiers", "listOfModifiers", "modifierSpeciesReference")):
            for ref in el.findall(f"s:{container}/s:{tag}", NS):
                target = ref.get("species")
                if target not in species:
                    raise ValueError(f"Unknown species reference in SBML reaction {identifier}: {target}")
                coefficient = None
                if side != "modifiers":
                    try:
                        coefficient = float(ref.get("stoichiometry", "nan"))
                    except (TypeError, ValueError) as exc:
                        raise ValueError("Invalid SBML stoichiometry") from exc
                    if not math.isfinite(coefficient) or coefficient <= 0 or ref.get("constant") not in {"true", "1"}:
                        raise ValueError("Require explicit finite positive constant SBML stoichiometry")
                reaction[side].append({"species": target, "stoichiometry": coefficient,
                    "reference_id": ref.get("id", ""), "sbo_term": ref.get("sboTerm", "")})
        if not reaction["reactants"] and not reaction["products"]:
            raise ValueError("Reaction has neither reactants nor products")
        reactions.append(reaction)
    if not reactions or not any(row["chebi_id"] for row in species.values()):
        raise ValueError("SBML has no reactions or no exact bqbiol:is ChEBI identities")
    return species, reactions, model.get("name", pathway_id)



def _kegg_crossrefs(path):
    """Use only unique explicit KEGG-to-ChEBI cross-references."""
    mapping = {}
    raw = Path(path).read_bytes()
    if len(raw) > 64 * 1024 * 1024:
        raise ValueError("KEGG cross-reference table too large")
    for line in raw.decode("utf-8-sig").splitlines():
        if not line.strip():
            continue
        fields = line.split("\t")
        if len(fields) != 2 or not re.fullmatch(r"cpd:C\d{5}", fields[0]):
            raise ValueError("Invalid KEGG cross-reference row")
        mapping.setdefault(fields[0][4:], set()).add(_chebi_id(fields[1]))
    return ({key: next(iter(values)) for key, values in mapping.items() if len(values) == 1},
            {key: sorted(values) for key, values in mapping.items() if len(values) > 1})


def _kegg_resource(species, pathway_id, archive, manifest_file, manifest):
    if (str(species).strip().casefold() != "camellia sinensis"
            or str(manifest.get("species", "")).strip().casefold() != "camellia sinensis"
            or not re.fullmatch(r"csin\d{5}", str(pathway_id))
            or manifest.get("pathway_id") != pathway_id):
        raise ValueError("KEGG reaction resource species/pathway mismatch")
    for field in ("resource_id", "release", "license", "source_url"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"KEGG resource manifest missing {field}")
    verified = {}
    for label in ("archive", "crossrefs"):
        record = manifest.get(label)
        if not isinstance(record, dict) or not record.get("path"):
            raise ValueError(f"Missing KEGG {label} manifest record")
        path = Path(record["path"])
        path = path.resolve() if path.is_absolute() else (manifest_file.parent / path).resolve()
        if not path.is_file() or not 0 < path.stat().st_size <= 64 * 1024 * 1024:
            raise ValueError(f"Invalid KEGG {label} file/size")
        if record.get("bytes") != path.stat().st_size or record.get("sha256") != _sha(path):
            raise ValueError(f"KEGG {label} size/SHA256 mismatch")
        verified[label] = path
    if verified["archive"] != archive or manifest["archive"].get("format") != "KGML":
        raise ValueError("KEGG KGML archive path/format mismatch")
    return {"resource_id": manifest["resource_id"], "provider": "KEGG", "release": manifest["release"],
        "species": manifest["species"], "pathway_id": pathway_id, "archive_path": str(archive),
        "archive_sha256": _sha(archive), "manifest_path": str(manifest_file),
        "manifest_sha256": _sha(manifest_file), "license": manifest["license"],
        "source_url": manifest["source_url"], "crossref_path": str(verified["crossrefs"]),
        "crossref_sha256": _sha(verified["crossrefs"])}


def _load_kegg_model(audit):
    raw = Path(audit["archive_path"]).read_bytes()
    # ElementTree does not fetch the official external DTD. Internal declarations
    # and arbitrary doctypes are rejected; no external entity is resolved.
    official_dtd = br'<!DOCTYPE pathway SYSTEM "https://www\.kegg\.jp/kegg/xml/KGML_v0\.7\.2_\.dtd">'
    safe = re.sub(official_dtd, b"", raw)
    if re.search(br"<!\s*(?:DOCTYPE|ENTITY)\b", safe, re.IGNORECASE):
        raise ValueError("Unsupported KGML XML declarations")
    try:
        root = ET.fromstring(safe)
    except ET.ParseError as exc:
        raise ValueError("Malformed or truncated KGML XML") from exc
    pathway_id = audit["pathway_id"]
    if (root.tag != "pathway" or root.get("name") != "path:" + pathway_id
            or root.get("org") != "csin" or root.get("number") != pathway_id[4:]):
        raise ValueError("KGML root species/pathway mismatch")
    crossrefs, ambiguous = _kegg_crossrefs(audit["crossref_path"])
    entries, rows = {}, {}
    for el in root.findall("entry"):
        identifier = el.get("id")
        if not identifier or identifier in entries:
            raise ValueError("Missing or duplicate KGML entry ID")
        entries[identifier] = el
        if el.get("type") != "compound":
            continue
        compound = el.get("name", "").removeprefix("cpd:")
        if not re.fullmatch(r"C\d{5}", compound):
            raise ValueError("KGML compound entry must contain one explicit KEGG ID")
        chebi = crossrefs.get(compound, "")
        rows[identifier] = {"id": identifier, "name": compound, "compartment": "",
            "chebi_id": chebi, "exact_uris": [], "has_part_chebi": [],
            "mapping_status": "unique_kegg_chebi_crossref" if chebi else
                "ambiguous_kegg_chebi_crossref" if compound in ambiguous else "no_kegg_chebi_crossref"}
    reactions, seen = [], set()
    for el in root.findall("reaction"):
        identifier, kind = el.get("id"), el.get("type")
        if not identifier or identifier in seen or identifier not in entries or kind not in {"irreversible", "reversible"}:
            raise ValueError("Invalid KGML reaction ID/type")
        declared = entries[identifier].get("reaction")
        name = el.get("name", "")
        if declared is not None:
            names = set(name.split())
            if not names or not names.issubset(declared.split()):
                raise ValueError(f"KGML reaction {identifier} conflicts with its entry declaration")
        seen.add(identifier)
        reaction = {"id": identifier, "name": name, "reversible": kind == "reversible",
                    "reactants": [], "products": [], "modifiers": []}
        for tag, side in (("substrate", "reactants"), ("product", "products")):
            for ref in el.findall(tag):
                target = ref.get("id")
                if target not in rows or ref.get("name") != "cpd:" + rows[target]["name"]:
                    raise ValueError("Unknown or mismatched KGML substrate/product")
                reaction[side].append({"species": target, "stoichiometry": None,
                    "reference_id": target, "sbo_term": ""})
        if not reaction["reactants"] or not reaction["products"]:
            raise ValueError("KGML reaction requires substrates and products")
        reactions.append(reaction)
    if not reactions or not any(row["chebi_id"] for row in rows.values()):
        raise ValueError("KGML has no usable reactions/ChEBI mapping")
    audit.update({"model_name": root.get("title", pathway_id), "member": Path(audit["archive_path"]).name,
        "member_sha256": _sha(audit["archive_path"]), "consumer_validation": "validated_selected_KGML_model",
        "model_species": len(rows), "model_reactions": len(reactions),
        "exact_chebi_species": sum(bool(row["chebi_id"]) for row in rows.values()),
        "ambiguous_kgml_compounds": {row["name"]: ambiguous[row["name"]] for row in rows.values() if row["name"] in ambiguous},
        "ignored_relation_count": len(root.findall("relation")),
        "stoichiometry_basis": "not encoded by KGML; not inferred"})
    return rows, reactions, audit


def validate_resource_identity(*, species, pathway_id, archive_path, manifest_path):
    """Validate selected resource provenance and archive bytes without opening tar/XML."""
    _require_resource_arguments(species, pathway_id, archive_path, manifest_path)
    archive, manifest_file = Path(archive_path).resolve(), Path(manifest_path).resolve()
    if not archive.is_file() or not manifest_file.is_file():
        raise FileNotFoundError("Explicit SBML/KGML model resource or manifest does not exist")
    try:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as exc:
        raise ValueError("Invalid reaction resource JSON manifest") from exc
    if isinstance(manifest, dict) and manifest.get("schema_version") == 1 and manifest.get("provider") == "KEGG":
        return _kegg_resource(species, pathway_id, archive, manifest_file, manifest)
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1 or manifest.get("provider") != "Reactome":
        raise ValueError("Unsupported reaction resource manifest/provider")
    if not re.fullmatch(r"R-HSA-[1-9]\d*", str(pathway_id)) or manifest.get("pathway_id", pathway_id) != pathway_id:
        raise ValueError("Reactome reaction resource pathway mismatch; expected human R-HSA pathway_id")
    if str(manifest.get("species", "")).strip().casefold() != str(species).strip().casefold() or str(species).strip().casefold() != "homo sapiens":
        raise ValueError("Reaction resource species mismatch; this adapter requires Homo sapiens")
    for field in ("resource_id", "release", "license", "source_url"):
        if not isinstance(manifest.get(field), str) or not manifest[field].strip():
            raise ValueError(f"Reaction resource manifest missing {field}")
    record = manifest.get("archive", {})
    if not isinstance(record, dict) or record.get("format") != "gzip-compressed tar":
        raise ValueError("Unsupported reaction archive format")
    declared = Path(record.get("path", ""))
    candidates = {declared.resolve()} if declared.is_absolute() else {(manifest_file.parent / declared).resolve(), (REPOSITORY / declared).resolve()}
    if archive not in candidates:
        raise ValueError("Explicit archive path disagrees with resource manifest")
    digest = _sha(archive)
    if not re.fullmatch(r"[a-f0-9]{64}", str(record.get("sha256", ""))) or record["sha256"] != digest:
        raise ValueError("Reaction archive SHA256 mismatch")
    if record.get("bytes") != archive.stat().st_size:
        raise ValueError("Reaction archive size mismatch")
    return {"resource_id": manifest["resource_id"], "provider": "Reactome", "release": manifest["release"],
        "species": manifest["species"], "pathway_id": pathway_id,
        "archive_path": str(archive), "archive_sha256": digest,
        "manifest_path": str(manifest_file), "manifest_sha256": _sha(manifest_file),
        "license": manifest["license"], "source_url": manifest["source_url"],
        "manifest_readiness": manifest.get("readiness")}


def load_reaction_model(*, species, pathway_id, archive_path, manifest_path):
    """Validate identity and read one KGML file or one SBML member without extraction."""
    audit = validate_resource_identity(species=species, pathway_id=pathway_id,
        archive_path=archive_path, manifest_path=manifest_path)
    if audit["provider"] == "KEGG":
        return _load_kegg_model(audit)
    archive = Path(audit["archive_path"])
    member_name = pathway_id + ".sbml"
    try:
        with tarfile.open(archive, "r:gz") as handle:
            members = [member for member in handle.getmembers() if member.name == member_name]
            if len(members) != 1:
                raise ValueError("Requested pathway member missing or duplicated in SBML archive")
            member = members[0]
            if not member.isfile() or member.size <= 0 or member.size > 64 * 1024 * 1024:
                raise ValueError("Unsupported selected SBML archive member")
            with handle.extractfile(member) as stream:
                raw = stream.read()
    except (tarfile.TarError, OSError) as exc:
        raise ValueError("Invalid gzip-compressed SBML tar archive") from exc
    rows, reactions, model_name = _parse_model(raw, pathway_id)
    audit.update({"model_name": model_name, "member": member_name,
        "member_sha256": hashlib.sha256(raw).hexdigest(),
        "consumer_validation": "validated_selected_SBML_model",
        "model_species": len(rows), "model_reactions": len(reactions),
        "exact_chebi_species": sum(bool(row["chebi_id"]) for row in rows.values()),
        "hasPart_only_species": sum(row["mapping_status"] == "hasPart_only" for row in rows.values())})
    return rows, reactions, audit


def resource_available(**kwargs):
    try:
        load_reaction_model(**kwargs)
        return True
    except (PathwayResourceUnavailable, ValueError, OSError, TypeError, KeyError):
        return False


def _observations(input_dir, pathway_id, pathway_id_column):
    candidate = Path(input_dir)
    path = candidate.resolve() if candidate.is_file() else Path(resolve_result_table(str(candidate), role="annotation")).resolve()
    if path.suffix.casefold() != ".csv":
        raise ValueError("Graph methods require an explicit observed CSV table")
    frame = read_table(path)
    required = {"feature_id", "chebi_id", "is_hit"}
    if frame.empty or not required.issubset(frame.columns):
        raise ValueError("Observed CSV requires feature_id, chebi_id, is_hit and at least one row")
    if pathway_id_column in frame and not frame[pathway_id_column].astype(str).eq(pathway_id).all():
        raise ValueError("CSV pathway column conflicts with explicit pathway_id")
    observations = {}
    for row in frame.to_dict("records"):
        feature = str(row["feature_id"]).strip() if pd.notna(row["feature_id"]) else ""
        namespace = str(row.get("feature_namespace", "")).strip() if pd.notna(row.get("feature_namespace", "")) else ""
        if not feature:
            raise ValueError("Missing feature_id in observed CSV")
        chebi = _chebi_id(row["chebi_id"])
        flag = str(row["is_hit"]).strip().casefold()
        if flag not in {"true", "false", "1", "0"}:
            raise ValueError("is_hit must be an explicit true/false or 1/0 value")
        value = {"feature_id": feature, "feature_namespace": namespace, "chebi_id": chebi, "is_hit": flag in {"true", "1"}}
        key = (namespace, feature)
        if key in observations and observations[key] != value:
            raise ValueError("conflicting candidate identity or is_hit for the same feature")
        observations[key] = value
    return path, list(observations.values()), len(frame)


def _projection(species, reactions):
    graph = nx.DiGraph()
    graph.add_nodes_from(sorted({row["chebi_id"] for row in species.values() if row["chebi_id"]}))
    evidence, removed_self_loops = [], 0
    for reaction in reactions:
        for left in reaction["reactants"]:
            for right in reaction["products"]:
                a, b = species[left["species"]]["chebi_id"], species[right["species"]]["chebi_id"]
                if not a or not b:
                    continue
                if a == b:
                    removed_self_loops += 1
                    continue
                pairs = [(a, b, left, right, "forward")]
                if reaction["reversible"]:
                    pairs.append((b, a, right, left, "reverse"))
                for source, target, source_ref, target_ref, direction in pairs:
                    graph.add_edge(source, target)
                    evidence.append({"source": source, "target": target, "reaction_id": reaction["id"],
                        "source_species": source_ref["species"], "target_species": target_ref["species"],
                        "source_stoichiometry": source_ref["stoichiometry"], "target_stoichiometry": target_ref["stoichiometry"],
                        "direction": direction, "reversible": reaction["reversible"]})
    return graph, evidence, removed_self_loops


def _bipartite(species, reactions):
    nodes, edges = [], []
    for row in species.values():
        nodes.append({"node_id": "species:" + row["id"], "node_type": "species", "model_id": row["id"],
            "name": row["name"], "compartment": row["compartment"], "chebi_id": row["chebi_id"],
            "mapping_status": row["mapping_status"], "exact_identity_uris": json.dumps(row["exact_uris"]),
            "has_part_chebi": json.dumps(row["has_part_chebi"]), "reversible": ""})
    for reaction in reactions:
        rid = "reaction:" + reaction["id"]
        nodes.append({"node_id": rid, "node_type": "reaction", "model_id": reaction["id"], "name": reaction["name"],
            "compartment": "", "chebi_id": "", "mapping_status": "reaction_not_compound",
            "exact_identity_uris": "[]", "has_part_chebi": "[]", "reversible": reaction["reversible"]})
        for side, role in (("reactants", "reactant"), ("products", "product"), ("modifiers", "modifier")):
            for ref in reaction[side]:
                sid = "species:" + ref["species"]
                source, target = (rid, sid) if role == "product" else (sid, rid)
                record = {"source": source, "target": target, "role": role,
                    "reaction_id": reaction["id"], "species_id": ref["species"],
                    "reference_id": ref["reference_id"], "stoichiometry": ref["stoichiometry"],
                    "sbo_term": ref["sbo_term"], "reversible": reaction["reversible"]}
                edges.append(record)
                if reaction["reversible"] and role != "modifier":
                    edges.append({**record, "source": target, "target": source,
                                  "role": "reverse_product" if role == "reactant" else "reverse_reactant"})
    return nodes, edges


def analyze(input_dir, output_dir, *, method, species, pathway_id, archive_path, manifest_path, pathway_id_column="pathway",
            annotation_candidates_dir=None):
    rows, reactions, audit = load_reaction_model(species=species, pathway_id=pathway_id,
        archive_path=archive_path, manifest_path=manifest_path)
    # Resolve model and every planned destination before the dual-input join writes evidence.
    output = Path(output_dir).resolve()
    for key in ("archive_path", "manifest_path", "crossref_path"):
        if key in audit and output.is_relative_to(Path(audit[key]).parent):
            raise ValueError("Output directory cannot be inside the original resource directory")
    prefix = "pathway_" + method
    table_names = ["result", "nodes", "edges", "mapping"]
    if method == "topology":
        table_names.append("centrality")
    csv_names = {name: f"{prefix}_{name}.csv" for name in table_names}
    audit_name, summary_name = f"{prefix}_audit.json", f"{prefix}_summary.txt"
    output_names = [*csv_names.values(), audit_name, summary_name]
    impact_scope = None
    if annotation_candidates_dir is not None:
        preflight_pathway_outputs(output, "pathway_graph_input.csv", *output_names)
        input_dir = prepare_graph_input(input_dir, annotation_candidates_dir, output,
                                        kegg_crossrefs_path=audit.get("crossref_path"))
        if method == "topology" and audit["provider"] == "Reactome":
            from ._pathway_views import reactome_scope

            connection = json.loads((output / "pathway_input_audit.json").read_text(encoding="utf-8"))
            impact_scope = reactome_scope(connection, audit)
    input_path, observations, nrows = _observations(input_dir, pathway_id, pathway_id_column)
    projection, projected_edges, self_loops = _projection(rows, reactions)
    graph_ids = set(projection)
    compounds = {row["chebi_id"] for row in observations}
    mapped = compounds & graph_ids
    if not mapped:
        raise ValueError("No observed ChEBI identity maps exactly to the selected pathway")
    hits = {row["chebi_id"] for row in observations if row["is_hit"]}
    hit_mapped = hits & mapped
    mappings = [{**row, "mapping_status": ("unique_kegg_chebi_crossref" if audit["provider"] == "KEGG" else "exact_bqbiol_is") if row["chebi_id"] in graph_ids else "outside_pathway",
                 "model_species_ids": json.dumps(sorted(k for k, value in rows.items() if value["chebi_id"] == row["chebi_id"]))}
                for row in observations]
    kegg = audit["provider"] == "KEGG"
    audit.update({"role": "pathway_" + method, "method": ("KEGG KGML" if kegg else "Reactome SBML") + " directed reaction " + method,
        "execution_kind": "real", "backend_identity": "Python networkx " + nx.__version__,
        "input_path": str(input_path), "input_sha256": _sha(input_path), "input_rows": nrows,
        "input_unique_features": len(observations), "input_unique_compounds": len(compounds),
        "mapped_unique_compounds": len(mapped), "mapping_coverage": len(mapped) / len(compounds),
        "hit_unique_compounds": len(hits), "hit_mapped_compounds": len(hit_mapped),
        "unmapped_unique_compounds": sorted(compounds - graph_ids),
        "compound_hit_rule": "any explicit is_hit after validating each feature's unambiguous identity; unique ChEBI counted once",
        "background_scope": "all caller-supplied observed rows; completeness is a caller obligation",
        "projection": ("Unique explicitly cross-referenced ChEBI; only KGML substrate-to-product reaction edges; relations excluded; reverse edges only for reversible reactions; compartments unspecified; stoichiometry unknown" if kegg else PROJECTION_NOTE), "projection_nodes": len(projection), "projection_edges": projection.number_of_edges(),
        "removed_projection_self_loops": self_loops, "direction_semantics": ("KGML model reaction direction and reversible flag; no sample-specific flux inference" if kegg else DIRECTION_NOTE),
        "flux_inference": False, "pvalue_computed": False})
    if method == "topology":
        centrality = nx.betweenness_centrality(projection, normalized=True, weight=None, endpoints=False, k=None)
        denominator = math.fsum(centrality.values())
        impact = math.fsum(centrality[node] for node in hit_mapped) / denominator if denominator > 0 else None
        status = "undefined_impact" if denominator == 0 else "computed" if hit_mapped else "no_hit"
        audit.update({"centrality_definition": CENTRALITY,
            "centrality_formula": "sum sigma_st(v)/sigma_st divided by (N-1)(N-2); s,t distinct and exclude v; unreachable pairs contribute 0",
            "centrality_sum": denominator, "impact": impact,
            "impact_status": "undefined_impact" if denominator == 0 else "computed",
            "impact_definition": "sum centrality of unique mapped hit ChEBI / sum centrality of all pathway-projection ChEBI; zero denominator is undefined",
            "status": status})
        nodes = [{"node_id": node, "chebi_id": node, "centrality": centrality[node], "is_hit": node in hit_mapped,
            "model_species_ids": json.dumps(sorted(key for key, value in rows.items() if value["chebi_id"] == node))}
            for node in sorted(projection)]
        edges = projected_edges
        extra_tables = {"centrality": pd.DataFrame([{ "chebi_id": row["chebi_id"], "centrality": row["centrality"],
            "is_hit": row["is_hit"], "n_model_species": len(json.loads(row["model_species_ids"]))} for row in nodes])}
    else:
        nodes, edges = _bipartite(rows, reactions)
        audit.update({"status": "computed" if hit_mapped else "no_hit", "centrality_definition": None,
                      "impact": None, "impact_status": "not_computed_by_network_method"})
        extra_tables = {}
    resource_evidence = {key: audit[key] for key in ("resource_id", "release", "pathway_id", "archive_sha256", "member_sha256")}
    node_frame = pd.DataFrame([{**row, **resource_evidence} for row in nodes])
    edge_columns = ["source", "target", "reaction_id", *resource_evidence]
    edge_frame = pd.DataFrame([{**row, **resource_evidence} for row in edges]) if edges else pd.DataFrame(columns=edge_columns)
    mapping_frame = pd.DataFrame([{**row, **resource_evidence} for row in mappings])
    result_keys = ["role", "method", "status", "species", "pathway_id", "release", "centrality_definition", "impact", "impact_status",
                   "input_unique_features", "input_unique_compounds", "mapped_unique_compounds", "mapping_coverage",
                   "hit_unique_compounds", "hit_mapped_compounds", "archive_sha256", "member_sha256"]
    if impact_scope and method == "topology" and not kegg:
        from ._pathway_views import impact_key

        audit["impact_key"] = impact_key(impact_scope, pathway_id, mapped)
        result_keys.append("impact_key")
    tables = {"result": pd.DataFrame([{key: audit.get(key) for key in result_keys}]),
              "nodes": node_frame, "edges": edge_frame, "mapping": mapping_frame, **extra_tables}
    if any((output / name).resolve() == input_path for name in csv_names.values()):
        raise ValueError("Output would overwrite the input CSV")
    summary_fields = ["role", "method", "status", "centrality_definition", "impact", "impact_status", "mapping_coverage", "species", "pathway_id", "release", "archive_sha256", "member_sha256", "direction_semantics"]
    summary_text = "\n".join(f"{key}: {audit.get(key)}" for key in summary_fields) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    # Pin the directory for preflight and creation; never follow an output-name symlink.
    directory_fd = os.open(output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        for name in output_names:
            try:
                os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise FileExistsError(f"Refusing to replace existing graph output: {output / name}")
        with ExitStack() as stack:
            handles = {}
            # Publish the complete audit exclusively after tables have closed.
            for name in [*csv_names.values(), summary_name]:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                             0o666, dir_fd=directory_fd)
                handles[name] = stack.enter_context(os.fdopen(fd, "w", encoding="utf-8", newline=""))
            for name, frame in tables.items():
                frame.to_csv(handles[csv_names[name]], index=False)
            handles[summary_name].write(summary_text)
        publish_audit(output / audit_name, audit, directory_fd=directory_fd, exclusive=True)
    finally:
        os.close(directory_fd)
