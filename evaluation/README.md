# RAG retrieval evaluation

This directory holds the golden retrieval fixtures and the evaluation contract
used by `plan/evaluation.py`. The evaluator is deterministic and backend
agnostic: it consumes a list of `EvaluationHit` objects and never calls a
vector store itself.

Two annotation protocols coexist.

## Protocol 1 — `legacy-source-path` (`annotation_version` 1)

The original 20-case `golden_retrieval.json` uses this protocol and loads
unchanged. It is preserved for reproducibility only.

Relevance is decided by **case-insensitive substring matching** of a case's
`relevant_sources` marker against a hit's free-text `source` path.

Known limitations — do **not** treat these 20 cases as scientific performance
gold:

* **Path substring is not evidence.** A marker such as `figure_catalog` matches
  any hit whose path contains that substring, even when the chunk is from an
  unrelated paper. `XCMS` matches `XCMS_workflows`, `my_XCMS_notes`, etc.
* **Many cases are unreachable.** Some markers cannot be produced by the
  retrieval corpus, so the case can never be satisfied.
* **`traceability_rate` is a proxy, not correctness.** It only checks that
  `source` and `source_id` are non-empty. It says nothing about whether the
  chunk supports the answer.
* **`recall` is marker recall, not evidence recall.**

Legacy metrics are still reported but are labeled `legacy-source-path` in the
result (`CaseResult.protocol`) and in the summary (`metric_labels`). The
historical aggregate key `mean_reciprocal_rank` is retained.

## Protocol 2 — `exact-evidence` (`annotation_version` 2)

V2 cases decide relevance by **exact identifier equality**:

* `relevant_chunk_ids` (preferred) match `EvaluationHit.chunk_id` exactly.
* `relevant_source_ids` are the fallback when chunk ids are absent; they match
  `EvaluationHit.source_id` exactly.
* Substring, prefix and superstring matches never count. Two chunks from an
  aggregate filename such as `figure_catalog` are distinguished by their
  `chunk_id` / `source_id`.
* If a backend returns the **same exact id twice**, only the first occurrence is
  scored, so duplicates cannot inflate precision. Duplicates are counted in
  `CaseResult.duplicate_hit_count`.

Both `GoldenCase` and `EvaluationHit` gained optional fields; every old
constructor still works because all new fields have defaults.

Only annotation versions **1** and **2** are accepted. Negative versions or
version 3+ are rejected.

### V2 annotation example

```json
[
  {
    "id": "pca_figure_evidence",
    "purpose": "figure",
    "query": "metabolomics PCA score plot group separation",
    "filters": {"data_stage": "normalized_table", "analysis_stage": "statistical_analysis"},
    "forbidden_terms": ["MRI", "EEG"],
    "annotation_version": 2,
    "answerable": true,
    "relevant_chunk_ids": ["figure_catalog.txt#p42-c3", "figure_index.txt#p42-c1"]
  },
  {
    "id": "no_such_evidence",
    "purpose": "method",
    "query": "metabolomics answer that the corpus cannot support",
    "annotation_version": 2,
    "answerable": false
  }
]
```

Rules enforced when a case is constructed or loaded:

* Every v2 case must declare an explicit boolean `answerable`.
* An `answerable: true` case must declare exactly one of `relevant_chunk_ids`
  or `relevant_source_ids`; declaring both is rejected as ambiguous.
* Every declared identifier must be non-empty and `relevant_*_ids` must not
  contain duplicates.
* An `answerable: false` case must not declare relevant ids.
* A legacy (`annotation_version` 1) case must not declare any v2 field.
* `load_golden_cases` rejects duplicate case ids.

Malformed annotations raise `ValueError` from `GoldenCase(...)` and therefore
also from `load_golden_cases(...)`.

### V2 metrics and denominators

| Metric | Definition | Denominator |
| --- | --- | --- |
| `precision_at_k` | relevant hits / **fixed** `k`. An empty return scores `0`; it cannot inflate precision. | answerable scored |
| `returned_precision` | relevant hits / returned hits (`0` when nothing is returned) | answerable scored |
| `recall` | distinct gold ids retrieved / gold ids | answerable scored |
| `mean_reciprocal_rank` | `1 / rank` of the first relevant hit, else `0` | answerable scored |
| `returned_coverage` | returned hits / `k` (response completeness, **not** recall) | answerable scored |
| `no_answer_acceptance` | `answerable: false` cases that correctly returned no hits | unanswerable scored |
| `no_answer_false_accept` | `answerable: false` cases that returned hits anyway | unanswerable scored |
| `answerable_rejection` | `answerable: true` cases that produced no evidence or explicitly declared insufficiency. Wrong hits alone are **not** a rejection. | answerable scored |
| `retrieval_miss` | `answerable: true` cases where no gold evidence was retrieved, including wrong hits | answerable scored |
| `metadata_completeness` | share of returned hits carrying the exact identifier fields. **Proxy only** — not evidence correctness. | all scored |

Rates use their own subgroup denominator. In a mixed run of one answerable and
one unanswerable case with a false accept, `no_answer_false_accept` is `1.0`,
not `0.5`, because the answerable case is not part of the unanswerable
denominator.

`no_answer_acceptance`, `no_answer_false_accept`, `answerable_rejection` and
`retrieval_miss` are reported separately so a no-answer policy, an
over-rejecting policy and a retrieval miss are not collapsed into one number.

### Response status

`evaluate_case(case, hits, top_k, response_status=...)` accepts an optional
`response_status`:

* `ok` / `success` / `answered` / `hit` — scored success.
* `no_answer` / `insufficient` / `refused` — explicit refusal, scored.
* `unavailable` / `disabled` / `error` / `failed` / `failure` / `timeout` /
  `broken` — excluded (`counted_in_aggregate = False`), never scored as a
  successful refusal; counted under `excluded_by_status`.
* **Empty status** (the default) is a documented backwards-compatibility rule:
  if hits were returned it is inferred as `success`, otherwise `no_answer`.
* Any other unknown non-empty status is **rejected** with `ValueError` rather
  than silently scored as a success.

## CLI

`temporary_script/rag_evaluate.py` is the real retrieval-driven CLI. It builds
a `HybridRetriever` over the curated Chroma path and evaluates every golden
case:

```bash
python temporary_script/rag_evaluate.py \
    --curated-path "$CURATED_CHROMA_PATH" \
    --top-k 5 \
    --golden evaluation/golden_retrieval.json \
    --output /tmp/rag_report.json
```

Options:

* `--curated-path` (default `config.CURATED_CHROMA_PATH`)
* `--top-k` (default `5`)
* `--output` (optional `Path`; parent directories are created and the full
  report is written)
* `--golden` (default `evaluation/golden_retrieval.json`)

Retrieved results propagate `source_path`, `source_id`, `text`, exact
`chunk_id` and the retrieval response `status`. The aggregate
metrics are printed as JSON with `ensure_ascii=False`.

## Evidence review, leakage and splitting (pending)

* These annotations are **not** human-verified benchmarks. No human-reviewed
  large-scale set exists; nothing here should be described as such.
* Every v2 case still requires **manual evidence review**: a reviewer must
  confirm that the listed chunk/source ids actually support the query and that
  the `answerable` flag is correct. A programmatic support check is intentionally
  **not** implemented: matching a quote substring inside an arbitrary
  `source_id` would not verify support and would mislabel it as correctness. The
  manual support audit remains pending.
* Build **leakage-aware splits before reporting numbers**: group by task family
  and by source paper so the same paper, template or code path never appears in
  both the expansion/reference set and the evaluation set. Report the split
  definition alongside any metric.
* New golden cases, index builds and cross-model comparisons are out of scope
  for this change and are intentionally not generated automatically.
