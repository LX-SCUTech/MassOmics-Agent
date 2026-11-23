"""Producer-shaped tables retain measurement and sample identity at the boundary."""
import pandas as pd
import pytest

from src.table_contracts import normalize_feature_table, read_table

def test_tsv_bom_and_zero_padded_ids(tmp_path):
    path = tmp_path / "features.csv"
    path.write_text("\ufeffFeature_ID\tm/z\trt\tS1\n001\t100\t60\t10\n", encoding="utf-8")
    before = path.read_bytes()
    df, samples = normalize_feature_table(read_table(path))
    assert df.feature_id.tolist() == ["001"]
    assert df.rt_med.tolist() == [60]
    assert samples == ["S1"]
    assert path.read_bytes() == before


def test_mzmine_area_is_one_measurement_per_sample():
    source = pd.DataFrame({"id": ["01"], "mz": [100.], "rt": [2.],
                           "datafile:S1.mzML:area": [20.], "datafile:S1.mzML:height": [5.],
                           "datafile:S2.mzML:area": [30.], "datafile:S2.mzML:height": [8.]})
    df, samples = normalize_feature_table(source)
    assert samples == ["S1", "S2"]
    assert df[samples].iloc[0].tolist() == [20., 30.]
    assert df.rt_med.iloc[0] == 120.
    assert not any(c.startswith("datafile:") for c in df.columns)
    again, same_samples = normalize_feature_table(df)
    pd.testing.assert_frame_equal(again, df)
    assert same_samples == samples
    assert source.rt.iloc[0] == 2.


def test_mzmine_height_only_is_supported_but_metrics_cannot_mix():
    base = {"id": [1], "mz": [100], "rt": [2]}
    df, samples = normalize_feature_table(pd.DataFrame({**base, "datafile:S1:height": [8]}))
    assert samples == ["S1"] and df.S1.iloc[0] == 8
    with pytest.raises(ValueError, match="指标|metric"):
        normalize_feature_table(pd.DataFrame({**base, "datafile:S1:area": [8], "datafile:S2:height": [5]}))


def test_metadata_and_corrected_rt_never_become_samples():
    source = pd.DataFrame({"feature_id": ["F1"], "mz": [100], "rt_med": [20], "rt_corrected": [21],
                           "annotation": ["lipid"], "mzmin": [99], "S1": [10], "S2": [20]})
    df, samples = normalize_feature_table(source)
    assert samples == ["S1", "S2"]
    assert df.annotation.tolist() == ["lipid"]
    assert df.rt_corrected.tolist() == [21]


@pytest.mark.parametrize("extra", [{"rt": [30]}, {"id": ["different"]}])
def test_conflicting_aliases_fail(extra):
    source = pd.DataFrame({"feature_id": ["F1"], "mz": [100], "rt_med": [20], "S1": [10], **extra})
    with pytest.raises(ValueError, match="冲突|conflict"):
        normalize_feature_table(source)


def test_duplicate_header_and_sample_collision_fail(tmp_path):
    path = tmp_path / "features.csv"
    path.write_text("feature_id,mz,rt,S1,S1\nF1,100,2,10,20\n")
    with pytest.raises(ValueError, match="重复|duplicate"):
        read_table(path)
    with pytest.raises(ValueError, match="重复|冲突|duplicate"):
        normalize_feature_table(pd.DataFrame({"feature_id": ["F1"], "mz": [100], "rt": [2],
                                              "S1.mzML": [10], "S1.raw": [20]}))


def test_long_peaks_are_not_a_sample_matrix():
    source = pd.DataFrame({"feature_id": ["F1", "F1"], "mz": [100, 100], "rt": [10, 12],
                           "sample": ["S1", "S2"], "intensity": [10, 20], "area": [30, 40]})
    df, samples = normalize_feature_table(source, require_samples=False)
    assert samples == [] and len(df) == 2
    with pytest.raises(ValueError, match="对齐|样本矩阵"):
        normalize_feature_table(source)


def test_missing_values_preserved_but_invalid_sample_text_rejected():
    source = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [100, 200], "rt": [10, 20], "S1": [1, None]})
    df, _ = normalize_feature_table(source)
    assert pd.isna(df.S1.iloc[1])
    source["S1"] = source["S1"].astype(object)
    source.loc[0, "S1"] = "bad"
    with pytest.raises(ValueError, match="非数值|numeric"):
        normalize_feature_table(source)


def test_dotted_sample_names_only_lose_known_file_extensions():
    source = pd.DataFrame({"feature_id": ["F1"], "mz": [100], "rt": [10], "subject.1.mzML": [20]})
    df, samples = normalize_feature_table(source)
    assert samples == ["subject.1"] and df["subject.1"].iloc[0] == 20


def test_processed_mzmine_matrix_does_not_revert_to_original_area():
    source = pd.DataFrame({"id": ["F1"], "mz": [100], "rt": [2], "datafile:S1:area": [10]})
    normalized, _ = normalize_feature_table(source)
    normalized["S1"] = 20
    processed, samples = normalize_feature_table(normalized)
    assert processed.S1.tolist() == [20] and samples == ["S1"]


@pytest.mark.parametrize("attr", ["isotopologue_count", "num_annotations", "is_main_peak"])
def test_annotation_output_attributes_are_not_replicates(attr):
    source = pd.DataFrame({"feature_id": ["F1"], "mz": [100], "rt": [2], "S1": [10], attr: [1]})
    _, samples = normalize_feature_table(source)
    assert samples == ["S1"]


@pytest.mark.parametrize("rt_column,extra,source_format", [
    ("rt", {"rt_unit": ["minutes"]}, None),
    ("retention_time", {}, "mzmine_v4_adap"),
])
def test_explicit_minutes_are_converted_once(rt_column, extra, source_format):
    source = pd.DataFrame({"feature_id": ["F1"], "mz": [100], rt_column: [2], "S1": [10], **extra})
    normalized, _ = normalize_feature_table(source, source_format=source_format)
    assert normalized.rt_med.tolist() == [120]
    repeated, _ = normalize_feature_table(normalized)
    assert repeated.rt_med.tolist() == [120]


def test_sample_can_be_named_sample_when_it_is_the_measurement_column():
    source = pd.DataFrame({"feature_id": ["F1"], "mz": [100], "rt_med": [10], "SAMPLE": [20]})
    _, samples = normalize_feature_table(source)
    assert samples == ["SAMPLE"]


def test_mzmine_export_metadata_columns_are_not_samples():
    """MZmine official 导出的对齐/强度/碎片元数据列不是样本（实测曾把 3 样本读成 14 个）。"""
    frame = pd.DataFrame({
        "id": ["01"],
        "mz": [100.0],
        "rt": [2.0],
        "datafile:BK-1.mzML:area": [10.0],
        "datafile:DY-1-1.mzML:area": [20.0],
        "fragment_scans": [3],
        "alignment_scores:rate": [1.0],
        "alignment_scores:mz_diff_ppm": [0.2],
        "intensity_range:min": [1.0],
        "intensity_range:max": [99.0],
    })

    normalized, samples = normalize_feature_table(frame)

    assert samples == ["BK-1", "DY-1-1"]
    # 元数据列仍留在表里（只是不被当成样本）
    assert "fragment_scans" in normalized.columns
    assert not any(str(column).startswith("alignment_scores:") for column in samples)


def test_native_state_columns_survive_normalize_and_are_not_samples():
    """`normalize_feature_table` 只删选定的 area/height/into 定量列，不删原生状态。"""
    frame = pd.DataFrame({
        "id": ["F1"],
        "mz": [100.0],
        "rt": [2.0],
        "datafile:S1.mzML:area": [10.0],
        "datafile:S1.mzML:feature_state": ["DETECTED"],
        "datafile:S2.mzML:area": [0.0],
        "datafile:S2.mzML:feature_state": ["ESTIMATED"],
    })
    normalized, samples = normalize_feature_table(frame)
    assert samples == ["S1", "S2"]
    assert "datafile:S1.mzML:feature_state" in normalized.columns
    assert "datafile:S2.mzML:feature_state" in normalized.columns
    # 接口仍是 (frame, samples)
    assert isinstance(normalized, pd.DataFrame) and isinstance(samples, list)

    from src.measurement_provenance import measurement_state_from_frame

    states = measurement_state_from_frame(normalized, samples)
    assert states.loc["F1", "S1"] == "detected"
    assert states.loc["F1", "S2"] == "gap_filled"  # 数值 0 不决定状态



def test_quantitative_matrix_explicit_roles_and_identity():
    from src.quantitative_matrix import normalize_quantitative_matrix
    raw = pd.DataFrame({'subject': ['01', '02'], 'age': [32, 41], 'IS': [4., 5.], 'M': [8., 10.]})
    schema = {'schema_version': 1, 'orientation': 'sample_by_feature',
              'sample_id_column': 'subject', 'feature_columns': ['IS', 'M'],
              'feature_roles': {'IS': 'internal_standard', 'M': 'measurement'},
              'metadata_columns': ['age'], 'coordinates': None}
    frame, samples, details = normalize_quantitative_matrix(raw, schema)
    assert samples == ['01', '02']
    assert frame.columns.tolist() == ['feature_id', '01', '02']
    assert frame.feature_id.tolist() == ['M']
    assert frame[samples].values.tolist() == [[8., 10.]]
    assert details['sample_metadata'].age.tolist() == [32, 41]
    assert details['internal_standard_ids'] == ['IS']
    assert 'mz' not in frame and 'rt_med' not in frame


def test_quantitative_matrix_unclassified_columns_and_metadata_rejected():
    from src.quantitative_matrix import MatrixContractError, normalize_quantitative_matrix
    raw = pd.DataFrame({'name': ['M'], 'S1': [3.], 'S2': [4.], 'clinical': [2.]})
    schema = {'schema_version': 1, 'orientation': 'feature_by_sample', 'feature_id_column': 'name',
              'sample_columns': ['S1', 'S2'], 'feature_roles': {'M': 'measurement'}, 'coordinates': None}
    with pytest.raises(MatrixContractError, match='角色未分类'):
        normalize_quantitative_matrix(raw, schema)
    schema['metadata_columns'] = ['clinical']
    with pytest.raises(MatrixContractError, match='metadata 样本不一致'):
        normalize_quantitative_matrix(raw, schema, pd.DataFrame({'Sample': ['S1']}))


def test_quantitative_matrix_handoff_keeps_peak_contract_strict(tmp_path):
    from pathlib import Path
    import json
    from src.quantitative_matrix import SCHEMA_FILE, resolve_quantitative_matrix
    from src.tools._artifact_resolve import materialize_stats_dir
    source = tmp_path / 'raw.csv'
    source.write_text('name,S1,S2\n001,2,3\n002,4,5\n')
    schema = {'schema_version': 1, 'orientation': 'feature_by_sample', 'feature_id_column': 'name',
              'sample_columns': ['S1', 'S2'], 'feature_roles': {'001': 'measurement', '002': 'measurement'},
              'metadata_columns': [], 'coordinates': None,
              'provenance': {'quantity': 'peak_area', 'intensity_scale': 'linear',
                             'feature_entity': {'type': 'protein', 'source': 'declared', 'evidence_ref': 'user'}}}
    dest = materialize_stats_dir(source, tmp_path / 'view', input_type='quantitative_matrix', matrix_schema=schema)
    frame, samples, details = resolve_quantitative_matrix(dest)
    assert frame.feature_id.tolist() == ['001', '002']
    assert frame[samples].values.tolist() == [[2, 3], [4, 5]]
    assert details['quantity'] == 'peak_area'
    assert details['feature_entity']['type'] == 'protein'
    assert details['feature_namespace'] == 'feature-space:' + str(source.resolve())
    _, _, duplicate_details = resolve_quantitative_matrix(Path(dest) / 'feature_table_filtered_imputed.csv')
    assert duplicate_details['feature_namespace'] == details['feature_namespace']
    assert json.loads((Path(dest) / SCHEMA_FILE).read_text())['feature_id_column'] == 'feature_id'
    with pytest.raises(ValueError, match='mz'):
        normalize_feature_table(frame)
