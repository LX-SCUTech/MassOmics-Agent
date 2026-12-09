---
name: wang-2021-cfmid4
description: >
  从 Wang 2021 CFM-ID 4.0 论文提取的峰匹配 0.01 Da/10 ppm、Dice、碰撞能 10/20/40 eV 与候选 10 ppm。
  当提到 CFM-ID 4.0、C2MS、MS2C、Dice coefficient、QTOF 10 20 40 eV 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.analchem.1c01465"
---

# CFM-ID 4.0：ESI-MS/MS 谱预测与鉴定（2021）

## 当前执行接口与历史备份

当前入口仅声明路线；输入/输出资产与资源路径需由本次计划绑定，参数表里的未知值不自动注入。

```yaml
identification_cfmid:
  parameters: {}
```

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前同一 CFM-ID 生产者入口为 `identification_cfmid`：顶层 input_dir/output_dir，ionization/top_k/candidate_csv/timeout 等放在 parameters。仍需真实候选结构、Docker 与本地镜像，缺少资源时报告阻塞。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`cfm-id`
> 版本（文中）：**CFM-ID 4.0**（Anal Chem 算法文）


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | CFM-ID 4.0: More Accurate ESI-MS/MS Spectral Prediction and Compound Identification |
| 作者 | Wang F, Liigand J, Tian S, Arndt D, Greiner R, Wishart DS |
| 期刊/年 | Anal Chem. 2021;93(34):11692–11700 |
| DOI | 10.1021/acs.analchem.1c01465 |
| PMID / PMC | 34403256 / PMC9064193 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/cfm-id/10.1021_acs.analchem.1c01465__wang-2021-cfmid4.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/cfm-id/10.1021_acs.analchem.1c01465__wang-2021-cfmid4.html` |
| PDF 类型 | `pmc_html_archive` |

面上项目参考文献 **[41]** 即本文。MCP 注释还引用 NAR 2022 `10.1093/nar/gkac383`（web server），**那是另一篇**，本卡不混用其默认值。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | CFM-ID 4.0：竞争性碎片模型 + 拓扑/环断裂规则，做 **C2MS**（结构→谱）与 **MS2C**（谱→结构） |
| 本文实际做了什么 | Metlin QTOF 训练；CASMI 2016 鉴定；与 2.0/3.0 比 Dice / Dot Product |
| 适用数据 | ESI-MS/MS，训练以 QTOF CID 为主；Orbitrap HCD 需能量换算 |
| 不适用范围 | 不要把 CLI `prune_thresh=0.001`、`top_k=5` 当成本文 Methods 数字 |

## 流程总览（本文）

```text
结构 → 碎片图（MSML + MSRB + 环断裂）→ 预测 ESI-MS/MS
→ 后处理：按强度选峰，直到累计强度 ≥80% 或峰数 = 30
评价峰匹配：0.01 Da 或 10 ppm（先发生者）；度量 Dice（旧文误称 Jaccard）与 Stein dot product
鉴定：从 CFM-ID 3.0 谱库按 10 ppm 取候选，再比预测谱
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 峰匹配容差（论文评价参数；当前MCP未暴露） | 评价 | ppm / Da | **0.01 Da 或 10 ppm，取先发生者** | 预测峰与实验峰对齐 | literature_example |
| 鉴定候选质量窗 | MS2C | ppm | 从 CFM-ID 3.0 库检索 **10 ppm** | CASMI 案例 | literature_example |
| 相似度量 | 评价 | — | **Dice**（并更正旧称 Jaccard）；另报 **Dot Product** | 不是 MCP 的 prune | literature_example |
| 碰撞能 | 训练/预测 | eV | QTOF **10、20、40 eV** 三档 | Metlin 训练谱 | literature_example |
| 离子模式 | 训练 | — | **[M+H]+** 与 **[M-H]−** 分模型 | MCP 默认 `[M+H]+` 只是其中一种 | literature_example |
| 分子量上限 | 训练筛选 | Da | **≤ 1000 Da** | 训练/测试样本 | literature_example |
| 预测后处理 | C2MS | — | 强度累计 **≥80%** 或峰数 **= 30** | 输出谱裁剪 | literature_example |
| MCP `ionization` | 加合物 | — | 训练覆盖正负；**未规定查询必须 `[M+H]+`** | 不要把 MCP 默认当论文强制；作为唯一加合物 | not_reported |
| MCP `top_k` | 输出 | — | not_reported | 无 top 5 | not_reported |
| MCP `prune_thresh` | CLI | — | not_reported | 0.001 来自官方 usage，非本文 | not_reported |
| HCD→QTOF | 预处理 | — | CASMI Orbitrap HCD 用 Thermo 公式映射到 10/20/40 eV | 仪器换算，不是 MCP 参数 | literature_example |

## 模块与参数

### 1. 0.01 Da / 10 ppm

- 这是**评价与峰匹配**口径，与 MCP `abs_tol=0.01`、`ppm_tol=10` 数字相同，可 literature_example。
- 鉴定候选检索另写 **10 ppm**。

### 2. Dice ≠ Jaccard

- 作者说明早期 CFM-ID 把 Dice 误称为 Jaccard。MCP 若再写 Jaccard 不要回溯成本文参数名。

## 使用边界

- 训练是 Metlin QTOF；Orbitrap 鉴定走能量映射。
- 4.0 web server 论文（NAR 2022）另开卡，不要把那边的表单默认并进来。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`cfm_id_annotation`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 10 ppm / 0.01 Da 峰匹配 | `ppm_tol`, `abs_tol` |
| [M+H]+ 训练子集 | `ionization`（MCP 默认，非本文唯一模式） |
| 未写 top 5 | `top_k` |
| 未写 prune 0.001 | `prune_thresh` |
| 签名未在本文出现 | `timeout` |

## 参考

- DOI: 10.1021/acs.analchem.1c01465
- 本地：`pdf/cfm-id/10.1021_acs.analchem.1c01465__wang-2021-cfmid4.pdf` + `.html`
- 面上项目参考文献 [41]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：0.01Da或10ppm取先达到、10/20/40eV、正负模型、80%或30峰后处理；当前MCP没有ppm_tol/abs_tol。
- 来源定位：Methods / Datasets and spectrum similarity metrics; C2MS; Results。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wang-2021-cfmid4.html`；SHA-256 `bee845abfb9b9c5f53105f34bea6eaff2e21f28190928854adcfcaf59e797e10`（primary_article）。
- 仍缺：工具隐藏容差与论文指标映射未验证；prune_thresh不是MCP注册参数。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`cfm_id_annotation`（`input_dir`,`output_dir`,`ionization`,`top_k`,`candidate_csv`,`timeout`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
