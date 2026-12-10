---
name: schmid-2023-mzmine3
description: >
  从 Schmid 2023 MZmine 3 论文提取的平台能力说明。当提到 MZmine、mzmine、
  MZmine 3、IMS、LC-IMS-MS、processing wizard、GNPS、FBMN 时触发。
  参数只来自这一篇论文。
kind: tool_documentation
tools:
  - ms_preprocessing_mzmine
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: source_checked_maintext_si_batch_scope
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/s41587-023-01690-2"
---

# MZmine：MZmine 3 平台论文（2023）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前完整 MZmine 流程入口为 `ms_preprocessing_mzmine`：顶层 input_dir/output_dir，workflow/export_ms2/gap_filling 等生产者设置放在 parameters；部分算法与版本兼容能力仍须按真实生产者核查。


> 类型：`software_params`（单篇文献参数）
> 软件：`mzmine`
> 版本（文中）：MZmine 3


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

可达本地正文：`docs/references/MZmine.md`；PDF：`docs/references/MZmine.pdf`。本轮核对题名和 DOI 相符，本轮已核对本文平台能力与结果数字；SI尚未完整审核；原 `pdf/...` 路径为历史声明，不作为当前资产位置。

| 项 | 内容 |
|----|------|
| 题名 | Integrative analysis of multimodal mass spectrometry data in MZmine 3 |
| 作者 | Schmid R, Heuckeroth S, Korf A, et al. |
| 期刊/年 | Nat Biotechnol. 2023 |
| DOI | 10.1038/s41587-023-01690-2 |
| PMID / PMC | 36747090 / PMC10496610 |
| 本地 PDF | `pdf/mzmine/10.1038_s41587-023-01690-2__schmid-2023-mzmine3.pdf` |
| 本地 HTML | `pdf/mzmine/10.1038_s41587-023-01690-2__schmid-2023-mzmine3.html` |
| PDF 类型 | `pmc_html_archive` |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | MZmine 3 |
| 本文实际做了什么 | 介绍可扩展的多模态处理（GC/LC-MS、IMS-MS、成像）及与 GNPS/SIRIUS 等衔接 |
| 适用数据 | LC-MS、GC-MS、IMS-MS、MS imaging；开放或厂商格式 |
| 不适用范围 | 正文无统一峰检测数值默认；当前已取得并审核SI与12个Supplementary Code batch，示例不等于通用默认 |

## 流程总览（本文）

```text
导入 LC-IMS-MS 与 IMS-MS 成像
→ 在 RT、离子淌度、m/z 维做非靶向特征检测
→ 按 RT（仅 LC）、m/z、mobility 对齐
→ 得到同时含色谱/淌度形状与空间分布的对齐峰表
→ 可导出到 GNPS / SIRIUS / MetaboAnalyst
```

## 关键参数

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 特征对齐键 | 对齐 | — | RT（LC）、m/z、ion mobility | 多模态对齐维度 | literature_example |
| 处理向导 | 工作流起点 | — | 文中称 wizard 为多种标准流程与质谱仪类型提供 starting points | **未列出具体数字** | not_reported |
| 性能示例 | 规模 | — | 250 个 DOM 样本较 MZmine 2 处理时间降 **89%**；8273 个粪便 LC-MS² 样本约 **47 min** | 性能，不是峰检测参数 | literature_example |
| 模块数量 | 平台 | — | 文中称 180+ 模块 | 生态规模 | literature_example |
| ADAP / noise / ppm | 峰检测 | — | 正文未给 | 见文档或后续协议论文 | not_reported |

## 模块与参数

### 1. 能用的信息

- 新用户应从 MZmine 网站手册、视频和 processing wizard 取仪器类型起点，而不是从本短文抄数字。
- 批处理与可重复性是平台目标；Supplementary Code S1包含专用batch XML，见下节审核。

### 2. 明确做不到的

- 专用batch可给出案例ADAP扫描数/noise/Join值，但不能据此建立通用默认，见下节。

## 使用边界

- 本卡证明「用 MZmine 3 + 向导/手册设参数」，不是完整数值表。
- 具体批处理数字见 `software-params/mzmine/heuckeroth-2024-reproducible-processing/`（Nat Protoc 2024；本地未收录 PDF 时须对照原文）。

## 与本仓库 MCP 的对应（非本文数字）

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 全流程批处理 | Python 备份（未注册 MCP）：`data_preprocessing_mzmine` |
| 签名未在本文出现 | `mass_detector`, `ms1_noise_level`, `ms2_noise_level`, `min_height`, `mz_tolerance`, `min_peak_width`, `max_peak_width`, `smoothing_time`, `smoothing_mz`, `false_positive_ratio`, `ignore_times`, `rt_tolerance`, `mz_tol_align`, `group_mz_tol`, `group_rt_tol`, `workflow` |

## 参考

- DOI: 10.1038/s41587-023-01690-2
- 本地：`pdf/mzmine/10.1038_s41587-023-01690-2__schmid-2023-mzmine3.pdf`
- 文档：https://mzmine.github.io/mzmine_documentation/

## 本轮逐项核查

本文开放作者稿 `temporary_script/paper_method_knowledge/continuation/mzmine3.html` 与本地 `docs/references/MZmine.md` 题名/DOI匹配；Introduction/Fig.1/Data and code availability逐项核对。250样本、89%、8273样本/47分钟、180+模块均为作者报告的性能/规模，不是本地承诺或新任务目标。RT/mobility/m/z多模态能力为作者平台事实；本地 Python 备份（未注册 MCP）：`data_preprocessing_mzmine` 无完整IMS/成像输入输出合同，不能凭工具名宣称支持。算法/峰宽/噪声正文没有统一数字，后续2024 SI只支持它自己的示例，不能反填2023默认。

## 已取得SI的进一步核查

官方SI `temporary_script/paper_method_knowledge/continuation/mzmine3_si_media.pdf`（封面DOI/题名匹配，SHA256 `15a4fe05273dd5fbc12e74f45accddead9574187780a05b8dedc65da16270d0a`），Supplementary Notes1–3已核对：Note1的ADAP构EIC/RT解析→mobility扩展→EIM再解析，与普通LC-MS不同；Join aligner的m/z/RT/mobility容差权重和可选谱图筛选独立决定，mean distances/额外候选数用于诊断，不是证明对齐正确。Note2的LC-IMS案例RT使用ADAP CWT，100ms mobility使用local minimum、500ms使用ADAP CWT，不能统一声称Local minimum是该论文全部路径。Note3：89%明确为250DOM样本的**alignment从43.4min到4.7min**（MZmine2.53→3.2.0），主文简述processing time不能推为任意完整流程89%加速；8273样本47min为另一数据集性能例。SI硬件/数据集特定，未做本地速度承诺。SI已取得并审核；精确batch补核见下节，参考执行仍unverified。

## Supplementary Code S1逐batch参数补核（2026-10-14 round2）

官方publisher页明确链接`41587_2023_1690_MOESM2_ESM.zip`为**Supplementary Code**；其中12个batch XML加`description_mzmine_batch_files.docx`，不是2024协议的附件。来源：`round2/sources_core/mzmine3_S1.zip`；XML逐模块/selected参数审核在`mzmine3_batch_parameter_audit.json`，正文hash、步骤与定位可追溯。作者description说明01–06按次序分别处理100ms/500ms LC-IMS样本、blank、LC对齐、MALDI成像及LC/image整合；其余是DOM/human/plants与IMS速度评估批次。

所有以下数值均`literature_example`，不是wizard通用起点或本地默认。XML保存多套候选module，必须只读取`selected_item`分支，并排除`selected=false`参数；例如DOM Advanced import真正选Centroid MS1 noise100000，而未选Exact mass中存4.0不能称实际噪声。

| 专用批次 | 有效检测/构图设置 | RT resolver/Join/gapfill设置 |
|---|---|---|
| DOM speedtest | Advanced import Centroid：MS1 noise100000、MS2 noise5000；ADAP min scans5、group intensity200000、min highest500000、scan tolerance0.001Da/10ppm | Local minimum RT search0.05（RT分钟语义）；Join0.001Da/5ppm、RT0.25min；gapfill intensity tolerance0.2、0.001Da/5ppm、RT0.1min、minimum points1 |
| human speedtest | Advanced import Centroid：MS1 noise100000；MS2 detector selected=false（存noise0不生效）；ADAP9扫描、group intensity200000、min highest500000、0.002Da/10ppm | Local minimum search0.02；Join0.002Da/5ppm、RT0.05min；gapfill0.2、0.002Da/10ppm、RT0.01min、minimum points6 |
| plants speedtest | Centroid MS1 noise300000、MS2 noise5000；ADAP7扫描、group intensity300000、min highest600000、0.002Da/10ppm；选Savitzky-Golay RT7扫描平滑 | Local minimum search0.03；Join0.0015Da/5ppm、RT0.05min；**没有gapfill batchstep**，与SI Note3多样植物分子网络发现目的相符，不等于普遍建议不补峰 |

共同RT resolver的peak duration range为0–1（参数名`min/mobility`、Dimension=Retention time，分钟语义；不是centWave秒尺度）；DOM/human chromatographic threshold0.85、plants0.9。Join isotope/spectra comparison和mobility tolerance在这三个LC批次均selected=false：储存cosine0.7或mobility0.01不能当有效条件。单位/语义需结合XML明确`unit=MINUTES`与所选Dimension，不凭同名字段互换。

01/02 LC-IMS批次均有RT ADAP CWT和IMS expander；01的mobility resolver为Local minimum，02为mobility ADAP CWT，两者不能与普通LC全流程混为一种算法。04/06的多模态对齐、CCS与image I/O不在本地普通Python 备份（未注册 MCP）：`data_preprocessing_mzmine`完整能力合同内。本地XML/MCP可覆盖部分ADAP/Local minimum/Join，但Advanced import、ADAP CWT、IMS与这些3.2.0批次不能直接声称等价。现代默认来自当前工具或官方文档时必须标`tool_default`/`protocol_start`，不能回填论文。

版本：SI Note3明确性能比较MZmine2.53→3.2.0、JDK17.0.4（另说明3.3.0/JDK19.0.1）。这些XML根本身无mzmine_version属性，未锁commit/补丁构建。本文Supplementary Code数值/选择边界已实质审核，剩余是模块版本桥接、IMS/image本地能力和实际生效/科学执行unverified；本轮不执行batch、下载原始数据或采用作者处理速度作为验收。

来源hash（绑定实际附件，不代表科学验证）：
- `temporary_script/paper_method_knowledge/round2/sources_core/mzmine3_S1.zip` SHA256 `07c3e496e17c1bb3510134bed045109896f9c6441e5bab751de74216ae2efb57`；Supplementary Code S1; description; named batchstep/selected_item; 12 XML inventory。
- `temporary_script/paper_method_knowledge/round2/sources_core/mzmine3_batch_parameter_audit.json` SHA256 `4627033e88df3d3a3cb9b647a2e43ce441028e80d2fafe5fd8809b4daed5f52c`；Supplementary Code S1; description; named batchstep/selected_item; 12 XML inventory。
