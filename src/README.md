# Analysis runtime

`src/` contains Agent B execution, tool registration, runtime paths and analysis implementations.
`mcp_server/server.py` creates the single MCP service, assembles `mcp_server/registrations/`
and runs the MCP stdio server.
`mcp_stdio_bootstrap.py` is the process entry point used by `platform_utils.mcp_stdio_parameters()`:
it accepts `--label` / `--verbose`, keeps dependency import logs on stderr, and reserves stdout for MCP messages.
Child processes use the parent process's Python executable so the selected Conda environment is preserved.

From the project root, after activating the environment:

```bash
python src/mcp_stdio_bootstrap.py --help
```

Normal CLI/Web execution starts this process automatically. See the project README for
[run directories](../README.md#runtime-resources) and [step outputs](../README.md#artifact-contract).

## Plan execution

CLI and web use the confirmed JSON plan. The adapter expands each selected tool into a
Stage. Route mode and execution mode are recorded separately. Task text and Markdown
previews cannot select a tool or insert a conversion. Agent B can correct scientific
parameter types within its retry budget before dispatch. Receipts distinguish original
data sources (`source_paths`) from paths passed to the tool (`input_paths`).

The catalog declares managed output filenames, comparison fields and primary results.
The executor offers registered inputs through `input_sources`. Agent B can omit optional
inputs and must choose a listed reference when several files match the same role.
Paths in a tool response are relative to its output directory. Relative paths in the
run manifest use the run directory. Differential selection publishes both the full
and selected tables, including a header-only selected table when there are no hits.

## Input identity

Planning, web sample discovery and execution use the selected folder or its
`raw/` child. Keep acquisitions in one of these locations. Hidden entries are
ignored and vendor folders count as one sample. Discovery does not imply that
a converter supports every recognized format.

For an explicitly mapped quantitative matrix, the catalog currently exposes
`quantitative_matrix` on `statistics_differential_selection`. Choose
`input_type=quantitative_matrix` and supply the mapping as `matrix_schema` or
`quantitative_matrix.schema.json`. The statistical view excludes internal
standards and clinical columns. Other statistical routes require their declared
inputs. A sample role that conflicts with a reserved group or QC flag must be
corrected at the source.

## Runtime checks

The stdio entry point redirects Python and native import messages to stderr.
`runtime_identity.py` records the protected Python sources and tool catalog in memory.
Agent A planning, Agent B execution and the MCP child each use their own startup copy.
B checks the child's version and registered signatures before requesting work. A later
edit can be reported while an active process keeps using its original sources.
A version mismatch between processes stops dispatch and preserves saved progress.

Explicit resume checks successful calls against the recorded producer and shared
handoff code, alongside the plan, input and output checks. Earlier current-format
calls without a code fingerprint keep the existing checks and report this limitation.
These checks do not freeze external programs, packages or databases.

Web discovery uses the same source list, plus the launch environment and a 120-second
expiry. Refreshing the list leaves running analyses alone. Runtime diagnostics report
R and RAW converters separately. A launcher check cannot confirm support for a
specific input. An explicit `R_B_SCRIPT` takes precedence over environment discovery.

## Public tools and result handoff

The 29 public MCP tools in `tool_catalog.json` use six modules, 00 to 05.
The stage keys in plans identify tool categories. They do not prescribe a sequence.
The loader excludes conflicting names or invalid tools and reports which definitions
were excluded. A broken optional output removes only that output. An unusable registry
stops startup. An existing plan keeps its original tool choices and requires a valid
interface for each selected tool.

A and B use the same catalog names and aliases. Use `steps[].tools` for current
plans. An old plan with a nonempty `alternative_tools` field is view-only.
When several tools run in a step, downstream steps can use all compatible outputs
unless the plan explicitly selects one. Dispatch results require a known method
when published or restored from a completed run.

PCA scores, HCA labels and univariate results have separate table roles. A volcano
plot needs the full table with `feature_id`, `log2fc`, `pvalue` and `significant`.
For a heatmap of 02 results, select the exact published `intensity_scale` of one
matrix. The executor verifies its source before passing the file to the renderer.

Agent B uses the registered candidate tables from GNPS library search, SIRIUS and
CFM-ID. The `tools` selection uses the source labels on the rows. Consensus compares
full structure identifiers within each feature namespace and feature ID and preserves
the original scores and MSI levels. GNPS records the libraries actually searched in
`library_search_audit.csv`. A completed search with zero matches publishes an empty
candidate table. If no library could be searched, the operation fails.

Pathway topology and reaction networks accept a complete input table or a full
statistics background paired with an explicitly published candidate table.
Agent C retains the reporting role and the recorded operation or database selection.

## Planning and execution

Agent A plans the route, dependencies, candidate tools and comparison scope.
It passes the user's figure requests through to Agent C. Agent B chooses scientific
parameters when it reaches a step and can inspect the available data.

For plans with `tool_selection_version: 2`, `choice` asks B to select one method,
`sequential` runs all methods in order and `comparison` runs all for comparison.
Earlier executable plans retain their original meaning, including a single
choice for sequential tool lists in modules 00–02. Only declared data dependencies
supply upstream results. Independent steps use the authorized inputs for this run.
B can select among eligible files by reference. The executor resolves paths and
keeps sample metadata separate.

A revised route requires fresh confirmation and a new run. On the Web, review the
new preview. In the CLI, review the file named in the run receipt's `revision_file`,
then use that file as `--plan` and pass the receipt's `revision_fingerprint` to
`--confirm-revision` with the original output root. The prior run remains intact.

`module_handoff.py` binds explicit file/artifact inputs to module table or label parameters,
checks sample/feature identity, and adapts real Python-callable outputs to the executor manifest/QC protocol.
It preserves producer failure states and writes the original return payload as an audit.
`massomics_adapter.py`, `executor.py` and the project-level `run_executor.py` use
`module_handoff.executor_owned_parameters()` to identify fields managed by the executor,
including input and output paths and sample metadata.

`tool_catalog.producer_parameter_contracts` reads the actual callable behind each
module route, including thin pathway exports. The catalog check in `plan/validate_tools.py`
verifies that declared inputs and outputs exist on the registered interfaces.
`run_executor.py` gives Agent B the nested `parameters` available on each route
and checks the supplied options against the selected tool's interface.

`result_tables.resolve_result_table(role="statistics")`优先原生全量统计结果，兼容通用交接文件名；存在两个原生统计生产者时继续拒绝歧义，已筛子集不能作为背景。
