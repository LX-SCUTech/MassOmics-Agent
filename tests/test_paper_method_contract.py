"""Paper method evidence must not silently become executable parameters."""

import hashlib

import pytest

from plan.corpus import CorpusSource, build_chunks
from plan import planner_extension as extension
from plan.skill_loader import _skill_provenance, load_skill_text


def test_explicit_alignment_metadata_overrides_path_and_detection_keywords():
    text = """domain: workflow
source_type: tool_reference
platform: lcms
data_stage: converted
analysis_stage: peak_alignment
source_id: RESOURCE:xcms-alignment
title: Alignment method
centWave peak detection precedes Obiwarp retention time alignment.
"""
    chunk = build_chunks(CorpusSource("XCMS.txt", text))[0]
    assert (chunk.domain, chunk.source_type, chunk.platform, chunk.data_stage,
            chunk.analysis_stage, chunk.source_id) == (
                "workflow", "tool_reference", "lcms", "converted",
                "peak_alignment", "RESOURCE:xcms-alignment")
    assert chunk.content_hash == hashlib.sha256(chunk.text.encode()).hexdigest()
    assert not chunk.quarantined


@pytest.mark.parametrize("declaration,field", [
    ("domain: other", "domain"),
    ("platform: proteomics", "platform"),
    ("data_stage: magic", "data_stage"),
    ("analysis_stage: format_conversion", "analysis_stage"),
    ("source_type: approved", "source_type"),
    ("source_id: unknown", "source_id"),
    ("source_id: FILE:../reviewed.txt", "source_id"),
    ("analysis_stage: peak_alignment\nanalysis_stage: feature_detection", "analysis_stage"),
])
def test_invalid_explicit_metadata_is_quarantined(declaration, field):
    chunk = build_chunks(CorpusSource("XCMS.txt", declaration + "\nLC-MS centWave peak detection"))[0]
    assert chunk.quarantined
    assert f"invalid_metadata_{field}" in chunk.quarantine_reasons


def test_frontmatter_metadata_is_supported_without_rewriting_hash():
    text = """---
metadata:
  domain: workflow
  source_type: tool_reference
  analysis_stage: peak_alignment
---
LC-MS centWave peak detection; reference alignment procedure.
"""
    chunk = build_chunks(CorpusSource("XCMS.txt", text))[0]
    assert chunk.domain == "workflow"
    assert chunk.analysis_stage == "peak_alignment"
    assert chunk.content_hash == hashlib.sha256(text.strip().encode()).hexdigest()


def test_legacy_parameter_block_shape_is_preserved(monkeypatch):
    monkeypatch.setattr(extension, "_registry_param_names", lambda tool: {"ppm"})
    assert extension.parse_skill_requirements("```yaml\nxcms:\n  ppm: 15\n```") == [{
        "tool": "xcms", "parameter": "ppm", "requested_value": 15,
        "requirement": "recommended", "source_detail": "", "status": "supported",
    }]


@pytest.mark.parametrize("declaration,status", [
    ("{value: 15, evidence_kind: not_reported}", "not_reported"),
    ("{evidence_kind: not_reported}", "not_reported"),
    ("not_reported", "not_reported"),
    ("{value: 15, method_relation: related_method}", "reference_only"),
    ("{value: 15, method_relation: alternative_method}", "reference_only"),
    ("{value: 15, evidence_kind: invented}", "invalid_declaration"),
    ("{value: 15, method_relation: invented}", "invalid_declaration"),
    ("{value: 15, evidence_kind: [protocol_start]}", "invalid_declaration"),
])
def test_non_executable_evidence_retains_gap_without_injecting(monkeypatch, declaration, status):
    monkeypatch.setattr(extension, "_registry_param_names", lambda tool: {"ppm"})
    text = f"```yaml\nxcms:\n  ppm: {declaration}\n```"
    plan = {"steps": [{"tools": ["xcms"], "tool_parameters": {"xcms": {}}}]}
    extension.inject_skill_parameters(plan, "paper", text)
    assert plan["steps"][0]["tool_parameters"]["xcms"] == {}
    assert plan["method_trace"]["method_requirements"][0]["status"] == status
    assert extension.parse_skill_param_blocks(text) == {}


@pytest.mark.parametrize("relation", ["direct_method", "component_method"])
def test_direct_and_component_only_inject_registered_fields(monkeypatch, relation):
    monkeypatch.setattr(extension, "_registry_param_names", lambda tool: {"ppm"})
    text = f"""```yaml
xcms:
  ppm: {{value: 15, method_relation: {relation}, evidence_kind: protocol_start, unit: ppm}}
  missing_api: {{value: 2, method_relation: {relation}}}
```"""
    assert extension.parse_skill_param_blocks(text) == {"xcms": {"ppm": 15}}
    records = extension.parse_skill_requirements(text)
    assert records[0]["unit"] == "ppm"
    assert records[1]["status"] == "unsupported"


def test_global_related_method_cannot_be_promoted_by_parameter(monkeypatch):
    monkeypatch.setattr(extension, "_registry_param_names", lambda tool: {"ppm"})
    text = """---
metadata:
  method_relation: related_method
---
```yaml
xcms:
  ppm: {value: 15, method_relation: direct_method}
```
"""
    assert extension.parse_skill_param_blocks(text) == {}
    record = extension.parse_skill_requirements(text)[0]
    assert record["method_relation"] == "related_method"


def test_bom_skill_frontmatter_preserves_actual_source_path(tmp_path):
    path = tmp_path / "SKILL.md"
    text = "\ufeff---\nmetadata:\n  source_type: tool_reference\n  source_path: forged.md\n---\n"
    metadata = _skill_provenance(text, path, "example")
    assert metadata["source_type"] == "tool_reference"
    assert metadata["source_path"] == str(path)


def test_skill_review_uses_explicit_manifest_and_exact_content(monkeypatch, tmp_path):
    import json

    root = tmp_path / "skills"
    path = root / "reviewed" / "SKILL.md"
    path.parent.mkdir(parents=True)
    text = "---\nmetadata:\n  source_type: tool_reference\n---\n# LC-MS tool contract\n"
    path.write_text(text)
    review = tmp_path / "review.json"
    review.write_text(json.dumps({"schema_version": "moa-source-review-v1", "entries": [{
        "source_path": str(path), "content_hash": hashlib.sha256(text.encode()).hexdigest(),
        "source_type": "tool_reference", "review_status": "approved", "original_source": "official",
        "reviewer": "test", "reviewed_at": "2026-10-14", "scope": "tool contract",
    }]}))
    monkeypatch.setenv("MOA_SKILLS_DIR", str(root))
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(tmp_path / "unrelated.json"))
    assert load_skill_text("reviewed", knowledge_policy="generic_only", source_review_manifest=review) == text
    assert load_skill_text("reviewed", knowledge_policy="generic_only", source_review_manifest="") == ""
    path.write_text(text + "Changed source\n")
    assert load_skill_text("reviewed", knowledge_policy="generic_only", source_review_manifest=review) == ""
