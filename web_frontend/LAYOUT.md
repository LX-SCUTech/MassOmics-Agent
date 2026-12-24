# 根目录 `web_frontend` 代码区块

网页负责会话、用户确认和流程控制。三阶段共用当前项目的代码和工具目录。

| 角色 | 共用代码 | 网页侧适配 |
|------|----------|------------|
| A 规划 | `plan/` | `backend/agent_a/massomics_planner.py` 生成或修订计划，等待用户确认 |
| B 执行 | `src/`、`agent_b/` | `backend/agent_b/` 核对计划后启动独立执行进程 |
| C 出图和报告 | `agent_c/` | `backend/agent_c/` 连接网页会话和本次执行结果 |

独立交互式分析从仓库根运行 `python main.py`。继续已确认计划的联调命令见 [后端说明](backend/README.md)。

## `backend/` 按职责（文件先不搬家，只分区）

物理路径保持原样，避免一次改 70+ 处 import。对照下面找文件。

### 1. 编排器（用户会话）

`webapp.py` `workflow.py` `chat_router.py` `agent_intent.py` `agent_jobs.py` `agent_runner.py` `abc_run.py` `abc_contract.py` `agent_backends.py` `session_storage.py` `session_metadata.py` `metadata_editor.py` `web_llm.py` `llm_security.py` `anti_hallucination.py`

### 2. Agent A 适配

`agent_a/`（`massomics_planner.py`）
流程参考与工具手册由仓库根目录下的 `plan/knowledge_service.py` 建立索引。

### 3. Agent B 适配

`agent_b/`（`massomics_executor.py`、`execute_cli.py`）

### 4. Agent C（出图、报告、改图/拼图）

`agent_c/runner.py` 转到项目顶层的 `agent_c.runner`，正式出图由 `agent_c.evidence_figures` 负责。

图件操作使用 `analysis_intent.py`、`plot_edit_*.py` `plot_renderer.py` `plot_data_contract.py` `plot_versioning.py` `generic_plot_edit.py` `semantic_plot_renderer.py` `visual_*.py` `image_merge_*.py` `plot_session_goal.py` `literature_rag.py`

共用组件在仓库根的 `agent_c/plotting/`，包括 `json_parse.py`、`plot_fonts.py`、`paper_plot_helpers.py`、图型和源表注册、绘图文献及样式模块。

C **禁止**调用 XCMS / mixOmics 等分析工具。

### 5. 前端静态资源

`index.html` `static/app.js` `static/styles.css` `static/i18n.js`（根上若还有一份 `app.js`，以 `static/` 为准）

## 启动（本目录）

在 moa 环境的仓库根目录运行

```bash
python -m uvicorn web_frontend.backend.webapp:app --host 0.0.0.0 --port 8010
```

确认探测：`GET /api/agent-backends` 里 `massomics_root` 与 `massomics_b_root` 相同。

网页通过 `/api/mcp/inventory` 查询实际注册的工具，依据同仓库的 `src/tool_catalog.json` 标明可用范围。网页规划无需旧工作流模板。

不要随便 pull `softwares_database_RAG` 里的大 json。
