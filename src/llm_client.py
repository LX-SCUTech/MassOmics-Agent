import os
import re
from urllib.parse import urlsplit
from uuid import uuid4

from openai import OpenAI


def gateway_session_headers(base_url: str, session_id: str | None = None) -> dict[str, str]:
    """Give each OpenCode Go client its own stable routing identity."""
    endpoint = urlsplit(base_url)
    if (endpoint.scheme == 'https' and endpoint.hostname == 'opencode.ai'
            and (endpoint.path == '/zen/go' or endpoint.path.startswith('/zen/go/'))):
        return {'x-opencode-session': session_id or str(uuid4())}
    return {}


def _safe_error_text(value):
    text = str(value or "")
    if "reasoning_content" in text.casefold():
        return "Response details withheld (reasoning channel is not logged)."
    text = re.sub(r"data:[^,\s]+;base64,[A-Za-z0-9+/=\r\n]+", "[image data redacted]", text)
    text = re.sub(r"(?i)Bearer\s+[^\s'\"]+|sk-[A-Za-z0-9_-]+", "[credential redacted]", text)
    text = re.sub(r"(?i)((?:api_key|access_token|authorization|secret)[\"']?\s*[:=]\s*)[\"']?[^\s,}\"']+",
                  r"\1[redacted]", text)
    return text[:500]


def safe_llm_error(error):
    """Keep diagnostic type/status and public error fields, never SDK request bodies."""
    body = getattr(error, "body", None)
    record = body.get("error", body) if isinstance(body, dict) else {}
    summary = {key: _safe_error_text(record[key]) for key in ("type", "code", "param", "message")
               if isinstance(record, dict) and record.get(key) is not None}
    return {"type": type(error).__name__, "status_code": getattr(error, "status_code", None),
            "body": summary, "message": summary.get("message") or _safe_error_text(error)}


def safe_llm_error_summary(error):
    meta = safe_llm_error(error)
    status = f" HTTP {meta['status_code']}" if meta["status_code"] is not None else ""
    return f"{meta['type']}{status}: {meta['message']}"


class LLM_Client:
    """通用 LLM 调用客户端，支持 OpenAI 兼容接口。"""

    def __init__(self, model: str = None, apiKey: str = None, baseUrl: str = None, timeout: int = None):
        # 显式传入的参数优先，否则回退到 .env。
        # 修复前 model 参数被忽略（self.model 直接读 .env），导致 primary/secondary
        # 永远使用同一个 LLM_MODEL_ID —— 双 LLM 交叉验证的"独立性"是假的。
        self.model = model or os.getenv("LLM_MODEL_ID")
        apiKey = apiKey or os.getenv("LLM_API_KEY")
        baseUrl = baseUrl or os.getenv("LLM_BASE_URL")
        timeout = timeout or int(os.getenv("LLM_TIMEOUT", 60))

        if not all([self.model, apiKey, baseUrl]):
            raise ValueError("模型ID、API密钥和服务地址必须被提供或在.env文件中定义。")

        self.client = OpenAI(api_key=apiKey, base_url=baseUrl, timeout=timeout, max_retries=0,
                             default_headers=gateway_session_headers(baseUrl))

    def think(self, messages: list[dict[str, str]], temperature: float = 0, *, raise_on_error: bool = False):
        """调用大语言模型进行思考，返回流式响应拼接结果。"""
        self.last_response_metadata = {"status": "started", "model": self.model,
                                       "requested_model": self.model, "response_model": None,
                                       "temperature": temperature,
                                       "stream_chunks": 0, "content_chunks": 0, "content_chars": 0,
                                       "reasoning_channel_seen": False, "finish_reason": None, "usage": {}}
        try:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                temperature=temperature,
                stream=True,
            )

            collected_content = []
            for chunk in response:
                self.last_response_metadata["stream_chunks"] += 1
                response_model = getattr(chunk, "model", None)
                if isinstance(response_model, str) and response_model:
                    self.last_response_metadata["response_model"] = response_model
                usage = getattr(chunk, "usage", None)
                if usage is not None:
                    self.last_response_metadata["usage"] = {
                        key: getattr(usage, key) for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                        if isinstance(getattr(usage, key, None), int)}
                # OpenAI-compatible streams may end with a usage-only chunk.
                # It has no choices and must not discard the preceding response.
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                if getattr(choice, "finish_reason", None) is not None:
                    self.last_response_metadata["finish_reason"] = choice.finish_reason
                self.last_response_metadata["reasoning_channel_seen"] |= bool(
                    getattr(choice.delta, "reasoning_content", None))
                content = choice.delta.content or ""
                if not isinstance(content, str):
                    raise TypeError("Unsupported public response content type")
                if content:
                    self.last_response_metadata["content_chunks"] += 1
                    self.last_response_metadata["content_chars"] += len(content)
                print(content, end="", flush=True)
                collected_content.append(content)
            print()
            content = "".join(collected_content)
            self.last_response_metadata["status"] = "completed" if content else "empty"
            return content

        except Exception as e:
            self.last_response_metadata.update(status="failed", error=safe_llm_error(e))
            print(f"❌ 调用LLM API时发生错误: {safe_llm_error_summary(e)}")
            if raise_on_error:
                raise
            return None
