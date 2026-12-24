"""04 identification 注册：候选汇总（consensus）公共操作。

其他鉴定软件的公开入口由 frontdoors.py 注册。

真实算法只有 ``src.tools.identification.consensus.build_candidate_consensus_evidence``
（内部委托 ``src.annotation_contracts.build_annotation_consensus``）。本文件不做任何
跨工具分数平均、不根据工具一致性提升 MSI 等级、前 14 位骨架从不用于合并候选。
"""

from __future__ import annotations

from typing import Any

from src.mcp_server.registrations._result import (
    dataframe_from_table,
    resolve_run_dir,
    tool_payload,
    frame_reference,
    INLINE_TABLE_LIMIT,
)


def register_identification(mcp) -> None:
    """把 04 候选汇总注册到给定 FastMCP 实例。"""

    @mcp.tool(
        name="identification_annotation_consensus",
        description="""[Category: library_matching]
    04 候选汇总：把多个鉴定工具的候选长表汇总为 candidates_long / agreements / conflicts /
    evidence，并补出 tool_agreement（一致/冲突原样复制，msi_changed_by_agreement 恒为 false）、
    identity_diagnostics（前 14 位骨架分组，同名异构体不合并）与 skeleton_conflicts。
    每个候选行保留；不同工具的原始分数分别保留、从不跨工具平均；工具一致不会提升或改写 MSI。
    输入必须有 feature_namespace、feature_id 和具名来源列（tool/source/platform）。结构一致性判断需要完整 InChIKey，缺失时保留候选，但无法据此确认结构一致。
    重复列名（例如两个工具的 Score 被拼接改名）直接报错，不静默丢弃信息。
    tools 必须显式列出参与核对的来源。上游结果使用 dependency_sources 中的 candidate_source，外部表使用实际来源列的值。每个所选来源都必须有候选行。
    candidates_csv 指定候选主表文件名时必须提供 output_dir。超过 1000 行的主表或附表自动写入已分配的 output_dir，其余表直接返回。本工具不调用任何外部鉴定软件或 R 后端。""",
    )
    async def identification_annotation_consensus_tool(
        candidates: Any,
        tools: list[str],
        output_dir: str | None = None,
        candidates_csv: str | None = None,
    ) -> str:
        from src.tools.identification.consensus import build_candidate_consensus_evidence

        frame = dataframe_from_table(candidates, name="candidates")
        result = build_candidate_consensus_evidence(frame, tools=[str(tool) for tool in tools])

        if output_dir is not None:
            resolve_run_dir(output_dir)
        long_table = result.pop("candidates_long")
        if candidates_csv is not None or len(long_table) > INLINE_TABLE_LIMIT:
            filename = candidates_csv if candidates_csv is not None else "result_candidates_long.csv"
            result["candidates_long"] = frame_reference(long_table, output_dir, filename)
        else:
            result["candidates_long"] = {"table": long_table}

        for key in ("agreements", "conflicts", "evidence", "tool_agreement",
                    "identity_diagnostics", "skeleton_conflicts"):
            frame = result[key]
            if len(frame) > INLINE_TABLE_LIMIT:
                result[key] = frame_reference(frame, output_dir, f"result_{key}.csv")
        return tool_payload(
            "identification_annotation_consensus", result,
            extra={"consensus_source": "src.annotation_contracts.build_annotation_consensus"},
        )
