---
name: wang-2011-ckmeans
description: >
  从 Wang & Song 2011 R Journal Ckmeans.1d.dp 论文提取的一维最优 k-means 参数。
  当提到 KPIC、KPIC2、Ckmeans.1d.dp、PIC 聚类、一维动态规划 k-means 时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.32614/RJ-2011-015"
---

# KPIC：一维最优 k-means（Ckmeans.1d.dp，2011）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`kpic`
> 版本（文中）：R 包 `Ckmeans.1d.dp`（C++ 核心 + R 封装）；参考文献列 Ckmeans.1d.dp **2.2**；该引用版本不证明 MOA 本地运行采用同版


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | Ckmeans.1d.dp: Optimal k-means Clustering in One Dimension by Dynamic Programming |
| 作者 | Wang H, Song M |
| 期刊/年 | The R Journal. 2011;3(2):29–33 |
| DOI | 10.32614/RJ-2011-015 |
| PMID / PMC | — / —（R Journal diamond OA） |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/kpic/10.32614_RJ-2011-015__wang-2011-ckmeans.pdf` |
| PDF 类型 | `publisher`（R Journal） |

Ji 2017 KPIC2 当前已有 `docs/references/KPIC2.md` / `.pdf`（DOI 10.1021/acs.analchem.7b01547）；Ji 2016 KPIC 的全文本轮未确认。MCP Python 备份（未注册 MCP）：`data_preprocessing_kpic` 写明 PIC 抽取用 **最优一维 k-means（Ckmeans.1d.dp）**。本卡用该算法的 diamond OA 方法文，**不是** KPIC2 全流程原文。`level=1000` / `mztol=0.1` / `gap=3` / `width=5` / `min_snr=4` 未在本文出现。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | `Ckmeans.1d.dp()`：一维数据上保证 withinss 最优的动态规划 k-means |
| 本文实际做了什么 | 与 R `kmeans()`（Hartigan–Wong）比最优性与运行时间；高斯混合模拟 |
| 适用数据 | 已排序的一维数值；动机来自把连续值离散化（布尔/逻辑网络） |
| 不适用范围 | 不是 LC-MS PIC 协议；没有质量容差、缺口扫描或 CWT 峰检测 |

## 流程总览（本文）

```text
一维数组 x1…xn（非降序）
→ 动态规划填 D[i,m]：前 i 点分成 m 簇的最小 withinss
→ 递推 O(n²k)；空间 O(nk)
→ 回溯矩阵 B 得到最优分割
→ R 调用 Ckmeans.1d.dp(x, k)
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| 目标函数 | 聚类 | — | 最小化 **within-cluster sum of squares（withinss）** | 各点到簇均值的欧氏平方和 | literature_example |
| 时间复杂度 | 算法 | — | **O(n²k)**（常数时间更新簇内平方和后） | 朴素递推是 O(n³k） | literature_example |
| 空间复杂度 | 算法 | — | **O(nk)** | 矩阵 D、B | literature_example |
| 示例 `k` | `Ckmeans.1d.dp(x, k)` | 簇数 | **2** | 两高斯混合：`rnorm(50, mean=1, sd=0.3)` 与 `rnorm(50, sd=0.3)` | literature_example |
| 模拟 `k` | 最优性实验 | 簇数 | **2–50**（高斯混合真实组分数） | `kmeans()` 重启 **20** 次仍可能非最优 | literature_example |
| 模拟分量 | 数据生成 | — | 均值 U(−1,1)，标准差 U(0, 0.2) | 1-D Gaussian mixture | literature_example |
| 样本量扫描 | 运行时间 | 点 | **100 到 1,000,000** | Figure 2；k=2 且 k-means 不重启 | literature_example |
| MCP `level` | landmark 强度 | — | not_reported | 不是 LC-MS 种子离子阈值 | not_reported |
| MCP `mztol` | m/z 容差 | Da | not_reported | 输入已是一维标量 | not_reported |
| MCP `gap` | 缺口扫描 | 扫描 | not_reported | 本文无 PIC 连续性 | not_reported |
| MCP `width` | 峰宽 | s | not_reported | 本文无色谱峰宽 | not_reported |
| MCP `min_snr` | 信噪比 | — | not_reported | 本文无 CWT/MSPD | not_reported |

## 模块与参数

### 1. 动态规划

- 子问题 D[i,m]：前 i 个数分成 m 簇的最小 withinss。
- 最优子结构：簇 m 从下标 j 开始，则前 j−1 点的 m−1 簇解必须最优。

### 2. 与 KPIC2 MCP 的差别

- KPIC2 把扫描内 m/z 点当作一维聚类问题调用本算法；本文本身没有 LC-MS 数字。
- 不要把示例 k=2 或模拟 k=2–50 当成 PIC 条数。

## 使用边界

- 表中数字属于 R Journal 方法说明与高斯混合实验。
- **不要把 MCP `level=1000` / `mztol=0.1` / `gap=3` / `width=5` / `min_snr=4` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`data_preprocessing_kpic`（keyword `KPIC` / `KPIC2`）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| 一维最优 k-means | KPIC2 `getPIC` 的 Ckmeans.1d.dp 步骤 |
| 簇数 k | 由数据决定，不是 MCP 的 `level` |
| 未写 | `level`, `mztol`, `gap`, `width`, `min_snr` |

## 参考

- DOI: 10.32614/RJ-2011-015
- 本地：`pdf/kpic/10.32614_RJ-2011-015__wang-2011-ckmeans.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：一维最优withinss、O(n²k)/O(nk)、示例k2/模拟2–50非PIC数；引用包2.2；KPIC2全文实际可达。
- 来源定位：Algorithm; Optimality and Runtime; R example; bibliography2.2; docs/references/KPIC2.md Methods。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wang-2011-ckmeans.html`；SHA-256 `49292e2ad3eb57164f0b0c8072ff465efb28d7a25be45c410d1f96de4a6f027a`（primary_article）。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/wang-2011-ckmeans.pdf`；SHA-256 `b54d94430db8c534b33ec873862a16bf5796e6bc300551989f4c2ec2839a4cbf`（primary_article）。
- 仍缺：KPIC全流程参数不由该组件文支持；仍保持component_method。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`data_preprocessing_kpic`（`input_dir`,`output_dir`,`file_pattern`,`level`,`mztol`,`gap`,`width`,`min_snr`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
