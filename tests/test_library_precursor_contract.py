import asyncio
import inspect
import math

import pytest

from src.tools.step10_library_matching import _precursor_filtered, _Spectrum


@pytest.mark.parametrize("missing", [None, math.nan, math.inf, 0.0, -1.0])
def test_explicit_precursor_constraint_excludes_unverifiable_records(missing):
    known = _Spectrum("query", 123.45, [(55.05, 100)])
    unknown = _Spectrum("reference", missing, [(55.05, 100)])
    assert _precursor_filtered(known, unknown, 0.02)
    assert _precursor_filtered(unknown, known, 0.02)
    assert not _precursor_filtered(known, unknown, None)


@pytest.mark.parametrize("options,expected_precursor", [({}, 0.02), ({"precursor_mz_tol_da": None}, None)])
def test_registered_cosine_defaults_reach_implementation(monkeypatch, tmp_path, options, expected_precursor):
    from src.mcp_server import server
    from src.mcp_server.registrations import compatibility
    from src.tools.step10_library_matching import library_match_cosine_impl

    captured = {}
    monkeypatch.setattr(compatibility, "library_match_cosine_impl", lambda **kwargs: captured.update(kwargs))
    monkeypatch.setattr(compatibility, "_format_tool_result", lambda *args: {"success": True})
    registered = server.mcp._tool_manager._tools["library_match_cosine"]
    schema = registered.parameters["properties"]
    defaults = inspect.signature(library_match_cosine_impl).parameters
    for name in ("mz_tol_da", "intensity_power", "precursor_mz_tol_da", "top_k"):
        assert schema[name]["default"] == defaults[name].default

    asyncio.run(registered.fn(input_dir=str(tmp_path), output_dir=str(tmp_path / "out"), **options))

    assert captured["mz_tol_da"] == 0.02
    assert captured["intensity_power"] == 0.5
    assert captured["precursor_mz_tol_da"] == expected_precursor


_MATCHER_IMPLS = [
    "library_match_cosine_impl",
    "library_match_jaccard_impl",
    "library_match_spectral_entropy_impl",
    "library_match_spec2vec_impl",
    "library_match_ms2deepscore_impl",
    "library_match_blink_impl",
    "library_match_msbert_impl",
]


@pytest.mark.parametrize("impl_name", _MATCHER_IMPLS)
def test_mass_policy_defaults_stay_legacy_compatible(impl_name):
    """旧 API 未声明时保持 legacy_da + ppm None；新增标量不改变旧数值分支。"""
    import src.tools.step10_library_matching as step10

    parameters = inspect.signature(getattr(step10, impl_name)).parameters
    assert parameters["precursor_mass_policy"].default == "legacy_da"
    assert parameters["precursor_ppm_tolerance"].default is None
    assert parameters["precursor_mass_parameter_source"].default == ""


@pytest.mark.parametrize("impl_name", _MATCHER_IMPLS)
def test_mass_policy_scalars_are_passed_through_to_engine(impl_name):
    """每个共享 matcher impl 都必须把政策标量透传给公共引擎。"""
    import src.tools.step10_library_matching as step10

    source = inspect.getsource(getattr(step10, impl_name))
    assert "precursor_mass_policy=precursor_mass_policy" in source
    assert "precursor_ppm_tolerance=precursor_ppm_tolerance" in source


def test_invalid_mass_policy_rejected_before_io(tmp_path):
    from src.tools.step10_library_matching import library_match_cosine_impl

    with pytest.raises(ValueError):
        library_match_cosine_impl(
            str(tmp_path), str(tmp_path / "out"), precursor_mass_policy="theoretical_ppm"
        )


@pytest.mark.parametrize("bad", [None, 0, -1, 1e6, float("nan"), float("inf"), True])
def test_theoretical_policy_requires_finite_positive_ppm(tmp_path, bad):
    from src.tools.step10_library_matching import library_match_cosine_impl

    with pytest.raises(ValueError):
        library_match_cosine_impl(
            str(tmp_path),
            str(tmp_path / "out"),
            precursor_mass_policy="theoretical",
            precursor_ppm_tolerance=bad,
        )


def test_spectrum_appended_metadata_keeps_positional_construction():
    spectrum = _Spectrum("q", 100.0, [(50.0, 1.0)])
    assert spectrum.adduct == ""
    assert spectrum.charge == ""
    assert spectrum.precursor_mz_text == ""
