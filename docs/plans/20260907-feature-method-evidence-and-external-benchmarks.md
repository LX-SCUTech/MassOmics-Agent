# Work Plan: Method Evidence and External Reproduction Benchmarks

## Outcome

Implement generic method traceability in MOA Complete and isolate the Duyun Maojian LC-MS reproduction evaluation in an external temporary module.

## Tasks

1. **Add generic provenance contract** → Verification: schema serialization and Markdown rendering tests preserve parameter evidence and method trace.
2. **Propagate B execution transformations** → Verification: `prepare_execution_plan` writes transformations to adapted plan; `run_summary.json` includes the same trace.
3. **Externalize C recipe storage** → Verification: recipe lookup fails without `MOA_REPRO_RECIPES_DIR` and succeeds against a temporary directory.
4. **Add paper Skill** → Verification: Skill parser resolves the DOI-specific Skill without affecting an unrelated query.
5. **Create external Duyun benchmark** → Verification: supplementary `mmc1.docx` parameters, input manifest, SI preprocessing fragment, strict readiness gate, and result validator all run without making paper-specific defaults part of MOA.
6. **Deactivate paper-only plotting in core** → Verification: core plot registry cannot resolve the paper-specific plot type; temporary module retains its renderer.
7. **Run focused then repository checks** → Verification: targeted tests, `ruff`, and applicable full test suite pass or environmental limits are recorded.

## Boundaries

- No new user prompts.
- No paper target values, paper grouping rules, or paper-specific statistical thresholds in MOA runtime code.
- The paper Skill is the only MOA-resident paper-specific asset.
- Existing paper recipe file is deactivated rather than deleted in this change; deleting it requires separate approval.
- Strict readiness reports missing assets as blocked and never adds a user-interaction point; metadata that cannot be evidenced remains unknown.

## Execution Evidence — September 7, 2026

- Verified the MZmine 4.3.0 archive and generated a temporary SI-parameter batch; a real headless probe is blocked by missing MZmine.io `.mzuser` before batch execution.
- Added the exact-environment gate for MZmine authentication and a configurable temporary R library for `MetNormalizer 1.3.02`.
- The remaining strict blockers are original `DY-TEA-LC.csv`, `sample.info.csv`, self-built spectral library, GNPS task manifest, and SIMCA model/export; the 31-versus-32 input count remains review-required.
- The September 4, 2026 MOA run is retained as a non-comparable adaptive baseline, not a reproduction claim.
