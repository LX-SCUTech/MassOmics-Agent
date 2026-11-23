# Work plan: autonomous LC-MS results

Completed 2026-10-10. All six steps completed; final source v6 produced three clean entrypoint fullflows, two with qualitatively close LC-MS results, exact original stdin and blank references. See [final evidence and remaining scientific limits](../testing/20261010-autonomous-lcms-repair-acceptance.md).

Governing design: `docs/design/20261010-autonomous-lcms-repair-design.md`; user approved implementation and exact two-run final acceptance.

1. Capture current source baseline and task write sets. Repair spectrum identity and C overlay/readability independently; inspect returned patches before applying.
2. Repair current-run acquisition/quality feedback and parameter/view contracts. Check the original failing observations through fixed profiles.
3. Extend general method evidence and autonomous model/preprocessing/annotation decisions only where the evidence requires it. Preserve scientific choice, group identities and absence/uncertainty.
4. Run one real exact-input main workflow, inspect all effective artifacts and full logs, diagnose any remaining software/scientific gaps and repair their responsible path. Archive failed new output after diagnosis.
5. Once the implementation satisfies the goal, run two independent final exact-input full workflows on the final relevant code. Independently verify clean natural exit, A/B/C outputs, scientific closeness and source isolation; neither worker completion nor exit 0 alone passes acceptance.
6. Deliver changed files, evidence, scientific limits and run/report links. Do not commit or push.

Task-local execution, profile IDs, task chains and source baseline: `temporary_script/autonomous_lcms_repair_20261010/`. No previous successful investigation run counts as repaired acceptance.
