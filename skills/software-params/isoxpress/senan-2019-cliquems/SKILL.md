---
name: senan-2019-cliquems
description: >
  从 Senan 2019 CliqueMS 论文提取的共流出网络同位素/加合物注释参数。
  当提到 IsoXpress、CliqueMS、同位素 Δm 1.003355、加合物 clique、共流出余弦时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: related_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/bioinformatics/btz207"
---

# IsoXpress：CliqueMS 共流出同位素与加合物注释（2019）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`isoxpress`
> 版本（文中）：CliqueMS；本文未写死 R 包小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | CliqueMS: a computational tool for annotating in-source metabolite ions from LC-MS untargeted metabolomics data based on a coelution similarity network |
| 作者 | Senan O, Aguilar-Mogas A, Navarro M, Capellades J, Noon L, Burks D, Yanes O, Guimerà R, Sales-Pardo M |
| 期刊/年 | Bioinformatics. 2019;35(20):4089–4097 |
| DOI | 10.1093/bioinformatics/btz207 |
| PMID / PMC | 30903689 / PMC6792096 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/isoxpress/10.1093_bioinformatics_btz207__senan-2019-cliquems.pdf` |
| 历史声明 HTML（本项目路径缺失；不是当前证据） | `pdf/isoxpress/10.1093_bioinformatics_btz207__senan-2019-cliquems.html` |
| PDF 类型 | `author_pdf`（seeslab 作者 PDF；OUP 本机 403。参数以作者 PDF 为准） |

MCP Python 备份（未注册 MCP）：`isotope_identification_isoxpress` 写明 **查无官方出处**。本卡用真实的 LC-MS1 同位素/加合物注释 OA 文 CliqueMS，**不要**编造 IsoXpress 软件论文。`charge=1`、`rt_tol=30`、`corr_threshold=0.5` **禁止**写入上表。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | CliqueMS：共流出相似度网络 → clique → 同位素 + 加合物/源内碎片注释 |
| 本文实际做了什么 | 9 标样混合物、视网膜 IRS2 KO、MTBLS103 血清等；与 CAMERA 等比较 |
| 适用数据 | LC-MS1 特征（m/z + 强度轮廓）；正/负离子分开 |
| 不适用范围 | 不是 IsoXpress；相似度是 **余弦** 不是 Pearson 0.5；单谱注释，不跨样本相关 |

## 流程总览（本文）

```text
特征强度轮廓
→ 余弦相似度网络（非全连接）
→ 生成模型 + 启发式找 clique（默认 a=2）
→ 同位素：Δm ≈ 1.003355 ± εI（含 z>1）
→ 加合物列表 + 经验频率打分（tol=10 ppm）
→ 每个 feature 输出得分最高的 5 个注释（在clique内联合推断）
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 轮廓相似度 | 网络边 | — | **余弦**（优于 Pearson；不限制固定 RT 窗） | 强度向量对齐 | literature_example |
| clique 指数 `a` | 生成模型 | — | 比较 1 / 1.5 / **2**；默认 **a=2** | 过大则 clique 过碎 | literature_example |
| 似然相对变化下限 | 接受新划分 | — | 默认 **10⁻⁵** | 认为 L 的相对变化显著 | literature_example |
| 同位素质量差 | 同位素 | Da | **1.003355 ± εI**（z>1 另有差） | 相对误差 εI 由用户；强度比也检查 | literature_example |
| 加合物质量容差 `tol` | 亲本质量 | ppm | 分析中设 **tol = 10 ppm**（用户可调） | 特征与加合物假设匹配 | literature_example |
| 未注释频率 ε | 打分 | — | **ε = 10⁻⁶** | x(NULL)=ε | literature_example |
| 多亲本惩罚 `a` | 注释 | — | 分析中 **a = 10** | 同一 clique 多个亲本质量时的平衡 | literature_example |
| 输出条数 | 注释 | 条 | 每个 feature **五个**最高分注释 | 加合物/碎片 + 亲本质量 | literature_example |
| MCP `charge` | 电荷 | — | not_reported | 考虑 z>1 同位素差，但没有写成 charge=1 | not_reported |
| MCP `mz_tol_ppm` | 同位素窗 | ppm | 加合物 **10 ppm** 是 `tol`；同位素 εI 未给单一数字 | 不要把 10 直接当成 MCP 同位素默认 | literature_example |
| MCP `rt_tol` | RT 窗 | s | not_reported | 余弦用全轮廓，明确不限制固定 RT 窗 | not_reported |
| MCP `corr_threshold` | 相关阈 | — | not_reported | 本文用余弦不是 0.5 Pearson | not_reported |
| MCP `check_ratio` / `monotonic` | 丰度规则 | — | not_reported | 有强度比检查，无这两个开关名 | not_reported |
| MCP `max_charge` | 最大电荷 | — | not_reported | 没有写成 3 | not_reported |

## 模块与参数

### 1. 网络与 clique

- 边权是余弦；非匹配对用幂次余弦进入生成模型。
- 合并 clique 用 Kernighan–Lin 启发式。

### 2. 同位素与加合物

- 先在 clique 内找同位素，再枚举加合物列表得亲本中性质量。
- 频率来自 NIST LC-MS1 等；常见加合物 ~10⁻³，罕见 ~10⁻⁵。

## 使用边界

- 10 ppm 是该文加合物匹配 `tol`，不是 IsoXpress 工具的官方默认。
- **不要把 MCP `charge=1` / `rt_tol=30` / `corr_threshold=0.5` / `max_charge=3` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`isotope_identification_isoxpress`（keyword `IsoXpress`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| Δm 1.003355/z | 同位素簇 Δm |
| tol=10 ppm | `mz_tol_ppm`（语义是加合物匹配） |
| 余弦共流出 | 不是 `corr_threshold=0.5` |
| 未写固定 RT 秒 | `rt_tol` |
| 未写 | `charge`, `max_charge`, `check_ratio`, `monotonic`, `ratio_tolerance` |

## 参考

- DOI: 10.1093/bioinformatics/btz207
- 本地：`pdf/isoxpress/10.1093_bioinformatics_btz207__senan-2019-cliquems.pdf` + `.html`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：cosine共流出、α2、相对似然10^-5、1.003355/z、tol10ppm、ε10^-6、多亲本惩罚10；输出为每feature五个。
- 来源定位：§2 Methods / coelution network, isotope/adduct annotation; SI。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/senan-2019-cliquems.xml`；SHA-256 `1dd2495bb45d4fd755775870130d479c1465957e3ef471eb13047eecb16112fd`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/senan-2019-cliquems.si.zip`；SHA-256 `1b50d2adee90ebb011625fabd3d5cf2fa4459b34e90530e34110b06454bb46b9`（supplement）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/senan-2019-cliquems__btz207_supplementary_data.pdf`；SHA-256 `a84405827e6f2d662ca403c5d74716e5ef1ad681067105f3f08ea5da6d2e7f9a`（supplement）。
- 仍缺：CliqueMS不等于IsoXpress；10ppm加合物匹配不等于当前同位素提取容差。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`isotope_identification_isoxpress`（`input_dir`,`output_dir`,`charge`,`mz_tol_ppm`,`rt_tol`,`corr_threshold`,`max_charge`,`check_ratio`,`ratio_tolerance`,`monotonic`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
