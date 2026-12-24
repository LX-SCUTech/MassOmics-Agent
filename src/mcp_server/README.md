# MCP service

`server.py` creates the single FastMCP instance, assembles registrations and runs stdio.
The service exposes its tool groups as `REGISTERED_TOOL_GROUPS`.
`registrations/` owns registration definitions and common result serializers; registration modules accept the service instance and never import `server`.


## Public B registry

The active canonical `src/tool_catalog.json` publishes a conversion pre-step plus new five-module script
frontdoors. **29 = 00:2 + 01:3 + 02:3 + 03:12 + 04:4 + 05:5**. Registration decorators use
that catalog before a tool is added to the single FastMCP instance. Startup rejects
missing catalog registrations. Only `registrations/data_conversion.py` registers RAW converters.
Retired names, ChemRICH, the older ORA wrapper and the standalone subject-permutation
design precheck are excluded from the public registry.
The precheck still supports actual fold validation internally. C scientific plotting
has a separate registry and is untouched.

- 00: `convert_raw_to_mzml_msconvert` and `convert_raw_to_mzml_ThermoRawFileParser`
  run before preprocessing for RAW input. Existing mzML skips this step.
  ThermoRawFileParser is Thermo-only. Choose `peak_picking` explicitly. Use `true` to request
  centroid spectra and `false` for the current OpenMS profile-input pipeline.
- 01: `ms_preprocessing_xcms`, `ms_preprocessing_mzmine`, `ms_preprocessing_openms`
  call their existing full-software pipelines. Software parameters belong in
  `parameters`. B explicitly accepts applicable reference values or supplies overrides. No substep endpoints.
- 02: QC, general and batch preprocessing have separate public entries.
- 03: 12 existing analysis methods cover seven method directories. Subject-design
  eligibility checks are internal; actual fold validation remains public.
- 04: `identification_gnps`, `identification_sirius`, `identification_cfmid`,
  `identification_annotation_consensus`. GNPS-owned `operation` selects
  `library_search`, `classical_network`, `fbmn`, or `annotation_propagation`.
  Inputs are operation-specific. The seven standalone library matching algorithms
  have been archived. Historical `library_match_*_result.csv` files remain readable.
  Results identify actual local R/Python producers and never claim remote GNPS execution. SIRIUS/CFM-ID
  invoke their real external producers. Consensus preserves individual scores,
  candidate identity and MSI evidence without promoting MSI through agreement.
- 05: `pathway_enrichment_ora`, `pathway_enrichment_gsea`,
  `pathway_enrichment_topology`, `pathway_enrichment_network`,
  `pathway_enrichment_mummichog`. ORA requires a supported explicit backend/database
  pair: `metaboanalyst_style/kegg`, `clusterprofiler/{kegg,hmdb,biocyc}`, or
  `reactome/reactome`. Scientific parameters, mapping and observed universe are
  forwarded unchanged; database choices do not create extra MCP endpoints.

Catalog `dispatch` routes are the single backend/artifact contract for consolidated
frontdoors. `resolve_dispatch_route` selects exactly one operation/backend contract;
unresolved selection makes no operation-specific output claim. `backend_tool` and
optional `legacy_tool` identify internal routes. XCMS and MZmine use their bound inputs directly.
`required_parameters` refers to top-level inputs; `parameters_required` and
`resource_parameters` name fields inside the nested producer `parameters` object.

Implementation presence does not establish R/CLI/model/database readiness. Missing
MS-DIAL annotation/full-pipeline adapters, MS-FINDER, MetFrag and absent vendor full
pipelines stay unenabled; no placeholders. GSEA does not claim MSEA/PSEA. The three
branches remain `01 CSV -> 02 -> 03`, `01 MGF -> 04`, and `03 + 04 -> 05`.

`tests/test_b_mcp_exposure.py` checks exact exposure, retained schemas, dispatch,
retired-name rejection and real stdio calls using local
fixtures. Its XCMS boundary is a fixture; local GNPS-derived networking and ORA statistics execute
real producers with controlled data/resources. It makes no external execution claim.
