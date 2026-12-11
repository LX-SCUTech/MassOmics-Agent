"""C transport over the deployment Web client, preserving per-request settings.

The legacy src LLM client does not accept raise_on_error. Keep A/B's client
unchanged and use the existing Web transport, which already propagates errors.
"""
from __future__ import annotations
import time
from typing import Any
from web_frontend.backend.web_llm import WebLLMClient as DeploymentClient

class WebLLMClient(DeploymentClient):
    def _invoke_text(self, messages, *, temperature, max_tokens, extra_body=None,
                     response_format=None):
        self.last_response_metadata["token_budget"].update(applied=max_tokens, status="applied")
        if str(self.model).lower().startswith("deepseek"):
            extra_body = dict(extra_body or {})
            extra_body.pop("enable_thinking", None)
            extra_body["thinking"] = {"type": "disabled"}
        text = super()._invoke_text(messages, temperature=temperature,
                                   max_tokens=max_tokens, extra_body=extra_body,
                                   response_format=response_format)
        if text:
            self.last_response_metadata["finish_reason"] = self.last_finish_reason
        return text

    def think_complete(self, messages: list[dict[str, Any]], temperature: float = 0.0,
                       max_tokens: int = 8192) -> str | None:
        self.last_response_metadata = {
            "status": "pending", "requested_model": self.model,
            "temperature": temperature,
            "token_budget": {"requested": max_tokens, "applied": None,
                             "status": "legacy_not_applied"},
        }
        started = time.monotonic()
        try:
            result = super().think_complete(messages, temperature=temperature, max_tokens=max_tokens)
            if self.last_finish_reason == "length":
                truncated = result
                truncated_metadata = dict(self.last_response_metadata)
                truncated_metadata["token_budget"] = dict(self.last_response_metadata["token_budget"])
                result = self._invoke_text(
                    messages, temperature=temperature, max_tokens=max_tokens * 2,
                    extra_body={"enable_thinking": False},
                )
                if not result:
                    result = truncated
                    self.last_response_metadata = truncated_metadata
                    self.last_finish_reason = "length"
        except Exception:
            self.last_response_metadata["status"] = "failed"
            raise
        finally:
            self.last_response_metadata["elapsed_seconds"] = time.monotonic() - started
        self.last_response_metadata.update(status="completed", content_chars=len(result or ""))
        self.last_response_metadata.setdefault("finish_reason", self.last_finish_reason)
        return result
