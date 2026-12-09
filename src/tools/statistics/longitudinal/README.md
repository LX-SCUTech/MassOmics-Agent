# 03 longitudinal：纵向与重复测量方法

本子包提供两种独立方法，不负责读文件、填补缺失值或改变测量尺度。调用方传入一行一条
观测的 `pandas.DataFrame`，每次调用分析一个结果变量，并明确指定结果列、两个因素、特征
命名空间和比较编号。

| 文件 | 准确方法 | 设计限制 |
|---|---|---|
| `two_factor_anova.py` | 独立观测：statsmodels OLS Type-II ANOVA；重复测量：statsmodels `AnovaRM` | 重复测量时两个因素都必须是组内因素，数据须平衡，每个受试者×因素组合恰一条观测；该模式不支持协变量 |
| `mixed_effects.py` | statsmodels `MixedLM`，固定效应为两因素交互与数值协变量，随机截距按受试者分组 | 适用于组别×时间等不平衡/混合设计；至少 3 个受试者且每人至少 2 条观测；模型不收敛或设计矩阵秩不足时失败 |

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

测试位于 `tests/test_b_longitudinal_methods.py`。它验证接口与设计边界；真实数据的科学复核
仍需独立选择具有适当重复测量设计的数据，并检查模型残差与适用假设。
