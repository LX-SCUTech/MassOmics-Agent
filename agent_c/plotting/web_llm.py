"""C transport over the deployment Web client, preserving per-request settings.

The legacy src LLM client does not accept raise_on_error. Keep A/B's client
unchanged and use the existing Web transport, which already propagates errors.
"""
from __future__ import annotations
import json
import os
import time
from pathlib import Path
from typing import Any
from web_frontend.backend.web_llm import WebLLMClient as DeploymentClient

def _deployment_options(model=None, api_key=None, base_url=None):
    """Keep each endpoint paired with its own credentials and Web overrides."""
    import config as cfg
    from web_frontend.backend.web_llm import get_llm_override

    override = get_llm_override()
    def setting(name, default):
        value = os.getenv(name, "").strip()
        if name in cfg.LLM_DEFAULTED_FIELDS and value == default:
            value = ""
        return value or cfg._env.get(name, "")

    selected = (model or override.get("model") or setting("LLM_MODEL_ID", cfg.DEEPSEEK_MODEL))
    key = api_key or override.get("api_key") or setting("LLM_API_KEY", cfg.DEEPSEEK_API_KEY)
    endpoint = base_url or override.get("base_url") or setting("LLM_BASE_URL", cfg.DEEPSEEK_BASE_URL)
    planning_key = os.getenv("MOA_PLANNING_API_KEY") or cfg.MOA_PLANNING_API_KEY
    planning_url = os.getenv("MOA_PLANNING_BASE_URL") or cfg.MOA_PLANNING_BASE_URL
    planning_model = os.getenv("MOA_PLANNING_MODEL") or cfg.MOA_PLANNING_MODEL
    # Offline deployments may supply a reference to the existing harness config.
    # Never discover credentials from unrelated installations.
    reference = os.getenv("MOA_PLANNING_HARNESS_CONFIG")
    if reference and not (key or planning_key):
        profile = json.loads(Path(reference).expanduser().read_text(encoding="utf-8"))["deepseek"]
        transport = cfg._load_planning_harness_profile({
            "settings_path": profile["settingsPath"], "credentials_path": profile["credentialsPath"],
        })
        planning_key = transport["api_key"]
        planning_url = transport["base_url"]
        planning_model = os.getenv("MOA_PLANNING_MODEL") or transport["model"]
    if not key and endpoint and endpoint.rstrip("/") != planning_url.rstrip("/"):
        raise ValueError("Explicit model endpoint requires a matching API key")
    return dict(model=selected or planning_model, api_key=key or planning_key,
                base_url=endpoint or planning_url)


class WebLLMClient(DeploymentClient):
    def __init__(self, model=None, timeout=None, *, api_key=None, base_url=None):
        super().__init__(timeout=timeout, **_deployment_options(model, api_key, base_url))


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
        except Exception:
            self.last_response_metadata["status"] = "failed"
            raise
        finally:
            self.last_response_metadata["elapsed_seconds"] = time.monotonic() - started
        self.last_response_metadata.update(status="completed", content_chars=len(result or ""))
        self.last_response_metadata.setdefault("finish_reason", self.last_finish_reason)
        return result
