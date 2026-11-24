"""聊天内触发的 Agent 改图流程。"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Iterator

from web_frontend.backend.plot_edit_service import (
    PlotEditError,
    agent_apply_plot_edit,
    resolve_chat_plot_edit_tasks,
)


def run_chat_plot_edit(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    message: str,
    model: str | None = None,
    goal_text: str | None = None,
    score_style: str | None = None,
) -> dict[str, Any]:
    tasks, plots = resolve_chat_plot_edit_tasks(
        project_root=project_root,
        storage_slug=storage_slug,
        message=message,
    )
    results = []
    for source_rel, instruction in tasks:
        results.append(
            agent_apply_plot_edit(
                project_root=project_root,
                session_id=session_id,
                storage_slug=storage_slug,
                source_rel=source_rel,
                instruction=instruction,
                model=model,
                goal_text=goal_text,
                score_style=score_style,
            )
        )
    return {"results": results, "available_plots": [p["rel"] for p in plots]}


def _file_rel_from_result(result: dict[str, Any]) -> str:
    return str((result.get("file") or {}).get("name") or result.get("effective_rel") or "")


def stream_chat_plot_edit_deltas(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    message: str,
    model: str | None = None,
    goal_text: str | None = None,
    score_style: str | None = None,
) -> Iterator[dict[str, Any]]:
    from web_frontend.backend.session_storage import session_work_dir

    output_root = session_work_dir(project_root, storage_slug)
    yield {"delta": "**改图模式**：正在解析你的要求，并对照知识库文献改图…\n\n"}
    try:
        tasks, plots = resolve_chat_plot_edit_tasks(
            project_root=project_root,
            storage_slug=storage_slug,
            message=message,
        )
        if len(tasks) > 1:
            yield {"delta": f"检测到 **{len(tasks)}** 条改图指令，将依次处理。\n\n"}
        elif len(plots) > 1:
            yield {"delta": f"当前会话共有 **{len(plots)}** 张可改图；已按描述自动选择。\n\n"}

        preview_rels: list[str] = []
        last_result = None
        for index, (source_rel, instruction) in enumerate(tasks, start=1):
            plot_name = source_rel.split("/")[-1]
            prefix = f"**[{index}/{len(tasks)}]** " if len(tasks) > 1 else ""
            yield {"delta": f"{prefix}目标：`{plot_name}`\n\n"}
            yield {"delta": "正在检索文献作图知识并重绘（matplotlib）…\n\n"}
            if score_style and re.fullmatch(
                r"(?:请)?\s*(?:PCA|PLS-?DA|主成分)?\s*(?:重新绘制|重绘|重新画|重新作图)(?:一下)?[。.!！\s]*",
                instruction, re.IGNORECASE,
            ):
                instruction = "仅按选定风格重绘，保持标题、配色、坐标范围和数据不变"
            result = agent_apply_plot_edit(
                project_root=project_root,
                session_id=session_id,
                storage_slug=storage_slug,
                source_rel=source_rel,
                instruction=instruction,
                model=model,
                goal_text=goal_text,
                score_style=score_style,
            )
            last_result = result
            new_rel = _file_rel_from_result(result)
            if not new_rel:
                raise PlotEditError("改图结果缺少输出文件路径")
            preview_rels.append(new_rel)
            new_name = new_rel.split("/")[-1]
            patch = result.get("agent_patch") or {}
            summary_parts = []
            if patch.get("title"):
                summary_parts.append(f"标题 → {patch['title']}")
            if patch.get("palette"):
                summary_parts.append(f"配色 {len(patch['palette'])} 项")
            if patch.get("colors"):
                summary_parts.append(f"颜色 {len(patch['colors'])} 项")
            if patch.get("font_size"):
                summary_parts.append("字号已调整")
            if patch.get("color_by"):
                summary_parts.append(f"着色 → {patch['color_by']}")
            if patch.get("score_style"):
                summary_parts.append("风格 → " + ("ggplot" if str(patch["score_style"]).startswith("ggplot") else "SIMCA"))
            diff_summary = str((result.get("config_diff") or {}).get("summary") or "").strip()
            summary = "；".join(summary_parts) if summary_parts else (
                diff_summary if diff_summary and diff_summary != "无字段变化" else "已应用修改"
            )
            extra = ""
            if diff_summary and diff_summary != "无字段变化" and summary_parts:
                extra = f"\n- 字段 diff：{diff_summary}"
            yield {
                "delta": (
                    f"✅ {prefix}完成：**{new_name}**（`{new_rel}`）\n"
                    f"- {summary}{extra}\n"
                    f"- 已设为当前生效版本（连续改图将基于此图）\n"
                    + (
                        f"- 参数：`{result['plot_config']['name']}`\n\n"
                        if result.get("plot_config")
                        else "\n"
                    )
                )
            }
            version = ""
            try:
                version = str((output_root / new_rel).stat().st_mtime_ns)
            except OSError:
                pass
            yield {"chat_image": {"file": new_rel, "version": version}}
            sources = result.get("literature_rag_sources") or []
            skills = result.get("literature_skills") or []
            if skills or sources:
                refs = [str(s) for s in skills[:3]] + [Path(str(s)).name for s in sources[:2]]
                yield {"delta": "- 文献依据：" + "；".join(refs) + "\n"}
            else:
                yield {"delta": "- 本次未检索到可用文献依据，按明确修改要求处理。\n"}

        yield {"plot_edit_done": True, "result": last_result, "finished": True, "chat_images": preview_rels}
    except PlotEditError as exc:
        yield {"delta": f"⚠️ 改图失败：{exc}\n\n"}
        yield {"error": str(exc), "finished": True}
    except Exception as exc:
        yield {"delta": f"⚠️ 改图异常：{exc}\n\n"}
        yield {"error": str(exc), "finished": True}


__all__ = ["run_chat_plot_edit", "stream_chat_plot_edit_deltas"]
