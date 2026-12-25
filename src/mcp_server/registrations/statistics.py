"""03 statistics 注册：按方法文件注册独立可调用的统计方法。

分工（每个工具只包一个真实方法文件，不新增第二份算法）：

- 两组和多组检验使用已处理的矩阵。PCA 和 HCA 按 view 与 scale 处理标度。
  表格可按要求导出，超过行内上限的距离会写入步骤目录。
- 差异筛选：``select_differential_features`` 接收上游 ``input_dir`` 与已分配的
  ``output_dir``，写出全量背景、入选子集与审计。
- PLS-DA / OPLS-DA 身份适配器和折内验证会注册为明确的 R/ropls 方法；注册本身不声称
  R/ropls 已在当前环境运行。火山图/热图只读取已有统计表或矩阵并在运行目录内写图，
  不重新计算或变换数据。

``outputs_csv`` 可选：给出文件名时，结果表写入**已存在**的 ``output_dir``（已分配运行目录），
拒绝覆盖已有文件；否则结果表以 JSON 行内返回（上限见 ``_result.INLINE_TABLE_LIMIT``）。
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field

from src.mcp_server.registrations._result import (
    dataframe_from_table,
    frame_reference,
    INLINE_TABLE_LIMIT,
    resolve_run_dir,
    tool_payload,
)
from src.tools.statistics.parameter_options import FC_DEFINITIONS, LINKAGE_METHODS


def _supervised_input(input_dir, view, options):
    if {"input_dir", "output_dir", "metadata_csv", "view"} & set(options):
        raise ValueError("parameters must not repeat input_dir, output_dir, metadata_csv or view")
    if view is None:
        return input_dir
    if view not in {"linear", "scaled"}:
        raise ValueError("view must be linear or scaled")
    from src.tools.shared.artifact_resolve import resolve_feature_table_csv
    return resolve_feature_table_csv(input_dir, view=view)


def _matrix(table: Any, feature_ids: list[str], sample_ids: list[str], *, name: str):
    frame = dataframe_from_table(table, name=name)
    if not sample_ids or any(not isinstance(s, str) or not s.strip() for s in sample_ids) or len(set(sample_ids)) != len(sample_ids):
        raise ValueError("sample_ids must contain unique, nonempty real sample IDs")
    if frame.shape[0] != len(sample_ids):
        raise ValueError(
            f"{name} has {frame.shape[0]} rows but {len(sample_ids)} sample_ids were given"
        )
    if frame.shape[1] != len(feature_ids):
        raise ValueError(
            f"{name} has {frame.shape[1]} feature columns but {len(feature_ids)} feature_ids were given"
        )
    if list(frame.columns) != list(feature_ids):
        raise ValueError(
            "matrix columns must equal feature_ids in the same order (no reordering is assumed)"
        )
    return frame, sample_ids


def _emit(frame, output_dir: str | None, outputs_csv: str | None, *, name: str) -> dict[str, Any]:
    if outputs_csv is None:
        return {"table": frame}
    if output_dir is None:
        raise ValueError(f"{name}: outputs_csv requires output_dir (an allocated run directory)")
    return {"table": None, **frame_reference(frame, output_dir, outputs_csv)}


def _plot_path(output_dir: str, filename: str) -> Path:
    """Resolve one new PNG inside an already allocated run directory."""
    directory = resolve_run_dir(output_dir)
    if Path(filename).name != filename or not filename.lower().endswith(".png"):
        raise ValueError("output_png must be a plain .png filename inside output_dir")
    target = directory / filename
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"refusing to overwrite an existing output: {target}")
    return target


def register_statistics(mcp) -> None:
    """把 03 独立方法注册到给定 FastMCP 实例。"""

    @mcp.tool(
        name="statistics_univariate_two_group",
        description="""[Category: statistical_analysis]
    03 单变量两组检验：scipy Welch t（test_method=welch_t，equal_var=False）或双侧
    Mann–Whitney U（mannwhitney_u）。恰好 2 组；组数不符直接报错，不静默改成别的检验。
    输入必须是已处理矩阵（行=样本，列=特征，列序与 feature_ids 一致，全为有限值）；
    本方法不做 log、标度、中心化或填补。系数符号：Welch t 为 group2 减 group1 方向，
    Mann–Whitney U 保持 group1 在前（无方向）。padj 复用统一的 BH-FDR 实现（全部传入特征）。
    比值 FC 只在 view="linear" 时标为可证明，不在此计算。""",
    )
    async def statistics_univariate_two_group_tool(
        table: Any,
        feature_ids: list[str],
        rows: list[str],
        feature_namespace: str,
        contrast_id: str,
        sample_ids: list[str],
        view: Annotated[str, Field(json_schema_extra={"enum": ["linear", "scaled"]})],
        test_method: Annotated[str, Field(json_schema_extra={"enum": ["welch_t", "mannwhitney_u"]})] = "welch_t",
        group1: str | None = None,
        group2: str | None = None,
        fdr_method: str = "fdr_bh",
        output_dir: str | None = None,
        outputs_csv: str | None = None,
    ) -> str:
        from src.tools.statistics.univariate.two_group import run_two_group_test

        if view not in {"linear", "scaled"}:
            raise ValueError("view must be linear or scaled")
        frame, sample_ids_out = _matrix(table, feature_ids, sample_ids, name="table")
        result, meta = run_two_group_test(
            frame.to_numpy(dtype=float),
            feature_ids,
            rows=rows,
            sample_ids=sample_ids_out,
            test_method=test_method,
            group1=group1,
            group2=group2,
            feature_namespace=feature_namespace,
            contrast_id=contrast_id,
            fdr_method=fdr_method,
            linear_view=view == "linear",
        )
        return tool_payload(
            "statistics_univariate_two_group",
            _emit(result, output_dir, outputs_csv, name="statistics_univariate_two_group"),
            extra={"meta": {**meta, "view": view}},
        )

    @mcp.tool(
        name="statistics_univariate_multi_group",
        description="""[Category: statistical_analysis]
    03 单变量多组总体检验：scipy f_oneway（one_way_anova）或 scipy kruskal（kruskal_wallis）。
    需要 >=3 组且每组 >= min_group_size；观察到 2 组时直接报错，不退化成两组检验。
    输入必须是已处理矩阵（行=样本，列=特征，列序与 feature_ids 一致，全为有限值），
    本方法不做 log、标度、中心化或填补。多组方法不给方向性 FC（fc_definition=not_applicable），
    只给各组均值与样本量；padj 复用统一的 BH-FDR 实现。""",
    )
    async def statistics_univariate_multi_group_tool(
        table: Any,
        feature_ids: list[str],
        rows: list[str],
        feature_namespace: str,
        contrast_id: str,
        sample_ids: list[str],
        view: Annotated[str, Field(json_schema_extra={"enum": ["linear", "scaled"]})],
        test_method: Annotated[str, Field(json_schema_extra={"enum": ["one_way_anova", "kruskal_wallis"]})] = "one_way_anova",
        fdr_method: str = "fdr_bh",
        min_group_size: int = 2,
        output_dir: str | None = None,
        outputs_csv: str | None = None,
    ) -> str:
        from src.tools.statistics.univariate.multi_group import run_multi_group_test

        if view not in {"linear", "scaled"}:
            raise ValueError("view must be linear or scaled")
        frame, sample_ids_out = _matrix(table, feature_ids, sample_ids, name="table")
        result, meta = run_multi_group_test(
            frame.to_numpy(dtype=float),
            feature_ids,
            rows=rows,
            sample_ids=sample_ids_out,
            test_method=test_method,
            feature_namespace=feature_namespace,
            contrast_id=contrast_id,
            fdr_method=fdr_method,
            min_group_size=min_group_size,
        )
        return tool_payload(
            "statistics_univariate_multi_group",
            _emit(result, output_dir, outputs_csv, name="statistics_univariate_multi_group"),
            extra={"meta": {**meta, "view": view}},
        )

    @mcp.tool(
        name="statistics_unsupervised_pca",
        description="""[Category: statistical_analysis]
    03 无监督 PCA（sklearn PCA, svd_solver="full"，使用 unsupervised.pca._fit_pca）。
    只做 PCA：不调用任何监督模型、PLS-DA、mixOmics，也不做 HCA。
    view 必须显式声明输入视图：view="linear" 时按 scale（uv/none）在本方法内部中心化/标度；
    view="scaled" 时不得再次标度（scale 必须为 none）。不做 log，不填补缺失。
    输入必须是已处理矩阵（行=样本，列=特征，列序与 feature_ids 一致，全为有限值）。
    返回 scores / loadings / explained_variance / meta（含标度审计与 supervised_model_called=false）。""",
    )
    async def statistics_unsupervised_pca_tool(
        table: Any,
        feature_ids: list[str],
        view: Annotated[str, Field(json_schema_extra={"enum": ["linear", "scaled"]})],
        feature_namespace: str,
        sample_ids: list[str],
        n_components: int = 5,
        scale: Annotated[str, Field(json_schema_extra={"enum": ["uv", "none"]})] = "none",
        contrast_id: str = "",
        random_state: int = 123,
        output_dir: str | None = None,
        scores_csv: str | None = None,
        loadings_csv: str | None = None,
    ) -> str:
        from src.tools.statistics.unsupervised.pca import run_pca

        if view not in {"linear", "scaled"}:
            raise ValueError("view must be linear or scaled")
        frame, sample_ids_out = _matrix(table, feature_ids, sample_ids, name="table")
        result = run_pca(
            frame.to_numpy(dtype=float),
            feature_ids,
            sample_ids=sample_ids_out,
            n_components=n_components,
            view=view,
            scale=scale,
            feature_namespace=feature_namespace,
            contrast_id=contrast_id,
            random_state=random_state,
        )
        written: dict[str, Any] = {}
        if scores_csv is not None or loadings_csv is not None:
            if output_dir is None:
                raise ValueError("scores_csv/loadings_csv require output_dir (an allocated run directory)")
            resolve_run_dir(output_dir)
            if scores_csv is not None:
                written["scores"] = frame_reference(result["scores"].reset_index(), output_dir, scores_csv)
            if loadings_csv is not None:
                written["loadings"] = frame_reference(result["loadings"].reset_index(), output_dir, loadings_csv)
        return tool_payload(
            "statistics_unsupervised_pca",
            {
                "scores": None if scores_csv else result["scores"],
                "loadings": None if loadings_csv else result["loadings"],
                "explained_variance": result["explained_variance"],
                "meta": result["meta"],
                "written": written,
            },
        )

    @mcp.tool(
        name="statistics_unsupervised_hca",
        description="""[Category: statistical_analysis]
    03 无监督层次聚类（scipy linkage + fcluster）。只做 HCA：不触发 PCA 捆绑执行，
    不调用任何监督模型。observations=samples（默认）或 features；method 默认 ward
    （ward、median、centroid 只支持 euclidean）。必须在 n_clusters 与 height 中
    恰好给出一个用于显式切树，不静默选簇数。view/scale 约束同 PCA：scaled 视图不得再次标度。超过 1000 个距离时需 output_dir，写入带双方 ID 的 distances.csv。
    输入必须是已处理矩阵（行=样本，列=特征，列序与 feature_ids 一致，全为有限值），
    不做 log、不填补。""",
    )
    async def statistics_unsupervised_hca_tool(
        table: Any,
        feature_ids: list[str],
        view: Annotated[str, Field(json_schema_extra={"enum": ["linear", "scaled"]})],
        feature_namespace: str,
        sample_ids: list[str],
        scale: Annotated[str, Field(json_schema_extra={"enum": ["uv", "none"]})] = "none",
        contrast_id: str = "",
        method: Annotated[str, Field(json_schema_extra={"enum": list(LINKAGE_METHODS)})] = "ward",
        metric: str = "euclidean",
        observations: Annotated[str, Field(json_schema_extra={"enum": ["samples", "features"]})] = "samples",
        n_clusters: int | None = None,
        height: float | None = None,
        output_dir: str | None = None,
        linkage_csv: str | None = None,
        labels_csv: str | None = None,
    ) -> str:
        from src.tools.statistics.unsupervised.hca import run_hca

        if view not in {"linear", "scaled"}:
            raise ValueError("view must be linear or scaled")
        frame, sample_ids_out = _matrix(table, feature_ids, sample_ids, name="table")
        result = run_hca(
            frame.to_numpy(dtype=float),
            feature_ids,
            sample_ids=sample_ids_out,
            view=view,
            scale=scale,
            feature_namespace=feature_namespace,
            contrast_id=contrast_id,
            method=method,
            metric=metric,
            observations=observations,
            n_clusters=n_clusters,
            height=height,
        )
        written: dict[str, Any] = {}
        if linkage_csv is None and len(result["linkage"]) > INLINE_TABLE_LIMIT:
            linkage_csv = "linkage.csv"
        if labels_csv is None and len(result["labels"]) > INLINE_TABLE_LIMIT:
            labels_csv = "labels.csv"
        if linkage_csv is not None or labels_csv is not None:
            if output_dir is None:
                raise ValueError("linkage_csv/labels_csv require output_dir (an allocated run directory)")
            resolve_run_dir(output_dir)
            if linkage_csv is not None:
                written["linkage"] = frame_reference(result["linkage"], output_dir, linkage_csv)
            if labels_csv is not None:
                written["labels"] = frame_reference(result["labels"], output_dir, labels_csv)
        payload: dict[str, Any] = {
            "linkage": None if linkage_csv else result["linkage"],
            "labels": None if labels_csv else result["labels"],
            "meta": result["meta"],
            "written": written,
        }
        payload["distance_matrix_shape"] = result["distance_matrix_shape"]
        distances = result["condensed_distances"]
        if len(distances) > INLINE_TABLE_LIMIT:
            from itertools import combinations
            import pandas as pd

            ids = sample_ids_out if observations == "samples" else feature_ids
            pairs = pd.DataFrame.from_records(combinations(ids, 2), columns=["id_a", "id_b"])
            pairs["distance"] = distances
            written["condensed_distances"] = frame_reference(pairs, output_dir, "distances.csv")
        else:
            payload["condensed_distances"] = distances
        return tool_payload("statistics_unsupervised_hca", payload)

    @mcp.tool(
        name="statistics_differential_selection",
        description="""[Category: differential_feature_extraction]
    02 同时提供两张表时，外层 view 选择 linear（线性表）或 scaled（建模表）。
    03 差异特征筛选（FDR + FC 规则；selection_rule=statistics_and_vip 需要上游真实
    vip_input_dir 中的完整模型、vip_threshold 和 vip_strict）。每次运行只做一个显式比较。
    contrast_id / contrast / fc_definition / fdr_method 必须显式给出，use_fdr 必须与
    fdr_method 一致；fc_definition=log2_mean_ratio 需要线性强度源（intensity_scale 或上游声明）。
    多组 one_way_anova 必须设 use_fc_threshold=false 与 fc_definition='not_applicable'；
    不计算方向性 FC，不生成 log2fc 列。两组如使用 FC 阈值，必须明确选择适用的 FC 定义。
    只需提供启用的阈值。use_fdr 时给 padj_threshold，否则给 pvalue_threshold，启用 FC 时还须给 log2fc_threshold。
    输出全量背景（differential_selection_statistics.csv）、入选子集、上下调子集与审计；
    untestable 特征保留在背景中但从不计入入选。只做筛选，不提取 MGF 谱图。
    output_dir 必须是 src.run_directories 分配的运行目录；本次只说明 Python 函数已可调用。""",
    )
    async def statistics_differential_selection_tool(
        input_dir: str,
        output_dir: str,
        metadata_csv: str,
        contrast_id: str,
        contrast: str,
        fc_definition: Annotated[str, Field(json_schema_extra={"enum": list(FC_DEFINITIONS)})],
        fdr_method: Annotated[str, Field(json_schema_extra={"enum": ["benjamini_hochberg", "none"]})],
        use_fdr: bool,
        use_fc_threshold: bool,
        test_method: Annotated[str, Field(json_schema_extra={"enum": ["welch_t", "mannwhitney_u", "one_way_anova"]})],
        pvalue_threshold: float | None = None,
        padj_threshold: float | None = None,
        log2fc_threshold: float | None = None,
        selection_rule: Annotated[str, Field(json_schema_extra={"enum": ["statistics", "statistics_and_vip"]})] = "statistics",
        comparison_groups: list[str] | None = None,
        vip_threshold: float | None = None,
        vip_strict: bool | None = None,
        transform_method: str = "log2p1",
        intensity_scale: str = "unknown",
        input_type: str = "feature_table",
        matrix_schema: dict | None = None,
        vip_input_dir: str | None = None,
        view: Annotated[str | None, Field(json_schema_extra={"enum": ["linear", "scaled", None]})] = None,
    ) -> str:
        source = _supervised_input(input_dir, view, {}) if view is not None else input_dir
        from src.tools.statistics.differential.feature_selection import select_differential_features

        audit = select_differential_features(
            source,
            output_dir,
            metadata_csv=metadata_csv,
            contrast_id=contrast_id,
            fc_definition=fc_definition,
            fdr_method=fdr_method,
            contrast=contrast,
            test_method=test_method,
            use_fdr=use_fdr,
            use_fc_threshold=use_fc_threshold,
            pvalue_threshold=pvalue_threshold,
            padj_threshold=padj_threshold,
            log2fc_threshold=log2fc_threshold,
            selection_rule=selection_rule,
            comparison_groups=comparison_groups,
            vip_threshold=vip_threshold,
            vip_strict=vip_strict,
            transform_method=transform_method,
            intensity_scale=intensity_scale,
            input_type=input_type,
            matrix_schema=matrix_schema,
            vip_input_dir=vip_input_dir,
        )
        from src.measurement_provenance import load_feature_views

        return tool_payload("statistics_differential_selection", {
            "audit": audit, "feature_views": load_feature_views(output_dir, strict=True),
        })

    @mcp.tool(
        name="statistics_supervised_pls_da",
        description="""[Category: statistical_analysis]
    02 同时提供两张表时，外层 view 选择 linear（线性表）或 scaled（建模表），不要放入 parameters。
    03 PLS-DA：调用真实 R/ropls 适配器 run_pls_da；参数对象会由适配器逐项校验。
    支持多类别 PLS2。折内验证仅在 validation_scope='fold_preprocessing' 时启用，
    使用已有训练范围内重拟合实现。没有 R/ropls 或成功运行证据时明确失败，
    不用 Python 模型替代。注册不证明当前环境已有 R/ropls。""",
    )
    async def statistics_supervised_pls_da_tool(
        input_dir: str,
        output_dir: str,
        metadata_csv: str | None = None,
        parameters: dict[str, Any] | None = None,
        view: Annotated[str | None, Field(json_schema_extra={"enum": ["linear", "scaled", None]})] = None,
    ) -> str:
        def execute():
            resolve_run_dir(output_dir)
            options = dict(parameters or {})
            source = _supervised_input(input_dir, view, options)
            from src.tools.statistics.supervised.pls_da import run_pls_da

            result = run_pls_da(input_dir=source, output_dir=output_dir,
                                metadata_csv=metadata_csv, **options)
            from src.measurement_provenance import load_feature_views

            views = load_feature_views(output_dir, strict=True)
            if isinstance(result, dict) and views:
                result = {**result, "feature_views": views}
            return tool_payload("statistics_supervised_pls_da", result)

        return await asyncio.to_thread(execute)

    @mcp.tool(
        name="statistics_supervised_opls_da",
        description="""[Category: statistical_analysis]
    02 同时提供两张表时，外层 view 选择 linear（线性表）或 scaled（建模表），不要放入 parameters。
    03 OPLS-DA：调用真实 R/ropls OPLS-DA 适配器；只接受两组、固定矩阵和固定预测分量。
    不提供折内验证，也不接受 Python 近似模型。额外参数放入 parameters 对象并由适配器
    校验；R/ropls 运行证据缺失时明确失败。""",
    )
    async def statistics_supervised_opls_da_tool(
        input_dir: str,
        output_dir: str,
        metadata_csv: str | None = None,
        parameters: dict[str, Any] | None = None,
        view: Annotated[str | None, Field(json_schema_extra={"enum": ["linear", "scaled", None]})] = None,
    ) -> str:
        def execute():
            resolve_run_dir(output_dir)
            options = dict(parameters or {})
            source = _supervised_input(input_dir, view, options)
            from src.tools.statistics.supervised.opls_da import run_opls_da

            result = run_opls_da(input_dir=source, output_dir=output_dir,
                                metadata_csv=metadata_csv, **options)
            from src.measurement_provenance import load_feature_views

            views = load_feature_views(output_dir, strict=True)
            if isinstance(result, dict) and views:
                result = {**result, "feature_views": views}
            return tool_payload("statistics_supervised_opls_da", result)

        return await asyncio.to_thread(execute)

    @mcp.tool(
        name="statistics_validation_plsda_fold",
        description="""[Category: statistical_analysis]
    03 PLS-DA 折内验证：按 subject 切分重复测量样本，逐折重拟合预处理并调用 R/ropls。
    time_column 仅作设计记录，要求同时声明 subject_column；参数对象仅接受现有验证函数
    支持的参数。没有 R/ropls 成功运行记录时明确失败。""",
    )
    async def statistics_validation_plsda_fold_tool(
        output_dir: str,
        metadata_csv: str,
        input_dir: str | None = None,
        preprocessing_input_dir: str | None = None,
        subject_column: str | None = None,
        time_column: str | None = None,
        group_column: str = "Group",
        subject_permutation_exchangeable: bool = False,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        resolve_run_dir(output_dir)
        options = dict(parameters or {})
        explicit = {
            "output_dir", "metadata_csv", "input_dir", "preprocessing_input_dir",
            "subject_column", "time_column", "group_column",
            "subject_permutation_exchangeable",
        }
        if explicit & set(options):
            raise ValueError(f"parameters must not repeat explicit design/input fields: {sorted(explicit & set(options))}")
        from src.tools.statistics.validation.plsda_fold import run_plsda_fold_validation

        result = await asyncio.to_thread(
            run_plsda_fold_validation,
            output_dir,
            metadata_csv=metadata_csv,
            input_dir=input_dir,
            preprocessing_input_dir=preprocessing_input_dir,
            subject_column=subject_column,
            time_column=time_column,
            group_column=group_column,
            subject_permutation_exchangeable=subject_permutation_exchangeable,
            **options,
        )
        return tool_payload("statistics_validation_plsda_fold", result)

    @mcp.tool(
        name="statistics_longitudinal_two_factor_anova",
        description="""[Category: statistical_analysis]
    03 两因素 ANOVA：独立设计用 statsmodels OLS Type-II ANOVA；声明 subject 时采用平衡
    双因素组内 AnovaRM。支持两种模式：(1) 单结局长表模式（传 outcome，不传 metadata_csv）；
    (2) 宽表批量模式（省略 outcome，传宽表矩阵或 02 目录 + metadata_csv，可选 view，按项 BH-FDR）。
    不填补、不变换、不静默删样本。""",
    )
    async def statistics_longitudinal_two_factor_anova_tool(
        data: Any,
        factor_a: str,
        factor_b: str,
        feature_namespace: str,
        contrast_id: str,
        outcome: str | None = None,
        metadata_csv: str | None = None,
        view: Annotated[str | None, Field(json_schema_extra={"enum": ["linear", "scaled", None]})] = None,
        subject: str | None = None,
        covariates: list[str] | None = None,
        output_dir: str | None = None,
        outputs_csv: str | None = None,
    ) -> str:
        if outcome is not None and metadata_csv is not None:
            raise ValueError("不能同时传 outcome 和 metadata_csv：单结局长表传 outcome，宽表批量传 metadata_csv")
        if outcome is not None:
            from src.tools.statistics.longitudinal.two_factor_anova import run_two_factor_anova

            frame = dataframe_from_table(data, name="data")
            table, meta = run_two_factor_anova(
                frame, outcome=outcome, factor_a=factor_a, factor_b=factor_b,
                subject=subject, covariates=tuple(covariates or ()),
                feature_namespace=feature_namespace, contrast_id=contrast_id,
            )
            return tool_payload(
                "statistics_longitudinal_two_factor_anova",
                _emit(table, output_dir, outputs_csv, name="two-factor ANOVA"),
                extra={"meta": meta},
            )
        if not metadata_csv:
            raise ValueError("宽表批量模式必须提供 metadata_csv；单结局长表模式必须提供 outcome")

        def execute_batch():
            from src.tools.statistics.longitudinal.batch import run_two_factor_anova_batch

            source = data
            if isinstance(data, str) and (Path(data).is_dir() or view is not None):
                from src.tools.shared.artifact_resolve import resolve_feature_table_csv

                source = resolve_feature_table_csv(data, view=view)
            table, meta = run_two_factor_anova_batch(
                source, metadata_csv=metadata_csv, factor_a=factor_a, factor_b=factor_b,
                subject=subject, covariates=tuple(covariates or ()),
                feature_namespace=feature_namespace, contrast_id=contrast_id,
                output_dir=str(resolve_run_dir(output_dir)) if output_dir else None,
            )
            return tool_payload(
                "statistics_longitudinal_two_factor_anova",
                _emit(table, output_dir, outputs_csv, name="two-factor ANOVA"),
                extra={"meta": meta},
            )

        return await asyncio.to_thread(execute_batch)

    @mcp.tool(
        name="statistics_longitudinal_mixed_effects",
        description="""[Category: statistical_analysis]
    03 纵向混合效应模型：statsmodels MixedLM，受试者随机截距，固定效应含两因素交互与
    显式数值协变量。支持两种模式：(1) 单结局长表模式（传 outcome，不传 metadata_csv）；
    (2) 宽表批量模式（省略 outcome，传宽表矩阵或 02 目录 + metadata_csv，可选 view，按项 BH-FDR）。
    缺失、秩不足或未收敛时明确失败，不静默删样本或更换算法。""",
    )
    async def statistics_longitudinal_mixed_effects_tool(
        data: Any,
        factor_a: str,
        factor_b: str,
        subject: str,
        feature_namespace: str,
        contrast_id: str,
        outcome: str | None = None,
        metadata_csv: str | None = None,
        view: Annotated[str | None, Field(json_schema_extra={"enum": ["linear", "scaled", None]})] = None,
        covariates: list[str] | None = None,
        reml: bool = True,
        output_dir: str | None = None,
        outputs_csv: str | None = None,
    ) -> str:
        if outcome is not None and metadata_csv is not None:
            raise ValueError("不能同时传 outcome 和 metadata_csv：单结局长表传 outcome，宽表批量传 metadata_csv")
        if outcome is not None:
            from src.tools.statistics.longitudinal.mixed_effects import run_mixed_effects

            frame = dataframe_from_table(data, name="data")
            table, meta = run_mixed_effects(
                frame, outcome=outcome, factor_a=factor_a, factor_b=factor_b,
                subject=subject, covariates=tuple(covariates or ()),
                feature_namespace=feature_namespace, contrast_id=contrast_id, reml=reml,
            )
            return tool_payload(
                "statistics_longitudinal_mixed_effects",
                _emit(table, output_dir, outputs_csv, name="longitudinal mixed effects"),
                extra={"meta": meta},
            )
        if not metadata_csv:
            raise ValueError("宽表批量模式必须提供 metadata_csv；单结局长表模式必须提供 outcome")

        def execute_batch():
            from src.tools.statistics.longitudinal.batch import run_mixed_effects_batch

            source = data
            if isinstance(data, str) and (Path(data).is_dir() or view is not None):
                from src.tools.shared.artifact_resolve import resolve_feature_table_csv

                source = resolve_feature_table_csv(data, view=view)
            table, meta = run_mixed_effects_batch(
                source, metadata_csv=metadata_csv, factor_a=factor_a, factor_b=factor_b,
                subject=subject, covariates=tuple(covariates or ()),
                feature_namespace=feature_namespace, contrast_id=contrast_id, reml=reml,
                output_dir=str(resolve_run_dir(output_dir)) if output_dir else None,
            )
            return tool_payload(
                "statistics_longitudinal_mixed_effects",
                _emit(table, output_dir, outputs_csv, name="longitudinal mixed effects"),
                extra={"meta": meta},
            )

        return await asyncio.to_thread(execute_batch)

    @mcp.tool(
        name="statistics_visualization_volcano",
        description="""[Category: statistical_analysis]
    03 火山图：只读取已有 feature_id/log2fc/pvalue/significant 结果，不重新计算显著性。
    PNG 文件名限定在已分配 output_dir 内，拒绝覆盖已有文件；method_identity 与 contrast 必填。""",
    )
    async def statistics_visualization_volcano_tool(
        statistics_csv: str,
        output_dir: str,
        output_png: str,
        contrast: str,
        method_identity: str,
        pvalue_threshold: float,
        log2fc_threshold: float,
        expected_feature_ids: list[str] | None = None,
        title: str | None = None,
    ) -> str:
        from src.tools.statistics.visualization.plots import render_volcano

        target = _plot_path(output_dir, output_png)
        result = render_volcano(
            statistics_csv, str(target), contrast=contrast,
            method_identity=method_identity, pvalue_threshold=pvalue_threshold,
            log2fc_threshold=log2fc_threshold,
            expected_feature_ids=expected_feature_ids, title=title,
        )
        return tool_payload("statistics_visualization_volcano", result)

    @mcp.tool(
        name="statistics_visualization_heatmap",
        description="""[Category: statistical_analysis]
    03 热图：按显式 feature_ids/sample_ids 从既有矩阵选择数值直接绘图，不做二次变换。
    PNG 文件名限定在已分配 output_dir 内，拒绝覆盖已有文件；尺度、方法和比较身份必填。""",
    )
    async def statistics_visualization_heatmap_tool(
        matrix_csv: str,
        output_dir: str,
        output_png: str,
        feature_ids: list[str],
        sample_ids: list[str],
        contrast: str,
        method_identity: str,
        intensity_scale: str,
        colormap: str = "RdBu_r",
        title: str | None = None,
    ) -> str:
        from src.tools.statistics.visualization.plots import render_heatmap

        target = _plot_path(output_dir, output_png)
        result = render_heatmap(
            matrix_csv, str(target), feature_ids=feature_ids,
            sample_ids=sample_ids, contrast=contrast, method_identity=method_identity,
            intensity_scale=intensity_scale, colormap=colormap, title=title,
        )
        return tool_payload("statistics_visualization_heatmap", result)
