---
name: lcms-spectral-evidence
description: LC-MS/MS 谱库匹配与分子网络的身份、参数和候选证据组织
metadata:
  source_type: tool_reference
  method_relation: direct_method
  keywords:
    - 谱库
    - 分子网络
    - FBMN
    - MGF
---

# LC-MS/MS 谱图与候选证据

## 适用与边界

需要同一有效上游的 feature table、MS2 spectra 和链接。没有 MS2 时不伪造谱库/网络步骤；原始采集与库模式必须核查。

## 决策流程

1. 校验 feature ID 与 MGF SCANS、precursor、RT 和样本定量的连接。
2. 根据实际精度和碎片条件选择前体/碎片容差、匹配峰与相似度要求；同一数值不同单位或算法不可互换。
3. 库匹配与构网分别配置；记录实际库来源/版本、local FBMN 与远程服务的对应差异。
4. 保留歧义候选和unknown。谱库匹配不是标准品确证；网络相似边不是反应或因果边。
5. 丰度及方向来自当前样本矩阵。分别报告feature数、candidate rows和unique compound数。

## 证据与验证

引用 `MOA:spectral_workflow`、`RESOURCE:library_matching`、`RESOURCE:annotation_evidence`、`MOA:network_figure`。
检查当前库命中、节点/边与参数回执；有用输出不等于新实验结论已确证。
