"""Both scientific heatmap entries must respect their own producer's transform.

Small canonical inputs only: no API, R, model fitting, or author-data writes.
The existing no-audit route defaults are explicit compatibility cases; these
tests do not introduce a fallback reader or a new display-transform feature.
"""
import hashlib
import json

import numpy as np
import pandas as pd
import pytest

from agent_c.scientific_plot_data import (
    ViewError,
    prepare_generic_heatmap_view,
    prepare_scientific_views,
)


def _fixture(root, producer_transform):
    canonical = root / "_canonical_inputs"
    canonical.mkdir()
    raw = pd.DataFrame({"S1": [1., 2.], "S2": [3., 7.],
                        "S3": [15., 4.], "S4": [31., 19.]}, index=["f1", "f2"])
    raw.index.name = "feature_id"
    raw.to_csv(canonical / "statistical_input_features.csv")
    selected = pd.DataFrame({"feature_id": ["f1", "f2"], "VIP": [2., 3.]})
    selected.to_csv(root / "statistical_analysis_simca_differential.csv", index=False)
    selected.to_csv(root / "vip_selected_features.csv", index=False)
    pd.DataFrame({"Sample": ["S1", "S2", "S3", "S4"],
                  "Group": ["CTRL", "HF", "CTRL", "HF"],
                  "SampleType": ["sample"] * 4}).to_csv(root / "metadata.csv", index=False)
    if producer_transform is not None:
        (root / "method_audit.json").write_text(json.dumps({
            "backend": "R/ropls", "transform_method": producer_transform}))
    return raw


def _input_hashes(root):
    return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in root.rglob("*") if path.is_file() and "views" not in path.parts}


def _view(route, root, hint):
    config = {"selection": "joint", "annotation_scope": "all_selected",
              "row_label": "feature_id", "row_scale": "none", **hint}
    figure = {"figure_id": "H", "plot_type": "annotated_heatmap", "plot_config_hint": config}
    output = root / "views" / route
    before = _input_hashes(root)
    try:
        if route == "generic":
            result = prepare_generic_heatmap_view(figure, root, output, root / "metadata.csv")
            audit = result["audit"]
            abundance = result["data_files"]["annotated_abundance.csv"]
        else:
            result = prepare_scientific_views({"required_visualization": [figure]}, root, output,
                                              root / "metadata.csv")
            if result["errors"]:
                raise ViewError(result["errors"][0]["reason"])
            data = result["plottable"][0]
            audit = json.loads((output / "scientific_data/1/data_audit.json").read_text())
            abundance = data["data_files"]["annotated_abundance.csv"]
        return pd.read_csv(abundance, index_col=0), audit
    finally:
        assert _input_hashes(root) == before, "heatmap data preparation changed producer inputs"


def _transformed(raw, method):
    return {"none": lambda: raw, "log2p1": lambda: np.log2(raw + 1),
            "log10": lambda: np.log10(raw)}[method]()


@pytest.mark.parametrize("route", ["annotated", "generic"])
@pytest.mark.parametrize("producer_transform", ["none", "log2p1", "log10"])
def test_omitted_display_transform_inherits_exact_producer_once(tmp_path, route, producer_transform):
    raw = _fixture(tmp_path, producer_transform)
    shown, audit = _view(route, tmp_path, {})
    pd.testing.assert_frame_equal(shown, _transformed(raw, producer_transform))
    assert audit["transform"] == producer_transform
    assert audit["producer_transform"] == producer_transform
    assert audit["transform_source"] == "producer_method_audit"
    assert audit["default_origin"] == "producer"


@pytest.mark.parametrize("route", ["annotated", "generic"])
@pytest.mark.parametrize("producer_transform,display_transform", [
    ("none", "log2p1"), ("log2p1", "none"), ("log10", "log2p1"),
])
def test_explicit_display_transform_is_not_overwritten(tmp_path, route, producer_transform, display_transform):
    raw = _fixture(tmp_path, producer_transform)
    shown, audit = _view(route, tmp_path, {"transform": display_transform})
    pd.testing.assert_frame_equal(shown, _transformed(raw, display_transform))
    assert audit["transform"] == display_transform
    assert audit["producer_transform"] == producer_transform
    assert audit["transform_source"] == "explicit"


@pytest.mark.parametrize("route", ["annotated", "generic"])
@pytest.mark.parametrize("declared", ["unknown", "unsupported_transform"])
def test_unknown_or_invalid_producer_does_not_become_invented_log(tmp_path, route, declared):
    raw = _fixture(tmp_path, declared)
    try:
        shown, audit = _view(route, tmp_path, {})
    except ViewError:
        # Existing generic behavior explicitly rejects unsupported declarations.
        return
    # A consumer may keep unknown values as provided, but cannot invent log2p1.
    pd.testing.assert_frame_equal(shown, raw)
    assert audit["transform"] not in {"log2p1", "log10"}


@pytest.mark.parametrize("route,legacy_default", [("annotated", "log2p1"), ("generic", "none")])
def test_no_producer_audit_keeps_existing_route_compatibility(tmp_path, route, legacy_default):
    raw = _fixture(tmp_path, None)
    shown, audit = _view(route, tmp_path, {})
    pd.testing.assert_frame_equal(shown, _transformed(raw, legacy_default))
    assert audit["transform"] == legacy_default
    assert audit["producer_transform"] is None
    assert audit["transform_source"] in {"legacy_default", "default_none"}


@pytest.mark.parametrize("route", ["annotated", "generic"])
@pytest.mark.parametrize("state", ["missing", "loaded", "zero_hits"])
def test_annotation_observation_status_is_shared_without_upgrading_candidates(tmp_path, route, state):
    _fixture(tmp_path, "none")
    annotation = tmp_path / "library_match_fixture_result.csv"
    if state != "missing":
        rows = [{"feature_id": "f1", "score": .9, "match": "candidate label",
                 "chemical_class": "candidate class"}] if state == "loaded" else []
        pd.DataFrame(rows, columns=["feature_id", "score", "match", "chemical_class"]).to_csv(
            annotation, index=False)
    shown, audit = _view(route, tmp_path, {})
    assert shown.shape == (2, 4), "all_selected must retain unannotated rows"
    assert audit["annotation_evidence_status"] == ("unavailable" if state == "missing" else "observed")
    assert audit["annotation_file_status"] == ("annotation_file_missing" if state == "missing" else state)
    if state == "missing":
        assert audit["annotation_file"] == ""
        assert "annotation_source_sha256" not in audit
    else:
        assert audit["annotation_file"] == str(annotation)
        assert audit["annotation_source_sha256"] == hashlib.sha256(annotation.read_bytes()).hexdigest()
