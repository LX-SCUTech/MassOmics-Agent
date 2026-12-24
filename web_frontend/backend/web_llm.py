"""网页客户端入口。模型设置、请求和响应解析与 C 共用。"""
from src.model_transport import (
    ModelTransport as WebLLMClient,
    format_llm_api_error, get_llm_override, llm_override_context,
    reset_llm_override, set_llm_override,
)

__all__ = [
    "WebLLMClient",
    "format_llm_api_error",
    "set_llm_override",
    "reset_llm_override",
    "llm_override_context",
    "get_llm_override",
]
