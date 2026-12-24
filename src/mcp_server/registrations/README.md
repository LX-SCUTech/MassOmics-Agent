# MCP registrations

`register_all(mcp)` publishes the conversion pre-step and active five-module B catalog on the caller's
single FastMCP instance: **29 = 2 conversion tools + 3 + 3 + 12 + 4 + 5**. Catalog gating happens before
decorators register functions. Assembly rejects duplicate and missing public names.

- `data_conversion.py` registers the two RAW converters and loads their implementations
  from `src/tools/shared/conversion/` only when called.
- `frontdoors.py`: three full-software preprocessing entries (XCMS, MZmine, OpenMS),
  three identification entries (GNPS, SIRIUS, CFM-ID), and one ORA method entry.
  GNPS operation and ORA backend/database choices use shared catalog dispatch.
- `pre_statistics.py`, `statistics.py`, `identification.py`, `pathway_enrichment.py`:
  the 20 public method wrappers. The only ORA entry lives in `frontdoors.py`. All 12 statistics
  entries are public. Fold validation checks subject-permutation eligibility
  internally and has no separate MCP endpoint for that check.
- Statistics registration reads the supported FC definitions and HCA linkage
  methods from `src/tools/statistics/parameter_options.py`. PLS-DA and OPLS-DA
  descriptions summarize the tools. For the selected tool, `run_executor.py`
  supplies nested options to Agent B through `producer_parameter_contracts`.
  Statistical methods are registered from their `src/tools/statistics/` method modules;
  the retired `step8_statistical_analysis.py` and `statistics/legacy_workflows.py`
  are not registration backends.
- `_legacy_result.py`: shared artifact collector imported directly by `data_conversion.py` and `frontdoors.py`.
- `_result.py` loads table and array libraries when processing inputs or results.

C scientific plotting uses its existing separate registry. Algorithm implementations remain in
`src/tools/`. Registration alone does not establish external runtime or resource
availability. Tests that replace implementation dependencies patch the module that owns the implementation.

B supplies actual sample IDs and a single verified `view` to matrix methods.
For an ambiguous view B must choose explicitly. Tool defaults are references. A B
decision can explicitly accept applicable settings via `use_reference_defaults`.
The executor records effective parameters and never fills in a pipeline template.

Large consensus tables and HCA distances use CSV references with a row count,
byte count and SHA256. Each file belongs to the step output directory.
GSEA uses existing local KEGG identifiers. Pathway calls report only new files.
Missing optional summaries raise warnings. Required audit failures stop the call.

The `00_data_conversion` pre-step accepts RAW and produces complete mzML; existing
mzML skips conversion. Both tools require an explicit peak-picking choice. Set
`peak_picking=false` when preparing profile mzML for the current OpenMS full pipeline.

03+04→05 accepts full statistics in `input_dir` and candidates through `parameters.annotation_candidates_dir` for ORA/GSEA/mummichog; topology/network accept the same candidate parameter at top level. Artifact references resolve both inputs. ORA responses expose `input_connection` evidence, and method responses include `pathway_input_audit.json`. No retired tool is re-enabled.
