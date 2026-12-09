---
name: gloaguen-2022-neatms
description: >
  从 Gloaguen 2022 NeatMS 论文提取的 CNN 峰质量分类参数。
  当提到 PeakOnly、NeatMS、峰质量 high/acceptable/noise、CNN 峰策展时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.analchem.1c02220"
---

# PeakOnly：NeatMS 深度学习峰质量分类（2022）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`peakonly`
> 版本（文中）：NeatMS（Keras/TensorFlow）；PyPI/Bioconda；MIT


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Deep Learning-Assisted Peak Curation for Large-Scale LC-MS Metabolomics |
| 作者 | Gloaguen Y, Kirwan JA, Beule D |
| 期刊/年 | Anal Chem. 2022;94(12):4930–4937 |
| DOI | 10.1021/acs.analchem.1c02220 |
| PMID / PMC | 35290737 / PMC8969107 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/peakonly/10.1021_acs.analchem.1c02220__gloaguen-2022-neatms.pdf` |
| PDF 类型 | `publisher`（PMC/EuropePMC OA PDF） |

Melnikov 2020 PeakOnly 当前已有 `docs/references/PeakOnly.md` / `.pdf`（DOI 10.1021/acs.analchem.9b04811）。本卡用比较并引用 PeakOnly 的 gold/green OA 文 **NeatMS**（对 XCMS/MZmine 峰做 CNN 质量分类）。不是 PeakOnly 官方 CNN 检测器；启发式回退参数（ppm/min_scans 等）**不是**本文算法。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | NeatMS：卷积网络把已检出峰分成 high / acceptable / noise |
| 本文实际做了什么 | 与 PeakOnly、DNN、MetaClean 比较；稀释系列 + 39 种加标 |
| 适用数据 | 已有 XCMS 或 MZmine 峰表 + mzML |
| 不适用范围 | 不替代 centWave ROI；本轮已核查 NeatMS SI Table S1/Figure S4；对照 PeakOnly 版本0.1，不等同于本地当前版本 |

## 流程总览（本文）

```text
MZmine 或 XCMS 峰检测
→ 从原始信号取峰形窗口（margin/peak 指示向量）
→ CNN 分类 high / acceptable / noise
→ 可选迁移学习或全量重训
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 质量类别 | 输出 | — | **high / acceptable / noise** 三类 | 预训练模型编码专家峰形判断 | literature_example |
| 网络 | 模型 | — | **CNN**（Keras + TensorFlow）；含卷积层降低参数量 | 图 1 | literature_example |
| 输入 | 峰形 | — | **s=120**，margin **n=1**，输入 **2×120**（0=margin，1=peak）；预训练模型保持此配置 | Methods / Signal Extraction and Data Transformation；最少 **5 scans** | literature_example |
| MCP `mz_deviation` / `min_roi_length` / `max_zeros` / `min_peak_length` | PeakOnly ROI | — | not_reported | 本文不跑 PeakOnly 官方 ROI | not_reported |
| MCP `use_deep_learning` | 开关 | — | not_reported | NeatMS 本身就是网络分类 | not_reported |
| MCP `ppm` / `min_intensity` / `min_scans` / `sn_threshold` / 峰宽 | 启发式回退 | — | not_reported | 正文写这些不是官方 PeakOnly；且本文未给这些数 | not_reported |
| XCMS/MZmine 检测参数 | 上游 | — | 已核查 **SI Table S1**；XCMS3.10.0/R4.0.1、MZmine2.53，centWave 用 IPO 分数据集优化 | 两数据集参数不同，不迁移到 NeatMS/PeakOnly MCP | literature_example |
| PeakOnly 比较设置 | 对照 | — | SI Table S1：PeakOnly **0.1**，Delta mz **0.01**、ROI minimum points **12**、Peak minimum points **6** | Figure S4检验降低ROI阈值的噪声影响；只是本文对照设置，保持related_method | literature_example |
| 预训练 | 模型 | — | 比较中用 **default parameters** 的预训练/迁移学习模型 | 未列出学习率/epoch | literature_example |

## 模块与参数

### 1. 与 PeakOnly 的关系

- PeakOnly 是检测+积分 CNN，灵敏度低于传统工具。
- NeatMS 是检测之后的质量过滤；高 quality 类在多数稀释点优于 PeakOnly 的化学标准物回收。

## 使用边界

- **不要把 MCP `ppm=10` / `min_roi_length=15` / `mz_deviation=0.01` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`data_preprocessing_peakonly`（keyword `PeakOnly`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| CNN 分类 | `use_deep_learning=True` 路径的精神（不同软件） |
| 未写 ROI/启发式 | `mz_deviation`, `min_roi_length`, `ppm`, `min_scans` 等 |
| 签名未在本文出现 | `min_peak_width`, `max_peak_width` |

## 参考

- DOI: 10.1021/acs.analchem.1c02220
- 本地：`pdf/peakonly/10.1021_acs.analchem.1c02220__gloaguen-2022-neatms.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：min5scans/margin1/s120/2×120、NeatMS.6；对照PeakOnly.1 delta.01ROI12peak6；XCMS3.10/R4.0.1/MZ2.53。
- 来源定位：Methods / Signal extraction; SI TableS1, FigS4。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/gloaguen-2022-neatms.xml`；SHA-256 `5f74820a19769bbe27d424e58dc34e254ee050415f6d2b7472777a4ca747f158`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/gloaguen-2022-neatms.si.zip`；SHA-256 `08a6dcf6ba08fe27e416ee33c4d8fc6dead7e080af25c9c2e6c9dd720fa6c054`（supplement）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/gloaguen-2022-neatms__ac1c02220_si_001.pdf`；SHA-256 `0ed2bf2bf79f1b70614778cc4e654706e31b4e1518d06124672fa77d96bbc5a7`（supplement）。
- 仍缺：对照PeakOnly数值仍属于NeatMS文比较；related_method不注入当前PeakOnly。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`data_preprocessing_peakonly`（`input_dir`,`output_dir`,`file_pattern`,`model_dir`,`mz_deviation`,`min_roi_length`,`max_zeros`,`min_peak_length`,`use_deep_learning`,`ppm`,`min_intensity`,`min_scans`,`sn_threshold`,`min_peak_width`,`max_peak_width`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
