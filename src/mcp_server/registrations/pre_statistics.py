"""02 pre_statistics 注册：三个固定六步入口。

本文件只注册实现，不复制六步流程，也不创建运行目录。

``output_dir`` 必须指向调用方已创建的空目录。目录缺失、非空或目标为文件、符号链接时直接报错，不另选位置。

本模块接受外部传入的 ``mcp`` 实例，不导入 ``server``，因此不存在注册→服务器循环依赖。
"""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import Field

from src.mcp_server.registrations._result import tool_payload


def register_pre_statistics(mcp) -> None:
    """把 02 固定六步入口注册到给定 FastMCP 实例。"""

    @mcp.tool(
        name="pre_statistics_qc_pipeline",
        description="""[Category: statistical_analysis]
    02 六步预处理入口 A（recipe=qc_rlsc_v1）：过滤与 KNN 填补 → total_area 归一化 →
    QC-RLSC（log 域 LOWESS 工程变体）→ 唯一一次 log2 → UV/Auto 标度化 → PCA 距离异常复核。
    六步顺序固定、每步只用一个方法；任一步非 success 时不发布消费者视图。
    需完整单批列或执行器绑定的用户单批声明。逐特征核验检测和留出预测，证据不足时保留基准，整体未改善时不发布。
    QC < 3、无可靠进样序、QC 未覆盖首尾、多批次会阻断。无显式顺序时可核验上游采集时间。拟合 QC 的低 RSD 不能证明校正有效。
    input_dir 必须是上游特征表目录/文件且不能是另一次 02 的输出；
    空白只参与背景比过滤（默认开启，阈值 2.0）。没有空白时记录未执行。
    output_dir 必须指向调用方已创建的空目录。目录缺失、非空或目标为文件、符号链接时直接报错，不另选位置。
    本工具只说明 Python 函数已可调用，不声明外部后端已实际执行。""",
    )
    async def pre_statistics_qc_pipeline_tool(
        input_dir: str,
        output_dir: str,
        metadata_csv: str,
        contrast_id: str,
        recipe: str = "qc_rlsc_v1",
        presence_basis: str = "legacy_finite",
        missing_value_basis: str | None = None,
        zero_policy: str = "error",
        scaling: str = "uv",
        qc_rlsc_frac: float = 0.67,
        qc_rlsc_it: int = 3,
        injection_order_column: str | None = None,
        presence_filter: bool = True,
        min_presence: float = 0.8,
        presence_scope: str = "all_samples",
        knn_neighbors: int = 5,
        missing_value_policy: str = "preserve_zero",
        exclude_constant_features: bool = False,
        batch_column: str | None = None,
        single_batch_declaration: dict[str, Any] | None = None,
        role_column: str | None = None,
        pca_n_components: int = 2,
        background_ratio_filter: Annotated[bool, Field(strict=True)] = True,
        blank_ratio_threshold: Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)] = 2.0,
    ) -> str:
        from src.tools.pre_statistics.qc_pipeline import run_qc_pipeline

        result = run_qc_pipeline(
            input_dir,
            output_dir,
            metadata_csv=metadata_csv,
            recipe=recipe,
            presence_basis=presence_basis,
            missing_value_basis=missing_value_basis,
            zero_policy=zero_policy,
            scaling=scaling,
            qc_rlsc_frac=qc_rlsc_frac,
            qc_rlsc_it=qc_rlsc_it,
            contrast_id=contrast_id,
            injection_order_column=injection_order_column,
            presence_filter=presence_filter,
            min_presence=min_presence,
            presence_scope=presence_scope,
            knn_neighbors=knn_neighbors,
            missing_value_policy=missing_value_policy,
            exclude_constant_features=exclude_constant_features,
            batch_column=batch_column, single_batch_declaration=single_batch_declaration,
            role_column=role_column,
            pca_n_components=pca_n_components,
            background_ratio_filter=background_ratio_filter,
            blank_ratio_threshold=blank_ratio_threshold,
        )
        return tool_payload(
            "pre_statistics_qc_pipeline",
            _narrow_pipeline_result(result),
            extra={"recipe_identity": "qc_rlsc_v1", "external_runtime": "python_only"},
        )

    @mcp.tool(
        name="pre_statistics_general_pipeline",
        description="""[Category: statistical_analysis]
    02 六步通用预处理（recipe=general_v1）：过滤与 KNN 填补 → total_area 归一化 →
    明确不执行漂移/批次校正 → 唯一一次 log2 → UV/Auto 标度化 → PCA 距离异常复核。
    不要求 QC、进样序或批次；仍要求 metadata 明确标识 biological/QC/blank 角色。
    六步全部成功才发布线性表、模型表和视图元数据，并记录未执行两类校正。
    空白只参与背景比过滤（默认开启，阈值 2.0）。没有空白时记录未执行。
    output_dir 必须指向调用方已创建的空目录。目录缺失、非空或目标为文件、符号链接时直接报错，不另选位置。""",
    )
    async def pre_statistics_general_pipeline_tool(
        input_dir: str,
        output_dir: str,
        metadata_csv: str,
        contrast_id: str,
        presence_basis: str = "legacy_finite",
        missing_value_basis: str | None = None,
        zero_policy: str = "error",
        scaling: str = "uv",
        presence_filter: bool = True,
        min_presence: float = 0.8,
        presence_scope: str = "all_samples",
        knn_neighbors: int = 5,
        missing_value_policy: str = "preserve_zero",
        exclude_constant_features: bool = False,
        role_column: str | None = None,
        pca_n_components: int = 2,
        background_ratio_filter: Annotated[bool, Field(strict=True)] = True,
        blank_ratio_threshold: Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)] = 2.0,
    ) -> str:
        from src.tools.pre_statistics.general_pipeline import run_general_pipeline

        result = run_general_pipeline(
            input_dir, output_dir, metadata_csv=metadata_csv, contrast_id=contrast_id,
            presence_basis=presence_basis, missing_value_basis=missing_value_basis,
            zero_policy=zero_policy, scaling=scaling, presence_filter=presence_filter,
            min_presence=min_presence, presence_scope=presence_scope,
            knn_neighbors=knn_neighbors, missing_value_policy=missing_value_policy,
            exclude_constant_features=exclude_constant_features, role_column=role_column,
            pca_n_components=pca_n_components,
            background_ratio_filter=background_ratio_filter,
            blank_ratio_threshold=blank_ratio_threshold,
        )
        return tool_payload(
            "pre_statistics_general_pipeline", _narrow_pipeline_result(result),
            extra={"recipe_identity": "general_v1", "external_runtime": "python_only"},
        )

    @mcp.tool(
        name="pre_statistics_batch_pipeline",
        description="""[Category: statistical_analysis]
    02 六步预处理入口 B（recipe=batch_ratio_v1）：过滤与 KNN 填补 → total_area 归一化 →
    批内正峰中位数比例校正 → 唯一一次 log2 → UV/Auto 标度化 → PCA 距离异常复核。
    第 3 步需要 batch_column、可核验的 batch_effect_evidence；multiplicative 还需要
    group_column 以核验批次与分组不完全混杂。batch_effect_assumption="none_declared" 时
    第 3 步 not_applicable，整体不冒充六步成功。缺批次/混杂 → blocked。
    空白只参与背景比过滤（默认开启，阈值 2.0）。没有空白时记录未执行。
    output_dir 必须指向调用方已创建的空目录。目录缺失、非空或目标为文件、符号链接时直接报错，不另选位置。
    本工具只说明 Python 函数已可调用，不声明外部后端已实际执行。""",
    )
    async def pre_statistics_batch_pipeline_tool(
        input_dir: str,
        output_dir: str,
        metadata_csv: str,
        contrast_id: str,
        batch_column: str,
        batch_effect_assumption: Annotated[str, Field(json_schema_extra={"enum": ["multiplicative", "none_declared"]})],
        batch_effect_evidence: str,
        recipe: str = "batch_ratio_v1",
        group_column: str | None = None,
        presence_basis: str = "legacy_finite",
        missing_value_basis: str | None = None,
        zero_policy: str = "error",
        scaling: str = "uv",
        presence_filter: bool = True,
        min_presence: float = 0.8,
        presence_scope: str = "all_samples",
        knn_neighbors: int = 5,
        missing_value_policy: str = "preserve_zero",
        exclude_constant_features: bool = False,
        role_column: str | None = None,
        pca_n_components: int = 2,
        background_ratio_filter: Annotated[bool, Field(strict=True)] = True,
        blank_ratio_threshold: Annotated[float, Field(strict=True, gt=0, allow_inf_nan=False)] = 2.0,
    ) -> str:
        from src.tools.pre_statistics.batch_pipeline import run_batch_pipeline

        result = run_batch_pipeline(
            input_dir,
            output_dir,
            metadata_csv=metadata_csv,
            recipe=recipe,
            presence_basis=presence_basis,
            missing_value_basis=missing_value_basis,
            zero_policy=zero_policy,
            scaling=scaling,
            batch_column=batch_column,
            group_column=group_column,
            batch_effect_assumption=batch_effect_assumption,
            batch_effect_evidence=batch_effect_evidence,
            contrast_id=contrast_id,
            presence_filter=presence_filter,
            min_presence=min_presence,
            presence_scope=presence_scope,
            knn_neighbors=knn_neighbors,
            missing_value_policy=missing_value_policy,
            exclude_constant_features=exclude_constant_features,
            role_column=role_column,
            pca_n_components=pca_n_components,
            background_ratio_filter=background_ratio_filter,
            blank_ratio_threshold=blank_ratio_threshold,
        )
        return tool_payload(
            "pre_statistics_batch_pipeline",
            _narrow_pipeline_result(result),
            extra={"recipe_identity": "batch_ratio_v1", "external_runtime": "python_only"},
        )


def _narrow_pipeline_result(result: Any) -> Any:
    """原样返回生产者结果；仅在缺少 ``status`` 键时抛错，避免把未知形状当成功。"""
    if not isinstance(result, dict) or "status" not in result:
        raise TypeError("02 pre_statistics pipeline must return a dict containing 'status'")
    return result
