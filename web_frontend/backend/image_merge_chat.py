"""聊天内触发的 Agent 合并/编辑拼图流程。"""
from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Iterator

from web_frontend.backend.image_merge_registry import (
    looks_like_image_merge_request,
    looks_like_merged_figure_edit_request,
)
from web_frontend.backend.image_merge_service import (
    ImageMergeError, SelectionRequired,
    agent_edit_merged_figure,
    agent_merge_images,
)


def stream_chat_image_merge_deltas(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    message: str,
    model: str | None = None,
    revisions=None,
    failures=None,
    last_grid=None,
    grid_pending=False,
) -> Iterator[dict[str, Any]]:
    from web_frontend.backend.session_storage import session_work_dir

    work_dir = session_work_dir(project_root, storage_slug).resolve()
    is_edit = looks_like_merged_figure_edit_request(message)

    if is_edit:
        yield {"delta": "**拼图编辑模式**：正在读取拼图参数并从原图重排…\n\n"}
    else:
        yield {"delta": "**拼图模式**：正在解析要合并的图片…\n\n"}

    try:
        common = dict(project_root=project_root, session_id=session_id, storage_slug=storage_slug, message=message)
        if is_edit:
            explicit = re.search(r"merged_figures/|merged_[\w-]+|\.(?:png|svg)", message, re.I)
            if grid_pending and not explicit:
                raise ImageMergeError("上一项拼图未完成，请先明确要编辑的拼图。")
            result = agent_edit_merged_figure(**common, model=model, target_rel=None if explicit else last_grid)
        else:
            result = agent_merge_images(**common, revisions=revisions, failures=failures)
        warning = " ".join(result.get("visual_warnings") or [])
        if is_edit and result.get("edited") is False:
            yield {"delta":"图片未发生变化。"+warning, "finished":True,"image_merge_done":True,"edited":False}
            return
        rel_png = result["file"]["name"]
        labels = {"gap":"间距","cols":"列数","label_font_size":"标签字号","label_mode":"标签模式"}
        changes = "、".join(f"{labels[k]} {v}" for k,v in result.get("agent_patch",{}).items() if k in labels)
        summary = f"已合并 {len(result['sources'])} 张子图。" if not is_edit else "已另存拼图。" + changes
        if (result.get("options") or {}).get("layout")=="paper":
            summary += "子图内原有文字保持不变。"
        yield {"delta":summary + warning + "\n"}
        version = str((work_dir / rel_png).stat().st_mtime_ns)
        yield {"chat_image": {"file": rel_png, "version": version}}
        yield {"image_merge_done": True, "result": result, "finished": True, "edited": is_edit}
    except SelectionRequired as exc:
        yield {"delta": str(exc) + "\n"}
        draft = message if looks_like_image_merge_request(message) else "拼图：" + message
        yield {"merge_draft": draft, "finished": False}
    except ImageMergeError as exc:
        yield {"delta": f"⚠️ 拼图失败：{exc}\n\n"}
        yield {"error": str(exc), "finished": True}
    except Exception as exc:
        yield {"delta": f"⚠️ 拼图异常：{exc}\n\n"}
        yield {"error": str(exc), "finished": True}


__all__ = ["stream_chat_image_merge_deltas"]
