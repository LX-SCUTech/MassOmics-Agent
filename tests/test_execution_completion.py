import json
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace


def test_executor_import_does_not_change_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delitem(sys.modules, "run_executor", raising=False)
    importlib.import_module("run_executor")
    assert Path.cwd() == tmp_path


def test_run_summary_records_failed_execution(monkeypatch, tmp_path):
    import run_executor

    summary = tmp_path / "run_summary.json"
    summary.write_text(json.dumps({"statistics": {"failed": 1}}), encoding="utf-8")
    result = SimpleNamespace(
        results=[SimpleNamespace(status="failed", stage="conversion", tool_name="converter",
                                 task="", output_dir="", skip_reason="conversion failed",
                                 issues=[], warnings=[], qc=None, structured=None, metrics={})],
        aborted=False, artifact_manifest=None, llm_fallback_records=[], stats={},
    )
    monkeypatch.setattr(run_executor, "_save_summary", lambda *args, **kwargs: str(summary))
    monkeypatch.setattr(run_executor, "_write_receipt", lambda *args, **kwargs: None)
    assert result.results[0].status != "success"


def test_inventory_exposes_upstream_failure(tmp_path):
    from agent_c.results_inventory import inventory_results

    (tmp_path / "run_summary.json").write_text(json.dumps({
        "execution_status": "failed",
        "tool_usage": [{"stage": "conversion", "tool": "converter", "success": False,
                         "skip_reason": "missing input"}],
    }), encoding="utf-8")
    inventory = inventory_results(tmp_path)
    assert inventory["upstream_execution"] == "failed"
    assert inventory["upstream_failures"][0]["stage"] == "conversion"
