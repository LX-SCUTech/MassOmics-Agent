---
name: zhang-2014-eic-quality
description: >
  从 Zhang & Zhao 2014 BMC 论文提取的 EIC / 色谱峰质量评价参数。
  当提到 PITracer、EIC 质量、MCQ、zigzag index、提取离子色谱峰检测时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1186/1471-2105-15-S11-S5"
---

# PITracer：EIC 与色谱峰质量评价（2014）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`pitracer`
> 版本（文中）：作者 Matlab 程序（EIC 抽取 + 质量过滤 + 峰检测）；未写商业软件名


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Quality evaluation of extracted ion chromatograms and chromatographic peaks in liquid chromatography/mass spectrometry-based metabolomics data |
| 作者 | Zhang W, Zhao PX |
| 期刊/年 | BMC Bioinformatics. 2014;15(Suppl 11):S5 |
| DOI | 10.1186/1471-2105-15-S11-S5 |
| PMID / PMC | 25350128 / PMC4251050 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/pitracer/10.1186_1471-2105-15-S11-S5__zhang-2014-eic-quality.pdf` |
| PDF 类型 | `publisher`（BMC gold OA） |

Wang 2015 PITracer 当前已有 `docs/references/PITracer.md` / `.pdf`（DOI 10.1021/ac504711d）；Ho 2013 TIPick 全文仍未在本次指定资料中确认。本卡仍是 Zhang 2014 的相关方法身份，不以 PITracer 原文补写其未知参数。本卡用同问题的 gold OA 文：EIC 抽取质量与峰形评价。**不是** Wang 2015 的 KDE 容差 / eq.2 饱和 / TIPick 递归打分原文。MCP `min_trace_length=5`、`min_intensity=1000`、`r_sat=0.80`、`sn_threshold=3` **禁止**写入上表。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | Matlab：抽 EIC → MCQ/zigzag 过滤 → 峰检测 → 六种峰质量指标 |
| 本文实际做了什么 | 比较 MCQ 与全局 zigzag；峰侧比较 sharpness / Gaussian / SNR / significance / TPASR / 局部 zigzag |
| 适用数据 | ESI LC/MS；案例 611 条 EIC；与 XCMS/MZmine/MAVEN 交叉定义真值峰 |
| 不适用范围 | 不是 PITracer 边连接示踪；同文 Table 4 的 XCMS/MZmine/MAVEN 数字不要写入 PITracer MCP |

## 流程总览（本文）

```text
LC/MS 轮廓
→ 按质量漂移容差抽 EIC
→ MCQ 与/或全局 zigzag 过滤“坏”EIC
→ 检测色谱峰
→ 六种局部峰质量指标过滤
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 质量漂移容差 | EIC 抽取 | ppm | **40** | Matlab 主程序 mass shift tolerance；抽得 **611** 条 EIC | literature_example |
| EIC 扫描点数 | 峰形 | 扫描 | 通常 **5–20** | 文中写 LC/MS 峰扫描数有限、呈锯齿 | literature_example |
| MCQ 动态范围 | EIC 质量 | — | **0–1.0** | 与平滑/去均值色谱的相似度组合；高于用户阈值才算高质量 | literature_example |
| 全局 zigzag 动态范围 | EIC 质量 | — | **0–4.0** | 一阶差分局部锯齿；越低越好 | literature_example |
| 案例 MCQ / zigzag | 代表 EIC | — | 见表 1：如 EIC 40，MCQ **0.9717**、zigzag **0.0003**；EIC 167，MCQ **0.0855**、zigzag **0.5562** | 好/坏 EIC 对照，不是通用截止 | literature_example |
| MCP `min_trace_length` | 迹线长度 | 扫描 | not_reported | 没有写成 5 | not_reported |
| MCP `min_intensity` | 强度 | — | not_reported | 没有写成 1000 | not_reported |
| MCP `r_sat` | 饱和比 | — | not_reported | 无 eq.2 / R≈0.80 | not_reported |
| MCP `sn_threshold` | 信噪比阈 | — | not_reported | 评价了 SNR，但没有 MCP 默认 3.0 作为文献取值 | not_reported |
| MCP `peak_detector` | 检测器 | — | not_reported | 未指定 TIPick | not_reported |
| MCP `max_gap` / `merge_rt_window` | 迹线 | — | not_reported | 本文不是边连接示踪 | not_reported |

### 同文其它工具（不要写入 PITracer MCP）

Table 4：XCMS centWave **40 ppm**、`peakwidth=c(5,50)`；MZmine noise=10、m/z **0.08 或 40 ppm**、Min time span **0.1 min**、峰高 50、峰持续时间 0.1–1.0 min；MAVEN 40 ppm、时间分辨 3 scans、EIC 平滑 5 scans。这些是真值峰列表的外部工具配置。

## 模块与参数

### 1. MCQ vs zigzag

- MCQ 适合组分选择与对齐，但对高背景或单峰 EIC 不公平。
- 全局 zigzag 用相邻三点的局部锯齿，两种情景都能评。

### 2. 峰质量六指标

- 文中结论：sharpness、peak significance、zigzag 因锯齿峰形优于 Gaussian similarity / SNR / TPASR；**组合**优于单指标。
- 没有给出唯一推荐 cutoff；文中是扫阈值算 Recall/Precision/F-score。

## 使用边界

- 40 ppm 是该 Matlab 案例的质量漂移容差，不是 Orbitrap 起点，也不是 PITracer 自动 KDE 容差。
- **不要把 MCP `min_intensity=1000` / `r_sat=0.80` / `sn_threshold=3` / `peak_detector=tipick` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`data_preprocessing_pitracer`（keyword `PITracer`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 40 ppm 质量漂移 | 不是自动 `tolerance_mode=paper` 的 eq.1 |
| SNR 作为评价指标 | `sn_threshold`（本文无单一阈值） |
| 未写 | `min_trace_length`, `min_intensity`, `r_sat`, `max_gap`, `peak_detector` |
| 签名未在本文出现 | `saturation_intensity`, `saturation_mz_tol_factor`, `mass_calibration_mz`, `calibration_mode`, `delta_est_factor`, `saturated_ppm`, `min_peak_width`, `max_peak_width` |

## 参考

- DOI: 10.1186/1471-2105-15-S11-S5
- 本地：`pdf/pitracer/10.1186_1471-2105-15-S11-S5__zhang-2014-eic-quality.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：mass40ppm、MCQ0–1/zigzag0–4、六峰指标、Table1实例、Table4外部算法真值设置；非PITracer。
- 来源定位：Methods / EIC/peak quality; Tables1,4。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/zhang-2014-eic-quality.xml`；SHA-256 `42a6259fffa5848618815647cc1c457bb8d04ae41d652a819a8f57a18b0ebc39`（primary_article）。
- 仍缺：目标PITracer原文虽本地可达也不替代Zhang来源；无r_sat/TIPick/KDE映射。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`data_preprocessing_pitracer`（`input_dir`,`output_dir`,`file_pattern`,`min_trace_length`,`min_intensity`,`saturation_intensity`,`saturation_mz_tol_factor`,`mass_calibration_mz`,`calibration_mode`,`tolerance_mode`,`delta_est_factor`,`r_sat`,`saturated_ppm`,`sn_threshold`,`min_peak_width`,`max_peak_width`,`max_gap`,`merge_rt_window`,`peak_detector`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
