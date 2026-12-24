"""C 模型请求共用核心传输，独立处理视觉配置和回复截断重试。"""
from __future__ import annotations
import time
from typing import Any
from src.model_transport import ModelTransport, get_llm_override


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

    def think_complete(self, messages: list[dict[str, Any]], temperature: float = 0.0,
                       max_tokens: int = 8192, *, retry_truncation: bool = True) -> str | None:
        budget = {"requested": max_tokens, "applied": None, "status": "pending"}
        record = {"status": "pending", "requested_model": self.model,
                  "temperature": temperature, "token_budget": budget}
        started = time.monotonic()
        try:
            current = self._output_budget(max_tokens)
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
