"""05 pathway_enrichment：多种通路富集分析方法的独立入口。

ORA、GSEA、mummichog、ChemRICH 方法文件提供薄导出：函数对象直接取自生产者模块（当前为
``src.tools.pathway_enrichment._enrichment`` 与 ``src.tools.pathway_enrichment._database_ora``），
不复制算法、不包装签名。因此 ``ora.kegg_ora is step14.pathway_analysis_kegg_impl``
为 ``True``，签名、默认值与 docstring 都以生产者为准，旧根目录入口继续可用。

方法文件（按需显式导入，不在包导入时聚合符号）：

- ``ora.py``：ORA（超几何上尾）。MetaboAnalyst 等价 ORA（Python）；
  KEGG / HMDB / Reactome / BioCyc（R ``clusterProfiler::enricher``）。
- ``gsea.py``：GSEA。``enrichment_analysis_gsea_impl``（R fgsea，缺失时 Python 等价）。
- ``mummichog.py``：mummichog。``enrichment_analysis_mummichog_impl``
  （官方 Python 包优先，否则 FET + 置换秩/gamma 等价实现）。
- ``chemrich.py``：ChemRICH。``enrichment_analysis_chemrich_impl``（簇级单样本 KS）。
- ``topology.py``：固定 Reactome SBML 精确 ChEBI 有向投影、介数中心度及显式定义的 impact。
- ``network.py``：固定 Reactome SBML species/reaction 有向二部图；共享 ``_reaction_graph`` 解析器。

边界说明（写入本包 README）：

- GSEA 与 ORA 是两个独立入口，任一方不能静默改用另一方；GSEA 使用全部特征的数值分数
  排序，不按显著性子集替换排序。
- 拓扑与网络要求显式 species/pathway_id/archive_path/manifest_path、通过 SHA256 校验的
  固定 Reactome SBML 资源，以及完整观测 CSV 的 feature_id/chebi_id/is_hit。
  仅使用物种自身 bqbiol:is 精确身份；hasPart 不建立身份。模型方向不代表样本实际 flux。
- 缺失的数据库资源、R 包或外部软件一律显式报错（生产者原有语义），不以演示数据替代。

典型用法：

.. code-block:: python

    from src.tools.pathway_enrichment import ora, gsea
    ora.kegg_ora(input_dir, output_dir, compound_pathway_tsv=...)          # == step14.pathway_analysis_kegg_impl
    gsea.gsea(input_dir, output_dir, use_network_kegg=False)             # == step13.enrichment_analysis_gsea_impl
"""

__all__ = ["ora", "gsea", "mummichog", "chemrich", "topology", "network"]

#: 方法文件 → 权威生产者模块。
METHOD_MODULES = {
    "ora": "src.tools.pathway_enrichment._database_ora",
    "gsea": "src.tools.pathway_enrichment._enrichment",
    "mummichog": "src.tools.pathway_enrichment._enrichment",
    "chemrich": "src.tools.pathway_enrichment._enrichment",
    "topology": "src.tools.pathway_enrichment._reaction_graph",
    "network": "src.tools.pathway_enrichment._reaction_graph",
}
