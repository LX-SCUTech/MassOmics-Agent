"""Evidence-bound manuscript composition shared by model and request assembly.

This module reads supplied text references and presents existing facts; it never
fits models, selects features, or treats reference-paper results as run facts.
"""

from __future__ import annotations

import re

_OPERATIONS = re.compile(
    r"^(?:(?:请)?(?:生成|制定|执行|运行|保存|撰写|输出).{0,12}(?:计划|报告|图片|图表)|"
    r"(?:please\s+)?(?:generate|create|execute|save|write)\s+(?:an?\s+|the\s+)?"
    r"(?:analysis\s+|scientific\s+)?(?:plan|report|figures?))[。.!！]*$",
    re.I,
)


def sanitize_user_text(text: str) -> str:
    """Replace path tokens while keeping surrounding research and figure requests."""
    quoted_path = r"""(["'])(?:/|[A-Za-z]:[\\/]|(?:steps|inputspace|outputspace)/)[^"'\n]+\1"""
    redacted = re.sub(quoted_path, "[path]", text)
    return re.sub(
        r"(?<![A-Za-z0-9_/:\u4e00-\u9fff])(?:/(?!/)|[A-Za-z]:[\\/]|(?:steps|inputspace|outputspace)/)"
        r"""[^\s"'，；。！？、,;()（）<>]+""",
        "[path]", redacted, flags=re.I,
    )


def research_context(text: str) -> dict:
    """Extract labelled science fields without discarding unlabelled prose."""
    objective, description, references = [], [], []
    mode = "objective"
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        # The Web goal composer also uses standalone headings such as 【数据描述】.
        line = re.sub(r"^【([^】]+)】\s*[:：]?\s*", r"\1：", line)
        hit = re.match(
            r"^(分析目标|研究目标|研究问题|objective|research question|数据描述|data description|"
            r"参考文献/资料|参考文献|参考资料|references?)\s*[:：]\s*(.*)",
            line,
            re.I,
        )
        if hit:
            label, line = hit.groups()
            mode = (
                "references"
                if re.search(r"参考|reference", label, re.I)
                else "description"
                if re.search(r"描述|description", label, re.I)
                else "objective"
            )
        else:
            field = re.match(
                r"^(?:数据路径|metadata\b[^：:]*路径|data\s*(?:path|directory)|metadata\s*(?:path|csv)|"
                r"路径|\[已上传附件\])\s*[:：]?\s*",
                line, re.I,
            )
            if field:
                line = sanitize_user_text(line[field.end():])
                line = line.removeprefix("[path]").lstrip(" ,;，；。")
                if not line:
                    continue
        if _OPERATIONS.match(line):
            continue
        if mode == "references":
            references.append(line)
        elif mode == "description":
            description.append(sanitize_user_text(line))
        elif mode == "objective":
            objective.append(sanitize_user_text(line))
    return {
        "objective": "\n".join(objective),
        "description": "\n".join(description),
        "references": "\n".join(references),
    }


def background_excerpt(body: str, *, plain_headings: bool = False) -> tuple[str, str]:
    """Keep original line numbers and limit excerpts to explicit background sections."""
    lines = []
    active = False
    for number, line in enumerate(body.splitlines(), 1):
        if line.startswith("#") or (plain_headings and re.fullmatch(
                r"\s*(?:1\.?\s*)?(?:introduction|background|引言|背景)\s*", line, re.I)):
            active = bool(re.search(r"introduction|background|引言|背景", line, re.I))
        if active and line.strip():
            lines.append(f"{number}: {line}")
    passage = "\n".join(lines)[:10000].strip()
    numbers = re.findall(r"(?m)^(\d+):", passage)
    return passage, (f"lines {numbers[0]}-{numbers[-1]}" if numbers else "")


def supplied_documents(paths, warnings, indexed_hashes=None):
    from plan.knowledge_service import read_reference

    for path in paths:
        try:
            resolved = path.resolve()
            expected = indexed_hashes[str(resolved)] if indexed_hashes is not None else None
            body, digest = read_reference(resolved, expected)
            title = next((x[2:].strip("* ") for x in body.splitlines() if x.startswith("# ")), path.stem)
            passage, span = background_excerpt(body, plain_headings=resolved.suffix.lower() == ".pdf")
            if resolved.suffix.lower() == ".pdf" and "[OCR " in body:
                passage, span = "", ""  # Cite only independently matched native-text windows in mixed PDFs.
            yield resolved, dict(title=title or path.stem, digest=digest, indexed_hash=expected,
                                 passage=passage, span=span)
        except (OSError, KeyError, ValueError, RuntimeError) as exc:
            warnings.append({"source": str(path), "reason": type(exc).__name__})


def local_reference_evidence(raw: str, *, enabled: bool) -> dict:
    """Format excerpts for the legacy interpretation context."""
    from plan.knowledge_service import reference_paths

    evidence = {"text": "", "sources": [], "errors": [], "mode": "supplied" if enabled else "disabled"}
    if enabled:
        paths = reference_paths(research_context(raw)["references"])
        for path, doc in supplied_documents(paths, evidence["errors"]):
            sid = f"L{len(evidence['sources']) + 1}"
            evidence["sources"].append(dict(source_id=sid, title=doc["title"], source_path=str(path),
                                            sha256=doc["digest"], source_type="user_supplied"))
            evidence["text"] += f"\n[{sid}] {doc['title']}\nBackground source lines:\n{doc['passage']}\n"
    return evidence


def writing_context(facts: dict) -> dict:
    """Project large lists for writing only. Keep all fact indices, figures and comparisons."""
    def project(value, key=""):
        if isinstance(value, dict):
            if key == "sample_groups" and len(value) > 12:
                from collections import Counter
                return {"item_count": len(value), "group_sizes": dict(Counter(value.values())),
                        "omitted_items": len(value), "omitted": "individual sample assignments"}
            return {k: project(v, k) for k, v in value.items()
                    if k not in {"source_path", "source_sha256", "selection_file"}}
        if isinstance(value, list):
            if key in {"comparison_samples", "feature_ids", "selected_feature_ids", "input_feature_ids",
                       "sample_ids", "per_feature_audit"} and len(value) > 12:
                return {"item_count": len(value), "omitted_items": len(value) - 5,
                        "preview": [project(item) for item in value[:5]]}
            return [project(item) for item in value]
        return value

    from agent_c.evidence_projection import project_biological_evidence, project_biological_interpretation

    evidence = {k: project(facts[k]) for k in (
        "objective", "plan_goal", "user_figure_intent", "calls", "incomplete_calls", "models",
        "statistics", "annotations", "pathways", "clusterings", "sample_relationships", "omitted", "validation_warnings") if k in facts}
    if "biological_evidence" in facts:
        evidence["biological_evidence"] = project_biological_evidence(
            facts["biological_evidence"], mode="writing"
        )
    if "biological_interpretation" in facts:
        evidence["biological_interpretation"] = project_biological_interpretation(
            facts["biological_interpretation"]
        )
    for group in ("review_required", "failed"):
        evidence[group] = [{k: row[k] for k in ("title", "request", "status", "reason") if k in row}
                           for row in facts.get(group, [])]
    evidence["figures"] = [project({k: row[k] for k in (
        "figure_id", "title", "plot_type", "kind", "transform", "panels", "request", "purpose",
        "inputs", "input_sources", "execution_facts", "display_edit") if k in row}) for row in facts["figures"]]
    if facts.get("references"):
        evidence["references"] = [{k: row[k] for k in ("id", "title", "excerpt")}
                                  for row in facts["references"]]
    return evidence
