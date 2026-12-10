---
name: tautenhahn-2008-centwave
description: >
  从 Tautenhahn 2008 centWave 论文提取的 XCMS 峰检测参数。当提到 XCMS、xcms、
  centWave、ppm、peakwidth、snthresh、prefilter、SNRThr、wmin、wmax 时触发。
  参数只来自这一篇论文。
kind: tool_documentation
tools:
  - ms_preprocessing_xcms
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: source_checked_maintext_additional_files
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1186/1471-2105-9-504"
---

# XCMS：centWave 峰检测（2008）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前同类完整 XCMS 流程入口为 `ms_preprocessing_xcms`：顶层 input_dir/output_dir，检测与分组设置放在 parameters；AutoTuner、Credentialing 与独立 Obiwarp 参数不因此获得支持。


> 类型：`software_params`（单篇文献参数）
> 软件：`xcms`
> 版本（文中）：XCMS 1.12.1（与 matchedFilter、MZmine centroidPicker 比较时）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Highly sensitive feature detection for high resolution LC/MS |
| 作者 | Tautenhahn R, Böttcher C, Neumann S |
| 期刊/年 | BMC Bioinformatics. 2008;9:504 |
| DOI | 10.1186/1471-2105-9-504 |
| PMID / PMC | 19040729 / PMC2639432 |
| 本地 PDF | `pdf/xcms/10.1186_1471-2105-9-504__tautenhahn-2008-centwave.pdf` |
| PDF 类型 | `publisher` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | XCMS（R / Bioconductor）中的 centWave |
| 本文实际做了什么 | 高分辨 centroid LC/MS 的 ROI + CWT 峰检测，并与 matchedFilter、MZmine centroidPicker 比较 |
| 适用数据 | centroid 模式的高分辨 LC/MS |
| 不适用范围 | 文中未给出 grouping / obiwarp / fillPeaks 的推荐数字 |

## 流程总览（本文）

```text
centroid LC/MS
→ 按质量偏差 μ（ppm）收集 ROI
→ 可选 prefilter=(k, I)
→ Mexican Hat CWT 在色谱维检峰（峰宽范围 wmin–wmax）
→ SNR < SNRThr 则丢弃
```

## 关键参数

证据：`literature_example` = 本文实验取值；`not_reported` = 本文未写。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| `ppm` / μ | centWave | ppm | 典型设为偏宽松的仪器精度；MicrOTOF-Q 示例 **30**（厂家标称 3–5） | 相邻扫描 centroid 允许的质量偏差 | literature_example |
| `peakwidth` / (wmin, wmax) | centWave | 秒 | UPLC 示例 **(5, 10)** | 预期色谱峰宽范围 | literature_example |
| `snthresh` / SNRThr | centWave | — | 示例 **10**；MM14 优化后 **5** | 信噪比阈值，SNR = (Imax–BL)/NL | literature_example |
| `prefilter` / (k, I) | centWave | 扫描数, 强度 | 可选；MM14 优化后 **(2, 400)** | ROI 中至少 k 个点强度 > I，用于加速 | literature_example |

MM14 标记混合物优化后的 centWave 组合（Table 2）：`peakwidth=(5,10), ppm=30, snthresh=5, prefilter=(2,400)`。这是该混合物上的优化结果，不是通用默认。

同表列出的 matchedFilter / MZmine 比较参数属于对照算法，不要当成 centWave 默认。

## 模块与参数

### 1. ROI 收集

- 连续扫描中质量偏差小于 μ ppm 的 centroid 连成 ROI。
- 可选 `prefilter=(k, I)` 丢掉弱信号 ROI。

### 2. CWT 色谱峰检测

- 输入主要是 μ、峰宽范围、SNRThr 三项。
- 峰宽必须按实际色谱填写；UPLC 示例是 5–10 s，不是 HPLC。

## 使用边界

- `ppm=30` 是对 Bruker MicrOTOF-Q 故意放宽的设置，不能当成 Orbitrap 起点。
- 文中明确参数依赖分析平台；优化时 `snthresh` 影响最大。
- grouping / RT 校正不在本文参数表。

## 与本仓库 MCP 的对应（非本文数字）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| `ppm`, `peakwidth`, `snthresh`, `prefilter` | Python 备份（未注册 MCP）：`data_preprocessing_xcms` 同名参数 |
| 签名未在本文出现 | `ms2_ppm`, `ms2_rt_window`, `blank_ratio_threshold`, `bin_size`, `center`, `bw`, `min_fraction`, `min_samples`, `refine_peaks`, `refine_expand_rt`, `refine_expand_mz`, `refine_min_prop`, `noise` |

## 参考

- DOI: 10.1186/1471-2105-9-504
- 本地：`pdf/xcms/10.1186_1471-2105-9-504__tautenhahn-2008-centwave.pdf`

## 本轮逐项核查

当前来源 `temporary_script/paper_method_knowledge/continuation/centwave.html`，PMC2639432题名/DOI/PMID匹配；§1/2.1/2.2/2.3/Table 1/2核对。输入需高分辨centroid，ROI+Mexican Hat CWT，SNR定义(Imax−BL)/NL；Table 1版本XCMS1.12.1，Table 2 MM14为peakwidth(5,10)s、ppm30、snthresh5、prefilter(2,400)，均literature_example，非默认。MZmine0.60 centroidPicker和matchedFilter为alternative_method，仅保留比较，不把其阈值注入centWave。本地 `CentWaveParam`/`findChromPeaks` 是现代API；`ppm/peakwidth/snthresh/prefilter`名字可映射但未证明1.12.1与本地运行版本等价。没有当前数据估计，不自动推荐MM14数值。Additional files审核更新见下节；参考执行/迁移unverified。

## Additional files实质补核（2026-10-14 round2）

原文链接的4个Additional PDF已从Springer官方附件域取得，均带“Highly sensitive feature detection for high resolution LC/MS”和作者身份封面；文件与hash见下方及`round2/sources_core/fetch_manifest_media.json`，不是相关论文附件。

- **S1 Experimental setup，p1**：MicrOTOF-Q、ESI正离子、m/z100–1000、spectra rate3Hz；UPLC梯度20min。这些是`literature_example`采集条件，解释为何峰宽5–10秒适用于本文数据（约15–30扫描）；扫描数是3Hz×时间的派生解释，不是作者报告的新参数。不能把3–5ppm标称精度、ppm30 ROI设置或具体强度外推到其他仪器。
- **S2 MM14 annotations，p1–4**：明确格式为compound、retention time **seconds**、peak annotations、calculated m/z、observed relative intensities。它保存标准混合物的特征/离子标签与结果事实，**不是新样本注释库或本地应达到的feature-count目标**；本轮不导入其化合物/RT/强度作为新任务知识配方。
- **S3 Results using optimised parameter settings，p1–4**：稀释/混合物的F-score、recall、precision表，是作者在其ground truth上的性能结果，无新增通用峰检测默认；不能据表内百分比定义新任务验收。
- **S4 Alternative parameter settings，p1 §1.1/Table1**：另一MM14优化组合为`peakwidth=(5,10)`秒、`ppm=30`、`snthresh=4`、`prefilter=(2,200)`。均`literature_example`。**不同于主文Table2的snthresh5、prefilter(2,400)**，两套均保留来源上下文，不把S4覆盖主文、更不择优拼成混合配方。matchedFilter和MZmine列为`alternative_method`，其fwhm/bin/threshold等不可注入centWave。S4后续Table2/Venn与性能表仍是结果参考。

可复用的方法知识：先从真实采集速率与峰宽限定ROI/CWT的候选尺度，再对代表性信号诊断SNR与prefilter；论文两套设置证明参数可变，不证明现代`CentWaveParam`与XCMS1.12.1数值等价。本地工具能力、版本桥接及参数实际生效需另记录。`reference_execution`/`transfer_evaluation`继续unverified。Additional文件已审核，余缺口为旧/现代版本桥接与当前输入诊断；不要求原始LC-MS数据来完成内容审核。

来源hash（绑定实际附件，不代表科学验证）：
- `temporary_script/paper_method_knowledge/round2/sources_core/centwave_S1.pdf` SHA256 `900d6eec22909164a015d4be22a0d9010e880c468f090021aea560a5ee92bc3f`；S1 Experimental setup p1; S2 format p1; S3 performance tables; S4 section1.1 Table1。
- `temporary_script/paper_method_knowledge/round2/sources_core/centwave_S2.pdf` SHA256 `45d8779a1d18c3eb17a4fa257297bc66fece15697f6f39ded3e2a143d14817f8`；S1 Experimental setup p1; S2 format p1; S3 performance tables; S4 section1.1 Table1。
- `temporary_script/paper_method_knowledge/round2/sources_core/centwave_S3.pdf` SHA256 `14107970cf71db310a6a6a626a05e4661a88fa2c3e22c4366c75bfde6ee3de29`；S1 Experimental setup p1; S2 format p1; S3 performance tables; S4 section1.1 Table1。
- `temporary_script/paper_method_knowledge/round2/sources_core/centwave_S4.pdf` SHA256 `497ae865f902fa1d457113adb76fecab37f7f88a47ad9ef62817aa5caa0b7213`；S1 Experimental setup p1; S2 format p1; S3 performance tables; S4 section1.1 Table1。
