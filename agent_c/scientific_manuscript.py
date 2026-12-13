"""Write a model-authored manuscript against one immutable evidence snapshot."""
import json
import re
from pathlib import Path

from agent_c.report_manuscript import sanitize_user_text

MAX_DRAFTS = 5
DIRECTIVE = """Write the entire final scientific manuscript in the requested language using only this run.
Return plain Markdown, starting with # title. Include study question, methods, findings, interpretation,
limits and conclusion. Do not use tables or code fences. No instructions, review notes or boilerplate.
Actual calls outrank plans, hints, names and assumptions. Answer the study question at the supported level.
Report all supplied total, tested, selected, significant, MS2, candidate and matching feature counts
as digits without thousands separators, indicating denominators and limits. Library candidates are not
confirmed compounds. No unrecorded significance, VIP, permutation, cross-validation or causal claims.
Use exact group labels. A multigroup omnibus test does not supply directions or pairwise inferences.
Explain each omitted or failed request exactly once in the body, one item per request with its exact reason and evidence,
but do not show file paths, internal IDs, review errors or system messages. Use actual zero-hit counts.
Cite every accepted figure explicitly as Figure N in the text. For each one also put a separate line
[[Figure N]] at its discussion point, followed by a separate short factual caption beginning Figure N.
No other image or external links. Only use accepted numbers. Interpret visual observations cautiously.
If no figures are available do not mention any figure number. Always return the complete revised manuscript."""


def issues_for(text, facts):
    issues = []
    required = {item["figure_id"] for item in facts["figures"]}
    cited = set(re.findall(r"Figure [0-9]+", text))
    if cited != required:
        issues.append(f"Use exactly these figure references: {sorted(required)}")
    for fid in sorted(required):
        if text.count("[[" + fid + "]]") != 1:
            issues.append("Insert a single image marker for " + fid)
    for stat in facts["statistics"]:
        for k in ("n_features_total", "n_features_tested", "n_significant", "n_selected"):
            if k in stat and str(stat[k]) not in text:
                issues.append(f"Check {k}={stat[k]}")
    for annotation in facts["annotations"]:
        for k in ("candidate_rows", "matched_features", "ms2_features", "multiple_candidates"):
            if k in annotation and str(annotation[k]) not in text:
                issues.append(f"Check {k}={annotation[k]}")
    for item in facts["omitted"]:
        if item["reason"] not in text:
            issues.append("Include verbatim: " + item["reason"])
        elif text.count(item["reason"]) > 1:
            issues.append("Explain this omission only once: " + item["request"])
    if facts["figures"] and all(isinstance(f.get("transform"), dict) and not f["transform"].get("ellipse")
                                for f in facts["figures"]):
        if re.search("椭圆|Hotelling", text, re.I):
            issues.append("Rendered figures contain no ellipses. Remove claims about ellipses or Hotelling contours.")
    if re.search(r"置换(?:检验)?(?:结果)?显著|significant permutation", text, re.I):
        issues.append("Remove unsupported permutation claim")
    if re.search(r"!\[|https?://|\x60\x60\x60", text):
        issues.append("Use only Markdown text and the prescribed figure markers")
    return issues


def write_manuscript(client, facts, out, language):
    messages = [{"role": "system", "content": DIRECTIVE},
                {"role": "user", "content": json.dumps({"language": language, "evidence": facts},
                                                       ensure_ascii=False)}]
    history = []
    complete = ""
    for n in range(1, MAX_DRAFTS + 1):
        try:
            text = (client.think_complete(messages, temperature=0, max_tokens=12000) or "").strip()
        except RuntimeError as exc:
            history.append({"attempt": n, "transport": type(exc).__name__})
            continue
        text = sanitize_user_text(text)
        text = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
        issues = issues_for(text, facts)
        if text.startswith("# ") and "## " in text and getattr(client, "last_finish_reason", None) != "length":
            complete = text
        else:
            issues.append("Return all manuscript sections with Markdown headings; response incomplete")
        history.append({"attempt": n, "issues": issues})
        if not issues:
            break
        messages = messages[:2] + [{"role": "assistant", "content": text},
                                   {"role": "user", "content": "\n".join(issues)}]
    (out / "report_review.json").write_text(json.dumps(history, ensure_ascii=False, indent=2))
    if not complete:
        raise ValueError("No complete model manuscript was returned")
    for figure in facts["figures"]:
        fid = figure["figure_id"]
        marker = "[[" + fid + "]]"
        image = f"![{fid}]({figure['rel']})"
        if marker in complete:
            complete = complete.replace(marker, "\n\n" + image + "\n\n", 1).replace(marker, "")
        else:
            complete += "\n\n" + image
    return complete, history


def deliver(client, facts, figures, out, language, publication):
    from agent_c.pdf_export import markdown_to_pdf
    from agent_c.runtime_publication import export_publication

    manifest_file = out / "agent_c_manifest.json"
    report = {}
    manifest = {"status": "failed", "manifest": str(manifest_file), "figures": figures,
                "n_rendered": len(figures), "n_incomplete": len(facts["failed"]),
                "n_not_applicable": len(facts["omitted"]), "not_applicable_figures": facts["omitted"],
                "incomplete_figures": facts["failed"], "report_layout": "manuscript", "report": report,
                "model": getattr(client, "model", None)}
    checklist = {"rendered": facts["figures"], "omitted": facts["omitted"], "failed": facts["failed"]}
    (out / "figure_checklist.json").write_text(json.dumps(checklist, ensure_ascii=False, indent=2))
    manifest["figure_checklist_md"] = "\n".join(
        [f"- {f['figure_id']} · {f['title']}" for f in figures] +
        [f"- {f['request']} · {f['reason']}" for f in facts["omitted"]] +
        [f"- {f['title']} · {f['status']}" for f in facts["failed"]])
    try:
        markdown, history = write_manuscript(client, facts, out, language)
        md = out / "final_report.md"
        md.write_text(markdown + "\n", encoding="utf-8")
        report.update(markdown=str(md), attempts=len(history), facts=str(out / "report_facts.json"))
        pdf = markdown_to_pdf(markdown, out / "final_report.pdf", resource_dir=out,
                              results_dir=out, use_sidecars=False, manuscript_style=True, language=language)
        report["pdf"] = str(pdf)
        if publication and figures:
            manifest["publication"] = export_publication(figures, out, language=language)
        if figures:
            manifest["status"] = "partial" if facts["failed"] else "ok"
    finally:
        (out / "audit_report.md").write_text(
            "# Agent C evidence\n\n```json\n" + json.dumps(facts, ensure_ascii=False, indent=2) + "\n```\n",
            encoding="utf-8")
        manifest_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
