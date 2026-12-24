"""Request schemas shared by Web route handlers."""


from typing import Literal

from pydantic import BaseModel, Field


class ShareSessionRequest(BaseModel):
    shared: bool
    recipient: str = Field(min_length=1, max_length=32)
    storage_slug: str


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    model: str | None = None
    temperature: float = 0.0


class CreateSessionRequest(BaseModel):
    title: str | None = None
    model: str | None = None
    temperature: float = 0.0


class ImportServerPathRequest(BaseModel):
    path: str


class RenameSessionRequest(BaseModel):
    title: str


class PlanReview(BaseModel):
    session_id: str
    storage_slug: str
    revision: int
    plan_version: int
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    candidate: str


class ChatStreamRequest(BaseModel):
    plan_review: PlanReview | None = None
    b_action: Literal["confirm", "restart", "resume"] | None = None
    resume_attempt: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    session_id: str
    user_message: str
    goal: str | None = None
    data_description: str = ""
    references: str = ""
    reference_ids: list[str] = Field(default_factory=list)
    model: str | None = None
    temperature: float = 0.0
    score_style: Literal["original", "simca", "ggplot", "ggplot2"] | None = None
    edit_message_id: int | None = None  # 编辑用户消息后重发：更新该条并截断其后
    regenerate_assistant: bool = False  # 基于最后一条用户消息重新生成回答
    # 用户自备 OpenAI 兼容 API（仅本次请求生效，不落库）
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class LlmProbeRequest(BaseModel):
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class ImageEditSaveRequest(BaseModel):
    source_rel: str
    image_data: str
    filename: str | None = None
    edit_state: dict | None = None


class PlotlyEditSaveRequest(BaseModel):
    source_rel: str
    figure_json: dict
    image_data: str
    filename: str | None = None


class SemanticPlotSaveRequest(BaseModel):
    source_rel: str
    plot_config: dict
    filename: str | None = None


class PlotEditAgentRequest(BaseModel):
    source_rel: str
    instruction: str
    filename: str | None = None
    model: str | None = None
    score_style: Literal["original", "simca", "ggplot", "ggplot2"] | None = None
    preview_image: str | None = None
    preview_inputs: dict[str, str] | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class ImageMergeEditRequest(BaseModel):
    source_rel: str
    instruction: str
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class MetadataSaveRequest(BaseModel):
    rows: list[dict]
    source: Literal["manual", "server", "upload"] = "manual"
    source_path: str | None = None


class AgentCInventoryRequest(BaseModel):
    results_dir: str


class AgentCRunOptions(BaseModel):
    goal_text: str = ""
    language: str | None = None
    report_only: bool = False
    use_literature: bool = True
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class AgentCRunRequest(AgentCRunOptions):
    original_goal: str | None = None
    user_description: str = ""
    results_dir: str
    output_dir: str | None = None


class ReportEdit(BaseModel):
    snapshot_id: str = Field(min_length=1)
    figure_id: str = Field(min_length=1)
    file: str = Field(min_length=1)
    digest: str = Field(pattern="^[0-9a-f]{64}$")


class AgentCSessionRunRequest(AgentCRunOptions):
    results_dir: str | None = None
    edit: ReportEdit | None = None


PaperFont = Literal["sans", "serif", "helvetica", "noto_sans", "noto_serif", "mono"]


class PaperTextAnnotation(BaseModel):
    text: str = Field(max_length=1000)
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    font_family: PaperFont = "sans"
    font_pt: float = Field(default=10, ge=6, le=36, allow_inf_nan=False)
    color: str = Field(default="#222222", pattern=r"^#[0-9a-fA-F]{6}$")


class PaperFigureRequest(BaseModel):
    panel_layout: Literal["grid", "grid2_last_full"] = "grid"
    # Existing API callers preserve source lettering unless they explicitly opt in.
    # The current web editor sends "unify" by default.
    panel_text_policy: Literal["unify", "preserve"] = "preserve"
    panel_label_pt: float | None = Field(default=None, ge=6, le=36)
    panel_body_pt: float | None = Field(default=None, ge=6, le=12)
    panel_title_pt: float | None = Field(default=None, ge=6, le=36)
    hide_panel_titles: bool = False
    panel_top_crop: dict[str, float] = Field(default_factory=dict, max_length=12)
    sources: list[str] = Field(min_length=2, max_length=12)
    cols: int | None = Field(default=None, ge=1, le=99)
    font_pt: float = Field(default=8, ge=6, le=14)
    font_family: PaperFont = "sans"
    label_mode: Literal["upper", "lower", "num", "none", "custom"] = "upper"
    gap: int | None = Field(default=None, ge=0, le=120)
    label_font_size: float | None = Field(default=None, ge=8, le=400)
    custom_labels: dict[str, str] | None = Field(default=None, max_length=24)
    annotations: list[PaperTextAnnotation] = Field(default_factory=list, max_length=30)
    preserve_sources: list[str] = Field(default_factory=list, max_length=12)
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class RequestedPlotRequest(BaseModel):
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_kind: Literal["input", "output"]
    source_rel: str = Field(min_length=1, max_length=1024)
    instruction: str = Field(min_length=1, max_length=4000)
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
