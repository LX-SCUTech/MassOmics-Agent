"""Shared runtime locations without configuration loading or filesystem writes."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimePaths:
    project: Path
    runtime: Path
    inputspace: Path
    outputspace: Path
    workspace: Path
    plans: Path
    database: Path
    legacy_database: bool


def resolve_runtime_paths(
    project_root: str | Path | None = None, *, environ: Mapping[str, str] | None = None,
) -> RuntimePaths:
    environment = os.environ if environ is None else environ
    project = Path(project_root or Path(__file__).resolve().parents[1]).expanduser().resolve()

    def configured(name: str, default: Path) -> Path:
        value = environment.get(name, "").strip()
        path = Path(value).expanduser() if value else default
        return (project / path).resolve() if not path.is_absolute() else path.resolve()

    runtime = configured("MOA_RUNTIME_ROOT", project / "runtime")
    data_root = runtime if environment.get("MOA_RUNTIME_ROOT", "").strip() else project
    inputspace = configured("MOA_INPUTSPACE", data_root / "inputspace")
    outputspace = configured("MOA_OUTPUTSPACE", data_root / "outputspace")
    workspace = configured("MOA_WORKSPACE", data_root / "workspace")
    plans = configured("MOA_PLANS_DIR", outputspace)
    legacy = project / "web_frontend/data/sessions.sqlite3"
    use_legacy = not any(environment.get(key, "").strip() for key in ("MOA_RUNTIME_ROOT", "MOA_WEB_DB_PATH"))
    use_legacy = use_legacy and legacy.is_file()
    database = configured("MOA_WEB_DB_PATH", legacy if use_legacy else runtime / "web/sessions.sqlite3")
    return RuntimePaths(project, runtime, inputspace, outputspace, workspace, plans, database, use_legacy)
