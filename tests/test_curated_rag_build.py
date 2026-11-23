import hashlib
import json
import sys

import chromadb
import pytest

from plan import build_curated_rag
from plan.build_curated_rag import COLLECTIONS, build, iter_sources
from plan.embedding import NGramEmbedding


def _write_source(path, text="LC-MS metabolomics centWave peak detection"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_iter_sources_includes_curated_groups_and_excludes_duplicate_aggregate_files(tmp_path):
    source_root = tmp_path / "softwares_database"
    cleaned_root = tmp_path / "phase1_output" / "cleaned_workflows"
    _write_source(source_root / "XCMS.txt")
    _write_source(source_root / "quality_control_standards.md")
    _write_source(source_root / "paper_workflows" / "XCMS_workflows.txt")
    _write_source(source_root / "repro_recipes" / "recipe_x.txt")
    _write_source(cleaned_root / "XCMS_workflows.txt")
    _write_source(source_root / "literature_summary.txt")
    _write_source(source_root / "figure_index.txt")
    for path in (
        source_root / "all.txt",
        source_root / "index.txt",
        source_root / "paper_workflows" / "index.txt",
        source_root / "repro_recipes" / "index.txt",
        source_root / "paper_methods_raw" / "PMID_1.txt",
        source_root / "notes.csv",
    ):
        _write_source(path)

    sources = list(iter_sources(source_root, cleaned_root))

    assert [source.relative_path for source in sources] == [
        "XCMS.txt",
        "figure_index.txt",
        "literature_summary.txt",
        "quality_control_standards.md",
        "paper_workflows/XCMS_workflows.txt",
        "repro_recipes/recipe_x.txt",
        "cleaned_workflows/XCMS_workflows.txt",
    ]


def test_cli_defaults_follow_external_resource_root(monkeypatch, tmp_path, capsys):
    resource_root = tmp_path / "MOA_test"
    captured = {}

    def fake_build(source_root, cleaned_root, target, **kwargs):
        captured.update(
            source_root=source_root,
            cleaned_root=cleaned_root,
            target=target,
            index_version=kwargs["index_version"],
            resume=kwargs["resume"],
        )
        return {"index_version": kwargs["index_version"]}

    monkeypatch.setenv("MOA_RESOURCE_ROOT", str(resource_root))
    monkeypatch.setattr(build_curated_rag, "build", fake_build)
    monkeypatch.setattr(sys, "argv", ["build_curated_rag"])

    assert build_curated_rag.main() == 0
    assert captured == {
        "source_root": resource_root / "softwares_database",
        "cleaned_root": resource_root / "phase1_output" / "cleaned_workflows",
        "target": resource_root / "chroma_v2_2",
        "index_version": build_curated_rag.INDEX_VERSION,
        "resume": None,
    }
    captured_output = capsys.readouterr()
    assert json.loads(captured_output.out or captured_output.err)["index_version"] == build_curated_rag.INDEX_VERSION


def test_cli_requires_external_resource_root_when_defaults_are_needed(monkeypatch, capsys):
    monkeypatch.delenv("MOA_RESOURCE_ROOT", raising=False)
    monkeypatch.setattr(sys, "argv", ["build_curated_rag"])

    with pytest.raises(SystemExit) as error:
        build_curated_rag.main()

    assert error.value.code == 2
    assert "MOA_RESOURCE_ROOT" in capsys.readouterr().err


def test_build_creates_versioned_domain_collections_without_absolute_paths(tmp_path):
    source_root = tmp_path / "private" / "softwares_database"
    cleaned_root = tmp_path / "private" / "phase1_output" / "cleaned_workflows"
    _write_source(source_root / "XCMS.txt")
    _write_source(
        source_root / "figure_catalog.txt",
        "========== figure_catalog entry ==========\n"
        "paper_title: Metabolomics volcano plot\n"
        "source_paper: Example, DOI: 10.1/figure\n"
        "figure_type: volcano plot\n"
        "visual_description: LC-MS differential metabolites and adjusted p value\n"
        "is_research_plot: True\n",
    )
    _write_source(
        source_root / "paper_workflows" / "XCMS_workflows.txt",
        "========== paper_workflow entry 1 ==========\n"
        "related_tool: XCMS\n"
        "paper_title: XCMS workflow\n"
        "sample_description: LC-MS metabolomics mzML files\n"
        "complete_workflow_description: centWave peak detection\n"
        "# quality_scores: completeness=8, parameter_specificity=8, reproducibility=8\n",
    )
    _write_source(
        source_root / "repro_recipes" / "recipe_low.txt",
        "========== reproducibility_recipe entry ==========\n"
        "paper_title: Empty review\n"
        "overall_reproducibility_score: 0/100\n",
    )
    _write_source(
        cleaned_root / "XCMS_workflows.txt",
        "========== paper_workflow entry 1 ==========\n"
        "paper_title: Cleaned XCMS workflow\n"
        "sample_description: LC-MS metabolomics mzML files\n"
        "complete_workflow_description: centWave peak detection\n"
        "# quality_scores: completeness=8, parameter_specificity=8, reproducibility=8\n",
    )
    target = tmp_path / "chroma_v2"

    manifest = build(source_root, cleaned_root, target, index_version="test-v2")

    persisted = json.loads((target / "index_manifest.json").read_text(encoding="utf-8"))
    assert persisted == manifest
    assert manifest["active_chunks"] == 4
    assert manifest["quarantined_chunks"] == 1
    assert manifest["source_count"] == 5
    assert manifest["sources"] == [
        "XCMS.txt",
        "cleaned_workflows/XCMS_workflows.txt",
        "figure_catalog.txt",
        "paper_workflows/XCMS_workflows.txt",
        "repro_recipes/recipe_low.txt",
    ]
    assert str(tmp_path) not in json.dumps(manifest)

    client = chromadb.PersistentClient(path=str(target))
    assert {collection.name for collection in client.list_collections()} == set(COLLECTIONS.values())
    for collection_name in COLLECTIONS.values():
        result = client.get_collection(collection_name).get(include=["metadatas"])
        for metadata in result["metadatas"]:
            assert not metadata["source_path"].startswith("/")
            assert metadata["content_hash"]
            assert metadata["source_id"]
            assert metadata["source_type"]
            assert metadata["tool"]
            assert metadata["index_version"] == "test-v2"


def test_build_refuses_to_overwrite_existing_target(tmp_path):
    source_root = tmp_path / "source"
    cleaned_root = tmp_path / "cleaned"
    target = tmp_path / "existing"
    source_root.mkdir()
    cleaned_root.mkdir()
    target.mkdir()

    with pytest.raises(FileExistsError, match="refusing to overwrite"):
        build(source_root, cleaned_root, target)


def test_build_rejects_missing_sources_before_creating_work_directory(tmp_path):
    source_root = tmp_path / "missing-source"
    cleaned_root = tmp_path / "missing-cleaned"
    target = tmp_path / "chroma_v2"

    with pytest.raises(FileNotFoundError, match="knowledge source"):
        build(source_root, cleaned_root, target)

    assert not list(tmp_path.glob("chroma_v2.build-*"))


def test_build_resumes_unpublished_store_and_publishes_it(tmp_path):
    source_root = tmp_path / "source"
    cleaned_root = tmp_path / "cleaned"
    resume = tmp_path / "chroma_v2.build-existing"
    target = tmp_path / "chroma_v2"
    source_root.mkdir()
    cleaned_root.mkdir()
    resume.mkdir()
    _write_source(source_root / "XCMS.txt")
    chromadb.PersistentClient(path=str(resume)).get_or_create_collection(
        COLLECTIONS["workflow"], embedding_function=NGramEmbedding()
    )

    manifest = build(source_root, cleaned_root, target, resume=resume)

    assert manifest["active_chunks"] == 1
    assert target.is_dir()
    assert not resume.exists()


def test_default_index_version_is_rag_v2_4():
    assert build_curated_rag.INDEX_VERSION == "rag-v2.4.0"


def test_manifest_records_parser_schema_and_source_hashes(tmp_path):
    source_root = tmp_path / "source"
    cleaned_root = tmp_path / "cleaned"
    cleaned_root.mkdir()
    text = "LC-MS metabolomics centWave peak detection"
    _write_source(source_root / "XCMS.txt", text)
    target = tmp_path / "chroma_v2"

    manifest = build(source_root, cleaned_root, target, index_version="test-v2")

    assert manifest["parser_version"] == build_curated_rag.PARSER_VERSION
    assert manifest["schema_version"] == build_curated_rag.SCHEMA_VERSION
    assert manifest["source_hash_algorithm"] == "sha256"
    assert manifest["source_hash_basis"] == "decoded_source_text"
    assert manifest["source_hashes"]["XCMS.txt"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    for legacy_key in ("index_version", "sources", "collections", "total_chunks", "source_type_counts"):
        assert legacy_key in manifest


def test_build_persists_distinct_aggregate_source_identity(tmp_path):
    source_root = tmp_path / "source"
    cleaned_root = tmp_path / "cleaned"
    cleaned_root.mkdir()
    _write_source(
        source_root / "literature_summary.txt",
        "{'sample_description': 'LC-MS plasma', 'doi': '10.1000/paperA', "
        "'process_procedure_description': 'software DOI: 10.5281/zenodo.aaa'}\n"
        "{'sample_description': 'GC-MS serum', "
        "'process_procedure_description': 'software DOI: 10.5281/zenodo.bbb'}\n",
    )
    target = tmp_path / "chroma_v2"

    build(source_root, cleaned_root, target, index_version="test-v2")

    client = chromadb.PersistentClient(path=str(target))
    metadatas = client.get_collection(COLLECTIONS["method_param"]).get(include=["metadatas"])["metadatas"]
    source_ids = sorted(metadata["source_id"] for metadata in metadatas)
    assert len(source_ids) == 2
    assert "DOI:10.1000/paperA" in source_ids
    assert any(value.startswith("FILE:literature_summary.txt#") for value in source_ids)
    assert all("10.5281" not in value for value in source_ids)


def test_build_quarantines_malformed_only_aggregate_without_body_doi(tmp_path):
    source_root = tmp_path / "source"
    cleaned_root = tmp_path / "cleaned"
    cleaned_root.mkdir()
    _write_source(
        source_root / "literature_summary.txt",
        "{'sample_description': 'LC-MS', 'body': 'DOI: 10.1000/wrong'\n",
    )
    target = tmp_path / "chroma_v2"

    build(source_root, cleaned_root, target, index_version="test-v2")

    client = chromadb.PersistentClient(path=str(target))
    metadatas = client.get_collection(COLLECTIONS["quarantine"]).get(include=["metadatas"])["metadatas"]
    assert len(metadatas) == 1
    assert metadatas[0]["source_identity_status"] == "quarantined"
    assert metadatas[0]["source_id"].startswith("FILE:literature_summary.txt#")
    assert "10.1000" not in metadatas[0]["source_id"]
    assert "malformed_aggregate" in metadatas[0]["quarantine_reasons"]
