"""Read the current staged manifest without discovering obsolete attempts."""
from __future__ import annotations

import json
from pathlib import Path


def is_invalidated_artifact(path: str | Path) -> bool:
    """Reject archived paths, including aliases pointing into the archive."""
    candidate = Path(path)
    return "_invalidated" in candidate.parts or "_invalidated" in candidate.resolve().parts


def current_artifact_paths(root: str | Path) -> set[Path]:
    """Only B files explicitly published in this run. History uses separate readers."""
    root = Path(root).resolve()
    manifest = root / "artifact_manifest.json"
    if not manifest.exists() and not manifest.is_symlink():
        return set()
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("产物清单路径异常")
    document = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or not isinstance(document.get("artifacts"), list):
        raise ValueError("产物清单缺少 artifacts 列表")
    paths = set()

    def include(value, directory):
        if not isinstance(value, str) or not value:
            raise ValueError("产物路径为空或格式不正确")
        path = root / value
        resolved = path.resolve()
        if (resolved.is_relative_to(directory) and resolved == path and not is_invalidated_artifact(path)
                and resolved.is_file() and not path.is_symlink()):
            paths.add(resolved)

    for record in document["artifacts"]:
        if not isinstance(record, dict) or not isinstance(record.get("files", []), list):
            raise ValueError("步骤产物记录格式错误")
        if not isinstance(record.get("output_dir"), str) or not record["output_dir"]:
            raise ValueError("步骤缺少输出目录")
        directory = root / record["output_dir"]
        if (directory.resolve() != directory or not directory.is_relative_to(root)
                or is_invalidated_artifact(directory)):
            continue
        for value in record.get("files", []):
            include(value, directory)
        if record.get("method_audit_path"):
            include(record["method_audit_path"], directory)
        if not isinstance(record.get("feature_views", []), list):
            raise ValueError("步骤产物用途记录格式错误")
        for view in record.get("feature_views", []):
            if not isinstance(view, dict):
                raise ValueError("产物用途记录格式错误")
            for key in ("path", "measurement_state_path", "processing_audit_path",
                        "feature_ids_path", "provenance_path"):
                if view.get(key):
                    include(view[key], directory)
    return paths


def current_artifact_filter(root: str | Path):
    root = Path(root).resolve()
    paths = current_artifact_paths(root)

    def current(path):
        candidate = root / path
        return (candidate == candidate.resolve() and not is_invalidated_artifact(candidate)
                and candidate.resolve() in paths and candidate.is_file())

    return current
