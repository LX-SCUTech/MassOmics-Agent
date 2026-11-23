"""跨平台辅助：MCP 子进程、路径规范化、Agent 运行时检测。"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from agent_c.compat.runtime_capabilities import scoped_runtime
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]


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
    """MCP stdio 子进程环境：UTF-8 + 项目根加入 PYTHONPATH。"""
    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }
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
    from src.tools._shared import _find_rscript
    try:
        return _find_rscript()
    except FileNotFoundError:
        return None


def resolve_docker() -> str | None:
    """返回 docker 可执行文件路径，找不到时返回 None。"""
    return shutil.which("docker")


def get_runtime_summary() -> dict[str, Any]:
    """Web process facts and program locations, without execution probes.

    ``detected`` proves location only, never R package loading, Docker daemon
    access, or analysis readiness. Keep the shared legacy runtime API intact.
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


def docker_daemon_accessible() -> bool:
    """Check daemon access, separately from whether the Docker CLI exists."""
    executable = resolve_docker()
    if not executable:
        return False
    try:
        result = subprocess.run(
            [executable, "info", "--format", "{{.ServerVersion}}"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


THERMO_RAW_FILE_PARSER_ENV = "MOA_THERMO_RAW_FILE_PARSER_PATH"


def _thermo_parser_names() -> tuple[str, str]:
    if is_windows():
        return ("ThermoRawFileParser.exe", "ThermoRawFileParser")
    return ("ThermoRawFileParser", "ThermoRawFileParser.exe")


def _is_runnable_parser_file(path: str | Path) -> bool:
    candidate = Path(path)
    if not candidate.is_file():
        return False
    if is_windows():
        return True
    if candidate.suffix.lower() == ".exe":
        return False
    return os.access(candidate, os.X_OK)


def resolve_thermo_rawfile_parser() -> str | None:
    """返回 ThermoRawFileParser 候选路径，找不到时返回 None。

    优先使用显式环境变量 ``MOA_THERMO_RAW_FILE_PARSER_PATH``，其次识别
    PATH 与项目 ``bin/`` 下的无扩展名文件和 ``.exe``。是否真能被转换工具
    调用由 :func:`is_thermo_rawfile_parser_runnable` 判断。
    """
    configured = os.environ.get(THERMO_RAW_FILE_PARSER_ENV)
    if configured:
        return configured

    for name in _thermo_parser_names():
        if parser := shutil.which(name):
            return parser

    for name in _thermo_parser_names():
        candidate = PROJECT_ROOT / "bin" / name
        if candidate.is_file():
            return str(candidate)

    return None


def is_thermo_rawfile_parser_runnable(parser: str | None = None) -> bool:
    """判断 ThermoRawFileParser 是否能被实际转换流程直接调用。

    转换流程只使用 ``MOA_THERMO_RAW_FILE_PARSER_PATH`` 或 PATH 中的无扩展名
    ``ThermoRawFileParser``，并直接执行该文件，不通过 mono。因此 Linux 上的
    ``.exe``、不可执行的候选或未在 PATH 中的 ``bin/`` 候选都不可运行。
    """
    if parser is None:
        parser = resolve_thermo_rawfile_parser()
    if not parser:
        return False

    configured = os.environ.get(THERMO_RAW_FILE_PARSER_ENV)
    if configured:
        return (
            Path(parser) == Path(configured)
            and _is_runnable_parser_file(configured)
        )

    return _is_runnable_parser_file(parser)


def _thermo_parser_unavailable_reason(parser: str) -> str:
    configured = os.environ.get(THERMO_RAW_FILE_PARSER_ENV)
    if configured and Path(parser) == Path(configured):
        return (
            f"{THERMO_RAW_FILE_PARSER_ENV} 指向的 ThermoRawFileParser（{parser}）"
            "不存在、不可执行，或是当前平台不能直接执行的 .exe"
        )
    if not is_windows() and Path(parser).suffix.lower() == ".exe":
        return (
            f"检测到 ThermoRawFileParser.exe（{parser}），但转换流程直接执行"
            "无扩展名 ThermoRawFileParser 且不调用 mono，该 .exe 不可用"
        )
    return (
        f"检测到 ThermoRawFileParser 候选（{parser}），但转换流程仅从 "
        f"{THERMO_RAW_FILE_PARSER_ENV} 或 PATH 中的无扩展名 ThermoRawFileParser "
        "查找，当前候选不可达或不可执行"
    )


@scoped_runtime
def check_agent_runtime() -> dict[str, Any]:
    """检查 Agent 运行环境：R、Docker、ThermoRawFileParser 等。

    返回字典包含：
    - platform: 平台标识
    - r_available: R 是否可用
    - docker_available: Docker 命令是否存在
    - thermo_rawfile_parser: ThermoRawFileParser 候选路径（若有）
    - thermo_rawfile_parser_runnable: ThermoRawFileParser 是否可被实际流程调用
    - raw_converters: 统一检测得到的转换工具事实
    - raw_conversion_available: 是否至少存在一条可用或待核验的转换候选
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

    from agent_c.compat.runtime_capabilities import inspect_candidates
    docker_path = resolve_docker()
    raw_converters = inspect_candidates(["ThermoRawFileParser", "ProteoWizard", "msconvert"])
    raw_conversion_available = any(row["status"] != "unavailable" for row in raw_converters)
    if not raw_conversion_available:
        issues.append("没有已验证可用或待核验的 .raw 转换候选")

    agent_ready = r_ok and raw_conversion_available

    return {
        "platform": platform_label(),
        "sys_platform": sys.platform,
        "python": normalize_display_path(sys.executable),
        "project_root": normalize_display_path(PROJECT_ROOT),
        "r_available": r_ok,
        "docker_available": docker_path is not None,
        "thermo_rawfile_parser": resolve_thermo_rawfile_parser(),
        "thermo_rawfile_parser_runnable": any(row["tool"] == "ThermoRawFileParser" and row["status"] == "available" for row in raw_converters),
        "raw_converters": raw_converters,
        "raw_conversion_available": raw_conversion_available,
        "agent_ready": agent_ready,
        "issues": issues,
        "hints": hints,
    }
