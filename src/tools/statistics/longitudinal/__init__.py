"""03 纵向统计方法：两因素方差分析与受试者随机截距混合模型。"""

from .mixed_effects import run_mixed_effects
from .two_factor_anova import run_two_factor_anova

__all__ = ["run_mixed_effects", "run_two_factor_anova"]
