---
name: mclean-2020-autotuner
description: >
  AutoTuner：数据驱动峰检测参数估计（2020）；用于来源核对、适用条件和参数决策。
kind: tool_documentation
tools:
  - ms_preprocessing_xcms
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: source_checked_maintext_official_vignette_si_gap
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1021/acs.analchem.9b04804"
---

# AutoTuner：数据驱动峰检测参数估计（2020）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。

- 当前同类完整 XCMS 流程入口为 `ms_preprocessing_xcms`：顶层 input_dir/output_dir，检测与分组设置放在 parameters；AutoTuner、Credentialing 与独立 Obiwarp 参数不因此获得支持。


来源：McLean C, Kujawinski EB, *AutoTuner: High Fidelity and Robust Parameter Selection for Metabolomics Data Processing*, DOI `10.1021/acs.analchem.9b04804`，PMID `32212641`，PMCID `PMC7310949`。审核资产：`temporary_script/paper_method_knowledge/source_checks/autotuner_paper.html`；定位 Theory and Design、Table 1、Data Processing and Quality Control、Monte Carlo Analysis。原文为开放作者稿；本轮未核定出版PDF差异。

## 决策步骤与适用条件

1. 适用于高分辨非靶向 LC-MS。先核对 centroid/色谱条件、代表性样本和 TIC；用户调滑动窗口识别 TIC 峰，不是完全无人工选择。
2. TIC 峰内构建 EIC，估计质量误差、S/N、扫描数、噪声、预过滤强度、峰宽；汇总数据集估计。Table 1 的 `bw` 是跨样本 RT 分组偏差，不是峰宽。
3. 核对估计结果及诊断，分别处理不同仪器/色谱/离子模式。峰检测参数适用于 XCMS/MZmine2 centWave，不能转成 MZmine ADAP/Local minimum 同名字段。
4. 历史 Python 备份 Python 备份（未注册 MCP）：`data_preprocessing_xcms` 支持检测参数，但没有 AutoTuner 估计或 Credentialing 入口（`src/mcp_server/server.py:data_preprocessing_xcms_tool`、`src/tools/XCMS.py:data_preprocessing_xcms_impl`）。没有外部真实估计资产时仅为顾问决策，不能声称 MOA 已自动优化。

## 集中参数证据

| 参数/规则 | 单位与证据 | 原文定位与解释 |
|---|---|---|
| AutoTuner m/z error threshold `0.005` | Da；`literature_example` | Data Processing：为验证仪器保留宽 ppm 分布；不是 XCMS `ppm`，不能无 m/z 依赖转换 |
| TIC 边界 `R² ≥ 0.8` 或局部最大 | 无量纲；算法规则 | TIC Peak Detection：从首尾各三点建线性模型，扩展结束扫描 |
| `ppm`, `snthresh`, `prefilter`, `noise`, `peakwidth`, `bw` | 数据集估计；无新数据值 | Table 1；具体验证数据值见 Table S2/S4，本轮 SI 下载未获有效PDF；不能写“论文未报告” |
| 标准品匹配 | 强度 >1e4、质量误差5 ppm、RT误差5 s；`literature_example` | Data Processing：标准品检查；不是普遍验收阈值 |
| 文化实验两张表重叠 | ppm误差<5、RT差<20 s；`literature_example` | Data Processing：AutoTuner/IPO表比较，与标准品5 s不是同一任务 |

XCMS `peakwidth` 为秒，`bw` 在当前XCMS为秒；`prefilter` 是扫描数与强度二元组。旧卡“至少3样本”“R≥3.6”未由此次核查的论文证明，撤销为论文前置要求；代表性样本量应按实际数据与已锁定包文档决定。旧卡 PMID32255628 已更正。

## 参数声明与能力缺口

当前入口声明只保留实际调用层级；下方只读证据逐参数保留原 source/evidence_kind/requirement。外层 method_relation 仅保留迁移限制，不充当单字段的 source/evidence_kind；parameters 对象不提供每个字段的独立证据，A 必须逐项审阅并写入计划的 ParameterEvidence；未知或不适用字段不得执行。输入资产与输出运行目录由实际计划绑定。

```yaml
ms_preprocessing_xcms:
  parameters: {}
```

参数依据（只读证据，不作为工具调用或自动参数声明解析）：

```text
producer_parameter_evidence:
  ppm:
    evidence_kind: not_reported
    method_relation: component_method
    source_id: "10.1021/acs.analchem.9b04804"
    source_locator: "Table 1; new dataset estimate unavailable; SI Table S2 inaccessible"
    source: "没有当前数据的AutoTuner估计；论文数据的估计不能作为新数据默认"
    unit: ppm
  peakwidth:
    evidence_kind: not_reported
    method_relation: component_method
    source: "当前色谱峰宽待测定；不是论文完全未报告"
    unit: seconds
```

输出期待为真实估计参数和TIC/EIC诊断资产；MOA 当前只消费人工选择的检测参数与后续特征表。使用代码前另锁定 AutoTuner/R/XCMS 版本；此次未执行任何估计。

## 使用与证据边界

作者分组、特征数量、趋势与性能结果不作为新任务目标。来源审核仅限下面列出的正文/附件；本地 MCP 合同检查不证明算法等价，参考执行和独立迁移均为 `unverified`。
参数值只在数据、算法、单位和版本条件成立时由 A 选择，关联 `method_trace.method_requirements` 与步骤 `parameter_evidence`；B 记录实际版本/生效参数，C 区分作者事实、本次观察与解释。未知值没有 `value`，不补成工具默认。此卡未独立通过通用准入；注册的专家方法包也须明确启用，盲测不可读取。


## 第二批官方教程身份补核（2026-10-14）

取得KujawinskiLaboratory/Autotuner官方仓库vignettes/Autotuner.Rmd（2019-08-01教程），SHA256 `d65f62a4077b00d907cdf50b1e2661babe8cd6bb4c5fd77ccae7d025a9cd6c88`，资产 `temporary_script/paper_method_knowledge/round2/autotuner_vignette_verified.response`；README/API目录身份与blob/commit保存在同目录。此教程是官方组件资源，**不是**论文SI TableS2/S4。

Setup使用3条mtbls2 mzData示例路径，不证明算法至少必须3样本。Metadata明确至少两列：文件名匹配与实验因子。教程Input段格式列表有`.msData`而实际示例为`.mzData`，保留文档字形差异，不把msData错误字符串当MCP支持类型。仓库教程Installation仍写未来Bioconductor计划，是历史教程文字；当前release URL404不能推出包不存在或版本支持。

使用EICparams前必须锁定真实包版本与函数名；未运行任何教程/估计。0.005Da只有参数估计器输入意义，不能变成XCMS ppm。官方DESCRIPTION按原始bytes/hash归档，不把本轮仓库版本反填2020论文环境；论文SI仍不可达，所有验证数据集数值保持未知。已尝试ACS/PMC/EuropePMC与Figshare路径响应分别记录，不用相关论文填补附件。
