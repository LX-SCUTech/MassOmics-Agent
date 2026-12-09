"""Every catalog feature-table edge uses the producer's serialized shape.

These are handoff/reader proofs, not external peak-detection or R-model proofs.
The actual output schemas and filenames are represented explicitly per producer.
"""
from pathlib import Path

import pandas as pd
import pytest

from agent_b.artifact_bridge import prepare_tool_args
from src.table_contracts import normalize_feature_table, read_table
from src.tool_catalog import CATALOG_ENTRIES
from src.type_planner import artifact_compatible, output_artifacts

MATRIX_FILES = {
    "ms_preprocessing_xcms": "feature_table.csv",
    "ms_preprocessing_mzmine": "feature_table_mzmine_mzmine_grouped_gapfilled.csv",
    "ms_preprocessing_openms": "feature_table.csv",
    "XCMS-Centwave": "feature_table.csv",
    "XCMS-Obiwarp": "feature_table.csv",
    "OpenMS-PeakGroup": "feature_table.csv",
    "MZMine-JointAligner": "feature_table_aligned.csv",
    "MZMine-Pipeline": "feature_table_mzmine_mzmine_grouped_gapfilled.csv",
    "CAMERA": "feature_table_filtered.csv",
    "mzAnnotation": "feature_table_filtered.csv",
    "RAMClust": "ramclust_compound_intensities.csv",
    "kNN": "feature_table_filtered_imputed.csv",
    "MissForest": "missing_value_imputation_missforest_result.csv",
    "Bayesian PCA": "missing_value_imputation_bpca_result.csv",
    "WaveICA": "batch_effect_correction_waveica_result.csv",
    "MetNormalizer": "batch_effect_correction_metnormalizer_result.csv",
    "MetaboGroupS": "batch_effect_correction_metabogroups_result.csv",
    "FFT-based": "peak_alignment_fft_result.csv",
    "DTW-based": "peak_alignment_dtw_result.csv",
    "XCMS-LOESS": "peak_alignment_xcms_loess_result.csv",
}
RAW_TOOLS = {"KPIC", "PITracer", "TracMass", "PeakOnly", "MZMine-GirdMass", "MZMine-ADAP",
             "CAMERA", "mzAnnotation", "FFT-based", "DTW-based", "XCMS-LOESS"}
BY_NAME = {e["keyword"]: e for e in CATALOG_ENTRIES}


def feature_edge_cases():
    cases = []
    for producer in CATALOG_ENTRIES:
        for context, names in [("matrix", MATRIX_FILES), ("peaks", RAW_TOOLS)]:
            if producer["keyword"] not in names:
                continue
            incoming = {"feature_table_directory"} if context == "matrix" else {"peak_table_directory"}
            outputs = output_artifacts(producer, input_artifacts=incoming)
            for consumer in CATALOG_ENTRIES:
                expected = consumer["primary_input"]["artifact_type"]
                if consumer["support_status"] != "supported" or expected not in {
                    "feature_table_directory", "peak_table_directory",
                }:
                    continue
                if any(artifact_compatible(actual, expected) for actual in outputs):
                    cases.append((producer["keyword"], context, consumer["keyword"]))
    return cases


def make_feature_output(directory, producer, context):
    directory.mkdir(parents=True)
    frame = pd.DataFrame({"feature_id": ["001", "002", "003"], "mz": [100., 200., 300.],
                          "rt_med": [60., 90., 120.], "S1": [10., 20., 30.], "S2": [20., 30., 40.],
                          "S3": [30., 40., 50.], "S4": [40., 50., 60.]})
    if context == "peaks":
        if producer.startswith("MZMine"):
            for i in (1, 2):
                single = frame[["feature_id", "mz", "rt_med", f"S{i}"]].rename(
                    columns={"feature_id": "id", "rt_med": "rt", f"S{i}": f"datafile:S{i}.mzML:area"})
                single["rt"] /= 60
                single[f"datafile:S{i}.mzML:height"] = [2., 3., 4.]
                single.to_csv(directory / f"feature_table_adap_S{i}.csv", index=False)
        else:
            rows = []
            for i in (1, 2):
                single = frame[["feature_id", "mz", "rt_med", f"S{i}"]].rename(
                    columns={"rt_med": "rt", f"S{i}": "intensity"})
                single["sample"] = f"S{i}"
                single["area"] = single["intensity"] * 2
                single["sn"] = 10
                rows.append(single)
            long = pd.concat(rows, ignore_index=True)
            name = "all_peak_table.csv"
            if producer in {"CAMERA", "mzAnnotation"}:
                long["is_redundant"] = False
                long["adduct"] = "[M+H]+"
                name = "all_camera_annotated.csv" if producer == "CAMERA" else "all_mzannotation_annotated.csv"
            if producer in {"FFT-based", "DTW-based", "XCMS-LOESS"}:
                runs = []
                for i in (1, 2):
                    run = frame[["feature_id", "mz", "rt_med", f"S{i}"]].copy()
                    run["run_id"] = f"S{i}.csv"
                    runs.append(run)
                long = pd.concat(runs, ignore_index=True)
                long["rt_corrected"] = long["rt_med"] + 1
                long["delta_rt"] = 1
                name = MATRIX_FILES[producer]
            long.to_csv(directory / name, index=False)
        return
    if producer == "RAMClust":
        ids = ["C0001", "C0002", "C0003"]
        matrix = frame[["S1", "S2", "S3", "S4"]].copy()
        matrix.insert(0, "compound", ids)
        matrix.to_csv(directory / MATRIX_FILES[producer], index=False)
        pd.DataFrame({"compound": ids, "main_peak_mz": frame.mz, "main_peak_rt": frame.rt_med}).to_csv(
            directory / "ramclust_compound_spectra.csv", index=False)
        return
    if producer in {"MZMine-JointAligner", "MZMine-Pipeline", "ms_preprocessing_mzmine"}:
        frame = frame.rename(columns={"feature_id": "id", "rt_med": "rt",
                                      **{f"S{i}": f"datafile:S{i}.mzML:area" for i in range(1, 5)}})
        frame["rt"] /= 60
    if producer in {"FFT-based", "DTW-based", "XCMS-LOESS"}:
        frame["rt_corrected"] = frame["rt_med"]
    if producer == "OpenMS-PeakGroup":
        frame["charge"] = 1
    frame.to_csv(directory / MATRIX_FILES[producer], index=False)


@pytest.mark.parametrize("producer,context,consumer", feature_edge_cases(),
                         ids=[f"{a}[{b}]->{c}" for a, b, c in feature_edge_cases()])
def test_catalog_feature_edge_reads_producer_output(tmp_path, producer, context, consumer):
    from src.tools import step3_redundant_feature_filtering as s3
    from src.tools import step4_isotope_identification as s4
    from src.tools import step5_peak_alignment as s5
    from src.tools import step6_missing_value_imputation as s6
    from src.tools import step7_batch_effect_correction as s7
    from src.tools import step8_statistical_analysis as s8

    source = tmp_path / "producer"
    make_feature_output(source, producer, context)
    original = {p.name: p.read_bytes() for p in source.iterdir()}
    entry = BY_NAME[consumer]
    args = prepare_tool_args(entry["mcp_tools"][0], {"input_dir": str(source)},
                             run_output_dir=str(tmp_path / "execution"))
    directory = args["input_dir"]
    stage = entry["stage"]
    if consumer in {"CAMERA", "mzAnnotation"}:
        tables = s3._load_peak_tables_from_dir(directory)
        assert len(tables) == (2 if context == "peaks" else 4)
        assert all(len(table) == 3 for table in tables.values())
    elif consumer == "RAMClust":
        frame, samples = s3._camera_load_wide_table(directory, "*.csv")
        assert len(frame) == 3 and len(samples) == 4
    elif stage == "isotope_analysis":
        frame, samples, _ = s4._read_feature_table(directory)
        assert len(frame) == 3 and len(samples) == 4
    elif stage == "peak_alignment":
        tables = s5._load_all_tables(s5._discover_feature_tables(directory))
        assert sum(len(t["df"]) for t in tables) == (6 if context == "peaks" else 3)
    elif stage == "missing_value_imputation":
        frame, _, samples = s6._load_feature_table(directory)
        assert len(frame) == 3 and samples == ["S1", "S2", "S3", "S4"]
    elif stage == "batch_correction":
        frame, samples = s7._load_feature_table(s7._find_input_csv(directory))
        assert len(frame) == 3 and samples == ["S1", "S2", "S3", "S4"]
    elif entry.get("module") == "02_pre_statistics":
        from src.tools.pre_statistics._pipeline import _load_matrix, _resolve_source

        frame, samples = _load_matrix(_resolve_source(directory))
        assert samples == ["S1", "S2", "S3", "S4"]
        expected_ids = ["C0001", "C0002", "C0003"] if producer == "RAMClust" else ["001", "002", "003"]
        assert frame.feature_id.tolist() == expected_ids
        assert frame[samples].to_numpy().tolist() == [[10., 20., 30., 40.],
                                                     [20., 30., 40., 50.],
                                                     [30., 40., 50., 60.]]
    elif stage == "differential_feature_extraction" and entry.get("module") == "03_statistics":
        from src.tools.statistics.differential.feature_selection import select_differential_features

        metadata = tmp_path / "metadata.csv"
        metadata.write_text("Sample,Group,Role\nS1,A,sample\nS2,A,sample\nS3,B,sample\nS4,B,sample\n")
        output = tmp_path / "selection"
        audit = select_differential_features(directory, str(output), metadata_csv=str(metadata),
            contrast_id="B_vs_A", contrast="B versus A", fc_definition="log2_mean_ratio",
            fdr_method="benjamini_hochberg", test_method="welch_t", use_fdr=True,
            use_fc_threshold=True, pvalue_threshold=.05, padj_threshold=.05,
            log2fc_threshold=1., intensity_scale="linear peak area")
        full = read_table(audit["outputs"]["statistics"])
        selected = read_table(audit["outputs"]["selected"])
        expected_ids = ["C0001", "C0002", "C0003"] if producer == "RAMClust" else ["001", "002", "003"]
        assert full.feature_id.tolist() == expected_ids
        assert full.pvalue.notna().all() and full.padj.notna().all()
        assert full.contrast_id.unique().tolist() == ["B_vs_A"]
        assert selected.feature_id.tolist() == full.loc[full.selected, "feature_id"].tolist()
        assert audit["comparison_samples"] == ["S1", "S2", "S3", "S4"]
        assert audit["n_features_total"] == 3
        assert audit["step9_spectrum_extraction_performed"] is False
    elif stage == "statistical_analysis":
        metadata = tmp_path / "metadata.csv"
        metadata.write_text("Sample,Group\nS1,A\nS2,A\nS3,B\nS4,B\n")
        matrix, groups, info = s8._prepare_data(directory, str(metadata))
        assert matrix.shape == (3, 4) and len(groups) == 4 and len(info) == 3
        if entry.get("module") == "03_statistics":
            # The real supervised backend uses this loader before its R boundary.
            frame = s8._load_feature_table(directory, "feature_table", None, str(metadata))
            samples = frame.attrs["sample_columns"]
            expected_ids = ["C0001", "C0002", "C0003"] if producer == "RAMClust" else ["001", "002", "003"]
            assert frame.feature_id.tolist() == expected_ids
            assert samples == ["S1", "S2", "S3", "S4"]
            assert frame[samples].to_numpy().tolist() == [[10., 20., 30., 40.],
                                                         [20., 30., 40., 50.],
                                                         [30., 40., 50., 60.]]
    else:
        pytest.fail(f"Unimplemented edge proof for {consumer}")
    assert original == {p.name: p.read_bytes() for p in source.iterdir()}


def test_feature_edge_matrix_covers_every_catalog_table_producer():
    covered = {a for a, _, _ in feature_edge_cases()}
    table_kinds = {"feature_table_directory", "peak_table_directory", "filtered_peak_table_directory",
                   "rt_corrected_peak_table_directory", "filtered_feature_table_directory",
                   "imputed_feature_table_directory", "batch_corrected_feature_table_directory",
                   "aligned_feature_table_directory"}
    expected = {e["keyword"] for e in CATALOG_ENTRIES if e["support_status"] == "supported"
                and e["primary_output"]["artifact_type"] in table_kinds}
    assert covered == expected


@pytest.mark.parametrize("tool", ["CAMERA", "mzAnnotation"])
@pytest.mark.parametrize("context", ["matrix", "peaks"])
def test_real_redundancy_writer_preserves_its_declared_output_role(tmp_path, tool, context):
    from src.tools import step3_redundant_feature_filtering as s3
    from src.tools import step6_missing_value_imputation as s6
    from src.tool_registry import get_tool_registry

    original = tmp_path / "input"
    make_feature_output(original, "XCMS-Centwave" if context == "matrix" else "KPIC", context)
    # Exercise the retained private Python producer and artifact bridge; these
    # identifiers are deliberately absent from the public MCP registry.
    fn = (s3.redundant_feature_filtering_camera_impl if tool == "CAMERA"
          else s3.redundant_feature_filtering_mzannotation_impl)
    private_tool = fn.__name__.removesuffix("_impl")
    assert private_tool not in get_tool_registry()
    prepared = prepare_tool_args(private_tool, {"input_dir": str(original)},
                                 run_output_dir=str(tmp_path / "run"))
    output = tmp_path / "redundancy"
    fn(prepared["input_dir"], str(output), engine="python")
    downstream_tool = ("feature_filtering_and_missing_value_imputation_knn" if context == "matrix"
                       else "peak_alignment_fft")
    assert downstream_tool not in get_tool_registry()
    downstream = prepare_tool_args(downstream_tool, {"input_dir": str(output)},
                                   run_output_dir=str(tmp_path / "next"))
    if context == "matrix":
        frame, _, samples = s6._load_feature_table(downstream["input_dir"])
        assert len(frame) > 0 and samples == ["S1", "S2", "S3", "S4"]
    else:
        from src.tools import step5_peak_alignment as s5

        loaded = s5._load_all_tables(s5._discover_feature_tables(downstream["input_dir"]))
        assert len(loaded) == 2


def test_ramclust_shared_writer_supplies_coordinates_for_real_consumer(tmp_path):
    import time

    from src.tools import step3_redundant_feature_filtering as s3
    from src.tools import step6_missing_value_imputation as s6

    source = tmp_path / "ramclust"
    source.mkdir()
    clusters = pd.DataFrame({"feature_id": ["001", "002"], "mz": [100., 101.], "rt": [60., 62.],
                             "cluster": [1, 1], "is_main_peak": [True, False]})
    intensity = pd.DataFrame({"S1": [20.], "S2": [30.]}, index=pd.Index(["C0001"], name="compound"))
    s3._ramclust_build_outputs(str(source), "unused", clusters, intensity,
                               2, 2, 1, 0, 2, 0, 0, 10., .7, None, 0, 2, "pearson", "average", time.time())
    prepared = prepare_tool_args("feature_filtering_and_missing_value_imputation_knn",
                                 {"input_dir": str(source)}, run_output_dir=str(tmp_path / "run"))
    frame, _, samples = s6._load_feature_table(prepared["input_dir"])
    assert frame.mz.tolist() == [100.] and frame.rt_med.tolist() == [60.]
    assert samples == ["S1", "S2"]


@pytest.mark.parametrize("producer", list(MATRIX_FILES))
def test_every_matrix_producer_can_feed_real_fbmn(tmp_path, producer, monkeypatch):
    from src.tools import step12_molecular_networking as network
    from src.tools._artifact_resolve import materialize_stats_dir

    monkeypatch.setattr(network, "generate_network_figures", lambda **kwargs: None)
    source = tmp_path / "source"
    make_feature_output(source, producer, "matrix")
    # Use the same matrix handoff required by consumers, including RAMClust metadata.
    view = Path(materialize_stats_dir(source, tmp_path / "matrix")) / "feature_table.csv"
    frame, samples = normalize_feature_table(read_table(view))
    mgf = tmp_path / "spectra.mgf"
    mgf.write_text("".join(
        f"BEGIN IONS\nFEATURE_ID={row.feature_id}\nPEPMASS={row.mz}\nRTINSECONDS={row.rt_med}\n"
        "50 100\n75 200\n90 300\nEND IONS\n" for row in frame.itertuples()
    ))
    output = tmp_path / "network"
    args = prepare_tool_args("molecular_networking_fbmn", {
        "input_mgf": str(mgf), "input_feature_table": str(source), "output_dir": str(output),
        "precursor_tol_da": 0., "min_matched_peaks": 2, "filter_precursor_window": False,
    }, run_output_dir=str(tmp_path / "run"))
    network.molecular_networking_fbmn_impl(**args)
    nodes = read_table(output / "fbmn_nodes.csv")
    edges = read_table(output / "fbmn_edges.csv")
    assert set(nodes.feature_id) == set(frame.feature_id)
    assert len(samples) == 4 and len(edges) == 3
    assert (edges.pearson_r > .99).all()
