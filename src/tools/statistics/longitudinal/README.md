# 03 longitudinal：纵向与重复测量方法

本子包提供两种独立方法，不负责读文件、填补缺失值或改变测量尺度。调用方传入一行一条
观测的 `pandas.DataFrame`，每次调用分析一个结果变量，并明确指定结果列、两个因素、特征
命名空间和比较编号。

输入表的所有列名必须唯一。结果列、两个因素列、受试者列和协变量列须各不相同。
为避免遮蔽 Patsy 的公式函数，参与设计的列若名为 `C` 或 `Q`，请先改名。未选用的同名列不受此限制。

结果列和协变量须能转换为有限实数，布尔值和复数会在转换前被拒绝。
受试者编号和两个因素的标签按列检查。不同类型的标签若会转为同一字符串，
请先核对原始身份并消除歧义。无冲突的混合标签和文本前导零可以保留。

| 文件 | 准确方法 | 设计限制 |
|---|---|---|
| `two_factor_anova.py` | 独立观测：statsmodels OLS Type-II ANOVA；重复测量：statsmodels `AnovaRM` | 重复测量时两个因素都必须是组内因素，数据须平衡，每个受试者×因素组合恰一条观测；该模式不支持协变量 |
| `mixed_effects.py` | statsmodels `MixedLM`，固定效应为两因素交互与数值协变量，随机截距按受试者分组 | 适用于组别×时间等不平衡/混合设计；至少 3 个受试者且存在重复观测，保留只有一条观测的受试者；模型不收敛或设计矩阵秩不足时失败 |
| `batch.py` | 宽表特征矩阵批量封装：逐特征复用 `run_two_factor_anova` / `run_mixed_effects`，并按模型项执行 BH-FDR（`padj`） | 仅保留 `Role == "sample"` 生物样本（允许矩阵已排除空白列）；单特征失败记入 `failed_features` 不静默丢弃；传入 `output_dir` 时写出 `longitudinal_audit.json` |

## 示例

```python
from src.tools.statistics.longitudinal import run_mixed_effects, run_two_factor_anova

anova, anova_audit = run_two_factor_anova(
    data,
    outcome="intensity",
    factor_a="treatment",
    factor_b="visit",
    subject="subject_id",  # 两个因素均为受试者内因素时使用
    feature_namespace="xcms:batch01",
    contrast_id="treatment_by_visit",
)

fixed_effects, model_audit = run_mixed_effects(
    data,
    outcome="intensity",
    factor_a="treatment",
    factor_b="visit",
    subject="subject_id",
    covariates=("age",),
    feature_namespace="xcms:batch01",
    contrast_id="treatment_by_visit",
)
```

缺失值、无穷值、空因素标签、不完整重复测量单元和不可识别的固定效应设计均明确报错；
不会静默删样本或填补。结果元数据记录使用的方法、模型公式、因素、受试者数、协变量、
缺失规则和输入数据未变换的状态。`MixedLM` 使用 BFGS 优化，返回固定效应估计、标准误、
渐近 z 检验、p 值和区间，
不把受试者随机效应解释为固定组效应。

独立设计未提供受试者编号，`n_subjects` 留空，`n_observations` 记录实际观测数。重复测量按结果列、受试者编号及两个组内因素拟合，`formula` 留空。常量结果、残差自由度不足或无效检验值会明确报错，独立设计的残差行无 F 值和 P 值属于正常情况。

测试位于 `tests/test_b_longitudinal_methods.py`。它验证接口与设计边界；真实数据的科学复核
仍需独立选择具有适当重复测量设计的数据，并检查模型残差与适用假设。

## 宽表批量模式（`batch.py`）

当上游提供 `02` 预处理目录或宽表特征矩阵（行=特征、列=样本）及 `metadata_csv` 时，可调用
`run_two_factor_anova_batch` 或 `run_mixed_effects_batch`（在 MCP 工具中省略 `outcome` 并提供 `metadata_csv`）。
程序先预检一次样本级设计合法性，再逐特征调用上述单结局实现；输出表首列增加 `feature_id` 并按模型项（`effect` 或 `term`）计算 BH-FDR `padj`。
