"""Present verified observations without rediscovering upstream data."""
import json

from .report_data_collector import collect_report_facts


def design_audit(*, results_dir, **kwargs):
    return collect_report_facts(results_dir=results_dir)


def design_fact_text(audit):
    return audit.get("objective", "")


def audit_report_facts(facts):
    issues = []
    if facts.get("schema_version") != 2:
        issues.append({"severity": "major", "code": "invalid_snapshot"})
    return {"issues": issues, "blocking": bool(issues)}


def load_boundaries(root, kv=None):
    facts = collect_report_facts(results_dir=root)
    return {key: facts[key] for key in ("annotations", "pathways")}


def _display(key):
    def render(facts, *, zh=True):
        return "\n".join(json.dumps(row, ensure_ascii=False) for row in facts.get(key, []))
    return render


format_execution_markdown = _display("calls")
format_annotation_markdown = _display("annotations")
format_pathway_markdown = _display("pathways")
format_validation_markdown = _display("models")
format_quality_markdown = _display("quality")
