"""03 differential：差异特征筛选独立入口。

``feature_selection.select_differential_features`` 负责 FDR + FC 规则和（有真实
VIP 时的）统计＋VIP 组合规则，输出全量背景与筛选标签。

差异特征表与 MGF 谱图的鉴定交接由
``shared.artifact_resolve.materialize_identification_dir`` 负责。
"""
