# Agent A planning

Agent A plans a lightweight route against the 29 supported public analysis tools
in the shared catalog. It records goals, constraints, dependencies, candidates,
comparison scope and the user's figure requests. Agent B decides scientific
parameters at execution time. The executor owns paths and sample identities.

Agent A preserves the user's wording in `user_figure_intent`. Agent C checks
figure feasibility against actual results. The former planning-time tool
review and figure requirement modules have been archived.

## Inputs and planning

- Web and CLI call `inspect_data.inspect_planning_inputs` for file types, matrix
  mappings and numerical observations. `sample_facts.py` reads sample metadata,
  acquisition timestamps and mzML facts. Malformed input fails strict inspection.
  An absent optional observation stays unknown.
- `planner.py` and `orchestrator.py` handle model requests, revisions, bounded
  retries and provenance. Both interfaces use `Planner.revise` and recover
  `user_constraints`, `knowledge_brief` and `input_provenance` from the saved
  plan's `method_trace`. The reference quote used to verify a method point
  is excluded from this summary. A successful revision advances the version once and requires a new confirmation.
- `schema.py` defines lightweight routes, execution plans and review text.
  Use `load_historical_plan_readonly` to inspect historical staged and trial
  plans as raw documents. They cannot be revised, confirmed or executed.
- `type_repair.py` decodes file references, looks up unique names within a stage
  and reads supplied tool parameters. `param_domains.py` checks registered types and normalizes equivalent
  spellings of supplied values during execution.
- `validate_tools.py` checks catalog entries against the live MCP registry.
  `route_validation.py` checks route structure, dependencies, required inputs,
  known group labels and completed steps. A suitable existing input can supply
  a prerequisite directly. An unknown input profile defers the check.
- `runtime_capabilities.py` reports observed executable, package and resource
  availability. A missing observation is distinct from confirmed unavailability.

## Candidates and comparison

In modules 00, 01 and 02, multiple sequential candidates represent one choice.
B must identify the tool before execution unless the source is already fixed.
A comparison runs each requested method independently. The optional
`selected_output_tool` binds a specific result. Otherwise each result remains
available by type and B must resolve ambiguous inputs from actual evidence.
Conditional exports follow the chosen tool's catalog contract.

## Confirmed supervised groups

CLI and Web show the proposed `supervised_scope` before confirmation. A separate
full-group PLS-DA step may carry a `group_mapping` from original biological labels
to analysis labels when the user requests a merge or rename. Unmapped labels stay
unchanged. OPLS-DA pairs use original labels. The review shows all pairs or
the selected pairs. A step listing a disabled model goes back to A for repair.
Automatic repair must remove the excluded model and preserve dependencies
on valid steps. A change to the comparison scope
requires a new review and confirmation.

The executor binds the confirmed scope to the sample metadata. Agent B may tune
scientific options and retry confirmed comparisons. It cannot replace group
identities. For a mapped invocation, `plan_final.json` records `original_groups`,
`groups` and `group_mapping`. Resume checks the confirmed plan and invocation
evidence before reusing outputs. See `tests/test_confirmed_group_scope.py`.

The planner links objectives to catalog output types through "objective_evidence".
Dispatch selectors identify the producing operation. Unavailable evidence belongs in the plan limitations.
Group permission refers to an ordered user message. Later feedback must be considered before retaining a permission.
Explicit pooling or renaming requires a reviewed mapping. Historical mappings without a permission record remain readable and need a new review to execute.
Conditional pooling requires an earlier unsupervised analysis and a separate original full-group model. The confirmation permits at most one exploratory pair alongside the original model.

## Evidence

CLI and Web initialize knowledge through `knowledge.py`. A may read indexed
workflow references. B reads only explicitly classified tool manuals matched
by exact tool name. `MOA_SKILLS_DIR` overrides the shared `skills/` directory.
Both agents verify the indexed text before recording a read. The Web
execution directory inherits the confirmed session's knowledge files.

`knowledge_service.py` maintains the run index and evidence ledger.
Literature RAG uses reviewed sources when available. Missing optional
knowledge, failed synthesis and invalid evidence produce warnings. Core
planning and route errors still surface after applicable retries.
`citations.py` handles user references,
admitted methods and retrieval records.

The CLI and Web pass the analysis goal, data description and optional
references separately. For CLI documents use absolute paths, quoting paths
with spaces when supplying several files. In Web, enter notes or search
terms as text and select Markdown or TXT documents in the references field.
Only uploaded documents from that session are opened. Separate upload IDs
preserve duplicate filenames. Plan revisions retain the source index.

Agent A records each selected passage with its file path, file hash, line
range and excerpt hash before combining text for the model. Notes, headers
and separators count toward the same character limit. OCR can inform A but
cannot supply a verbatim citation. A failed document or ledger write produces
a warning and skips that document. Agent C checks indexed sources and
available originals before using ledger excerpts.

## Optional literature index

Build from UTF-8 `.txt` and `.md` files in a selected directory. The builder
also reads `paper_workflows/` and `repro_recipes/` and skips `all.txt` and
`index.txt`. Use `--cleaned-root` only for a separate cleaned workflow folder.
An explicit `domain: workflow` or `domain: figure_report` selects that collection.
Use a supported catalog keyword or alias for `tool`.

```bash
python -m plan.build_curated_rag --source-root "$DOCS" --target "$NEW_INDEX"
```

Use a new target for each publication. `--resume` accepts a sibling
`<target>.build-*` directory. A changed source snapshot starts a new build.
The default directory under `MOA_RESOURCE_ROOT` is `chroma_v2_5_0`.
Set `MOA_CURATED_CHROMA_PATH` for a custom target.

Copy `review_template.json` outside the index. For each verified document,
fill in `original_source`, `reviewer`, `reviewed_at`, `scope` and `source_type`
(`method_general` or `tool_reference`). Set `review_status` to `approved`
only after reviewing the source. Leave mixed documents pending or separate
their contents and rebuild. Keep generated passage locations and hashes intact.
Point `MOA_SOURCE_REVIEW_MANIFEST` at the reviewed copy. Only method literature
can supply report citations. Changes to a document require a rebuild and new
approval. Historical v1 reviews remain limited to their original passages.

## Planning failures

The interactive CLI writes diagnostics in the current run. Web and its
planning CLI use a separate `planning_failures/<timestamp>/` directory in
the session for each failure. Cancellation skips failure recording.

`planning_failure.json` reports attempts for the failed request or route,
including its first try. Zero means no applicable attempt was captured.
`planning_attempts.jsonl` and `planning_prompt_audit.json` cover the full
planning history available for this request. A rejected route is saved as
`failed_candidate.json` when available. `plan_files_present` lists the
confirmation files found in the diagnostic run. File presence alone does
not verify the plan lock. CLI history is written only after the confirmed
plan and Markdown have been saved.
