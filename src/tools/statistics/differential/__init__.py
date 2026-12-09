"""03 differential：差异特征筛选独立入口。

``feature_selection.select_differential_features`` 负责 FDR + FC 规则和（有真实
VIP 时的）统计＋VIP 组合规则，输出全量背景与筛选标签。

step9 的 ``extract_differential_features_impl`` 只按 feature_id 把筛选结果映射到
MGF 谱图，**不是**筛选器；本目录不复制它的谱图提取，也不让它的输出冒充统计筛选。
"""
