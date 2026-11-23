import pandas as pd
import pytest

from agent_b.preflight import _validate_metadata_coverage


def test_feature_table_handoff_uses_table_columns_not_sidecar_stems(tmp_path):
    pd.DataFrame({"feature_id": ["f1"], "mz": [100.0], "rt_med": [1.0], "S1": [10.0]}).to_csv(
        tmp_path / "feature_table.csv", index=False
    )
    (tmp_path / "spectra.mgf").write_text("BEGIN IONS\nFEATURE_ID=f1\nPEPMASS=100\n50 1\nEND IONS\n")
    (tmp_path / "handoff.json").write_text("{}")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Role,Group\nS1,Subject,A\n")

    result = _validate_metadata_coverage(str(tmp_path), str(metadata))

    assert result["input_kind"] == "feature_table_handoff"
    assert result["table_samples"] == 1


def test_feature_table_handoff_rejects_unlabeled_sample_column(tmp_path):
    pd.DataFrame({"feature_id": ["f1"], "mz": [100.0], "rt_med": [1.0], "S2": [10.0]}).to_csv(
        tmp_path / "feature_table.csv", index=False
    )
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Role\nS1,Subject\n")

    with pytest.raises(ValueError, match="样本未在 metadata 中标注"):
        _validate_metadata_coverage(str(tmp_path), str(metadata))
