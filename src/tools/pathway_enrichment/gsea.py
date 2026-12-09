"""GSEA（基因集富集分析）独立方法入口。

:func:`gsea` 是 ``src.tools.pathway_enrichment._enrichment.enrichment_analysis_gsea_impl``
的**同一函数对象**（薄导出）。

真实算法身份（以生产者实现为准，本文件不另写统计）：

- 首选后端：R 包 fgsea ``fgseaMultilevel``（Bioconductor 1.32.4）；R/包不可用时切换
  Python 等价实现 ``_gsea_python_fallback``（Subramanian 2005 / ``calcGseaStat`` 口径：
  加权运行和 ES、同号零分布 NES、``(1+n_extreme)/(1+n_side)`` 经验 p、BH）。
- 排序：生产者用**全部**特征行的有限 log2FC 数值降序排序（不按 p 值截取、不以显著子集
  替代完整排序）；``gsea_ranks.tsv`` 保存完整排序，供审计。
- 界：GSEA 不是 ORA，也不回退成 ORA；本模块不提供任何“GSEA 结果伪装成 ORA 表”的出口。

显式前置条件（生产者既有语义，本模块不改变）：

- 输入表必须有 ``log2FC`` 列（线性 fold change 或重要性分数不能替代）。
- 必须能得到 KEGG 化合物映射：真实 ``kegg_id`` 列，或显式 ``use_network_kegg=True`` 且
  网络可用的 m/z→KEGG 质量映射；两者都没有时抛 ``ValueError``（缺资源显式失败）。
- ``database_file/compound_pathway.tsv`` 缺失时抛 ``FileNotFoundError``。
- 通路集合由本地化合物→通路映射构造，不是官方 GMT 基因集；这点写入生产者摘要。
"""

from src.tools.pathway_enrichment._enrichment import (
    enrichment_analysis_gsea_impl as gsea,
)

METHOD = "GSEA"

__all__ = ["gsea", "METHOD"]
