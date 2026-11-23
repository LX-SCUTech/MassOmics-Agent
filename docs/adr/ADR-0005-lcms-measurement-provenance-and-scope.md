# ADR-0005 LC-MS measurement provenance and feature scope

## Status

Accepted，2026-10-12，版本1.1。用户已授权实施。测量来源与范围契约已实现并通过定向回归；最终入口验收进行中。

## Context

原生MZmine包含DETECTED/ESTIMATED/UNKNOWN状态，但通用矩阵消费者只用finite/notna判断观测。完整MS1和重叠MS2子集被摘要相加，注释覆盖率又用候选行自除。问题涉及B提取、预处理、manifest、A诊断和C报告，不能只改报告用词。

## Decision Point

- 问题：测量状态与特征范围由各消费者自行解析，还是作为B拥有的共享产物契约传递？
- 必须比较的选项：保留原生宽表并在每层解析；把全部状态塞入强度表；保持数值矩阵并绑定状态与范围伴随产物。
- 范围：[科学可靠性PRD](/data3/luxiang/MOA_complete/docs/prd/scientific-lcms-reliability-prd.md) FR-01、FR-02、FR-09、FR-11。

## Decision

建议保持现有数值矩阵API，由B生成有版本的测量状态伴随表和明确feature-view记录。manifest绑定数值表、状态表、feature namespace、样本集合、ID选集和处理来源。原始提取状态保持，kNN插补另记事件；校正/缩放不伪装成重新检峰。A与C消费同一契约，不各自重新猜测。

该契约约束事实表达与连接正确性，不替A决定保留哪些特征、使用何种QC策略或是否建监督模型。A可以基于来源与任务目的选择不同分析范围；未知状态可限制相应结论，但不能仅因缺状态就封锁其他有证据的分析。

| 选项 | 当前收益 | 维护与兼容成本 | 判断 |
|---|---|---|---|
| 每个消费者从原生CSV重解析 | 初期改动少 | MZmine/XCMS规则重复，处理后失去原表时无解，仍会出现状态漂移 | 不足以解决共同根因 |
| 强度表加入每单元状态列 | 单文件自包含 | 大量现有统计/绘图消费者易误识别状态为样本；重复阶段放大列数 | 可行但破坏面更大 |
| 数值表＋绑定的状态/范围伴随产物 | 可保留公共数值接口，独立验证身份与来源 | 需更新manifest、canonical handoff与有限消费者；旧表来源未知需降级 | 推荐 |

## Consequences

新运行manifest需支持feature-view信息与新契约版本；旧manifest/数值CSV继续只读。缺伴随状态时可做数值分析，但“原始检测QC精度”必须标未知或不可用。强度与状态的feature/sample集合不一致时显式失败，不能按行号或文件名补配。

状态表增加磁盘和连接成本；采用宽CSV状态矩阵和稀疏插补事件，不增加数据库或新存储依赖。相关信息只在本轮涉及的LC-MS生产者与消费者中实现。

## Architecture Impact

沿用[ADR-0003](/data3/luxiang/MOA_complete/docs/adr/ADR-0003-artifact-and-report-ownership.md)：B拥有事实与manifest，C拥有图表报告。增加一个测量契约辅助模块，复用`src/table_contracts.py`、`src/artifact_manifest.py`和`src/tools/_artifact_resolve.py`；不另建产物注册平台。

实施细节、默认和兼容边界见[设计D1–D2](/data3/luxiang/MOA_complete/docs/design/20261012-scientific-lcms-reliability-design.md)。只有出现必须自包含交换单文件或明显存储瓶颈时，才重新比较内嵌/二进制格式。

## 实施中新确认的质量分组身份问题（2026-10-12）

同一当前XCMS对象的原始peakidx核查显示，200–996ppm范围的不同m/z峰被合成一个feature，mzmed偏移掩盖了已检测信号。只改变质量分组维度的真实控制恢复了各自前体，组内质量跨度显著收窄。这是同一测量身份契约问题，需要修复三条XCMS路径的所有PeakDensityParam调用。

新增`group_bin_size`与`group_ppm`，它们不改变现有用于Obiwarp的`bin_size`。未指定时分组ppm沿用本次检测ppm，正的Da底限由当前实际最低detected m/z和该ppm计算；这明确了质量精度在检测与分组间的衔接，不声称ppm为严格组内跨度上限，官方算法同时使用Da底限与ppm。显式0.25Da/0ppm仍可选择旧行为，低精度/不同方法可由智能体有依据地调整。实际effective参数和每组detected成员的质量跨度落盘，不根据论文目标数量、候选名称或模型分离选择它们。
