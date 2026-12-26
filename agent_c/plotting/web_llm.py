"""C 模型请求共用核心传输，独立处理视觉配置和回复截断重试。"""
from __future__ import annotations
import time
from typing import Any
from src.llm_security import ContextBudgetError
from src.model_transport import ModelTransport, get_llm_override

_IMAGE_TOKEN_ALLOWANCE = 1024


def _estimate_text_tokens(text: str) -> int:
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii = len(text) - ascii_chars
    return int(ascii_chars / 3.5 + non_ascii * 1.2) + 1


def _estimate_message_tokens(messages: list[dict[str, Any]]) -> int:
    total = 0
    for msg in messages or ():
        total += 4  # framing overhead
        content = msg.get("content") if isinstance(msg, dict) else msg
        if isinstance(content, str):
            total += _estimate_text_tokens(content)
        elif isinstance(content, list):
            for block in content:
                if isinstance(block, str):
                    total += _estimate_text_tokens(block)
                elif isinstance(block, dict):
                    btype = block.get("type")
                    if btype in {"image_url", "input_image"}:
                        total += _IMAGE_TOKEN_ALLOWANCE
                    else:
                        total += _estimate_text_tokens(str(block.get("text") or ""))
    return total


def _vision_model() -> str | None:
    import config as cfg

    m = cfg._setting("MASSAGENT_VISION_MODEL").strip()
    return m or None


def _deployment_options(model=None, api_key=None, base_url=None):
    import config as cfg

    return cfg.report_model_options(model=model, api_key=api_key, base_url=base_url,
                                    override=get_llm_override())


class WebLLMClient(ModelTransport):
    def __init__(self, model=None, timeout=None, *, api_key=None, base_url=None):
        super().__init__(timeout=timeout, **_deployment_options(model, api_key, base_url))

    def _retry_budget(self, current, usage, record):
        """只用同一输入的实际用量推算余量，图片也由供应商计数。"""
        budget = self._output_budget(current * 2)
        profile = getattr(self.llm, "profile", None) or {}
        if isinstance(profile, dict):
            window = profile.get("context_window") or profile.get("max_input_tokens")
            if type(window) is int and window > 0:
                record["context_window"] = window
                used = usage.get("input_tokens", usage.get("prompt_tokens")) if isinstance(usage, dict) else None
                if type(used) is not int or used <= 0:
                    record["retry_skipped"] = "unknown_input_tokens"
                    return current
                record["input_tokens"] = used
                budget = min(budget, window - used)
        if budget <= current:
            record["retry_skipped"] = "no_larger_budget"
        return budget

    def _check_input_budget(self, messages: list[dict[str, Any]], output_budget: int,
                            record: dict[str, Any]) -> None:
        profile = getattr(self.llm, "profile", None) or {}
        if not isinstance(profile, dict):
            record["budget_check"] = "unbounded_no_profile"
            return
        max_input = profile.get("max_input_tokens")
        context_window = profile.get("context_window")
        has_input = type(max_input) is int and max_input > 0
        has_window = type(context_window) is int and context_window > 0
        if not has_input and not has_window:
            record["budget_check"] = "unbounded_no_profile"
            return
        estimated = _estimate_message_tokens(messages)
        record["estimated_input_tokens"] = estimated
        if has_input:
            record["max_input_tokens"] = max_input
            if estimated > max_input:
                record["budget_check"] = "exceeded_max_input_tokens"
                raise ContextBudgetError(
                    f"模型请求预计超过输入上限（估算约 {estimated} tokens，上限 {max_input}）。请精简输入证据。"
                )
        if has_window:
            record["context_window"] = context_window
            if estimated + output_budget > context_window:
                record["budget_check"] = "exceeded_context_window"
                raise ContextBudgetError(
                    f"模型请求预计超过上下文窗口（估算输入约 {estimated} + 输出预留 {output_budget} tokens，上限 {context_window}）。请精简输入证据。"
                )
        record["budget_check"] = "passed"

    def think_complete(self, messages: list[dict[str, Any]], temperature: float = 0.0,
                       max_tokens: int = 8192, *, retry_truncation: bool = True) -> str | None:
        budget = {"requested": max_tokens, "applied": None, "status": "pending"}
        record = {"status": "pending", "requested_model": self.model,
                  "temperature": temperature, "token_budget": budget}
        started = time.monotonic()
        try:
            current = self._output_budget(max_tokens)
            self._check_input_budget(messages, current, record)
            for attempt in range(2):
                budget.update(applied=current, status="applied")
                response = super().think_complete(messages, temperature=temperature,
                                                  max_tokens=current, return_metadata=True)
                text = response.pop("content")
                if attempt or not retry_truncation or response["finish_reason"] != "length":
                    break
                larger = self._retry_budget(current, response["usage"], budget)
                if larger <= current:
                    break
                record.update(first_finish_reason="length", truncation_retry=larger)
                current = larger

            record.update(response, content_chars=len(text))
            if self.last_finish_reason == "length" or not text:
                reason = "truncated" if self.last_finish_reason == "length" else "empty_response"
                record.update(status="incomplete", reason=reason)
                if attempt:
                    record["retry_error"] = reason
                return None
            record["status"] = "completed"
            return text
        except ContextBudgetError:
            record.update(status="budget_exceeded", finish_reason=self.last_finish_reason)
            raise
        except Exception:
            record.update(status="failed", finish_reason=self.last_finish_reason)
            raise
        finally:
            record["elapsed_seconds"] = time.monotonic() - started
            self.last_response_metadata = record

    def _invoke_text(self, messages, *, temperature, max_tokens, extra_body=None,
                     response_format=None):
        if str(self.model).lower().startswith("deepseek"):
            extra_body = dict(extra_body or {})
            extra_body.pop("enable_thinking", None)
            extra_body["thinking"] = {"type": "disabled"}
        return super()._invoke_text(messages, temperature=temperature,
                                    max_tokens=max_tokens, extra_body=extra_body,
                                    response_format=response_format)
