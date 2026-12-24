"""网页与 C 共用的模型请求客户端（支持静默流式输出、可覆盖模型与用户自备 API）。"""
from __future__ import annotations

import os
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Dict, Iterator, List, Optional

from langchain_openai import ChatOpenAI
from src.llm_security import ModelRequestError, format_llm_api_error, model_request_errors
from src.llm_session import gateway_session_headers

# 单次请求内覆盖服务端 .env（浏览器弹窗配置的用户 API）
_llm_override: ContextVar[dict | None] = ContextVar("llm_override", default=None)


def set_llm_override(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
) -> object:
    """设置当前异步/线程上下文的 LLM 覆盖；返回 token 供 reset。"""
    from src.llm_security import assert_safe_llm_override

    safe_key, safe_url = assert_safe_llm_override(api_key=api_key, base_url=base_url)
    payload: dict[str, str] = {}
    if safe_key:
        payload["api_key"] = safe_key
    if safe_url:
        payload["base_url"] = safe_url
    if model and str(model).strip():
        payload["model"] = str(model).strip()
    return _llm_override.set(payload or None)


def reset_llm_override(token: object | None = None) -> None:
    """结束请求时清理 LLM 覆盖。

    StreamingResponse 的 generator finally 常落在不同 Context，
    ContextVar.reset(token) 会抛 ValueError —— 因此优先 set(None)，reset 失败则忽略。
    """
    try:
        _llm_override.set(None)
    except Exception:
        pass
    if token is None:
        return
    try:
        _llm_override.reset(token)  # type: ignore[arg-type]
    except ValueError:
        pass
    except Exception:
        pass


@contextmanager
def llm_override_context(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
    model: str | None = None,
):
    token = set_llm_override(api_key=api_key, base_url=base_url, model=model)
    try:
        yield
    finally:
        reset_llm_override(token)


def get_llm_override() -> dict:
    return dict(_llm_override.get() or {})


class ModelTransport:
    def __init__(
        self,
        model: Optional[str] = None,
        timeout: Optional[int] = None,
        *,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ):
        import config as cfg

        override = get_llm_override()
        self.model = (
            (model or "").strip()
            or override.get("model")
            or (os.getenv("LLM_MODEL_ID") or "").strip()
        )
        resolved_base, resolved_key = cfg.model_service(
            (os.getenv("LLM_BASE_URL"), os.getenv("LLM_API_KEY")),
            (override.get("base_url"), override.get("api_key")),
            (base_url, api_key),
        )
        env_timeout = int(timeout if timeout is not None else os.getenv("LLM_TIMEOUT", "600"))
        # 规划/报告常超过 60s；过小会变成「调用 LLM 超时 / Request timed out」
        self.timeout = env_timeout
        self.last_finish_reason: str | None = None

        if not all([self.model, resolved_key, resolved_base]):
            raise ValueError(
                "请配置模型、API Key 与 Base URL（工具栏「API 设置」或服务端 .env）"
            )

        with model_request_errors():
            self.llm = self._create_client(
                model=self.model,
                api_key=resolved_key,
                base_url=resolved_base,
                timeout=self.timeout,
                temperature=0.0,
                default_headers=gateway_session_headers(resolved_base),
            )

    @staticmethod
    def _create_client(**options):
        return ChatOpenAI(**options)

    def think(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.0,
        stream_to_stdout: bool = False,
    ) -> Optional[str]:
        parts = []
        for content in self.stream_think(messages, temperature=temperature):
            if stream_to_stdout:
                print(content, end="", flush=True)
            parts.append(content)
        if stream_to_stdout and parts:
            print()
        return "".join(parts)

    def stream_think(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.0,
    ) -> Iterator[str]:
        """流式对话已输出的片段不能撤回，遇到截断必须以错误事件结束。"""
        self.last_finish_reason = None
        self.last_response_metadata = {}
        with model_request_errors():
            for chunk in self.llm.stream(input=messages, temperature=temperature):
                meta = getattr(chunk, "response_metadata", None) or {}
                if meta.get("finish_reason"):
                    self.last_finish_reason = meta["finish_reason"]
                content = self._message_text(chunk, strip=False)
                if content:
                    yield content
            self._check_finish()

    def _check_finish(self, *, allow_truncated=False):
        if self.last_finish_reason == "length":
            if allow_truncated:
                return
            raise ModelRequestError("模型回复达到长度上限，内容不完整。请缩短输入或检查输出额度。")
        if self.last_finish_reason not in (None, "", "stop", "end_turn", "completed"):
            raise ModelRequestError("模型未正常完成回复，请检查本次请求。")

    @staticmethod
    def _message_text(resp: object, *, strip: bool = True) -> str:
        content = getattr(resp, "content", None)
        if isinstance(content, list):
            parts: list[str] = []
            for block in content:
                if isinstance(block, str):
                    parts.append(block)
                elif isinstance(block, dict) and block.get("type") in (None, "text", "output_text"):
                    parts.append(str(block.get("text") or ""))
            content = "".join(parts)
        text = str(content or "")
        return text.strip() if strip else text

    def _output_budget(self, requested: int) -> int:
        profile = getattr(self.llm, "profile", None)
        limit = profile.get("max_output_tokens") if isinstance(profile, dict) else None
        return min(requested, limit) if type(limit) is int and limit > 0 else requested

    def _invoke_text(
        self,
        messages: List[Dict[str, str]],
        *,
        temperature: float,
        max_tokens: int,
        extra_body: dict | None = None,
        response_format: dict | None = None,
    ) -> str:
        kwargs: dict = {
            "input": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if extra_body:
            kwargs["extra_body"] = extra_body
        if response_format is not None:
            kwargs["response_format"] = response_format
        model = getattr(self, "_active_model", None)
        client = self.llm.bind(model=model) if model and hasattr(self.llm, "bind") else self.llm
        resp = client.invoke(**kwargs)
        meta = getattr(resp, "response_metadata", None) or {}
        self.last_finish_reason = meta.get("finish_reason")
        usage = getattr(resp, "usage_metadata", None) or meta.get("token_usage") or meta.get("usage")
        if hasattr(usage, "model_dump"):
            usage = usage.model_dump()
        self.last_response_metadata = {
            "finish_reason": self.last_finish_reason,
            "usage": usage,
            "model": meta.get("model_name") or meta.get("model") or model or getattr(self.llm, "model_name", None),
        }
        return self._message_text(resp)

    def think_complete(
        self,
        messages: List[Dict[str, str]],
        temperature: float | None = None,
        max_tokens: int | None = None,
        *,
        return_metadata: bool = False,
        model: str | None = None,
        role: str | None = None,
        response_format: dict | None = None,
    ) -> str | dict | None:
        """带元数据的调用方负责处理截断，纯文本调用禁止交付截断结果。"""
        self.last_response_metadata = {}
        self.last_finish_reason = None
        with model_request_errors():
            role_options = {}
            import config as cfg
            if role:
                role_options = cfg.planning_role_config(role)
            budget = max_tokens if max_tokens is not None else role_options.get(
                "max_tokens", cfg.MOA_PLANNING_MAX_TOKENS)
            selected_model = model or role_options.get("model")
            selected_temperature = (temperature if temperature is not None else
                                    role_options.get("temperature", 0.0))
            # bind 更换角色模型后，原客户端的能力信息不再适用。
            if not selected_model or selected_model == getattr(self, "model", None):
                budget = self._output_budget(budget)
            previous_model = getattr(self, "_active_model", None)
            self._active_model = selected_model
            try:
                content = self._invoke_text(
                    messages,
                    temperature=selected_temperature,
                    max_tokens=budget,
                    extra_body=role_options.get("request_options"),
                    response_format=response_format,
                )
            finally:
                self._active_model = previous_model
            result = {"content": content, **getattr(self, "last_response_metadata", {})}
            if selected_model and not result.get("model"):
                result["model"] = selected_model
            self._check_finish(allow_truncated=return_metadata)
            if return_metadata:
                return result
            return content or None


__all__ = [
    "ModelTransport",
    "format_llm_api_error",
    "set_llm_override",
    "reset_llm_override",
    "llm_override_context",
    "get_llm_override",
]
