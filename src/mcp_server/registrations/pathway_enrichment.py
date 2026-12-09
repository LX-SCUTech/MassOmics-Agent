"""05 pathway_enrichment 注册：富集与真实反应图的独立方法入口。

每个工具只调用本包方法文件中的一个真实入口，且这些入口都是生产者函数的同一对象
（薄导出，不复制算法）：

- ``src.tools.pathway_enrichment.ora.metaboanalyst_ora``
  ``is src.tools.step13_enrichment_analysis.enrichment_analysis_metaboanalyst_impl``
- ``src.tools.pathway_enrichment.gsea.gsea``
  ``is src.tools.step13_enrichment_analysis.enrichment_analysis_gsea_impl``
- ``src.tools.pathway_enrichment.mummichog.mummichog``
  ``is src.tools.step13_enrichment_analysis.enrichment_analysis_mummichog_impl``
- ``src.tools.pathway_enrichment.chemrich.chemrich``
  ``is src.tools.step13_enrichment_analysis.enrichment_analysis_chemrich_impl``

``topology.py`` / ``network.py`` 仅消费经过物种与摘要校验的固定 SBML 反应资源；
分别输出声明投影上的中心性/impact 和有向二部网络，不生成富集 p 值。

参数通过 ``parameters`` 原样转发给生产者，关键字名与默认值以生产者为准（例如 GSEA 的
``use_network_kegg``、mummichog 的 ``adducts``）。需要 ``output_dir`` 的方法要求它是
``src.run_directories`` 已分配的运行目录。

这些方法多数需要 R/外部 Python 包或 ``database_file`` 资源；缺失时生产者按其既有语义
抛错或写“空结果 + 原因”。注册本身**不**声明外部运行时已可用。
"""

from __future__ import annotations

from typing import Any

from src.mcp_server.registrations._result import tool_payload


def _read_summary(output_dir: str, filenames: tuple[str, ...]) -> dict[str, Any]:
    """尽力读取生产者写下的文本摘要（只读、不推断成功）。"""
    import json
    from pathlib import Path

    summaries: dict[str, Any] = {}
    for name in filenames:
        path = Path(output_dir) / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if name.endswith(".json"):
            try:
                summaries[name] = json.loads(text)
                continue
            except ValueError:
                pass
        summaries[name] = text[:4000]
    return summaries


def _pathway_result(tool: str, output_dir: str, parameters: dict[str, Any]) -> str:
    from pathlib import Path

    directory = Path(output_dir)
    if not directory.is_dir():
        raise FileNotFoundError(
            f"output_dir 必须是已存在的运行目录（src.run_directories 分配）: {output_dir}"
        )
    written = sorted(
        str(path.relative_to(directory)) for path in directory.rglob("*") if path.is_file()
    )
    return tool_payload(
        tool,
        {
            "output_dir": str(directory),
            "files_written": written,
            "summaries": _read_summary(
                str(directory),
                ("enrichment_summary.txt", "enrichment_analysis_summary.json",
                 "pathway_analysis_summary.txt", "pathway_topology_audit.json",
                 "pathway_network_audit.json", "pathway_input_audit.json"),
            ),
            "forwarded_parameters": parameters,
            "external_runtime": ("not_required" if tool in {"pathway_enrichment_topology",
                                                         "pathway_enrichment_network"} else "not_verified"),
        },
    )


def _require_output_dir(output_dir: str) -> None:
    from pathlib import Path

    if not Path(output_dir).is_dir():
        raise FileNotFoundError(
            f"output_dir 必须是已存在的运行目录（src.run_directories 分配）: {output_dir}"
        )


def register_pathway_enrichment(mcp) -> list[str]:
    """把 05 六个方法注册到给定 FastMCP 实例，返回注册的工具名。"""

    @mcp.tool(
        name="pathway_enrichment_metaboanalyst_ora",
        description="""[Category: enrichment_analysis]
    05 ORA（Python 超几何上尾检验，MetaboAnalyst-style，Holm + BH-FDR）。默认统计背景为
    所选通路库的化合物全集；可在 parameters 中传入 observed_universe 化合物 ID 列表，
    以本地映射化合物与检测背景的交集作为实际背景，并同步限制查询和通路成员。
    自定义背景是本地扩展，不声称与 MetaboAnalyst 远程服务的库计数完全一致。
    双输入时在parameters.annotation_candidates_dir提供04候选，input_dir为03全量统计；查询优先使用03 selected/significant，背景为检测映射化合物，保留候选与逐通路计数审计。旧单输入查询继续采用pvalue阈值。
    需要全量统计表（含 pvalue 与真实 kegg_id）与 compound_pathway.tsv；缺资源时显式失败，
    不内置演示数据。output_dir 必须是已分配的运行目录。""",
    )
    async def pathway_enrichment_metaboanalyst_ora_tool(
        input_dir: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.ora import metaboanalyst_ora

        forwarded = dict(parameters or {})
        _require_output_dir(output_dir)
        metaboanalyst_ora(input_dir=input_dir, output_dir=output_dir, **forwarded)
        return _pathway_result(
            "pathway_enrichment_metaboanalyst_ora", output_dir, forwarded
        )

    @mcp.tool(
        name="pathway_enrichment_gsea",
        description="""[Category: enrichment_analysis]
    05 GSEA（首选 R fgsea fgseaMultilevel；R/包不可用时使用生产者既有的 Python 等价实现，
    并在摘要中写明实际后端）。排序使用**全部**特征的有限 log2FC 数值降序（完整排序写入
    gsea_ranks.tsv），不按 p 值截取、不以显著子集替代；GSEA 不回退成 ORA。parameters.annotation_candidates_dir可提供04候选，保留完整03背景及来源检查。
    输入表必须有 log2FC 列与可用的 KEGG 映射（真实 kegg_id，或 use_network_kegg=True 的
    质量映射）；compound_pathway.tsv 缺失时抛 FileNotFoundError。
    output_dir 必须是已分配的运行目录；本工具不声明 R 后端已实际执行。""",
    )
    async def pathway_enrichment_gsea_tool(
        input_dir: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.gsea import gsea

        forwarded = dict(parameters or {})
        _require_output_dir(output_dir)
        gsea(input_dir=input_dir, output_dir=output_dir, **forwarded)
        return _pathway_result("pathway_enrichment_gsea", output_dir, forwarded)

    @mcp.tool(
        name="pathway_enrichment_mummichog",
        description="""[Category: enrichment_analysis]
    05 mummichog：官方 Python 包 CLI 可用时优先调用，否则使用生产者内置的官方算法等价实现
    （Fisher 右尾 + 置换零分布；adducts 只在官方 CLI 路径生效，等价实现没有加合物/RT 合并层，
    由生产者摘要如实记录）。输入需 mz 与 pvalue 两列，参考列表为有 KEGG 映射的特征；
    缺 KEGG 映射或 compound_pathway.tsv 时显式失败，不用演示数据替代。
    output_dir 必须是已分配的运行目录。""",
    )
    async def pathway_enrichment_mummichog_tool(
        input_dir: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.mummichog import mummichog

        forwarded = dict(parameters or {})
        _require_output_dir(output_dir)
        mummichog(input_dir=input_dir, output_dir=output_dir, **forwarded)
        return _pathway_result("pathway_enrichment_mummichog", output_dir, forwarded)

    @mcp.tool(
        name="pathway_enrichment_chemrich",
        description="""[Category: enrichment_analysis]
    05 ChemRICH：Python 实现官方脚本口径（一个化合物只属于一个集合；簇级单样本 KS 检验 + BH；
    集合 < min_cluster_size 忽略）。输入需 pvalue 列；集合来自输入表化学类别列，否则取本地
    KEGG 最特异通路。无类别且 compound_pathway.tsv 缺失时 FileNotFoundError，映射为空时
    ValueError；官方 MeSH/PubChem 类别资源不在本机，该差异写入生产者摘要。
    output_dir 必须是已分配的运行目录。""",
    )
    async def pathway_enrichment_chemrich_tool(
        input_dir: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.chemrich import chemrich

        forwarded = dict(parameters or {})
        _require_output_dir(output_dir)
        chemrich(input_dir=input_dir, output_dir=output_dir, **forwarded)
        return _pathway_result("pathway_enrichment_chemrich", output_dir, forwarded)

    @mcp.tool(
        name="pathway_enrichment_topology",
        description="""[Category: enrichment_analysis]
    05 通路拓扑：固定 Reactome SBML、明确物种与通路；基于精确 ChEBI 反应投影的有向无权 betweenness，impact 为命中唯一化合物中心性占比。零分母明确未定义，不产生富集 pvalue。
    输入 CSV 必须显式包含 feature_id、chebi_id、is_hit；完整观测集合与命中子集通过 is_hit 区分，
    不从名称推测身份。archive_path 与 manifest_path 必须指定固定本地资源。可用顶层annotation_candidates_dir连接04候选，此时input_dir提供03完整背景与筛选结果。""",
    )
    async def pathway_enrichment_topology_tool(
        input_dir: str,
        output_dir: str,
        species: str,
        pathway_id: str,
        archive_path: str,
        manifest_path: str,
        annotation_candidates_dir: str | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.topology import topology_analysis

        forwarded = dict(species=species, pathway_id=pathway_id,
                         archive_path=archive_path, manifest_path=manifest_path)
        if annotation_candidates_dir is not None:
            forwarded["annotation_candidates_dir"] = annotation_candidates_dir
        _require_output_dir(output_dir)
        topology_analysis(input_dir=input_dir, output_dir=output_dir, **forwarded)
        return _pathway_result("pathway_enrichment_topology", output_dir, forwarded)

    @mcp.tool(
        name="pathway_enrichment_network",
        description="""[Category: enrichment_analysis]
    05 通路反应网络：固定 Reactome SBML、明确物种与通路；输出带反应方向、可逆性、物种与原始来源证据的 species-reaction 有向二部图，以及精确 ChEBI 映射。不把集合映射作为反应图，不输出虚构 flux 或 pvalue。
    输入 CSV 必须显式包含 feature_id、chebi_id、is_hit；完整观测集合与命中子集通过 is_hit 区分，
    不从名称推测身份。archive_path 与 manifest_path 必须指定固定本地资源。可用顶层annotation_candidates_dir连接04候选，此时input_dir提供03完整背景与筛选结果。""",
    )
    async def pathway_enrichment_network_tool(
        input_dir: str,
        output_dir: str,
        species: str,
        pathway_id: str,
        archive_path: str,
        manifest_path: str,
        annotation_candidates_dir: str | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.network import network_analysis

        forwarded = dict(species=species, pathway_id=pathway_id,
                         archive_path=archive_path, manifest_path=manifest_path)
        if annotation_candidates_dir is not None:
            forwarded["annotation_candidates_dir"] = annotation_candidates_dir
        _require_output_dir(output_dir)
        network_analysis(input_dir=input_dir, output_dir=output_dir, **forwarded)
        return _pathway_result("pathway_enrichment_network", output_dir, forwarded)

    return [
        "pathway_enrichment_metaboanalyst_ora",
        "pathway_enrichment_gsea",
        "pathway_enrichment_mummichog",
        "pathway_enrichment_chemrich",
        "pathway_enrichment_topology",
        "pathway_enrichment_network",
    ]
