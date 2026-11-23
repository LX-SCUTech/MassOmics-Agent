---
name: autonomous-lcms
description: LC-MS 工具候选比较、质量诊断与有限试处理决策流程
metadata:
  source_type: method_general
  keywords:
    - LC-MS
    - 工具选择
    - QC
    - PCA
---

# Autonomous LC-MS tool decisions

先确认当前输入阶段、采集信息、metadata 角色、重复、批次和进样顺序。未观测事实记 unavailable。
程序只按输入输出契约、已注册能力、依赖与运行条件排除不可行工具。
A 根据当前数据事实、研究问题、核验过的方法证据及资源限制比较剩余候选，记录最终选择与拒绝理由。
任何软件名称、文献工具链、目录顺序或未经校准的分数都不能决定普通任务默认路线。

通用能力证据正文统一位于当前知识配置选择的资源包；新修复包为 `data/paper_method_knowledge_20261014_v3/sources/`，使用其核验 manifest，
不要在本 Skill 重复复制参数或应用流程。XCMS、MSConvert、FBMN、谱库匹配、KNN、PCA 与 ropls
条目的适用范围和来源分别由该 manifest 绑定。MZmine 的本地适配器事实与外部方法证据分别标记；来源核查不等于流程已通过参考执行。

多个候选可行且证据不足时保持 unresolved，或声明具体未解问题并提出有限 LC-MS 转换/特征提取试处理。
默认两个候选、每个一次、默认总预算 1800 秒；任务可预先声明不同候选上限与预算，运行中不自动增加。
使用真实 metadata 代表性 QC、blank 和各生物组；保留抽样与批次/进样顺序覆盖审计。
比较峰形、QC 重复性、blank 污染、缺失率、RT 对齐和 MS2 配对，缺测指标保持 unavailable。
不以特征数、组间分离、VIP 数量或论文结果接近度作为唯一目标。
候选输出仅作诊断，正式分析重新处理全量输入；预算、取消和失败均不得伪装成功。

每个最终工具写 `method_trace.tool_decisions`，与步骤 tools、参数、MCP 名称和实际 backend 一致。
确定性替换后旧理由 stale，A 必须重新审阅。商业软件本地替代需明确身份、方法对应、参数、验证和差异。
