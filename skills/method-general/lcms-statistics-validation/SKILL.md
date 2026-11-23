---
name: lcms-statistics-validation
description: LC-MS 矩阵的探索与监督统计、参数依据和验证范围选择
metadata:
  source_type: tool_reference
  method_relation: direct_method
  keywords:
    - 统计
    - PLS-DA
    - PCA
    - 交叉验证
---

# LC-MS 统计与验证决策

## 适用与边界

输入为当前运行的有效 feature×sample 矩阵和原始分组。探索、差异发现和预测是不同目标。缺少重复或样本容量不足时，承认对应检验或验证不可用。

## 决策流程

1. 根据问题选择探索或监督模型；QC/blank 不能成为监督响应组。
2. 明确 transform、scale、model_type、component_selection、validation_scope、seed 等本次参数；数值来自数据/通用证据/明确默认，分别记录。
3. 预测验证选择适用训练/测试协议。依赖分布的预处理在训练集合拟合；记录 fit/donor IDs、真实折划分和容量约束。
4. 成分选择使用声明的验证依据，不按图形分离或VIP数量择优。置换检验的声明范围须与实际重选/拟合过程一致。
5. 全量统计、VIP-only、联合筛选集合分开保存；合法零命中不是执行失败，也不触发放宽阈值。

## 证据与验证

引用 `MOA:statistics_workflow`、`RESOURCE:ropls_validation`、`RESOURCE:preprocessing_validation`、`MOA:differential_background`。
现有 MCP 的 SIMCA 入口是 R/ropls 适配器，不是商业 SIMCA；缺后端不可用近似结果冒充同等参考执行。
