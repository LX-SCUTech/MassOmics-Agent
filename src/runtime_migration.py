"""Explicit, non-destructive copying of runtime data to a separate root."""

from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
from pathlib import Path

from src.runtime_paths import RuntimePaths, resolve_runtime_paths


def plan_runtime_copy(source: RuntimePaths, destination: str | Path) -> list[dict[str, str]]:
    target = resolve_runtime_paths(source.project, environ={"MOA_RUNTIME_ROOT": str(destination)})
    actions = []
    for name in ("inputspace", "outputspace", "workspace", "database"):
        origin = getattr(source, name)
        output = getattr(target, name)
        if not origin.exists():
            continue
        if output == origin or output.is_relative_to(origin) or origin.is_relative_to(output):
            raise ValueError(f"Runtime source and destination overlap: {name}")
        if output.exists():
            raise FileExistsError(f"Refusing to overwrite destination: {output}")
        actions.append({"kind": name, "source": str(origin), "destination": str(output)})
    destinations = [Path(action["destination"]) for action in actions]
    for output in destinations:
        if any(output == Path(action["source"]) or output.is_relative_to(Path(action["source"])) for action in actions):
            raise ValueError("Destination overlaps another runtime source")
    return actions


def copy_runtime(source: RuntimePaths, destination: str | Path) -> list[dict[str, str]]:
    actions = plan_runtime_copy(source, destination)
    for action in actions:
        origin = Path(action["source"])
        if origin.is_symlink() or (origin.is_dir() and any(path.is_symlink() for path in origin.rglob("*"))):
            raise ValueError(f"Resolve symlinks before runtime copying: {origin}")
    for action in actions:
        origin = Path(action["source"])
        output = Path(action["destination"])
        output.parent.mkdir(parents=True, exist_ok=True)
        if action["kind"] == "database":
            with output.open("xb"):
                pass
            with sqlite3.connect(origin.as_uri() + "?mode=ro", uri=True) as old:
                with sqlite3.connect(output) as new:
                    old.backup(new)
        else:
            shutil.copytree(origin, output)
    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="Copy after stopping writers; source files are kept")
    arguments = parser.parse_args(argv)
    source = resolve_runtime_paths(arguments.project_root)
    operation = copy_runtime if arguments.apply else plan_runtime_copy
    try:
        actions = operation(source, arguments.destination)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps({"applied": arguments.apply, "actions": actions}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
