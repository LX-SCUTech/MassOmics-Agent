# Agent B

`preflight.py` checks the confirmed route and initializes its execution copy.
Legacy staged plans remain read-only. `src/massomics_adapter.py` derives required
exports per candidate. The executor returns conflicting explicit choices to B
for correction before calling the tool. `artifact_bridge.py`
normalizes tool inputs and paths. `data_probe.py` provides bounded, read-only table
inspection. `decision_agent.py` owns structured single-step decisions and its feedback
loop; `route_editor.py` records tool switches, recovery steps, order changes and
scientific skips. The executor runs registered tools, schedules approved route
changes, and writes observed success, failure and skip facts into the run's
`plan_final.json` via `plan_facts.py`. That file also provides the durable handoff for
independent resume.

B receives the original user requests and subsequent corrections separately from
program checks and reference material. Invalid selections return to B with feedback
within the decision budget. A failed tool can be replaced outside the confirmed
list only when the step permits it through `allow_replacement`. The executor
checks input and output compatibility and preserves the approved comparison scope.
When the route needs revision, B can send `request_replan` with failure evidence.
A revises unfinished work in a separate draft. See [the runtime guide](../src/README.md#planning-and-execution)
for confirmation and execution.

B decides before matrix materialization. The executor supplies input/output paths, metadata identity and derived matrix fields; B may only change scientific options. Recoverable view/parameter errors return to B, while data identity or filesystem integrity errors stop with diagnostics. Step outputs are isolated under `steps/step_<number>/attempt_<number>/`; failed retry files remain inside the same run under `_invalidated/`. Resumed runs use the final route order and actual method receipts.
