"""Build a run summary from structured execution results."""

import os
from collections import Counter
from datetime import datetime


def stage_record(result):
    """Keep tool diagnostics separate from QC findings."""
    return {
        "stage": result.stage, "tool": result.tool_name, "task": result.task,
        "status": result.status, "reused": result.reused, "skip_kind": result.skip_kind,
        "output_dir": result.output_dir, "skip_reason": result.skip_reason,
        "issues": result.issues, "warnings": result.warnings, "qc": result.qc,
        "metrics": result.metrics, "result": result.structured,
    }


def build_run_summary(stage_results, tasks, goal_description, run_output_dir,
                      *, dispatches=(), timestamp=None):
    """Summarize successful metrics, tool errors and independent QC evidence."""
    tool_usage = []
    calls = Counter((item["stage"], item["tool"]) for item in dispatches)
    qc_rule_hits = {}
    skip_reasons = []
    key_results = {}
    conflicting = set()
    for sr in stage_results:
        stage = sr.get("stage", "Unknown")
        tool_name = sr.get("tool")
        status = sr["status"]
        success = status == "success"
        result = sr["result"] if isinstance(sr.get("result"), dict) else {}
        qc = sr.get("qc")

        stage_issues = sr.get("issues")
        if stage_issues is None and qc:
            stage_issues = qc.get("issues")
        usage = {
            "stage": stage,
            "tool": tool_name,
            "success": success,
            "tool_calls": calls[stage, tool_name],
            "reused": bool(sr.get("reused")),
            "status": status,
            "output_dir": sr.get("output_dir"),
            "skip_reason": sr.get("skip_reason"),
            "issues": list(stage_issues or []),
            "errors": [],
            "qc_issues": [],
            "qc_metrics": {},
            "metrics": dict(sr.get("metrics") or result.get("metrics") or {}),
            "warnings": list(sr.get("warnings") or []),
        }

        if result:
            usage.update({key: result[key] for key in ("request_replan", "tool_invoked", "failure_kind", "method_evidence")
                          if result.get(key) is not None})
            if result.get("request_replan") and not result.get("tool_invoked"):
                usage["status"] = "preflight_replan"
            usage["summary_contents"] = dict(result.get("summary_contents") or {})
            usage["total_files"] = result.get("total_files")
            if "qc_by_contrast" in result:
                usage["qc_by_contrast"] = result["qc_by_contrast"]
            usage["errors"] = list(result.get("errors") or [])
            for warning in result.get("warnings") or []:
                if warning not in usage["warnings"]:
                    usage["warnings"].append(warning)
        if success:
            for name, value in usage["metrics"].items():
                if name in key_results and key_results[name] != value:
                    conflicting.add(name)
                key_results[name] = value
        usage["warnings_count"] = len(usage["warnings"])

        if qc:
            usage["qc_passed"] = qc.get("passed")
            usage["qc_rule_results"] = dict(qc.get("rule_hits") or {})
            usage["qc_rules_hit"] = sorted(usage["qc_rule_results"])
            usage["qc_threshold_source"] = qc.get("threshold_source")
            usage["qc_issues"] = list(qc.get("issues") or [])
            usage["qc_metrics"] = dict(qc.get("metrics") or {})
            qc_rule_hits[stage] = {
                "rules_hit": usage["qc_rules_hit"],
                "rule_results": usage["qc_rule_results"],
                "threshold_source": usage["qc_threshold_source"],
            }

        if status == "skipped":
            skip_reasons.append({"stage": stage, "tool_name": tool_name,
                                 "kind": sr.get("skip_kind") or "dependency_blocked",
                                 "reason": sr.get("skip_reason")})

        tool_usage.append(usage)

    total_stages = len(stage_results)
    successful_stages = sum(1 for usage in tool_usage if usage["status"] == "success")
    failed_stages = sum(1 for usage in tool_usage if usage["status"] == "failed")
    skipped_stages = sum(1 for usage in tool_usage if usage["status"] == "skipped")

    preflight = sum(item["status"] == "preflight_replan" for item in tool_usage)
    return {
        "run_id": os.path.basename(run_output_dir),
        "timestamp": timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "goal": goal_description,
        "plan_summary": [
            {
                "stage": t.get("stage", ""),
                "mode": t.get("massomics_mode") or t.get("mode", "standard"),
                "execution_mode": t.get("mode", "standard"),
                "tool_hint": t.get("task", "")[:120],
            }
            for t in tasks
        ],
        "statistics": {
            "total_stages": total_stages,
            "successful": successful_stages,
            "failed": failed_stages,
            **({"preflight_replans": preflight} if preflight else {}),
            "skipped": skipped_stages,
            "tools_used": list(dict.fromkeys(item["tool"] for item in dispatches)),
        },
        "tool_usage": tool_usage,
        "key_results": {k: v for k, v in key_results.items() if k not in conflicting},
        "qc_rule_hits": qc_rule_hits,
        "skip_reasons": skip_reasons,
    }


def comparison_summary(calls):
    """逐组保留质检事实，缺失的旧记录不推断为通过或零文件。"""
    metrics = {key: call.get("metrics", {}) for key, call in calls.items()}
    checks = {key: call.get("qc") for key, call in calls.items()}
    counts = [call.get("total_files") for call in calls.values()]
    warnings = [item for call in calls.values() for item in call.get("warnings", [])]
    return {"metrics": {"by_contrast": metrics}, "qc_by_contrast": checks,
            "total_files": sum(counts) if all(isinstance(n, int) for n in counts) else None,
            "warnings": list(dict.fromkeys(warnings))}
