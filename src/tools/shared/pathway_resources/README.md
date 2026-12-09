# Pathway resource adapters

`mapping_audit` records the exact local mapping SHA256. `validate_reactome_mapping`
checks release, requested species and digest before offline ORA. The installed
human v98 mapping uses `database_file/reactome_v98_manifest.json`; a custom mapping
requires `<mapping.tsv>.manifest.json` with `species`, `release`, and `sha256`.
`kegg_snapshot_audit` checks the installed generic KEGG snapshot against
`database_file/download_provenance.json`. These helpers never download data.

`exact_structure_identifiers`使用已安装且SHA256匹配清单的PathBank结构键与HMDB/KEGG对应表；仅按完整InChIKey27关联，多个编号保持未解决，不按名称或质量查找，不推断物种存在，不下载数据。05在04缺少对应字段时使用此来源并记录映射证据。
