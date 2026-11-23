"""Bounded read-only dependency observations in the discovered MCP environment.

The worker runs as a separate process so imports, R probes and their descendants
can be stopped together. Browser input selects an opaque discovery token only.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import signal
import sys
import time
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_SNAPSHOTS: OrderedDict[str, dict[str, Any]] = OrderedDict()
_SNAPSHOT_TTL = 120
_PROBE_SECONDS = 55
_PROBE_SLOTS = asyncio.Semaphore(2)
_RUNTIME_PARAMETERS = {"execution_mode", "openms_path", "mzmine_path", "mzmine_user", "engine"}
_SKELETONS = {
    "data_preprocessing_xcms": ("xcms", "MSnbase", "foreach", "doParallel", "BiocParallel"),
    "data_preprocessing_mzmine": ("MZmine distribution", "Batch API", "headless licence"),
    "data_transformation_proteowizard_batch": ("msconvert", "RAW reader or vendor libraries", "selected output writer"),
    "convert_raw_to_mzml_msconvert": ("msconvert", "RAW reader or vendor libraries", "selected output writer"),
    "data_transformation_proteowizard": ("msconvert", "RAW reader or vendor libraries", "selected output writer"),
    "data_preprocessing_openms": ("OpenMS full binary set", "supported input/output plugins"),
    "isotope_analysis_openms": ("OpenMS isotope tools", "OpenMS input/output plugins"),
    "peak_picking_openms": ("OpenMS peak-picking binary", "OpenMS input/output plugins"),
    "feature_detection_openms": ("OpenMS feature finder", "OpenMS input/output plugins"),
    "peak_group_alignment_openms": ("OpenMS alignment binary set", "OpenMS input/output plugins"),
    "convert_raw_to_mzml_OpenMS_FileConverter": ("OpenMS FileConverter", "OpenMS format plugins"),
    "statistical_analysis_simca": ("ropls", "R package dependencies", "input contract"),
    "statistical_analysis_mixomics": ("mixOmics", "R package dependencies", "input contract"),
    "statistical_analysis_metax": ("metaX backend", "R and Python dependencies", "input contract"),
    "data_preprocessing_xcms": ("xcms", "MSnbase", "foreach", "doParallel", "BiocParallel"),
}


class StaleInventory(Exception):
    """The client must discover again before asking about dependencies."""


def _root(params: Any) -> Path:
    return Path(params.cwd or Path(__file__).resolve().parents[2]).resolve()


def _identity(params: Any) -> str:
    root = _root(params)
    sources = {}
    for relative in ("src/tool_catalog.json", "src/mcp_server/server.py", "src/runtime_capabilities.py"):
        path = root / relative
        sources[relative] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
    value = [params.command, params.args, str(root), dict(os.environ if params.env is None else params.env), sources]
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def remember_inventory(params: Any, server: dict[str, Any]) -> str:
    """Keep a bounded, short-lived discovery snapshot; never expose its env."""
    now = time.monotonic()
    for token in list(_SNAPSHOTS):
        if now - _SNAPSHOTS[token]["created"] > _SNAPSHOT_TTL:
            _SNAPSHOTS.pop(token)
    while len(_SNAPSHOTS) >= 16:
        _SNAPSHOTS.popitem(last=False)
    token = uuid.uuid4().hex
    _SNAPSHOTS[token] = {
        "created": now, "params": params, "identity": _identity(params), "server_id": server["id"],
        "tools": [{"name": t["name"], "allowed": t["agent_b_allowed"], "parameters": {
            k: v["default"] for k, v in t.get("input_schema", {}).get("properties", {}).items()
            if k in _RUNTIME_PARAMETERS and "default" in v
        }} for t in server["tools"]],
        "lock": asyncio.Lock(),
    }
    return token


def effective_status(allowed: bool | None, dependency: str) -> str:
    if allowed is False or dependency == "unavailable":
        return "unavailable"
    return "available" if allowed is True and dependency == "available" else "unknown"


async def _stop_process(process: Any) -> None:
    if process.returncode is not None:
        return
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
    else:
        process.terminate()
    try:
        await asyncio.wait_for(process.wait(), 1)
    except asyncio.TimeoutError:
        pass
    # A terminated Python worker may still have an R/help child in its group.
    if os.name == "posix":
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    elif process.returncode is None:
        process.kill()
    await process.wait()


async def _probe_dependencies(params: Any, tools: list[dict[str, Any]]) -> dict[str, Any]:
    observations: dict[str, Any] = {}
    if not tools:
        return observations
    try:
        await asyncio.wait_for(_PROBE_SLOTS.acquire(), 5)
    except asyncio.TimeoutError:
        return observations
    try:
        process = await asyncio.create_subprocess_exec(
            params.command, str(Path(__file__).resolve()), str(_root(params)),
            cwd=str(_root(params)), env=params.env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL, start_new_session=os.name == "posix",
        )
        names = {t["name"] for t in tools}

        async def read() -> None:
            process.stdin.write(json.dumps(tools).encode())
            await process.stdin.drain()
            process.stdin.close()
            while line := await process.stdout.readline():
                try:
                    row = json.loads(line)
                    if row.get("name") in names and row.get("status") in {"available", "unavailable", "unknown"}:
                        observations[row["name"]] = row
                except (ValueError, AttributeError):
                    continue
            await process.wait()

        try:
            await asyncio.wait_for(read(), _PROBE_SECONDS)
        except asyncio.TimeoutError:
            # Preserve completed checks; unfinished tools remain unknown.
            pass
        finally:
            await _stop_process(process)
    finally:
        _PROBE_SLOTS.release()
    return observations


async def get_mcp_capabilities(snapshot_id: str) -> dict[str, Any]:
    from web_frontend.backend.mcp_inventory import _server_parameters

    snapshot = _SNAPSHOTS.get(snapshot_id)
    if snapshot is None or time.monotonic() - snapshot["created"] > _SNAPSHOT_TTL:
        raise StaleInventory("工具清单已过期，请刷新后重新检查依赖")
    params, _, _ = _server_parameters()
    if _identity(params) != snapshot["identity"]:
        raise StaleInventory("工具执行环境已变化，请刷新工具清单")
    async with snapshot["lock"]:
        if "observations" not in snapshot:
            try:
                snapshot["observations"] = await _probe_dependencies(
                    params, [t for t in snapshot["tools"] if t["allowed"] is not False],
                )
            except (OSError, ValueError):
                snapshot["observations"] = {}
        if _identity(_server_parameters()[0]) != snapshot["identity"]:
            raise StaleInventory("依赖探测期间执行环境已变化，请刷新工具清单")
        rows = []
        for tool in snapshot["tools"]:
            observation = snapshot["observations"].get(tool["name"], {})
            dependency = observation.get("status", "unknown")
            reasons = list(observation.get("reasons") or ["依赖未完成检查、超时或当前环境没有完整探测器"])
            if tool["allowed"] is False:
                reasons.insert(0, "该工具不在 Agent B 授权范围内；未执行依赖探测")
            elif tool["allowed"] is None:
                reasons.insert(0, "Agent B 授权范围未知")
            rows.append({
                "name": tool["name"], "status": effective_status(tool["allowed"], dependency),
                "dependency_status": dependency, "reasons": reasons,
                "observed_at": observation.get("observed_at", datetime.now(timezone.utc).isoformat()),
                "check_scope": observation.get("check_scope", "仅检查运行依赖；未执行输入相关分析"),
            })
        return {"snapshot_id": snapshot_id, "servers": [{"id": snapshot["server_id"], "tools": rows}]}


def _worker() -> None:
    """Emit completed dependency observations, never scientific tool results."""
    import contextlib
    import importlib
    from concurrent.futures import ThreadPoolExecutor, as_completed

    root = Path(sys.argv[1]).resolve()
    sys.path.insert(0, str(root))
    output = sys.stdout
    tools = json.load(sys.stdin)
    with contextlib.redirect_stdout(sys.stderr):
        from agent_c.compat.runtime_capabilities import inspect_candidates

        def probe(tool: dict[str, Any]) -> dict[str, Any]:
            name = tool["name"]
            try:
                row = inspect_candidates([name], parameters=tool["parameters"])[0]
                # Shared probes sometimes observe presence only. Prove package
                # loading for the reviewed local routes before declaring ready.
                if row["status"] == "available":
                    python_modules = ("numpy", "pandas")
                    if row["backend"] == "Python/MCP":
                        python_modules += ("scipy", "sklearn")
                        if name == "molecular_networking_fbmn":
                            python_modules += ("networkx", "matplotlib")
                    for module in python_modules:
                        try:
                            importlib.import_module(module)
                        except ImportError:
                            row["status"] = "unavailable"
                            row["reasons"] += [f"Python 依赖无法加载：{module}"]
                    if row["status"] == "available" and (
                        name.startswith("data_preprocessing_xcms") or name.startswith("peak_alignment_xcms")
                    ):
                        packages = ["R/xcms", "R/MSnbase", "R/BiocParallel"]
                        if name == "data_preprocessing_xcms":
                            packages += ["R/foreach", "R/doParallel"]
                        extra = inspect_candidates(packages)
                        states = {r["status"] for r in extra}
                        row["status"] = (
                            "unavailable" if "unavailable" in states
                            else "unknown" if "unknown" in states else "available"
                        )
                        row["reasons"] += [reason for r in extra for reason in r["reasons"]]
                    elif row["status"] == "available" and row["backend"].startswith("R/"):
                        row["status"] = "unknown"
                        row["reasons"] += ["主 R 包已加载；完整工具的其他依赖尚未全部验证"]
                    if row["status"] == "available" and row["backend"] == "ThermoRawFileParser launcher":
                        row["status"] = "unknown"
                        row["reasons"] += ["启动器存在，但 .NET / 实际启动尚未验证"]
                    if row["status"] == "available" and row["backend"] == "msconvert execution routes":
                        local_ready = any(r.get("mode") == "local" and r.get("status") == "available"
                                          for r in row.get("execution_routes", []))
                        if not local_ready:
                            row["status"] = "unknown"
                            row["reasons"] += ["Docker 镜像存在；未启动容器验证内部转换器"]
                        else:
                            row["status"] = "unknown"
                            row["reasons"] += ["msconvert 帮助命令成功；RAW reader、写入器和具体输出类型未验证"]
                    required = _SKELETONS.get(name)
                    if required and row["status"] == "available":
                        row["status"] = "unknown"
                        row["reasons"] += ["该工具还依赖未完整探测的组件：" + "、".join(required)]
                row["name"] = name
                return {k: row[k] for k in ("name", "status", "reasons", "observed_at", "check_scope")}
            except Exception as exc:
                return {"name": name, "status": "unknown", "reasons": [f"依赖检查未完成：{type(exc).__name__}"],
                        "observed_at": datetime.now(timezone.utc).isoformat(), "check_scope": "未执行分析"}

        with ThreadPoolExecutor(max_workers=2) as pool:
            for future in as_completed([pool.submit(probe, tool) for tool in tools]):
                output.write(json.dumps(future.result(), ensure_ascii=False) + "\n")
                output.flush()


if __name__ == "__main__":
    _worker()
