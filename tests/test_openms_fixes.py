import base64
import os
import struct
import subprocess
import zlib
from types import SimpleNamespace

import pytest

from src.tools import OpenMS


def _binary(values, fmt="d"):
    raw = struct.pack(f"<{len(values)}{fmt}", *values)
    return base64.b64encode(zlib.compress(raw)).decode()


def test_extract_peaks_uses_array_type_precision_and_zlib(tmp_path):
    mz = _binary([100.0, 101.0], "d")
    intensity = _binary([10.0, 20.0], "f")
    path = tmp_path / "test.mzML"
    path.write_text(
        """<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList>
<spectrum id="scan=1"><cvParam accession="MS:1000511" value="1"/>
<scanList><scan><cvParam accession="MS:1000016" value="2" unitAccession="UO:0000031"/></scan></scanList>
<binaryDataArrayList count="2">
<binaryDataArray><cvParam accession="MS:1000514"/><cvParam accession="MS:1000523"/><cvParam accession="MS:1000574"/><binary>"""
        + mz
        + """</binary></binaryDataArray>
<binaryDataArray><cvParam accession="MS:1000515"/><cvParam accession="MS:1000521"/><cvParam accession="MS:1000574"/><binary>"""
        + intensity
        + """</binary></binaryDataArray>
</binaryDataArrayList></spectrum></spectrumList></run></mzML>""",
        encoding="utf-8",
    )

    peaks = OpenMS._extract_peaks_from_mzml(str(path), "test")
    assert [peak["mz"] for peak in peaks] == [100.0, 101.0]
    assert [peak["intensity"] for peak in peaks] == pytest.approx([10.0, 20.0])
    assert all(peak["rt"] == 120.0 for peak in peaks)


def test_extract_peaks_rejects_numpress(tmp_path):
    path = tmp_path / "numpress.mzML"
    path.write_text(
        """<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList>
<spectrum id="scan=1"><binaryDataArrayList><binaryDataArray>
<cvParam accession="MS:1000514"/><cvParam accession="MS:1002312"/><binary>AA==</binary>
</binaryDataArray></binaryDataArrayList></spectrum></spectrumList></run></mzML>""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Numpress"):
        OpenMS._extract_peaks_from_mzml(str(path), "test")


def test_extract_peaks_can_filter_to_centroid_ms_levels(tmp_path):
    mz = _binary([100.0], "d")
    intensity = _binary([10.0], "d")
    path = tmp_path / "mixed.mzML"
    path.write_text(
        """<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList>
<spectrum id="centroid"><cvParam accession="MS:1000127"/><cvParam accession="MS:1000511" value="1"/>
<binaryDataArrayList><binaryDataArray><cvParam accession="MS:1000514"/><cvParam accession="MS:1000523"/><cvParam accession="MS:1000574"/><binary>"""
        + mz
        + """</binary></binaryDataArray><binaryDataArray><cvParam accession="MS:1000515"/><cvParam accession="MS:1000523"/><cvParam accession="MS:1000574"/><binary>"""
        + intensity
        + """</binary></binaryDataArray></binaryDataArrayList></spectrum>
<spectrum id="profile"><cvParam accession="MS:1000128"/><cvParam accession="MS:1000511" value="2"/>
<binaryDataArrayList><binaryDataArray><cvParam accession="MS:1000514"/><cvParam accession="MS:1000523"/><cvParam accession="MS:1000574"/><binary>"""
        + mz
        + """</binary></binaryDataArray><binaryDataArray><cvParam accession="MS:1000515"/><cvParam accession="MS:1000523"/><cvParam accession="MS:1000574"/><binary>"""
        + intensity
        + """</binary></binaryDataArray></binaryDataArrayList></spectrum>
</spectrumList></run></mzML>""",
        encoding="utf-8",
    )
    peaks = OpenMS._extract_peaks_from_mzml(
        str(path), "mixed", centroid_only=True, ms_levels={1}
    )
    assert len(peaks) == 1
    assert peaks[0]["ms_level"] == 1


def test_peak_picker_raises_on_nonzero_subprocess(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "sample.mzML").write_text("", encoding="utf-8")

    class Failed:
        returncode = 2
        stderr = "bad input"
        stdout = ""

    monkeypatch.setattr(OpenMS.subprocess, "run", lambda *args, **kwargs: Failed())
    with pytest.raises(RuntimeError, match="PeakPickerHiRes failed"):
        OpenMS.peak_picking_openms_impl(str(input_dir), str(tmp_path / "out"), openms_path="/bin")


def test_peak_picker_rejects_centroided_input_before_openms(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "sample.mzML").write_text(
        '<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList>'
        '<spectrum id="scan=1"><cvParam accession="MS:1000127"/>'
        '</spectrum></spectrumList></run></mzML>',
        encoding="utf-8",
    )
    monkeypatch.setattr(OpenMS.subprocess, "run", lambda *args, **kwargs: pytest.fail("OpenMS should not run"))
    with pytest.raises(ValueError, match="requires profile spectra"):
        OpenMS.peak_picking_openms_impl(
            str(input_dir), str(tmp_path / "out"), openms_path="/bin"
        )


def test_feature_finder_raises_on_nonzero_subprocess(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "sample.mzML").write_text("", encoding="utf-8")

    class Failed:
        returncode = 2
        stderr = "bad input"
        stdout = ""

    monkeypatch.setattr(OpenMS.subprocess, "run", lambda *args, **kwargs: Failed())
    with pytest.raises(RuntimeError, match="FeatureFinderMetabo failed"):
        OpenMS.feature_detection_openms_featurefinder_impl(
            str(input_dir), str(tmp_path / "out"), openms_path="/bin"
        )


def test_pipeline_captures_shell_output_without_leaking_to_stdout(tmp_path, monkeypatch, capsys):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    for name in ("sample1", "sample2"):
        (input_dir / f"{name}.mzML").write_text("", encoding="utf-8")
    output_dir = tmp_path / "out"

    def succeed(*args, **kwargs):
        assert kwargs["capture_output"] is True
        for name in ("sample1", "sample2"):
            for subdir, suffix, content in (
                ("featureXML", ".featureXML", "<featureMap/>"),
                ("aligned", "_aligned.featureXML", "<featureMap/>"),
                ("trafo", ".trafoXML", "<TransformationXML/>"),
            ):
                path = output_dir / subdir / f"{name}{suffix}"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8")
        consensus = output_dir / "consensus" / "consensus.consensusXML"
        consensus.parent.mkdir(parents=True, exist_ok=True)
        consensus.write_text(
            '<consensusXML><mapList count="2">'
            '<map id="0" name="sample1_aligned.featureXML"/>'
            '<map id="1" name="sample2_aligned.featureXML"/>'
            '</mapList><consensusElementList><consensusElement id="e1">'
            '<centroid mz="100" rt="10" it="5"/><groupedElementList>'
            '<element map="0" it="5"/><element map="1" it="7"/>'
            '</groupedElementList></consensusElement></consensusElementList></consensusXML>',
            encoding="utf-8",
        )
        (output_dir / "feature_table.csv").write_text("native output\n", encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="=== 峰检测（质心化 + FeatureFinder）===\n", stderr="")

    monkeypatch.setattr(OpenMS.subprocess, "run", succeed)
    OpenMS.data_preprocessing_openms_impl(str(input_dir), str(output_dir), openms_path="/bin")
    assert "=== 峰检测（质心化 + FeatureFinder）===" not in capsys.readouterr().out


def test_pipeline_includes_captured_output_in_failure(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    for name in ("sample1", "sample2"):
        (input_dir / f"{name}.mzML").write_text("", encoding="utf-8")

    def fail(*args, **kwargs):
        assert kwargs["capture_output"] is True
        raise subprocess.CalledProcessError(
            127, args[0], output="=== 峰检测阶段 ===", stderr="PeakPickerHiRes: command not found"
        )

    monkeypatch.setattr(OpenMS.subprocess, "run", fail)
    with pytest.raises(RuntimeError) as error:
        OpenMS.data_preprocessing_openms_impl(
            str(input_dir), str(tmp_path / "out"), openms_path="/bin"
        )
    assert "exit code 127" in str(error.value)
    assert "=== 峰检测阶段 ===" in str(error.value)
    assert "PeakPickerHiRes: command not found" in str(error.value)


def test_pipeline_rejects_single_input_before_openms(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "sample.mzML").write_text("", encoding="utf-8")
    monkeypatch.setattr(OpenMS.subprocess, "run", lambda *args, **kwargs: pytest.fail("OpenMS should not run"))
    with pytest.raises(ValueError, match="at least 2 mzML inputs"):
        OpenMS.data_preprocessing_openms_impl(
            str(input_dir), str(tmp_path / "out"), openms_path="/bin"
        )


def test_peak_group_alignment_uses_single_multi_value_flags(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    for name in ("a.featureXML", "b.featureXML"):
        (input_dir / name).write_text("<featureMap/>", encoding="utf-8")

    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if "MapAlignerPoseClustering" in cmd[0]:
            for flag in ("-out", "-trafo_out"):
                start = cmd.index(flag) + 1
                end = next((i for i in range(start, len(cmd)) if cmd[i].startswith("-")), len(cmd))
                for path in cmd[start:end]:
                    os.makedirs(os.path.dirname(path), exist_ok=True)
                    open(path, "w", encoding="utf-8").write("ok")
        elif "FeatureLinkerUnlabeled" in cmd[0]:
            out = cmd[cmd.index("-out") + 1]
            os.makedirs(os.path.dirname(out), exist_ok=True)
            open(out, "w", encoding="utf-8").write(
                '<consensusXML><mapList count="2"><map id="0" name="a.featureXML"/>'
                '<map id="1" name="b.featureXML"/></mapList><consensusElementList>'
                '<consensusElement id="e_1"><centroid mz="100" rt="10" it="5"/>'
                '<groupedElementList><element map="0" it="5"/></groupedElementList>'
                '</consensusElement></consensusElementList></consensusXML>'
            )
        else:
            out = cmd[cmd.index("-out") + 1]
            open(out, "w", encoding="utf-8").write("CONSENSUS,header\n")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(OpenMS.subprocess, "run", fake_run)
    OpenMS.peak_group_alignment_openms_impl(
        str(input_dir), str(output_dir), openms_path="/bin", threads=1
    )

    align_cmd, link_cmd, export_cmd = calls
    assert align_cmd[align_cmd.index("-in") + 1:align_cmd.index("-out")] == [
        str(input_dir / "a.featureXML"), str(input_dir / "b.featureXML")
    ]
    assert link_cmd[link_cmd.index("-in") + 1:link_cmd.index("-out")] == [
        str(output_dir / "aligned" / "a_aligned.featureXML"),
        str(output_dir / "aligned" / "b_aligned.featureXML"),
    ]
    assert export_cmd[export_cmd.index("-in") + 1] == str(
        output_dir / "consensus_map.consensusXML"
    )


def test_peak_group_alignment_does_not_fallback_after_mapalign_failure(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    for name in ("a.featureXML", "b.featureXML"):
        (input_dir / name).write_text("<featureMap/>", encoding="utf-8")

    def fail_mapalign(cmd, **kwargs):
        return SimpleNamespace(returncode=2, stdout="", stderr="map failed")

    monkeypatch.setattr(OpenMS.subprocess, "run", fail_mapalign)
    with pytest.raises(RuntimeError, match="MapAlignerPoseClustering failed"):
        OpenMS.peak_group_alignment_openms_impl(
            str(input_dir), str(tmp_path / "out"), openms_path="/bin"
        )


def test_convert_rejects_empty_input(tmp_path):
    with pytest.raises(FileNotFoundError):
        OpenMS.convert_raw_to_mzml_OpenMS_FileConverter_impl(
            str(tmp_path), str(tmp_path / "out"), openms_path="/bin"
        )


def test_convert_rejects_mzxml_scan_count_mismatch(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    output_dir = tmp_path / "out"
    input_dir.mkdir()
    (input_dir / "sample.mzML").write_text(
        '<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList>'
        '<spectrum id="1"/></spectrumList></run></mzML>',
        encoding="utf-8",
    )

    def fake_run(cmd, **kwargs):
        output = cmd[cmd.index("-out") + 1]
        os.makedirs(os.path.dirname(output), exist_ok=True)
        open(output, "w", encoding="utf-8").write(
            '<mzXML><msRun><scan num="1"/><scan num="2"/></msRun></mzXML>'
        )
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(OpenMS.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="scan count mismatch"):
        OpenMS.convert_raw_to_mzml_OpenMS_FileConverter_impl(
            str(input_dir), str(output_dir), output_format="mzXML", openms_path="/bin"
        )


def test_isotope_raises_on_decharger_failure(tmp_path, monkeypatch):
    input_dir = tmp_path / "in"
    input_dir.mkdir()
    (input_dir / "sample.featureXML").write_text("<featureMap/>", encoding="utf-8")

    monkeypatch.setattr(
        OpenMS.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=2, stdout="", stderr="decharger failed"),
    )
    with pytest.raises(RuntimeError, match="MetaboliteAdductDecharger failed"):
        OpenMS.isotope_analysis_openms_impl(
            str(input_dir), str(tmp_path / "out"), openms_path="/bin"
        )
