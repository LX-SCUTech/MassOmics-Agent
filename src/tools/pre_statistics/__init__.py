"""02 pre_statistics：固定六步入口与其私有编排。

公共入口（契约 §3.5）：

- :func:`src.tools.pre_statistics.qc_pipeline.run_qc_pipeline`
- :func:`src.tools.pre_statistics.batch_pipeline.run_batch_pipeline`
- :func:`src.tools.pre_statistics.general_pipeline.run_general_pipeline`

算法复用：步骤 1 用 step6 的 ``fit_feature_preprocessor`` / ``transform_feature_preprocessor``，
步骤 2 用 ``preprocess_feature_matrix_impl``（total_area），步骤 3 的数学来自
``src.tools.shared.preprocessing``（由独立作者实现），步骤 6 复用 step6 的 KNN 诊断思路。
本包不新增第二套 KNN / total_area / LOWESS / 批内比例实现。详见 ``README.md``。
"""
from src.tools.pre_statistics.batch_pipeline import run_batch_pipeline
from src.tools.pre_statistics.qc_pipeline import run_qc_pipeline
from src.tools.pre_statistics.general_pipeline import run_general_pipeline

__all__ = ["run_qc_pipeline", "run_batch_pipeline", "run_general_pipeline"]
