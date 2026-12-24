"""ORA（over-representation analysis，超几何上尾检验）独立方法入口。

所有函数对象都**直接**取自生产者模块（薄导出），没有第二份算法：

- :func:`metaboanalyst_ora` → ``step13.enrichment_analysis_metaboanalyst_impl``
  （Python 超几何上尾 ORA；官方 MetaboAnalyst ``CalculateHyperScore`` 口径，Holm + BH-FDR）
- :func:`kegg_ora` → ``step14.pathway_analysis_kegg_impl``
  （clusterProfiler ``enricher``，化合物→KEGG 通路；R 核心）
- :func:`hmdb_ora` → ``step14.pathway_analysis_hmdb_impl``（R ``enricher``）
- :func:`reactome_ora` → ``step14.pathway_analysis_reactome_impl``（官方在线服务或明确选择的离线 ORA）
- :func:`biocyc_ora` → ``step14.pathway_analysis_biocyc_impl``（R ``enricher``）

统计背景：

- ``metaboanalyst_ora``：可选 ``observed_universe``；提供时背景 = 该集合与本地已映射 KEGG
  化合物的交集，查询 = ``pvalue < pvalue_cutoff`` 的显著特征 kegg_id 与该背景的交集；
  通路成员也限制在该背景，期望数和超几何分母按该背景计算。未提供时保持所选通路库
  （按 ``min_gs``/``max_gs`` 过滤）的化合物全集背景。
  自定义背景是本地 MetaboAnalyst-style 计算扩展；该计算不声称与官方远程服务的库计数完全等同。
- ``kegg_ora`` / ``hmdb_ora`` / ``reactome_ora``（离线）/ ``biocyc_ora``：接受
  ``observed_universe`` 化合物 ID 列表，统计背景为该列表与 TERM2GENE 化合物的交集，
  查询集同样限制在背景内，并在摘要中写入背景模式和数量。未提供时使用 TERM2GENE 全集。
- 在线 Reactome Analysis Service 使用其官方资源库作背景。传入 ``observed_universe`` 时，
  Reactome 跳过在线服务并改用离线 ORA。

资源缺失在计算前明确抛出 FileNotFoundError / RuntimeError；真实无命中仍可写出带表头的零行结果。
"""

from src.tools.pathway_enrichment._enrichment import (
    enrichment_analysis_metaboanalyst_impl as metaboanalyst_ora,
)
from src.tools.pathway_enrichment._database_ora import (
    pathway_analysis_biocyc_impl as biocyc_ora,
    pathway_analysis_hmdb_impl as hmdb_ora,
    pathway_analysis_kegg_impl as kegg_ora,
    pathway_analysis_reactome_impl as reactome_ora,
)

METHOD = "ORA"

__all__ = ["metaboanalyst_ora", "kegg_ora", "hmdb_ora", "reactome_ora", "biocyc_ora", "METHOD"]
