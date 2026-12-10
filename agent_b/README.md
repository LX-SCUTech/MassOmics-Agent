# Agent B

`preflight.py` adapts legacy plans to the shared executor. `artifact_bridge.py`
normalizes tool inputs and paths. `data_probe.py` provides bounded, read-only table
inspection. `decision_agent.py` owns structured single-step decisions and its feedback
loop; `route_editor.py` records tool switches, recovery steps, order changes and
scientific skips. The executor runs registered tools, schedules approved route
changes, and writes observed success, failure and skip facts into the run's
`plan_final.json` via `plan_facts.py`. That file also provides the durable handoff for
independent resume.
