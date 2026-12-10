import json
from pathlib import Path

import pandas as pd
import pytest

from src.artifact_manifest import ArtifactManifest
from src.tools._artifact_resolve import resolve_feature_table_csv, resolve_spectra_mgf


@pytest.mark.parametrize("limit,expected", [(None, 60), ("0", 60), ("10", 10)])
def test_identification_handoff_preserves_all_spectra_unless_limit_is_explicit(
    tmp_path, monkeypatch, capsys, limit, expected
):
    from src.tools._artifact_resolve import count_mgf_spectra, materialize_identification_dir

    if limit is None:
        monkeypatch.delenv("ABC_MAX_ID_SPECTRA", raising=False)
    else:
        monkeypatch.setenv("ABC_MAX_ID_SPECTRA", limit)
    source = tmp_path / "input"
    source.mkdir()
    spectra = source / "spectra.mgf"
    spectra.write_text("".join(
        f"BEGIN IONS\nTITLE=f{i}\nPEPMASS=100.1\n50 10\nEND IONS\n"
        for i in range(60)
    ), encoding="utf-8")
    _feature_table(source / "feature_table.csv")
    dest = tmp_path / "handoff"

    materialize_identification_dir(str(source), str(dest))

    assert count_mgf_spectra(dest / "differential_spectra.mgf") == expected
    assert count_mgf_spectra(spectra) == 60
    note = (dest / "handoff_note.txt").read_text(encoding="utf-8")
    assert "n_spectra=60\n" in note
    assert f"kept={expected}\n" in note
    assert f"truncated={expected < 60}\n" in note
    if expected < 60:
        stdout = capsys.readouterr().out
        assert "截断" in stdout
        assert "使用全量谱" not in stdout


def _feature_table(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("feature_id,mz,rt,S1\nf1,100.1,20.0,10\n", encoding="utf-8")


def test_resolves_supported_peak_table_and_mgf_names(tmp_path):
    _feature_table(tmp_path / "feature_table_filtered_imputed.csv")
    (tmp_path / "differential_spectra.mgf").write_text(
        "BEGIN IONS\nPEPMASS=100.1\nEND IONS\n", encoding="utf-8"
    )

    assert resolve_feature_table_csv(tmp_path).endswith("feature_table_filtered_imputed.csv")
    assert resolve_spectra_mgf(tmp_path).endswith("differential_spectra.mgf")


def test_same_priority_candidates_fail_as_ambiguous(tmp_path):
    _feature_table(tmp_path / "tool_a" / "feature_table.csv")
    _feature_table(tmp_path / "tool_b" / "feature_table.csv")

    with pytest.raises(ValueError, match="歧义"):
        resolve_feature_table_csv(tmp_path)


def test_complete_mzmine_matrix_wins_over_its_paired_quant_view(tmp_path):
    _feature_table(tmp_path / "feature_table_mzmine_full.csv")
    _feature_table(tmp_path / "feature_table_mzmine_full_quant_full.csv")
    assert resolve_feature_table_csv(tmp_path).endswith("feature_table_mzmine_full.csv")


def test_completed_preprocessing_view_wins_over_intermediate_feature_table(tmp_path):
    from src.tools.shared.artifact_resolve import materialize_stats_dir, resolve_feature_table_csv
    from src.measurement_provenance import write_feature_views

    module_dir = tmp_path / "pre_statistics"
    module_dir.mkdir()
    linear = module_dir / "feature_table_linear.csv"
    linear.write_text("feature_id,mz,rt,S1,S2\nf1,100,60,2,4\n")
    (module_dir / "feature_table_filtered_imputed.csv").write_text(
        "feature_id,mz,rt,S1,S2\nf1,100,60,20,40\n")
    write_feature_views(module_dir, [{"view_id": "linear", "kind": "preprocessing_linear",
        "path": str(linear), "feature_namespace": "n", "feature_ids": ["f1"],
        "sample_ids": ["S1", "S2"], "contrast_id": "A_vs_B"}])

    assert resolve_feature_table_csv(tmp_path).endswith("feature_table_linear.csv")
    output = Path(materialize_stats_dir(tmp_path, tmp_path / "materialized", view="linear"))
    assert (output / "feature_table.csv").read_text().splitlines()[1].endswith(",2,4")
    views = json.loads((output / "_provenance" / "feature_views.json").read_text())["views"]
    assert views[0]["path"] == str(output / "feature_table.csv")


def test_stats_materialization_uses_explicit_sample_names_not_numeric_attributes(tmp_path):
    from src.tools.shared.artifact_resolve import materialize_stats_dir

    source = tmp_path / "source"
    source.mkdir()
    (source / "feature_table.csv").write_text(
        "feature_id,mz,rt,area,fragment_scans,S1,S2\nf1,100,60,999,8,2,4\n")
    output = Path(materialize_stats_dir(source, tmp_path / "stats", sample_names=["S1", "S2"]))
    frame = pd.read_csv(output / "feature_table.csv")
    assert frame.columns.tolist() == ["feature_id", "mz", "rt_med", "S1", "S2"]
    assert frame[["S1", "S2"]].values.tolist() == [[2, 4]]


def test_unrelated_complete_and_paired_matrices_stay_ambiguous(tmp_path):
    _feature_table(tmp_path / "feature_table_mzmine_a.csv")
    _feature_table(tmp_path / "feature_table_mzmine_b_quant_full.csv")
    with pytest.raises(ValueError, match="歧义"):
        resolve_feature_table_csv(tmp_path)


def test_manifest_does_not_resolve_csv_as_mgf(tmp_path):
    csv_path = tmp_path / "differential_spectra.mgf"
    csv_path.write_text("feature_id,mz,rt\nf1,100,1\n", encoding="utf-8")
    manifest = ArtifactManifest()
    manifest.publish(
        ["spectra"], producer_stage="test", tool_name="test", output_dir=str(tmp_path),
        structured={"files_created": [str(csv_path)]},
    )

    with pytest.raises(ValueError, match="MGF"):
        manifest.resolve("artifact://spectra", "input_mgf")


def test_manifest_requires_input_dir_to_be_a_directory(tmp_path):
    file_path = tmp_path / "output.csv"
    file_path.write_text("a,b\n1,2\n", encoding="utf-8")
    manifest = ArtifactManifest()
    manifest.publish(
        ["output"], producer_stage="test", tool_name="test", output_dir=str(file_path),
        structured={"files_created": [str(file_path)]},
    )

    with pytest.raises(ValueError, match="目录"):
        manifest.resolve("artifact://output", "input_dir")


def test_manifest_ignores_summary_when_one_feature_table_csv_exists(tmp_path):
    table = tmp_path / "batch_effect_correction_metnormalizer_result.csv"
    _feature_table(table)
    summary = tmp_path / "batch_effect_correction_metnormalizer_summary.txt"
    summary.write_text("ok\n", encoding="utf-8")
    manifest = ArtifactManifest()
    manifest.publish(
        ["normalized"], producer_stage="test", tool_name="test", output_dir=str(tmp_path),
        structured={"files_created": [str(table), str(summary)]},
    )

    assert manifest.resolve("artifact://normalized", "input_feature_table") == str(table)


def test_manifest_v2_carries_feature_views_and_keeps_v1_readable(tmp_path):
    view = {"view_id": "n:ms1_full", "kind": "ms1_full", "feature_namespace": "n",
            "feature_ids": ["1"], "sample_ids": ["S1"], "path": "features.csv"}
    manifest = ArtifactManifest()
    manifest.publish(["features"], producer_stage="stage", tool_name="tool",
                     output_dir=str(tmp_path), structured={"feature_views": [view]})
    payload = manifest.to_dict()
    assert payload["schema_version"] == 2
    assert payload["artifacts"][0]["feature_views"][0]["view_id"] == "n:ms1_full"
    assert manifest.feature_view_counts()["unique_ms1_features"] == 1

    plain = ArtifactManifest()
    plain.publish(["other"], producer_stage="stage", tool_name="tool", output_dir=str(tmp_path),
                  structured={"files_created": []})
    plain_payload = plain.to_dict()
    assert plain_payload["schema_version"] == 1
    assert "feature_views" not in plain_payload["artifacts"][0]


def test_state_sidecar_is_not_resolved_as_a_feature_matrix(tmp_path):
    from src.tools._artifact_resolve import csv_has_mz_rt

    sidecar = tmp_path / "feature_measurement_state.csv"
    sidecar.write_text("feature_id,S1\nF1,detected\n", encoding="utf-8")
    assert csv_has_mz_rt(sidecar) is False
    _feature_table(tmp_path / "feature_table.csv")
    assert resolve_feature_table_csv(tmp_path).endswith("feature_table.csv")


def test_materialize_peak_table_dir_propagates_provenance(tmp_path):
    from src.tools._artifact_resolve import materialize_peak_table_dir

    source = tmp_path / "source"
    source.mkdir()
    (source / "feature_table_adap_x.csv").write_text(
        "id,mz,rt,datafile:S1.mzML:area,datafile:S1.mzML:feature_state\n"
        "F1,100,2,10,DETECTED\n", encoding="utf-8")
    provenance = source / "_provenance"
    provenance.mkdir()
    (provenance / "feature_measurement_state.csv").write_text(
        "feature_id,S1\nF1,detected\n", encoding="utf-8")

    dest = tmp_path / "dest"
    materialize_peak_table_dir(str(source), str(dest))

    assert (dest / "_provenance" / "feature_measurement_state.csv").is_file()
    note = (dest / "handoff_note.txt").read_text(encoding="utf-8")
    assert "measurement_provenance=" in note



def test_manifest_resolves_explicit_auxiliary_inputs_recursively_without_mutation(tmp_path):
    from copy import deepcopy
    manifest = ArtifactManifest()
    for logical in ("model", "candidates"):
        output = tmp_path / logical
        output.mkdir()
        (output / "evidence.csv").write_text("feature_id,vip\n001,1.2\n")
        manifest.publish([logical], producer_stage="test", tool_name="test",
                         output_dir=str(output), structured={})
    parameters = {"vip_input_dir": "artifact://model", "parameters": {
        "annotation_candidates_dir": "artifact://candidates",
        "items": [{"vip_input_dir": "artifact://model"}], "n_perm": 100}}
    before = deepcopy(parameters)
    resolved = manifest.resolve_parameters(parameters)
    assert resolved["vip_input_dir"] == str(tmp_path / "model")
    assert resolved["parameters"]["annotation_candidates_dir"] == str(tmp_path / "candidates")
    assert resolved["parameters"]["items"][0]["vip_input_dir"] == str(tmp_path / "model")
    assert parameters == before
    with pytest.raises(ValueError, match="尚未生成"):
        manifest.resolve_parameters({"parameters": {"annotation_candidates_dir": "artifact://missing"}})
