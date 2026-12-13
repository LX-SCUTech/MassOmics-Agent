"""Web reads the verified snapshot created by the shared runner."""
import json
from pathlib import Path

from agent_c.analysis_facts import write_snapshot as write_report_facts


def collect_report_facts(*, results_dir, **kwargs):
    root = Path(results_dir)
    path = root / "report_facts.json"
    if not path.is_file():
        path = root / "agent_c_output/report_facts.json"
    facts = json.loads(path.read_text(encoding="utf-8"))
    if facts.get("schema_version") != 2:
        raise ValueError("Expected Agent C scientific snapshot v2")
    return facts
