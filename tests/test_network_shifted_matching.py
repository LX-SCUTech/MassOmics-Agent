"""Compatibility and opt-in shifted-fragment matching at helper and output boundaries."""

import ast
import inspect
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src.tools import GNPS
from src.tools import step12_molecular_networking as fbmn
from src.tools._shared import _compute_all_vs_all_similarity


def _spectrum(feature_id, precursor, masses, intensities=None):
    intensities = np.ones(len(masses)) if intensities is None else np.array(intensities)
    norm = np.linalg.norm(intensities)
    return {
        "feature_id": feature_id,
        "precursor_mz": precursor,
        "mz_array": np.array(masses, dtype=float),
        "intensity_array": intensities / norm if norm else intensities,
    }


def test_default_cosine_values_and_edge_schema_are_unchanged():
    spectra = [_spectrum("A", 100, [40, 70]), _spectrum("B", 101, [40, 71])]
    expected = [{
        "source": "A", "target": "B", "cosine": 0.5,
        "matched_peaks": 1, "precursor_delta_ppm": 10000.0,
    }]
    assert _compute_all_vs_all_similarity(spectra, 0.01, 5) == expected
    assert _compute_all_vs_all_similarity(
        spectra, 0.01, 50000, allow_shifted_fragment_matching=False,
    ) == expected


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("masses", [[41, 71], [40, 71]])
def test_shifted_and_direct_fragments_can_match_together(reverse, masses):
    spectra = [_spectrum("A", 100, [40, 70]), _spectrum("B", 101, masses)]
    if reverse:
        spectra.reverse()
    edges = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )
    assert edges[0]["cosine"] == 1.0
    assert edges[0]["matched_peaks"] == 2


@pytest.mark.parametrize("reverse", [False, True])
def test_competing_direct_and_shifted_matches_use_peak_product_order(reverse):
    spectra = [
        _spectrum("A", 100, [50, 51], [0.6, 0.8]),
        _spectrum("B", 101, [51]),
    ]
    if reverse:
        spectra.reverse()
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["cosine"] == 0.8
    assert edge["matched_peaks"] == 1


def test_overlapping_direct_and_shifted_candidates_are_not_counted_twice():
    spectra = [_spectrum("A", 100, [50]), _spectrum("B", 100.005, [50])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.02, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["cosine"] == 1.0
    assert edge["matched_peaks"] == 1


@pytest.mark.parametrize("precursor", [None, 0, -1, float("nan"), float("inf")])
def test_unusable_precursor_keeps_only_direct_matching(precursor):
    spectra = [_spectrum("A", 100, [40, 70]), _spectrum("B", precursor, [40, 71])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["cosine"] == 0.5
    assert edge["matched_peaks"] == 1


@pytest.mark.parametrize("offset, matched", [(0.005, 1), (0.04, 0)])
def test_shifted_matches_still_require_fragment_tolerance(offset, matched):
    spectra = [_spectrum("A", 100, [50]), _spectrum("B", 101, [51 + offset])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["matched_peaks"] == matched
    assert edge["cosine"] == float(matched)


def test_empty_fragment_array_is_safe_in_shifted_mode():
    spectra = [_spectrum("A", 100, []), _spectrum("B", 101, [51])]
    edge = _compute_all_vs_all_similarity(
        spectra, 0.01, 5, allow_shifted_fragment_matching=True,
    )[0]
    assert edge["cosine"] == 0.0
    assert edge["matched_peaks"] == 0


@pytest.mark.parametrize("tool", ["gnps", "fbmn"])
@pytest.mark.parametrize("options, expected_edges", [
    ({"precursor_tol_da": 2.0}, 0),
    ({"precursor_tol_da": 2.0, "allow_shifted_fragment_matching": False}, 0),
    ({"precursor_tol_da": 2.0, "allow_shifted_fragment_matching": True}, 1),
    ({"precursor_tol_da": 0.02, "allow_shifted_fragment_matching": True}, 1),
    ({"max_precursor_shift": 0.02, "allow_shifted_fragment_matching": True}, 0),
    ({"precursor_tol_da": 0.0, "allow_shifted_fragment_matching": True}, 1),
])
def test_network_outputs_keep_precursor_filter_independent(
    tmp_path, monkeypatch, tool, options, expected_edges,
):
    mgf_path = tmp_path / "spectra.mgf"
    mgf_path.write_text(
        "BEGIN IONS\nTITLE=A\nPEPMASS=100\nRTINSECONDS=100\nCHARGE=1+\n"
        "40 100\n70 100\nEND IONS\n"
        "BEGIN IONS\nTITLE=B\nPEPMASS=101\nRTINSECONDS=100\nCHARGE=1+\n"
        "40 100\n71 100\nEND IONS\n",
        encoding="utf-8",
    )
    output_dir = tmp_path / "network"
    params = dict(
        input_mgf=str(mgf_path), output_dir=str(output_dir),
        min_cosine=0.9, min_matched_peaks=2, **options,
    )
    if tool == "gnps":
        monkeypatch.setattr(GNPS, "generate_network_figures", lambda **kwargs: None)
        GNPS.molecular_networking_gnps_impl(**params)
        prefix = "network"
    else:
        monkeypatch.setattr(fbmn, "generate_network_figures", lambda **kwargs: None)
        feature_table = tmp_path / "features.csv"
        feature_table.write_text(
            "feature_id,sample1,sample2,sample3\nA,1,2,3\nB,2,4,6\n",
            encoding="utf-8",
        )
        fbmn.molecular_networking_fbmn_impl(input_feature_table=str(feature_table), **params)
        prefix = "fbmn"
    edges = pd.read_csv(output_dir / f"{prefix}_edges.csv")
    assert len(edges) == expected_edges
    expected_columns = ["source", "target", "cosine", "matched_peaks", "precursor_delta_ppm"]
    if tool == "fbmn":
        expected_columns += ["pearson_r", "precursor_delta_da"]
    assert list(edges.columns) == expected_columns
    if expected_edges:
        assert edges.iloc[0]["cosine"] == 1.0
        assert edges.iloc[0]["matched_peaks"] == 2
    nodes = pd.read_csv(output_dir / f"{prefix}_nodes.csv")
    assert set(nodes["feature_id"]) == {"A", "B"}
    summary = (output_dir / f"{prefix}_summary.txt").read_text(encoding="utf-8")
    assert "allow_shifted_fragment_matching" in summary


@pytest.mark.parametrize("tool, implementation", [
    ("gnps", GNPS.molecular_networking_gnps_impl),
    ("fbmn", fbmn.molecular_networking_fbmn_impl),
])
def test_existing_mcp_wrapper_signature_and_forwarding_stay_compatible(tool, implementation):
    server_path = Path(__file__).resolve().parents[1] / "src/mcp_server/registrations/compatibility.py"
    tree = ast.parse(server_path.read_text(encoding="utf-8"))
    wrapper = next(
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == f"molecular_networking_{tool}_tool"
    )
    signature = inspect.signature(implementation)
    wrapper_params = [argument.arg for argument in wrapper.args.args]
    assert list(signature.parameters)[:len(wrapper_params)] == wrapper_params
    for name, default in zip(wrapper_params[-len(wrapper.args.defaults):], wrapper.args.defaults):
        assert signature.parameters[name].default == ast.literal_eval(default)
    call = next(
        node for node in ast.walk(wrapper)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == implementation.__name__
    )
    assert {keyword.arg for keyword in call.keywords} == set(wrapper_params)
    assert signature.parameters["allow_shifted_fragment_matching"].default is False
