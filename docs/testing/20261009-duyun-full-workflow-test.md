# 都匀毛尖全流程测试（2026-10-09）

结论：完整入口已实际运行，但在 A 规划契约校验处失败；B 执行和 C 报告未启动。不能声称 RAW→A→B→C 成功或得出等级间代谢差异。

## 输入与执行

- 数据：`/data3/luxiang/MOA_complete/inputspace/raw`，31 个 RAW 文件。
- metadata：用户提供目录 `inputspace/metadata`，程序解析为 `DY_project_metadata.csv`；五组生物样本各 3 个、5 个 QC、11 个 blank。
- 描述：都匀毛尖五个等级茶样的非靶向 LC-MS/MS 数据，包含样本、混合 QC 和空白；文件对应关系与分组以 metadata 为准。
- 目标：不同等级都匀毛尖的非挥发性代谢物组成是否存在差异？哪些等级的代谢特征更相似，哪些关键差异代谢物及其化学类别能够区分不同等级？
- 参考文献输入为空；日志确认 `generic_only`，历史记忆隔离 `True`。
- 固定 profile：`moa-main`，通过 DeepSeek 调用一次 `run_test`，持续监控至 finished；未重跑。
- 命令：`/home/luxiang/anaconda/bin/conda run --no-capture-output -n MOA_test python -u main.py`。
- cwd：`/data3/luxiang/MOA_complete`；解释器环境：`MOA_test`（`/home/luxiang/anaconda/envs/MOA_test/bin/python`）。
- 北京时间：2026-10-09 10:20:30.738 至 10:28:13.110，约 7 分 42 秒；预算 2 小时，未触发超时。
- 退出码：**2**，signal=null；stdout/stderr 未截断。

## 实际失败与边界

日志最终失败列表：

1. Step 1：`Backend contradicts executable catalog backend`。
2. Step 2：`Structured reason conclusion contradicts selected tool` 及 backend 矛盾。
3. Step 3–5：`tool_decision is stale; A must refresh it`。

程序报告已尝试 3 次修订契约，仍未通过；候选计划只输出为诊断，未执行。较早修订反馈还包括理由/证据不足及 SIMCA 本地替代声明缺失。末轮候选包含未观测正离子模式的推测以及未运行前的预写差异结论，不能视为数据事实或研究结果。

数据探测正确将 MS1/MS2、profile/centroid、离子模式、批次及进样顺序标为 unavailable。模型请求返回 HTTP 200，没有网络失败证据。本次是规划/模型输出与契约不一致，尚未逐项证明具体代码根因。

固定 profile 没有显式设置新 curated index 与 source review manifest；启动日志显示加载旧 `rag-v2.2.0`，没有显示已核验的新技能加载。generic_only 的拒绝边界仍生效；本次不能作为新知识索引实际加载的证据。未修改 .env 或插件固定配置来绕过此限制。

主 Agent 检查 outputspace、workspace、runtime、data/memory 的直接子项，本次开始后无新增/修改条目；A 在运行目录分配前退出，没有本次业务产物需要移入 trash。执行日志保留。本轮未改程序代码、未放宽约束、未 commit/push。

## 证据

- run ID：`0babd7bb-099c-4e40-ba6c-cf4fbe8ed76f`。
- [stdout（最终错误见第 41–48 行）](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-09/20261009_102025_UTC8_deepseek_a6d21689-9a66-4428-8c62-50959a9e5865/runs/0babd7bb-099c-4e40-ba6c-cf4fbe8ed76f/test-artifacts/stdout.log)
- [stderr](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-09/20261009_102025_UTC8_deepseek_a6d21689-9a66-4428-8c62-50959a9e5865/runs/0babd7bb-099c-4e40-ba6c-cf4fbe8ed76f/test-artifacts/stderr.log)
- [DeepSeek 执行对话](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/viewer/workers/2026-10-09/20261009_102025_UTC8_deepseek_a6d21689-9a66-4428-8c62-50959a9e5865/conversation.agentview)

主 Agent 独立核对日志后验收执行汇报为 pass；被测流程结果仍为 failed。未将应用失败计作代理质量拒收。外部 worker 已关闭，证据保留。
