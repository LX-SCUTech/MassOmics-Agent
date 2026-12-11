"""Read the current staged manifest without discovering obsolete attempts."""
from __future__ import annotations

import json
from pathlib import Path


def is_invalidated_artifact(path: str | Path) -> bool:
    """Reject archived paths, including aliases pointing into the archive."""
    candidate = Path(path)
    return "_invalidated" in candidate.parts or "_invalidated" in candidate.resolve().parts


def current_artifact_filter(root: str | Path):
    root = Path(root).resolve()
    manifest = root / "artifact_manifest.json"
    if not (root / "replan_trace.json").is_file() or not manifest.is_file():
        return lambda path: not is_invalidated_artifact(path)
    records = json.loads(manifest.read_text(encoding="utf-8")).get("artifacts", [])
    directories = {Path(record["output_dir"]).resolve() for record in records if record.get("output_dir")}
    # D2 companion paths (measurement state / audit / feature ids) belong to the
    # current attempt too; they live under _provenance/ next to the matrix.
    for record in records:
        for view in record.get("feature_views") or []:
            if not isinstance(view, dict):
                continue
            for key in ("path", "measurement_state_path", "processing_audit_path",
                        "feature_ids_path"):
                value = view.get(key)
                if isinstance(value, str) and value:
                    candidate = Path(value).resolve()
                    directories.add(candidate if candidate.is_dir() else candidate.parent)

    def current(path):
        if is_invalidated_artifact(path):
            return False
        candidate = Path(path).resolve()
        return (candidate.parent == root or candidate in directories
                or any(directory in candidate.parents for directory in directories))

    return current
