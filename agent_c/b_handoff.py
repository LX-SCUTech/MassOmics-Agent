"""Read only the selected B run's final receipts and published artifact manifest."""
import json
from pathlib import Path


def read_document(root, name):
    path = Path(root) / name
    if not path.is_file():
        raise ValueError(f"Missing B contract: {name}")
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError(f"Invalid B contract: {name}")
    return document


def successful_calls(plan):
    if not isinstance(plan.get("steps"), list):
        raise ValueError("Missing final steps")
    for step in plan["steps"]:
        execution = step["execution"]
        number = step["step_number"]
        calls = step.get("invocations") or {
            call["invocation_key"]: call for call in execution.get("invocations", [])
        }
        if calls or step.get("expected_invocations"):
            for key in step.get("expected_invocations") or calls:
                call = calls.get(key, {})
                if call.get("status") == "success":
                    if call.get("invocation_key", key) != key:
                        raise ValueError(f"Invocation mismatch: {key}")
                    yield number, key, call
        elif execution.get("status") == "success":
            yield number, f"step-{number}", execution


def bind_artifacts(root, plan, manifest):
    if not isinstance(manifest.get("artifacts"), list) or not isinstance(manifest.get("feature_views"), list):
        raise ValueError("B manifest requires artifacts and feature_views")

    def resolve(path):
        return (root / path).resolve()

    bindings = []
    owners = {}
    for number, key, call in successful_calls(plan):
        outputs = {resolve(p) for p in call.get("output_paths", [])}
        tool = call["tool_name"]
        paths = set()
        for artifact in manifest["artifacts"]:
            if artifact.get("tool_name") != tool:
                continue
            directory = resolve(artifact["output_dir"])
            if call.get("output_dir") and directory != resolve(call["output_dir"]):
                continue
            if call.get("contrast_id") and artifact.get("contrast_id") not in (None, "", call["contrast_id"]):
                continue
            for raw in artifact.get("files", []):
                path = resolve(raw)
                if path not in outputs and directory not in outputs:
                    continue
                if not path.is_relative_to(directory) or not path.is_file():
                    raise ValueError(f"Missing or misplaced published artifact: {key}/{path.name}")
                if owners.setdefault(path, key) != key:
                    raise ValueError(f"Ambiguous artifact ownership: {path.name}")
                paths.add(path)
        if not paths:
            raise ValueError(f"No published outputs match successful call {key}")
        bindings.append((number, key, call, sorted(paths)))
    return bindings


def handoff_summary(results_dir):
    root = Path(results_dir)
    plan = read_document(root, "plan_final.json")
    manifest = read_document(root, "artifact_manifest.json")
    calls = bind_artifacts(root, plan, manifest)
    return {"tool_result_dirs": sorted({str(path.parent) for *_, files in calls for path in files}),
            "invocations": [key for _, key, _, _ in calls]}
