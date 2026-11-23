---
name: c-manuscript-writing
description: Write Agent C reports using a fixed manuscript structure and current-run evidence, with explicit missing inputs and literature provenance.
---

# Agent C Manuscript Writing

## Required structure

Render Title, Abstract, Introduction, Materials and Methods, Results, Discussion, Conclusion and References in that order. Add applicable declarations only when supported input exists. This is a readable research-report structure, not a claim of journal submission compliance.

## Section responsibilities

- **Abstract:** brief sourced background, objective, actual design/method, a few key observed results and conclusion. Never paste the task prompt or concatenate one fact per figure.
- **Introduction:** background and rationale only from identifiable sources; state the current objective. If literature evidence is absent, say that background/gap could not be verified.
- **Materials and Methods:** actual execution records only. Keep planned-but-unexecuted parameters out of the applied-method account.
- **Results:** organize by findings and evidence chain, cite figures/tables, and state observed quantities. Do not narrate the workflow as results.
- **Methods and results output:** supply `manuscript_sections.methods` as prose, and `manuscript_sections.results` as blocks of `{title, text, figure_ids, evidence_refs}`. Each block must cite actual supplied evidence IDs. Combine related figures around a finding; do not create a subsection for each figure. Select representative main-text figures and retain all others in the complete figure attachment.
- **Main-text wording:** explain the supported observation directly. Move substantive qualifications to Discussion. Do not repeatedly append "cannot show", "not X but Y", QA outcomes, source paths or plotting instructions. Actual negative effects, zero selections and non-significant findings remain reportable results.
- **Statistics:** integrate relevant statistics into the finding and actual analysis methods; do not add a standalone "Statistical results" section or raw parameter/source tables.
- **Length:** keep the abstract to a coherent paragraph. Merge repetitive comparisons in Results. Use the task's editorial budget where supplied; do not omit necessary contradictory evidence to meet a word target.
- **Discussion:** interpret results cautiously, distinguish fact/inference/hypothesis, consider alternative explanations and limitations, and relate to cited literature only when source evidence is present.
- **Conclusion:** answer the objective only to the level supported by current-run facts.
- **References:** include supplied or retrieved records with their available identifiers; never fabricate missing citation fields.

## Evidence discipline

Use current-run result facts and execution audits as the authority for numbers, methods, sample scope and status. A literature recipe is contextual evidence, not a record of what this run executed. If a section lacks evidence, retain the heading and mark the missing information; do not fill it with generic claims. A zero observed selection count is a result and must not be converted into evidence that no biological difference exists.

Keep the manuscript body focused. Put exhaustive file inventories, raw parameter mappings, QA logs and source paths in the separate audit output unless they are needed to interpret a main-text claim.

## Main-text figure layout

For new writing responses, explicitly assess single/grouped display and add `figure_layout: {groups: [{figure_ids: [...], layout: "pair"}]}` to a Results block.
Only use that block's completed figure IDs, in their original order. Omitted figures remain independent.
Legacy responses may omit the field; new responses should explicitly choose single when grouping is unsuitable.
Choose `single` (one panel; optional `size`: `compact`, `standard`, `full`), `pair` (two panels),
`grid2` (three or four panels), or `grid2_last_full` (three or five panels, last spans both columns).
Combine complementary evidence around one finding, such as scores and their validation, only when
sample/model/comparison scope is clear. Never force all figures into groups or imply matching scopes
from adjacency. Keep dense heatmaps, long-label VIP charts, complex networks and existing multi-panel
figures independent at full width. Preserve all source labels; layout cannot invent results or statistics.
The host validates and may split groups to preserve page fit. Raster readability still needs visual review.
