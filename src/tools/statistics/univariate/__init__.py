"""单变量检验方法（univariate）。

- ``two_group``  : Welch t / Mann–Whitney U（恰好 2 组）
- ``multi_group``: 单因素 ANOVA / Kruskal–Wallis（>=3 组）

本 ``__init__`` 不导入方法模块，避免导入包时附带加载 scipy 检验或任何综合入口。
"""
