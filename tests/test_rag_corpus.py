import hashlib

import pytest

from plan.corpus import (
    PARSER_VERSION,
    CorpusChunk,
    CorpusSource,
    _split_long,
    build_chunks,
    classify_analysis_stage,
    classify_domain,
    deduplicate_chunks,
    extract_explicit_identity,
    extract_source_identity,
)


def test_low_quality_recipe_is_quarantined_with_stable_source():
    text = """========== reproducibility_recipe entry ==========
paper_title: Review without a workflow
source_paper: Example et al. (2020), DOI: 10.1000/example, PMID: 12345
overall_reproducibility_score: 30/100
workflow_steps: 0
"""

    chunks = build_chunks(CorpusSource("repro_recipes/recipe_example.txt", text))

    assert len(chunks) == 1
    assert chunks[0].domain == "method_param"
    assert chunks[0].quality_score == 30
    assert chunks[0].quarantined is True
    assert chunks[0].source_id == "DOI:10.1000/example"


def test_cleaned_workflow_uses_quality_scores_and_workflow_domain():
    text = """========== paper_workflow entry 1 ==========
related_tool: XCMS
sample_description: Untargeted LC-MS plasma metabolomics with pooled QC samples.
complete_workflow_description: mzML files were processed using centWave peak detection.
source_paper: Example et al. (2024), DOI: 10.1000/xcms, PMID: 999
# quality_scores: completeness=8, parameter_specificity=7, reproducibility=9
"""

    chunk = build_chunks(CorpusSource("cleaned_workflows/XCMS_workflows.txt", text))[0]

    assert chunk.domain == "workflow"
    assert chunk.platform == "lcms"
    assert chunk.analysis_stage == "feature_detection"
    assert chunk.quality_score == 80
    assert chunk.quarantined is False
    assert chunk.tool == "XCMS"


def test_chunk_metadata_sanitizes_source_path_and_adds_content_hash_and_tool():
    text = "LC-MS metabolomics centWave peak detection parameter ppm 15"

    chunk = build_chunks(CorpusSource("/private/MOA_test/softwares_database/XCMS.txt", text))[0]
    metadata = chunk.metadata(index_version="test-v2")

    assert chunk.source_path == "XCMS.txt"
    assert chunk.source_id == "FILE:XCMS.txt"
    assert chunk.tool == "XCMS"
    assert chunk.content_hash == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert metadata["content_hash"] == chunk.content_hash
    assert "/private" not in str(metadata)

    traversal = build_chunks(CorpusSource("softwares_database/../../secrets/private.txt", text))[0]
    assert traversal.source_path == "private.txt"
    assert ".." not in traversal.source_id


def test_exact_deduplication_keeps_whitespace_distinct_and_prefers_active_chunk():
    exact = "LC-MS metabolomics XCMS centWave peak detection"
    whitespace_variant = "LC-MS metabolomics XCMS  centWave peak detection"
    quarantined_text = """========== figure_catalog entry ==========
paper_title: LC-MS metabolomics XCMS centWave peak detection
is_research_plot: False
"""
    chunks = [
        *build_chunks(CorpusSource("XCMS.txt", exact)),
        *build_chunks(CorpusSource("copy.txt", exact)),
        *build_chunks(CorpusSource("variant.txt", whitespace_variant)),
        *build_chunks(CorpusSource("figure_catalog.txt", quarantined_text)),
        *build_chunks(CorpusSource("notes.txt", quarantined_text)),
    ]

    deduplicated = deduplicate_chunks(chunks)

    assert len(deduplicated) == 3
    assert {chunk.text for chunk in deduplicated} == {exact, whitespace_variant, quarantined_text.strip()}
    selected = next(chunk for chunk in deduplicated if chunk.text == quarantined_text.strip())
    assert selected.quarantined is True
    assert "non_research_figure" in selected.quarantine_reasons


def test_non_metabolomics_figure_is_quarantined_but_metabolomics_figure_is_active():
    unrelated = """========== figure_catalog entry ==========
paper_title: Brain MRI classification
figure_type: MRI image
visual_description: MRI and EEG classification results.
is_research_plot: True
"""
    relevant = """========== figure_catalog entry ==========
paper_title: LC-MS metabolomics study
figure_type: volcano plot
visual_description: Differential metabolites plotted by fold change and adjusted p value.
is_research_plot: True
"""

    unrelated_chunk = build_chunks(CorpusSource("figure_catalog.txt", unrelated))[0]
    relevant_chunk = build_chunks(CorpusSource("figure_catalog.txt", relevant))[0]

    assert unrelated_chunk.domain == "figure_report"
    assert unrelated_chunk.quarantined is True
    assert "cross_domain" in unrelated_chunk.quarantine_reasons
    assert relevant_chunk.quarantined is False


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("figure_index.txt", "figure_report"),
        ("paper_workflows/XCMS_workflows.txt", "workflow"),
        ("cleaned_workflows/GNPS_workflows.txt", "workflow"),
        ("repro_recipes/recipe_x.txt", "method_param"),
        ("XCMS.txt", "method_param"),
    ],
)
def test_domain_classification(path, expected):
    assert classify_domain(path) == expected


def test_source_identity_prefers_doi_then_pmid_then_path():
    assert extract_source_identity("source_paper: A, DOI: 10.1/ABC, PMID: 123", "x") == "DOI:10.1/ABC"
    assert extract_source_identity("source_paper: A (DOI: 10.1/ABC)", "x") == "DOI:10.1/ABC"
    assert extract_source_identity("source_paper: A, PMID: 123", "x") == "PMID:123"
    assert extract_source_identity("no citation", "safe/path.txt") == "FILE:safe/path.txt"


def test_analysis_stage_uses_specific_method_terms():
    assert classify_analysis_stage("centWave peak detection and feature finding") == "feature_detection"
    assert classify_analysis_stage("pooled QC signal drift batch correction") == "batch_correction"
    assert classify_analysis_stage("pathway enrichment KEGG") == "pathway_analysis"


def test_guide_and_qc_paths_have_explicit_stage_contracts():
    report = build_chunks(CorpusSource(
        "biological_interpretation_guide.md",
        "Metabolomics report writing, biological interpretation, and pathway limitations.",
    ))[0]
    qc = build_chunks(CorpusSource(
        "quality_control_standards.md",
        "LC-MS pooled QC RSD acceptance and signal drift rules.",
    ))[0]

    assert (report.data_stage, report.analysis_stage) == ("analysis_results", "reporting")
    assert (qc.data_stage, qc.analysis_stage) == ("peak_table", "quality_control")


def test_aggregate_dict_rows_do_not_inherit_each_others_doi():
    text = (
        "{'sample_description': 'LC-MS plasma', 'doi': '10.1000/paperA', "
        "'process_procedure_description': 'softwares: package DOI: 10.5281/zenodo.aaa'}\n"
        "{'sample_description': 'GC-MS serum', "
        "'process_procedure_description': 'softwares: package DOI: 10.5281/zenodo.bbb'}\n"
    )

    chunks = build_chunks(CorpusSource("literature_summary.txt", text))

    assert len(chunks) == 2
    assert chunks[0].source_id == "DOI:10.1000/paperA"
    assert chunks[0].source_identity_status == "explicit"
    assert chunks[1].source_id.startswith("FILE:literature_summary.txt#")
    assert chunks[1].source_identity_status == "unknown"
    assert all("10.5281" not in chunk.source_id for chunk in chunks)
    assert chunks[0].entry_id != chunks[1].entry_id
    assert chunks[1].source_line == 2


def test_aggregate_software_doi_in_prose_is_not_paper_identity():
    text = (
        "{'sample_description': 'LC-MS', "
        "'process_procedure_description': 'ran DOI: 10.5281/zenodo.123 software'}\n"
    )

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.source_id.startswith("FILE:literature_summary.txt#")
    assert "10.5281" not in chunk.source_id
    assert chunk.source_identity_status == "unknown"
    assert chunk.evidence_kind == "aggregate_field_text"
    assert chunk.parser_version == PARSER_VERSION


def test_aggregate_co_identifiers_resolve_to_doi_without_quarantine():
    text = (
        "{'sample_description': 'LC-MS plasma', 'doi': '10.1000/paperA', "
        "'pmid': '12345', 'process_procedure_description': 'software DOI: 10.5281/zenodo.aaa'}\n"
    )

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.source_id == "DOI:10.1000/paperA"
    assert chunk.source_identity_status == "explicit"
    assert chunk.quarantined is False
    assert "10.5281" not in chunk.source_id


def test_aggregate_same_namespace_conflict_is_quarantined():
    text = "{'sample_description': 'LC-MS', 'doi': '10.1000/a', 'source_paper': 'B, DOI: 10.1000/b'}\n"

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.quarantined is True
    assert "ambiguous_source_identity" in chunk.quarantine_reasons
    assert chunk.source_identity_status == "quarantined"
    assert chunk.source_id.startswith("FILE:literature_summary.txt#")
    assert "10.1000" not in chunk.source_id


def test_aggregate_pmid_only_resolves_without_doi():
    text = "{'sample_description': 'GC-MS serum', 'pmid': 'PMID: 12345'}\n"

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.source_id == "PMID:12345"
    assert chunk.source_identity_status == "explicit"
    assert chunk.quarantined is False


def test_malformed_and_multi_paper_aggregates_are_quarantined_without_doi():
    text = (
        "{'papers': [{'doi': '10.1000/a'}, {'doi': '10.1000/b'}], "
        "'sample_description': 'LC-MS'}\n"
        "{'sample_description': 'broken aggregate' \n"
    )

    chunks = build_chunks(CorpusSource("literature_summary.txt", text))

    assert len(chunks) == 2
    assert all(chunk.quarantined for chunk in chunks)
    assert chunks[0].source_identity_status == "quarantined"
    assert chunks[1].source_identity_status == "quarantined"
    assert "multi_paper_aggregate" in chunks[0].quarantine_reasons
    assert "malformed_aggregate" in chunks[1].quarantine_reasons
    assert all(chunk.source_id.startswith("FILE:literature_summary.txt#") for chunk in chunks)
    assert all("10.1000" not in chunk.source_id for chunk in chunks)
    assert chunks[0].source_line == 1
    assert chunks[1].source_line == 2


def test_figure_entry_retains_generated_evidence_kind_and_identity():
    text = (
        "========== figure_catalog entry ==========\n"
        "figure_id: fig-42\n"
        "paper_title: LC-MS volcano plot\n"
        "source_paper: Example et al., DOI: 10.1000/figure\n"
        "figure_caption: Volcano plot of differential metabolites.\n"
        "visual_description: Model-generated description of the volcano plot.\n"
        "is_research_plot: True\n"
    )

    chunk = build_chunks(CorpusSource("figure_catalog.txt", text))[0]

    assert chunk.figure_id == "fig-42"
    assert chunk.source_id == "DOI:10.1000/figure"
    assert chunk.evidence_kind == "mixed_caption_and_generated"
    assert chunk.parser_version == PARSER_VERSION
    assert chunk.entry_id
    assert chunk.source_identity_status == "explicit"
    assert chunk.source_line == 1
    assert chunk.source_span


def test_generated_visual_description_only_is_marked_generated():
    text = (
        "========== figure_catalog entry ==========\n"
        "figure_id: fig-7\n"
        "paper_title: LC-MS heatmap\n"
        "visual_description: Generated summary of the heatmap.\n"
        "is_research_plot: True\n"
    )

    chunk = build_chunks(CorpusSource("figure_catalog.txt", text))[0]

    assert chunk.evidence_kind == "generated_visual_description"


@pytest.mark.parametrize("max_chars,overlap", [(0, 0), (-5, 0), (100, 100), (100, 150), (100, -1)])
def test_split_long_rejects_invalid_bounds(max_chars, overlap):
    with pytest.raises(ValueError):
        _split_long("some text that would otherwise be split", max_chars, overlap)


def test_build_chunks_rejects_invalid_split_bounds():
    with pytest.raises(ValueError):
        build_chunks(CorpusSource("XCMS.txt", "LC-MS metabolomics"), max_chars=0, overlap=0)


def test_extract_explicit_identity_uses_only_explicit_fields():
    assert extract_explicit_identity({"doi": "10.1/a"}) == ("DOI:10.1/a", "explicit")
    assert extract_explicit_identity({"source_paper": "A, DOI: 10.1/a"}) == ("DOI:10.1/a", "explicit")
    assert extract_explicit_identity({"pmid": "12345"}) == ("PMID:12345", "explicit")
    assert extract_explicit_identity({"sample_description": "prose DOI: 10.1/software"}) == ("", "unknown")
    assert extract_explicit_identity({"doi": "10.1/a and 10.2/b"})[1] == "ambiguous"


def test_extract_explicit_identity_rejects_non_structural_doi_values():
    assert extract_explicit_identity({"doi": "unknown"}) == ("", "unknown")
    assert extract_explicit_identity({"doi": "not available"}) == ("", "unknown")
    assert extract_explicit_identity({"doi": "N/A"}) == ("", "unknown")
    assert extract_explicit_identity({"pmid": "unknown"}) == ("", "unknown")
    assert extract_explicit_identity({"source_paper": "Example et al. (2020)"}) == ("", "unknown")
    assert extract_explicit_identity({"doi": "10.1/real"}) == ("DOI:10.1/real", "explicit")


def test_extract_explicit_identity_accepts_co_identifiers_and_flags_namespace_conflicts():
    # DOI and PMID describe the same paper: co-identifiers resolve (DOI preferred).
    assert extract_explicit_identity(
        {"doi": "10.1/a", "pmid": "123"}
    ) == ("DOI:10.1/a", "explicit")
    assert extract_explicit_identity(
        {"pmid": "123", "source_paper": "A, DOI: 10.1/a"}
    ) == ("DOI:10.1/a", "explicit")
    # Only multiple *distinct* values inside one namespace are ambiguous.
    assert extract_explicit_identity(
        {"doi": "10.1/a", "source_paper": "B, DOI: 10.2/b"}
    )[1] == "ambiguous"
    assert extract_explicit_identity(
        {"pmid": "123", "source_paper": "A, PMID: 456"}
    )[1] == "ambiguous"
    # The same identifier repeated across fields is not a conflict, even if cased differently.
    assert extract_explicit_identity(
        {"doi": "10.1/a", "source_paper": "A, DOI: 10.1/a"}
    ) == ("DOI:10.1/a", "explicit")
    assert extract_explicit_identity(
        {"source_doi": "10.1/ABC", "source_paper": "A, DOI: 10.1/abc"}
    ) == ("DOI:10.1/ABC", "explicit")


def test_extract_explicit_identity_scans_all_alias_fields():
    assert extract_explicit_identity({"paper_doi": "10.1/a"}) == ("DOI:10.1/a", "explicit")
    assert extract_explicit_identity({"publication_doi": "10.1/a"}) == ("DOI:10.1/a", "explicit")
    assert extract_explicit_identity({"pubmed_id": "999"}) == ("PMID:999", "explicit")
    assert extract_explicit_identity({"paper_reference": "A, PMID: 999"}) == ("PMID:999", "explicit")
    assert extract_explicit_identity(
        {"paper_doi": "10.1/a", "source_paper": "A, DOI: 10.1/a"}
    ) == ("DOI:10.1/a", "explicit")


def test_extract_explicit_identity_requires_explicit_pmid_not_embedded_year():
    assert extract_explicit_identity({"pmid": "unknown 2020"}) == ("", "unknown")
    assert extract_explicit_identity({"pmid": "PMID: 12345"}) == ("PMID:12345", "explicit")
    assert extract_explicit_identity({"pmid": "N/A 2021"}) == ("", "unknown")


def test_aggregate_non_doi_identity_value_does_not_adopt_body_doi():
    text = (
        "{'sample_description': 'LC-MS', 'doi': 'unknown', "
        "'body': 'DOI: 10.1000/wrong'}\n"
    )

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.source_identity_status == "unknown"
    assert chunk.source_id.startswith("FILE:literature_summary.txt#")
    assert "10.1000" not in chunk.source_id


def test_malformed_only_aggregate_is_quarantined_without_body_doi():
    text = "{'sample_description': 'LC-MS', 'doi': 'unknown', 'body': 'DOI: 10.1000/wrong'\n"

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.quarantined is True
    assert "malformed_aggregate" in chunk.quarantine_reasons
    assert chunk.source_identity_status == "quarantined"
    assert chunk.source_id.startswith("FILE:literature_summary.txt#")
    assert "10.1000" not in chunk.source_id


def test_list_only_aggregate_is_quarantined_without_body_doi():
    text = "[{'sample_description': 'LC-MS', 'body': 'DOI: 10.1000/wrong'}]\n"

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.quarantined is True
    assert "malformed_aggregate" in chunk.quarantine_reasons
    assert chunk.source_id.startswith("FILE:literature_summary.txt#")
    assert "10.1000" not in chunk.source_id


def test_aggregate_false_is_research_plot_is_quarantined():
    text = "{'sample_description': 'LC-MS plasma', 'is_research_plot': False}\n"

    chunk = build_chunks(CorpusSource("literature_summary.txt", text))[0]

    assert chunk.quarantined is True
    assert "non_research_figure" in chunk.quarantine_reasons
    assert "is_research_plot: False" in chunk.text


def test_corpus_chunk_new_metadata_fields_default_for_legacy_callers():
    chunk = CorpusChunk(
        chunk_id="c",
        text="t",
        source_path="p",
        source_id="FILE:p",
        title="",
        source_type="guide",
        domain="method_param",
        platform="unspecified",
        data_stage="unspecified",
        analysis_stage="unspecified",
        tool="unspecified",
        quality_score=50,
        quarantined=False,
        quarantine_reasons=(),
        entry_index=0,
        chunk_index=0,
        content_hash="h",
    )

    assert chunk.entry_id == ""
    assert chunk.figure_id == ""
    assert chunk.parser_version == PARSER_VERSION
    assert chunk.evidence_kind == "text"
    assert chunk.source_identity_status == "unknown"
    assert chunk.source_line == 0
    assert chunk.source_span == ""
