"""把部署版替换之后仍然要保留的本地功能接回去。

部署版的 Web Agent C 入口改走顶层 ``agent_c``。生物学解释、图表事实核查、
热图以外的失败回退、正文已嵌图时不再另画 PDF 图卡，以及更完整的发表图注，
都从这里调用，避免写回已经被替换的模块。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

def should_draw_separate_figure_cards(markdown: str) -> bool:
    """正文已经嵌了图片时，不再拆掉图表节、另画一套图卡。"""
    return "![" not in (markdown or "")


def reuse_existing_png_on_failure(item: dict[str, Any], png_path: Path, plot_type: str, exc: Exception) -> bool:
    """火山图和热图的数据校验失败必须显式报告，避免以旧图片掩盖无效数据。"""
    existing = item.get("existing_png")
    if plot_type in {"heatmap_vip", "volcano"} or not existing or not Path(existing).is_file():
        return False
    png_path.write_bytes(Path(existing).read_bytes())
    item["status"] = "copied_existing"
    item["missing_reason"] = f"语义渲染失败，沿用 B 已有 PNG: {exc}"
    item["png"] = str(png_path)
    return True
