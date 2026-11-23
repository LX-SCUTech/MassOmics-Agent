"""C transport over the deployment Web client, preserving per-request settings.

The legacy src LLM client does not accept raise_on_error. Keep A/B's client
unchanged and use the existing Web transport, which already propagates errors.
"""
from __future__ import annotations
from typing import Any
from web_frontend.backend.web_llm import WebLLMClient as DeploymentClient

class WebLLMClient(DeploymentClient):
    def think_complete(self, messages: list[dict[str, Any]], temperature: float = 0.0,
                       max_tokens: int = 8192) -> str | None:
        self.last_response_metadata = {
            "status": "pending", "requested_model": self.model,
            "temperature": temperature,
            "token_budget": {"requested": max_tokens, "applied": None,
                             "status": "legacy_not_applied"},
        }
        try:
            result = self.think(messages, temperature=temperature, stream_to_stdout=False)
        except Exception:
            self.last_response_metadata["status"] = "failed"
            raise
        self.last_response_metadata.update(status="completed", content_chars=len(result or ""))
        return result
