---
name: naser-2019-credentialing
description: >
  XCMS 与同位素 Credentialing 协议（2019）；用于来源核对、适用条件和参数决策。
kind: tool_documentation
tools:
  - ms_preprocessing_xcms
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: source_checked
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1007/978-1-4939-8769-6_1"
---

# XCMS 与同位素 Credentialing 协议（2019）

## 当前执行接口与历史备份

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


来源：Naser FJ et al., *A Protocol to Compare Methods for Untargeted Metabolomics*, DOI `10.1007/978-1-4939-8769-6_1`，PMID `30315456`，PMCID `PMC6482454`。当前正确资产 `temporary_script/paper_method_knowledge/continuation/credentialing.html`，开放作者稿，§3.7.2/3.7.4、Table 2、Notes。旧参数卡 PMID30378035 更正；历史 `pdf/xcms/...` 声明不是可达资产。

## 选择与前置条件

普通XCMS检测可借鉴组件流程；完整Credentialing必须有自然丰度/均匀同位素标记提取物的已知1:1与1:2混合实验。普通未标记样本/QC不能替代这个设计。先核对实验混合比、标记、离子模式和文件身份；不能通过更多检出峰声称覆盖更好。

作者代码：mzXML → `xcmsSet(centWave)` → `group` → `retcor(obiwarp)` → 再 `group` → `fillPeaks` → `xsGroupExtract(intchoice="into",sampling=1)` → `credentialing`。代码属于旧API，XCMS精确小版本未由正文锁定；不要把原文字体排版的 `peak-width` 当成可执行R形参，旧API正确名字为 `peakwidth`。

## 已核实参数与关系

| 来源定位 | 参数 | 单位 | 证据 |
|---|---|---|---|
| §3.7.2 示例代码 | ppm20、peakwidth(10,30)、snthresh5、prefilter(3,100) | ppm、秒、比、扫描数/强度 | `literature_example`；XCMS组件 |
| §3.7.2 两轮group | bw5、mzwid0.015、minfrac0.5 | 当前XCMS秒、m/z、比例 | `literature_example`；不可把mzwid当ppm |
| §3.7.2 retcor | obiwarp、profStep1 | m/z profile步长 | `literature_example`；非RT窗口 |
| §3.7.4 credentialing | ppm20、rtwin2、rtcom5、ratio1=1、ratio2=0.5、ratio_tol0.1、ratios_tol0.2 | ppm；RT单位原文未显式；比例/相对容差 | `literature_example`；非XCMS峰检测参数 |
| Table 2 HPLC/Orbitrap | ppm2.5、peakwidth(10,60)、bw5、mzwid0.015、prefilter(3,5000) | 同上 | `protocol_start`，引先前研究 |
| Table 2 UPLC/Orbitrap | ppm2.5、peakwidth(5,20)、bw2、mzwid0.015、prefilter(3,5000) | 同上 | `protocol_start` |
| Table 2 HPLC/Q-TOF | ppm15、peakwidth(10,60)、bw5、mzwid0.015、prefilter(0,0) | 同上 | `protocol_start` |
| Table 2 UPLC/Q-TOF | ppm15、peakwidth(5,20)、bw2、mzwid0.015、prefilter(0,0) | 同上 | `protocol_start` |
| §3.7.2 fillPeaks | 无显式参数 | 未给 | `not_reported`；空调用不证明当前版本默认一致 |

## 本地合同与缺口（派生映射）

`src/mcp_server/server.py:data_preprocessing_xcms_tool` 暴露 `ppm/peakwidth/snthresh/prefilter/noise/bw`；`src/tools/XCMS.py` 使用现代 `CentWaveParam`。旧 `minfrac` 可在明确分组scope后比较 `min_fraction`，旧 `mzwid` 与当前 `group_bin_size/group_ppm` 需要核查现代PeakDensity算法，不能仅名称替换。独立 obiwarp 仅为 Python 备份（未注册 MCP）：`peak_alignment_xcms_obiwarp`；旧 `profStep` 与 `bin_size` 只作待验证映射，不混进检测工具。MOA没有Credential3.1入口；输出credentialed/non-credentialed表属于外部能力缺口，不称当前MCP已实现完整协议。

输入/输出：XCMS组件需要正确mzML与样本身份，输出feature×sample/测量来源；外部Credentialing读取cc/rt/mz/i与两组混合表。无法满足混合设计时退出Credentialing分支，仅保留检测组件；gap filling再积分不是KNN插补。

## 使用与证据边界

作者分组、特征数量、趋势与性能结果不作为新任务目标。来源审核仅限下面列出的正文/附件；本地 MCP 合同检查不证明算法等价，参考执行和独立迁移均为 `unverified`。
参数值只在数据、算法、单位和版本条件成立时由 A 选择，关联 `method_trace.method_requirements` 与步骤 `parameter_evidence`；B 记录实际版本/生效参数，C 区分作者事实、本次观察与解释。未知值没有 `value`，不补成工具默认。此卡未独立通过通用准入；注册的专家方法包也须明确启用，盲测不可读取。
