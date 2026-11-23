---
name: jinhua-white-tea-storage-2025
description: 金花白茶：非靶向/靶向/菌群/感官分开配置；用户提供正确主文与已得SI已实质核查，保留未报告/冲突参数，仅显式专家使用。
metadata:
  source_type: application_paper
  method_relation: related_method
  source_check: source_checked
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: 10.1016/j.foodchem.2025.146811
  review_scope: 用户正确全文Methods与已取得SI逐项对照，限本卡声明；未报告/冲突保留
  source_locator: 主文2.2/2.5–2.8/PDF3–5、3.3/3.7及SI mmc1/2 TableS1–S9
---

# 金花白茶：非靶向/靶向/菌群/感官分开配置

## 当前来源与准入

正确DOI `10.1016/j.foodchem.2025.146811`。用户主文 `/data3/luxiang/Documents/Papers/Jinhua_white_tea.pdf`，SHA256 `5d9ca1443fdec31c2d8e311784f4c4bda336ad41abee72a810b8741b334e370f`；题名、作者、卷期与正确DOI一致。沿用已核官方PII SI，详见 `temporary_script/paper_method_knowledge/round3/application_review.json`。仅明确expert参考；不进入generic_only，benchmark_blind排除。

前置：当前feature/注释表与各独立模态原始记录、metadata及QC/blank/重复角色；不索取或使用原始LC-MS数据完成本阶段整理。

## 方法与决策

1. WT原料与WFB1/3/5为作者储存设计，不按作者趋势设新任务组别。主文2.2/PDF3给季节温湿度和有氧储存，与SI S2发花/S3干燥条件分开；不把发花45d25–35°C当储存。四独立样本、各模态实际表列与重复定义均需核对。
2. 非靶向2.5/PDF4：100mg含四IS提取（SI S1B），−10°C50Hz6min研磨、5°C40kHz30min超声、−20°C30min、13000g15min4°C；VanquishHorizon/QExactive、BEHC18 100×2.1mm1.7μm、3μL/0.4mLmin/40°C/16min；A2%ACN水+0.1%FA、B ACN+0.1%FA，梯度S4A。混合QC每5–15分析样本插入，作者4重复。这些是literature_example采集设置，不是MZmine噪声/峰宽参数。主文未给完整DDA/极性/质谱容差，不补旧卡推测。
3. 非靶向数据为ProgenesisQI RT/mz/intensity矩阵→ropls1.6.2 PCA/PLSDA与7fold CV→PLSDA+Student t筛选（2.5.2）。Progenesis版本、峰处理参数、变换/缩放、fold划分/seed、具体联合筛选阈值及多重检验策略未完整报告。7fold为作者事实，不等于7fold已经科学验证；新任务需要独立验证设计。3.3的|Pearson r|>.70+VIP>1是关联储存的特定结果筛选，不推广为所有差异检验。
4. 靶向2.6/PDF4：10mg、ExionLCAD/QTRAP6500+、Poroshell120EC-C18 3×100mm1.9μm、1μL0.5mLmin40°C13min；A水0.1%FA、B甲醇0.1%FA及S4B梯度。负离子MRM，但同段喷雾写±4500V，需按仪器方法确认负极性值，不能把±当双极采集。QC每5–10分析样本，与非靶5–15分开。MRM离子对/CE未公开在已得SI，不能凭QTRAP型号补值。
5. 定量SciexOS按标曲：2.6.2一处写浓度–峰面积，后述analyte/IS峰面积比回归，两处响应定义不完全一致。S6曲线Range/LOD/LOQ均ng/mL，原文未给由提取液到茶质量浓度的完整换算；不能将S8值直接叫ng/g或套作者曲线校准本次样品。S6多目标LOD=LOQ等表值保留、未独立认证。主文2.6.1明确靶向4重复，但S8只有每组3列：真实冲突，不机械说作者3重复或补第4列。S5非靶每组4列，两模态不得无ID一对一整合。
6. 微生物2.7/PDF4–5：16S/ITS PCR+NEXTFLEX建库；blank extraction/no-template controls、排除所有negative controls出现的OTU并decontam确在正文，撤销旧审核“无依据扩充”的判断。fastp/FLASH、UPARSE7.1 97%、Silva138/RDP、mothur Chao1/Shannon/Wilcoxon、PCoA/PERMANOVA为作者方法；未给所有软件版本/RAREFY深度/去污染参数。Silva是16S库，文中真菌ITS完整库未明确，不能声称Silva适配全部ITS。序列不能由LC表生成，湿实验/测序不属于现有代谢组MCP自动能力。
7. 网络2.7.2为|Spearman r|>.7、p<.05；3.7先按VIP>1选微生物/代谢物再关联，选择后推断与多重检验控制有限，不能称因果转化证明。统计2.8/PDF5为Prism8.0.2、SPSS24 t/ANOVA、Cytoscape3.10.2、SIMCA14.1 PLSDA、Chiplot、RStudio4.2.2/pheatmap；2.5.2 ropls与2.8 SIMCA各自声明均保留，不假定两后端相同模型。

## 本地能力与剩余缺口

现有MZmine/XCMS可作为Progenesis alternative，统计simca入口用ropls或回退不是商业SIMCA14.1；需按本次合同核实多组PLSDA、7fold、变换/缩放及数据范围，不能自动把作者参数写入不支持字段。feature/mgf/metadata/单位合同不证明MRM/微生物/感官能力；分模态报告。`method_requirements`保留来源/适用性/替代，`parameter_evidence`使用本次值和真实source_kind；not_reported无value、不补tool_default。

主文与有效SI可达范围已实质审核。仍缺Progenesis处理/版本、全采集/MS模式、MRM transitions/CE、曲线响应/质量单位转换、靶向4vs3重复解释、模型CV/seed/预处理与置换完整设置、ITS库/污染与rarefaction具体参数；保留差异，不以118差异物/储存趋势/菌群关联替新任务定义目标。

## 验证边界

来源核查`source_checked`仅限本卡真实声明，不是完整论文复现能力批准。contract/reference_execution/transfer_evaluation均unverified。本轮未运行main.py、LC-MS、参考数值或独立迁移实验。待主Agent版本化、hash审核及显式启用才消费新方法包；旧包保持。
