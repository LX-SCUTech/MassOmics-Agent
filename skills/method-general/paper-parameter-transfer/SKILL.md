---
name: paper-parameter-transfer
description: 论文方法参数到已有 MCP 的适用性核查、配置与实际生效验证
metadata:
  source_type: tool_reference
  method_relation: direct_method
  keywords:
    - 参数
    - 方法迁移
    - 未报告
    - parameter
---

# 方法参数的迁移与配置

## 适用与边界

用于参数依据与当前 MCP 合同核查。原始证据、来源已核查、工具支持和参考执行是不同状态，不能由检索得分推断。

## 决策流程

1. 核查工具真正实现的算法、版本、参数名、单位和输入输出；相近论文只能提供比较依据。
2. 将数值标为 literature_example、protocol_start、tool_default 或 inferred；缺失事实标 not_reported 并保留未知。
3. A 根据当前实验条件确定 `steps[].tool_parameters`，写 ParameterEvidence 的 source_kind/source/rationale。
4. 忠实方法比较时保存已有条件；新任务调整时记录为何适用、修改理由与预期检查。用户明确参数仍优先，但不伪造来源。
5. related_method/alternative_method 不自动填入其他工具；不支持字段保存gap而非静默换算法。
6. B 核对有效命令/XML/运行参数与计划，C报告实际后端、方法偏差和验证限制。

## 证据与验证

引用 `MOA:parameter_workflow`。有效参数由执行产物证明，独立效果由质量/验证证据证明；参数表完整不能代替真实复现。
