# MCP registrations

`register_all(mcp)` publishes the conversion pre-step and active five-module B catalog on the caller's
single FastMCP instance: **28 = 2 conversion tools + 3 + 2 + 12 + 4 + 5**. Catalog gating happens before
decorators register functions. Assembly rejects duplicate and missing public names.

- `frontdoors.py`: three full-software preprocessing entries (XCMS, MZmine, OpenMS),
  three identification entries (GNPS, SIRIUS, CFM-ID), and one ORA method entry.
  GNPS operation and ORA backend/database choices use shared catalog dispatch.
- `ms_preprocessing.py`: nine historical Python wrappers, including diagnostics;
  these names are not registered by `register_all`.
- `compatibility.py`: 67 historical Python wrappers. Only `convert_raw_to_mzml_msconvert`
  and `convert_raw_to_mzml_ThermoRawFileParser` are explicitly restored through
  `register_data_conversion`; other wrappers remain unregistered backups.
- `pre_statistics.py`, `statistics.py`, `identification.py`, `pathway_enrichment.py`:
  the 19 retained public method wrappers plus unregistered backup definitions.
  Catalog gating excludes ChemRICH, the older ORA wrapper and the standalone
  subject-permutation eligibility checker. Actual fold validation remains public.
- `_legacy_result.py`: shared artifact collector, re-exported by `server` for existing callers.
- `_result.py`: serializer for new module results.

The other 77 retired names from the previous 98-name registry remain unavailable through
MCP; their Python implementations and wrappers are retained as backups. C scientific
plotting uses its existing separate registry. Algorithm implementations remain in
`src/tools/`. Registration alone does not establish external runtime or resource
availability. Tests that replace implementation dependencies patch their owning
registration module.

The `00_data_conversion` pre-step accepts RAW and produces complete mzML; existing
mzML skips conversion. Both tools default to vendor peak picking. Set
`peak_picking=false` when preparing profile mzML for the current OpenMS full pipeline.

03+04→05 accepts full statistics in `input_dir` and candidates through `parameters.annotation_candidates_dir` for ORA/GSEA/mummichog; topology/network accept the same candidate parameter at top level. Artifact references resolve both inputs. ORA responses expose `input_connection` evidence, and method responses include `pathway_input_audit.json`. No retired tool is re-enabled.
