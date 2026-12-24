# 武夷岩茶加工中的挥发物变化 · 论文证据

Elucidating the metabolic dynamics and aroma formation mechanisms of sun-exposed versus rain-soaked fresh tea leaves during Wuyi rock tea processing via GC–MS and LC-MS-based untargeted metabolomics

Jianfeng Huang 等，Food Chemistry 523（2026），150150。[DOI 10.1016/j.foodchem.2026.150150](https://doi.org/10.1016/j.foodchem.2026.150150) · [出版社附件 mmc1](https://ars.els-cdn.com/content/image/1-s2.0-S0308814626023095-mmc1.docx)

## 摘要和补充材料

- [摘要](https://pubmed.ncbi.nlm.nih.gov/42361561/)报告雨淋组成茶香气评分低 5 分，加工中己醛与苯乙烯积累。53 个 Level 2 差异代谢物属于非挥发性结果，另见 [配套 LC-MS 技能](../../lcms-untargeted/wuyi-rock-tea-lcms-2026/SKILL.md)。
- S1 两组均有鲜叶、萎凋结束、第三次摇青、作青结束、杀青结束、揉捻结束、干燥结束。另列茶汤 qct/yct 和茶渣 qyd/yyd。
- S2 仅列六个阶段的差异统计，未列杀青 qsq–ysq。干茶 qhg–yhg 合计 795 项（up 29、down 766）。S3 的 Cpd_diff_down 列含乙基吡嗪、(E,E)-2,4-庚二烯醛、m-cresyl acetate、tropinone。确定对比方向后才能说明哪组更高。
- RI 表记录 C9–C23 正构烷烃与保留时间（min）。OPLS 附表为 N=6、R²X=0.554、R²Y=1、Q²=0.947。单凭这些指标或置换次数不能排除过拟合。

## 表 S4 复算与疑点

29 个化合物中，26 个在 14 列中至少一次 ROAV≥1。其余三项各自的最大值为丁酸乙酯 0.126749584、2-甲基丁酸乙酯 0.10045425、(Z)-3-己烯醛 0.804555518。干茶 qhg、yhg 两列分别有 21、20 项达到 1。

旧技能给出 ROAVᵢ = (Cᵢ/C参照) × (T参照/Tᵢ) × 100，C 表示相对含量，T 表示气味阈值。若每列取 C/T 最大者为参照，则不应超过 100。但乙醇 qrn 为 316.13、1-己醇 qfj 为 271.31、芳樟醇 qrn 为 203.39。参照物、阈值介质、BFU 来源及 0.1–1 协同作用说法待核。表中含 2-辛醇，需核实是否与外加内标重合。

## 旧技能记录，待主文核实

- 水仙同批鲜叶、人工降雨 3 h、雨组与晴组萎凋 2.5/1.5 h、每阶段 3 次取样各 200 g、液氮速冻及 −80°C 保存。重复类型未确认。
- 样品 500 mg，20 mL 瓶，2-辛醇 10 µL（10 mg/mL），60°C 预热 15 min、孵育 30 min，250°C 解吸 4 min。Agilent 7890B/5977B，DB-Wax 30 m × 0.25 mm × 0.25 µm，He 1 mL/min，不分流。40°C 保持 4 min，以 5°C/min 升至 245°C 保持 5 min。进样口、传输线、离子源、四极杆依次为 250、250、230、150°C，EI 70 eV，m/z 20–400，延迟 2.37 min。
- ChromaTOF v4.3x 去卷积、积分和对齐，NIST 匹配度 200–1000 与 RI 容差待核。IQR、缺失填补、面积归一化、SIMCA 14.0 单位方差缩放、t 检验与 BH 校正、OPLS-DA 置换 200 次、VIP>1 且 Q<0.05、241 个共有物及图 3–5 的对应关系均待核。

本次未取得主文完整方法。以上记录供来源复核，论文数值不作为新任务的参数或验收目标。
