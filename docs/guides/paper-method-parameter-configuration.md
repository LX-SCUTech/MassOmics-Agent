# 论文方法与工具参数配置

维护日期：2026-10-14。本文说明当前接口和维护方法，不代表已经完成真实 LC-MS 全流程、论文复现或新数据迁移验证。

论文参数不修改 MCP 的全局默认值。RAG/参数卡保存原文事实和出处，Skill 组织适用条件，A 为本次数据选择参数，B 执行并保存实际证据，C 解释差异。

## 1. 在 Skill 中声明方法条件

文件放在 `skills/<分类>/<稳定ID>/SKILL.md`。只保留一套 frontmatter；正文先写适用条件、前置输入、排除条件、来源和验证限制。单纯 Markdown 参数表是阅读材料；要形成机器可核查的参数要求，使用 YAML/JSON 代码块，顶层键为真实 MCP 名称。

参数声明支持以下字段；不是每个字段都必填：

| 字段 | 含义与约束 |
|---|---|
| `value` | 候选值；结构化声明中的可执行参数必须有此字段 |
| `requirement` | 默认 `recommended`；`required` 仍不是覆盖用户或 A 已有选择的授权 |
| `evidence_kind` | `literature_example`、`protocol_start`、`tool_default`、`inferred`、`not_reported` |
| `method_relation` | `direct_method`、`component_method`、`related_method`、`alternative_method`；也可在 frontmatter metadata 声明 |
| `source` | 人可读的具体依据，进入要求记录的 `source_detail` |
| `unit`、`source_id`、`source_locator` | 单位、来源身份和原文章节/表/SI/代码符号定位 |
| `mapping`、`validation_status` | 可选的参数映射说明和验证状态记录；填写本身不证明验证通过 |

以下示例仅演示现有接口，不引用任何论文数值，也不建议所有任务使用此配置。`workflow` 是本地适配器路线选择；`10000.0` 假设由当前数据诊断提出，应替换为本任务真实选择。

```yaml
data_preprocessing_mzmine:
  workflow:
    value: official
    evidence_kind: inferred
    method_relation: direct_method
    source: "本任务选择 official 路线；本地接口 src/mcp_server/server.py:data_preprocessing_mzmine_tool"
  ms1_noise_level:
    value: 10000.0
    evidence_kind: inferred
    method_relation: direct_method
    source: "示例占位：须由 A 填写当前噪声诊断及选择依据，不是论文原值"
  ms2_noise_level:
    evidence_kind: not_reported
    source: "示例：目标论文未报告，需另行选择"
```

`parse_skill_requirements()` 先核对注册参数名，随后区分 `supported`、`unsupported`、`not_reported`、`reference_only`、`invalid_declaration`。只有 `supported` 进入可注入参数视图；合法名称不代表参数科学合理、单位正确或原文已核实。

- `not_reported` 保留未知，不自动写入数值，也不自动补成软件默认。
- `related_method` / `alternative_method` 仅供比较，不把其中数值自动写入当前工具。frontmatter 已声明相关方法时，单个参数不能自称 `direct_method` 绕过。
- `component_method` 只应说明实际支持的子算法，不能声称验证了整个工具。
- 软件默认不是论文原值。当前 MZmine MCP 的 `ms1_noise_level` 默认是 `1000.0`；原文没有报告时，不能据此补写“论文采用1000”。

参数解析责任：[planner_extension.py](../../plan/planner_extension.py) 的 `parse_skill_requirements()`、`parse_skill_param_blocks()`；完整 Skill 加载与审核：[skill_loader.py](../../plan/skill_loader.py)。

## 2. A 生成本次计划并保留参数证据

选中 Skill 后，`inject_skill_parameters()` 将来源条件写入 `method_trace.method_requirements`。记录包含 `tool`、`parameter`、`requested_value`、`source`（Skill ID）、`source_detail`、`requirement`、`status`，并保留上述可选证据字段。匹配到步骤时还记录 `step_number`、`actual_value`、`reason`。

已明确选择的不同值会保留并标为 `deviation`，A 应填写 `decision`、`decision_reason`，说明采用、调整、替代、不适用或阻塞的理由。已有值仅标为工具默认时，可以被适用的 Skill 推荐值替换；没有来源的已有值不会擅自覆盖。

最终执行值放在 `steps[].tool_parameters`。下面是步骤中的参数片段，不是完整可执行计划；输入输出、工具选择和数据契约仍需补全：

```json
{
  "tools": ["data_preprocessing_mzmine"],
  "tool_parameters": {
    "data_preprocessing_mzmine": {
      "workflow": "official",
      "ms1_noise_level": 10000.0
    }
  },
  "parameter_evidence": [
    {
      "tool": "data_preprocessing_mzmine",
      "parameter": "ms1_noise_level",
      "value": 10000.0,
      "source_kind": "inferred",
      "source": "本任务真实诊断产物位置",
      "rationale": "示例占位：写明诊断、候选比较和选择理由"
    }
  ]
}
```

`ParameterEvidence` 的真实字段是 `tool`、`parameter`、`value`、`source_kind`、`source`、`rationale`。`source_kind` 允许 `user_provided`、`skill`、`literature`、`tool_default`、`inferred`、`unknown`；**它与 Skill 的 `evidence_kind` 不是同一枚举**，不要把 `protocol_start` 写进 `source_kind`。Skill 自动注入的证据使用 `source_kind: skill`。

迁移到新数据时，A 可以调整论文示例值；依据当前噪声、峰宽、QC、空白、对齐或验证设计说明原因。修订后的证据 `value` 必须与实际计划值一致；旧值证据不再适用时需重新提供依据，不能继续引用为“原样采用”。

计划字段责任：[schema.py](../../plan/schema.py) 的 `ParameterEvidence`、`MethodTrace` 和步骤模型；采用/偏差登记责任：[planner_extension.py](../../plan/planner_extension.py) 的 `inject_skill_parameters()`。

## 3. MCP 合同与 MZmine 路线

Skill 顶层键、步骤 `tools` 和 `tool_parameters` 应映射到注册的 MCP 工具。校验会检查未注册工具、未选中的参数工具键、参数域及输入输出等合同；参数名准入不替代完整计划校验。不得通过新增不支持字段假装实现论文方法。

MZmine 的 `workflow` 默认仍为 `legacy`。任务需要 official 的 resolver/处理路线时，必须在本次参数中明确写 `workflow: official`；仅选择 MZmine、引用协议或填写峰宽，不等于切换路线。峰持续时间 `peak_duration_min/max` 在该接口中为**分钟**，不能直接照搬 XCMS 秒单位。

注册表责任：[tool_registry.py](../../src/tool_registry.py) 的 `get_tool_registry()` 从 FastMCP 实际注册表读取参数签名；工具签名责任：[server.py](../../src/mcp_server/server.py) 的 `data_preprocessing_mzmine_tool()`；合同校验：[validate_tools.py](../../plan/validate_tools.py)；MZmine 路线实现：[MZmine.py](../../src/tools/MZmine.py)。

## 4. B 与 C 核对什么

B 不能仅把计划值重复抄成“已生效”。以 MZmine 为例，输出的 `.mzbatch` 和运行参数 JSON 区分：

| 字段 | 能证明什么 |
|---|---|
| `requested_parameters` | 调用方请求值 |
| `serialized_parameters` | 已写入 batch XML 的值 |
| `observed_parameters` | 运行日志实际打印并回读的值 |
| `parameter_audit`、`critical_mismatches` | 参数核对及关键差异 |
| `mzmine_version_requested`、`mzmine_version_from_run_log` | 请求版本与运行日志版本 |

未回读的字段保持 `unverified`；XML 已写入、进程退出码为0均不能单独证明软件确认采用全部参数。对应责任是 [MZmine.py](../../src/tools/MZmine.py) 的 `_write_batch_xml()`、`_write_run_parameters()`。

C 应区分原论文事实、本次实际观察和推断；软件替代、参数偏差、未回读项与注释等级需要如实说明。检索相关性、来源审核通过或 MCP 校验通过，都不能写成科学有效性或迁移成功。

## 5. 知识发布与当前限制

`generic_only` 下，Skill 和 RAG 需通过来源审核 manifest 的真实路径与正文 hash 准入；编辑正文后，旧审核不再支持新内容，不能只改标签放行。资源路径由 `knowledge_paths()` / `knowledge_context()` 解析，任务保存 `knowledge_policy.json`，C 读取同一记录；盲测强制通用知识并隔离应用论文/配方。

专家任务既可以使用用户显式提供的 `references`，也可以明确启用持久注册的整理方法包。注册表位于 `MOA_KNOWLEDGE_CONFIG` 指定的配置文件（默认 `data/knowledge_config.json`）的 `method_packages` 对象；注册本身不会自动启用。

下面仅是登记结构示例，`pending` 和占位 hash 不可准入，不是已批准论文：

```json
{
  "method_packages": {
    "paper-a-methods-v1": {
      "id": "paper-a-methods-v1",
      "source_id": "填写真实论文DOI或官方资源身份",
      "version": "1",
      "methods_path": "data/经审核的方法资料.md",
      "content_hash": "填写该方法文档原始字节的SHA-256",
      "review_status": "pending",
      "review_scope": "写明已核查的原文、参数和适用性范围",
      "source_locator": "真实Methods、SI表或代码位置",
      "applicability": "适用数据、实验设计及排除条件",
      "reference_executed": "unverified",
      "transfer_evaluated": "unverified"
    }
  }
}
```

`methods_path` 的相对路径以项目根目录为基准。维护者实际核对来源后才能将 `review_status` 设为 `source_checked` 并写入真实 hash；来源核查不等于参考执行或迁移验证。不得直接批准现有应用卡。

在专家任务入口设置 `MOA_ENABLED_METHOD_PACKAGES=paper-a-methods-v1`（多个 ID 逗号分隔），或由调用方对 `knowledge_context(..., enabled_method_packages=[...])` 显式传入。只加载这些 ID；未配置时为空。包缺失、未审核或正文变更会明确失败，不回退到 legacy。这里只加载已经整理的方法 Markdown/文本，不自动下载、执行论文代码或把论文结论设为目标。

任务 `knowledge_policy.json` 保存 `enabled_method_packages` 和 `method_packages`（含版本、hash及审核范围）。分阶段重规划复用原快照，不接受新环境切换包；C 校验快照文件 hash，但不将包混入通用 RAG。盲测在读取包正文前排除所有包。

责任实现：[method_packages.py](../../plan/method_packages.py)、[config.py](../../config.py)、[planner.py](../../plan/planner.py)。共享 Planner 将包作为带来源和验证范围的参考正文加入现有参考边界；不会对包正文内出现的路径自动展开文件。此机制是受控参考消费，不代表自动学会论文或已完成实验验证。通用发布仍只纳入独立整理、核实并通过通用审核的可推广证据。

维护时依次核对：来源与方法身份 → 参数名/单位映射 → 适用性与本次选择 → 计划合同 → 实际运行参数证据 → 报告解释。当前接口支持这些记录，并不等于每个工具都有完整软件回读或已完成参考执行。


## 6. 2026-10-14实质来源整理与新版本

当前通用正文/索引为 `data/paper_method_knowledge_20261014_v3/`，旧v1不变。28来源分成56实际消费片段，review manifest绑定每片段hash并附实际来源快照/代码符号；整个文件SHA256仅用于资产指纹，不能代替片段准入。

6个专家方法包实际注册在knowledge_config.json的method_packages，均默认不启用：`autotuner-methods-20261014-v1`、`credentialing-methods-20261014-v1`、`fbmn-methods-20261014-v1`、`mzmine2024-si-methods-20261014-v1`、`metaboanalyst5-si-methods-20261014-v1`、`duyun-methods-20261014-v1`。启用任一仍需明确expert选择；blind不会读取。来源批准只针对review_scope：两个SI-only包未取得主协议全文，FBMN只核对一个原GNPS作业，不扩展为所有案例参数。都匀仍是application_paper，不能混入generic_only。

来源未取得与论文未报告是两种缺口。当前参数值未知时可以用无value的not_reported声明保留本任务未知，并在source明确是未取得SI/估计结果，不能声称原论文没有报告。软件默认归tool_default，SI中的历史平台默认不能替代MOA默认。

MZmine SI特别区分RT resolver min_relative_height=0与MS2 pairing minimum relative feature height=0.25、RT与mobility两个resolver、selected_item与未选module值。XML百分比0.85与85%显示不同；参数单位以当前实现核对，不做无证据数值转换。SI的MassBank加权cosine0.6不能注入普通cosine工具。旧APIXCMS profStep、mzwid与现代参数只作为待验证映射，不通过名称相似自动赋值。


## 7. 第二批完整协议与专家文档修订

用户提供正确MZmine2024与MetaboAnalyst5协议全文，已与公开SI核对。新文档位于 `data/paper_expert_methods_20261014_v2/`，新增ID为 `autotuner-methods-20261014-v2`、`fbmn-methods-20261014-v2`、`mzmine2024-methods-20261014-v2`、`metaboanalyst5-methods-20261014-v2`、`keemun-si-methods-20261014-v1`、`white-tea-five-regions-si-methods-20261014-v1`。

前两个是新附件/官方教程有范围修订，中间两个是正确完整协议当前卡声明范围，后两个仅应用SI明确方法范围（主文仍缺）。旧ID/旧实际消费正文hash保持，已保存任务不会因此读新版本；新任务必须明确选择新ID。总12文档注册不代表默认12启用，默认仍空。泛型v3来源manifest/索引未改。

MZmine正文gapfill20%/weightedcosine0.7是协议起点，SI0.5/0.6是实验例；不同算法/阶段不能混配。同名参数科学适用性不是名称合同通过就成立。MetaboAnalyst5 Box1优化排除持续污染不从raw删除，top10%是2022平台选项不等于固定p<0.1。库版本/代码commit/未报告设置保持未知，不通过新包批准扩大本地工具能力。

旧registration skill_content_hash记录的是审查时引用卡片指纹，不要求后来可变Skill继续与之相同；准入绑定方法包自己的不可变消费正文hash。新registration绑定本次当前Skill指纹。盲测读取前排除，应用来源不能由source_checked混入generic_only；所有科学执行/迁移状态unverified。

## 用户原文补核后的使用边界（第三批）

新9份显式专家文档位于`data/paper_expert_methods_20261014_v3/`，`knowledge_config.json`共21注册、默认enabled_method_packages为空。原包ID不自动升级，调用者明确选择新ID才读取新正文；来源审核只覆盖注册review_scope，不代表SI齐全或本地算法等价。DeepMASS2026使用独立DOI与正文hash，不继承2024预印本来源。

GSEA1000次表型置换不等于fgsea nPermSimple，经验NES-FDR不等于BH；论文min15基因不自动设置代谢物min_gs。DeepMASS论文10ppm不覆盖本地内部50ppm，MCP没有暴露该字段，不可由提示声称已配置。黄山半定量/金花浓度单位与重复冲突须保留；应用参数仅用于明确专家决策，不能根据作者结果设本次目标。其余not_reported无value，tool_default/inferred需真实标注；method_requirements、parameter_evidence须连实际source_id/locator/单位及当前组件差异。generic_only和benchmark_blind保持隔离；科学验证unverified。

