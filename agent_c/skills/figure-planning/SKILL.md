---
name: c-figure-planning
description: Plan Agent C figures from the research question and current-run evidence; choose registered charts, evidence-linked panels, or a validated custom chart specification.
---

# Agent C Figure Planning

## Purpose

Plan figures that answer the user's scientific question using only current-run evidence. A paper with a similar objective is a candidate reference, not proof that the user requested reproduction or that its results exist in this run.

## Workflow

1. State the Results-level question and the candidate figure's one-sentence claim.
2. Bind every proposed quantitative panel to one current, valid producer and its actual result file, fields, sample scope, units and statistical facts.
3. Select the smallest set of panels that supplies distinct evidence roles. Use setup, primary comparison, control/validation, decomposition or boundary panels only when the available evidence supports them.
4. Route a supported chart to a registered renderer. If the requested view is not registered, propose a declarative chart specification using only bound data and supported marks; the host validates and compiles it.
5. Mark missing measurements, unsupported chart semantics, ambiguous sources or unavailable methods as blocked. Do not substitute a visually similar chart and imply it answers the same question.
6. Record the candidate, evidence references, renderer route, result status and reason in the run's figure plan.

## Evidence boundaries

- Planned observations are not results.
- A plot or literature figure cannot create missing measurements or statistics.
- A correlation or feature network does not establish causation or biochemical mechanism.
- Candidate annotations are not structure confirmation.
- Do not invent sample size, p values, thresholds, identities, units, or error bars.
- Do not describe a target paper as identified unless a source record supports that identity; record uncertainty when retrieval is ambiguous.

## Custom charts

Custom figures use the host's constrained chart specification and approved chart primitives. Do not emit unrestricted executable source. Input paths must resolve under the current results root; output paths must remain under the current Agent C figure output. Unsupported transformations or statistics are rejected, not guessed.

## Final review

Check that each panel contributes a necessary inference, labels and units match data, sample/statistical definitions are available, the caption explains the display, and the rendered asset passed its checks. A failed or unavailable check remains visible in the delivery status.
