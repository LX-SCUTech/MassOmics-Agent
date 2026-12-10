---
name: pluskal-2010-mzmine2
description: >
  从 Pluskal 2010 MZmine 2 论文提取的峰检测与对齐模块参数。当提到 MZmine、
  mzmine、MZmine 2、Join aligner、RANSAC、Local minima、chromatogram
  builder、shoulder peaks 时触发。参数只来自这一篇论文。
kind: tool_documentation
tools:
  - ms_preprocessing_mzmine
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: source_checked_maintext_additional_file
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1186/1471-2105-11-395"
---

# MZmine：MZmine 2 模块与对齐（2010）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前完整 MZmine 流程入口为 `ms_preprocessing_mzmine`：顶层 input_dir/output_dir，workflow/export_ms2/gap_filling 等生产者设置放在 parameters；部分算法与版本兼容能力仍须按真实生产者核查。


> 类型：`software_params`（单篇文献参数）
> 软件：`mzmine`
> 版本（文中）：MZmine 2


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | MZmine 2: Modular framework for processing, visualizing, and analyzing mass spectrometry-based molecular profile data |
| 作者 | Pluskal T, Castillo S, Villar-Briones A, Orešič M |
| 期刊/年 | BMC Bioinformatics. 2010;11:395 |
| DOI | 10.1186/1471-2105-11-395 |
| PMID / PMC | 20650010 / PMC2918584 |
| 本地 PDF | `pdf/mzmine/10.1186_1471-2105-11-395__pluskal-2010-mzmine2.pdf` |
| PDF 类型 | `publisher` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MZmine 2 |
| 本文实际做了什么 | 描述模块化峰检测、去卷积、Join/RANSAC 对齐、鉴定与可视化 |
| 适用数据 | LC-MS 分子轮廓；支持 mzML/mzXML/NetCDF/Thermo RAW |
| 不适用范围 | 正文几乎不给可复用的通用数值默认；Table 1 已核对；下列补充只记录12组合成数据评估值，非通用建议 |

## 流程总览（本文）

```text
导入
→ 可选滤波/平滑
→ 质量检测（多种 centroid 算法）
→ 可选 FTMS shoulder-peak 过滤
→ 连成 chromatogram（强度优先连接，用户 m/z 容差 + 最小时间跨度）
→ 色谱去卷积（多种算法）
→ 去同位素 / 鉴定
→ Join aligner 或 RANSAC aligner
→ gap filling、归一化
```

## 关键参数

正文以「用户给定 / 插件可选」为主，能落到数字的如下。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 质量检测算法 | mass detection | — | Local maxima；带 min/max peak m/z width 的扩展；Wavelet（Mexican hat）；Exact mass（FWHM）；Centroid（噪声水平以上全检出） | 按谱图类型选；算法名，无统一数值 | literature_example |
| noise level | Centroid 质量检测 | 强度 | 用户指定；无通用数 | 高于该强度的点视为 m/z 峰 | not_reported |
| chromatogram 最小时间跨度 | chromatogram builder | 时间 | 用户指定 | 每个 m/z（在容差内）至少覆盖该时间 | not_reported |
| chromatogram m/z 容差 | chromatogram builder | m/z | 用户指定 | 连接相邻扫描 | not_reported |
| Local maxima 扩展 min/max peak m/z width | 质量检测 | m/z | 相对 MZmine 1 新增的两项 | 减少噪声峰 | not_reported |
| Local minimum 限制 | 去卷积 | — | 最小绝对/相对强度；峰顶与边缘最小比 | 限制峰形 | not_reported |
| Join aligner 容差 | 对齐 | m/z 与 RT | 用户指定的 alignment window | 无非线性校正 | not_reported |
| RANSAC 对齐评估用的 RT 容差 | 对齐实验 | 秒 | **50 / 20 / 5** 三档（合成数据评估，不是推荐默认） | 比较 Join vs RANSAC | literature_example |
| 鉴定电离参数 | 鉴定 | — | 用户选正/负模式与加合物（H+、Na+、K+ 等） | 算中性质量；选项，无数值容差 | literature_example |
| 数据库质量容差 | 鉴定 | m/z | 用户指定 | PubChem 等检索窗 | not_reported |

## 模块与参数

### 1. 峰检测是多步插件

- 质量检测 → chromatogram → 去卷积，每步可换算法、可预览。
- FTMS shoulder peaks 用高斯等模型滤掉主峰旁瓣。

### 2. 对齐

- Join aligner：对非线性 RT 漂移差。
- RANSAC + LOESS：估计非线性 RT 校正后再对齐。

## 使用边界

- 不要把后来的 MZmine 3 MCP GridMass 默认噪声 1000 写进本卡。
- 合成数据上的 50/20/5 s 只是评估档位。

## 与本仓库 MCP 的对应（非本文数字）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| Join aligner | Python 备份（未注册 MCP）：`align_features_mzmine_joint_aligner` |
| 峰检测模块 | Python 备份（未注册 MCP）：`data_preprocessing_mzmine`（默认legacy为GridMass；official为ADAP/Local minimum组件，不等于2010各模块已验证等价） |
| 签名未在本文出现 | `min_height`, `mz_tolerance`, `min_peak_width`, `max_peak_width`, `smoothing_time`, `smoothing_mz`, `false_positive_ratio`, `ignore_times`, `ms1_noise_level`, `ms2_noise_level`, `align_mz_tol`, `align_rt_tol`, `align_mz_ppm_tol`, `weight_mz`, `weight_rt`, `require_same_charge`, `require_same_id`, `compare_isotope_pattern`, `compare_spectra_similarity` |

## 参考

- DOI: 10.1186/1471-2105-11-395
- 本地：`pdf/mzmine/10.1186_1471-2105-11-395__pluskal-2010-mzmine2.pdf`

## 本轮逐项核查

当前来源为 `temporary_script/paper_method_knowledge/continuation/mzmine2.html`（PMC2918584，题名/DOI/PMID匹配）；Results/模块说明与RANSAC aligner performance/Table 1逐项核对。Table 1的12合成数据示例：m/z tolerance0.05 m/z、RT tolerance after correction0:25、RT tolerance0:50、RANSAC iterations5000、min points20%、threshold4 seconds、non-linear model yes（均literature_example）。表中时间保留原min:sec显示并标为25/50秒；这与正文在性能比较中扫描的50/20/5秒不同，不混为单次参数。2010 local maxima扩展不是后来GridMass算法。RANSAC/LOESS与本地Join aligner不可互换；软件默认noise未知，不补1000。唯一Additional XLS审核更新见下节，性能比较非本轮科学实验。

## 唯一Additional file实质补核（2026-10-14 round2）

原文PMC2918584将唯一附件标为“Additional file1 Numerical values for Figure6”。官方Springer附件`round2/sources_core/mzmine2_S1.XLS`已取得，sheet=`Supplemental Table S1`，18行×10列，数据行Dataset1–12；提取见同目录`mzmine2_S1.json`。

列分组是Ransac、Join-50、Join-20、Join-5，各含Recall/Precision。它**只保存12个合成数据集的对齐性能结果**；没有新峰检测参数、算法版本锁或通用默认。50/20/5是原文性能比较的RT tolerance档位，单位秒由主文解释，而非XLS新增单位。不要把recall/precision当作RANSAC阈值，更不要迁移为新实验必须达到的目标。

因此本卡主文Table1的m/z0.05与RANSAC5000/20%/4s等仍是对应合成评估的`literature_example`；noise和chromatogram/Join通用数值仍`not_reported`，不能从性能表填补。2010 RANSAC+LOESS与当前Join aligner/现代ADAP仍有算法版本与能力映射缺口；附件可达审核完成不意味着参考执行或迁移通过（均unverified）。原先“其他Additional files未核”更新为：原文只列一个XLS，已核其内容及结果身份。

来源hash（绑定实际附件，不代表科学验证）：
- `temporary_script/paper_method_knowledge/round2/sources_core/mzmine2_S1.XLS` SHA256 `e76dd61945f26a78c90d6bdbcac8173f03a420874c2a2c5e47b39647c374aad3`；Supplemental Table S1/Dataset1–12/Figure6。
