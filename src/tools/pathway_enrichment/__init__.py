"""05 pathway_enrichment：多种通路富集分析方法的独立入口。

ORA、GSEA、mummichog、ChemRICH 方法文件提供薄导出：函数对象直接取自生产者模块（当前为
``src.tools.pathway_enrichment._enrichment`` 与 ``src.tools.pathway_enrichment._database_ora``），
不复制算法、不包装签名。因此 ``ora.kegg_ora is _database_ora.pathway_analysis_kegg_impl``
为 ``True``，签名、默认值与 docstring 都以生产者为准。

方法文件（按需显式导入，不在包导入时聚合符号）：

- ``ora.py``：ORA（超几何上尾）。MetaboAnalyst 等价 ORA（Python）；
  四库离线共用 R ``clusterProfiler::enricher``，Reactome 另支持在线服务。
- ``gsea.py``：GSEA。``enrichment_analysis_gsea_impl``（R fgsea，缺失时 Python 等价）。
- ``mummichog.py``：mummichog。``enrichment_analysis_mummichog_impl``
  （官方 Python 包优先，否则 FET + 置换秩/gamma 等价实现）。
- ``chemrich.py``：非公开 ChemRICH 风格入口（Python 簇级单样本 KS 变体）。
- ``topology.py``：固定 Reactome SBML 或茶树 KEGG KGML 的精确 ChEBI 有向投影、介数中心度及显式定义的 impact。
- ``network.py``：固定 Reactome SBML 或茶树 KEGG KGML species/reaction 有向二部图；共享 ``_reaction_graph`` 解析器。

边界说明（写入本包 README）：

- GSEA 与 ORA 是两个独立入口，任一方不能静默改用另一方；GSEA 使用全部特征的数值分数
  排序，不按显著性子集替换排序。
- 拓扑与网络要求显式 species/pathway_id/archive_path/manifest_path 和通过 SHA256 校验的资源。
  支持 Reactome SBML 和茶树 KEGG KGML。前者仅用物种自身 bqbiol:is 精确身份，
  后者通过配套交叉引用表投影到唯一 ChEBI。模型方向不代表样本实际通量。
- GSEA 缺少 Rscript 或 fgsea 时允许切换到 Python 等价实现，并记录实际后端。
  其他 R 执行错误直接报错。缺少必要数据库资源时不使用演示数据替代。

典型用法：

.. code-block:: python

    from src.tools.pathway_enrichment import ora, gsea
    ora.kegg_ora(input_dir, output_dir, compound_pathway_tsv=...)
    gsea.gsea(input_dir, output_dir, use_network_kegg=False)
"""

__all__ = ["ora", "gsea", "mummichog", "chemrich", "topology", "network"]
