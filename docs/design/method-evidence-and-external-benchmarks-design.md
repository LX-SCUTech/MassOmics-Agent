# Design Document: Method Evidence and External Reproduction Benchmarks

## Overview

- Outcome: MOA plans and runs expose generic method/parameter evidence and execution changes, while the Duyun Maojian LC-MS reproduction benchmark runs outside the MOA runtime.
- Scope: `plan/`, `agent_b/`, `run_executor.py`, `agent_c/`, Skills, and temporary benchmark assets.
- Governing ADRs: `docs/adr/ADR-0004-external-paper-reproduction-benchmarks.md`.

## Requirement Boundary

- Current requirements: LC-MS paper reproduction is the current primary validation target; MOA must remain general; do not add user-input points; paper-specific settings other than the paper Skill must be temporary test modules.
- Non-goals: hard-code paper result targets into MOA; make a paper-specific tool sequence the default LC-MS workflow; change the existing user-interaction flow; repair third-party services or obtain external credentials.
- Open requirement fields: supplementary `mmc1.docx` is retained by the temporary benchmark and supplies MZmine/R parameters; the original LC-MS table, `sample.info.csv`, injection order, self-built library, GNPS task/version, and complete SIMCA settings remain unavailable. The benchmark must report these rather than infer them.

## Acceptance Criteria

- **AC-001** — When a plan contains parameter evidence or execution transformations, serialized plan and run artifacts retain them. Source: general traceability requirement.
- **AC-002** — When a paper recipe is not explicitly configured externally, Agent C cannot load any built-in paper recipe. Source: ADR-0004.
- **AC-003** — When `MOA_REPRO_RECIPES_DIR` points to a valid external recipe directory, Agent C can load that recipe through its existing generic interface. Source: ADR-0004.
- **AC-004** — When the temporary Duyun benchmark evaluates an existing run, it emits a result-by-result comparison and never classifies an unavailable artifact as reproduced. Source: current LC-MS reproduction validation goal.
- **AC-005** — The new paper Skill describes evidence and applicability but does not force use outside its matching paper-reproduction context. Source: general-agent constraint.

## Existing Evidence

| Evidence | Location | Design effect |
|---|---|---|
| Plans already carry step parameters and literature evidence | `plan/schema.py` | Extend the existing plan contract instead of creating a second plan format. |
| B already creates an execution copy and transformation log | `agent_b/preflight.py:prepare_execution_plan` | Convert that existing log into a persistent generic method trace. |
| B archives original and adapted plans | `run_executor.py` | Include the method trace in the existing run summary. |
| C already supports a recipe-to-plan adapter | `agent_c/paper_reproduction.py` | Keep the adapter but make recipe storage external and opt-in. |
| Current Duyun recipe is inside C | `agent_c/repro_recipes/duyun_maojian_fochx_2026.json` | Remove it from the active runtime path; benchmark assets belong in `MOA_test`. |

## Design

### Direct MVP

Add optional generic provenance fields to the existing plan schema. B copies its existing transformation log into `method_trace.execution_transformations`, and `run_executor.py` places the trace in `run_summary.json`. These fields are informational and cannot gate scientific execution.

Recipe loading resolves only `MOA_REPRO_RECIPES_DIR`. The generic recipe adapter remains available but has no bundled recipe source. The Duyun contract and validator are a standalone temporary module in `MOA_test` that reads run artifacts and produces a comparison report.

### Failed Items and Necessary Additions

| Direct MVP failure | Evidence | Smallest adopted addition | Subtraction evidence |
|---|---|---|---|
| Step-level tool parameters do not explain source or confidence | `PlanStep.tool_parameters` has untyped values only | Optional `parameter_evidence` records | Without it, parameter selection cannot be audited. |
| Existing preflight changes are separate from run summary | `prepare_execution_plan` returns `changes`; `_save_summary` does not receive them | Generic `method_trace` propagation | Without it, adapted execution cannot be compared with the original plan. |
| Recipe adapter defaults to package-local paper content | `agent_c/paper_reproduction.py` | Environment-configured external directory | Without it, a paper benchmark remains embedded in runtime. |
| Existing run status proves tool completion only | `run_summary.json` | External benchmark validator | Without it, result-level reproduction cannot be evaluated. |

### Change Surface

| Responsibility | Change | Unaffected boundary to preserve |
|---|---|---|
| `plan/schema.py` | Add optional generic provenance models and Markdown rendering | Existing plan JSON and callers without provenance remain valid. |
| `agent_b/preflight.py` | Persist existing automatic transformations in method trace | Existing automatic transformations and validation behavior remain unchanged. |
| `run_executor.py` | Add method trace to run summary | Existing stage summary format remains valid. |
| `agent_c/paper_reproduction.py` | Require external recipe location | Generic recipe-to-plan conversion remains unchanged. |
| `skills/lcms-untargeted/.../SKILL.md` | Add the paper knowledge reference | Other LC-MS Skills remain independently selectable. |
| `MOA_test/temporary_script/...` | Add paper contract and comparison validator | MOA runtime has no dependency on this module. |

### Contracts

| Boundary | Input | Output | Error behavior |
|---|---|---|---|
| A plan step | `parameter_evidence[]` with tool, parameter, value, source kind | Serialized plan and Markdown evidence list | Optional; missing values preserve compatibility. |
| A to B execution copy | `method_trace` plus preflight changes | `execution_transformations[]` in adapted plan | Changes remain visible; no scientific target is used as a gate. |
| B run summary | adapted plan method trace | `run_summary.json.method_trace` | Omitted only for non-MOA legacy plans. |
| External recipe loader | `MOA_REPRO_RECIPES_DIR`, recipe id | Parsed generic recipe | Missing configuration or recipe fails clearly. |
| Temporary benchmark | run directory and paper contract | JSON and Markdown comparison | Missing artifacts become `blocked`, `not_verifiable`, or `not_comparable`, never pass. |

## Implementation Approach

- Slicing: foundation-first, then external benchmark.
- Dependency order: generic plan contract -> B propagation -> C externalization -> paper Skill -> external validator.
- First observable checkpoint: a focused unit test proves a preflight adjustment appears in the adapted plan and run summary.

## Verification Strategy

| Claim | Level | Operation | Pass condition |
|---|---|---|---|
| AC-001 | L1 | focused schema/preflight/run-summary tests | provenance and transformations survive serialization. |
| AC-002/003 | L1 | recipe-loader tests with and without temporary env directory | no bundled source; configured source loads. |
| AC-004 | L2 | execute benchmark against known September 4, 2026 run | report is generated and unsupported claims are not marked reproduced. |
| AC-005 | L1 | Skill parser/selection test | matching DOI resolves Skill; unrelated query does not force it. |

## Material Risks

| Risk | Response |
|---|---|
| MZmine requires an unavailable login | A verified MZmine 4.3.0 headless probe is blocked before batch execution without `.mzuser`; core writes `error.txt` and raises a stage-visible error; benchmark records the strict-path block. |
| Original tables and custom library are absent | SI parameters are retained in the paper Skill/temporary parameter contract; the missing original inputs and custom library remain not verifiable and are never fabricated. |
| Existing package-local recipe is accidentally used | Loader has no package-local fallback and focused tests assert this. |
| Historical paper-specific renderer is accidentally selected | Its plot types are not registered by the core; the temporary benchmark owns the runnable copy. |

## Execution Evidence — September 7, 2026

- The temporary benchmark has a verified MZmine 4.3.0 archive and an XML batch containing the SI's processing sequence. The first real headless probe stopped at required MZmine.io authentication, before data processing.
- The available raw-data manifest contains 31 files (11 blank, 15 biological, 5 QC), while the SI says 32; this is a review requirement rather than an invented duplicate sample.
- `MetNormalizer 1.3.02` is usable only when the temporary `MOA_test/rlib_B` library is explicitly bound. This does not modify MOA Complete's default R environment.
- The historical September 4, 2026 run remains an adaptive XCMS/local-library analysis: it is reported as non-comparable, not as a failed or successful paper reproduction.
