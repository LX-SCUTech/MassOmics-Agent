"""Shared runtime locations. Reading project settings is explicit and never creates directories."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def read_project_env(project_root: Path) -> dict[str, str]:
    """Read project defaults without changing the process environment."""
    path = project_root / ".env"
    if not path.is_file():
        return {}
    from dotenv import dotenv_values

    return {key: value for key, value in dotenv_values(path).items() if value is not None}


def load_project_environment(project_root: Path) -> None:
    """网页及会话命令行加载项目默认值，避免将旧服务密钥补给新地址。"""
    settings = read_project_env(project_root)
    for prefix in ("LLM", "MOA_PLANNING", "DEEPSEEK"):
        name = f"{prefix}_BASE_URL"
        address = os.getenv(name, "").strip().rstrip("/")
        if address and address != settings.get(name, "").strip().rstrip("/"):
            settings.pop(f"{prefix}_API_KEY", None)
    for name, value in settings.items():
        os.environ.setdefault(name, value)


@dataclass(frozen=True)
class RuntimePaths:
    project: Path
    runtime: Path
    inputspace: Path
    outputspace: Path
    workspace: Path


def resolve_runtime_paths(
    project_root: str | Path | None = None, *, environ: Mapping[str, str] | None = None,
) -> RuntimePaths:
    environment = os.environ if environ is None else environ
    project = Path(project_root or PROJECT_ROOT).expanduser().resolve()

    def configured(name: str, default: Path) -> Path:
        value = environment.get(name, "").strip()
        path = Path(value).expanduser() if value else default
        return (project / path).resolve() if not path.is_absolute() else path.resolve()

    runtime = configured("MOA_RUNTIME_ROOT", project / "runtime")
    data_root = runtime if environment.get("MOA_RUNTIME_ROOT", "").strip() else project
    inputspace = configured("MOA_INPUTSPACE", data_root / "inputspace")
    outputspace = configured("MOA_OUTPUTSPACE", data_root / "outputspace")
    workspace = configured("MOA_WORKSPACE", data_root / "workspace")
    return RuntimePaths(project, runtime, inputspace, outputspace, workspace)
