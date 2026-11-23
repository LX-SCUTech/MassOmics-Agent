---
name: lcms-input-workflow
description: LC-MS 原始数据或特征矩阵到统计与注释的输入驱动流程选择
metadata:
  source_type: tool_reference
  method_relation: direct_method
  keywords:
    - LC-MS
    - 非靶向
    - 特征矩阵
    - mzML
---

# LC-MS 输入与流程选择

## 适用与边界

适用于现有 MOA LC-MS 工具合同。输入阶段和真实 metadata 决定可执行路径；这不是某个平台算法优越性的证明。

原始文件需要可用转换器；已有 mzML 从谱图诊断开始；已有特征矩阵直接核查身份、角色和测量来源。单独谱库不能支撑样本统计。控制角色缺失记 unavailable。

## 决策流程

1. 核查格式、profile/centroid、MS1/MS2、离子模式、样本/QC/blank、批次及进样顺序。
2. 需要矩阵时选择能产生完整矩阵的检测/对齐路径，不把逐文件峰列表当全样本矩阵。
3. 根据噪声、峰宽、QC、空白和对齐诊断提出参数。比较候选遵循 autonomous-lcms 的预算与停止规则。
4. 保留完整 MS1 统计范围和显式配对的 MS2 注释范围；缺少 MS2 不自动排除统计特征。
5. 缺失处理、校正、统计和注释按当前问题选择，不自动执行所有阶段。

## 证据与验证

引用 `MOA:lcms_workflow`、`RESOURCE:xcms`、`RESOURCE:mzmine_processing`、`MOA:blank_processing`。
核对当前 catalog 输入输出、feature/sample ID、原生状态、实际有效参数和产物；参考执行与独立迁移另行登记。
