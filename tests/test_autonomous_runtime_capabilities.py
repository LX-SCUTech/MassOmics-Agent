from plan.runtime_capabilities import inspect_tool


def test_metnormalizer_observed_loadability_uses_production_library_resolution(monkeypatch):
    from types import SimpleNamespace
    from src.tools import _shared
    from plan import runtime_capabilities as runtime
    calls = []
    monkeypatch.setattr(_shared, '_find_rscript', lambda: '/fixture/Rscript')
    monkeypatch.setattr(_shared, '_r_libpaths_prefix', lambda: '.libPaths(c("/fixture/rlib",.libPaths()))')
    def run(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=0, stdout='1.3.2', stderr='')
    monkeypatch.setattr(runtime, '_run_metnormalizer_load_probe', run, raising=False)
    if hasattr(runtime, '_metnormalizer_loadability'):
        runtime._metnormalizer_loadability.cache_clear()
    result = inspect_tool('MetNormalizer')
    assert result.status == 'available'
    assert result.backend == 'R/MetNormalizer'
    assert result.executable == '/fixture/Rscript'
    assert any('not executed' in r for r in result.reasons)
    inspect_tool('MetNormalizer')
    assert len(calls) == 1
    assert '/fixture/rlib' in calls[0][0][-1]
    assert calls[0][1]['timeout'] <= 15


def test_metnormalizer_load_probe_timeout_is_unknown_not_success(monkeypatch):
    from subprocess import TimeoutExpired
    from plan import runtime_capabilities as runtime
    runtime._metnormalizer_loadability.cache_clear()
    def timeout(command, **kwargs):
        raise TimeoutExpired(command, kwargs['timeout'])
    monkeypatch.setattr(runtime, '_run_metnormalizer_load_probe', timeout)
    status, reasons = runtime._metnormalizer_loadability('/fixture/timeout-Rscript', 'fixture-prefix')
    assert status == 'unknown'
    assert any('not executed' in reason for reason in reasons)



def test_absent_conversion_dependencies_are_unavailable(monkeypatch):
    monkeypatch.setattr("src.platform_utils.resolve_msconvert", lambda: None)
    monkeypatch.setattr("plan.runtime_capabilities.shutil.which", lambda name: None)
    assert inspect_tool("msconvert").status == "unavailable"


def test_docker_binary_is_not_vendor_reader_proof(monkeypatch):
    monkeypatch.setattr("src.platform_utils.resolve_msconvert", lambda: None)
    monkeypatch.setattr("plan.runtime_capabilities.shutil.which", lambda name: "/docker" if name == "docker" else None)
    assert inspect_tool("msconvert").status == "unknown"


def test_missing_explicit_mzuser_blocks_candidate(monkeypatch):
    monkeypatch.setattr("plan.runtime_capabilities.shutil.which", lambda name: "/mzmine")
    assert inspect_tool("MZmine", mzmine_user="/missing/user").status == "unavailable"


def test_unknown_backend_is_not_claimed_available():
    assert inspect_tool("unregistered-new-backend").status == "unknown"


def test_new_plan_cannot_send_missing_dependency_to_executor(monkeypatch):
    import pytest
    from src.massomics_adapter import adapt_massomics_plan
    from plan.tool_decisions import refresh_tool_decisions
    plan = {"goal": "convert", "tool_selection_version": 1, "steps": [{
        "step_number": 1, "stage": "data_conversion", "tools": ["msconvert"],
        "description": "convert observed RAW", "input_filename": "raw", "output_filename": "mzml"}]}
    refresh_tool_decisions(plan)
    plan["method_trace"]["tool_decisions"][0].update(
        decision_reason="Candidate requires supported input and vendor conversion", evidence_sufficiency="limited")
    monkeypatch.setattr("src.platform_utils.resolve_msconvert", lambda: None)
    monkeypatch.setattr("plan.runtime_capabilities.shutil.which", lambda name: None)
    with pytest.raises(ValueError, match="运行条件"):
        adapt_massomics_plan(plan, data_path="/raw", registry={
            "convert_raw_to_mzml_msconvert": {"params": {}, "required": []}})
