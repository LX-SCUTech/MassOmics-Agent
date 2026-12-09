"""Read-only C knowledge configuration; legacy A/B configuration stays unchanged."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import config as legacy_config
from src.runtime_paths import resolve_runtime_paths
PROJECT_ROOT = Path(__file__).resolve().parents[2]
RUNTIME_PATHS = resolve_runtime_paths(PROJECT_ROOT)
CURATED_CHROMA_PATH = legacy_config.CURATED_CHROMA_PATH


def knowledge_paths(policy: str) -> dict[str, str]:
    """Resolve explicitly configured knowledge resources for this policy.

    Process variables take priority.  Legacy callers retain their existing
    index unless a policy profile explicitly supplies a different resource.
    """
    config_path = Path(os.environ.get(
        "MOA_KNOWLEDGE_CONFIG", str(PROJECT_ROOT / "data" / "knowledge_config.json")))
    profile = {}
    if config_path.is_file():
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        profile = payload.get("policies", {}).get(policy, {})
        if not isinstance(profile, dict):
            raise ValueError(f"Invalid knowledge profile for {policy}: {config_path}")

    def path_for(variable: str, field: str, default: str) -> str:
        explicit = os.environ.get(variable, "").strip()
        if explicit:
            return explicit
        value = str(profile.get(field) or "").strip()
        if not value:
            return default
        path = Path(value).expanduser()
        return str(path if path.is_absolute() else PROJECT_ROOT / path)

    return {
        "curated_chroma_path": path_for("MOA_CURATED_CHROMA_PATH", "curated_chroma_path", CURATED_CHROMA_PATH),
        "source_review_manifest": path_for("MOA_SOURCE_REVIEW_MANIFEST", "source_review_manifest", ""),
    }

def _knowledge_file_hash(path: str) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return "missing"

def knowledge_context(policy: str | None = None, *, analysis_context: str = "expert",
                      enabled_method_packages=None) -> dict:
    """Resolve one task's resources without mutating process environment."""
    from agent_c.compat.retrieval import normalize_knowledge_policy

    policy = normalize_knowledge_policy(
        policy or os.environ.get("MOA_KNOWLEDGE_POLICY") or "generic_only")
    if analysis_context == "benchmark_blind":
        policy = "generic_only"
    from agent_c.compat.method_packages import resolve_method_packages
    enabled = (os.environ.get("MOA_ENABLED_METHOD_PACKAGES", "")
               if enabled_method_packages is None else enabled_method_packages)
    packages = resolve_method_packages(
        os.environ.get("MOA_KNOWLEDGE_CONFIG", str(PROJECT_ROOT / "data" / "knowledge_config.json")),
        enabled, analysis_context=analysis_context, project_root=PROJECT_ROOT)
    resources = knowledge_paths(policy)
    manifest = Path(resources["curated_chroma_path"]) / "index_manifest.json"
    try:
        index_version = json.loads(manifest.read_text(encoding="utf-8")).get("index_version", "")
    except (OSError, ValueError, AttributeError):
        index_version = ""
    return {
        **resources, **packages, "analysis_context": analysis_context, "knowledge_policy": policy,
        "index_version": index_version,
        "index_fingerprint": _knowledge_file_hash(str(manifest)),
        "review_fingerprint": _knowledge_file_hash(resources["source_review_manifest"]),
    }

def read_run_knowledge_context(results_dir: str | Path | None = None) -> dict:
    """Respect explicit task policy; unrecorded legacy runs keep target behavior."""
    payload = None
    if results_dir is not None:
        try:
            payload = json.loads((Path(results_dir) / "knowledge_policy.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    if not isinstance(payload, dict) or payload.get("knowledge_policy") not in {"generic_only", "legacy"}:
        return {**knowledge_context(os.environ.get("MOA_KNOWLEDGE_POLICY") or "legacy", enabled_method_packages=[]),
                "context_status": "legacy_context_unverified"}
    # Preserve pinned historical resources after an explicit data relocation.
    registry_path = Path(os.environ.get(
        "MOA_KNOWLEDGE_CONFIG", str(PROJECT_ROOT / "data" / "knowledge_config.json")))
    relocations = (json.loads(registry_path.read_text(encoding="utf-8")).get("relocated_paths", {})
                   if registry_path.is_file() else {})
    records = [payload, *(payload.get("method_packages") or [])]
    for record in records:
        for field in ("curated_chroma_path", "source_review_manifest", "methods_path"):
            value = record.get(field)
            if not value:
                continue
            original = Path(value)
            if original.is_absolute():
                # /data2 remains a compatibility entry for this workspace.
                normalized = Path(str(original).replace("/data2/luxiang/", "/data3/luxiang/", 1))
                try:
                    relative = normalized.relative_to(PROJECT_ROOT.resolve())
                except ValueError:
                    continue
            else:
                relative = original
            for old, destination in sorted(relocations.items(), key=lambda item: len(item[0]), reverse=True):
                try:
                    suffix = relative.relative_to(old)
                except ValueError:
                    continue
                target = Path(destination)
                record[field] = str((target if target.is_absolute() else PROJECT_ROOT / target) / suffix)
                break
    context = knowledge_context(payload["knowledge_policy"],
                                analysis_context=payload.get("analysis_context") or "expert",
                                enabled_method_packages=[])
    # A's resource snapshot is authoritative for this task, including explicit
    # missing-manifest state. Never borrow another request's process settings.
    for field in ("curated_chroma_path", "source_review_manifest", "index_version",
                  "index_fingerprint", "review_fingerprint"):
        if field in payload:
            context[field] = payload[field]
    if context["analysis_context"] != "benchmark_blind":
        context["enabled_method_packages"] = payload.get("enabled_method_packages") or []
        context["method_packages"] = payload.get("method_packages") or []
        from agent_c.compat.method_packages import verify_method_packages
        verify_method_packages(context)
    context["context_status"] = "recorded"
    if payload.get("index_fingerprint") and payload["index_fingerprint"] != _knowledge_file_hash(
            str(Path(context["curated_chroma_path"]) / "index_manifest.json")):
        raise ValueError("recorded knowledge index changed")
    if payload.get("review_fingerprint") and payload["review_fingerprint"] != _knowledge_file_hash(
            context["source_review_manifest"]):
        raise ValueError("recorded knowledge source review changed")
    return context

def prepare_knowledge_index(source: str) -> str:
    """Give Chroma its required mutable runtime copy of a published index.

    Published knowledge is immutable. Chroma initializes storage even for read
    queries, so the interactive runtime uses a content-addressed copy; source
    paragraphs, hashes and the review manifest are not rewritten.
    """
    if not source or not str(source).strip():
        return source  # normal retrieval boundary reports a missing resource
    root = Path(source)
    if not root.is_dir():
        return source  # normal retrieval boundary reports a missing resource
    destination_root = (RUNTIME_PATHS.runtime / "knowledge_index").resolve()
    resolved_root = root.resolve()
    if resolved_root.is_relative_to(destination_root) or destination_root.is_relative_to(resolved_root):
        raise ValueError(
            f"knowledge index source {root} overlaps runtime copy root {destination_root}")
    files = sorted(path for path in root.rglob("*") if path.is_file())
    digest = hashlib.sha256()
    for path in files:
        digest.update(str(path.relative_to(root)).encode("utf-8"))
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    target = RUNTIME_PATHS.runtime / "knowledge_index" / digest.hexdigest()
    if not target.is_dir():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(root, target)
    return str(target)
