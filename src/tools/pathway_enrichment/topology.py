"""Directed ChEBI-projection betweenness and impact for Reactome SBML or tea KEGG KGML."""
from typing import Any

from src.tools.pathway_enrichment._reaction_graph import (
    PathwayResourceUnavailable,
    analyze,
    resolve_archive_alias,
    resource_available,
)

METHOD = "topology"
IMPLEMENTED = True
REQUIRED_RESOURCES = (
    "Explicit species/pathway_id and fixed Reactome SBML or tea KEGG KGML resource/manifest with matching SHA256",
    "Full observed CSV with feature_id, unambiguous chebi_id and explicit is_hit, "
    "or full statistics with explicit selection and matching annotation candidates",
)


def is_available(*, species=None, pathway_id=None, archive_path=None, manifest_path=None) -> bool:
    """Validate an explicitly selected local model; an unspecified selection is unavailable."""
    return resource_available(species=species, pathway_id=pathway_id, archive_path=archive_path, manifest_path=manifest_path)


def topology_analysis(
    input_dir: str,
    output_dir: str,
    *,
    pathway_relations: str | None = None,
    pathway_id_column: str = "pathway",
    species: str | None = None,
    pathway_id: str | None = None,
    archive_path: str | None = None,
    manifest_path: str | None = None,
    annotation_candidates_dir: str | None = None,
    **_ignored: Any,
) -> None:
    """Compute normalized directed betweenness and unique-hit centrality fraction.

    Resource arguments are runtime-required. ``pathway_relations`` is a compatible
    archive alias. Unknown keywords fail; ``pathway_id_column`` validates that
    optional input column against the explicit pathway. No p-value is computed.

    Dual inputs require an explicit upstream selected/significant/joint_selected
    decision. The graph does not infer hits from a p-value threshold.
    """
    if _ignored:
        raise TypeError("unknown topology parameters: " + ", ".join(sorted(_ignored)))
    archive_path = resolve_archive_alias(archive_path, pathway_relations)
    return analyze(input_dir, output_dir, method=METHOD, species=species, pathway_id=pathway_id,
                   archive_path=archive_path, manifest_path=manifest_path,
                   annotation_candidates_dir=annotation_candidates_dir, pathway_id_column=pathway_id_column)


__all__ = ["METHOD", "IMPLEMENTED", "REQUIRED_RESOURCES", "PathwayResourceUnavailable", "is_available", "topology_analysis"]
