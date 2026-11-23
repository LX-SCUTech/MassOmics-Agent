# 入口、测试与绘图边界整理

本文保留第一批业务修复前的盘点与验证快照。后续 C 契约、依赖和隔离修复进展以
[第一批计划](../plans/20260910-fix-c-contracts-and-environment.md) 和
[当前测试记录](../testing/README.md) 为准；不要将本文的旧失败数量视为当前结果。

日期：2026-09-10。范围：依次核验步骤 1、2，实施步骤 3、4，评估步骤 5。
不搬核心包、不迁移数据库或输入输出、不执行集成修补脚本、不删除旧文件、不修改 `.env` 或 CI。

## 步骤 1、2：核验已有外围整理

开始执行时，根目录脚本已位于 `scripts/setup/`、`temporary_script/migration/` 和
`temporary_script/experiments/`。项目、文档、维护脚本、临时脚本四个导航入口已建立。
本次未重复搬动。直接检查当前源码与链接，不依赖历史运行结果或旧验收日志。

- 11 个已归类 Python/Shell 脚本语法有效，根目录不存在对应同名旧脚本。
- 四个导航文件的本地 Markdown 链接可解析。
- 五个 CLI 主链路/兼容入口的项目内导入目标存在。
- 都匀批量脚本引用当前分类路径。

这证明外围归类和路径引用有效，不代表外部依赖或完整分析流程已经通过。
早期 `verify_layout.py` 依赖搬迁时的固定内容校验值，只用于当时快照；后续合法修改入口后，
不要通过改写旧校验值来伪造旧验收再次通过。

## 步骤 3：发现规则

正式发现范围为 `tests/`、`agent_c/tests/`、`web_frontend/backend/`，不搬测试文件。
`importlib` 导入模式解决两个 `test_agent_c.py` 的命名冲突；配置测试验证两个模块身份和
业务包位置没有互相覆盖。根 conftest 阻止读取本机 `.env`，避免测试继承文件中的真实配置。
外部文献语料测试明确归入 integration；其断言保留。详见 [测试入口](../testing/README.md)。

## 步骤 4：Web 入口与资源

`run_web.py` 是唯一启动实现；默认 `0.0.0.0:8888`，支持 `--host`、`--port`、`--check`。
旧入口作为薄包装保留 8001/8000 默认端口和 simple 预检语义；导入入口不启动服务。
活动 JS/CSS 只来自 `web_frontend/static/`。旧的顶层 JS/CSS 未删除、覆盖或合并，
用途和维护边界在 [Web 说明](../../web_frontend/README.md) 明确。

## 步骤 5：15 个同名模块并非 15 份等价实现

逐项比较当前源码以及归一化导入路径后的 AST；未修改这些业务模块。

| 分类 | 模块 | 结论 |
|---|---|---|
| 已共享的兼容转发，共 6 个 | `literature_corpus`、`literature_evidence`、`literature_figure_style`、`literature_paths`、`literature_plot_knowledge`、`literature_rag` | C 文件已转发 Web 实现，不要再次合并。新增测试验证关键函数为同一对象。 |
| 字节相同，共 2 个 | `json_parse`、`plot_fonts` | 可作为后续小范围共享候选，但本轮不为减少两个文件新建公共包或改变依赖方向。 |
| 有实际能力差异，共 4 个 | `plot_edit_registry`、`plot_theme`、`plot_renderer`、`semantic_plot_renderer` | 不能只替换导入路径。Web 图型集合、配置字段和渲染行为均更广，需先确认哪些能力要同步。 |
| 职责不同的适配层，共 3 个 | `session_storage`、`plot_versioning`、`web_llm` | 保留分离；C 无网页会话迁移/版本链，且 LLM 客户端不同。 |

关键证据：

- `agent_c/plotting/literature_rag.py:1` 等六个模块是兼容转发，不是完整副本。
- `web_frontend/backend/plot_theme.py:299` 保留 `vip_threshold`、ellipse、孤立点、网格、
  色图、注释列等扩展；C 的同名配置归一化没有对应的完整语义。
- `web_frontend/backend/plot_renderer.py:137` 的得分图支持额外 `data_dir`，读取解释方差并
  使用置信椭圆/QC 等处理；Web 还多出 VIP、热图及网络绘图入口。
- `web_frontend/backend/semantic_plot_renderer.py` 多出论文专用图型与网络数据推导；
  `plot_edit_registry.py` 的数据就绪检查也并非等价。
- `agent_c/plotting/session_storage.py:1` 只返回绘图子目录；Web 同名层会创建和迁移会话目录。
- `agent_c/plotting/plot_versioning.py:1` 返回空版本指针；Web 维护有效版本与当前指针文件。
- `agent_c/plotting/web_llm.py:1` 适配 `src.llm_client`；Web 版本支持请求级模型/API 覆盖。

进一步回归表明：**已经共享不等于兼容正确，暂不继续合并。**
`tests/test_agent_c_rag.py` 的 7 项测试失败，包括兼容层没有 `clear_retriever_cache` 和
`_curated_chroma_path`、检索未保留 `purpose` 语义，以及报告事实/解释证据字段不匹配。
`tests/test_agent_c_plot_specs.py` 的 2 项也失败：PlotSpec 的 figure_id 未保留、RF 图未被转换。
这些失败在原 `prepend` 导入模式下独立执行仍可复现，不是新发现规则制造的命名冲突。

建议先单独恢复/确认 CLI 的 RAG 与 PlotSpec 契约，再决定兼容适配还是共享实现；不要将 Web
的会话、版本或请求级凭据语义带入 CLI。本轮未修改这些业务实现，也未建立新的公共绘图包。
新增共享对象测试只描述当前转发关系，不证明 CLI 所需接口和科研语义全部兼容。

## 配置统一评估：不能只改 webapp 的两个常量

- `config.py:11`、`config.py:15` 支持 `MOA_INPUTSPACE`、`MOA_OUTPUTSPACE`；计划默认目录
  随 `MOA_OUTPUTSPACE` 派生。
- `web_frontend/backend/session_storage.py:104` 起仍按传入的 project_root 拼接
  `inputspace`/`outputspace`，会话、上传、产物等多处调用这些函数。
- `web_frontend/backend/webapp.py:66` 起定义静态资源与数据库，数据库仍在
  `web_frontend/data/sessions.sqlite3`；模块导入还执行初始化和旧会话目录迁移。
- 两个 C runner 都消费显式 `results_dir`，默认输出 `<results_dir>/agent_c_output`；
  Web 的 `agent_c/session_chat.py` 从会话根目录选取结果，再传给 runner。

因此仅修改 webapp 常量会让路由与 session_storage 选择不同位置；直接将 CLI 的环境变量
套给 Web 还会影响旧会话可见性和自动迁移。下一步若要真正统一，先定义一份不依赖 LLM/.env
加载的路径解析契约，再同步所有读写消费者；数据库路径和旧会话迁移需独立确认。
本轮没有改变环境变量优先级、默认数据位置或迁移行为。新增测试明确记录当前差异，
未来变更契约时应同步修改该测试，不能误把“差异已记录”当作“已统一”。

## 验证结果及未解决项

- 最终配置成功收集 1440 项测试，无同名模块收集冲突。
- 入口、测试发现和绘图边界：72 项通过；其中两条实际 matplotlib 路径均输出可解码 PNG。
- 扩展至 C RAG、PlotSpec、可移植路径、包内 C 和 Web 数据契约等边界后，102 通过、9 失败；
  失败全部来自前述 CLI RAG/PlotSpec 契约。不能据此宣称两条完整链路回归通过。
- HTTP：用 MOA Python 3.10 在随机本机端口验证成功；页面及活动 JS/CSS 字节正确，旧 URL
  返回 404。SQLite 位于临时目录；不读取 `.env`、不执行真实会话迁移、无文献预热。
- 完整非集成回归曾执行一次：1316 通过、74 失败、17 错误、5 跳过、18 未选中。
  这是补充绘图边界测试和文献测试标记之前的结果，不能当作最终全量通过证据。
- 当前 Python 3.13 缺失 `pymzml`、`llama_index`、MCP 服务子模块、fpdf 等；此外 Web 的
  B 根目录名称、字体基线和部分 Skill 检索预期存在失败。未改业务实现或放宽断言来掩盖。
- B 根名称（`MOA_complete` 与旧预期 `MassOmics-Agent-B`）、字体（14 不大于 16）、
  fpdf 缺失三项在原 prepend 模式下独立复现。入口/隔离脚本等 5 个文件通过 mypy，
  9 个 Python 文件通过 3.10 语法检查，6 个当前导航文档链接检查通过。
- 无完整数据分析、LLM、外部软件、PDF、真实会话迁移验收；这些仍需相应环境与专项任务。

新增临时核验脚本只有 `temporary_script/organization/verify_web_http.py`，用途已登记在临时
脚本索引。正式回归测试新增 `tests/test_web_entrypoints.py`、`tests/test_test_discovery.py`、
`tests/test_plotting_boundaries.py`。未运行安装命令，未提交或推送 Git。
