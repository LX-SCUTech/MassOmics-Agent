import json

import chromadb
import pytest

from plan.build_curated_rag import COLLECTIONS
from plan.embedding import NGramEmbedding
from plan.retrieval import HybridRetriever, RAGLoadError, RetrievalRequest


REQUIRED_DOMAINS = ("workflow", "method_param", "figure_report")


def _manifest(*, embedding_name="ngram-hash-embedding", embedding_dimension=512):
    return {
        "index_version": "test-v2",
        "embedding": {
            "name": embedding_name,
            "dimension": embedding_dimension,
        },
        "collections": {
            domain: {"name": COLLECTIONS[domain], "count": 0}
            for domain in REQUIRED_DOMAINS
        },
    }


@pytest.fixture()
def retriever(tmp_path):
    target = tmp_path / "chroma_v2"
    client = chromadb.PersistentClient(path=str(target))
    embedding = NGramEmbedding()
    rows = {
        "workflow": [
            ("wf-xcms", "LC-MS mzML centWave peak detection workflow", {
                "source_path": "cleaned_workflows/XCMS_workflows.txt", "source_id": "PMID:999",
                "title": "XCMS plasma workflow", "source_type": "paper_workflow", "domain": "workflow",
                "platform": "lcms", "data_stage": "converted", "analysis_stage": "feature_detection",
                "tool": "XCMS-Centwave", "quality_score": 90, "index_version": "test-v2", "quarantined": False,
            }),
        ],
        "method_param": [
            ("method-lcms", "LC-MS centWave method parameters", {
                "source_path": "XCMS.txt", "source_id": "FILE:XCMS.txt", "title": "XCMS",
                "source_type": "tool_reference", "domain": "method_param", "platform": "lcms",
                "data_stage": "converted", "analysis_stage": "feature_detection", "tool": "XCMS-Centwave",
                "quality_score": 70, "index_version": "test-v2", "quarantined": False,
            }),
            ("method-gcms", "GC-MS chromatogram deconvolution retention index workflow", {
                "source_path": "GC_reference.txt", "source_id": "FILE:GC_reference.txt", "title": "GC",
                "source_type": "tool_reference", "domain": "method_param", "platform": "gcms",
                "data_stage": "raw", "analysis_stage": "feature_detection", "tool": "GC",
                "quality_score": 70, "index_version": "test-v2", "quarantined": False,
            }),
            ("method-quarantine", "MRI EEG imaging workflow", {
                "source_path": "repro_recipes/recipe_noise.txt", "source_id": "FILE:recipe_noise.txt",
                "title": "MRI review", "source_type": "reproducibility_recipe", "domain": "method_param",
                "platform": "unspecified", "data_stage": "unspecified", "analysis_stage": "unspecified",
                "tool": "", "quality_score": 0, "index_version": "test-v2", "quarantined": True,
            }),
        ],
        "figure_report": [
            ("figure-volcano", "volcano plot fold change adjusted p value", {
                "source_path": "figure_catalog.txt", "source_id": "DOI:10.1/plot",
                "title": "Metabolomics volcano figure", "source_type": "figure_recipe", "domain": "figure_report",
                "platform": "lcms", "data_stage": "differential_table", "analysis_stage": "reporting",
                "tool": "", "quality_score": 65, "index_version": "test-v2", "quarantined": False,
            }),
        ],
    }
    for domain in REQUIRED_DOMAINS:
        collection = client.get_or_create_collection(COLLECTIONS[domain], embedding_function=embedding)
        values = rows[domain]
        collection.add(
            ids=[row[0] for row in values],
            documents=[row[1] for row in values],
            metadatas=[row[2] for row in values],
        )
    manifest = _manifest()
    manifest["collections"] = {
        domain: {"name": COLLECTIONS[domain], "count": client.get_collection(COLLECTIONS[domain]).count()}
        for domain in REQUIRED_DOMAINS
    }
    (target / "index_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return HybridRetriever(target, stage_tools={
        "feature_detection": {"XCMS-Centwave"},
        "library_matching": {"Cosine", "Spectral entropy"},
    })


def test_retrieval_is_scoped_by_purpose_and_returns_evidence(retriever):
    response = retriever.retrieve(RetrievalRequest(
        purpose="workflow",
        query="LC-MS mzML centWave peak detection workflow",
        platform="lcms",
        data_stage="converted",
        analysis_stage="feature_detection",
        top_k=5,
    ))

    assert response.status == "ok"
    assert response.results
    assert all(result.domain == "workflow" for result in response.results)
    assert response.results[0].source_id == "PMID:999"
    assert response.results[0].index_version == "test-v2"
    assert set(response.results[0].channels) == {"bm25", "dense"}


def test_platform_filter_and_quarantine_exclude_incompatible_content(retriever):
    response = retriever.retrieve(RetrievalRequest(
        purpose="method",
        query="MRI EEG raw chromatogram deconvolution retention index",
        platform="lcms",
        top_k=5,
    ))

    assert all(result.platform in {"lcms", "unspecified"} for result in response.results)
    assert all("GC_reference" not in result.source_path for result in response.results)
    assert all("recipe_noise" not in result.source_path for result in response.results)


def test_figure_query_uses_figure_domain(retriever):
    response = retriever.retrieve(RetrievalRequest(
        purpose="figure",
        query="volcano plot fold change adjusted p value",
        top_k=3,
    ))

    assert response.results[0].domain == "figure_report"
    assert response.results[0].source_id == "DOI:10.1/plot"


def test_unknown_purpose_is_rejected(retriever):
    with pytest.raises(ValueError, match="purpose"):
        retriever.retrieve(RetrievalRequest(purpose="unknown", query="x"))


def test_response_is_json_serializable(retriever):
    response = retriever.retrieve(RetrievalRequest(purpose="method", query="centWave", top_k=2))
    json.dumps(response.to_dict())


def test_missing_index_has_distinct_reason(tmp_path):
    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(tmp_path / "missing")

    assert error.value.reason == "missing"


def test_legacy_llamaindex_store_has_distinct_reason(tmp_path):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    (legacy / "docstore.json").write_text("{}", encoding="utf-8")
    (legacy / "index_store.json").write_text("{}", encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(legacy)

    assert error.value.reason == "legacy_llamaindex"


def test_invalid_manifest_has_distinct_reason(tmp_path):
    index = tmp_path / "index"
    index.mkdir()
    (index / "index_manifest.json").write_text("{broken", encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(index)

    assert error.value.reason == "manifest_corrupt"


def test_invalid_manifest_structure_is_rejected(tmp_path):
    index = tmp_path / "index"
    index.mkdir()
    payload = _manifest()
    payload["collections"]["workflow"]["count"] = "not-an-integer"
    (index / "index_manifest.json").write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(index)

    assert error.value.reason == "manifest_corrupt"


def test_manifest_missing_required_collection_has_distinct_reason(tmp_path):
    index = tmp_path / "index"
    index.mkdir()
    payload = _manifest()
    del payload["collections"]["figure_report"]
    (index / "index_manifest.json").write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(index)

    assert error.value.reason == "collections_missing"


def test_physical_collection_missing_has_distinct_reason(tmp_path):
    index = tmp_path / "index"
    index.mkdir()
    client = chromadb.PersistentClient(path=str(index))
    for domain in ("workflow", "method_param"):
        client.create_collection(COLLECTIONS[domain], embedding_function=NGramEmbedding())
    (index / "index_manifest.json").write_text(json.dumps(_manifest()), encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(index)

    assert error.value.reason == "collections_missing"
    assert "figure_report" in str(error.value)


def test_physical_collection_count_mismatch_has_distinct_reason(tmp_path):
    index = tmp_path / "index"
    client = chromadb.PersistentClient(path=str(index))
    embedding = NGramEmbedding()
    for domain in REQUIRED_DOMAINS:
        collection = client.create_collection(COLLECTIONS[domain], embedding_function=embedding)
        if domain == "workflow":
            collection.add(ids=["one"], documents=["workflow"], metadatas=[{"quarantined": False}])
    (index / "index_manifest.json").write_text(json.dumps(_manifest()), encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(index)

    assert error.value.reason == "collections_mismatch"
    assert "workflow" in str(error.value)


@pytest.mark.parametrize(
    ("name", "dimension"),
    (("other-embedding", 512), ("ngram-hash-embedding", 1536)),
)
def test_incompatible_embedding_has_distinct_reason(tmp_path, name, dimension):
    index = tmp_path / "index"
    index.mkdir()
    payload = _manifest(embedding_name=name, embedding_dimension=dimension)
    (index / "index_manifest.json").write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(RAGLoadError) as error:
        HybridRetriever(index)

    assert error.value.reason == "embedding_incompatible"


def _build_retriever(tmp_path, rows, *, stage_tools=None):
    target = tmp_path / "chroma_custom"
    client = chromadb.PersistentClient(path=str(target))
    embedding = NGramEmbedding()
    for domain in REQUIRED_DOMAINS:
        collection = client.get_or_create_collection(COLLECTIONS[domain], embedding_function=embedding)
        values = rows.get(domain, [])
        if values:
            collection.add(
                ids=[row[0] for row in values],
                documents=[row[1] for row in values],
                metadatas=[row[2] for row in values],
            )
    manifest = _manifest()
    manifest["collections"] = {
        domain: {"name": COLLECTIONS[domain], "count": client.get_collection(COLLECTIONS[domain]).count()}
        for domain in REQUIRED_DOMAINS
    }
    (target / "index_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return HybridRetriever(target, stage_tools=stage_tools)


class _QuerySpyCollection:
    """Stands in for an empty collection and fails if it is ever queried."""

    def __init__(self):
        self.query_calls = 0

    def count(self):
        return 0

    def query(self, **kwargs):
        self.query_calls += 1
        raise AssertionError("an empty collection must not be queried")


def _method_metadata(path, *, quarantined, source_id=None, title="centwave"):
    return {
        "source_path": path,
        "source_id": source_id or f"FILE:{path}",
        "title": title,
        "source_type": "tool_reference",
        "domain": "method_param",
        "platform": "unspecified",
        "data_stage": "unspecified",
        "analysis_stage": "unspecified",
        "tool": "",
        "quality_score": 0,
        "index_version": "test-v2",
        "quarantined": quarantined,
    }


def test_empty_collection_returns_insufficient_without_querying_chroma(tmp_path):
    retriever = _build_retriever(tmp_path, {})
    guard = _QuerySpyCollection()
    retriever._collections["method_param"] = guard

    response = retriever.retrieve(RetrievalRequest(purpose="method", query="centwave", top_k=3))

    assert response.status == "insufficient"
    assert response.reason == "empty"
    assert response.results == ()
    assert guard.query_calls == 0


def test_unrelated_query_returns_insufficient_without_lexical_overlap(retriever):
    response = retriever.retrieve(RetrievalRequest(
        purpose="workflow",
        query="MRI EEG neuroscience",
        top_k=3,
    ))

    assert response.status == "insufficient"
    assert response.reason == "lexical_overlap_missing"
    assert response.results == ()


def test_source_path_tokens_do_not_satisfy_the_lexical_condition(tmp_path):
    retriever = _build_retriever(tmp_path, {
        "method_param": [
            ("doc-aggregate", "metabolomics method quantitation",
             _method_metadata("aggregate.txt", quarantined=False, title="Aggregate")),
        ],
    })

    response = retriever.retrieve(RetrievalRequest(purpose="method", query="aggregate.txt", top_k=3))

    assert response.status == "insufficient"
    assert response.reason == "lexical_overlap_missing"


def test_no_compatible_candidate_reports_no_candidate(retriever):
    response = retriever.retrieve(RetrievalRequest(
        purpose="workflow",
        query="centWave peak detection",
        platform="nmr",
        top_k=3,
    ))

    assert response.status == "insufficient"
    assert response.reason == "no_candidate"


def test_fixed_rrf_normalization_does_not_self_inflate_weak_candidates(tmp_path):
    retriever = _build_retriever(tmp_path, {
        "method_param": [
            ("dense-only", "centwave", _method_metadata("dense.txt", quarantined=False)),
            ("bm25-only", "centwave centwave centwave centwave",
             _method_metadata("lexical.txt", quarantined=False)),
        ],
    })

    response = retriever.retrieve(RetrievalRequest(
        purpose="method", query="centwave", candidate_k=1, top_k=5,
    ))

    assert response.status == "ok"
    assert response.results
    # candidate_k=1 leaves the exact-match document as the only dense hit and the
    # repeated-term document as the only lexical hit, so each has one channel.
    assert all(len(result.channels) == 1 for result in response.results)
    # Max-normalized RRF pinned the best candidate to 0.55; the fixed two-channel
    # maximum keeps a single-channel hit at half of that.
    assert max(result.score for result in response.results) < 0.55


def test_distinct_doi_sources_in_same_file_are_not_capped(tmp_path):
    rows = []
    for index in range(6):
        rows.append((
            f"doi-{index}",
            f"metabolomics method paper {index}",
            _method_metadata(
                "aggregate.txt",
                quarantined=False,
                source_id=f"DOI:10.1000/{index}",
                title=f"Paper {index}",
            ),
        ))
    retriever = _build_retriever(tmp_path, {"method_param": rows})

    response = retriever.retrieve(RetrievalRequest(
        purpose="method", query="metabolomics method paper", top_k=6,
    ))

    assert response.status == "ok"
    assert len(response.results) == 6
    assert len({result.source_id for result in response.results}) == 6


def test_entry_id_provides_diversity_when_source_id_is_not_doi_or_pmid(tmp_path):
    rows = []
    for index in range(3):
        metadata = _method_metadata("guide.txt", quarantined=False, title=f"Guide {index}")
        metadata["entry_id"] = f"entry-{index}"
        rows.append((f"entry-{index}", f"centwave guidance section {index}", metadata))
    retriever = _build_retriever(tmp_path, {"method_param": rows})

    response = retriever.retrieve(RetrievalRequest(
        purpose="method", query="centwave guidance", top_k=3,
    ))

    assert response.status == "ok"
    assert {result.chunk_id for result in response.results} == {"entry-0", "entry-1", "entry-2"}


def test_quarantine_boolean_and_string_flags_are_parsed_correctly(tmp_path):
    retriever = _build_retriever(tmp_path, {
        "method_param": [
            ("bool-false", "centwave", _method_metadata("bool_false.txt", quarantined=False)),
            ("string-false", "centwave", _method_metadata("string_false.txt", quarantined="False")),
            ("bool-true", "centwave", _method_metadata("bool_true.txt", quarantined=True)),
            ("string-true", "centwave", _method_metadata("string_true.txt", quarantined="True")),
        ],
    })

    response = retriever.retrieve(RetrievalRequest(purpose="method", query="centwave", top_k=5))

    assert {result.chunk_id for result in response.results} == {"bool-false", "string-false"}


def test_payload_exposes_rank_score_kind_and_insufficient_reason(retriever):
    ok_response = retriever.retrieve(RetrievalRequest(
        purpose="workflow", query="centWave peak detection", top_k=1,
    ))
    empty_response = retriever.retrieve(RetrievalRequest(
        purpose="workflow", query="MRI EEG", top_k=1,
    ))

    assert ok_response.to_dict()["results"][0]["score_kind"] == "relevance_rank"
    assert ok_response.to_dict()["reason"] == ""
    assert empty_response.to_dict()["status"] == "insufficient"
    assert empty_response.to_dict()["reason"] == "lexical_overlap_missing"
