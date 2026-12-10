# Agent B

`preflight.py` adapts legacy plans to the shared executor. `artifact_bridge.py`
normalizes tool inputs and paths. `data_probe.py` provides bounded, read-only table
inspection. `decision_agent.py` owns structured single-step decisions and its feedback
loop; `route_editor.py` records tool switches, recovery steps, order changes and
scientific skips. The executor runs registered tools, schedules approved route
changes, and writes observed success, failure and skip facts into the run's
`plan_final.json` via `plan_facts.py`. That file also provides the durable handoff for
independent resume.

B decides before matrix materialization. The executor supplies input/output paths, metadata identity and derived matrix fields; B may only change scientific options. Recoverable view/parameter errors return to B, while data identity or filesystem integrity errors stop with diagnostics. Step outputs are isolated under `steps/step_<number>/attempt_<number>/`; failed retry files remain inside the same run under `_invalidated/`. Resumed runs use the final route order and actual method receipts.
