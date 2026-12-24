"""提取网页聊天正文，识别分析、报告和图件操作。"""
from __future__ import annotations

import re
from typing import Literal

from web_frontend.backend.image_merge_registry import (
    looks_like_image_merge_request,
    looks_like_merged_figure_edit_request,
)
from web_frontend.backend.plot_edit_registry import looks_like_plot_edit_request

ATTACHMENT_MARKERS = ("[已上传附件]", "[Attachments uploaded]")

FrontendIntent = Literal["c_visual", "c_report", "c_from_results", "b_analysis", "chat"]


def intent_text(user_message: str) -> str:
    """去掉前端自动拼接的附件清单，避免 .raw 等文件名被当成分析意图。"""
    from .analysis_intent import mask_visual_text
    text = mask_visual_text(user_message or "").strip()
    for marker in ATTACHMENT_MARKERS:
        idx = text.find(marker)
        if idx >= 0:
            return text[:idx].rstrip()
    return text


# 明确是计算/预处理，应由 B 执行
B_COMPUTE_RE = re.compile(
    r"(?:"
    r"开始分析|执行分析|进行分析|做分析|跑一遍|运行工具|execute pipeline|run analysis|start agent|"
    r"重新(?:运行|进行|分析|做)|重跑|再来一遍|re-?run|"
    r"峰检测|预处理|gap[\s-]?fill|补峰|"
    r"XCMS|OpenMS|MZmine|MS-?DIAL|KPIC|PeakOnly|PITracer|TracMass|"
    r"convert(?:ed)?_mzml|ThermoRaw|msconvert|\.raw\b|"
    r"DeepMASS|deepmass|谱库注释|谱库匹配|"
    r"feature[_\s-]?filter|缺失值|"
    r"molecular_networking_|data_preprocessing_"
    r")",
    re.IGNORECASE,
)

# 会话已完成后的明确「重跑分析」
B_RERUN_RE = re.compile(
    r"(?:"
    r"重新(?:运行|进行|分析|做)|重跑(?:一遍|分析)?|再来一遍|"
    r"re-?run(?:\s+analysis)?|run\s+again"
    r")",
    re.IGNORECASE,
)

# 出图 / 写报告（C）
C_REPORT_RE = re.compile(
    r"(?:"
    r"写(?:一份|篇)?(?:深度)?报告|写深度报告|深度报告|深度解读|"
    r"生成(?:深度)?报告|分析报告|final_report|"
    r"科研意义|分析价值|价值与意义|分析意义|写解读|"
    r"按方案出图|重新出图|出图|可视化|科研图表|figure\s*list|"
    r"读图观察|启用读图|"
    r"interpretation|图注|caption|insight\s*report"
    r")",
    re.IGNORECASE,
)

# 话术像分析，但也可能只是要已有结果的图
C_FROM_RESULTS_RE = re.compile(
    r"(?:"
    r"统计(?:分析|作图)?|做统计|跑统计|mixOmics|mixomics|"
    r"火山图|volcano|"
    r"PLS-?DA|做\s*PCA|跑\s*PCA|(?<![a-z])pca(?![a-z])|主成分|"
    r"组间对比|两组对比|显著性分析|差异分析|"
    r"分子网(?:络|格)|molecular\s*network|GNPS|FBMN|"
    r"富集分析|KEGG|"
    r"Treatment\s*vs\.?\s*Control|Control\s*vs\.?\s*Treatment|"
    r"(?:Treatment|Control|Group).{0,20}(?:vs|VS|对比|比较)"
    r")",
    re.IGNORECASE,
)


def looks_like_c_visual_request(user_message: str) -> bool:
    text = intent_text(user_message)
    if not text:
        return False
    return (
        looks_like_plot_edit_request(text)
        or looks_like_image_merge_request(text)
        or looks_like_merged_figure_edit_request(text)
    )


def classify_frontend_intent(user_message: str) -> FrontendIntent:
    text = intent_text(user_message)
    if not text:
        return "chat"
    if looks_like_c_visual_request(text):
        return "c_visual"
    # 单独重写报告时不要把“重新生成”或已有结果中的工具名当成重跑。
    report = C_REPORT_RE.search(text)
    if report and not re.search(
        r"(?:开始|进行|执行|完成|重新|重跑|做|帮我)(?:一次|一下)?(?:分析|预处理|峰检测)|"
        r"(?:重跑|先做|先跑|重新进行|重新做)|(?:运行|执行)(?!结果|记录|产物|过的|完成的|日志)|"
        r"(?:分析|预处理|峰检测|差异分析|组间比较)(?:数据)?[，,。 ]*(?:并|再|然后|后|最后)|"
        r"(?:run|perform) (?:an? )?analysis", text, re.I
    ):
        return "c_report"
    if report or B_COMPUTE_RE.search(text) or B_RERUN_RE.search(text):
        return "b_analysis"
    if C_FROM_RESULTS_RE.search(text):
        return "c_from_results"
    return "chat"


def looks_like_agent_request(user_message: str) -> bool:
    """附件列表不参与动作识别。确认判断由 workflow 统一负责。"""
    from web_frontend.backend.workflow import is_plan_confirmation
    return classify_frontend_intent(user_message) != "chat" or is_plan_confirmation(user_message)
