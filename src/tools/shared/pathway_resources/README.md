# 通路资源与名称表

## 本地映射与来源

- `mapping_audit` 记录实际读取的映射文件路径和 SHA-256。`kegg_snapshot_audit` 使用同目录的 `download_provenance.json` 核对默认 KEGG 映射。
- 离线 Reactome ORA 通过 `validate_reactome_mapping` 核对请求物种、清单版本和 SHA-256。默认的 `database_file/reactome_pathway.tsv` 配套 `reactome_v98_manifest.json`，要求 Homo sapiens 和版本 98。自备映射使用 `<mapping.tsv>.manifest.json`，由清单声明 `species`、`release` 和 `sha256`。摘要按实际物种和版本记录。
- 以上函数只读本地文件，不下载资源。映射身份或摘要校验失败时停止使用该资源。

## 精确结构对应

双输入分析需要补充候选编号时，`exact_structure_identifiers` 使用完整 InChIKey27 查找对应的 HMDB 和 KEGG 编号。默认读取 `database_file/identifier_mapping_manifest.json`，核验 `hmdb_compound_key.tsv` 和 `hmdb_kegg_cross.tsv` 的 SHA-256。没有默认清单时记录资源不可用。KEGG ORA 也可成对指定 `local_compound_key_tsv`、`local_kegg_cross_tsv`，记录实际文件路径和摘要。

两条路线共用无表头 TSV 解析规则。第一份表依次为 HMDB 编号、完整 InChIKey、SMILES，第二份表依次为 KEGG 化合物编号和 HMDB 编号。缺失结构键的记录不参与补充，数量见 `n_missing_structure_keys`。列数或非空编号格式错误会报告文件与行号。

同时核对两个方向的对应关系，包括未出现在当前样本中的结构。存在歧义的结构不返回推断编号，详情见 `ambiguous_structures`。不按名称、质量或 SMILES 推测身份，也不据此认定物种中存在该化合物。

## KEGG 名称与别名

`names.py` 共用本目录的两份名称表。Agent B 的 KEGG ORA 在没有配套通路名称文件时使用 `kegg_pathway_names.tsv` 提供结果描述。Agent C 与网页使用通路名称和 `kegg_compound_names.tsv` 的化合物别名，网页还用词表检查报告中的名称。名称和别名不决定化合物身份、通路成员或统计显著性。

名称表由 `web_frontend/backend/agent_c/knowledge/build_kegg_tables.py` 更新。文件变化后再次读取会刷新缓存。损坏行和重复编号会告警，重复且同名的记录合并，名称冲突时排除该编号的名称。缺少可用名称时保留编号，其他有效行仍可使用。
