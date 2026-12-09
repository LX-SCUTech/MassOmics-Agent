"""04 identification 注册：候选汇总（consensus）公共操作。

为什么这里**只**注册候选汇总：04 的方法入口（``spectral_annotation``、
``library_match_*``、``sirius_annotation`` 等）已经以原名称在兼容注册中注册，
本包通过 ``src.tools.identification.resolve_entry(name)`` 给出它们的真实函数对象，
因此本次不重复注册这些方法名（一个名称只注册一次）。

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
    write_frame,
)


def register_identification(mcp) -> list[str]:
    """把 04 候选汇总注册到给定 FastMCP 实例，返回注册的工具名。"""

    @mcp.tool(
        name="identification_annotation_consensus",
        description="""[Category: library_matching]
    04 候选汇总：把多个鉴定工具的候选长表汇总为 candidates_long / agreements / conflicts /
    evidence，并补出 tool_agreement（一致/冲突原样复制，msi_changed_by_agreement 恒为 false）、
    identity_diagnostics（前 14 位骨架分组，同名异构体不合并）与 skeleton_conflicts。
    每个候选行保留；不同工具的原始分数分别保留、从不跨工具平均；工具一致不会提升或改写 MSI。
    输入必须有 feature_id、具名来源列（tool/source/platform）与结构标识列；
    重复列名（例如两个工具的 Score 被拼接改名）直接报错，不静默丢弃信息。
    tools 必须显式列出参与比较的工具，且每个工具都必须有候选行。
    output_dir 可选且必须是已分配的运行目录：给出时把候选长表写入新的 CSV（拒绝覆盖已有文件）；
    不给时结果以 JSON 行内返回。本工具不调用任何外部鉴定软件或 R 后端。""",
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

        long_table = result["candidates_long"]
        if candidates_csv is not None:
            if output_dir is None:
                raise ValueError("candidates_csv requires output_dir (an allocated run directory)")
            resolve_run_dir(output_dir)
            path, digest = write_frame(long_table, output_dir, candidates_csv)
            candidates_long: dict[str, Any] = {
                "csv_path": path,
                "sha256": digest,
                "rows": int(len(long_table)),
            }
        else:
            candidates_long = {"table": long_table}

        return tool_payload(
            "identification_annotation_consensus",
            {
                "candidates_long": candidates_long,
                "agreements": result["agreements"],
                "conflicts": result["conflicts"],
                "msi_level": result["msi_level"],
                "tool_agreement": result["tool_agreement"],
                "identity_diagnostics": result["identity_diagnostics"],
                "skeleton_conflicts": result["skeleton_conflicts"],
            },
            extra={"consensus_source": "src.annotation_contracts.build_annotation_consensus"},
        )

    return ["identification_annotation_consensus"]
