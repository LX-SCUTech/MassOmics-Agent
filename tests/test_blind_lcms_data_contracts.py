"""Behavior checks for generated R data transformations and candidate evidence."""
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from src.tools import XCMS
from src.tools._shared import _get_rscript
from src.tools.step10_library_matching import library_match_cosine_impl


@pytest.mark.integration
def test_generated_r_preserves_unobserved_blank_and_separates_ms1_ms2(tmp_path, monkeypatch):
    real_run = subprocess.run
    captured = {}

    def capture(command, **kwargs):
        captured["script"] = Path(command[1]).read_text()
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(XCMS.subprocess, "run", capture)
    XCMS.data_preprocessing_xcms_impl(str(tmp_path), str(tmp_path / "out"), extract_ms2=True)
    monkeypatch.undo()
    script = captured["script"]
    # Execute the actual generated transformation with an observable matrix,
    # bypassing peak detection which is a different proof boundary.
    blank_block = script.split("# ============================= official blank flag + compatibility correction =============================")[1]
    blank_block = blank_block.split("# Canonical XCMS artifacts")[0]
    selected_block = script.split("selected_ids <- rownames(feature_matrix)[keep_final]", 1)[1]
    selected_block = selected_block.split("# ============================= Official feature-aware MS2 extraction")[0]
    export_block = script.split("# ============================= final feature table =============================", 1)[1]
    export_block = export_block.split("\n} else {\n    if (exists(\"intensity_corrected\")", 1)[0]
    preamble = '''
feature_matrix <- matrix(c(100,200,NA,NA, 120,220,10,10, 10,10,100,100),
 nrow=3, byrow=TRUE, dimnames=list(c("no_blank","observed","contaminant"),c("s1","s2","b1","b2")))
feature_def <- data.frame(mzmed=c(100,200,300),rtmed=c(10,20,30),row.names=rownames(feature_matrix))
blank_idx <- 3:4; sample_idx <- 1:2; blank_ratio_threshold <- 2
qs_lines <- character();
'''
    paths = f'''
output_dir <- "{tmp_path.as_posix()}"
output_csv <- file.path(output_dir,"feature_table.csv")
output_ms1_csv <- file.path(output_dir,"feature_table_ms1.csv")
output_ms2_csv <- file.path(output_dir,"feature_table_ms2.csv")
'''
    fixture = tmp_path / "matrix_contract.R"
    fixture.write_text(preamble + paths + blank_block
                       + "\nselected_ids <- rownames(feature_matrix)[keep_final]\n"
                       + selected_block + '\nsuccess_ids <- "observed"\n' + export_block)
    result = real_run([_get_rscript(), str(fixture)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    full = pd.read_csv(tmp_path / "feature_table.csv").set_index("feature_id")
    assert full.index.tolist() == ["no_blank", "observed"]
    np.testing.assert_array_equal(full.loc["no_blank", ["s1", "s2"]], [100, 200])
    np.testing.assert_array_equal(full.loc["observed", ["s1", "s2"]], [110, 210])
    assert pd.read_csv(tmp_path / "feature_table_ms2.csv").feature_id.tolist() == ["observed"]
    assert full.equals(pd.read_csv(tmp_path / "feature_table_ms1.csv").set_index("feature_id"))


def test_cosine_candidates_have_mass_error_and_do_not_admit_wrong_precursor(tmp_path):
    query = tmp_path / "query"
    query.mkdir()
    (query / "differential_spectra.mgf").write_text(
        "BEGIN IONS\nTITLE=f1\nPEPMASS=100\n50 100\n60 50\n70 30\nEND IONS\n")
    (query / "differential_feature_table.csv").write_text("feature_id,mz\nf1,100\n")
    reference = tmp_path / "reference.msp"
    reference.write_text(
        "Name: valid\nPrecursormz: 100.005\nNum Peaks: 3\n50 100\n60 50\n70 30\n\n"
        "Name: invalid\nPrecursormz: 105\nNum Peaks: 3\n50 100\n60 50\n70 30\n")
    out = tmp_path / "matches"
    library_match_cosine_impl(str(query), str(out), reference_path=str(reference), min_match_peaks=3)
    rows = pd.read_csv(out / "library_match_cosine_result.csv")
    assert rows["match"].tolist() == ["valid"]
    audit = pd.read_csv(out / "library_match_cosine_candidate_audit.csv")
    assert audit.precursor_delta_da.iloc[0] == pytest.approx(0.005)
    assert audit.evidence_level.tolist() == ["spectral_library_candidate"]
