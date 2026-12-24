# official-tools：B 的本地工具使用手册

本目录是 **B（执行智能体）参数决策参考**，与 `skills/software-params/`、`skills/lcms-*` 等
`workflow_reference` 流程参考分开存放。B 通过 `plan/knowledge_service.py::load_skill_for_tool`
按**当前公开工具的精确名称**读取本目录的手册；缺少手册只告警，不阻断分析。

## 定位（重要）

- 手册是**建议性参考资料**，不是上游官方手册，也不替代上游文档。科学取值由 B 依据本次真实数据决定；
  手册写出的默认值只是程序默认，**不构成推荐**。
- 每份手册必须把四类来源分开标注：
  `[官方]` 上游官方文档/官方源码/发布说明 · `[本地]` MOA 实现契约 · `[论文]` 方法论文 ·
  `[未核实]` 本轮未取得或未实测（必须写原因）。
- **MOA 自有流程**（例如 02 预处理三条配方、04 候选共识、05 拓扑/网络）没有上游官方手册：
  这类入口按 `[本地]` 为主编写，另给底层组件的 `[官方]` 依据，**禁止**把 MOA 流程说成上游官方功能。
- 未核实的内容照实标注，**禁止**把「本次没查到」写成「官方没有说明」，也禁止编造来源。

## 目录与索引契约

- 每个公开工具一个目录：`official-tools/<工具精确名>/`，内含 `SKILL.md` 与 `evidence.md`。
- `SKILL.md` 的 frontmatter 必须是映射，含：
  `name`（唯一，与本目录名一致）、`kind: tool_documentation`、
  `description`（一句话）、`tools`（**当前公开工具的精确名称**，见
  [工具目录](../../src/tool_catalog.json) 的 `mcp_tools`）。
- `evidence.md` 是人工查证附录（来源题录、定位、未核实项）；**B 不会读它**，
  `load_skill_for_tool` 只读 `SKILL.md`。因此凡 B 必须知道的要点都要写进 `SKILL.md` 正文。
- 本目录**不得**放进 `skills/software-params/`：`tests/test_b_decision_evidence.py::test_paper_cards_are_never_tool_manuals`
  扫描该目录并要求 `tool_manuals` 为空。
- 手册不得改动工具描述或 schema：`tests/test_b_mcp_exposure.py` 固定了 29 个工具名与 19 个 schema 哈希。

## 写作要求

- 精简：以 B 决策所需为限；共享事实只写要点一句并指向主责手册，不整段复制。
- 不写强制科学阈值；阈值与参数选择留给 B 依据数据判断。
- 写清「本地默认 vs 上游默认」「是否真的开放该参数」「哪些分支不可达」「缺运行时/资源时的行为」。

## 维护

建设与复核记录见项目台账 `skills/审查记录.md`；每份手册的完整调查见对应运行目录的
`reports/` 与 `复核记录.md`（运行目录按 `src.run_directories.create_run_directory` 分配）。
