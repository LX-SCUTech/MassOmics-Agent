# MZmine 3 多模态质谱处理的证据记录

Schmid R, Heuckeroth S, Korf A, et al.，*Integrative analysis of multimodal mass spectrometry data in MZmine 3*，Nat Biotechnol. 2023。DOI 10.1038/s41587-023-01690-2，PMID / PMC 为 36859716 / PMC10496610。

（2026-12-18 更正：原文此处的 PMID 36747090 有误，该 PMID 对应 Nat Rev Rheumatol 的另一篇论文。已用 NCBI E-API `esummary` 复核：36859716 = 本文，DOI 与 PMC10496610 一致。DOI 与 PMC 号未变。）

以下论文信息沿用历史摘录，原文与附件本轮未重新核实。案例数值仅描述原研究，未做复现或迁移验证。

## 补充说明 Notes 1–3

平台旧摘录提及 180 多个模块。LC-IMS 示例先以 ADAP 构建提取离子色谱并沿保留时间分峰，再展开淌度、解析提取离子淌度图。Join 可分别考虑 m/z、保留时间、淌度和可选谱图比较。

250 个 DOM 样本的对齐时间从 43.4 降到 4.7 分钟（MZmine 2.53 与 3.2.0，约缩短 89%），仅对应对齐。8273 个 LC-MS² 样本约 47 分钟属于另一项测试。性能依赖数据与环境。

## Supplementary Code S1

旧记录列出 12 份 XML。01、02 分别处理 100、500 ms LC-IMS 数据，保留时间均用 ADAP CWT，淌度分峰分别用 Local minimum 和 ADAP CWT。03–06 涉及空白、液相对齐、MALDI 成像和跨模态整合。其余涉及性能测试。XML 根节点未锁定具体版本。仅按 selected_item 所选分支解释，排除 selected=false。DOM 未选中的 Exact mass 噪声 4.0 不计入实际配置。

| 专用批次 | 有效检测/构图设置 | RT resolver/Join/gapfill设置 |
|---|---|---|
| DOM speedtest | Advanced import Centroid：MS1 noise100000、MS2 noise5000；ADAP min scans5、group intensity200000、min highest500000、scan tolerance0.001Da/10ppm | Local minimum RT search0.05（RT分钟语义）；Join0.001Da/5ppm、RT0.25min；gapfill intensity tolerance0.2、0.001Da/5ppm、RT0.1min、minimum points1 |
| human speedtest | Advanced import Centroid：MS1 noise100000；MS2 detector selected=false（存noise0不生效）；ADAP9扫描、group intensity200000、min highest500000、0.002Da/10ppm | Local minimum search0.02；Join0.002Da/5ppm、RT0.05min；gapfill0.2、0.002Da/10ppm、RT0.01min、minimum points6 |
| plants speedtest | Centroid MS1 noise300000、MS2 noise5000；ADAP7扫描、group intensity300000、min highest600000、0.002Da/10ppm；选Savitzky-Golay RT7扫描平滑 | Local minimum search0.03；Join0.0015Da/5ppm、RT0.05min；**没有gapfill batchstep**，与SI Note3多样植物分子网络发现目的相符，不等于普遍建议不补峰 |

三个液相批次的 RT 峰持续时间范围为 0–1 分钟，色谱阈值依次为 0.85、0.85、0.9。同位素、谱图比较及淌度容差未启用，存储的余弦 0.7 和淌度 0.01 不生效。
