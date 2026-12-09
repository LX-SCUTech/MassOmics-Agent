"""mummichog（基于 m/z 的通路活性检验）独立方法入口。

:func:`mummichog` 是 ``src.tools.pathway_enrichment._enrichment.enrichment_analysis_mummichog_impl``
的**同一函数对象**（薄导出）。

真实算法身份（以生产者实现为准）：

- 若官方 Python 包 ``mummichog`` 已安装（PATH 中的 CLI 或当前解释器可 ``-m mummichog.main``），
  优先调用官方 v2.7 CLI，并尽力解析其输出表。
- 否则使用内置官方算法等价实现 ``_mummichog_algorithm_equivalent``：
  Fisher 精确检验右尾（v2.7 起取消 EASE 修正）、从参考列表随机抽等量特征做置换零分布、
  调整 p = Berriz 秩法 ``(rank+1)/(n_perm+1)`` 或 ``modeling="gamma"``。官方无 BH-FDR。

显式前置条件与差异（生产者既有语义，本模块不改变）：

- 输入必须是统计/注释表：需 ``mz`` 与 ``pvalue`` 两列，两者都缺时抛 ``ValueError``。
- 参考列表 = 有 KEGG 映射（``kegg_id`` 列或显式 ``use_network_kegg=True`` 的质量映射）的
  特征；无任何有效 KEGG 映射时抛 ``ValueError``（缺资源显式失败）。
- ``database_file/compound_pathway.tsv`` 缺失时抛 ``FileNotFoundError``。
- ``mummichog_input.tsv`` / ``mummichog_sig_mz.txt`` 是官方 CLI 输入工件；``adducts`` 参数
  只在官方 CLI 路径生效。等价实现使用 kegg_id 注释，**没有**加合物/RT 共洗脱合并层，
  这点由生产者摘要如实记录。
- 不存在的官方 R 包 ``mummichog()`` 不会被调用。
"""

from src.tools.pathway_enrichment._enrichment import (
    enrichment_analysis_mummichog_impl as mummichog,
)

METHOD = "mummichog"

__all__ = ["mummichog", "METHOD"]
