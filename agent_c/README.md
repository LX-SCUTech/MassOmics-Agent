# Agent C

Agent C consumes a run directory, inventories current result artifacts, renders suitable figures, and writes the final report.

Agent C and Web share table and artifact checks in `src/`, knowledge settings in `config.py`, and retrieval in `plan/`.

Running C requires both `plan_final.json` and `artifact_manifest.json` from the same B run. C matches successful calls to published artifacts and uses the user requests recorded in the final plan. An initial A plan cannot replace either file. The web contract is available at `GET /api/agent-c/contract`. The old plan-parsing endpoint has been retired. Saved plans and reports remain available for read-only viewing. Use `python -m agent_c --results-dir RUN_DIR --parse-plan-only` to inspect the final plan alone.

B records checksums for published CSV, TSV and JSON results and identifies auxiliary
evidence by its role. C checks these files when loading and before publishing.
Older receipts without checksums are read without changing them. Pathway counts
refer to rows in the result table selected by B. A zero-hit conclusion also requires
B's supporting record. The public A, B and C descriptions live in each agent's
`contract.py` and the web endpoint combines them.

A report rewrite verifies the selected edit against its original input tables and
sample groups, then reviews the result and affected panels. Single-component PLS-DA
plots use one measured axis. Annotations can only change background pixels.

C uses the run's `knowledge_index.json` to register background excerpts from user documents in `evidence_ledger.jsonl`. The writer can cite user references and reviewed method passages in that ledger. The Markdown and PDF share a list of cited sources. Each citation in `agent_c_manifest.json` maps to a ledger entry by chunk ID and content hash. Use `--no-literature` to skip this step. Missing or unreadable literature produces a warning.

### Visual references

During selection, custom plotting and panel composition the model may request a chart example. Web edits, merges and requested plots consult examples on explicit style requests. The shared reader checks this run's registered papers and figure passages. A supplied Markdown figure requires an audited local PNG or JPEG with matching document and image hashes. A session without that audit can still use verified text. Planning skills and tool manuals are excluded.

For a recognized chart without a local match, the reader can search open-access PMC articles by a fixed metabolomics and chart query. No user text, file names or measurements enter that search. An available image goes to the configured vision model. The run ledger stores the source, figure label, hashes, caption and any design observations under `visual_reference`. A caption alone cannot support claims about unseen colors or layout. These examples do not supply scientific facts or manuscript citations. A design suggestion does not override a built-in renderer's data or style constraints.

Use `--no-literature` for a C run without references or `WEB_LITERATURE_PLOT=0` to skip plot guidance. `WEB_LITERATURE_PLOT_RAG=0` controls only the local retrieval supplement. A failed search or image interpretation does not stop plotting.

The writer reads optional [writing guidance](skills/manuscript-writing/SKILL.md) once per draft cycle, including report-only runs. Each revision uses the same guidance, separate from the evidence. Missing, unreadable or blank guidance produces a warning in `agent_c_manifest.json` and writing continues. The manifest's `skills` list records the ID and SHA-256 of each distinct guide version loaded during this delivery. Reusing figures does not copy the previous delivery's skill list.

C checks the draft's structure, citations, figure markers and recorded facts before asking the text model for an independent manuscript review. The reviewer receives the draft and the same evidence in a separate request. Up to five rounds are available. C delivers the latest complete draft that passed the program's checks even if review suggestions remain or model review was unavailable. Review notes stay in `report_review.json` and the manifest identifies the delivered draft and its review status. Markdown and PDF use that same draft. If no draft passes the program's checks, any prior delivery stays available.

The C model client respects a reported output limit on the first request and on retries. After truncation it can retry once with up to twice the allowance. When the client reports a context window, C subtracts the provider's input token count for that same request and skips expansion if the count is missing or there is no extra room. With an unknown window, the single retry remains available. Empty or still truncated responses are marked incomplete and supply no text to downstream steps. Manuscript writing and reviewing each allow this retry only on their first request. It does not consume a revision round.

For PCA, B records the original groups and explicitly declared sample roles in `plan_final.json`. C matches score rows by sample ID. Groups control display. Explicit cohort claims require recorded roles for the plotted rows. Built-in score plots use a single registered model. When PCA provides only PC1, the plot uses one score axis and separates groups into display lanes. An explicit two-axis request requires two measured components. The snapshot records the feature count from the published loadings and the variance ratios from the same call when available. Missing measurements cannot establish zero hits.

Use `--language zh` or `--language en` to select the report language. Otherwise the writer follows the latest active report-language instruction in the original request, plan reviews and subsequent instructions for this analysis. A first report without a preference follows the main task language. A report-only revision keeps the previous language unless the new instructions change it. The manifest records `report.language` and `report.language_source`. Markdown and PDF use the same language. Figure images and original reference titles are preserved.

Existing reports can be viewed regardless of the directory name. A new execution requires a timestamped B run. Use `--goal-text` to pass additional user instructions. Use `--report-only` to revise the report using the existing reviewed figures from the same B artifacts.

The writer may use a short Markdown table for key measurements. It should explain the result in prose and leave full data inventories in the analysis output. The reviewer checks the table against the evidence, including groups, units and headings. Web and PDF use the same Markdown table parser.

Initial PDF generation and re-export check each figure ID, relative path and PNG digest against the selected delivery. The web report viewer also supports explicit revisions through `report_edits.py`. A revision verifies the original snapshot, selected file and edit record, checks the rendered figure against its source, and reviews the figure and any affected composition before rewriting. Display changes remain separate from B statistics. A failed revision leaves the previous report available.

C checks the figure plan against the active requests extracted from the user's messages. Each request needs a figure or a documented reason for omission. Rendering allows five attempts per figure, including input corrections. A PDF-only repair re-exports the same SVG once and checks it separately. It does not consume another drawing attempt.

Both initial delivery and report reuse require explicit visual approval, `data_verified: true`, an empty defect list, and an auditable PDF free of blocking findings. If an otherwise positive review omits the boolean data verdict, C requests one more review of the same image. A second omission leaves the figure unapproved. If the reviewer confirms data consistency and only layout issues remain, C lists PNG and SVG previews under `review_required` in the manifest and saves them in the figure run's `needs_review/` directory. These previews do not count as approved figures. A run with no approved figures remains failed.

Custom rendering requires Bubblewrap (`bwrap` on PATH). Input tables are mounted read-only. The time limit is 120 seconds.

## Figures and paper compositions

Evidence figures use registered inputs. C displays existing PCA scores and published ROC curves
with any supplied confidence intervals. Model fitting and interval estimation stay upstream.
For sample correlations, select the stored values or explicitly choose log1p for nonnegative
linear intensities. The figure ZIP includes the plotted data as CSV. Report-only rewrites
verify the original inputs and the companion CSV against their recorded SHA-256 hashes.

A differential heatmap overview fits one page of up to 60 rows, usually 25–50.
C checks the selection size before rendering. An explicit Top N or complete request binds
to its source message and comparison. The first page appears in the manuscript. The
collection retains every requested row in ascending adjusted P value order when FDR
is enabled, otherwise ascending P value, with feature ID breaking ties.

The default display applies log1p to linear abundance and then a row Z-score (population
standard deviation, constant rows set to zero). The shared scale is symmetric around zero.
Colors compare samples within each feature. An explicit abundance view preserves the
requested transformation without row scaling. Display choices leave statistical selection intact.

C preflights representative differential pages before bulk export. Every page receives a
geometry check. The visual scope includes preflight pages, first and last pages, warnings,
and any additional selected or previously rejected pages. A full visual review checks every page.
The attempt directory records page facts and a render signature. Repeating a failed configuration
stops export. A page-specific layout revision can reuse unchanged approved pages.
Report-only rewrites verify all three formats of every page.

For a complete VIP heatmap, choose the registered selection and statistical input matrix
from one model and comparison. Use renderer `vip_heatmap`, `selection` of `vip_only` or
`joint`, and `display_top_n="all"`. C retains unannotated feature IDs and groups the sample
columns without clustering them. The manuscript starts on page 1. Readers can browse
both differential and complete VIP pages in the web report. The collection, ZIP and
report-only rewrite preserve reviewed pages. Ranked Top-N VIP plots remain separate.

For a PLS-DA permutation plot, C selects one published permutation table from a completed
fixed-matrix validation. C binds the metrics table from the same model, uses the recorded
final component for the reference lines, and checks the observed values against the shared
facts. The horizontal axis shows the permutation index. The figure follows the same layout
and visual review as other built-in plots.

For a pathway figure, C selects one published primary table and binds the supporting tables automatically.
The built-in views cover ORA, compound–pathway links, coverage, impact versus raw P,
DA scores and GSEA/MSEA. Coverage distinguishes distinct structures in the mapping audit
from hits in the reported subset. DA uses the measured, unambiguous compound directions and
counts selected up/down compounds in its numerator. Conflict and missing counts are reported.
Impact and raw P are paired only when B records matching Reactome species, release, input
hashes, contrast, background and pathway membership. C does not refit enrichment.

After individual figures pass layout and image review, Agent C can ask the model whether a paper composition is useful. It selects 2–12 approved PNG panels, their order and column count for up to one composition per run. The resulting SVG and PDF embed those raster panels. The combined image is reviewed separately. The run retains both individual figures and an approved composition. Explicit composition requests that the evidence cannot support are recorded with a reason. Failed compositions do not remove approved individual figures. Optional guidance is read from agent_c/skills/figure-planning/SKILL.md. Missing guidance is recorded as a warning.

New compositions use one consistent size for panel letters, one for titles, and one for body text. The defaults are 8 pt for letters and body text, and 11 pt for titles. C can adjust each class. Editable SVG text is set at final print scale. A multimodal visual review estimates the body-text size in each final-size panel and applies both limits of 0.5 pt and 5 percent. The estimates are not precision measurements. Groups are rejected for revision when raster or outlined text cannot be estimated reliably against both limits. Source figures remain unchanged.

A composition is rendered from the same SVG for PDF review and a 300 dpi PNG. This requires rsvg-convert and PyMuPDF. The first rsvg-convert on PATH takes priority. The Python environment and the operating system’s default search path are also checked for a distinct fallback. Only the failed format is retried after a timeout. Review uses both PDF text geometry and a vision model. PDF-only review defects are handled separately from image redesign.

C uses the planning service by default. Explicit `LLM_*` settings take precedence, followed by the current request and then explicit client arguments. Changing only the key preserves the selected address. A different address requires its own key.

Set `MASSAGENT_VISION_MODEL` in the process environment or project `.env` to select an image-capable model. It uses the same configured service and API key as C's other requests. Without it, review uses the default or selected model, which must accept images.

C and Web check the paper SVG for panel overlap, row tops, column centers and label positions before publication. PDF review records pages with embedded images or missing text boxes under `limited_pages`. These areas require visual review because PDF text extraction cannot inspect lettering inside a bitmap. A PDF with no measurable text remains unauditable.

## Delivery history

Web and the session CLI use the B run selected by the session receipt. The standalone CLI uses
`--results-dir`. Only one C generation or rewrite can run per B directory at a time.
Each call gets a directory under `<B run>/agent_c_output/`. The standalone CLI also accepts a
dedicated `--output-dir`, bound to one B run. Choose a fresh directory when ownership of an
older custom output cannot be verified. The atomic `current.json` records
the most recent usable version and the most recent complete version in `last_ok`.
A failed or interrupted run leaves the previous report accessible. A partial delivery
can include a report and figures even when the PDF album or ZIP is unavailable.

Use `python -m agent_c --results-dir RUN_DIR --regenerate-pdf` to save a new PDF from the
current draft without a model request. Supply `--snapshot-id ID` to require a specific current
snapshot. Web always supplies the opened snapshot. Both entry points verify the B handoff,
draft and images. New deliveries record checksums for the handoff, facts and draft.
A damaged facts file prevents rewriting. Viewing an intact report and exporting its verified
draft remain available independently. The original PDF and all copies are retained.
`latest_pdf.json` identifies the latest copy within that version.

A report-only run validates the B inputs, approved PNG, SVG and PDF files, audit records
and previous package. It rebuilds the album from those figures and the revised captions.
An inconsistent archive generates a warning. Changed figures require a new rendering.
Flat historical reports remain readable. The publication manifest records panel order,
sources, reviews and archive entries. Only registered B validation outputs supply PLS-DA
metrics. Fold-local and fixed-matrix results are reported separately.

## 外部表格图与统一导出

用户提供的 `tea_constituents.csv`、`bioactivity_assays.csv`、`sensory_scores.csv`、`correlation_matrix.csv` 及可选辅助表只能通过明确的上传目录接入 C。它们会复制到本次快照专属的 `agent_c_inputs/<snapshot_id>/`，登记文件指纹、来源和列结构，不会伪装成 B 的工具产物。网页和 CLI 都使用同一套登记与来源核对规则。报告重写时只接受同名且指纹一致的外部表。

六类表格图的报告重绘复用 `agent_c/plotting/table_plots.py`。网页编辑记录统一使用 600 PPI，旧的其他分辨率编辑记录不再作为当前重写候选。HCA 使用 B 已交接的矩阵顺序，正式 B 来源不在 C 侧重新计算聚类树。独立外部矩阵仍可显式要求绘制聚类。

### Evidence scope and recovery after writing failure

When no delivery has been published, a report-only request can use a failed
writing attempt with a complete matching snapshot, verified B inputs and approved
figure files. Failed drafts and check details stay in report_drafts and
report_review.json. Opening a delivery still requires a published version.

Executed HCA trees and clusters are distinct from clustering derived from PCA.
Between-model observations compare ranks within matching biological cohorts and
feature sets. QC inclusion and transformations can differ between fits. The
annotation percentage uses the full selected-feature intersection for one comparison.
Displayed examples are a bounded subset. Abundance summaries use verified linear
intensities. Row-standardized heatmap colors show within-feature patterns.
Descriptive pathway coverage and associations do not imply significant enrichment.
