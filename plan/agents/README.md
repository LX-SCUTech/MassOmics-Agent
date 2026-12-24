# Independent planning roles

`base.py` adapts plain-text and extended completion callbacks, applies per-role
configuration and bounds JSON/truncation retries. Each role whitelists its context.
Knowledge queries are host-mediated and evidence identity remains in EvidenceLedger.
No role may invoke another role or run scientific tools directly.

- `knowledge_agent.py`: workflow and method references only. The agent can cite
  skills it has read, retrieved passages shown in this task, and exact excerpts
  from supplied references. The orchestrator records failures in this optional
  phase as warnings and continues with an empty brief when synthesis fails.
- `core_planner_agent.py`: lightweight routes and whole-route rewrites.
  Revisions use saved constraints and the previously verified knowledge brief.
  A disabled supervised model must be omitted from the route.

Agent A does not select numeric parameters, bind artifact paths, merge Skill values,
or generate report specifications. Agent C handles figures and reports.
See `plan/route_validation.py` for route checks, including required dependencies
and preservation of completed steps during replanning.
