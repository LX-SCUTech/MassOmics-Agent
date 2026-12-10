# Agent A planning

This package prepares shared knowledge and evidence for the A/B/C workflow. Agent A
produces and minimally checks a route skeleton; Agent B selects parameters and binds
artifacts during execution, while Agent C plans figures and reports from actual results.

Workflow Skills inform route design and report narration. Tool-documentation Skills
are indexed by tool name for Agent B; they do not supply or override Agent A parameters.

- `inspect_data.py`: file, matrix and explicit metadata facts.
- `knowledge_service.py`: run-scoped Skill index and append-only evidence ledger shared across processes.
- `planner.py`: planning prompts and route generation compatibility facade.
- `validate_tools.py`: executor-side tool and artifact contracts.
- `schema.py`, `type_repair.py`, `param_domains.py`: plan and parameter contracts.

Observed sample-role metadata with a real source file exposes `sample_metadata_csv`
to type planning. The two active pre-statistics entries use their registered fixed
recipes; scientific checks read the same authoritative recipe methods as execution.
Retired preprocessing scripts remain private backups and are not restored to MCP.
Generic module `parameters` objects expose the actual producer's argument names,
required fields and defaults. Both semantic and MCP validation reject unknown
nested names without deleting or renaming them. XCMS metadata grouping requires
an explicit nested metadata source; CFM-ID guidance distinguishes structure
candidates from a spectral-library file. Fixed 02 recipes retain their own
`pca_n_components` field; mentioning their PCA stage does not inject legacy
`ncomp_pca` or invalidate an unchanged scientific review.
Planning requests always send the configured output budget. Provider-specific
request options must be explicitly configured; unsupported interfaces fail visibly.

Focused checks: `tests/test_b_planner_integration.py`,
`tests/test_planning_transport.py`, `tests/test_plan_module_selection.py` and
`tests/test_b_module_contracts.py`.

Permutation-figure dependency checks (`figure_requirements._permutation_dependency_errors`)
treat the current public `statistics_supervised_pls_da` / `statistics_supervised_opls_da`
entries as valid producers only when the nested `tool_parameters[<tool>].parameters`
block explicitly declares a positive integer `n_permutations`; `0`, negative,
non-integer, boolean, absent or only-flat values are rejected without assuming a
default. `source_step`, `selected_output_tool` and multiple-producer ambiguity
rules are unchanged. The retired mixOmics/SIMCA entries keep their original
registry-default and `float(...).is_integer()` semantics, including accepting
a boolean as `1`; boolean rejection applies only to the current nested entries.
Regression coverage lives in `tests/test_current_statistical_plot_identity.py`.

Differential-selection planning reuses the real producer value validator and optional
entry defaults without rewriting the scientific request. Explicit VIP auxiliary inputs
must refer to a preceding supervised producer with the same comparison identifier;
execution resolves the published artifact directory and checks actual evidence.

`schema.py` defines the lightweight A route and the execution plan container.
`MethodTrace.applied_skills` records admitted workflow references.
Planning defaults are deepseek-reasoner with 32768 output tokens and a 120000-character
reference budget; roles can independently override model, output and context budgets.

`agents/` contains the independent knowledge, core planning, scientific review and
visualization/report roles. They share bounded text-JSON transport, not message
history. `EvidenceLedger` binds real retrieval results to the current source policy
and manifest fingerprint; model-supplied citation scores cannot populate it.

`citations.py` registers host-supplied user references, admitted method Skills and
real retrieval results. Its plan and prompt-audit sanitizers retain concise
citations while removing source passages; actual user goals remain intact.

`orchestrator.py` owns the knowledge lookup and lightweight route cycle. Agent A
checks that the route has steps, names known tools when candidates are supplied, and
contains no dependency cycle. Roles exchange fresh structured contexts and do not
share conversation histories.
