"""mummichog（基于 m/z 的通路活性检验）独立方法入口。

:func:`mummichog` 是 ``src.tools.pathway_enrichment._enrichment.enrichment_analysis_mummichog_impl``
的**同一函数对象**（薄导出）。

真实算法身份（以生产者实现为准）：

- 若官方 Python 包 ``mummichog`` 已安装（PATH 中的 CLI 或当前解释器可 ``-m mummichog.main``），
  调用官方 v2.7 CLI，只读取本次唯一的官方主表，调用或解析失败直接报错。
- 否则使用内置统计实现 ``_mummichog_algorithm_equivalent``：
  Fisher 精确检验右尾（v2.7 起取消 EASE 修正）、从参考列表随机抽等量特征做置换零分布、
  调整 p = Berriz 秩法 ``(rank+1)/(n_perm+1)`` 或 ``modeling="gamma"``。官方无 BH-FDR。

显式前置条件与差异（生产者既有语义，本模块不改变）：

- 输入必须是统计/注释表：需 ``mz`` 与 ``pvalue`` 两列，任一缺失时抛 ``ValueError``。
- 两条路线均按原始 P 值筛选。官方 CLI 还要求保留时间和统计量，缺列直接报错。
  ``mummichog_input.tsv`` 按官方顺序输入，``mummichog_sig_mz.txt`` 只记录入选 m/z。
- 内置实现需要本地 kegg_id 或 kegg 及 ``database_file/compound_pathway.tsv``，不在线补全。
  内置输入表只保留实际提供的观测列，不补零，不做加合物或 RT 合并。``adducts`` 仅官方生效。
- 全背景入选时摘要标记退化，禁止据此判显著。
- 不存在的官方 R 包 ``mummichog()`` 不会被调用。
"""

from src.tools.pathway_enrichment._enrichment import (
    enrichment_analysis_mummichog_impl as mummichog,
)

METHOD = "mummichog"

__all__ = ["mummichog", "METHOD"]
