# Independent planning roles

`base.py` adapts plain-text and extended completion callbacks, applies per-role
configuration and bounds JSON/truncation retries. Each role whitelists its context.
Knowledge queries are host-mediated and evidence identity remains in EvidenceLedger.
No role may invoke another role or run scientific tools directly.

- `knowledge_agent.py`: run-scoped skill discovery and sourced evidence lookup.
- `core_planner_agent.py`: lightweight route skeletons and whole-route rewrites.
- `scientific_reviewer_agent.py`: legacy optional reviewer; not part of the default A flow.
- `visualization_report_agent.py`: legacy optional planner; figure and report decisions belong to C.

Agent A does not select numeric parameters, bind artifact paths, merge Skill values,
or generate report specifications. Route checks only cover nonempty steps, known
tool candidates when present, and dependency integrity.
