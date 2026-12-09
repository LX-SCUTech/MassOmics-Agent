"""Canonical conversion, diagnostics and shared modules preserve legacy imports."""

import importlib
from pathlib import Path

import pytest


MODULE_PAIRS = (
    ("ProteoWizard", "shared.conversion.proteowizard"),
    ("step1_format_conversion", "shared.conversion.thermo_rawfile_parser"),
    ("lcms_signal_diagnostics", "ms_preprocessing.diagnostics.signal_diagnostics"),
    ("lcms_source_signal_survey", "ms_preprocessing.diagnostics.source_signal_survey"),
    ("reference_library", "shared.reference_library"),
    ("precursor_chemistry", "shared.precursor_chemistry"),
    ("_artifact_resolve", "shared.artifact_resolve"),
    ("_shared", "shared.runtime_helpers"),
    ("step2_peak_detection", "ms_preprocessing.internal_methods.peak_detection"),
    ("step3_redundant_feature_filtering", "ms_preprocessing.internal_methods.redundant_feature_filtering"),
    ("step4_isotope_identification", "ms_preprocessing.internal_methods.isotope_identification"),
    ("step5_peak_alignment", "ms_preprocessing.internal_methods.peak_alignment"),
    ("step6_missing_value_imputation", "shared.preprocessing.imputation"),
    ("step7_batch_effect_correction", "shared.preprocessing.batch_correction"),
    ("feature_matrix_preprocessing", "shared.preprocessing.feature_matrix"),
    ("matrix_normalization", "shared.preprocessing.matrix_normalization"),
    ("step8_statistical_analysis", "statistics.legacy_workflows"),
    ("ropls_plsda", "statistics.supervised._ropls"),
    ("plsda_validation", "statistics.validation._fold_validation"),
    ("step9_differential_feature_extraction", "statistics.differential._legacy_extraction"),
)


@pytest.mark.parametrize("legacy,canonical", MODULE_PAIRS)
def test_shared_legacy_import_is_the_canonical_module(legacy, canonical):
    current = importlib.import_module(f"src.tools.{canonical}")
    old = importlib.import_module(f"src.tools.{legacy}")
    assert old is current
    assert current.__name__ == f"src.tools.{canonical}"
    assert Path(current.__file__).relative_to(Path(__file__).resolve().parents[1]).as_posix() == (
        "src/tools/" + canonical.replace(".", "/") + ".py"
    )


def test_shared_runtime_resources_remain_rooted_at_the_project():
    from src.tools.shared import runtime_helpers

    assert runtime_helpers._PROJECT_ROOT == Path(__file__).resolve().parents[1]


def test_legacy_monkeypatch_uses_the_canonical_global_namespace(monkeypatch):
    legacy = importlib.import_module("src.tools._shared")
    canonical = importlib.import_module("src.tools.shared.runtime_helpers")
    monkeypatch.setattr(legacy, "_PROJECT_ROOT", Path("/test/project"))
    assert canonical._PROJECT_ROOT == Path("/test/project")
