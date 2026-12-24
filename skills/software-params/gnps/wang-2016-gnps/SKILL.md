---
name: wang-2016-gnps
kind: workflow_reference
description: GNPS 谱库检索与经典分子网络。
tools:
  - identification_gnps
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1038/nbt.3597"
---

# GNPS 谱库检索与经典分子网络

用参考谱寻找候选注释，或用谱间相似性探索分子家族时，可考虑 `identification_gnps`。前者需要可比较的参考谱库，后者需要能追溯来源的 MS/MS 谱。网络相邻仅提示碎片特征相似，不能据此把已知结构直接赋给邻居。

经典网络以谱图为节点。若希望把保留时间和样本丰度关联到特征节点，可参考 [FBMN](../../../lcms-untargeted/gnps-fbmn-2020/SKILL.md)，并在上游保留可对应的特征表和二级谱。B 根据任务和输入决定内部路线及匹配设置。

Wang 等，2016，DOI 10.1038/nbt.3597。[研究设置与证据](evidence.md)
