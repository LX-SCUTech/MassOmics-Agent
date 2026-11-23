"""Actual producer files travel through the execution handoff without reinterpretation."""
from pathlib import Path

import pytest

from agent_b.artifact_bridge import prepare_tool_args
from src.artifact_manifest import ArtifactManifest
from src.table_contracts import read_table
from src.tools._artifact_resolve import resolve_feature_table_csv
from src.tools.step9_differential_feature_extraction import extract_differential_features_impl


def test_invalid_explicit_producer_cannot_borrow_other_stage(tmp_path):
    selected = tmp_path / "selected"
    other = tmp_path / "other"
    selected.mkdir()
    other.mkdir()
    (selected / "feature_table.csv").write_text("feature_id,mz,S1\nF1,100,10\n")
    (other / "feature_table.csv").write_text("feature_id,mz,rt,S1\nF2,200,10,30\n")
    with pytest.raises(ValueError, match="RT|rt|格式|必需"):
        resolve_feature_table_csv(selected, extra_roots=[other])


def test_mzmine_handoff_is_separate_normalized_view(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    raw = source / "feature_table_adap_run.csv"
    raw.write_text("id,mz,rt,datafile:S1.mzML:area,datafile:S1.mzML:height\n001,100,2,20,5\n")
    before = raw.read_bytes()
    args = prepare_tool_args("feature_filtering_and_missing_value_imputation_knn",
                             {"input_dir": str(source)}, run_output_dir=str(tmp_path / "run"))
    table = read_table(Path(args["input_dir"]) / "feature_table.csv")
    assert table.feature_id.tolist() == ["001"]
    assert table.rt_med.tolist() == [120.]
    assert table.S1.tolist() == [20]
    assert raw.read_bytes() == before


def test_camera_multi_input_handoff_does_not_duplicate_ms1_ms2_sibling_matrix(tmp_path):
    from src.tools.step3_redundant_feature_filtering import _load_peak_tables_from_dir

    source = tmp_path / "source"
    source.mkdir()
    header = "id,mz,rt,datafile:S1.mzML:area,datafile:S2.mzML:area,datafile:S1.mzML:feature_state\n"
    (source / "feature_table_mzmine_grouped.csv").write_text(header+"001,100,2,20,30,DETECTED\n002,200,3,40,50,ESTIMATED\n")
    (source / "feature_table_mzmine_grouped_quant_full.csv").write_text(header+"001,100,2,20,30,DETECTED\n")
    args = prepare_tool_args("redundant_feature_filtering_camera", {"input_dir": str(source)},
                             run_output_dir=str(tmp_path / "run"))
    tables = _load_peak_tables_from_dir(args["input_dir"])
    assert set(tables) == {"S1", "S2"}
    assert tables["S1"].feature_id.tolist() == ["001", "002"]
    assert tables["S1"].intensity.tolist() == [20, 40]
    assert tables["S2"].intensity.tolist() == [30, 50]


def test_handoff_carries_measurement_provenance_sidecar(tmp_path):
    from src.measurement_provenance import load_measurement_state
    from src.tools._artifact_resolve import materialize_peak_table_dir

    source = tmp_path / "source"
    source.mkdir()
    (source / "feature_table_adap_run.csv").write_text(
        "id,mz,rt,datafile:S1.mzML:area,datafile:S1.mzML:feature_state\n"
        "001,100,2,20,DETECTED\n", encoding="utf-8")
    provenance = source / "_provenance"
    provenance.mkdir()
    (provenance / "feature_measurement_state.csv").write_text(
        "feature_id,S1\n001,detected\n", encoding="utf-8")

    materialize_peak_table_dir(str(source), str(tmp_path / "handoff"))
    states, meta = load_measurement_state(str(tmp_path / "handoff"), ["001"], ["S1"])
    assert meta["status"] == "observed"
    assert states.loc["001", "S1"] == "detected"


@pytest.mark.parametrize("tool", ["peak_alignment_xcms_obiwarp", "align_features_mzmine_joint_aligner"])
def test_mzml_aligners_keep_mzml_input_directory(tmp_path, tool):
    (tmp_path / "S1.mzML").write_text("<mzML/>")
    args = prepare_tool_args(tool, {"input_dir": str(tmp_path)}, run_output_dir=str(tmp_path / "run"))
    assert args["input_dir"] == str(tmp_path)


@pytest.mark.parametrize("tool", ["feature_filtering_and_missing_value_imputation_knn",
                                  "batch_effect_correction_waveica", "statistical_analysis_mixomics"])
def test_ramclust_compound_matrix_and_spectra_travel_together(tmp_path, tool):
    from src.tools.step6_missing_value_imputation import _load_feature_table

    src = tmp_path / "ramclust"
    src.mkdir()
    (src / "ramclust_compound_intensities.csv").write_text("compound,S1,S2\nC0001,20,30\n")
    (src / "ramclust_compound_spectra.csv").write_text("compound,mz_med,rt_med\nC0001,100,40\n")
    (src / "ramclust_clusters.csv").write_text("feature_id,mz,rt,cluster\nF1,100,40,1\n")
    args = prepare_tool_args(tool,
                             {"input_dir": str(src)}, run_output_dir=str(tmp_path / "run"))
    assert list(Path(args["input_dir"]).rglob("ramclust_compound_spectra.csv"))
    df, _, samples = _load_feature_table(args["input_dir"])
    assert df.feature_id.tolist() == ["C0001"]
    assert df.mz.tolist() == [100]
    assert samples == ["S1", "S2"]


def test_full_statistics_filters_spectra_and_keeps_id_strings(tmp_path, monkeypatch):
    table = tmp_path / "statistical_analysis_sklearn_result.csv"
    table.write_text("Feature_ID,mz,rt_med,pvalue,significant\n001,100,10,.01,True\n002,200,20,.8,False\n")
    spectra = tmp_path / "spectra.mgf"
    spectra.write_text("".join(f"BEGIN IONS\nFEATURE_ID={fid}\nPEPMASS=100\n50 10\nEND IONS\n"
                                for fid in ("001", "002")))
    monkeypatch.setattr("src.tools.step9_differential_feature_extraction._find_file_in_run", lambda *a: None)
    extract_differential_features_impl(str(table), str(spectra), str(tmp_path / "out"))
    exported = read_table(tmp_path / "out/differential_feature_table.csv")
    assert exported.feature_id.tolist() == ["001"]
    text = (tmp_path / "out/differential_spectra.mgf").read_text()
    assert "FEATURE_ID=001" in text and "FEATURE_ID=002" not in text


def test_manifest_picks_real_statistics_among_diagnostics(tmp_path):
    path = tmp_path / "statistical_analysis_sklearn_differential.csv"
    path.write_text("feature_id,pvalue\nF1,.01\n")
    diagnostic = tmp_path / "statistical_analysis_sklearn_pca_scores.csv"
    diagnostic.write_text("Sample,PC1\nS1,10\n")
    manifest = ArtifactManifest()
    manifest.publish(["stats"], producer_stage="statistics", tool_name="statistical_analysis_sklearn",
                     output_dir=str(tmp_path), structured={"files_created": [str(path), str(diagnostic)]})
    assert manifest.resolve("artifact://stats", "differential_csv") == str(path)


def test_identification_handoff_stays_with_the_selected_producer(tmp_path):
    from src.tools._artifact_resolve import resolve_feature_table_for_id, resolve_spectra_mgf

    selected = tmp_path / "selected"
    other = tmp_path / "other"
    selected.mkdir()
    other.mkdir()
    for directory, mgf_name, table_name, fid in [
        (selected, "spectra.mgf", "feature_table.csv", "F1"),
        (other, "differential_spectra.mgf", "differential_feature_table.csv", "F2"),
    ]:
        (directory / mgf_name).write_text(f"BEGIN IONS\nFEATURE_ID={fid}\nPEPMASS=100\n50 10\nEND IONS\n")
        (directory / table_name).write_text(f"feature_id,mz,rt\n{fid},100,10\n")
    assert resolve_spectra_mgf(selected, extra_roots=[other]) == str(selected / "spectra.mgf")
    assert resolve_feature_table_for_id(selected, extra_roots=[other]) == str(selected / "feature_table.csv")


def test_explicit_mgf_is_not_replaced_by_a_preferred_filename(tmp_path):
    selected = tmp_path / "selected.mgf"
    selected.write_text("BEGIN IONS\nFEATURE_ID=001\nPEPMASS=100\n50 10\nEND IONS\n")
    (tmp_path / "differential_spectra.mgf").write_text(
        "BEGIN IONS\nFEATURE_ID=other\nPEPMASS=200\n50 10\nEND IONS\n")
    (tmp_path / "feature_table.csv").write_text("feature_id,mz,rt\n001,100,10\n")
    args = prepare_tool_args("library_match_cosine", {"input_dir": str(selected)},
                             run_output_dir=str(tmp_path / "run"))
    assert (Path(args["input_dir"]) / "differential_spectra.mgf").read_text() == selected.read_text()


@pytest.mark.parametrize("tool", ["peak_alignment_fft", "peak_alignment_dtw", "peak_alignment_xcms_loess"])
def test_alignment_keeps_each_run_in_the_supported_nested_layout(tmp_path, tool):
    source = tmp_path / "source"
    tables = source / "runs"
    tables.mkdir(parents=True)
    for run in ("S1", "S2"):
        (tables / f"{run}.csv").write_text(f"feature_id,mz,rt,{run}\nF1,100,10,20\n")
    args = prepare_tool_args(tool, {"input_dir": str(source)}, run_output_dir=str(tmp_path / "out"))
    assert sorted(p.name for p in Path(args["input_dir"]).glob("*.csv")) == ["S1.csv", "S2.csv"]


def test_non_overlapping_comparisons_are_not_combined(tmp_path):
    table = tmp_path / "combined.csv"
    table.write_text("feature_id,comparison,significant\nF1,A_vs_B,True\nF2,A_vs_C,True\n")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("BEGIN IONS\nFEATURE_ID=F1\nPEPMASS=100\n50 10\nEND IONS\n")
    with pytest.raises(ValueError, match="多个比较"):
        extract_differential_features_impl(str(table), str(mgf), str(tmp_path / "out"))


def test_legacy_id_alias_works_after_differential_validation(tmp_path, monkeypatch):
    from src.result_tables import resolve_result_table

    table = tmp_path / "selected.csv"
    table.write_text("id,pvalue\n001,.01\n")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("BEGIN IONS\nFEATURE_ID=001\nPEPMASS=100\n50 10\nEND IONS\n")
    monkeypatch.setattr("src.tools.step9_differential_feature_extraction._find_file_in_run", lambda *a: None)
    extract_differential_features_impl(
        resolve_result_table(table, role="differential"), str(mgf), str(tmp_path / "out"))
    assert read_table(tmp_path / "out/differential_feature_table.csv").feature_id.tolist() == ["001"]


def test_graph_mgf_only_input_can_enter_library_handoff(tmp_path):
    mgf = tmp_path / "feature_table_adap_S1.mgf"
    mgf.write_text("BEGIN IONS\nFEATURE_ID=001\nPEPMASS=100.1\nRTINSECONDS=30\n50 10\nEND IONS\n")
    args = prepare_tool_args("library_match_cosine", {"input_dir": str(mgf)},
                             run_output_dir=str(tmp_path / "run"))
    frame = read_table(Path(args["input_dir"]) / "differential_feature_table.csv")
    assert frame.feature_id.tolist() == ["001"] and frame.mz.tolist() == [100.1]


def test_unique_mzmine_mgf_name_can_be_resolved(tmp_path):
    from src.tools._artifact_resolve import resolve_spectra_mgf

    mgf = tmp_path / "feature_table_adap_S1.mgf"
    mgf.write_text("BEGIN IONS\nFEATURE_ID=001\nPEPMASS=100\n50 10\nEND IONS\n")
    assert resolve_spectra_mgf(tmp_path) == str(mgf)


@pytest.mark.parametrize("filename", ["differential_feature_table.csv", "statistical_analysis_metax_result.csv",
                                      "statistical_analysis_sklearn_result.csv",
                                      "statistical_analysis_simca_result.csv",
                                      "statistical_analysis_dl_result.csv"])
def test_every_statistics_output_enters_differential_extraction(tmp_path, monkeypatch, filename):
    source = tmp_path / "statistics"
    source.mkdir()
    (source / filename).write_text("feature_id,mz,rt_med,significant\n001,100,30,True\n002,200,60,False\n")
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("".join(f"BEGIN IONS\nFEATURE_ID={fid}\nPEPMASS=100\n50 10\nEND IONS\n"
                           for fid in ("001", "002")))
    monkeypatch.setattr("src.tools.step9_differential_feature_extraction._find_file_in_run", lambda *a: None)
    args = prepare_tool_args("extract_differential_features", {
        "differential_csv": str(source), "input_mgf": str(mgf), "output_dir": str(tmp_path / "out"),
    }, run_output_dir=str(tmp_path / "run"))
    extract_differential_features_impl(**args)
    assert read_table(tmp_path / "out/differential_feature_table.csv").feature_id.tolist() == ["001"]


@pytest.mark.parametrize("tool", ["library_match_jaccard", "library_match_cosine", "library_match_spectral_entropy",
                                  "library_match_spec2vec", "library_match_ms2deepscore", "library_match_blink",
                                  "library_match_msbert", "cfm_id_annotation", "sirius_annotation",
                                  "deepmass_annotation", "csu_ms2_annotation"])
@pytest.mark.parametrize("producer_name", ["spectra.mgf", "feature_table_adap_01.mgf", "differential_spectra.mgf"])
def test_each_spectra_output_prepares_each_identification_input(tmp_path, tool, producer_name):
    source = tmp_path / "spectra"
    source.mkdir()
    mgf = source / producer_name
    mgf.write_text("BEGIN IONS\nFEATURE_ID=001\nPEPMASS=100.1\n50 10\nEND IONS\n")
    args = prepare_tool_args(tool, {"input_dir": str(source)}, run_output_dir=str(tmp_path / "run"))
    handoff = Path(args["input_dir"])
    assert (handoff / "differential_spectra.mgf").read_bytes() == mgf.read_bytes()
    assert read_table(handoff / "differential_feature_table.csv").feature_id.tolist() == ["001"]
