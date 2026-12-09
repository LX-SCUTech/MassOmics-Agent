# Agent A planning

This package inspects actual inputs, retrieves method evidence, asks the configured
model for a plan, and validates registered tool, parameter, artifact and scientific
operation contracts before execution.

Skill parameters merge per producer field inside nested `parameters` objects.
Primary values retain priority and supporting Skills fill missing fields; explicit
choices remain intact. Conflicts require a CorePlannerAgent decision and reason
before independent scientific review. Merge priority alone provides no scientific
justification, and changed parameter values invalidate prior conflict decisions.

- `inspect_data.py`: file, matrix and explicit metadata facts.
- `planner.py`: bounded model requests, planning prompts and scientific review.
- `validate_tools.py`: active catalog/type checks and claims bound to real operations.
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

`patch.py` applies atomic PlanPatch batches with schema, completed-step and dependency
protection. It also finalizes step numbers and remaps figure/decision references.
`MethodTrace.applied_skills` records admitted primary and supporting method skills.
Planning defaults are deepseek-reasoner with 32768 output tokens and a 120000-character
reference budget; roles can independently override model, output and context budgets.

`agents/` contains the independent knowledge, core planning, scientific review and
visualization/report roles. They share bounded text-JSON transport, not message
history. `EvidenceLedger` binds real retrieval results to the current source policy
and manifest fingerprint; model-supplied citation scores cannot populate it.

`citations.py` registers host-supplied user references, admitted method Skills and
real retrieval results. Its plan and prompt-audit sanitizers retain concise
citations while removing source passages; actual user goals remain intact.

`orchestrator.py` owns the four-role planning, hard-validation, scientific-review
and bounded figure backflow cycle. The `Planner` facade routes generation,
revision and diagnostic replanning through it. SDK and extended callbacks use this
path by default; fixed single-argument callbacks retain the compatibility path,
with `multi_agent=True/False` available explicitly. Roles exchange fresh structured
contexts and never share conversation histories.
