"""Agent C 主入口：A 的方案 + B 的结果 → 图 + 报告。"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from agent_c.contract import CONTRACT_VERSION
from agent_c.plan_parser import parse_plan
from agent_c.results_inventory import inventory_results
from agent_c.analysis_facts import build_facts, write_snapshot


def _load_final_execution_plan(results_dir: Path) -> dict[str, Any] | None:
    """Build C's plan view from B's durable final facts, when present."""
    path = results_dir / "plan_final.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"无法读取最终执行计划 {path}: {exc}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("steps"), list):
        raise ValueError(f"最终执行计划格式无效: {path}")
    workflow = []
    for index, step in enumerate(payload["steps"], 1):
        if not isinstance(step, dict):
            continue
        execution = step.get("execution") or {}
        workflow.append({
            "step_id": step.get("step_number", index),
            "stage": str(execution.get("tool_name") or ", ".join(step.get("tool_candidates") or [])),
            "objective": str(step.get("purpose") or ""),
            "task": str(step.get("purpose") or ""),
            "operations": str(execution.get("method_identity") or execution.get("tool_name") or ""),
            "method_identity": str(execution.get("method_identity") or execution.get("tool_name") or ""),
            "tools": str(execution.get("tool_name") or ""),
            "execution_status": str(execution.get("status") or "pending"),
            "input": "; ".join(map(str, execution.get("input_paths") or [])),
            "output": "; ".join(map(str, execution.get("output_paths") or [])),
            "expected_output": "; ".join(map(str, execution.get("output_paths") or [])),
            "effective_parameters": execution.get("effective_parameters") or {},
            "input_paths": execution.get("input_paths") or [],
            "output_paths": execution.get("output_paths") or [],
            "metrics": execution.get("metrics") or {},
            "expected_invocations": step.get("expected_invocations") or [],
            "invocations": (list(step["invocations"].values()) if isinstance(step.get("invocations"), dict)
                            else execution.get("invocations") or []),
            "error": str(execution.get("error") or ""),
        })
    visualizations = parse_plan({
        "goal": payload.get("goal", ""),
        "required_visualization": payload.get("figure_hints") or [],
    }).get("required_visualization") or []
    from agent_c.report_manuscript import sanitize_user_text

    return {
        "figure_hints": payload.get("figure_hints") or [],
        "user_figure_intent": [
            {"source": record["source"], "text": sanitize_user_text(record["text"])}
            for record in payload.get("user_figure_intent") or []
        ],
        "objective": str(payload.get("goal") or ""),
        "data_understanding": str(payload.get("data_understanding") or ""),
        "constraints": list(payload.get("constraints") or []),
        "workflow": workflow,
        "required_visualization": visualizations,
        "references": [],
        "reporting_plan": {"language": "zh", "sections": [], "notes": ""},
        "source": {"format": "plan_final", "path": str(path)},
        "warnings": [],
        "contract_version": CONTRACT_VERSION,
    }


def _restrict_inventory_to_successful_outputs(inventory: dict[str, Any], plan: dict[str, Any]) -> None:
    """Keep C's candidate plots inside paths recorded by successful B calls."""
    workflow = plan.get("workflow") or []
    if not workflow or not any(item.get("execution_status") for item in workflow):
        return
    roots: list[Path] = []
    for item in workflow:
        invocations = item.get("invocations") or []
        if invocations:
            outputs = [path for call in invocations if call.get("status") == "success"
                       for path in call.get("output_paths") or []]
        elif item.get("execution_status") == "success":
            outputs = item.get("output_paths") or []
        else:
            continue
        for raw in outputs:
            path = Path(str(raw))
            if path.is_file():
                roots.append(path.resolve().parent)
            elif path.is_dir():
                roots.append(path.resolve())

    def allowed(raw: str) -> bool:
        directory = Path(raw).resolve()
        return any(directory == root or root in directory.parents for root in roots)
    inventory["plottable"] = [item for item in inventory.get("plottable") or []
                              if allowed(item.get("data_dir") or "")]


def _record_supplied_references(results_dir: Path, goal: str, *, enabled: bool) -> None:
    """Put verified user-supplied reference files into the shared evidence ledger."""
    if not enabled or not goal:
        return
    from agent_c.report_manuscript import local_reference_evidence
    from plan.knowledge_service import append_evidence

    evidence = local_reference_evidence(goal, enabled=True)
    for source in evidence.get("sources") or []:
        path = Path(source["source_path"])
        try:
            body = path.read_bytes()
        except OSError:
            continue
        digest = hashlib.sha256(body).hexdigest()
        if digest != source.get("sha256"):
            continue
        match = re.search(
            rf"\[{re.escape(str(source.get('source_id') or ''))}\][^\n]*\nBackground source lines:\n(.*?)(?=\n\[L\d+\]|\Z)",
            evidence.get("text") or "", re.S,
        )
        passage = (match.group(1).strip() if match else "")
        if not passage:
            continue
        line_numbers = re.findall(r"(?m)^(\d+):", passage)
        append_evidence(results_dir, {
            "chunk_id": f"user-supplied:{digest}:{source.get('source_id')}",
            "source_id": source.get("source_id"),
            "source_path": str(path.resolve()),
            "title": source.get("title"),
            "source_content_hash": digest,
            "source_span": (f"lines {line_numbers[0]}-{line_numbers[-1]}" if line_numbers else "background excerpt"),
            "content_hash": hashlib.sha256(passage.encode("utf-8")).hexdigest(),
            "text": passage,
            "purpose": "user_supplied_reference",
        })


def run_agent_c(
    *,
    plan: str | Path | dict[str, Any] | None = None,
    results_dir: str | Path,
    output_dir: str | Path | None = None,
    metadata_csv: str | Path | None = None,
    figure_mode: str = "plan",
    language: str | None = None,
    use_llm: bool = False,
    goal_text: str = "",
    original_goal: str | None = None,
    user_description: str = "",
    project_root: str | Path | None = None,
    use_literature: bool = True,
    repro_recipe_id: str | None = None,
    export_publication: bool = True,
    report_only: bool = False,
) -> dict[str, Any]:
    """Run C using the published B handoff. Plan hints never supply scientific evidence."""
    root = Path(results_dir).resolve()
    inventory = inventory_results(root)
    facts = build_facts(inventory)
    out = Path(output_dir).resolve() if output_dir else root / "agent_c_output"
    if out == root or any(Path(item["path"]).is_relative_to(out) for item in inventory["files"]):
        raise ValueError("C output must be separate from the input artifacts")
    out.mkdir(parents=True, exist_ok=True)
    from agent_c.evidence_figures import produce_figures
    from agent_c.figure_vision import _vision_model
    from agent_c.plotting.web_llm import WebLLMClient

    client = WebLLMClient()
    vision = WebLLMClient(model=_vision_model())
    figures = produce_figures(client, vision, inventory, facts, out)
    write_snapshot(out, facts)
    (out / "results_inventory.json").write_text(
        json.dumps({"files": inventory["files"]}, ensure_ascii=False, indent=2), encoding="utf-8")
    from agent_c.scientific_manuscript import deliver

    return deliver(client, facts, figures, out, language or "zh", export_publication)
