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
    yield {"delta": "正在核对要修改的图片…\n\n"}
    try:
        tasks, plots = resolve_chat_plot_edit_tasks(
            project_root=project_root,
            storage_slug=storage_slug,
            message=message,
        )
        revisions = {}
        failures = []
        last_result = None
        for index, (source_rel, instruction) in enumerate(tasks, start=1):
            if not source_rel:
                failures.append(instruction)
                yield {"delta": f"无法唯一确定图片或要求，已跳过 {instruction}\n"}
                continue
            yield {"delta": f"[{index}/{len(tasks)}] 正在处理 {source_rel}\n"}
            try:
                if score_style and re.fullmatch(
                    r"(?:请)?\s*(?:PCA|PLS-?DA|主成分)?\s*(?:重新绘制|重绘|重新画|重新作图)(?:一下)?[。.!！\s]*",
                    instruction, re.IGNORECASE,
                ):
                    instruction = "仅按选定风格重绘，保持标题、配色、坐标范围和数据不变"
                result = agent_apply_plot_edit(
                    project_root=project_root, session_id=session_id, storage_slug=storage_slug,
                    source_rel=source_rel, instruction=instruction, model=model,
                    goal_text=goal_text, score_style=score_style,
                )
                new_rel = _file_rel_from_result(result)
                if not new_rel:
                    raise PlotEditError("未生成新图")
            except Exception as exc:
                failures.append(source_rel)
                yield {"delta": f"{source_rel} 未修改。{exc}\n"}
                continue
            last_result = result
            revisions[source_rel] = new_rel
            summary = (result.get("config_diff") or {}).get("summary")
            if not summary or summary == "无字段变化":
                summary = "已重新出图" if result.get("edit_mode") == "semantic" else "已另存图片"
            yield {"delta": summary + "。\n"}
            for warning in result.get("visual_warnings") or []:
                yield {"delta": str(warning) + "\n"}
            try:
                version = str((output_root / new_rel).stat().st_mtime_ns)
            except OSError:
                version = ""
            yield {"chat_image": {"file": new_rel, "version": version}}
        done = dict(plot_edit_done=True, result=last_result, finished=True, chat_images=list(revisions.values()), revisions=revisions)
        if failures:
            done.update(failed_images=failures, error=f"{len(failures)} 项改图未完成")
        yield done
    except PlotEditError as exc:
        yield {"delta": f"⚠️ 改图失败：{exc}\n\n"}
        yield {"error": str(exc), "finished": True}
    except Exception as exc:
        yield {"delta": f"⚠️ 改图异常：{exc}\n\n"}
        yield {"error": str(exc), "finished": True}


__all__ = ["stream_chat_plot_edit_deltas"]
