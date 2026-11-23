"""图件质量检测门系统。

现有移植来源：Yuan1z0825/nature-skills，commit
9cecfef6ac683fa59d7d15d2e22f98fa71dacaf5，Apache-2.0。
来源与许可核对记录见 docs/plans/20260922-fix-lcms-trend-reproduction.md 第7节；
本轮复用既有实现，没有复制外部素材库。

从 nature-figure 移植的质量检测功能：
- panel_alignment: 多面板图对齐检测（1.5 pt 容差）
- collision_detection: PDF 文字碰撞检测
"""

from agent_c.quality_gates.panel_alignment import (
    PanelAlignmentError,
    audit_layout_manifest,
    matplotlib_layout_manifest,
    require_matplotlib_panel_alignment,
)

__all__ = [
    "PanelAlignmentError",
    "audit_layout_manifest",
    "matplotlib_layout_manifest",
    "require_matplotlib_panel_alignment",
]
