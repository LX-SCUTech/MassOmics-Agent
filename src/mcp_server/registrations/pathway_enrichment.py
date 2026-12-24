"""05 的四个独立方法。公开 ORA 由 frontdoors.py 注册。"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from src.mcp_server.registrations._result import resolve_run_dir, tool_payload
from src.module_handoff import snapshot_output_files, producer_errors


def read_audit(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"缺少本次通路审计文件: {path}")
    try:
        audit = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        raise ValueError(f"无法读取通路审计文件 {path}: {exc}") from exc
    valid = {"success"} if path.name == "pathway_input_audit.json" else {"computed", "no_hit", "undefined_impact"}
    if not isinstance(audit, dict) or audit.get("status") not in valid or producer_errors(audit):
        raise ValueError(f"通路审计缺失有效状态或执行失败: {path}")
    return audit


def _pathway_result(tool: str, output_dir: str, parameters: dict[str, Any], *,
                    before: dict[str, str], prefix: str, graph: bool = False) -> str:
    root = resolve_run_dir(output_dir).resolve()
    after = snapshot_output_files(str(root))
    if any(after.get(key) != digest for key, digest in before.items()):
        raise ValueError("通路工具修改了已有产物")
    written = sorted(str(Path(key).relative_to(root)) for key in after.keys() - before.keys())
    summaries = {}
    warnings = []
    summary = f"{prefix}_summary.txt"
    try:
        if summary not in written:
            raise FileNotFoundError(summary)
        with (root / summary).open(encoding="utf-8") as handle:
            summaries[summary] = handle.read(3000)
    except (OSError, UnicodeError) as exc:
        warnings.append(f"可选摘要缺失或无法读取 {summary}: {exc}")
    required = [f"{prefix}_audit.json"] if graph else []
    if parameters.get("annotation_candidates_dir") or "pathway_input_audit.json" in written:
        required.append("pathway_input_audit.json")
    for name in required:
        if name not in written:
            raise ValueError(f"未生成本次通路审计: {name}")
        summaries[name] = read_audit(root / name)
    payload = {
        "output_dir": str(root), "files_written": written, "summaries": summaries,
        "forwarded_parameters": parameters,
        "external_runtime": "not_required" if graph else "not_verified",
    }
    if graph:
        from src.result_tables import PRIMARY_CSV_NAMES

        primary_name = PRIMARY_CSV_NAMES[tool]
        if primary_name not in written:
            raise ValueError(f"通路分析未生成本次主结果表: {primary_name}")
        payload["primary_artifact"] = str(root / primary_name)
    return tool_payload(tool, payload, extra={"warnings": warnings})


def _run(method, producer, input_dir, output_dir, forwarded, *, graph=False):
    root = resolve_run_dir(output_dir)
    before = snapshot_output_files(str(root))
    prefix = ("pathway_" if graph else "enrichment_analysis_") + method
    for name in ("pathway_input_audit.json", f"{prefix}_summary.txt", f"{prefix}_audit.json"):
        if (root / name).exists() or (root / name).is_symlink():
            raise FileExistsError(root / name)
    result = producer(input_dir=input_dir, output_dir=output_dir, **forwarded)
    if errors := producer_errors(result):
        raise ValueError(f"{method}: {errors}")
    return _pathway_result(f"pathway_enrichment_{method}", output_dir, forwarded,
                           before=before, prefix=prefix, graph=graph)


def register_pathway_enrichment(mcp) -> None:
    @mcp.tool(
        name="pathway_enrichment_gsea",
        description="""[Category: enrichment_analysis]
    05 GSEA（首选 R fgsea fgseaMultilevel；R/包不可用时使用生产者既有的 Python 等价实现，
    并在摘要中写明实际后端）。排序使用**全部**特征的有限 log2FC 数值降序（完整排序写入
    gsea_ranks.tsv），不按 p 值截取、不以显著子集替代；GSEA 不回退成 ORA。parameters.annotation_candidates_dir可提供04候选，保留完整03背景及来源检查。
    需要 log2FC 和可用的本地 kegg_id/kegg 编号，可来自 04 候选。不按质量在线补全。
    缺少 compound_pathway.tsv 时明确报错。
    output_dir 必须是已分配的运行目录；本工具不声明 R 后端已实际执行。""",
    )
    async def pathway_enrichment_gsea_tool(
        input_dir: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.gsea import gsea

        forwarded = dict(parameters or {})
        if "use_network_kegg" in forwarded:
            raise ValueError("GSEA 仅接收本地 KEGG 编号，不支持 use_network_kegg")
        return _run("gsea", gsea, input_dir, output_dir, forwarded)

    @mcp.tool(
        name="pathway_enrichment_mummichog",
        description="""[Category: enrichment_analysis]
    05 mummichog：官方 Python 包 CLI 可用时优先调用，否则使用生产者内置统计实现
    （Fisher 右尾 + 置换零分布；adducts 只在官方 CLI 路径生效，内置实现没有加合物/RT 合并层，
    由生产者摘要如实记录）。输入需 mz 与 pvalue，官方 CLI 还需保留时间与统计量。
    内置实现以有 KEGG 映射的特征为参考列表，缺少有效 KEGG 编号或 compound_pathway.tsv 时明确失败。
    output_dir 必须是已分配的运行目录。""",
    )
    async def pathway_enrichment_mummichog_tool(
        input_dir: str,
        output_dir: str,
        parameters: dict[str, Any] | None = None,
    ) -> str:
        from src.tools.pathway_enrichment.mummichog import mummichog

        forwarded = dict(parameters or {})
        return _run("mummichog", mummichog, input_dir, output_dir, forwarded)

    @mcp.tool(
        name="pathway_enrichment_topology",
        description="""[Category: enrichment_analysis]
    05 通路拓扑：固定 Reactome SBML 或茶树 KEGG KGML、明确物种与通路；基于精确 ChEBI 反应投影的有向无权 betweenness，impact 为命中唯一化合物中心性占比。零分母明确未定义，不产生富集 pvalue。
    单输入 CSV 必须显式包含 feature_id、chebi_id、is_hit；完整观测集合与命中子集通过 is_hit 区分，
    不从名称推测身份。archive_path 与 manifest_path 必须指定固定本地资源。可用顶层annotation_candidates_dir连接04候选，此时input_dir提供03完整背景与筛选结果。若需将 Impact 与原始 P 同图展示，可另用相同输入、物种和版本的离线 Reactome ORA。""",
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
        return _run("topology", topology_analysis, input_dir, output_dir, forwarded, graph=True)

    @mcp.tool(
        name="pathway_enrichment_network",
        description="""[Category: enrichment_analysis]
    05 通路反应网络：固定 Reactome SBML 或茶树 KEGG KGML、明确物种与通路；输出带反应方向、可逆性、物种与原始来源证据的 species-reaction 有向二部图，以及精确 ChEBI 映射。不把集合映射作为反应图，不输出虚构 flux 或 pvalue。
    单输入 CSV 必须显式包含 feature_id、chebi_id、is_hit；完整观测集合与命中子集通过 is_hit 区分，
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
        return _run("network", network_analysis, input_dir, output_dir, forwarded, graph=True)
