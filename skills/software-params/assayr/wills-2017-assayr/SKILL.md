---
name: wills-2017-assayr
description: >
  从 Wills 2017 AssayR 论文提取的靶向同位素示踪、config TSV、Mexican hat 峰检测。
  当提到 AssayR、stable isotope tracer、isotopologue stacked bar、Mexican hat EIC 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.analchem.7b02401"
---

# AssayR：靶向代谢物与稳定同位素示踪（2017）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`assayr`
> 版本（文中）：R 包 AssayR（GitLab `jimiwills/assay.R`）；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | AssayR: A Simple Mass Spectrometry Software Tool for Targeted Metabolic and Stable Isotope Tracer Analyses |
| 作者 | Wills J, Edwards-Hicks J, Finch AJ |
| 期刊/年 | Anal Chem. 2017;89(18):9616–9619 |
| DOI | 10.1021/acs.analchem.7b02401 |
| PMID / PMC | 28850215 / PMC5628912 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/assayr/10.1021_acs.analchem.7b02401__wills-2017-assayr.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/assayr/10.1021_acs.analchem.7b02401__wills-2017-assayr.html` |
| PDF 类型 | `pmc_html_archive`（ACS AuthorChoice；本机出版社 PDF 403，参数来自 PMC HTML/XML） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | AssayR：对 HR-LCMS **wide-scan** 做靶向峰积分；按配置展开 **13C / 15N / 2H** 同位素峰并出堆叠柱 |
| 本文实际做了什么 | 强调相对 XCMS 的靶向定量更稳；交互式 Mexican hat 拾峰 |
| 适用数据 | mzML + 每分析物一行的 config（.tsv） |
| 不适用范围 | 非靶向全表同位素簇发现；不要把 MCP `mz_tol_ppm=10`、`rt_tol=30`、`corr_threshold=0.5` 写进文献表 |

## 流程总览（本文）

```text
config .tsv（化合物名、mz、ppm、同位素开关、RT 窗、Mexican hat 宽度 seconds、强度阈值）
→ mzR 从 mzML 抽 EIC（m/z+ppm+同位素）
→ 可选交互：调 RT、hat 宽度、强度阈值 → 写回 final config
→ 对所有同位素峰积分 → 绝对/相对堆叠柱 + csv
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 配置文件（MCP `config_csv`） | 输入 | — | **.tsv** 配置表；图 2 给 Initial/Final 示例 | MCP 文件名是 csv，本文是 tsv | literature_example |
| ppm | EIC | ppm | 图2Glucose/Pyruvate示例均 **5** | Round2已实际读图；示例值非MCP默认 | literature_example |
| 峰检测滤波宽度 | Mexican hat | s | 列名 **seconds** = **滤波宽度**，不是色谱峰宽；图 2 有 typical defaults | 交互可改 | literature_example |
| 强度阈值 | 拾峰 | — | 图2初始 **1e5**、交互后 **1e6** | 实际读图；仅示例强度尺度 | literature_example |
| 同位素种类 | 示踪 | — | 可分别选 **13C、15N、2H**，以及组合；“all possible isotopologues” | 对应 MCP `c13_max`/`n15_max`/`h2_max` 的存在性，不是 max=3 | literature_example |
| MCP `mz_tol_ppm` | — | ppm | 图2示例为5ppm；本地是否可映射需核算法 | 不是默认10 | literature_example |
| MCP `rt_tol` | — | s | not_reported | 无 30；RT 来自 config 的 rt.min/rt.max | not_reported |
| MCP `corr_threshold` | — | — | not_reported | 本文无跨样本相关成簇 | not_reported |
| MCP `c13_max=3` | 同位素个数 | — | not_reported | 本文按 config 展开全部所选同位素，未写死 M0..M3 | not_reported |
| MCP `charge` | — | — | not_reported | 未写电荷默认 1 | not_reported |

## 模块与参数

### 1. 交互拾峰是核心，不是固定 10 ppm

- MCP 回退路径用 `mz_tol_ppm`/`rt_tol`/`corr_threshold` 在特征表上找簇，那是实现回退，不是 AssayR 正刊协议。

### 2. seconds ≠ 峰宽

- 作者明确：seconds 是 Mexican hat 滤波宽度。

## 使用边界

- 图 2 里的 typical defaults 若未进正文数字，不要凭记忆填。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`isotope_identification_assayr`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| config TSV | `config_csv` |
| mzML | `raw_data_dir` / `input_dir` |
| 13C/15N/2H 选择 | `c13_max`, `n15_max`, `h2_max` |
| 未写 | `mz_tol_ppm`, `rt_tol`, `corr_threshold`, `charge` |

## 参考

- DOI: 10.1021/acs.analchem.7b02401
- 本地：`pdf/assayr/10.1021_acs.analchem.7b02401__wills-2017-assayr.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：TSV输入、RT窗口、Mexican-hat滤波seconds、13C/15N/2H配置与峰面积输出；MCP字段与论文列名不相同。
- 来源定位：Config File; Extracted Ion Chromatogram Generation and Peak Detection; Fig.2。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wills-2017-assayr.xml`；SHA-256 `e4e899234c69c1c45f9981526983218f247d61b1e813263dc1fc8a3fba79a7b6`（primary_article）。
- 当前边界：Round2已逐格读取Figure2数值；rt.min/rt.max未明确RT单位（min可能是minimum），单位保持unknown，不映射MCP rt_tol秒；mz_tol_ppm10/rt_tol30/c13_max3仍不是论文通用值。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`isotope_identification_assayr`（`input_dir`,`output_dir`,`charge`,`mz_tol_ppm`,`rt_tol`,`corr_threshold`,`config_csv`,`raw_data_dir`,`c13_max`,`n15_max`,`h2_max`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round2增量审核：2026-10-14

本轮实际查看原论文 Figure 2 图像 `sources_parameters/ac-2017-02401a_0002.jpg`（从 EuropePMC 官方补充文件包解出；图题和原XML fig2一致）。以下全部 `literature_example`，是具体Glucose/Pyruvate示例，不能升为工具默认：

| 字段 | Initial示例 | Final示例 | 单位/限制 |
|---|---|---|---|
| mz | Glucose179.0561 / Pyruvate87.0087 | 同初始 | m/z，目标化合物特定 |
| ppm | 两者5 | 两者5 | ppm；图内确有数值，不再写“本文未报告ppm” |
| rt.min/rt.max | 两者1/40 | Glucose14/16.5；Pyruvate9.5/10.8 | 图仅标rt.min/rt.max（min可能是minimum，不是单位）；此图/已读正文未明确RT单位，不能假定分钟并映射MCP rt_tol秒 |
| seconds | 两者20 | Glucose20 / Pyruvate11 | 滤波宽度s，不是色谱峰宽 |
| threshold | 两者1.00E+05 | 两者1.00E+06 | 图中强度阈值，仪器/信号尺度有关 |
| C13/N15/H2 | Glucose6/0/0；Pyruvate3/0/0 | 同初始 | 最大同位素设置，按目标分子式；不是全任务c13_max=3 |
| interactive | yes | yes | 交互更新RT/seconds/threshold是流程核心 |

本地 Python 备份（未注册 MCP）：`isotope_identification_assayr` 的 `mz_tol_ppm` 若选5须记录图2示例身份与本地算法差异；相关RT/滤波/阈值不能凭同名近似直接映射。

### Round2审核绑定的实际来源字节

- `temporary_script/paper_method_knowledge/round2/sources_parameters/assayr_si.snapshot`；SHA-256 `cb7384880226e74c81c1ade17eaf4f0ed6fdb6feaa4aa7300478f661fb5a226b`；范围 `official_full_figure_bundle`。
- `temporary_script/paper_method_knowledge/round2/sources_parameters/ac-2017-02401a_0002.jpg`；SHA-256 `df47cbb2dd622c5b0c3b75e32af028064fd61a7efe9f0126afa72cf88447e6ff`；范围 `visually_reviewed_fig2`。

以上仅支持Round2明确范围；旧来源不足的参数不因取得附件自动晋级，全卡批准/参考执行/科学迁移仍未证明。
