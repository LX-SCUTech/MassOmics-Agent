# Agent C

Agent C consumes a run directory, inventories current result artifacts, renders suitable figures, and writes the final report.

When `plan_final.json` exists, it is the authoritative execution handoff. C uses its recorded successful tools, method identities, effective parameters, and output paths; it filters plot candidates to successful output locations and does not require the initial plan's figure suggestions. For legacy runs without `plan_final.json`, callers may still provide an A plan.

Run-scoped literature evidence is read from `evidence_ledger.jsonl`. The report reference list is generated from those recorded retrievals, with source path and passage location when available. C's Skill index is stored in `knowledge_index.json` in the same run directory.
