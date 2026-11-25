"""Request schemas shared by Web route handlers."""


from typing import Literal

from pydantic import BaseModel, Field


class ShareSessionRequest(BaseModel):
    shared: bool = True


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


class ChatStreamRequest(BaseModel):
    session_id: str
    user_message: str
    model: str | None = None
    temperature: float = 0.0
    use_agent: bool = False  # True 时走 Agent C（出图/报告或向 B 交接），而非纯 LLM 对话
    score_style: Literal["simca", "ggplot", "ggplot2"] | None = None
    edit_message_id: int | None = None  # 编辑用户消息后重发：更新该条并截断其后
    regenerate_assistant: bool = False  # 基于最后一条用户消息重新生成回答
    # 用户自备 OpenAI 兼容 API（仅本次请求生效，不落库）
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class LlmProbeRequest(BaseModel):
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None


class UpdateMessageRequest(BaseModel):
    content: str
    truncate_following: bool = False  # 编辑后删除该条之后的所有消息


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
    score_style: Literal["simca", "ggplot", "ggplot2"] | None = None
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
    align_to_inputs: bool = True
    source: Literal["manual", "server", "upload"] = "manual"
    source_path: str | None = None


class AgentCParsePlanRequest(BaseModel):
    plan_path: str | None = None
    plan_text: str | None = None
    plan: dict | None = None


class AgentCInventoryRequest(BaseModel):
    results_dir: str
    metadata_csv: str | None = None


class AgentCRunRequest(BaseModel):
    original_goal: str | None = None
    user_description: str = ""
    plan_path: str | None = None
    plan_text: str | None = None
    plan: dict | None = None
    repro_recipe_id: str | None = None
    results_dir: str
    output_dir: str | None = None
    metadata_csv: str | None = None
    figure_mode: str = "plan"
    language: str | None = None
    use_llm: bool = False


class AgentCSessionRunRequest(BaseModel):
    plan_path: str | None = None
    results_dir: str | None = None
    repro_recipe_id: str | None = None
    figure_mode: str = "plan"
    language: str | None = None
    use_llm: bool = False


PaperFont = Literal["sans", "serif", "helvetica", "noto_sans", "noto_serif", "mono"]


class PaperTextAnnotation(BaseModel):
    text: str = Field(max_length=1000)
    x: float = Field(ge=0, le=1, allow_inf_nan=False)
    y: float = Field(ge=0, le=1, allow_inf_nan=False)
    font_family: PaperFont = "sans"
    font_pt: float = Field(default=10, ge=6, le=36, allow_inf_nan=False)
    color: str = Field(default="#222222", pattern=r"^#[0-9a-fA-F]{6}$")


class PaperFigureRequest(BaseModel):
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
    preview_png: str | None = Field(default=None, max_length=48 * 1024 * 1024)


class RequestedPlotRequest(BaseModel):
    source_kind: Literal["input", "output"]
    source_rel: str = Field(min_length=1, max_length=1024)
    instruction: str = Field(min_length=1, max_length=4000)
    model: str | None = None
    llm_api_key: str | None = None
    llm_base_url: str | None = None
