"""Regression tests for the versioned RAG evidence evaluation contract."""

from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

from plan.evaluation import (
    EXACT_PROTOCOL,
    LEGACY_PROTOCOL,
    EvaluationHit,
    GoldenCase,
    evaluate_case,
    load_golden_cases,
    summarize,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PATH = REPO_ROOT / "evaluation" / "golden_retrieval.json"


def _v2_answerable(**overrides) -> GoldenCase:
    fields = dict(
        id="q1",
        purpose="method",
        query="exact evidence query",
        annotation_version=2,
        answerable=True,
        relevant_chunk_ids=("chunk_c1",),
    )
    fields.update(overrides)
    return GoldenCase(**fields)


# ---------------------------------------------------------------------------
# Legacy compatibility and preserved aggregate keys
# ---------------------------------------------------------------------------

def test_legacy_constructors_keep_working():
    bare_hit = EvaluationHit("XCMS", "text")
    assert bare_hit.source_id == "" and bare_hit.chunk_id == ""

    identified_hit = EvaluationHit("XCMS", "text", "FILE:XCMS.txt")
    assert identified_hit.source_id == "FILE:XCMS.txt"

    bare_case = GoldenCase(id="x", purpose="p", query="q")
    assert bare_case.annotation_version == 1
    assert bare_case.is_v2 is False
    assert bare_case.protocol == LEGACY_PROTOCOL


def test_legacy_golden_file_still_loads_unchanged():
    cases = load_golden_cases(GOLDEN_PATH)

    assert len(cases) == 20
    assert all(case.annotation_version == 1 for case in cases)
    assert all(case.is_v2 is False for case in cases)
    assert cases[0].id == "lcms_raw_peak_detection"
    assert cases[0].relevant_sources == ("XCMS", "MZMine")


def test_legacy_metrics_and_mean_reciprocal_rank_key_are_preserved():
    case = GoldenCase(
        id="lcms_raw_peak_detection",
        purpose="workflow",
        query="q",
        relevant_sources=("XCMS",),
    )
    hits = [
        EvaluationHit(source="not relevant", text="x", source_id="FILE:a.txt"),
        EvaluationHit(source="XCMS", text="peak detection", source_id="FILE:XCMS.txt"),
    ]

    result = evaluate_case(case, hits, top_k=10)

    assert result.protocol == LEGACY_PROTOCOL
    assert result.recall == 1.0
    assert result.reciprocal_rank == pytest.approx(0.5)
    assert result.traceability_rate == 1.0

    report = summarize([result], system="legacy")
    assert report["protocols"] == [LEGACY_PROTOCOL]
    # Historical aggregate key must remain.
    assert "mean_reciprocal_rank" in report["metrics"]
    assert report["metrics"]["mean_reciprocal_rank"] == pytest.approx(0.5)
    assert "reciprocal_rank" not in report["metrics"]
    assert "not evidence correctness" in report["metric_labels"]["traceability_rate"]


# ---------------------------------------------------------------------------
# Exact identifiers prevent aggregate-filename false matches
# ---------------------------------------------------------------------------

def test_exact_source_ids_reject_superstring_false_match():
    case = _v2_answerable(relevant_chunk_ids=(), relevant_source_ids=("DOI:10.1/A",))
    hits = [
        EvaluationHit(source="figure_catalog", text="wrong paper", source_id="DOI:10.1/AB"),
        EvaluationHit(source="figure_catalog", text="right paper", source_id="DOI:10.1/A"),
    ]

    result = evaluate_case(case, hits, top_k=5)

    assert result.matched_ids == ("DOI:10.1/A",)
    assert result.recall == 1.0
    assert result.reciprocal_rank == pytest.approx(0.5)


def test_exact_chunk_ids_distinguish_hits_sharing_aggregate_filename():
    case = _v2_answerable(relevant_chunk_ids=("figure_catalog#p1",))
    hits = [
        EvaluationHit(source="figure_catalog", text="x", source_id="FILE:figure_catalog.txt",
                      chunk_id="figure_catalog#p2"),
        EvaluationHit(source="figure_catalog", text="x", source_id="FILE:figure_catalog.txt",
                      chunk_id="figure_catalog#p1"),
    ]

    result = evaluate_case(case, hits, top_k=5)

    assert result.matched_ids == ("figure_catalog#p1",)
    assert result.precision_at_k == pytest.approx(1 / 5)
    assert result.returned_precision == pytest.approx(1 / 2)


def test_duplicate_retrieved_exact_chunk_ids_do_not_inflate_precision():
    case = _v2_answerable(relevant_chunk_ids=("c1",))
    hits = [
        EvaluationHit("s", "t", "sid", "c1"),
        EvaluationHit("s", "t", "sid", "c1"),
    ]

    result = evaluate_case(case, hits, top_k=4)

    assert result.precision_at_k == pytest.approx(1 / 4)  # duplicate did not add
    assert result.returned_precision == pytest.approx(0.5)
    assert result.recall == 1.0
    assert result.duplicate_hit_count == 1


# ---------------------------------------------------------------------------
# Fixed-denominator precision and returned coverage
# ---------------------------------------------------------------------------

def test_empty_returns_score_zero_and_cannot_inflate_precision():
    case = _v2_answerable(relevant_chunk_ids=("c1",))

    empty = evaluate_case(case, [], top_k=4)
    assert empty.precision_at_k == 0.0
    assert empty.returned_precision == 0.0
    assert empty.returned_coverage == 0.0

    one_relevant = evaluate_case(case, [EvaluationHit("s", "t", "sid", "c1")], top_k=4)
    assert one_relevant.precision_at_k == pytest.approx(0.25)
    assert one_relevant.returned_precision == 1.0
    assert one_relevant.returned_coverage == pytest.approx(0.25)

    assert empty.precision_at_k < one_relevant.precision_at_k


def test_returned_coverage_tracks_requested_slots_not_recall():
    case = _v2_answerable(relevant_chunk_ids=("c1", "c2"))
    result = evaluate_case(case, [EvaluationHit("s", "t", "sid", "c1")], top_k=4)

    assert result.recall == pytest.approx(0.5)
    assert result.returned_coverage == pytest.approx(0.25)


# ---------------------------------------------------------------------------
# No-answer acceptance vs answerable rejection vs retrieval miss
# ---------------------------------------------------------------------------

def test_no_answer_acceptance_and_false_accept_are_separate():
    case = GoldenCase(id="u", purpose="trap", query="q", annotation_version=2, answerable=False)

    accepted = evaluate_case(case, [], top_k=3)
    assert accepted.no_answer_acceptance == 1.0
    assert accepted.no_answer_false_accept == 0.0
    assert accepted.answerable_rejection == 0.0

    over_eager = evaluate_case(case, [EvaluationHit("s", "t", "sid", "chunk")], top_k=3)
    assert over_eager.no_answer_acceptance == 0.0
    assert over_eager.no_answer_false_accept == 1.0


def test_answerable_rejection_only_when_no_hits_or_explicit_insufficiency():
    case = _v2_answerable(relevant_chunk_ids=("c1",))

    no_hits = evaluate_case(case, [], top_k=3)
    assert no_hits.answerable_rejection == 1.0
    assert no_hits.retrieval_miss == 1.0

    wrong_hits = evaluate_case(case, [EvaluationHit("s", "t", "sid", "other")], top_k=3)
    # Wrong hits are a retrieval miss, not a refusal.
    assert wrong_hits.answerable_rejection == 0.0
    assert wrong_hits.retrieval_miss == 1.0

    explicit = evaluate_case(
        case, [EvaluationHit("s", "t", "sid", "other")], top_k=3, response_status="insufficient"
    )
    assert explicit.answerable_rejection == 1.0
    assert explicit.retrieval_miss == 1.0

    fetched = evaluate_case(case, [EvaluationHit("s", "t", "sid", "c1")], top_k=3)
    assert fetched.answerable_rejection == 0.0
    assert fetched.retrieval_miss == 0.0


def test_mixed_answerable_and_unanswerable_use_subgroup_denominators():
    answerable = _v2_answerable(id="a", relevant_chunk_ids=("c1",))
    unanswerable = GoldenCase(id="u", purpose="trap", query="q", annotation_version=2, answerable=False)

    answerable_result = evaluate_case(
        answerable, [EvaluationHit("s", "t", "sid", "other")], top_k=3
    )
    unanswerable_result = evaluate_case(
        unanswerable, [EvaluationHit("s", "t", "sid", "x")], top_k=3
    )

    report = summarize([answerable_result, unanswerable_result], system="mixed")

    # One unanswerable case, one false accept -> rate is 1.0, not 0.5.
    assert report["metrics"]["no_answer_false_accept"] == 1.0
    assert report["metrics"]["no_answer_acceptance"] == 0.0
    assert report["metrics"]["answerable_rejection"] == 0.0
    assert report["metrics"]["retrieval_miss"] == 1.0
    assert report["answerable_case_count"] == 1
    assert report["unanswerable_case_count"] == 1


# ---------------------------------------------------------------------------
# Response status handling
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status", ["unavailable", "disabled", "error", "timeout"])
def test_unscored_statuses_are_excluded_not_counted_as_refusal(status):
    case = GoldenCase(id="u", purpose="trap", query="q", annotation_version=2, answerable=False)

    result = evaluate_case(case, [], top_k=3, response_status=status)

    assert result.counted_in_aggregate is False
    assert result.no_answer_acceptance == 0.0
    assert result.excluded_reason == status

    report = summarize([result], system="broken")
    assert report["scored_case_count"] == 0
    assert report["excluded_case_count"] == 1
    assert report["excluded_by_status"] == {status: 1}
    assert report["metrics"]["no_answer_acceptance"] == 0.0


def test_empty_status_is_inferred_from_hits():
    case = _v2_answerable(relevant_chunk_ids=("c1",))

    with_hits = evaluate_case(case, [EvaluationHit("s", "t", "sid", "c1")], top_k=3)
    assert with_hits.response_status == "success"

    without_hits = evaluate_case(case, [], top_k=3)
    assert without_hits.response_status == "no_answer"
    assert without_hits.answerable_rejection == 1.0

    unanswerable = GoldenCase(id="u", purpose="trap", query="q", annotation_version=2, answerable=False)
    accepted = evaluate_case(unanswerable, [], top_k=3)
    assert accepted.response_status == "no_answer"
    assert accepted.no_answer_acceptance == 1.0


def test_unknown_response_status_is_rejected():
    case = _v2_answerable(relevant_chunk_ids=("c1",))
    with pytest.raises(ValueError):
        evaluate_case(case, [], top_k=3, response_status="totally-unknown")


# ---------------------------------------------------------------------------
# Malformed annotations and loader validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(
    "factory",
    [
        pytest.param(
            lambda: GoldenCase(id="bad", purpose="p", query="q", annotation_version=2, relevant_chunk_ids=("a",)),
            id="missing-answerable",
        ),
        pytest.param(
            lambda: GoldenCase(id="bad", purpose="p", query="q", annotation_version=2, answerable=True),
            id="answerable-without-ids",
        ),
        pytest.param(
            lambda: GoldenCase(
                id="bad",
                purpose="p",
                query="q",
                annotation_version=2,
                answerable=True,
                relevant_chunk_ids=("a",),
                relevant_source_ids=("DOI:1",),
            ),
            id="ambiguous-chunk-and-source",
        ),
        pytest.param(
            lambda: GoldenCase(
                id="bad",
                purpose="p",
                query="q",
                annotation_version=2,
                answerable=True,
                relevant_chunk_ids=("a", "a"),
            ),
            id="duplicate-ids",
        ),
        pytest.param(
            lambda: GoldenCase(
                id="bad",
                purpose="p",
                query="q",
                annotation_version=2,
                answerable=True,
                relevant_chunk_ids=("a", "  "),
            ),
            id="empty-id",
        ),
        pytest.param(
            lambda: GoldenCase(
                id="bad",
                purpose="p",
                query="q",
                annotation_version=2,
                answerable=False,
                relevant_chunk_ids=("a",),
            ),
            id="unanswerable-with-ids",
        ),
        pytest.param(
            lambda: GoldenCase(id="bad", purpose="p", query="q", annotation_version=2, answerable="yes"),
            id="non-boolean-answerable",
        ),
        pytest.param(
            lambda: GoldenCase(id="bad", purpose="p", query="q", annotation_version=1, relevant_chunk_ids=("a",)),
            id="legacy-with-v2-fields",
        ),
    ],
)
def test_malformed_v2_annotations_are_rejected(factory):
    with pytest.raises(ValueError):
        factory()


@pytest.mark.parametrize("version", [0, -1, 3, 99])
def test_only_annotation_versions_one_and_two_are_accepted(version):
    with pytest.raises(ValueError):
        GoldenCase(id="x", purpose="p", query="q", annotation_version=version)


def test_loader_rejects_malformed_v2_json(tmp_path):
    malformed = tmp_path / "bad_golden.json"
    malformed.write_text(
        json.dumps(
            [
                {
                    "id": "bad",
                    "purpose": "trap",
                    "query": "unanswerable case missing answerable flag",
                    "annotation_version": 2,
                }
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError):
        load_golden_cases(malformed)


def test_loader_rejects_unsupported_annotation_version(tmp_path):
    path = tmp_path / "v3.json"
    path.write_text(
        json.dumps([{"id": "x", "purpose": "p", "query": "q", "annotation_version": 3}]),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_golden_cases(path)


def test_loader_rejects_duplicate_case_ids(tmp_path):
    path = tmp_path / "dup.json"
    path.write_text(
        json.dumps(
            [
                {"id": "same", "purpose": "p", "query": "q", "relevant_sources": ["A"]},
                {"id": "same", "purpose": "p", "query": "q", "relevant_sources": ["B"]},
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_golden_cases(path)


def test_loader_accepts_string_annotation_version(tmp_path):
    path = tmp_path / "v2.json"
    path.write_text(
        json.dumps(
            [
                {
                    "id": "q1",
                    "purpose": "method",
                    "query": "q",
                    "annotation_version": "v2",
                    "answerable": True,
                    "relevant_chunk_ids": ["c1"],
                }
            ]
        ),
        encoding="utf-8",
    )

    cases = load_golden_cases(path)
    assert cases[0].annotation_version == 2
    assert cases[0].protocol == EXACT_PROTOCOL


# ---------------------------------------------------------------------------
# CLI: mocked retrieval over the real RetrievalResponse contract
# ---------------------------------------------------------------------------

def _import_real_retrieval(monkeypatch):
    """Use the real response contract; missing runtime dependencies must fail."""
    import plan.retrieval as real_retrieval
    return real_retrieval


def _retrieval_result_fields(*, chunk_id="", text="", source_path="", source_id="", **overrides):
    fields = dict(
        chunk_id=chunk_id,
        text=text,
        source_path=source_path,
        source_id=source_id,
        title="",
        source_type="",
        domain="method_param",
        platform="unspecified",
        data_stage="unspecified",
        analysis_stage="unspecified",
        tool="",
        quality_score=0,
        index_version="",
        score=0.0,
        channels=(),
    )
    fields.update(overrides)
    return fields


class _FakeRetriever:
    instances: list[_FakeRetriever] = []
    response_class = None
    result_class = None
    next_status = "ok"
    next_results: list[dict] = []

    def __init__(self, curated_path, stage_tools=None):
        self.curated_path = curated_path
        self.stage_tools = stage_tools
        self.requests: list = []
        _FakeRetriever.instances.append(self)

    def retrieve(self, request):
        self.requests.append(request)
        results = tuple(
            _FakeRetriever.result_class(**fields) for fields in _FakeRetriever.next_results
        )
        return _FakeRetriever.response_class(
            status=_FakeRetriever.next_status, request=request, results=results
        )


def _install_fake_backend(monkeypatch, tmp_path):
    real_retrieval = _import_real_retrieval(monkeypatch)

    config = types.ModuleType("config")
    config.CURATED_CHROMA_PATH = str(tmp_path / "curated")
    config.MOA_TOOL_CATALOG_PATH = str(tmp_path / "catalog.json")
    monkeypatch.setitem(sys.modules, "config", config)

    retrieval = types.ModuleType("plan.retrieval")
    retrieval.HybridRetriever = _FakeRetriever
    retrieval.RetrievalRequest = real_retrieval.RetrievalRequest
    retrieval.RetrievalResponse = real_retrieval.RetrievalResponse
    retrieval.RetrievalResult = real_retrieval.RetrievalResult
    retrieval.load_stage_tools = lambda path: ["stage"]
    monkeypatch.setitem(sys.modules, "plan.retrieval", retrieval)

    _FakeRetriever.response_class = real_retrieval.RetrievalResponse
    _FakeRetriever.result_class = real_retrieval.RetrievalResult
    _FakeRetriever.instances.clear()
    _FakeRetriever.next_status = "ok"
    _FakeRetriever.next_results = []


def _load_cli():
    spec = importlib.util.spec_from_file_location(
        "rag_evaluate_cli", REPO_ROOT / "temporary_script" / "rag_evaluate.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_real_retrieval_response_is_not_iterable_and_exposes_results_and_status(monkeypatch):
    real_retrieval = _import_real_retrieval(monkeypatch)
    request = real_retrieval.RetrievalRequest(purpose="method", query="q")
    response = real_retrieval.RetrievalResponse(status="ok", request=request, results=())

    assert response.status == "ok"
    assert response.results == ()
    assert not hasattr(response, "response_status")
    # Guards against the previous list(response) regression.
    with pytest.raises(TypeError):
        list(response)


def test_cli_defaults_preserved_and_invented_flags_removed(monkeypatch, tmp_path, capsys):
    _install_fake_backend(monkeypatch, tmp_path)
    cli = _load_cli()

    rc = cli.main([])
    assert rc == 0

    legacy_cases = load_golden_cases(GOLDEN_PATH)
    instance = _FakeRetriever.instances[-1]
    # Default --golden still points at the original 20-case file.
    assert len(instance.requests) == len(legacy_cases) == 20
    assert instance.requests[0].purpose == legacy_cases[0].purpose
    # Default --top-k is still 5.
    assert all(request.top_k == 5 for request in instance.requests)

    for removed in (["--hits", "x"], ["--json"], ["--validate-only"]):
        with pytest.raises(SystemExit):
            cli.main(removed)


def test_cli_retrieves_and_propagates_chunk_id_and_status(monkeypatch, tmp_path, capsys):
    golden = tmp_path / "golden_v2.json"
    golden.write_text(
        json.dumps(
            [
                {
                    "id": "q1",
                    "purpose": "figure",
                    "query": "q",
                    "filters": {"platform": "lcms", "data_stage": "d", "analysis_stage": "a"},
                    "annotation_version": 2,
                    "answerable": True,
                    "relevant_chunk_ids": ["c1"],
                }
            ]
        ),
        encoding="utf-8",
    )
    _install_fake_backend(monkeypatch, tmp_path)
    _FakeRetriever.next_status = "ok"
    _FakeRetriever.next_results = [
        _retrieval_result_fields(
            chunk_id="c1",
            source_path="figure_catalog",
            source_id="FILE:figure_catalog.txt",
            text="plot",
        )
    ]

    out = tmp_path / "nested" / "report.json"
    cli = _load_cli()
    rc = cli.main(
        [
            "--golden",
            str(golden),
            "--curated-path",
            str(tmp_path / "curated"),
            "--top-k",
            "3",
            "--output",
            str(out),
        ]
    )
    assert rc == 0

    captured = capsys.readouterr()
    assert '"precision_at_k"' in captured.out
    assert "evaluation written:" in captured.out

    instance = _FakeRetriever.instances[-1]
    assert instance.curated_path == str(tmp_path / "curated")
    assert instance.stage_tools == ["stage"]
    request = instance.requests[0]
    assert (
        request.purpose,
        request.platform,
        request.data_stage,
        request.analysis_stage,
        request.top_k,
    ) == ("figure", "lcms", "d", "a", 3)

    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["system"] == "chroma:curated:hybrid"
    assert payload["metrics"]["precision_at_k"] == pytest.approx(1 / 3)
    case_result = payload["cases"][0]
    assert case_result["matched_ids"] == ["c1"]
    assert case_result["response_status"] == "ok"


def test_cli_excludes_unavailable_no_answer_case(monkeypatch, tmp_path):
    golden = tmp_path / "golden_unanswerable.json"
    golden.write_text(
        json.dumps(
            [
                {
                    "id": "trap",
                    "purpose": "trap",
                    "query": "q",
                    "annotation_version": 2,
                    "answerable": False,
                }
            ]
        ),
        encoding="utf-8",
    )
    _install_fake_backend(monkeypatch, tmp_path)
    _FakeRetriever.next_status = "unavailable"
    _FakeRetriever.next_results = []

    out = tmp_path / "report.json"
    cli = _load_cli()
    rc = cli.main(["--golden", str(golden), "--output", str(out)])
    assert rc == 0

    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["scored_case_count"] == 0
    assert payload["excluded_case_count"] == 1
    assert payload["excluded_by_status"] == {"unavailable": 1}
    case_result = payload["cases"][0]
    assert case_result["counted_in_aggregate"] is False
    assert case_result["response_status"] == "unavailable"
    assert case_result["no_answer_acceptance"] == 0.0


def test_cli_rejects_malformed_v2_annotation(monkeypatch, tmp_path):
    malformed = tmp_path / "bad_golden.json"
    malformed.write_text(
        json.dumps(
            [
                {
                    "id": "bad",
                    "purpose": "trap",
                    "query": "q",
                    "annotation_version": 2,
                }
            ]
        ),
        encoding="utf-8",
    )
    _install_fake_backend(monkeypatch, tmp_path)
    cli = _load_cli()

    with pytest.raises(ValueError):
        cli.main(["--golden", str(malformed)])


def test_cli_runs_legacy_golden_with_empty_retrieval(monkeypatch, tmp_path, capsys):
    _install_fake_backend(monkeypatch, tmp_path)
    _FakeRetriever.next_results = []

    cli = _load_cli()
    rc = cli.main(["--golden", str(GOLDEN_PATH)])
    assert rc == 0

    metrics = json.loads(capsys.readouterr().out)
    assert "mean_reciprocal_rank" in metrics
    assert "recall" in metrics
