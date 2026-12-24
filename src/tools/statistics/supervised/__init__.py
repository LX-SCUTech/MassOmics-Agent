"""监督统计的正式入口为 pls_da.run_pls_da 和 opls_da.run_opls_da。

_ropls.run_ropls_plsda 是 PLS-DA 的内部 R/ropls 后端，支持折内预处理验证。
OPLS-DA 限定两组和固定矩阵。两个入口共享差异统计与执行证据核验。
"""
