# Automated tests

Agent A multi-agent coverage lives in `test_plan_patch.py`,
`test_planning_role_config.py`, `test_planning_agents.py`,
`test_planning_orchestrator.py`, `test_planning_multi_integration.py`,
`test_planning_runtime_guards.py`,
`test_planning_act_invalidation.py`,
`test_multi_skill_postprocess.py`, `test_planning_citations.py` and
`test_agent_a_web_transport.py`. The integration suite uses the active converter
catalog and real planning compiler with offline model responses; CLI failure
tests verify that exhausted output leaves diagnostics and exits before B/C.

This directory contains repository unit, contract and integration tests.
`test_skill_parameter_current_tools.py` checks nested Skill parameter injection
for current B supervised-statistics and XCMS frontdoors, preserving explicit values.
`test_module_handoff.py` checks module input materialization, producer-result preservation,
and execution through real MCP registration functions and registry schemas.

`test_b_shared_migration.py` checks shared-method compatibility after migration.
`test_runtime_resource_candidates.py` checks parameter-aware candidate resource preflight.

`test_b_graph_registration.py` checks graph and topology MCP registrations.
`test_b_pathway_graph.py` checks pathway graph algorithms and contracts.

`test_b_batch_real_contract.py` checks real batch-preprocessing contracts.
`test_b_ora_precision.py` checks ORA numerical precision and edge cases.
`test_b_graph_c_handoff.py` checks real graph producers through C facts and report boundaries.
`test_b_identification_c_handoff.py` checks preservation of consensus candidates, conflicts and original MSI in C.

`test_b_mcp_exposure.py` checks the 26 active new B frontdoors, retired MCP names,
consolidated dispatch and real stdio calls with explicitly labelled fixture boundaries.
`test_publication_plan_bridge.py` checks operation-specific GNPS and ORA planning,
resource/preflight inputs, retired-plan rejection and consensus executor delivery to C.
`test_b_module_contracts.py` preserves legacy Python export/signature checks while
requiring the active MCP registry to contain only the new five-module catalog.

`test_public_result_qc.py` checks catalog-verified public result identities, real MZmine/GNPS artifact roles,
actual mummichog and differential-selection Python producer delivery, and strict file/summary/hash proof for legitimate zero results. Differential selection checks its real selected main table, full background, audit and declared selection rule; explicit targets and positive row bounds remain authoritative.
`test_plan_module_selection.py` checks current public module selection and explicit retired-name refusal;
`test_runtime_resource_candidates.py` checks current catalog routes and private-only retired model resource fixtures.

`test_feature_edge_matrix.py` covers the current XCMS/MZmine/OpenMS producers and preserved private Python writer contracts; legacy writers remain unregistered.

`test_source_of_truth_consistency.py` checks real skill call contexts and nested producer signatures, excludes backup blocks from the existing parser, preserves method-source transfer restrictions and unknown parameter evidence, and verifies exact current-26 catalog/registry closure plus actual retired-call refusal.

`test_current_statistical_plot_identity.py` checks current PLS-DA/OPLS-DA model identities through C plan parsing, explicit producer conflicts, comparison selection and companion PCA cohort requirements; matrix-only PCA cohort claims still require real row/role evidence. It also checks current PLS/OPLS heatmap source tables and complete row/column/value mappings without unrequested legacy plots.


- `test_conversion_registration.py`: two restored RAW-converter MCP names, separate
  pre-step planning, raw/vendor artifact boundaries, profile option and failures.
- `test_raw_conversion_contract.py`: isolated native/container conversion commands,
  plain/indexed mzML structural checks, input discovery and retained failure output.

- `test_cfmid_native_runtime.py`: Docker/native selection shared by producer and
  planner, explicit executable/model overrides, both ionization model directories,
  native argument order and real output schema, bounded Docker inspection and
  read-only container model mounts. Subprocesses are replaced in these offline tests.
- `test_sirius_modern_runtime.py`: SIRIUS 6.6 complete fingerprint/CANOPUS/structure command chain,
  single MGF import, shared login workspace, project-file creation, zero-exit CLI
  errors, actual exported identity/rank fields and fallback to nonempty formulas.
  Actual CLI reference trials are retained separately under the run directory.

- `test_c_report_transport.py`: C complete-response requests carry their actual
  output token budget through the deployment invocation boundary and retain the
  existing bounded truncation retry and finish metadata.

- `test_b_planner_integration.py`: observed metadata availability through actual
  file facts and type reachability, active six-step recipe operations, invalid
  recipe refusal, and current A guidance without retired preprocessing entries.
- `test_planning_transport.py`: isolated planning transport, explicit deployment
  options, and complete-plan defaults for the current DeepSeek model.
- `test_figure_producer_binding.py`: separate VIP-only/joint count statements,
  actual figure selection scope, and references to the preceding selection sentence.
# Producer argument planning checks

`test_producer_parameter_planning.py` checks nested arguments against the real
producer, selected GNPS routes, explicit XCMS metadata, both plan-validation
boundaries, planner guidance and review freshness after repeated 02 compilation.
These checks do not execute mass-spectrometry analysis or contact model services.


- `test_differential_planning_contract.py` checks flat differential producer value domains
  through both planning boundaries, actual entry defaults, unmodified parameters, visible
  source enum guidance and preceding-model VIP references with matching comparison IDs.
- `test_sirius_version_cache.py` checks successful version-probe cache invalidation for
  launcher/JAR/Java/workspace changes; failures and authentication state are not cached.
- Explicit VIP handoff tests in `test_b_statistics_other.py` use fixture model evidence
  and real Python differential statistics; they do not execute the R model themselves.

- `test_pathway_input_connection.py`: maintained ORA/frontdoor plus executor artifact references, all method consumers, full background/selection integrity, namespaces, candidate/isomer retention, native candidate publication, SIRIUS lossless export, and per-pathway deduplication audit. Database branch dispatch tests use an engine substitute; saved-real-data R verification is recorded separately under the allocated run directory.
