---
name: ji-2024-deepmass2
description: >
  Ji等2024-10-15 DeepMASS预印本的MS/MS候选方法证据；核极性、输入和Spec2Vec/HNSW组件关系，训练值不自动配置当前工具。
metadata:
  source_type: tool_reference
  method_relation: component_method
  source_check: source_checked_preprint_20241015_maintext_si_gap
  contract_check: static_component_mapping_differences_checked
  reference_execution: unverified
  transfer_evaluation: unverified
  doi: "10.1101/2024.05.30.596727"
---

# DeepMASS：2024预印本修订版方法证据

## 身份与范围

用户PDF `/data3/luxiang/Documents/Papers/DeepMASS.pdf`17页，SHA256 `496b474a30fccf58a06f85daa44ec496716b06a216b9fc69c1f756a361609171`。p1题名 **DeepMASS: Unknown Compound Annotation using Semantic Similarity of Mass Spectral Language and Chemical Space Localization**；作者Hongchao Ji、Ran Du、Qinliang Dai、Meifeng Su、Yaqing Lyu、Yanchun Peng、Jianbin Yan。页眉明确 **this version posted October15,2024**，DOI `10.1101/2024.05.30.596727`，未同行评议。这是同DOI修订预印本，不能沿用旧API的v1题名/2024-06-03日期标本PDF。

`DeepMASS_V2.pdf`是Jiang等2026 Plant Communications正式论文，独立DOI `10.1016/j.xplc.2026.101976`；不是此预印本v2或2019论文。2026方法独立候选见round3报告，不以文件名混身份或反填本卡值。

## 决策与输入输出（pp2–3、11–14）

1. 输入为已有feature关联的MS/MS，先保留precursor、ion/adduct、charge、极性与isotope信息。此法不是RAW提峰、绝对定量或无MS2结构确证。作者鼓励已分配formula，按formula检索结构库；无formula时需precursor/iontype/charge/isotope推单同位素质量。错误加合物或默认positive可改变候选范围，应先解决metadata。
2. 查询和参考用同极性Spec2Vec/Word2Vec模型嵌入，HNSW取邻居；Morgan描述结构邻域，不表示功能或因果。候选必须在数据库范围内，未知或无候选不能补成已鉴定。
3. 候选与最近20结构邻居评分，保留原文公式歧义（下节）。排名是候选证据，非标准品确证；作者结果数量、成熟趋势、VIP>2不是新任务目标。
4. 论文对照用MSP并假设formula已知/同candidate库；本地MCP用MGF只是导入适配，不能由此宣称算法或模型等价。

## 参数逐项核查

| 决定 | 作者值/单位 | 定位与证据分类 |
|---|---|---|
| candidate质量窗 | 10ppm | p12Candidate retrieval：文中default为paper tool_default；p14番茄设10另为literature_example，不是MOA默认 |
| Word2Vec | dimension300、negative5、initialrate.025、epochdecay.00025、epochs30 | p11Semantic model training，训练literature_example，不是查询公开API参数 |
| 优化留出 | 10%validation，最终全训练集拟合 | p11，训练设计案例，不是独立预测证据 |
| 谱词 | 两位小数peak@200.45；loss5–200Da | p11预处理案例，loss减法方向句子歧义不猜值 |
| 清洗 | fragments少于5排除；intensity0–1；对CASMIcosine>.95排训练谱 | p11训练条件，不是普遍query过滤/匹配阈值 |
| adduct | positive M+H/M+Na/M+K/M+NH4；negative M-H/M+Cl | p11训练范围，别的adduct不因此获支持 |
| HNSW | M64、ef_construction800、Top300 | p12建索引/检索literature_example；ef_search/seed/距离metric本PDF未明确，not_reported |
| 结构评分 | Morgan、每candidate最近20邻居、式(1) | p12；radius/nBits未明确，not_reported；本地radius2非论文值 |
| 候选库 | 18来源559589unique compounds | p3Construction作者快照事实，纠正旧卡16/573444，不是当前本地规模 |
| 训练资源 | GNPS2022-06-01/NIST20/in-house，公开版不含NIST20 | p11，资源许可和模型覆盖差异，不下载训练数据 |
| 番茄上游 | MS-DIAL peakheight20000、massslice.1Da、alignmentRT.05min | p14literature_example，不是DeepMASS或XCMS参数 |
| 对照 | SIRIUS5.8.1/10ppm/heuristic300；MS-Finder3.52/.01Da/tree2 | p13alternative_method，不配置DeepMASS；2026新增CFM-ID/MetFrag不属此表 |

没有通用protocol_start数字配方。训练/建索引值不得自动注入当前工具。

## 评分与原文歧义

p12公式已视觉核：`sum(i=0..20)[1-Dice(FPc,FPn(i))]`；正文称最近20、Dice为distance、higher score更近，又称cumulative distance为score。inclusive下标与20邻居、Dice similarity/distance方向有内部歧义。保留作者式与最近20描述，不猜成21邻居或重写越大/越小算法；需锁版代码/作者说明消解。p11loss句写precursor从peak减，与通常neutral-loss语义不一致；仅保存5–200Da，不猜符号实现。

## 本地事实与组件映射

`src/mcp_server/server.py:deepmass_annotation_tool`只接受input_dir/output_dir；需differential_spectra.mgf，每谱CSV与top-candidate summary。MOA补PRECURSOR_MZ来自PEPMASS、IONMODE来自CHARGE、COMPOUND_NAME来自FEATURE_ID/TITLE；FORMULA未知不补。缺极性下层CLI可能走positive不是科学判断。

`step11_de_novo_identification.py:deepmass_annotation_impl`调用自建Docker CLI，默认标签deepmass2:test并挂载model/data；本轮未验证image/model字节。代表性本机DeepMASS源码不等于部署image证明：`core/main.py:identify_unknown`传ppm=50（覆盖candidatehelper默认10），最终.3FormulaScore+.7StructureScore；`core/annotating/structure.py`用radius2 Morgan、FingerprintSimilarity而非显式Dice、Top300/Top20、sqrt(sum(embeddingcosine×fingerprintsimilarity))再归一化。与论文式(1)不同，只能component_method，不能称完整direct_method等价。无FORMULA改变formula候选过滤，不证明所有化学空间邻居评分消失。

论文10ppm/Word2Vec/HNSW在MCP无字段，不能自动注入。A以source_id/hash/page、evidence_kind/unit/rationale连接method_requirements/parameter_evidence；unsupported留gap，not_reported无value。B未来记录实际image/code/model/library和有效参数，C区分作者事实、当前输出与派生解释。历史耗时注释未复核，不作性能承诺。

## 范围与缺口

正确2024-10-15正文Methods及本卡保留声明已核。SI TablesS1–S4未取得；v1正文未读；依赖版本/实际release或commit、模型/数据库/imagehash、公式歧义仍缺。官方README/GUI是独立版本软件证据，不能补论文未知。来源/ownerhash及定位见`temporary_script/paper_method_knowledge/round3/deepmass_review.json`。

不进入generic_only；主Agent验收注册的expert方法包仍须明确启用，benchmark_blind拒读。本轮未执行测试/main.py/LC-MS/训练/数值实验，reference_execution/transfer_evaluation保持unverified，不声称科学验证或迁移完成。
