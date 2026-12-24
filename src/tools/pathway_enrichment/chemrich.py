"""ChemRICH 风格的非公开独立入口，直接导出 _enrichment 中的实现。

本地 Python 变体使用簇级单样本 KS 检验和 BH 校正。未运行官方 R 脚本，
也未实现官方结构相似性分组，不能视为与官方 ChemRICH 完全等价。

输入必须提供有效的 pvalue。有可用类别列时直接按类别分组，无需读取 KEGG。
缺少可用类别时才依赖本地 KEGG 映射，选择成员最少的匹配通路。
有明确化合物标识列时在集合内按化合物去重，否则按特征编号计数。
摘要记录实际分组来源和计数单位。
"""

from src.tools.pathway_enrichment._enrichment import (
    enrichment_analysis_chemrich_impl as chemrich,
)

METHOD = "ChemRICH"

__all__ = ["chemrich", "METHOD"]
