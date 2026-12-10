---
name: rost-2016-openms2
description: >
  OpenMS: a flexible open-source software platform for mass spectrometry data analysis；DOI10.1038/nmeth.3959。
  已核对2016作者终稿的OpenMS2.0平台架构、workflow版本/参数记录与输入输出边界；SI教程中的数值按literature_example和未暴露/单位缺口逐项记录，不提供整套默认配方。
kind: tool_documentation
tools:
  - ms_preprocessing_openms
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: main_method_parameter_checked_si_gaps
  contract_check: unverified
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1038/nmeth.3959"
---

# OpenMS 2.0平台与已核SI教程的组件方法

## 当前执行接口与历史备份

当前完整 OpenMS 路线为 `ms_preprocessing_openms`：顶层 input_dir/output_dir，生产者设置放在 parameters；单独 FeatureFinder/PeakPicker 算法备份与完整流程不自动等价。

本卡中标为“Python 备份（未注册 MCP）”的旧接口仅保留算法/软件参数说明，不能加入当前 MCP tools 或直接调用。旧签名、历史行号和默认值不证明当前注册、完整生产后端或资源可用；未实现/受限状态继续保留。独立转换、旧统计组合、填补/校正、通用匹配器等没有自动替代授权。


Round2已取得合法作者终稿；本卡仅支持已审核的平台组件事实与参数记录决策，不是OpenMS各科学算法数值配方。旧卡正文保留在本轮基础快照，未通过来源核对的数字不继续触发工具配置。

## 文献出处

| 项 | 内容 |
|----|------|
| 题名 | OpenMS: a flexible open-source software platform for mass spectrometry data analysis |
| 作者 | Röst HL, Sachsenberg T, Aiche S, et al. |
| 期刊/年 | Nat Methods. 2016 |
| DOI | 10.1038/nmeth.3959 |
| PMID / PMC | 27575624 / — |
| 历史声明 PDF（本项目路径缺失；不是当前证据） | `pdf/openms/10.1038_nmeth.3959__rost-2016-openms.pdf` |
| 当前全文 | Round2取得MDC15966作者终稿与同记录SI；正文hash见下方 |


## 当前可确认与缺口

出版社页面仍为订阅预览；另由EuropePMC来源链接找到MDC作者库合法全文。首页明确final accepted manuscript、DOI10.1038/nmeth.3959、2016卷13(9)741–748。

## 方法选择边界

- 主文及SI教程范围已核查；未列单位或当前MCP未暴露的参数保持未知/unsupported，不能从默认补齐。
- `not_reported`在这里表示当前可审核证据中未知，不宣称作者全文没有报告。
- MCP名称和签名只证明本地接口存在，不能证明复现此论文；算法、单位、输入输出和版本映射待补。
- 作者结果数量和趋势不是任务目标。参考执行与独立迁移保持 `unverified`。

## 关键参数

| 参数范围 | 本文取值 | 证据 | 原因 |
|---|---|---|---|
| SI教程设置 | 见Round2逐项表 | literature_example | 仅2016示例，算法/单位/当前版本差异按表限定 |

## 上一轮核查记录（历史范围，已由下方Round2补齐全文）

- 审核状态：`identity_checked_fulltext_unavailable`。本次实际范围：题名DOI/OpenMS2.0和185tools可由摘要核对；已撤销主文workflow参数的来源背书。
- 来源定位：Nature publisher preview / abstract and figure captions。
- 来源快照：`temporary_script/paper_method_knowledge/continuation/sources_parameters/rost-2016-openms2.html`；SHA-256 `064588e0cdd01195a8d4aad72657bb783c3ed2c17ec076d0cd771843be7668e7`（publisher_preview）。
- 上一轮历史缺口：出版社为subscription preview，彼时主文未取得；Round2已通过MDC作者终稿与同记录SI补齐限定审核范围。来源检查不等于整卡/SI全量批准，参考执行与独立迁移均 `unverified`。
- 历史 Python 接口（未注册 MCP）：Python 备份（未注册 MCP）：`data_preprocessing_openms`（`input_dir`,`output_dir`,`threads`,`mass_error_ppm`,`openms_path`）；见 `src/mcp_server/server.py`。此列表是本地接口事实，不是论文参数。

1. 先识别来源算法、数据阶段、输入形式和极性/采集前提，再核对上面的本地工具关系；排除条件或缺口满足时记录不适用/阻塞。
2. 只以具体Methods/SI定位支持当前决策。作者结果数量/趋势不能变成新任务目标；当前工具能力另以注册合同/owner证明。
3. A选定本次值后，在已支持的工具参数声明中记录 `evidence_kind`、`method_relation`、`unit`、`source`，再写入 `method_requirements` / `parameter_evidence`；合法参数名仍须核对单位和算法语义。
4. `related_method` / `alternative_method` 的数字仅供比较；`component_method` 仅支持上述子过程。未知值不补默认；运行记录才能证明实际值，不能从本卡宣称科学验证。

## Round2增量审核：2026-10-14

实际核查 `openms_author.pdf`（MDC15966/13，final accepted manuscript），覆盖论文pp1–8的平台架构、OpenMS tools and workflows、Visualization、Reproducible research、Case studies及Kenar2014参考定位。

1. C++ library/Python绑定/标准开放格式、TOPP独立工具与KNIME/Galaxy流程分别提供调用层次；平台不等于所有科学算法已在本地注册。
2. “OpenMS tools and workflows”作者稿pp5–6明确workflow记录输入文件、执行工具和每个工具参数；“Reproducible research”p6明确版本号与参数应自动保存。这是 `direct_method` 的平台文事实，相对MOA仍 `component_method`，可支持计划/来源回执决策。
3. 代谢组定量指向Kenar2014(ref33)；不得从SWATH/蛋白质组案例推导LCMS参数。本文未给当前MCP PeakPickerHiRes信噪比、mass_error_ppm、chrom_peak_snr等数值；未知保持未知。
4. 论文2.0不是当前安装OpenMS版本，未执行真实数据或验证算法等价。此前“主文不可达”缺口关闭；本轮SI教程另有范围审核，执行环境版本仍未验证。

输入/输出为标准MS格式/工具链产物；MOA的input_dir/output_dir及CSV布局是本地合同而非本文强制约定。

### OpenMS 2.0作者库SI的代谢组教学路线

同一MDC记录提供 `openms_si.pdf`（首页及页脚DOI一致），实际读取Supplementary Note2工具/格式清单、tutorial §5.2 pp39–41。SI明确centroid mzML→FeatureFinderMetabo→MapAlignerPoseClustering→FeatureLinkerUnlabeledQT→TextExporter，最终单份tab-separated定量表；不以蛋白averagine来组装小分子同位素。

| SI参数 | 教学示例值 | 与当前MCP关系 |
|---|---|---|
| chrom_fwhm | 8.0 | 论文表未列单位，当前接口未暴露该参数；不猜8分钟或秒后注入 |
| trace_termination_criterion | sample_rate | 现feature_detection_openms无此字段 |
| min/max_trace_length | 3.0 / 600.0 | 原表单位未列，接口未暴露；不混作min/max_peak_width |
| width_filtering | off | 现接口无此字段 |
| aligner max_num_peaks_considered / num_used_points | -1 / 10000 | 未暴露，保持unsupported顾问信息 |
| aligner mz_pair_max_distance | 0.005 | 此项表未列单位，不等于pairfinder20ppm |
| aligner pairfinder distance_RT max_difference | 20.0 | 当前aligner_rt_max_difference，先核owner单位再采用；SI表本身未列单位 |
| aligner pairfinder distance_MZ max_difference/unit | 20.0 / ppm | 当前aligner_mz_max_difference=20且aligner_mz_unit=ppm；不可只写20按默认Da消费 |
| linker distance_RT max_difference | 40.0 | 当前rt_max_difference；SI表未列单位，本地合同定义s |
| linker distance_MZ max_difference/unit | 20.0 / ppm | 当前mz_max_difference=20且mz_unit=ppm；当前后端不保证UnlabeledQT同版/同算法 |

全部为2016教程的 `literature_example`，而非全数据 `protocol_start`，尚无参考执行。历史 Python 接口 data_preprocessing_openms 曾仅暴露mass_error_ppm等5项，不能以一键工具填入此整套教程。未知单位/未暴露项保留缺口，不扩大代码能力。

### Round2审核绑定的实际来源字节

- `temporary_script/paper_method_knowledge/round2/sources_parameters/openms_author.pdf`；SHA-256 `2f4ba324d19d5ebea37166d9b5da224ef74532251e39550fe26f8b8b9729ac32`；范围 `final_accepted_author_manuscript`。
- `temporary_script/paper_method_knowledge/round2/sources_parameters/openms_si.pdf`；SHA-256 `a6c99c59ef35fb495e8c9dc111354be3c98e877846b7211f05c27f6439b10965`；范围 `same_repository_SI_tutorial_5_2`。

以上仅支持Round2明确范围；旧来源不足的参数不因取得附件自动晋级，全卡批准/参考执行/科学迁移仍未证明。
