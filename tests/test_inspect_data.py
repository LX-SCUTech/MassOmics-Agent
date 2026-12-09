from pathlib import Path

from plan.inspect_data import (
    _sniff_file,
    acquisition_sample_facts,
    detect,
    quantitative_matrix_facts,
    recommend,
    write_acquisition_samples_csv,
)
from plan.planner import Planner
from src.tools.MZmine import _build_mzmine_cmd, _detect_mzmine_version


def test_thermo_raw_file_is_detected_as_lcms_vendor_data(tmp_path: Path):
    raw_path = tmp_path / "sample.raw"
    raw_path.write_bytes(b"Finnigan Xcalibur_System Q Exactive Focus Orbitrap")

    item = _sniff_file(str(raw_path))
    assert item["stage"] == "raw"
    assert item["kind"] == "lcms_vendor_file"
    assert item["platform"] == "lcms"

    files, overall = detect(str(tmp_path))
    assert overall["stage"] == "raw"
    assert any(step["key"] == "转换/特征提取" for step in recommend(
        overall, "LC-MS 非靶向分析", files
    ))


def test_local_reference_path_is_loaded_into_planner_context(tmp_path: Path):
    reference = tmp_path / "paper.md"
    reference.write_text("MZmine 4.3.0; GNPS FBMN; 200 permutations", encoding="utf-8")

    context = Planner._reference_context(f"论文资料：{reference}")
    assert str(reference) in context
    assert "MZmine 4.3.0" in context


def test_mzmine_version_detection_prefers_explicit_mzmine_marker(monkeypatch):
    class Result:
        stdout = "openjdk version \\\"23.0.2\\\""
        stderr = "Starting mzmine 4.7.30 libraries: 4-NONE"

    monkeypatch.setattr("src.tools.MZmine.subprocess.run", lambda *args, **kwargs: Result())
    assert _detect_mzmine_version("mzmine", "auto") == "4"


def test_mzmine_command_accepts_user_file(monkeypatch, tmp_path: Path):
    user_file = tmp_path / "user.mzuser"
    user_file.write_text("placeholder", encoding="utf-8")
    monkeypatch.delenv("MZMINE_USER_FILE", raising=False)

    command = _build_mzmine_cmd(
        "/usr/bin/mzmine", "/tmp/job.mzbatch", "4", mzmine_user=str(user_file)
    )
    assert command[-2:] == ["-user", str(user_file)]


def _write_mzml(path: Path, timestamp: str):
    path.write_text(
        '<mzML xmlns="http://psi.hupo.org/ms/mzml">'
        f'<run id="run1" startTimeStamp="{timestamp}">'
        '<spectrumList count="0"/></run></mzML>',
        encoding="utf-8",
    )


def test_acquisition_order_uses_real_timestamp_not_filenames(tmp_path: Path):
    _write_mzml(tmp_path / "A_sample.mzML", "2024-05-01T10:00:00Z")
    _write_mzml(tmp_path / "B_sample.mzML", "2024-05-01T09:00:00Z")
    _files, overall = detect(str(tmp_path))

    facts = overall["acquisition_samples"]
    assert facts["status"] == "observed"
    samples = {record["sample_id"]: record for record in facts["samples"]}
    assert samples["B_sample"]["acquisition_order"] == 1
    assert samples["A_sample"]["acquisition_order"] == 2
    assert facts["order_source"] == "explicit acquisition timestamp"
    # 不推断 batch/分组
    assert "batch" not in overall
    assert overall["injection_order"]["status"] == "unavailable"


def test_acquisition_timezone_is_normalized_to_utc():
    facts = acquisition_sample_facts([("/x/S1.mzML", "2024-05-01T10:00:00+08:00")])
    record = facts["samples"][0]
    assert record["utc_offset_minutes"] == 480
    assert record["timestamp_utc"].startswith("2024-05-01T02:00:00")
    assert record["acquisition_order"] == 1


def test_duplicate_and_missing_timezone_do_not_fabricate_order():
    duplicated = acquisition_sample_facts([
        ("/x/A.mzML", "2024-05-01T10:00:00Z"),
        ("/x/B.mzML", "2024-05-01T10:00:00Z"),
    ])
    assert duplicated["status"] == "partial"
    assert all(record["acquisition_order"] is None for record in duplicated["samples"])
    assert any(item["type"] == "duplicate_timestamp" for item in duplicated["order_conflicts"])

    missing_tz = acquisition_sample_facts([("/x/A.mzML", "2024-05-01T10:00:00")])
    record = missing_tz["samples"][0]
    assert record["timezone_status"] == "timezone_unknown"
    assert record["acquisition_order"] is None
    assert missing_tz["order_source"] is None


def test_acquisition_samples_csv_is_written_as_provenance(tmp_path: Path):
    facts = acquisition_sample_facts([("/x/S1.mzML", "2024-05-01T10:00:00Z")])
    path = write_acquisition_samples_csv(str(tmp_path), facts["samples"])
    assert Path(path).is_file()
    assert Path(path).name == "acquisition_samples.csv"
    assert Path(path).parent.name == "_provenance"
    text = Path(path).read_text(encoding="utf-8")
    assert "S1" in text.splitlines()[1]


def test_quantitative_matrix_facts_handles_empty_and_whitespace_csv(tmp_path: Path):
    for name, contents in (("empty.csv", ""), ("blank.csv", " \n\t\n")):
        source = tmp_path / name
        source.write_text(contents, encoding="utf-8")
        facts = quantitative_matrix_facts(str(source))["matrix_mapping"]
        assert facts["status"] == "invalid_input"
        assert facts["reason"] == "matrix input is empty or has no header"


def test_quantitative_matrix_facts_reports_empty_metadata_without_index_error(tmp_path: Path):
    source = tmp_path / "matrix.csv"
    source.write_text("Feature,S1,S2\nf1,1,2\n", encoding="utf-8")
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("", encoding="utf-8")

    facts = quantitative_matrix_facts(str(source), str(metadata))["matrix_mapping"]
    assert facts["status"] == "invalid_input"
    assert facts["reason"] == "metadata input is empty or has no header"

