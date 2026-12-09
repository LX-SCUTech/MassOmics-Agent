---
name: li-2013-mummichog
description: >
  从 Li 2013 mummichog 论文提取的显著 m/z 列表、加合物匹配、置换检验与通路活性参数。
  当提到 mummichog、Lsig、Lref、EASE、Berriz、activity network、-z 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1371/journal.pcbi.1003123"
---

# mummichog：从高通量代谢组预测网络活性（2013）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前公开方法名为 `pathway_enrichment_mummichog`，按其真实顶层 schema 和全量统计/质量信息合同另行选择；旧接口字段不能机械迁移。论文算法版本、物种库、单位与当前生产者差异仍须披露。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`mummichog`
> 版本（文中）：Python 程序 mummichog；文中未写死小版本号


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Predicting Network Activity from High Throughput Metabolomics |
| 作者 | Li S, Park Y, Duraisingham S, Strobel FH, Khan N, Soltow QA, Jones DP, Pulendran B |
| 期刊/年 | PLoS Comput Biol. 2013;9(7):e1003123 |
| DOI | 10.1371/journal.pcbi.1003123 |
| PMID / PMC | 23861661 / PMC3701697 |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/mummichog/10.1371_journal.pcbi.1003123__li-2013-mummichog.pdf` |
| PDF 类型 | `publisher`（PLOS OA） |

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | mummichog：用显著 m/z 列表在基因组尺度代谢网络上做模块/通路活性检验，再反推更可能的代谢物 |
| 本文实际做了什么 | 人单核细胞来源树突状细胞（moDC）黄热病毒刺激、人尿、酵母三套数据；与人工注释交叉验证 |
| 适用数据 | 高分辨 LC-MS 特征表（文中 apLCMS）；正/负离子分别处理 |
| 不适用范围 | 文中未写 10 ppm 质量窗（那是后续官方实现默认）；不要把 MCP 的 BH-FDR 写进文献表 |

## 流程总览（本文）

```text
全特征列表 Lref + 显著列表 Lsig（如 t 检验 p 截断）
→ 按加合物/同位素规则把 m/z 映射到候选代谢物（可 -z 强制要求 M+H / M-H）
→ 模块：在参考网络上枚举 2–4 步子网，置换 + Gamma 拟合零分布给模块打 p
→ 通路：Fisher 精确检验右尾 + EASE；置换，按 Berriz 秩法调 p
→ 把稳定模块叠成 activity network
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| `Lsig` 截断（对应 MCP `pvalue_cutoff`） | 输入 | p | moDC 示例 **p≈0.05**（student t-test）；可在 **0.001–0.2** 扫描，网络代谢物集合仍稳定 | 显著特征列表怎么切 | literature_example |
| 尿液案例 `Lsig` | 输入 | p | 另一处 **p<0.01**，524 个特征 | 不是通用默认 | literature_example |
| 置换次数（MCP `n_perm`） | 模块/通路 | 次 | not_reported | 只写 “many times”，无 100 | not_reported |
| 模块零分布 | 模块 | — | 置换分数用 **Gamma** 拟合 | 再读真实模块的 p | literature_example |
| 通路检验 | 通路 | — | **FET 右尾** + **EASE**（每条通路扣掉一个 hit） | EASE 惩罚小通路 | literature_example |
| 多重检验调整（MCP `padj_method`） | 通路 | — | **Berriz 秩法**（真实 p 在置换 p 中的秩） | **不是** BH-FDR；MCP `padj_method=BH` 不要写入 | literature_example |
| `qvalue_cutoff` | — | — | not_reported | 本文无 q 值截断 | not_reported |
| `min_gs` / `max_gs` | 通路大小 | — | not_reported | 通路大小 = 能在 `Lref` 里匹配到的代谢物数，无 3/500 | not_reported |
| 质量容差 ppm | m/z 匹配 | ppm | not_reported | 正文未给 10 ppm | not_reported |
| 加合物规则（MCP `adducts`） | 映射 | — | 匹配加合物与同位素；**-z** 强制正离子 **M+H**、负离子 **M−H** | 未列出 MCP 的 `pos_default` 名单 | literature_example |
| 参考网络（MCP `use_network_kegg`） | 模型 | — | 人基因组尺度代谢模型；文中 BioCyc 人模型结果可比 | 不是 KEGG 开关 | literature_example |
| `modeling` | 置换 p | — | 模块分数 **Gamma** | MCP 默认 `modeling=no` 不要写入 | literature_example |
| 富集计数 | 统计 | — | 重叠代谢物数与对应 m/z 特征数取 **较小者** | 防一个 m/z 匹配多个代谢物虚增 | literature_example |

## 模块与参数

### 1. 输入列表

- 需要 `Lref`（质控后全部特征）和 `Lsig`（显著子集）。
- moDC：p≈0.05；把截断从 0.001 扫到 0.2 时预测网络仍相对稳定，但不能把 0.05 当所有实验的默认。

### 2. 不要把官方实现的 10 ppm / BH / n_perm=100 写进上表

- 10 ppm 来自后续 Python 实现默认 instrument，本文没写。
- 调整 p 是 Berriz 秩，不是 BH。
- 置换次数正文只有 “many times”。

## 使用边界

- 表中数字属于该文人代谢模型 + moDC/尿/酵母案例。
- 正/负离子、不同仪器不要直接套用。
- 本文未写的 MCP 参数保持 `not_reported`。

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`enrichment_analysis_mummichog`。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| moDC p≈0.05 | `pvalue_cutoff` |
| Berriz 秩 / EASE | 本地实现实际调整p使用秩/Gamma（owner step13）；`padj_method`签名虽保留BH，不可据签名声称计算使用BH |
| Gamma 零分布 | `modeling` |
| -z 强制 M+H / M−H | `adducts` |
| 人代谢模型 / BioCyc | `use_network_kegg` |
| 未写次数 | `n_perm` |
| 未写 | `qvalue_cutoff`, `min_gs`, `max_gs` |

## 参考

- DOI: 10.1371/journal.pcbi.1003123
- 本地：`pdf/mummichog/10.1371_journal.pcbi.1003123__li-2013-mummichog.pdf`
- 面上项目文献 [48]

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：Lref/Lsig、moDCp.05扫描.001-.2、尿p.01/524、FET+EASE/秩+Gamma、nperm未知；本地padj签名非实际BH。
- 来源定位：Module/pathway analysis; Robust design; Methods; official PLOS PDF p3–7。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/li-2013-mummichog.xml`；SHA-256 `30ccac1198ef19959936f41559da4544da8ec9f42ab9c7dba3fa2eff58951deb`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/li-2013-mummichog.pdf`；SHA-256 `06fd2cd411399eb98b71699a3423cb5abdd0182aa8cebbeb708028285f945876`（primary_article）。
- 仍缺：2005式ORA与原模块网络范围不同；本地后备映射/统计为有限子流程，未经执行等价验证。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`enrichment_analysis_mummichog`（`input_dir`,`output_dir`,`pvalue_cutoff`,`padj_method`,`qvalue_cutoff`,`min_gs`,`max_gs`,`adducts`,`use_network_kegg`,`n_perm`,`modeling`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
