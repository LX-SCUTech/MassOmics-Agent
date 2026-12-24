# 黄酒陈化与酒龄预测 · 论文证据

Age-dependent characterization of volatile organic compounds and age discrimination in Chinese rice wine using an untargeted GC/MS-based metabolomic approach

Na Wang 等，Food Chemistry 325（2020），126900。[DOI 10.1016/j.foodchem.2020.126900](https://doi.org/10.1016/j.foodchem.2020.126900) · [出版社附件 mmc1](https://ars.els-cdn.com/content/image/1-s2.0-S0308814620307627-mmc1.xlsx)

## 已核对的摘要与附件

[摘要](https://pubmed.ncbi.nlm.nih.gov/32387958/)报告采用 XCMS-Online 和 PLSR，得到 104 个特征组，初步鉴定 94 个 VOC（含未知物）。不能将其写成全部经标准品确认。[mmc2 图注](https://ars.els-cdn.com/content/image/1-s2.0-S0308814620307627-mmc2.docx) S1–S4 涉及提取离子色谱信号随酒龄的变化。

mmc1 的 F–L 与 M–S 列分别记录 0、1、2、3、5、10、15 年的均值和标准差。rtmed 未标单位。按 E 列 pvalue 直接计数如下。

| 工作表 | 数据行 | 总数 | p≤0.05 | p≤0.04 |
|---|---|---:|---:|---:|
| SPME-GC-MS | 3–515 | 513 | 392 | 382 |
| SPE-GC-MS | 3–775 | 773 | 637 | 631 |

旧技能所列 392 和 637 与 0.05 对应，排除原先所写的 0.04。复算不能确定原文使用哪种检验、是否校正或边界是否含等号。

## 旧技能记录，待主文核实

- 样本为绍兴黄酒 34 份，各年份 3–6 批，酒精度 14–20%（v/v），总糖 15–40 g/L。HS-SPME 使用 20 mL 瓶，酒 2 mL、水 8 mL、NaCl 3 g、2-辛醇 10 µL（68.344 ppm）。
- SPE 使用酒和饱和盐水各 20 mL、内标 50 µL。LiChrolut EN 200 mg/3 mL，以二氯甲烷、甲醇和水各 6 mL 活化，水洗 10 mL、干燥，二氯甲烷 5 mL 洗脱，无水硫酸钠脱水，氮吹至 0.2 mL，−20°C 保存。
- Agilent 6890 GC 与 5973/5975 MSD，DB-FFAP，50°C 保持 2 min，以 5°C/min 升至 230°C 保持 15 min，EI 70 eV，SIM 模式待核。ChemStation E.02.02.1431 导出 netCDF。
- XCMS-Online 2.2.5 的旧记录为 matchedFilter（step 0.1、fwhm 30、steps 2、mzDiff 0.5、snthresh 10、max 1000）、obiwarp（profStep 1）、分组 mzwid 0.25、bw 10、原记 minrac 0.5（字段存疑）、Kruskal–Wallis。不能直接映射为 centWave 设置。
- UNSCRAMBLER 9.7 全交叉验证、R²/RMSEP/Q²、VIP 95% 置信区间、优化后特征 157/164、Q² 0.979/0.984、合并 1–2 年为一组、0–3 与 5–15 年分段、四个香草相关标记均待核。旧定位为图 1 校正、图 2–3 建模、表 1–3 鉴定，涉及 METLIN、NIST 05/98 与既往研究。

本次未取得主文完整方法。以上记录供来源复核，论文数值不作为新任务的参数或验收目标。
