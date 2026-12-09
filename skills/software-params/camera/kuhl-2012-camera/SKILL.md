---
name: kuhl-2012-camera
description: >
  从 Kuhl 2012 CAMERA 论文提取的 LC-MS 同位素/加合物注释与假谱图参数。
  当提到 CAMERA、xsAnnotate、groupFWHM、findIsotopes、groupCorr、findAdducts、
  perfwhm、cor_eic_th、pseudospectra 时触发。参数只来自这一篇论文；缺的标
  not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/ac202450g"
---

# CAMERA：化合物谱提取与加合物注释（2012）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前同类完整 XCMS 流程入口为 `ms_preprocessing_xcms`：顶层 input_dir/output_dir，检测与分组设置放在 parameters；AutoTuner、Credentialing 与独立 Obiwarp 参数不因此获得支持。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`camera`
> 版本（文中）：Bioconductor CAMERA，自 2009 release 2.4 起；本文未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | CAMERA: An Integrated Strategy for Compound Spectra Extraction and Annotation of Liquid Chromatography/Mass Spectrometry Data Sets |
| 作者 | Kuhl C, Tautenhahn R, Böttcher C, Larson TR, Neumann S |
| 期刊/年 | Anal Chem. 2012;84(1):283–289 |
| DOI | 10.1021/ac202450g |
| PMID / PMC | 22111785 / PMC3658281 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/camera/10.1021_ac202450g__kuhl-2012-camera.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/camera/10.1021_ac202450g__kuhl-2012-camera.html` |
| PDF 类型 | `pmc_html_archive`（出版社 PDF 本机不可下；参数来自 PMC 作者稿 HTML） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | CAMERA（R / Bioconductor），接 XCMS 峰表 |
| 本文实际做了什么 | 按 RT/FWHM 建化合物谱 → 同位素与电荷 → EIC 峰形相关图分割 → 加合物/中性丢失注释 → 可选正负离子交叉验证 |
| 适用数据 | UPLC/ESI-QTOF centroid LC/MS；评价用 MM39 标样 ± 拟南芥叶提取物基质；正/负离子 |
| 不适用范围 | SI（S1–S10）本地无文件的强度比、冲突消解规则与加合物频次标 `not_reported`；不要把 XCMS 数字当成 CAMERA 数字 |

## 流程总览（本文）

```text
XCMS 峰表
→ groupFWHM：以最强峰为中心，RT 窗约为色谱峰 FWHM 的 60%
→ findIsotopes：Δm/z = 1.0033/z + 强度比检查（细节在 SI S1）
→ groupCorr：EIC 峰形 Pearson + 跨样本强度相关 + 同位素边，图分割（HCS/LPC）
→ findAdducts：动态加合物规则表，同一分子质量假说（低于给定相对误差）合并
→ 可选：正/负离子交叉规则表验证（可覆盖单极性注释）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| `perfwhm`（文中 FWHM 比例） | groupFWHM | 比例 | **0.6**（文中写 typically 60% of FWHM） | 最强峰周围的特征特异 RT 窗 | literature_example |
| `cor_eic_th`（峰形相关阈值） | groupCorr | — | **0.75**（default peak shape correlation threshold） | 共流出拆分的 EIC Pearson 阈值；该值下 recall 0.93、precision 0.48 | literature_example |
| 同位素 Δm/z | findIsotopes | Da | **1.0033 / z** | 化合物谱内成对质量差 | literature_example |
| 同位素强度比 | findIsotopes | — | not_reported | 文中指向 SI S1，本地无 SI | not_reported |
| 加合物相对误差（CAMERA `ppm`/`mzabs`） | findAdducts | ppm 或 Da | not_reported | 只写 “below a given relative error”，无数字 | not_reported |
| `sigma` | 图分割 | — | not_reported | 本文未给出 | not_reported |
| `maxcharge` | findIsotopes | 电荷 | not_reported | 本文未写最大电荷 | not_reported |
| `maxiso` | findIsotopes | 同位素峰数 | not_reported | 本文未写最大同位素数 | not_reported |
| `max_peaks_per_pcgroup` | 假谱图大小 | 峰数 | not_reported | 本文未写 | not_reported |
| `filter_by_ips` | 冗余过滤 | — | not_reported | 本文是注释包，未定义 IPS 过滤开关 | not_reported |
| `polarity` | findAdducts | — | 正/负分别处理；并给出交叉极性规则 | 交叉表只应含常见可信组合，因为可覆盖单极性注释 | literature_example |
| CAMERA 调用顺序 | 流程 | — | **groupFWHM → findIsotopes → groupCorr → findAdducts**，文中写 using standard parameters | 评价实验实际顺序 | literature_example |

### 同文 XCMS 预处理（不是 CAMERA 参数，勿写入 CAMERA MCP）

MM39 评价：`snthresh=6, ppm=30, peakwidth=(5,12), prefilter=(2,200)`；`group.density bw=3, mzwid=0.015`。芸薹属种子：`snthresh=5, ppm=20`，其余 analogous。仪器为 Bruker MicrOTOF-Q-I，ppm=30 与 centWave 原文同类宽松设置，不能当 Orbitrap 起点。

酚类胆碱酯筛选另用中性丢失 **59.074 ± 0.015**（三甲胺），属于该实验靶向筛查，不是 CAMERA 通用默认。

## 模块与参数

### 1. groupFWHM

- 从尚未入组的最强特征开始，RT 窗约为该峰 FWHM 的 60%。
- 目的是快，适合几十到几百样本、数千特征。

### 2. findIsotopes

- 化合物谱内 pairwise m/z 距离；差 1.0033/z 且通过强度比检查。
- 强度比细节在 SI S1，本地无文件则不要填数。

### 3. groupCorr

- Score = 跨样本强度相关 + 同位素边 + 各样本 EIC 峰形相关。
- 图分割用 RBGL HCS 或 igraph LPC。默认峰形相关阈值 0.75 是该评价集上的数字。

### 4. findAdducts

- 动态规则由表离子组合生成；不把最强峰假定为 [M+H]+。
- 相对误差阈值本文未给数字。

## 使用边界

- 表中数字只属于这一篇论文的 UPLC-QTOF 实验/评价。
- 正/负离子、不同色谱与仪器不要直接套用。
- 本文未写的 MCP 参数保持 `not_reported`。
- **不要把 MCP 默认值（如 ppm=10、mzabs=0.01、sigma=6、maxcharge=3、maxiso=4）写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`redundant_feature_filtering_camera`（`CAMERA` / `redundant_feature_filtering_camera_impl`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| FWHM 60% | `perfwhm` |
| 默认峰形相关 0.75 | `cor_eic_th` |
| 正/负离子模式 | `polarity` |
| 加合物相对误差（文中无数字） | `ppm`, `mzabs` |
| 未写 | `sigma`, `maxcharge`, `maxiso`, `max_peaks_per_pcgroup`, `filter_by_ips`, `engine`, `raw_dir` |
| 同文 XCMS 数字 | **不要**写入 CAMERA；应对 Python 备份（未注册 MCP）：`data_preprocessing_xcms` |

## 参考

- DOI: 10.1021/ac202450g
- 本地：`pdf/camera/10.1021_ac202450g__kuhl-2012-camera.pdf` + `.html`
- 面上项目文献 [11]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：FWHM60%、cor_eic_th0.75、1.0033/z、groupFWHM→findIsotopes→groupCorr→findAdducts；XCMS数值不是CAMERA。
- 来源定位：Methods / Compound spectrum grouping and isotope/adduct annotation; Results。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/kuhl-2012-camera.html`；SHA-256 `4c058c99c367be0000342c4377e688c038c4ab75db6bc15b966984b869ca11a0`（primary_article）。
- 仍缺：同位素比细节在SI S1未核查；ppm/mzabs/maxcharge/maxiso等未知。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`redundant_feature_filtering_camera`（`input_dir`,`output_dir`,`file_pattern`,`polarity`,`ppm`,`mzabs`,`perfwhm`,`cor_eic_th`,`sigma`,`maxcharge`,`maxiso`,`filter_by_ips`,`max_peaks_per_pcgroup`,`engine`,`raw_dir`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
