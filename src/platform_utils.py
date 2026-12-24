"""跨平台辅助：MCP 子进程、路径规范化、Agent 运行时检测。"""
from __future__ import annotations

import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# Only values needed to locate the selected runtime and configured local tools
# cross the MCP process boundary. In particular, model credentials stay in the
# planning process and arbitrary caller variables are not inherited.
TOOL_ENV_ALLOWLIST = (
    "PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP",
    "SYSTEMROOT", "WINDIR", "PATHEXT", "CONDA_PREFIX", "PYTHONPATH",
    "R_HOME", "R_B_SCRIPT", "R_LIBS_USER", "MOA_R_LIBS", "MOA_RLIB_B",
    "MOA_RUNTIME_ROOT", "MOA_INPUTSPACE", "MOA_OUTPUTSPACE", "MOA_WORKSPACE",
    "MOA_RESOURCE_ROOT", "MOA_RAW_INPUT_DIR", "MOA_MSCONVERT_PATH",
    "MOA_THERMO_RAW_FILE_PARSER_PATH", "MOA_SIRIUS_WORKSPACE",
    "MOA_CFMID_BACKEND", "MOA_CFMID_BIN", "MOA_CFMID_MODEL_DIR",
    "DEEPMASS_MODEL_DIR", "DEEPMASS_DATA_DIR", "SIRIUS_BIN", "SIRIUS_EXE",
    "MZMINE_PATH", "MZMINE_USER_FILE",
    "CSUMS2_HOME", "CSUMS2_REPO", "DEEPMASS_IMAGE",
    "MOA_BLINK_POS_MODEL", "MOA_BLINK_NEG_MODEL",
    "JAVA_HOME", "LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH", "R_LIBS",
    "MPLCONFIGDIR", "MPLBACKEND", "PYTHONDONTWRITEBYTECODE",
    "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy",
)


def is_windows() -> bool:
    return sys.platform == "win32"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


def platform_label() -> str:
    if is_windows():
        return "Windows"
    if is_linux():
        return "Linux"
    return sys.platform


def normalize_display_path(path: str | Path) -> str:
    """统一为正斜杠绝对路径，便于 LLM / 前端展示。"""
    return str(Path(path).resolve()).replace("\\", "/")


def mcp_server_env() -> dict[str, str]:
    """Build the explicitly scoped environment for an MCP tool process."""
    env = {
        key: os.environ[key]
        for key in TOOL_ENV_ALLOWLIST
        if key in os.environ
    }
    env.update({
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    })
    runtime_bin = str(Path(sys.prefix) / ("Scripts" if is_windows() else "bin"))
    search_path = [runtime_bin, *env.get("PATH", os.defpath).split(os.pathsep)]
    env["PATH"] = os.pathsep.join(dict.fromkeys(p for p in search_path if p))
    old = env.get("PYTHONPATH", "")
    parts = [str(PROJECT_ROOT)]
    if old:
        parts.append(old)
    env["PYTHONPATH"] = os.pathsep.join(parts)
    return env


def mcp_stdio_parameters(agent_label: str = "", debug: bool = False) -> dict[str, Any]:
    """返回 stdio_client() 所需的 (command, args, env) 参数。

    agent_label 仅用于日志，传给 --label；若为空则不传。
    debug=True 时会加 --verbose，本地运行时开启便于定位问题。
    """
    cmd = sys.executable
    bootstrap = PROJECT_ROOT / "src" / "mcp_stdio_bootstrap.py"
    args = [str(bootstrap)]
    if agent_label:
        args.extend(["--label", agent_label])
    if debug:
        args.append("--verbose")

    return {
        "command": cmd,
        "args": args,
        "env": mcp_server_env(),
    }


def _find_rscript():
    """Find the Rscript binary on the system.

    Searches the configured/current Python environment and system PATH.
    Raises FileNotFoundError if no Rscript is found.
    """
    configured = os.environ.get("R_B_SCRIPT", "").strip()
    if configured:
        configured = os.path.expanduser(configured)
        if os.path.isfile(configured) and os.access(configured, os.X_OK):
            return configured
        raise FileNotFoundError(f"R_B_SCRIPT is not an executable file: {configured}")

    executable_prefix = Path(sys.executable).resolve().parent.parent
    for prefix in dict.fromkeys((sys.prefix, str(executable_prefix), os.environ.get("CONDA_PREFIX"))):
        if not prefix:
            continue
        binary = Path(prefix) / "bin" / "Rscript"
        if binary.is_file() and os.access(binary, os.X_OK):
            return str(binary)

    found = shutil.which("Rscript")
    if found:
        return found

    raise FileNotFoundError(
        "Rscript not found. Please install R and required packages: "
        "conda install -c conda-forge r-base r-clusterprofiler r-dose r-pathview r-ggplot2"
    )


def resolve_rscript() -> str | None:
    """Use the tool launcher search order without importing plotting libraries."""
    try:
        return _find_rscript()
    except FileNotFoundError:
        return None


def get_runtime_summary() -> dict[str, Any]:
    """Web process facts and program locations, without execution probes.

    ``detected`` proves location only, never R package loading, Docker daemon
    access, or analysis readiness.
    """
    def locate(resolver):
        try:
            executable = resolver()
        except OSError:
            return {"status": "unknown", "executable": None}
        return {"status": "detected" if executable else "not_detected", "executable": executable}

    return {
        "scope": "web_server",
        "platform": platform_label(),
        "python": {
            "version": ".".join(map(str, sys.version_info[:3])),
            "executable": normalize_display_path(sys.executable),
        },
        "rscript": locate(resolve_rscript),
        "docker_cli": locate(resolve_docker),
        "observed_at": datetime.now(timezone.utc).isoformat(),
    }


def resolve_docker() -> str | None:
    """返回 docker 可执行文件路径，找不到时返回 None。"""
    return shutil.which("docker")


def resolve_msconvert() -> str | None:
    """Find native msconvert in the configured path or selected Python environment."""
    configured = os.environ.get("MOA_MSCONVERT_PATH", "").strip()
    candidates = [Path(configured)] if configured else []
    candidates.append(Path(sys.executable).resolve().parent / "msconvert")
    if prefix := os.environ.get("CONDA_PREFIX", "").strip():
        candidates.append(Path(prefix) / "bin" / "msconvert")
    for candidate in candidates:
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return shutil.which("msconvert")


def docker_daemon_accessible() -> bool:
    """docker 命令存在且 daemon 可连接。未安装或未启动时返回 False。"""
    docker = resolve_docker()
    if not docker:
        return False
    import subprocess

    try:
        proc = subprocess.run([docker, "info"], capture_output=True, timeout=8)
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def resolve_thermo_rawfile_parser() -> str | None:
    """Return a directly runnable launcher. An explicit override is authoritative."""
    override = os.environ.get("MOA_THERMO_RAW_FILE_PARSER_PATH", "").strip()
    if override:
        path = str(Path(override).expanduser().absolute())
        return path if is_thermo_rawfile_parser_runnable(path) else None
    names = ("ThermoRawFileParser", "ThermoRawFileParser.exe")
    for name in names:
        found = shutil.which(name)
        if found and is_thermo_rawfile_parser_runnable(found):
            return found
    directories = [Path(sys.executable).resolve().parent]
    prefix = os.environ.get("CONDA_PREFIX")
    if prefix:
        directories.extend([Path(prefix) / "bin", Path(prefix) / "Scripts"])
    if is_windows():
        directories.append(PROJECT_ROOT / "bin")
    for directory in dict.fromkeys(directories):
        for name in names:
            candidate = str(directory / name)
            if is_thermo_rawfile_parser_runnable(candidate):
                return candidate
    return None


def is_thermo_rawfile_parser_runnable(parser: str | None = None) -> bool:
    """Check launch requirements only. RAW readability is determined during conversion."""
    if parser is None:
        return resolve_thermo_rawfile_parser() is not None
    path = Path(parser)
    if not parser or not path.is_file():
        return False
    if is_windows():
        return path.suffix.lower() in {".exe", ".com", ".cmd", ".bat"}
    return path.suffix.lower() != ".exe" and os.access(path, os.X_OK)


def _converter_observations():
    from plan.runtime_capabilities import inspect_runtime_candidates

    return inspect_runtime_candidates(["ThermoRawFileParser", "msconvert"])


def preferred_raw_converter(observations=None) -> dict[str, str | None]:
    """Prefer observed launchers. A recommendation never changes the approved plan."""
    rows = _converter_observations() if observations is None else observations
    choices = [row for status in ("available", "unknown") for row in rows if row["status"] == status]
    if not choices:
        return {"tool": None, "reason": "未检测到可用或待核验的 RAW 转换工具", "fallback": None}
    selected = choices[0]
    name = selected["tool"]
    reason = "启动条件待核验" if selected["status"] == "unknown" else "已检测到启动条件，仍需实际验证输入格式"
    return {
        "tool": f"convert_raw_to_mzml_{name}",
        "reason": f"{name} {reason}",
        "fallback": f"convert_raw_to_mzml_{choices[1]['tool']}" if len(choices) > 1 else None,
    }


def check_agent_runtime() -> dict[str, Any]:
    """Report independent observations. Each step determines the runtime it needs."""
    issues = []
    hints = []
    r_ok = resolve_rscript() is not None
    if not r_ok:
        issues.append("未检测到 Rscript，仅影响需要 R 的工具")
        hints.append("请核对当前环境的 Rscript 或 R_B_SCRIPT 配置")
    raw_converters = _converter_observations()
    preferred = preferred_raw_converter(raw_converters)
    if preferred["tool"] is None:
        issues.append("没有可用或待核验的 RAW 转换工具，仅影响需要转换的输入")
    thermo = next(row for row in raw_converters if row["tool"] == "ThermoRawFileParser")
    return {
        "platform": platform_label(),
        "sys_platform": sys.platform,
        "python": normalize_display_path(sys.executable),
        "project_root": normalize_display_path(PROJECT_ROOT),
        "r_available": r_ok,
        "docker_available": resolve_docker() is not None,
        "preferred_raw_converter": preferred,
        "thermo_rawfile_parser": thermo["executable"],
        "thermo_rawfile_parser_runnable": thermo["status"] == "available",
        "raw_converters": raw_converters,
        "raw_conversion_available": any(row["status"] == "available" for row in raw_converters),
        "issues": issues,
        "hints": hints,
    }
