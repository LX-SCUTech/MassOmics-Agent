# ADR-0004 External Paper-Reproduction Benchmarks

## Status

Accepted

## Context

MOA Complete is a general analysis agent. Reproducing the LC-MS results of one paper is a current evaluation task, not its product definition. The repository currently contains a Duyun Maojian paper recipe under `agent_c/repro_recipes/`, which mixes paper-specific result expectations with the general reporting agent.

The confirmed boundary is: a paper-specific Skill may live in the MOA Skill library as reusable method knowledge; all other paper-specific inputs, target values, acceptance thresholds, and evaluation logic must be temporary test assets outside the MOA runtime.

## Decision

1. Keep the core responsible only for generic capabilities: method/parameter provenance, execution-transformation traceability, and loading an explicitly configured external reproduction recipe.
2. Make external recipe discovery opt-in through `MOA_REPRO_RECIPES_DIR`; core code must not contain a built-in paper recipe directory.
3. Store the Duyun Maojian LC-MS benchmark contract and validator under `MOA_test/temporary_script/`, not under `MOA_complete`.
4. Keep a paper Skill under `MOA_complete/skills/` because Skills are the explicit, inspectable knowledge-reference exception. The Skill must state applicability, evidence strength, and non-applicability rather than force a fixed workflow.
5. Do not register or execute paper-specific plotting types in the core. Historical source files may remain as inert compatibility stubs when deletion has not been authorized; the runnable temporary copy belongs under `MOA_test/temporary_script/`.

## Rationale

This preserves a reusable reproduction interface without encoding one paper's expected feature counts, statistics, grouping, or annotation outcomes into the production agent. Generic provenance also helps ordinary future analyses explain why a tool or parameter was selected and what execution-time changes occurred.

## Consequences

### Positive

- Paper benchmarks cannot silently alter normal MOA planning or reporting behavior.
- Users can run an external benchmark through the same generic C interface when needed.
- Execution adjustments become visible in plan and run artifacts for all analyses.

### Negative

- A paper reproduction invocation must set an external recipe directory explicitly.
- Existing built-in recipe content must no longer be used as a runtime source.

## Reconsider When

Reconsider only if paper-reproduction benchmarks become a first-class, user-facing MOA product with stable versioning and governance. That would require a new requirements decision.
