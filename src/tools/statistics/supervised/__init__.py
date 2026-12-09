"""03 supervised 方法入口：PLS-DA 与 OPLS-DA 的身份适配器。

这里**没有**任何数值算法。两个入口都只接受现有实现 :

- :func:`src.tools.ropls_plsda.run_ropls_plsda` —— 真实 R/ropls 多响应 PLS2；
- :func:`src.tools.step8_statistical_analysis.statistical_analysis_simca_impl`
  —— 既有 ropls 入口（``model_type`` 解析到 PLS-DA 或 OPLS-DA）。

适配器只做四件事：校验并固定方法身份（含后端身份）、在调用前写出计划与拒绝
理由、把请求原样转给既有实现（不改变其默认值/输出）、把真实结果与后端执行证据
写成方法审计。adapter 不重复实现拟合、VIP、单变量检验或交叉验证。

限制（与既有实现一致，不在此放宽或伪造）:

- OPLS-DA 没有折内 validation 支持：``validation_scope`` 只能是 ``"fixed_matrix"``，
  ``component_selection`` 只能是 ``"fixed"``，``group_mapping``/``max_components``
  等设计控制不可用。真实折内验证属于 :mod:`src.tools.plsda_validation`（validation
  独立验证作者），必须用 PLS-DA 身份运行；adapter 不把 OPLS 包装成“折内验证”。
- PLS-DA 的 ``validation_scope="fold_preprocessing"`` 直接沿用
  ``run_ropls_plsda`` 的真实实现，adapter 不复制任何 fold 逻辑。
- R 后端是否真实执行由输出目录中的 ``ropls_plsda.log`` 与
  ``ropls_runtime_info.txt`` 判定；缺少证据时审计记为 ``unverified``，不推断成功。
"""
