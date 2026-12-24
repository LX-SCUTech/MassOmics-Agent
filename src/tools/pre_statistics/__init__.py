"""02 pre_statistics：固定六步入口与其私有编排。

公共入口（契约 §3.5）：

- :func:`src.tools.pre_statistics.qc_pipeline.run_qc_pipeline`
- :func:`src.tools.pre_statistics.batch_pipeline.run_batch_pipeline`
- :func:`src.tools.pre_statistics.general_pipeline.run_general_pipeline`

步骤 1 和 2 分别调用 shared.preprocessing.imputation 和 feature_matrix。
QC 和批次校正复用 shared.preprocessing 的数值函数。步骤 6 在 UV 标度后复核 PCA 距离。
"""
from src.tools.pre_statistics.batch_pipeline import run_batch_pipeline
from src.tools.pre_statistics.qc_pipeline import run_qc_pipeline
from src.tools.pre_statistics.general_pipeline import run_general_pipeline

__all__ = ["run_qc_pipeline", "run_batch_pipeline", "run_general_pipeline"]
