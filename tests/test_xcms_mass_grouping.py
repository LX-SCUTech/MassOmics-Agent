"""XCMS actual PeakDensity mass-tolerance contract tests.

xcms 4.4 ``PeakDensityParam()`` defaults to ``binSize = 0.25`` (Da) and ``ppm = 0``.
The three mzML pipelines previously forwarded neither, so detected peaks were merged
with a flat ~0.25 Da window (hundreds of ppm at low m/z). These tests pin the repair:

* ``group_ppm`` defaults to the actual requested centWave ppm; ``group_bin_size``
  defaults to a value derived inside R from the smallest actually detected positive m/z;
* explicit ``group_ppm=0`` with no bin selects the legacy 0.25 Da bin; an explicit
  strictly positive bin is forwarded unchanged;
* boolean / zero / negative / non-finite inputs are rejected before any R subprocess;
* all four ``PeakDensityParam`` calls (three pipelines, loess hook + final) receive the
  resolved ``binSize``/``ppm``;
* the R side writes a target-free per-feature mass audit and a requested/effective/
  source parameter table, which Python folds into ``grouping_audit.json`` and the
  provenance ``processing_audit.json`` without reporting a requested value as observed.

No R is executed here (subprocess is intercepted). The real R behaviour is verified
separately by the coordinator's fixed-profile run.
"""

import ast
import inspect
import json
import re
import subprocess
import types
from pathlib import Path

import pytest

from src.tools.XCMS import (
    _GROUP_MASS_R_HELPERS,
    _resolve_group_mass_request,
    data_preprocessing_xcms_impl,
    peak_alignment_xcms_loess_peakgroups_impl,
    peak_alignment_xcms_obiwarp_impl,
)

# (label, implementation, number of PeakDensityParam calls in the generated script)
_PIPELINES = [
    ("preprocessing", data_preprocessing_xcms_impl, 1),
    ("obiwarp", peak_alignment_xcms_obiwarp_impl, 1),
    ("loess_peakgroups", peak_alignment_xcms_loess_peakgroups_impl, 2),
]

_FORBIDDEN_TOKENS = ("Tyr", "Phe", "Lys", "920", "H4", "paper", "answer")


def _mass_parameters_csv(effective_ppm="10", effective_bin="0.0005",
                         ppm_source="inherited_centwave_ppm",
                         bin_source="derived_from_min_detected_mz",
                         requested_ppm="", requested_bin=""):
    """Minimal stand-in for the R-written ``group_mass_parameters.csv``."""
    return (
        "parameter,requested,effective,source\n"
        f"group_ppm,{requested_ppm},{effective_ppm},{ppm_source}\n"
        f"group_bin_size,{requested_bin},{effective_bin},{bin_source}\n"
    )


def _capture(monkeypatch, tmp_path, impl, *, mass_parameters_csv=None, **overrides):
    """Run a pipeline with subprocess.run mocked and return the captured artifacts."""
    captured: dict = {}

    class _FakeRun:
        def __call__(self, argv, **kwargs):
            captured["argv"] = argv
            with open(argv[1], encoding="utf-8") as handle:
                captured["script"] = handle.read()
            root = Path(re.search(
                r'^output_dir <- "([^"]+)"', captured["script"], re.M).group(1))
            (root / "_provenance").mkdir(parents=True, exist_ok=True)
            (root / "feature_table.csv").write_text(
                "feature_id,mz,rt_med,S1,S2\nF1,100,10,1000,1100\n", encoding="utf-8")
            (root / "_provenance" / "feature_measurement_state.csv").write_text(
                "feature_id,S1,S2\nF1,detected,detected\n", encoding="utf-8")
            if mass_parameters_csv is not None:
                (root / "group_mass_parameters.csv").write_text(
                    mass_parameters_csv, encoding="utf-8")
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", _FakeRun())
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    params = {"input_dir": str(tmp_path / "input"), "output_dir": str(tmp_path / "out")}
    params.update(overrides)
    impl(**params)
    assert "script" in captured, "subprocess.run was not reached; no R script captured"
    return captured


class _ForbiddenRun:
    def __init__(self):
        self.called = False

    def __call__(self, *args, **kwargs):
        self.called = True
        raise AssertionError("R must not run when mass-tolerance validation fails")


# ============================= parameter contract =============================


def test_new_parameters_are_appended_and_bin_size_is_untouched():
    """API back-compat: the new params are appended; Obiwarp ``bin_size`` is separate."""
    for impl in (data_preprocessing_xcms_impl, peak_alignment_xcms_obiwarp_impl,
                 peak_alignment_xcms_loess_peakgroups_impl):
        names = list(inspect.signature(impl).parameters)
        assert names[-2:] == ["group_bin_size", "group_ppm"], names
        if impl is not peak_alignment_xcms_loess_peakgroups_impl:
            assert "bin_size" in names


def test_default_group_ppm_inherits_centwave_ppm_and_derives_bin():
    resolved = _resolve_group_mass_request(12.5, None, None)
    assert resolved["requested_group_ppm"] is None
    assert resolved["effective_group_ppm"] == 12.5
    assert resolved["effective_group_ppm_source"] == "inherited_centwave_ppm"
    assert resolved["requested_group_bin_size"] is None
    # The bin is unknown before R; it is derived there from the real detected m/z.
    assert resolved["effective_group_bin_size"] is None
    assert resolved["effective_group_bin_size_source"] == "derived_from_min_detected_mz"


def test_explicit_zero_group_ppm_selects_legacy_bin():
    resolved = _resolve_group_mass_request(10, 0, None)
    assert resolved["effective_group_ppm"] == 0.0
    assert resolved["effective_group_ppm_source"] == "explicit_group_ppm"
    assert resolved["effective_group_bin_size"] == 0.25
    assert resolved["effective_group_bin_size_source"] == "legacy_bin_size_default"


def test_explicit_positive_bin_is_accepted():
    resolved = _resolve_group_mass_request(10, None, 0.005)
    assert resolved["requested_group_bin_size"] == 0.005
    assert resolved["effective_group_bin_size"] == 0.005
    assert resolved["effective_group_bin_size_source"] == "explicit_group_bin_size"
    # The ppm term still inherits the requested centWave accuracy.
    assert resolved["effective_group_ppm"] == 10


@pytest.mark.parametrize("kwargs", [
    {"group_bin_size": 0},
    {"group_bin_size": -0.1},
    {"group_bin_size": float("nan")},
    {"group_bin_size": float("inf")},
    {"group_bin_size": True},
    {"group_bin_size": "0.1"},
    {"group_ppm": -1},
    {"group_ppm": float("nan")},
    {"group_ppm": float("inf")},
    {"group_ppm": True},
])
def test_invalid_mass_parameters_rejected_before_r(tmp_path, monkeypatch, kwargs):
    forbidden = _ForbiddenRun()
    monkeypatch.setattr(subprocess, "run", forbidden)
    monkeypatch.setattr("src.tools.XCMS._get_rscript", lambda: "/fake/Rscript")
    with pytest.raises(ValueError):
        data_preprocessing_xcms_impl(
            input_dir=str(tmp_path / "input"), output_dir=str(tmp_path / "out"), **kwargs)
    assert forbidden.called is False


def test_zero_bin_with_zero_ppm_is_rejected():
    with pytest.raises(ValueError, match="group_bin_size"):
        _resolve_group_mass_request(10, 0, 0)


# ============================= generated R wiring =============================


@pytest.mark.parametrize("label,impl,pdp_count", _PIPELINES)
def test_all_pdp_calls_receive_resolved_mass_parameters(
        tmp_path, monkeypatch, label, impl, pdp_count):
    captured = _capture(monkeypatch, tmp_path, impl, ppm=11.5)
    script = captured["script"]
    # Count real call sites (a comment may mention ``PeakDensityParam()``).
    assert script.count("PeakDensityParam(\n") == pdp_count
    assert script.count("binSize = groupBinSize") == pdp_count
    assert len(re.findall(r"(?m)^    ppm = groupPpm$", script)) == pdp_count
    assert "groupBinSize <- group_mass$binSize" in script
    assert "groupPpm <- group_mass$ppm" in script
    assert "groupPpmRequested <- NA_real_" in script
    assert "groupBinSizeRequested <- NA_real_" in script


def test_loess_hook_and_final_grouping_both_wired(tmp_path, monkeypatch):
    captured = _capture(monkeypatch, tmp_path, peak_alignment_xcms_loess_peakgroups_impl)
    script = captured["script"]
    hook = script.index("pdp_hook <- PeakDensityParam(")
    final = script.index("pdp_final <- PeakDensityParam(")
    for start in (hook, final):
        block = script[start:script.index(")", start)]
        assert "binSize = groupBinSize" in block
        assert "ppm = groupPpm" in block


def test_default_bin_is_derived_inside_r_from_detected_mz(tmp_path, monkeypatch):
    captured = _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl)
    script = captured["script"]
    assert 'detected_mz = cp_mat[, "mz"]' in script
    assert "min_detected_mz * effective_ppm / 1e6" in script
    assert "derived_from_min_detected_mz" in script
    # A strictly positive floor is kept before PeakDensityParam ever sees a bin.
    assert "effective_bin <= 0" in script


def test_explicit_legacy_and_bin_values_flow_into_r(tmp_path, monkeypatch):
    legacy = _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl, group_ppm=0)
    assert "groupPpmRequested <- 0.0" in legacy["script"]
    assert "groupBinSizeRequested <- NA_real_" in legacy["script"]

    explicit = _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl,
                        group_bin_size=0.005)
    assert "groupBinSizeRequested <- 0.005" in explicit["script"]


def test_obiwarp_bin_size_is_independent_of_group_bin_size(tmp_path, monkeypatch):
    """The Obiwarp alignment bin must not be repurposed as the grouping bin."""
    captured = _capture(monkeypatch, tmp_path, peak_alignment_xcms_obiwarp_impl,
                        bin_size=0.7, group_bin_size=0.003)
    script = captured["script"]
    assert "binSize <- 0.7" in script
    assert "binSize = binSize" in script  # ObiwarpParam still uses the alignment bin
    assert "groupBinSizeRequested <- 0.003" in script
    assert "binSize = groupBinSize" in script


def test_requested_values_are_recorded_in_grouping_audit(tmp_path, monkeypatch):
    _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl,
             ppm=12.0, group_ppm=8.0, group_bin_size=0.02)
    audit = json.loads((tmp_path / "out" / "grouping_audit.json").read_text(encoding="utf-8"))
    mass = audit["mass_grouping"]
    assert mass["requested"] == {"group_ppm": 8.0, "group_bin_size": 0.02}
    assert mass["resolved"]["group_ppm"] == 8.0
    assert mass["resolved"]["group_bin_size"] == 0.02
    assert mass["resolved"]["group_bin_size_source"] == "explicit_group_bin_size"
    assert mass["centwave_ppm"] == 12.0


def test_requested_is_not_reported_as_actual_without_r_artifact(tmp_path, monkeypatch):
    _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl, group_bin_size=0.02)
    audit = json.loads((tmp_path / "out" / "grouping_audit.json").read_text(encoding="utf-8"))
    assert audit["mass_grouping"]["actual"] is None


# ============================= audit artifacts =============================


def test_actual_mass_parameters_folded_into_grouping_and_processing_audits(
        tmp_path, monkeypatch):
    csv = _mass_parameters_csv(
        effective_ppm="10", effective_bin="0.00042",
        ppm_source="inherited_centwave_ppm", bin_source="derived_from_min_detected_mz")
    _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl,
             mass_parameters_csv=csv)

    audit = json.loads((tmp_path / "out" / "grouping_audit.json").read_text(encoding="utf-8"))
    actual = audit["mass_grouping"]["actual"]
    assert actual["group_ppm"]["effective"] == 10.0
    assert actual["group_ppm"]["source"] == "inherited_centwave_ppm"
    assert actual["group_bin_size"]["effective"] == pytest.approx(0.00042)
    assert actual["group_bin_size"]["source"] == "derived_from_min_detected_mz"
    assert actual["group_bin_size"]["requested"] is None

    processing = json.loads(
        (tmp_path / "out" / "_provenance" / "processing_audit.json").read_text(
            encoding="utf-8"))
    operation = processing["operations"][0]
    assert operation["xcms_group_mass_parameters"]["group_bin_size"]["effective"] == \
        pytest.approx(0.00042)
    assert operation["group_mass_parameters_path"].endswith("group_mass_parameters.csv")

    from agent_c.report_insights import collect_execution_method_facts
    from src.mcp_server.server import _format_tool_result
    from plan.diagnostic import build_scientific_diagnostic

    output = tmp_path / "out"
    facts = collect_execution_method_facts(output)
    assert facts["actual"]["group_ppm"]["value"] == 10
    assert facts["actual"]["group_bin_size"]["value"] == pytest.approx(.00042)
    (output / "feature_group_mass_audit.csv").write_text(
        "feature_id,n_detected_members,mz_span_ppm_detected\nF1,2,1.5\n", encoding="utf-8")
    payload = json.loads(_format_tool_result("data_preprocessing_xcms", [str(output)]))
    observed = payload["metrics"]["mass_grouping"]
    assert observed["status"] == "observed"
    assert observed["value"]["member_span_ppm"]["median"] == 1.5
    diagnostic = build_scientific_diagnostic(
        run_id="mass_evidence", phase_id="extract",
        execution_summary={"tool_usage": [{"metrics": {"mass_grouping": observed}}]},
    )
    assert diagnostic["quality_facts"]["mass_grouping"] == observed


def test_r_script_writes_target_free_mass_audits(tmp_path, monkeypatch):
    captured = _capture(monkeypatch, tmp_path, data_preprocessing_xcms_impl)
    script = captured["script"]
    assert "group_mass_parameters.csv" in script
    assert "feature_group_mass_audit.csv" in script
    assert "write_feature_group_mass_audit(xdata, output_dir, groupBinSize, groupPpm)" in script
    # The per-feature audit is derived from the final correspondence, detected only.
    fill_idx = script.index("fillChromPeaks(xdata, param = ChromPeakAreaParam())")
    audit_idx = script.index("write_feature_group_mass_audit(")
    assert fill_idx < audit_idx
    assert 'is_filled' in script
    for token in _FORBIDDEN_TOKENS:
        assert token not in script, f"forbidden token {token!r} leaked into the R script"


def test_r_helper_audit_fields_and_no_encoded_target():
    helper = _GROUP_MASS_R_HELPERS
    assert "n_group_members" in helper
    assert "n_detected_members" in helper
    assert "mz_span_detected" in helper
    assert "mz_span_ppm_detected" in helper
    assert "group_bin_size_effective" in helper
    assert "requested" in helper and "effective" in helper and "source" in helper
    for token in _FORBIDDEN_TOKENS:
        assert token not in helper, f"forbidden token {token!r} leaked into the R helper"


def test_xcms_source_parses_as_valid_ast():
    source_path = Path(__file__).resolve().parents[1] / "src" / "tools" / "XCMS.py"
    ast.parse(source_path.read_text(encoding="utf-8"))
