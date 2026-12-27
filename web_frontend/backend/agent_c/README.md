# 网页端 Agent C

本目录保存网页端会话适配层和模块命令行入口。分析执行、B 结果读取、出图和报告生成由项目顶层的 `agent_c` 包提供，本目录不另写一套 C 执行器。

网页聊天由 `web_frontend.backend.webapp` 调用 `session_chat.stream_session_agent_c`。它按会话回执选择 B 的运行目录，确认新版 `plan_final.json` 和 `artifact_manifest.json` 存在后，再调用共享的 `agent_c.runner.run_agent_c`。用户重写报告时可复用当前已交付图件，明确要求重新出图时则重新执行出图。

从 MOA 项目根目录运行共享核心命令行时，需要指定 B 的运行目录：

```bash
python -m agent_c --results-dir /path/to/B-run
```

网页端命令行入口也复用核心命令行，并可通过会话目录名或短 ID 选择当前会话：

```bash
python -m web_frontend.backend.agent_c --project-root /path/to/MOA --session SESSION_ID
```

本目录还保存生物学知识、文献和解释模块。新版 Agent C 在生成报告时会先把 B 的正式产物整理为生物学证据包，再将经过引用、实体和措辞校验的生物学解释交给统一报告写作流程。生物学增强失败时会记录警告并继续使用核心事实生成报告，不会把背景知识写成实验结果。

首次报告写作失败时，重写报告沿用共享的 report_source 校验。只有 B 交接、事实快照、图件来源和审核均可核实时才复用图件。失败版本不会成为当前交付。生物学展示样本按比较分配共同的展示额度，总体注释覆盖率从完整统计及注释交集读取。
