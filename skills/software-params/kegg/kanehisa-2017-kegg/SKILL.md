---
name: kanehisa-2017-kegg
kind: workflow_reference
description: KEGG 化合物、功能与通路标识的对应关系。
tools:
  - pathway_enrichment_ora
  - pathway_enrichment_gsea
  - pathway_enrichment_mummichog
  - pathway_enrichment_topology
  - pathway_enrichment_network
metadata:
  source_type: tool_reference
  source_check: primary_text_partial
  doi: "10.1093/nar/gkw1092"
---

# KEGG 化合物、功能与通路标识的对应关系

KEGG COMPOUND 的 C 编号表示化合物，KO 的 K 编号表示功能直系同源组，map 编号表示参考通路。做代谢物分析时，应核对化合物与目标物种通路的对应关系。保留未映射和多义候选，避免重复计数。

有筛选集和可映射背景时可考虑 `pathway_enrichment_ora`，有完整变化排序时可考虑 `pathway_enrichment_gsea`。`pathway_enrichment_mummichog` 的本地实现也使用 KEGG 映射。B 根据输入与真实资源选择具体路线。

若研究茶树反应关系，可参考 `pathway_enrichment_topology` 或 `pathway_enrichment_network`。当前实现需要对应通路的 KGML、资源清单和可核对的 ChEBI 映射，普通通路成员表不提供这些反应关系。

Kanehisa 等，2017，DOI 10.1093/nar/gkw1092。[研究设置与证据](evidence.md)
