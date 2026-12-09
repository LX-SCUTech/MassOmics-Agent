---
name: stekhoven-2012-missforest
description: >
  从 Stekhoven 2012 missForest 论文提取的随机森林迭代缺失值填补参数。
  当提到 missForest、ntree、mtry、OOB imputation error、混合类型填补时触发。
  参数只来自这一篇论文；缺的标 not_reported，禁止用 MCP 默认值填表。
metadata:
  source_type: tool_reference
  method_relation: direct_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1093/bioinformatics/btr597"
---

# missForest：混合类型数据的非参数填补（2012）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


> 类型：`software_params`（单篇文献参数，不是 MCP 默认卡）
> 软件：`missforest`
> 版本（文中）：方法论文；实现为 R 包 missForest。本地 PDF 是与正刊对应的 arXiv 预印本 `1105.0828`


## 迁移与参数使用边界

- 本文实验设置和结果属于来源研究；新任务先核对数据阶段、采集方式、样本设计与工具能力。
- 文献示例值不是 MCP 全局默认；未报告参数保留未知，本次值由 A 选择并记录来源与理由。
- 参数映射须核对实际算法、单位、版本和注册签名；相关或替代方法不自动为当前工具赋值。
- 来源核查、合同核查、参考执行、独立迁移分别取证；本卡尚未完成上述科学验证。
- 原文中的分组、代谢物数、变化方向和生物结论不是新实验必须满足的结果。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | MissForest—non-parametric missing value imputation for mixed-type data |
| 作者 | Stekhoven DJ, Bühlmann P |
| 期刊/年 | Bioinformatics. 2012;28(1):112–118 |
| DOI | 10.1093/bioinformatics/btr597 |
| PMID / PMC | 22039212 / — |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/missforest/10.1093_bioinformatics_btr597__stekhoven-2012-missforest.pdf` |
| PDF 类型 | `arxiv_preprint`（OUP bronze PDF 本机 Cloudflare 403；arXiv `1105.0828` 为同一篇作者预印本） |

面上项目缺失值工具点名 MissForest。Wei 2018 比较文已占用 `knn` 卡，本卡专给 keyword `MissForest`。

## 软件身份（本文范围）

| 项 | 内容 |
|----|------|
| 软件 | missForest：按缺失比例排序变量，用随机森林预测缺失，迭代到误差回升 |
| 本文实际做了什么 | 与 KNNimpute、MissPALasso、MICE 比较连续/分类/混合数据；报告 ntree=100、mtry=⌊√p⌋ |
| 适用数据 | 生命科学表格（含质谱分子描述符 musk 等），**不是**专门的 LC-MS 峰表协议 |
| 不适用范围 | 未给出固定 `maxiter=10` 或随机种子；停止规则是 Δ 第一次同时变差 |

## 流程总览（本文）

```text
对缺失做初始猜测（均值或其他）
→ 按缺失比例从低到高排序变量
→ 对每个变量：用观测行训练 RF，预测缺失行
→ 更新填补矩阵
→ 直到连续与分类两类 Δ 相对上一轮第一次同时上升（停止准则 γ）
→ 用 OOB 误差估计填补质量
```

## 关键参数

参数值身份为 `literature_example` / `protocol_start` / `tool_default` / `inferred` / `not_reported`；本表作者事实只填前两类，有来源缺口的值保持未知。

| 参数 | 模块 | 单位 | 本文取值 | 含义（据原文） | 证据 |
|------|------|------|----------|----------------|------|
| `ntree` | 每轮森林 | 树数 | **100**（all comparative studies） | 精度高、更慢；作者说对误差影响饱和、时间近似线性 | literature_example |
| `mtry` | 节点候选变量 | 个数 | **⌊√p⌋**（文中 b√pc；GFOP 例等于 4） | 实验默认；mtry=1 不再是随机森林，误差明显变差 | literature_example |
| 停止准则 γ | 迭代 | — | ΔN、ΔF **第一次同时上升** 即停 | 不是固定循环次数 | literature_example |
| 经验迭代次数 | 迭代 | 轮 | musk 约 **5** 轮；文中写 typically a few iterations | 描述收敛速度，不是 maxiter 上限 | literature_example |
| MCP `maxiter` | 迭代上限 | 轮 | not_reported | 正文没有 maxiter=10 | not_reported |
| MCP `seed` | 随机 | — | not_reported | 无 123 | not_reported |
| 初始填补 | 启动 | — | mean imputation **or another method** | 未规定必须用均值 | protocol_start |
| 变量处理顺序 | 循环 | — | 缺失比例 **从低到高** | Algorithm 1 | literature_example |
| NRMSE | 评价 | — | 引用 Oba 2003 定义 | 只用于比较，不是分析阈值 | literature_example |
| 模拟缺失比例 | 评价 | % | 图中 **10 / 20 / 30%** | 仅评价设计 | literature_example |

## 模块与参数

### 1. 随机森林

- 比较实验统一 ntree=100。
- 默认 mtry=⌊√p⌋；增大 mtry 对误差帮助有限、时间明显增加。

### 2. 停止

- 连续变量用标准化平方差 ΔN，分类变量用误分类比例 ΔF。
- 两类 Δ 相对上一轮第一次同时变差就停。**没有**写成“最多 10 轮”。

## 使用边界

- 表中 ntree/mtry 属于该文比较实验，不是跨数据集唯一默认。
- **不要把 MCP `maxiter=10` / `seed=123` 写进上表。**

## 与本仓库 MCP 的对应（非本文数字）

历史 Python 备份接口：Python 备份（未注册 MCP）：`missing_value_imputation_missforest`（R missForest）。

| 本文参数名 | 可能对应的 MCP 工具 / 参数名 |
|------------|------------------------------|
| ntree=100 | `ntree`（MCP 默认也是 100，但表中数字来自本文实验） |
| 停止准则 γ | `maxiter` 只是上限，**本文未给 10** |
| 未写 | `seed` |

## 参考

- DOI: 10.1093/bioinformatics/btr597
- arXiv: 1105.0828
- 本地：`pdf/missforest/10.1093_bioinformatics_btr597__stekhoven-2012-missforest.pdf`

## 2026-10-14 原文核查与决策入口

- 审核状态：`main_method_parameter_checked_si_gaps`。本次实际范围：ntree100、mtry floor(sqrt(p))、两类型存在时同时上升终止、低缺失变量先处理；maxiter/seed未知。
- 来源定位：arXiv1105.0828 author manuscript / Algorithm1; implementation; Table2。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/stekhoven-2012-missforest.pdf`；SHA-256 `82dd58e52a928ac214ee38c9efa04f46863bf35ff97c810a802feff515fbce41`（primary_article）。
- 仍缺：目前来源为作者稿而非最终Bioinformatics版逐页对照；不声称版本全部等同。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`missing_value_imputation_missforest`（`input_dir`,`output_dir`,`maxiter`,`ntree`,`seed`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。
