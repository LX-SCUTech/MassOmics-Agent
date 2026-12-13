"""把 MassOmics-Agent PlanDocument 规范化为 Agent C 可消费的 canonical plan。

MassOmics A 产出（``plan/schema.py``）字段：
  goal, steps[], visualizations[], interpretations[], report{},
  risks[], assumptions[], references[]

Web FR-2 产出（``agent_a/plan_document.py``）字段：
  objective, workflow[], required_visualization[], interpretation_guideline,
  reporting_plan{}, ...

本模块只做**结构映射**，不调用 LLM，不重写分析目的。
"""
from __future__ import annotations

import re
from typing import Any

from plan.figure_requirements import requests_permutation_view
from agent_c.compat.planning import requests_permutation_view

# 注意：不在模块顶层 import plan_parser，避免与 plan_parser ↔ plan_adapter 循环依赖

# MassOmics Markdown 章节（plan/schema.py to_markdown）
_MASSOMICS_MD_SECTIONS: dict[str, tuple[str, ...]] = {
    "objective": ("分析目标", "代谢组学分析计划"),
    "workflow": ("分析工作流",),
    "required_visualization": ("可视化方案",),
    "interpretations": ("结果解读要点",),
    "reporting_plan": ("报告撰写方案",),
    "assumptions": ("假设",),
    "risks": ("风险",),
    "references": ("参考文献",),
}

_STEP_HEADING_RE = re.compile(r"^###\s+Step\s+(\d+)\s*[:：]?\s*(.*)$", re.I | re.M)
_VIZ_BULLET_RE = re.compile(
    r"^-\s+\*\*(.+?)\*\*\s*(?:\(来源\s*Step\s*(\d+)\))?\s*[:：]?\s*(.+)$",
    re.I | re.M,
)
_INTERP_BULLET_RE = re.compile(
    r"^-\s+\*\*(.+?)\*\*\s*[:：]\s*(.+?)(?:\s*\|\s*解读\s*[:：]\s*(.+))?$",
    re.I | re.M,
)


def is_massomics_plan_document(data: dict[str, Any]) -> bool:
    """判断 JSON 是否为 MassOmics PlanDocument（而非 Web FR-2 canonical）。"""
    if not isinstance(data, dict):
        return False
    # A parsed canonical plan may retain its origin marker.
    if "required_visualization" in data and ("objective" in data or "reporting_plan" in data):
        return False
    if data.get("plan_format") == "massomics":
        return True
    if "goal" in data and isinstance(data.get("steps"), list):
        return True
    if "goal" in data and isinstance(data.get("visualizations"), list):
        return True
    return False


def _step_to_workflow_item(step: dict[str, Any], index: int) -> dict[str, Any]:
    tools = step.get("tools") or []
    if isinstance(tools, str):
        tools = [t.strip() for t in tools.split(",") if t.strip()]
    tool_str = ", ".join(str(t) for t in tools) if tools else ""
    num = step.get("step_number") or index
    desc = str(step.get("description") or step.get("task") or "").strip()
    return {
        "step_id": num,
        "stage": f"Step {num}",
        "objective": desc,
        "task": desc,
        "input": str(step.get("input_filename") or step.get("input") or ""),
        "operations": desc,
        "output": str(step.get("output_filename") or step.get("output") or ""),
        "tools": tool_str,
        "tool_parameters": dict(step.get("tool_parameters") or {}),
        "expected_output": str(step.get("expected_output") or ""),
    }


def _visualization_to_figure(item: dict[str, Any], index: int) -> dict[str, Any]:
    from agent_c.plan_parser import resolve_plot_type

    name = str(item.get("name") or item.get("title") or f"Figure {index}").strip()
    chart = str(item.get("chart_type") or item.get("plot_type") or item.get("type") or "").strip()
    # Generic forms such as “bar chart” or “网络图” need the explicitly named
    # scientific view (e.g. VIP条形图), not a guessed default plot.
    plot_type = resolve_plot_type(chart) or resolve_plot_type(name) or ""
    description = str(item.get("description") or item.get("theme") or "").strip()
    source_step = int(item.get("source_step") or 0)
    purpose = description or f"来源 Step {source_step}" if source_step else ""
    return {
        "figure_id": name if name.lower().startswith("figure") else f"Figure {index}",
        "title": name,
        "plot_type": plot_type,
        "theme": description or chart,
        "logic": f"Step {source_step} 产出 → {chart or plot_type}" if source_step else "",
        "purpose": purpose,
        "expected_observation": str(item.get("expected_observation") or ""),
        "source_step": source_step,
        "description": description,
        "panels": list(item.get("panels") or []),
        "plot_config_hint": dict(item.get("plot_config_hint") or item.get("plot_config") or {}),
        "reference_panel": str(item.get("reference_panel") or ""),
    }


def _interpretations_to_guideline(items: list[Any]) -> str:
    lines: list[str] = []
    for it in items:
        if not isinstance(it, dict):
            lines.append(str(it))
            continue
        target = str(it.get("target") or "").strip()
        criteria = str(it.get("criteria") or "").strip()
        note = str(it.get("note") or "").strip()
        parts = [p for p in (criteria, note) if p]
        body = "；".join(parts) if parts else ""
        if target and body:
            lines.append(f"- **{target}**：{body}")
        elif body:
            lines.append(f"- {body}")
        elif target:
            lines.append(f"- **{target}**")
    return "\n".join(lines)


def _plot_spec_to_figure(item: dict[str, Any], index: int) -> dict[str, Any]:
    output_file = str(item.get("output_file") or "")
    if output_file and ("/" in output_file or "\\" in output_file or not output_file.lower().endswith(".png")):
        raise ValueError("PlotSpec output_file must be a PNG filename without directories")
    from agent_c.compat.plot_contract import plot_spec_type

    figure = _visualization_to_figure(item, index)
    figure["plot_type"] = plot_spec_type(item)
    figure["figure_id"] = str(item.get("plot_id") or figure["figure_id"])
    figure["title"] = str(item.get("title") or item.get("plot_id") or figure["title"])
    source = item.get("source_file") or item.get("source_artifact")
    figure["source_files"] = [str(source)] if source else []
    hint = figure["plot_config_hint"]
    for key in (
        "field_mapping", "transforms", "thresholds", "statistical_method", "output_file",
        "evidence_refs", "source_artifact", "contrast_id", "source_file", "sort_by", "sort_order", "limit",
    ):
        if key in item:
            hint[key] = item[key]
    if item.get("chart_type") == "bar" and (item.get("field_mapping") or {}).get("y") == "importance":
        figure["plot_type"] = "rf_importance"
        if item.get("limit") is not None:
            hint["marks"] = {**hint.get("marks", {}), "top_n": int(item["limit"])}
    return figure


def _report_to_reporting_plan(report: Any) -> dict[str, Any]:
    if not isinstance(report, dict):
        return {"language": "zh", "sections": [], "notes": str(report or "")}
    sections = report.get("sections") or []
    notes_parts: list[str] = []
    audience = str(report.get("audience") or "").strip()
    decision = str(report.get("decision_to_report") or "").strip()
    refs = report.get("references") or []
    if audience:
        notes_parts.append(f"目标读者：{audience}")
    if decision:
        notes_parts.append(f"结论导出：{decision}")
    if refs:
        notes_parts.append("报告引用：" + "；".join(str(r) for r in refs))
    return {
        "language": str(report.get("language") or "zh"),
        "required_formats": list(report.get("required_formats") or ["markdown"]),
        "sections": [str(s) for s in sections] if isinstance(sections, list) else [],
        "audience": audience,
        "decision_to_report": decision,
        "references": [str(r) for r in refs] if isinstance(refs, list) else [],
        "notes": "\n".join(notes_parts),
    }


def normalize_massomics_plan(data: dict[str, Any], *, producer_facts=None) -> dict[str, Any]:
    """PlanDocument dict → Web FR-2 风格 canonical dict（供 parse_plan 二次规范化）。"""
    from src.plot_contract import normalize_visualization_method_identities

    data = normalize_visualization_method_identities(data, producer_facts=producer_facts)
    from agent_c.compat.plot_contract import normalize_visualization_method_identities

    data = normalize_visualization_method_identities(data, producer_facts=producer_facts)
    steps = data.get("steps") or []
    if not isinstance(steps, list):
        steps = []
    workflow = [
        _step_to_workflow_item(s, i)
        for i, s in enumerate(steps, start=1)
        if isinstance(s, dict)
    ]
    tools: list[str] = []
    for s in steps:
        if not isinstance(s, dict):
            continue
        for t in s.get("tools") or []:
            ts = str(t).strip()
            if ts and ts not in tools:
                tools.append(ts)
    expected_lines = []
    for w in workflow:
        eo = w.get("expected_output") or ""
        if eo:
            expected_lines.append(f"- Step {w.get('step_id')}: {eo}")

    plot_specs = data.get("plot_specs") or []
    blocked = [r for r in data.get("figure_requirements", [])
               if r.get("applicability") in {"blocked", "not_applicable"}]
    def executable_request(request):
        return not any((request.get("name") and request.get("name") == r.get("name")) or
                       (request.get("reference_panel") and request.get("reference_panel") == r.get("reference_panel"))
                       for r in blocked if not request.get("source_step")
                       or (r.get("plot_config_hint") or {}).get("unavailable_observations"))

    output_files = [str(item.get("output_file")) for item in plot_specs
                    if isinstance(item, dict) and item.get("output_file")]
    if len(output_files) != len(set(output_files)):
        raise ValueError("PlotSpec duplicate output_file would overwrite a figure")
    viz_raw = plot_specs or data.get("visualizations") or data.get("required_visualization") or []
    figures = [
        (_plot_spec_to_figure(v, i) if plot_specs else _visualization_to_figure(v, i))
        for i, v in enumerate(viz_raw, start=1)
        if isinstance(v, dict) and (plot_specs or executable_request(v))
    ]

    # Producer/type alone is insufficient for heatmaps: the same model may be
    # requested with several scientific selections or display transformations.
    # Keep the original request hint separate from the template's added I/O keys.
    heatmap_request_hints = {str(spec.get("plot_id")): spec.get("plot_config_hint") or {}
                             for spec in plot_specs}

    def matching_heatmap(wanted):
        return next((figure for figure in figures
                     if figure.get("plot_type") == "heatmap_vip"
                     and figure.get("source_step") == wanted.get("source_step")
                     and heatmap_request_hints.get(str(figure.get("figure_id")),
                                                   figure.get("plot_config_hint") or {})
                     == (wanted.get("plot_config_hint") or {})), None)

    if plot_specs and all(str(item.get("plot_id") or "").startswith("step_") for item in plot_specs):
        covered = {(f.get("source_step"), f.get("plot_type")) for f in figures}
        for index, request in enumerate(data.get("visualizations") or [], start=len(figures) + 1):
            if not executable_request(request):
                continue
            figure = _visualization_to_figure(request, index)
            if figure.get("plot_type") == "heatmap_vip":
                hit = matching_heatmap(figure)
                if hit is None:
                    figures.append(figure)
                else:
                    hit["reference_panel"] = figure.get("reference_panel") or ""
                continue
            identity = (figure.get("source_step"), figure.get("plot_type"))
            if identity not in covered:
                figures.append(figure)
                covered.add(identity)
            else:
                for existing in figures:
                    if (existing.get("source_step"), existing.get("plot_type")) == identity:
                        existing["plot_config_hint"].update(figure.get("plot_config_hint") or {})
                        existing["reference_panel"] = figure.get("reference_panel") or ""

    # A single score plot cannot fulfill an explicitly combined score/permutation
    # request. Keep the scientific choice, but give each requested view a real job.
    permutation_steps = {f.get("source_step") for f in figures
                         if f.get("plot_type") == "plsda_permutation"}
    expanded = []
    for figure in figures:
        combined = figure.get("plot_type") == "plsda" and requests_permutation_view(figure)
        if not combined:
            expanded.append(figure)
            continue
        score = dict(figure, title="PLS-DA score plot",
                     purpose="展示已执行分析分组的PLS-DA样本得分。")
        score["plot_config_hint"] = {**(score.get("plot_config_hint") or {}),
                                     "title": score["title"]}
        expanded.append(score)
        step = figure.get("source_step")
        if step not in permutation_steps:
            permutation = dict(figure, figure_id=str(figure["figure_id"]) + "_permutation",
                title="PLS-DA permutation test", plot_type="plsda_permutation",
                theme="实际标签置换分布", purpose="展示实际模型验证的标签置换结果。",
                expected_observation="按实际置换分布和模型指标解读，不预先断言不存在过拟合。")
            permutation.pop("plot_spec", None)
            permutation["plot_config_hint"] = {"title": permutation["title"]}
            expanded.append(permutation)
            permutation_steps.add(step)
    figures = expanded

    # Requirements survive tool-template compilation and later planning revisions.
    # The model decides applicability; C retains each applicable view even if its
    # data/renderer is unavailable, so omission cannot become 100% completion.
    requirements = list(data.get("figure_requirements") or [])
    requirements = [dict(r) for r in requirements]
    for requirement in requirements:
        if (requirement.get("applicability") in {"blocked", "not_applicable"}
                and not (requirement.get("plot_config_hint") or {}).get("unavailable_observations")):
            planned = next((v for v in data.get("visualizations", []) if v.get("source_step")
                            and v.get("name") == requirement.get("name")), None)
            if planned:
                requirement["applicability"] = "applicable"
                requirement["reason"] = "执行计划明确选择此图及其上游步骤；更新初步适用性判断。"
    for requirement in requirements:
        if requirement.get("applicability", "applicable") != "applicable":
            continue
        wanted = _visualization_to_figure(requirement, len(figures) + 1)
        panel = wanted.get("reference_panel")
        if wanted.get("plot_type") == "heatmap_vip":
            hit = matching_heatmap(wanted)
            if hit is not None:
                hit["reference_panel"] = panel
            else:
                wanted["figure_id"] = f"Required_{len(figures) + 1}"
                figures.append(wanted)
            continue
        candidates = [f for f in figures if f.get("plot_type") == wanted.get("plot_type")]
        hit = next((f for f in candidates if panel and f.get("reference_panel") == panel), None)
        if hit is None and len(candidates) == 1 and not candidates[0].get("reference_panel"):
            hit = candidates[0]
        if hit is not None:
            hit["reference_panel"] = panel
            hit["plot_config_hint"] = {**wanted["plot_config_hint"], **hit.get("plot_config_hint", {})}
        else:
            wanted["figure_id"] = f"Required_{len(figures) + 1}"
            figures.append(wanted)

    # Composite wording can survive even when a model was asked for one view per
    # request. A PCA scatter cannot satisfy an explicitly requested HCA tree.
    tree_steps = {f.get("source_step") for f in figures if f.get("plot_type") == "hca_dendrogram"}
    for request in [*data.get("visualizations", []), *requirements]:
        if request.get("applicability", "applicable") != "applicable" or not executable_request(request):
            continue
        text = " ".join(str(request.get(k) or "") for k in ("name", "description"))
        if not re.search(r"\bHCA\b|层次聚类|hierarchical\s+cluster", text, re.I):
            continue
        if _visualization_to_figure(request, 0).get("plot_type") != "pca":
            continue
        step = request.get("source_step") or next((f.get("source_step") for f in figures
                                                   if f.get("plot_type") == "pca"), 0)
        if step in tree_steps:
            continue
        hint = request.get("plot_config_hint") or {}
        figures.append({**_visualization_to_figure(request, len(figures) + 1),
            "figure_id": f"Required_HCA_{len(figures) + 1}", "plot_type": "hca_dendrogram",
            "title": "Sample hierarchical clustering", "source_step": step,
            "plot_config_hint": {"components": hint.get("hca_components", 4),
                                 "method": hint.get("hca_method", "ward"),
                                 "metric": hint.get("hca_metric", "euclidean")}})
        tree_steps.add(step)

    # A generic chart label may resolve to permutation first. Preserve the named
    # score view as well, without inventing a view absent from the request.
    for request in data.get("visualizations", []):
        if not executable_request(request):
            continue
        text = " ".join(str(request.get(k) or "") for k in ("name", "description"))
        model = re.search(r"(?<![A-Za-z])(O?PLS)[\s_-]*DA(?![A-Za-z])", text, re.I)
        chinese_opls = "正交偏最小二乘" in text
        if (not model and not chinese_opls) or not requests_permutation_view(request):
            continue
        step = request.get("source_step") or 0
        kind_prefix = "oplsda" if chinese_opls or model.group(1).upper() == "OPLS" else "plsda"
        label = "OPLS-DA" if kind_prefix == "oplsda" else "PLS-DA"
        views = [(kind_prefix, f"{label} scores"), (kind_prefix + "_permutation", f"{label} permutation test")]
        if kind_prefix == "oplsda" and not re.search(r"score|得分", text, re.I):
            views = views[1:]
        for kind, title in views:
            if any(f.get("plot_type") == kind and f.get("source_step") == step for f in figures):
                continue
            figures.append({**_visualization_to_figure(request, len(figures) + 1),
                            "figure_id": f"Required_{kind}_{len(figures) + 1}",
                            "plot_type": kind, "title": title, "source_step": step,
                            "plot_config_hint": {"title": title}})

    interpretations = data.get("interpretations") or []
    if not isinstance(interpretations, list):
        interpretations = []

    assumptions = data.get("assumptions") or []
    risks = data.get("risks") or []
    references = data.get("references") or []

    data_understanding_parts: list[str] = []
    if assumptions:
        data_understanding_parts.append("假设：" + "；".join(str(a) for a in assumptions))

    # 从步骤 input/output 链推断数据理解
    io_hints = []
    for w in workflow[:3]:
        inp = w.get("input") or ""
        if inp and inp not in io_hints:
            io_hints.append(inp)
    if io_hints:
        data_understanding_parts.append("输入：" + "；".join(io_hints))

    return {
        "method_trace": data.get("method_trace") or {},
        "figure_requirements": requirements,
        "plan_format": "massomics",
        "objective": str(data.get("goal") or data.get("objective") or ""),
        "data_understanding": "\n".join(data_understanding_parts),
        "workflow": workflow,
        "tools_required": "\n".join(f"- `{t}`" for t in tools) if tools else "",
        "expected_results": "\n".join(expected_lines),
        "required_visualization": figures,
        "interpretations": interpretations,
        "interpretation_guideline": _interpretations_to_guideline(interpretations),
        "reporting_plan": _report_to_reporting_plan(data.get("report") or data.get("reporting_plan")),
        "risks": [str(r) for r in risks] if isinstance(risks, list) else [],
        "assumptions": [str(a) for a in assumptions] if isinstance(assumptions, list) else [],
        "references": [str(r) for r in references] if isinstance(references, list) else [],
    }


def _normalize_md_heading(title: str) -> str | None:
    t = re.sub(r"^[\d.、\s]+", "", (title or "").strip()).lower()
    for field, aliases in _MASSOMICS_MD_SECTIONS.items():
        for alias in aliases:
            if t == alias.lower() or alias.lower() in t:
                return field
    return None


def parse_massomics_markdown(text: str) -> dict[str, Any] | None:
    """解析 MassOmics ``PlanDocument.to_markdown()`` 产出；无法识别时返回 None。"""
    if not text or "分析目标" not in text and "分析工作流" not in text:
        return None
    sections: dict[str, list[str]] = {}
    current = "_preamble"
    sections[current] = []
    for line in text.splitlines():
        m = re.match(r"^#{1,3}\s+(.+?)\s*$", line)
        if m:
            field = _normalize_md_heading(m.group(1))
            if field:
                current = field
                sections.setdefault(current, [])
                continue
        sections.setdefault(current, []).append(line)

    if "objective" not in sections and "workflow" not in sections:
        return None

    goal = "\n".join(sections.get("objective") or []).strip()
    workflow: list[dict[str, Any]] = []
    wf_text = "\n".join(sections.get("workflow") or [])
    for m in _STEP_HEADING_RE.finditer(wf_text):
        num = int(m.group(1))
        desc = m.group(2).strip()
        block_start = m.end()
        next_m = _STEP_HEADING_RE.search(wf_text, block_start)
        block = wf_text[block_start : next_m.start() if next_m else len(wf_text)]
        step: dict[str, Any] = {
            "step_number": num,
            "description": desc,
            "tools": [],
            "input_filename": "",
            "output_filename": "",
            "expected_output": "",
        }
        for line in block.splitlines():
            line = line.strip()
            if line.startswith("- **输入**"):
                step["input_filename"] = re.sub(r"^[^`]*`([^`]+)`.*", r"\1", line).strip("` ")
            elif line.startswith("- **输出**"):
                step["output_filename"] = re.sub(r"^[^`]*`([^`]+)`.*", r"\1", line).strip("` ")
            elif line.startswith("- **工具**"):
                tools = re.sub(r"^-\s*\*\*工具\*\*:\s*", "", line)
                step["tools"] = [t.strip() for t in tools.split(",") if t.strip() and t != "-"]
            elif line.startswith("- **预期结果**"):
                step["expected_output"] = re.sub(r"^-\s*\*\*预期结果\*\*:\s*", "", line)
        workflow.append(_step_to_workflow_item(step, num))

    figures: list[dict[str, Any]] = []
    viz_text = "\n".join(sections.get("required_visualization") or [])
    for i, m in enumerate(_VIZ_BULLET_RE.finditer(viz_text), start=1):
        name = m.group(1).strip()
        source_step = int(m.group(2) or 0)
        rest = m.group(3).strip()
        # "PCA得分图 — 展示分组" 或 "PCA得分图: 展示"
        chart, _, desc = rest.partition("—")
        if not desc:
            chart, _, desc = rest.partition(":")
        figures.append(
            _visualization_to_figure(
                {
                    "name": name,
                    "chart_type": chart.strip(),
                    "source_step": source_step,
                    "description": desc.strip(),
                },
                i,
            )
        )

    interpretations: list[dict[str, str]] = []
    interp_text = "\n".join(sections.get("interpretations") or [])
    for m in _INTERP_BULLET_RE.finditer(interp_text):
        interpretations.append(
            {
                "target": m.group(1).strip(),
                "criteria": m.group(2).strip(),
                "note": (m.group(3) or "").strip(),
            }
        )

    report_section = "\n".join(sections.get("reporting_plan") or [])
    report: dict[str, Any] = {}
    aud = re.search(r"目标读者\*\*:\s*(.+)", report_section)
    if aud:
        report["audience"] = aud.group(1).strip()
    sec = re.search(r"章节结构\*\*:\s*(.+)", report_section)
    if sec:
        report["sections"] = [s.strip() for s in sec.group(1).split("；") if s.strip()]
    dec = re.search(r"结论导出\*\*:\s*(.+)", report_section)
    if dec:
        report["decision_to_report"] = dec.group(1).strip()

    def _bullets(key: str) -> list[str]:
        lines = sections.get(key) or []
        return [ln.strip()[2:].strip() for ln in lines if ln.strip().startswith("- ")]

    payload = normalize_massomics_plan(
        {
            "goal": goal,
            "steps": [
                {
                    "step_number": w["step_id"],
                    "description": w.get("task") or w.get("objective") or "",
                    "input_filename": w.get("input") or "",
                    "output_filename": w.get("output") or "",
                    "tools": (w.get("tools") or "").split(", ") if w.get("tools") else [],
                    "expected_output": w.get("expected_output") or "",
                }
                for w in workflow
            ],
            "visualizations": [
                {
                    "name": f["title"],
                    "chart_type": f.get("plot_type") or f.get("theme"),
                    "source_step": f.get("source_step") or 0,
                    "description": f.get("description") or f.get("theme") or "",
                }
                for f in figures
            ],
            "interpretations": interpretations,
            "report": report,
            "assumptions": _bullets("assumptions"),
            "risks": _bullets("risks"),
            "references": _bullets("references"),
        }
    )
    payload["source"] = {"format": "massomics_md", "path": ""}
    return payload


def attach_source_files(plan: dict[str, Any]) -> None:
    """根据 source_step 把 workflow 预期输出文件名挂到 figure 上，供 match_figures 优先匹配。"""
    workflow = plan.get("workflow") or []
    step_outputs: dict[int, list[str]] = {}
    for step in workflow:
        if not isinstance(step, dict):
            continue
        sid = step.get("step_id") or step.get("step_number")
        if sid is None:
            continue
        try:
            num = int(sid)
        except (TypeError, ValueError):
            continue
        out = str(step.get("output") or step.get("expected_output") or "").strip()
        if out:
            files = [f.strip() for f in re.split(r"[,;\s]+", out) if f.strip() and "." in f]
            step_outputs[num] = files

    for fig in plan.get("required_visualization") or []:
        if not isinstance(fig, dict):
            continue
        src = int(fig.get("source_step") or 0)
        if src and src in step_outputs:
            fig["source_files"] = list(step_outputs[src])
        elif fig.get("source_files"):
            continue
        else:
            fig.setdefault("source_files", [])
