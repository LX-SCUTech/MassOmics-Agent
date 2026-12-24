# 白茶产地、等级与香气贡献 · 论文证据

Integration of targeted metabolomics and volatilomics with electronic sensory technologies to reveal key components of Chinese white tea from five major production regions

Yuhang Zhang 等，Food Chemistry 525（2026），150686。[DOI 10.1016/j.foodchem.2026.150686](https://doi.org/10.1016/j.foodchem.2026.150686) · [出版社附件 mmc1](https://ars.els-cdn.com/content/image/1-s2.0-S0308814626028463-mmc1.docx)

## 已核对的附件

- 补充方法 §2.1 记录电子鼻 FOX 4000 的 P40/1、T70/2、PA/2、P30/1、LY2/G、LY2/gCT。干茶粉 1.00 g，65°C 孵育 20 min，进样 2 mL，采集 90 s、间隔 1 s，测量间隔 210 s，环境 20±1°C，取传感器峰值。这些条件仅属电子鼻。
- 图 S1A/B 为 UpSet 图，分别汇总 YZ 和 MD 内五产区两两比较的差异挥发物集合。S1C 为 Venn 图，涉及两组中 FD、WY、ZH、FA 各自与 YN 的比较。
- 配套非挥发性资料见 [white-tea-five-regions-lcms-2026](../../lcms-targeted/white-tea-five-regions-lcms-2026/SKILL.md)。关联前需独立核实该资料。

## 单位复核

按旧技能的单位，内标体积 Vs（µL）、浓度 Cs（mg/L）、样品质量 M（g）和组分与内标峰面积比 Ii/Is 对应的内标等效含量为

    Xi (µg/g) = Vs × Cs × 10⁻³ × (Ii/Is) / M

在内标响应有效、按等响应估算的前提下，10 µL × 8.64 mg/L 对应 0.0864 µg。样品 1 g、面积比为 1 时为 0.0864 µg/g。旧式漏换算会放大 1000 倍。此为量纲核算，尚不能据此判定论文原式有误或已完成绝对定量。

## 旧技能记录，待主文核实

- 福鼎、武夷山、政和、福安、景谷。茶粉 1.00 g，加癸酸乙酯内标 10 µL（8.64 mg/L）及沸水 5 mL。PDMS/DVB 65 µm，80°C 顶空 45 min。解吸 5 min 分别写成 230°C 和 250°C，进样口 250°C 无法裁决。
- Agilent 7890B/5977A，HP-5MS 30 m × 0.25 mm × 0.25 µm，He >99.999%，1.0 mL/min，不分流，EI 70 eV 全扫，NIST 匹配。
- 旧记 rOAV 为相对含量除以水中气味阈值（van Gemert 2015），以 >1 判定。含量基准、茶样到水相的转换和阈值单位待核，不可直接将峰面积百分比或 µg/g 除以 µg/L。
- SIMCA 14.1 的 PCA、PLS-DA、VIP>1 与 FDR<0.05，Cytoscape 3.9.1 的 Pearson r>0.8，TBtools 和 Origin，主文图 1C、图 5 均待核。
- 旧列 64 种 VOC（酯 5、杂环 3、酮 9、萜烯 16、醛 14、醇 4、其他 13），总量排序 FD>WY>ZH>FA>YN。YZ 与 MD 分别列出共享差异物，均含苯乙醇、phytantriol，YZ 另列 citral、苯甲醛、甲基庚二烯酮，MD 另列 α-松油醇。苯乙醇、citral、苯甲醛在全部样品 rOAV>1 的说法待核。

本次未取得主文完整方法。以上记录供来源复核，论文数值不作为新任务的参数或验收目标。
