"""Supervised 适配器共享的审计写入（无数值计算）。"""
from __future__ import annotations

import json
import os
import re
from typing import Any

ANSWER_TAG = "statistics_supervised_adapter"
ANSWER_FILE = "statistics_supervised_adapter.json"


def read_backend_evidence(output_dir: str) -> dict[str, Any]:
    """从既有实现写下的产物判定后端身份；不推断未发生的执行。"""
    evidence: dict[str, Any] = {
        "runtime_info_file": None,
        "log_file": None,
        "ropls_version": None,
        "r_exit_code": None,
        "backend_declared_by_output": None,
        "status": "unverified",
        "reason": "",
    }
    runtime_path = os.path.join(output_dir, "ropls_runtime_info.txt")
    log_path = os.path.join(output_dir, "ropls_plsda.log")
    if os.path.isfile(runtime_path):
        evidence["runtime_info_file"] = runtime_path
        with open(runtime_path, encoding="utf-8") as handle:
            for line in handle:
                key, _, value = line.strip().partition("=")
                if key.strip() in {"ropls_version", "backend"} and value.strip():
                    if key.strip() == "ropls_version":
                        evidence["ropls_version"] = value.strip()
                    else:
                        evidence["backend_declared_by_output"] = value.strip()
    if os.path.isfile(log_path):
        evidence["log_file"] = log_path
        with open(log_path, encoding="utf-8") as handle:
            match = re.search(r"exit_code=(-?\d+)", handle.read())
        evidence["r_exit_code"] = int(match.group(1)) if match else None
    audit_path = os.path.join(output_dir, "method_audit.json")
    if os.path.isfile(audit_path):
        try:
            with open(audit_path, encoding="utf-8") as handle:
                payload = json.load(handle)
        except (OSError, ValueError):
            payload = {}
        declared = payload.get("backend") if isinstance(payload, dict) else None
        if declared:
            evidence["backend_declared_by_output"] = declared
    if evidence["r_exit_code"] == 0 and evidence["ropls_version"]:
        evidence["status"] = "executed"
        evidence["reason"] = "ropls_plsda.log exit_code=0 and ropls_runtime_info.txt records a ropls version"
    elif evidence["log_file"] or evidence["runtime_info_file"]:
        evidence["status"] = "not_completed"
        evidence["reason"] = "backend artifacts exist but do not record a successful ropls run"
    else:
        evidence["reason"] = "no ropls log/runtime evidence in the output directory"
    declared = str(evidence["backend_declared_by_output"] or "")
    if declared and "ropls" not in declared.lower():
        evidence["status"] = "unverified"
        evidence["reason"] = f"output declares backend {declared!r}, not the requested R/ropls identity"
    return evidence


def reject(output_dir: str, audit: dict[str, Any], reason: str) -> None:
    """记录被拒绝的请求（不调用任何后端），然后抛出 ``ValueError``。"""
    write_adapter_audit(output_dir, {**audit, "status": "rejected", "rejection_reason": reason})
    raise ValueError(reason)


def forward(output_dir: str, audit: dict[str, Any], call) -> dict[str, Any]:
    """原样调用既有实现；结果未表达真实方法身份时拒绝声明成功。

    既有实现的默认参数、输出文件名和失败语义都保持不变，这里只在返回后核对：
    返回的 ``backend`` 不得与请求的方法/后端身份冲突，且输出必须带 ropls 执行证据。
    """
    try:
        result = call()
    except Exception as exc:  # noqa: BLE001 - 失败要留审计，但异常类型/信息不改
        write_adapter_audit(output_dir, {**audit, "status": "backend_error",
                                         "backend_error": f"{type(exc).__name__}: {exc}",
                                         "evidence": read_backend_evidence(output_dir)})
        raise
    declared = (result or {}).get("backend") if isinstance(result, dict) else None
    evidence = read_backend_evidence(output_dir)
    conflicts = []
    if declared is not None and declared != audit["backend_identity"]:
        conflicts.append(f"backend {declared!r} != requested {audit['backend_identity']!r}")
    if evidence["status"] != "executed":
        conflicts.append(evidence["reason"])
    if isinstance(result, dict) and result.get("commercial_software"):
        conflicts.append("existing entry reported commercial_software=True")
    if conflicts:
        write_adapter_audit(output_dir, {**audit, "status": "unverified",
                                         "identity_conflicts": conflicts, "evidence": evidence})
        raise RuntimeError(
            "supervised adapter cannot confirm the requested method identity: "
            + "; ".join(conflicts)
        )
    path = write_adapter_audit(output_dir, {
        **audit, "status": "ok", "evidence": evidence,
        "existing_entry_result": result,
    })
    return {**(result if isinstance(result, dict) else {}), "adapter_audit": path}


def write_adapter_audit(output_dir: str, audit: dict[str, Any]) -> str:
    """写 ``statistics_supervised_adapter.json``（计划/拒绝/完成都写）。"""
    path = os.path.join(output_dir, ANSWER_FILE)
    initial = audit["status"] in {"planned", "rejected"}
    if initial:
        os.makedirs(output_dir, exist_ok=True)
        with os.scandir(output_dir) as entries:
            if next(entries, None) is not None:
                raise ValueError(f"output_dir 必须为新目录或空目录，禁止复用已有产物或审计: {output_dir}")
    # Exclusive creation also protects concurrent attempts to claim an empty directory.
    with open(path, "x" if initial else "w", encoding="utf-8") as handle:
        json.dump({ANSWER_TAG: True, **audit}, handle, ensure_ascii=False, indent=2, default=str)
    return path


__all__ = ["ANSWER_FILE", "ANSWER_TAG", "forward", "read_backend_evidence", "reject",
           "write_adapter_audit"]
