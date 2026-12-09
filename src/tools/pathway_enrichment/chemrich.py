"""ChemRICH（化学相似性富集）独立方法入口。

:func:`chemrich` 是 ``src.tools.pathway_enrichment._enrichment.enrichment_analysis_chemrich_impl``
的**同一函数对象**（薄导出）。

真实算法身份（Barupal & Fiehn, Sci Rep 2017；官方仓库为 R 脚本分发，无 ``ChemRICH::ChemRICH()``
函数）：生产者以 Python 忠实实现官方脚本口径，辅助函数
``_chemrich_set_assignment`` / ``_chemrich_ks_enrich``：

- 一个化合物只属于一个集合（non-overlapping）；集合来源：输入表化学类别列优先，
  否则本地 KEGG 中最特异的通路。
- 集合大小 < ``min_cluster_size``（官方 ≥3）忽略；集合内无成员 raw p < ``pvalue_cutoff`` 时
  簇 p = 1。
- 簇级统计量 = 单样本 KS 检验 ``kstest(p, 'uniform', alternative='greater')``；
  p = 0 截为 2.2e-20；``padj`` = BH。

显式前置条件（生产者既有语义，本模块不改变）：

- 输入表需 ``pvalue`` 列；无 p 值时抛 ``ValueError``。
- 无化学类别列且无本地 KEGG 映射时，``database_file/compound_pathway.tsv`` 缺失抛
  ``FileNotFoundError``，映射为空抛 ``ValueError``；不会用演示集合替代。
- 官方化学类别 = MeSH 本体 + PubChem 指纹相似性映射；本机没有该资源，故类别直接取自
  输入表的类别列，这一差异写入生产者摘要。
"""

from src.tools.pathway_enrichment._enrichment import (
    enrichment_analysis_chemrich_impl as chemrich,
)

METHOD = "ChemRICH"

__all__ = ["chemrich", "METHOD"]
