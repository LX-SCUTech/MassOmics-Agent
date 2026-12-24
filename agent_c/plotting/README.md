# Shared C plotting

The web backend and Agent C share plot definitions and table checks from
`plot_edit_registry.py`. Automatic report plots bind files from that run's
`artifact_manifest.json`. Interactive edits use the recorded source table.
The web backend owns user requests, edit history and session paths.

The report planner can use renderer `table` for the six kinds in `TABLE_PLOT_TYPES`.
It selects the primary published table ID and, when available, a matching
correlation p-value or HCA sample metadata ID from the same execution.
Only explicitly selected inputs are read. C and web edits use `table_plots.py`.
Differential heatmaps keep the statistical ranking and a shared log1p scale
across pages. They do not use the generic matrix clustering order.

For a complete VIP heatmap the report planner selects renderer `vip_heatmap`,
`selection=vip_only` or `joint`, and `display_top_n="all"`. Use the ordered
pair of table IDs in `vip_heatmaps` for one model and comparison. C displays
the corresponding statistical input as stored unless a display transform is
specified. All selected feature IDs are retained, including unannotated rows.
The default page size is 60. The main figure is page 1. Later pages share
its global row order and color limits. Column clustering is disabled.

The separate `heatmap_vip` presentation `vip_ranked_columns` uses the ranked
matrix and a positive integer display limit. It allows column clustering and
keeps VIP rank for rows. Automatic sizes can grow to fit labels. Explicit
sizes are preserved and may trigger a warning.

`volcano_data.py` prepares volcano coordinates, classification and labels for
PNG, Vega-Lite and ECharts. Automatic and requested report plots use the same
registered evidence for the selected full table. Producer flags take precedence.
Display lines never reclassify points. Counts distinguish the full table from
points drawn and record omissions due to missing coordinates.

`heatmap_data.py` checks the selected matrix, preserves feature and sample IDs,
and verifies empty selections. Transformation labels require producer evidence.
PLS-DA and OPLS-DA permutation tables have separate renderers.

New grouped PCA and PLS-DA plots default to the original style. An explicit
SIMCA, ggplot or publication configuration stays in effect. The web editor
keeps the saved style when editing only the title. For a VIP heatmap, set
`heatmap_presentation` to `vip_ranked_columns` to order features by the
bound VIP table and optionally cluster sample columns.

`mass2motif_overview` draws load bars. `motif_spectrum_heatmap` uses only
the score matrix. `mass2motif_association` uses both the score matrix and
the matching motif table to display representative associations.

Both entry points import fonts, JSON parsing, plotting helpers and literature
support from this package. A web session supplies its goal via
`web_frontend/backend/plot_session_goal.py`. Figure literature is optional.
The report runner still reads its own run's knowledge index and evidence ledger.

This package renders and edits scientific figures from existing analysis results.
`journal_export.py` saves Matplotlib and native Vega-Lite figures as PNG, PDF
and editable SVG with resolution and font-audit records. Web callers import
this shared implementation directly.

`web_llm.py` uses the shared `src/model_transport.py` request client. It reads
the optional image model from the same process or project `.env` settings as
other MOA configuration. The selected image model uses the configured service
and key. A request can expand its output allowance once after truncation when
the model limits and returned input-token count allow it. Empty or still
truncated retries are marked incomplete and their partial text is not returned.

DeepSeek requests use `thinking: {type: disabled}`. Other model requests retain
their existing request behavior. Automatic plots bind to the current run's
handoff inventory. The edit registry also supports web figure editing and
source validation.
