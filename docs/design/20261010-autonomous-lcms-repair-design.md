# Autonomous LC-MS repair

Acceptance complete, 2026-10-10: three clean final-version entrypoint runs independently verified, including two qualitatively close MZmine outcomes. Autonomous tool/parameter selection and original groups preserved. Scientific limits and evidence: [acceptance report](../testing/20261010-autonomous-lcms-repair-acceptance.md).

Status: completed user-authorized implementation and acceptance, 2026-10-10. Governing request: implement the agreed repair while preserving general untargeted-metabolomics reasoning, then complete at least two clean `MOA_test` / `python main.py` runs with the exact supplied five input lines and no reference input. The prior investigation report is external assessment evidence, not MOA knowledge.

## Boundaries

- Program owns spectrum identities, executable parameter combinations, units, current-run artifact binding and truthful observations. A owns methods, preprocessing choices, model capacity and stop/replan decisions. No tea/file-name branch, fixed tool route, fixed four components, mandatory merging, universal QC cutoff or target-count optimization.
- Target paper, its derivative recipes, historical outcomes and evaluator files do not enter A/B/C planning/retrieval. General official method knowledge may be expanded with provenance. Original metadata Group/roles are preserved.
- No `.env`/credential/CI edits, deletion, commit, push or publishing. Failed new test outputs move to timestamped `/data3/luxiang/trash` only after diagnosis; retain execution logs and move maps. Do not alter raw inputs or existing runs.

## Implementation and ownership

1. **XCMS identity owner**: `src/tools/XCMS.py`, XCMS-specific tests. Bind returned spectra by stable spectrum identity, audit source precursor/RT, preserve full MS1 and paired MS2 views. No scientific default/threshold change. Fix misleading center documentation; selection stays A's.
2. **C output owner**: `agent_c/quality_gates/collision_detection.py`, `agent_c/figure_pipeline.py`, `agent_c/scientific_plots.py`, corresponding tests. Batch overlay paths by page; preserve all QA findings and source PDF. Reuse explicit paging/selection contracts to keep large heatmaps readable without changing scientific selection.
3. **Coordinator owner**: A/B feedback/planning, MCP and parameter contracts, MZmine dual views, learned preprocessing/model validation, generic knowledge, named candidate/class/grade result handoff and reports. Reuse current modules and fields. Expand only in response to confirmed acceptance gaps.

## Necessary contracts

- Spectrum feature/header/fragments/charge/polarity must derive from the same actual source spectrum even if the backend reorders a subset.
- Tool branch parameters must affect XML/runtime or be rejected before execution with actionable feedback. Complete MS1 and paired MS2 views have stable common IDs and explicit scope; a deliberate MS2-only analysis remains possible.
- Converted acquisition facts and measured QC/blank/missing/peak/RT/MS2 facts carry status, source, units and denominators. Replanning consumes current valid facts and does not treat unavailable as zero.
- Supervised scope excludes controls; preprocessing fitting and model/component selection disclose their validation scope. Two display axes do not fix model capacity. VIP and univariate differences remain distinguishable; zero hits are legitimate.
- Candidate identity has precursor error, spectrum/library provenance and ambiguity; candidate/feature/compound counts remain distinct. Reports link selected candidates to original-grade abundances and chemical classes, including unknowns and limits.
- QA failures remain visible. Overlay generation does not block analysis indefinitely or overwrite the source PDF; readable figure subsets/pagination do not secretly reselect features.

## Verification

Use focused existing tests plus meaningful regression of reordered spectra and batched overlay output. Run appropriate repository checks via fixed test profiles. Then use the exact supplied stdin in the existing configured `moa-main` profile. Final two runs must be after the final relevant code changes, reach natural exit 0, complete A/B/C and produce valid figures/report/receipt with no real exception, tool failure, QC failure or hidden retry failures.

Scientific acceptance is independent: verify source isolation, DY-1/DY-2 similarity and other grade structure, credible amino-acid/flavonoid candidates and original-grade abundance directions, quality diagnostics and auditable uncertainty. Do not require exact 920/330/102/23, paper tool identity or paper R²/Q². External evaluator may read the paper; its results cannot drive runtime parameter tuning. Runtime improvements must be supported by current data/general methods and work for other names, polarity, QC availability and group counts.

The user's authorization is already given; no new approval checkpoint is required for these repository-local repairs or tests.
