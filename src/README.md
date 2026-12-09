# Analysis runtime

`src/` contains Agent B execution, tool registration, runtime paths and analysis implementations.
`mcp_server/server.py` creates the single MCP service, assembles `mcp_server/registrations/`,
preserves legacy imports and runs the MCP stdio server.
`mcp_stdio_bootstrap.py` is the process entry point used by `platform_utils.mcp_stdio_parameters()`:
it accepts `--label` / `--verbose`, keeps dependency import logs on stderr, and reserves stdout for MCP messages.
Child processes use the parent process's Python executable so the selected Conda environment is preserved.

From the project root, after activating the environment:

```bash
python src/mcp_stdio_bootstrap.py --help
```

Normal CLI/Web execution starts this process automatically. Analysis outputs follow the project run-directory rules.

`module_handoff.py` binds explicit file/artifact inputs to module table or label parameters,
checks sample/feature identity, and adapts real Python-callable outputs to the executor manifest/QC protocol.
It preserves producer failure states and writes the original return payload as an audit.
Its file-binding classification is shared by plan compilation, MCP validation and MassOmics adaptation; required scientific parameters remain explicit.

`tool_catalog.producer_parameter_contracts` reads the actual callable behind each
module route, including thin pathway exports. Agent A displays and validates the
nested `parameters` names against that same signature without executing analysis.
Branch-specific fields stay separate; the helper does not register legacy tools.

`result_tables.resolve_result_table(role="statistics")`优先原生全量统计结果，兼容通用交接文件名；存在两个原生统计生产者时继续拒绝歧义，已筛子集不能作为背景。
