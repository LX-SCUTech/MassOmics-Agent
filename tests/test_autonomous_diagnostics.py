from plan.inspect_data import _sniff_file, detect, metadata_facts, recommend
from plan.validate_tools import compile_semantic_plan


def test_filename_cannot_supply_raw_platform_or_roles(tmp_path):
    raw = tmp_path / "Orbitrap_QC_positive.raw"
    raw.write_bytes(b"unidentified format")
    item = _sniff_file(str(raw))
    assert item["platform"] is None
    _, overall = detect(str(tmp_path))
    assert overall["sample_groups"] == []
    assert overall["sample_roles"]["status"] == "unavailable"
    assert all(not step["tools"] for step in recommend(overall, "LC-MS", [item]))


def test_empty_named_file_and_vendor_extension_cannot_supply_platform(tmp_path):
    empty = tmp_path / "lcms_QC.raw"
    empty.touch()
    vendor = tmp_path / "LCMS.d"
    vendor.mkdir()
    _, overall = detect(str(tmp_path))
    assert overall["platform"] is None


def test_missing_role_metadata_cannot_claim_qc_absent(tmp_path):
    from plan.diagnostic import _sample_role_index
    metadata = tmp_path / "metadata.csv"
    metadata.write_text("Sample,Group\nQC1,QC\nA,Case\n")
    index, reason = _sample_role_index(str(metadata))
    assert index == {}
    assert "unavailable" in reason


def test_mzml_scan_facts_are_read_from_cv_terms(tmp_path):
    mzml = tmp_path / "unknown.mzML"
    mzml.write_text('<mzML><spectrum><cvParam accession="MS:1000511" value="2"/>'
                    '<cvParam accession="MS:1000127"/><cvParam accession="MS:1000130"/>'
                    '</spectrum></mzML>')
    _, overall = detect(str(mzml))
    assert overall["ms1_ms2"]["value"] == ["2"]
    assert overall["profile_centroid"]["value"] == ["centroid"]
    assert overall["polarity"]["value"] == ["positive"]


def test_explicit_metadata_preserves_roles_groups_order(tmp_path):
    meta = tmp_path / "meta.csv"
    meta.write_text("Sample,Group,Role,Batch,Injection_Order\na,A,sample,B1,1\nb,A,sample,B1,2\nq,Q,qc,B1,3\n")
    facts = metadata_facts(str(meta))
    assert facts["replicates"]["value"] == {"A": 2}
    assert facts["sample_roles"]["value"]["q"] == "qc"
    assert facts["injection_order"]["value"]["q"] == "3"


def test_no_stage_default_routes_are_restored_by_compilation():
    for stage in ("feature_detection", "statistical_analysis", "peak_alignment", "library_matching"):
        plan = {"goal": "g", "steps": [{"step_number": 1, "stage": stage,
                 "tools": [], "description": "compare feasible methods"}]}
        compiled = compile_semantic_plan(plan)
        assert compiled["steps"][0]["tools"] == []
