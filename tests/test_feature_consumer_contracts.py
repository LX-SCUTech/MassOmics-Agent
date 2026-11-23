"""Regression boundaries for canonical feature input consumed by stages 3–8."""
import pandas as pd
import pytest

from src.tools import step3_redundant_feature_filtering as step3
from src.tools import step4_isotope_identification as step4
from src.tools import step5_peak_alignment as step5
from src.tools import step6_missing_value_imputation as step6
from src.tools import step7_batch_effect_correction as step7
from src.tools import step8_statistical_analysis as step8


@pytest.mark.parametrize("stage", [4, 5, 6, 7, 8])
def test_feature_consumers_accept_aliases_and_preserve_annotations(tmp_path, stage):
    path = tmp_path / "feature_table.csv"
    path.write_text(
        "Feature_ID,m/z,rt,S1,S2,rt_corrected,compound_name\n001,100,60,10,20,62,caffeine\n", encoding="utf-8"
    )
    if stage == 4:
        df, samples, _ = step4._read_feature_table(str(tmp_path))
    elif stage == 5:
        df, samples = step5._read_feature_table(str(path))
    elif stage == 6:
        df, _, samples = step6._load_feature_table(str(tmp_path))
    elif stage == 7:
        df, samples = step7._load_feature_table(str(path))
    else:
        df = step8._load_feature_table(str(tmp_path))
        samples = list(df.attrs["sample_columns"])
    assert samples == ["S1", "S2"]
    assert df.loc[0, "feature_id"] == "001"
    assert df.loc[0, "rt_med"] == 60
    assert df.loc[0, "compound_name"] == "caffeine"


def test_step3_mzmine_area_only_and_real_sample_name(tmp_path):
    pd.DataFrame({"id": ["001"], "mz": [100.], "rt": [1.],
                  "datafile:S1.mzML:area": [20.], "datafile:S1.mzML:height": [5.],
                  "rt_corrected": [65.]}).to_csv(tmp_path / "feature_table.csv", index=False)
    tables = step3._load_peak_tables_from_dir(str(tmp_path))
    assert list(tables) == ["S1"]
    assert tables["S1"].loc[0, "intensity"] == 20
    assert tables["S1"].loc[0, "rt"] == 60


def test_batch_missing_rt_is_rejected(tmp_path):
    path = tmp_path / "feature_table.csv"
    path.write_text("feature_id,mz,S1\n001,100,10\n")
    with pytest.raises(ValueError, match="rt"):
        step7._load_feature_table(str(path))


def test_ramclust_nested_spectra_recovers_actual_mass(tmp_path):
    nested = tmp_path / "ramclust"
    nested.mkdir()
    (nested / "ramclust_compound_intensities.csv").write_text("compound,S1\nC0001,12\n")
    (nested / "ramclust_compound_spectra.csv").write_text("compound,main_peak_mz,main_peak_rt\nC0001,123,60\n")
    df, _, samples = step6._load_feature_table(str(tmp_path))
    assert df.loc[0, "mz"] == 123
    assert df.loc[0, "rt_med"] == 60
    assert samples == ["S1"]


def test_openms_consensus_has_canonical_sample_intensities(tmp_path):
    from src.tools.OpenMS import _write_consensus_feature_table

    consensus = tmp_path / "map.consensusXML"
    consensus.write_text('''<consensusXML><mapList count="2">
      <map id="7" name="/input/S1.mzML"/><map id="3" name="/input/S2.mzML"/>
      </mapList><consensusElementList><consensusElement id="e_001" charge="1">
      <centroid mz="100.2" rt="63" it="150"/>
      <groupedElementList><element map="7" id="1" mz="100.2" rt="63" it="150"/>
      </groupedElementList></consensusElement></consensusElementList></consensusXML>''')
    target = tmp_path / "feature_table.csv"
    _write_consensus_feature_table(str(consensus), str(target))
    df, samples = step7._load_feature_table(str(target))
    assert samples == ["S1", "S2"]
    assert df.loc[0, "feature_id"] == "e_001"
    assert df.loc[0, "rt_med"] == 63
    assert df.loc[0, "S1"] == 150
    assert pd.isna(df.loc[0, "S2"])


def test_openms_unknown_names_use_source_map_ids_not_file_order(tmp_path):
    from src.tools.OpenMS import _write_consensus_feature_table

    sources = []
    for name, unique_id in [("S1", "11"), ("S2", "22")]:
        path = tmp_path / f"{name}.featureXML"
        path.write_text(f'<featureMap id="fm_{unique_id}"><featureList count="0"/></featureMap>')
        sources.append(str(path))
    consensus = tmp_path / "map.consensusXML"
    consensus.write_text('''<consensusXML><mapList count="2">
      <map id="7" name="UNKNOWN" unique_id="11"/><map id="3" name="UNKNOWN" unique_id="22"/>
      </mapList><consensusElementList><consensusElement id="e_001" charge="1">
      <centroid mz="100.2" rt="63" it="150"/>
      <groupedElementList><element map="7" id="1" mz="100.2" rt="63" it="150"/>
      <element map="3" id="2" mz="100.2" rt="63" it="250"/>
      </groupedElementList></consensusElement></consensusElementList></consensusXML>''')
    target = tmp_path / "table.csv"
    _write_consensus_feature_table(str(consensus), str(target), source_feature_files=sources[::-1])
    df = pd.read_csv(target)
    assert df.loc[0, "S1"] == 150
    assert df.loc[0, "S2"] == 250


def test_openms_unknown_name_without_proven_source_id_fails(tmp_path):
    from src.tools.OpenMS import _write_consensus_feature_table

    source = tmp_path / "S1.featureXML"
    source.write_text('<featureMap id="fm_11"><featureList count="0"/></featureMap>')
    consensus = tmp_path / "map.consensusXML"
    consensus.write_text('<consensusXML><mapList count="1"><map id="0" name="UNKNOWN" unique_id="99"/>'
                         '</mapList></consensusXML>')
    with pytest.raises(ValueError, match="样本|map"):
        _write_consensus_feature_table(str(consensus), str(tmp_path / "table.csv"),
                                       source_feature_files=[str(source)])


def test_statistical_r_views_preserve_raw_inputs_and_ids(tmp_path):
    table = tmp_path / "feature_table.csv"
    table.write_text("id,mz,rt,datafile:S.1.mzML:area,datafile:S.1.mzML:height,compound_name\n001,100,1,20,5,caffeine\n")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("sample,group\nS.1.mzML,Control\n")
    before = table.read_bytes(), metadata.read_bytes()
    table_view, metadata_view = step8._write_statistical_input_views(str(table), str(metadata), str(tmp_path / "out"))
    from src.table_contracts import read_table
    view = read_table(table_view)
    assert list(view) == ["feature_id", "mz", "rt_med", "S.1"]
    assert view.loc[0, "feature_id"] == "001"
    assert view.loc[0, "rt_med"] == 60
    assert read_table(metadata_view).loc[0, "Sample"] == "S.1"
    assert before == (table.read_bytes(), metadata.read_bytes())


def test_step3_long_table_keeps_samples_separate(tmp_path):
    (tmp_path / "feature_table.csv").write_text("feature_id,mz,rt,area,sample\n001,100,10,20,S1\n001,200,20,30,S2\n")
    tables = step3._load_peak_tables_from_dir(str(tmp_path))
    assert list(tables) == ["S1", "S2"]
    assert tables["S2"].loc[0, "mz"] == 200
    with pytest.raises(ValueError, match="对齐"):
        step3._camera_load_wide_table(str(tmp_path), "*.csv")


def test_openms_featurexml_preserves_ids_and_ignores_subordinates(tmp_path):
    from src.tools.OpenMS import _write_featurexml_peak_table
    path = tmp_path / "sample.featureXML"
    path.write_text('''<featureMap><featureList count="1"><feature id="f_001">
      <position dim="0">61</position><position dim="1">101</position><intensity>200</intensity><charge>1</charge>
      <subordinate><feature id="f_002"><position dim="0">61</position><position dim="1">102</position>
      <intensity>20</intensity></feature></subordinate></feature></featureList></featureMap>''')
    output = tmp_path / "sample_feature_table.csv"
    _write_featurexml_peak_table(str(path), str(output))
    peaks = step3._parse_peak_table_csv(str(output))
    assert len(peaks) == 1
    assert peaks.loc[0, "feature_id"] == "f_001"
    assert peaks.loc[0, "rt"] == 61
    assert peaks.loc[0, "intensity"] == 200
    assert peaks.attrs["sample_columns"] == []


def test_mzmine_imputation_output_is_consumable_without_restoring_raw_intensities(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    path = source / "feature_table.csv"
    path.write_text("id,mz,rt,datafile:S1.mzML:area,datafile:S2.mzML:area,compound_name\n001,100,1,10,20,A\n002,200,2,,40,B\n")
    original = path.read_bytes()
    output = tmp_path / "out"
    step6.feature_filtering_and_missing_value_imputation_KNN_impl(
        str(source), str(output), min_presence=0, min_intensity=0, n_neighbors=1,
    )
    filled, samples = step7._load_feature_table(str(output / "feature_table_filtered_imputed.csv"))
    assert samples == ["S1", "S2"]
    # Sample-neighbour KNN fills feature 002 from S2 (40); it must not
    # borrow feature 001's abundance (10) as the legacy row-oriented code did.
    assert filled.loc[1, "S1"] == 40
    assert filled.loc[0, "S1"] == 10
    assert list(filled["feature_id"]) == ["001", "002"]
    assert list(filled["compound_name"]) == ["A", "B"]
    assert path.read_bytes() == original
