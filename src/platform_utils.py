"""跨平台辅助：MCP 子进程、路径规范化、Agent 运行时检测。"""
from __future__ import annotations

import os
import shutil
import sys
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
    "MZMINE_PATH", "MZMINE_USER_FILE", "MSDIAL_CONSOLE",
    "CSUMS2_HOME", "CSUMS2_REPO", "ABC_MAX_ID_SPECTRA", "DEEPMASS_IMAGE",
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


def resolve_rscript() -> str | None:
    """返回 Rscript 可执行文件路径，找不到时返回 None。

    顺序：conda env、PATH、/usr/local/bin、/usr/bin。
    """
    if (conda_prefix := os.getenv("CONDA_PREFIX")):
        conda_r = Path(conda_prefix) / "bin" / "Rscript"
        if conda_r.is_file():
            return str(conda_r)

    if found := shutil.which("Rscript"):
        return found

    for fallback in ["/usr/local/bin/Rscript", "/usr/bin/Rscript"]:
        if Path(fallback).is_file():
            return fallback

    return None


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
    """返回 ThermoRawFileParser 可执行文件路径，找不到时返回 None。

    与测试目录相同：先看 PATH 和 MOA_THERMO_RAW_FILE_PARSER_PATH，
    再看当前解释器所在 bin 与 CONDA_PREFIX。Linux 上的文件名不带 .exe。
    """
    names = ("ThermoRawFileParser", "ThermoRawFileParser.exe")
    override = os.environ.get("MOA_THERMO_RAW_FILE_PARSER_PATH") or ""
    if override and Path(override).is_file():
        return override
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    directories = [Path(sys.executable).resolve().parent]
    prefix = os.environ.get("CONDA_PREFIX") or ""
    if prefix:
        directories.append(Path(prefix) / "bin")
        directories.append(Path(prefix) / "Scripts")
    if is_windows():
        directories.append(PROJECT_ROOT / "bin")
    seen: set[str] = set()
    for directory in directories:
        key = str(directory)
        if key in seen:
            continue
        seen.add(key)
        for name in names:
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return None


def preferred_raw_converter() -> dict[str, str | None]:
    """按平台选择 .raw → mzML 的推荐工具名。

    Windows 用 Docker msconvert。Linux 已安装 ThermoRawFileParser 时优先用它。
    """
    if is_windows():
        return {
            "tool": "convert_raw_to_mzml_msconvert",
            "reason": "Windows 推荐使用 Docker msconvert（需 Docker Desktop 运行中）",
            "fallback": None,
        }
    if resolve_thermo_rawfile_parser():
        fallback = "convert_raw_to_mzml_msconvert" if docker_daemon_accessible() or resolve_docker() else None
        return {
            "tool": "convert_raw_to_mzml_ThermoRawFileParser",
            "reason": "Linux 已检测到 ThermoRawFileParser",
            "fallback": fallback,
        }
    if resolve_msconvert():
        return {
            "tool": "convert_raw_to_mzml_msconvert",
            "reason": "已检测到原生 msconvert；厂商格式支持以实际转换验证为准",
            "fallback": None,
        }
    if docker_daemon_accessible():
        return {
            "tool": "convert_raw_to_mzml_msconvert",
            "reason": "未检测到 ThermoRawFileParser，使用 Docker msconvert",
            "fallback": None,
        }
    return {
        "tool": "convert_raw_to_mzml_msconvert",
        "reason": "未检测到 ThermoRawFileParser；Docker 未安装或 daemon 不可访问",
        "fallback": None,
    }


def check_agent_runtime() -> dict[str, Any]:
    """检查 Agent 运行环境：R、Docker、ThermoRawFileParser 等。

    返回字典包含：
    - platform: 平台标识
    - r_available: R 是否可用
    - docker_available: Docker 是否可用
    - thermo_rawfile_parser: ThermoRawFileParser 路径（若有）
    - preferred_raw_converter: 首选 .raw 转换工具
    - agent_ready: 是否具备基本运行条件
    - issues: 问题列表
    - hints: 提示信息
    """
    issues = []
    hints = []

    r_ok = resolve_rscript() is not None
    if not r_ok:
        issues.append("未检测到 Rscript；统计分析 / CAMERA / mixOmics 等需要 R")
        hints.append("安装 R >= 4.0 并确保 Rscript 在 PATH 中")

    docker_path = resolve_docker()
    docker_ok = docker_path is not None
    if not docker_ok:
        hints.append("未检测到 docker 命令；Windows 下 .raw 转换需 Docker Desktop")

    parser = resolve_thermo_rawfile_parser()
    converter = str(preferred_raw_converter()["tool"])

    if is_windows() and not docker_ok:
        issues.append("Windows 下 convert_raw_to_mzml_msconvert 需要 Docker Desktop")

    agent_ready = r_ok and (docker_ok or is_linux() or parser is not None)

    return {
        "platform": platform_label(),
        "sys_platform": sys.platform,
        "python": normalize_display_path(sys.executable),
        "project_root": normalize_display_path(PROJECT_ROOT),
        "r_available": r_ok,
        "docker_available": docker_ok,
        "thermo_rawfile_parser": parser,
        "preferred_raw_converter": converter,
        "agent_ready": agent_ready,
        "issues": issues,
        "hints": hints,
    }
