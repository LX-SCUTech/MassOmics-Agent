---
name: wang-2021-cfmid4
kind: workflow_reference
description: CFM-ID 4.0 的预测谱与候选结构排序。
tools:
  - identification_cfmid
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1021/acs.analchem.1c01465"
---

# CFM-ID 4.0 的预测谱与候选结构排序

有实验 ESI-MS/MS 谱和来源明确的候选结构时，可考虑 `identification_cfmid`。CFM-ID 能从结构预测碎片谱（C2MS），也能用实验谱比较候选结构（MS2C）。规划鉴定时保留谱图与差异特征的对应关系，并说明候选库覆盖范围。

若目标结构未进入候选集，排名无法找回它。首位候选仍需独立证据验证。B 结合离子形式、仪器和碰撞条件评估预测谱的可比性并选择配置。

Wang 等，2021，DOI 10.1021/acs.analchem.1c01465。[研究设置与证据](evidence.md)
