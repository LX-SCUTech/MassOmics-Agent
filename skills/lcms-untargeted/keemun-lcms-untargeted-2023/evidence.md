# 祁门夏红茶固态发酵研究证据

[DOI 10.1016/j.foodchem.2022.135172](https://doi.org/10.1016/j.foodchem.2022.135172)。Zhang 等，Food Chemistry，2023 年 5 月刊。PII S030881462203134X。研究比较祁门夏红茶与蛹虫草固态发酵茶。

出版社 mmc1.docx

- 第 1 节 Optimus 配置。空白强度比 3，MS2 过滤开启，QC 和重复过滤关闭，未做归一化。QC 最大 CV 0.15 只是关闭状态下的配置。旧摘录还记录负离子、噪声 500、质量误差 10 ppm、关闭对齐并启用再积分。时间类参数单位未核，不跨软件套用。
- 第 2 节 R 代码有多次 ropls 调用。首次 orthoI=NA，后一次 predI=1、orthoI=TRUE、permI=200、Pareto 缩放。VIP 又从单独拟合获取。逐特征 P 值来自 cor.test(r, feavn)，需确认 r 的类型、编码与取值。图中 VIP 1、P 0.05 参考线不能证明多重检验得到控制。
- 第 3 节旧摘录为按行 scale 后转置，列聚类开启、行聚类关闭。矩阵方向仍需输入文件核实。

完整主文、原始分组向量、软件依赖版本与运行结果未核实。

出版社附件　[mmc1.docx](https://ars.els-cdn.com/content/image/1-s2.0-S030881462203134X-mmc1.docx)
