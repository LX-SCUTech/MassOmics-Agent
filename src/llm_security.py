"""用户自备 LLM API 的校验与脱敏（防 SSRF、防 Key 泄露到日志/错误）。"""
from __future__ import annotations

import ipaddress
import re
import socket
from contextlib import contextmanager
from urllib.parse import urlparse

# 部分序列化的异常可能缺失引号或括号。命中敏感内容时隐藏整段，避免漏出后半段。
_SENSITIVE_RE = re.compile(
    r"""(?ix)reasoning_content|image_url|input_image|data:[^,\s]*;base64
        |\bbearer\s+|\bsk-|[a-z0-9_/-]{32,}
        |(?:api[_-]?key|(?:access[_-]?|refresh[_-]?)?token|authorization|secret|password|image)
         ["']?\s*[:=]"""
)

# 已知公网 OpenAI 兼容端点：跳过 DNS/私网解析限制
_TRUSTED_LLM_HOSTS = frozenset(
    {
        "dashscope.aliyuncs.com",
        "api.deepseek.com",
        "api.openai.com",
        "api.siliconflow.cn",
        "api.moonshot.cn",
        "open.bigmodel.cn",
        "api.anthropic.com",
        "generativelanguage.googleapis.com",
    }
)


def redact_secrets(text: str) -> str:
    """从日志和异常文案中清除凭据、推理文本及多模态载荷。"""
    text = str(text or "")
    return "[redacted]" if _SENSITIVE_RE.search(text) else text[:500]


class ModelRequestError(RuntimeError):
    """可安全显示的模型错误，只使用固定提示及经过校验的 HTTP 状态码。"""


class ContextBudgetError(ModelRequestError):
    """不可重试的上下文预算超限异常（本地发送前超限或服务端明确上下文/载荷超限）。"""


def is_context_budget_error(exc: BaseException) -> bool:
    """Return True when an exception indicates a hard request/context size overflow."""
    if isinstance(exc, ContextBudgetError):
        return True
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(error, dict):
        error = {}
    message = error.get("message") or getattr(exc, "message", None) or str(exc)
    if type(status) is not int or not 400 <= status <= 599:
        match = re.search(r"(?i)^(?:error code:\s*|http\s+|status(?:_code)?[=: ]+)?([45]\d\d)\b",
                          str(message).strip())
        status = int(match[1]) if match else None
    code = error.get("code") or getattr(exc, "code", None)
    hint = f"{type(exc).__name__} {code} {redact_secrets(message)}".lower()
    if status == 413 or "payload too large" in hint:
        return True
    return any(word in hint for word in (
        "context length", "context_length", "maximum context",
        "prompt is too long", "input too long",
    ))


def format_llm_api_error(exc: BaseException) -> str:
    """仅用服务商错误做分类，不拼接响应正文、请求参数或异常原文。"""
    if isinstance(exc, ModelRequestError):
        return str(exc)
    status = getattr(exc, "status_code", None)
    body = getattr(exc, "body", None)
    error = body.get("error", body) if isinstance(body, dict) else {}
    if not isinstance(error, dict):
        error = {}
    message = error.get("message") or getattr(exc, "message", None) or str(exc)
    if type(status) is not int or not 400 <= status <= 599:
        match = re.search(r"(?i)^(?:error code:\s*|http\s+|status(?:_code)?[=: ]+)?([45]\d\d)\b",
                          str(message).strip())
        status = int(match[1]) if match else None
    code = error.get("code") or getattr(exc, "code", None)
    hint = f"{type(exc).__name__} {code} {redact_secrets(message)}".lower()
    suffix = f"（HTTP {status}）" if status else ""
    if status == 401 or "invalid_api_key" in hint or "incorrect api key" in hint:
        return f"模型服务认证失败{suffix}。请检查 API Key 与服务地址。"
    if status == 402 or any(word in hint for word in (
            "arrearage", "overdue-payment", "欠费", "insufficient balance", "payment required")):
        return f"模型服务余额不足或需要付费{suffix}。请检查服务商账户余额。"
    if status == 429 or "rate limit" in hint or "quota" in hint:
        return f"调用频率或配额超限{suffix}。请稍后重试或检查账户额度。"
    if status == 413 or "payload too large" in hint:
        return f"模型请求过大{suffix}。请减少输入内容。"
    if any(word in hint for word in ("context length", "context_length", "maximum context",
                                     "prompt is too long", "input too long")):
        return f"模型请求超过上下文上限{suffix}。请检查输入长度和输出额度。"
    if "max_tokens" in hint or "max_completion_tokens" in hint:
        return f"模型服务拒绝了输出额度设置{suffix}。请核对模型支持的输出上限。"
    if "timeout" in hint or "timed out" in hint:
        return f"模型请求超时{suffix}。请检查服务状态或调整 LLM_TIMEOUT。"
    if any(word in hint for word in ("connect", "network", "name or service not known")):
        return f"无法连接模型服务{suffix}。请检查网络与 Base URL。"
    return f"模型服务请求失败{suffix}。请检查服务状态和请求配置。"


@contextmanager
def model_request_errors():
    """在 SDK 边界截断原始异常链，避免日志和上层诊断重新输出载荷。"""
    try:
        yield
    except ContextBudgetError:
        raise
    except ModelRequestError:
        raise
    except Exception as exc:
        if is_context_budget_error(exc):
            raise ContextBudgetError(format_llm_api_error(exc)) from None
        raise ModelRequestError(format_llm_api_error(exc)) from None


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_llm_base_url(base_url: str | None, *, allow_empty: bool = True) -> str | None:
    """校验用户自定义 Base URL，阻止内网/元数据 SSRF。

    返回规范化 URL（无尾斜杠）；空且允许时返回 None。
    """
    raw = (base_url or "").strip()
    if not raw:
        if allow_empty:
            return None
        raise ValueError("请填写 Base URL")

    parsed = urlparse(raw)
    if parsed.scheme not in {"https", "http"}:
        raise ValueError("Base URL 仅支持 http/https")
    if not parsed.hostname:
        raise ValueError("Base URL 无效：缺少主机名")
    if parsed.username or parsed.password:
        raise ValueError("Base URL 不应包含用户名/密码，请把密钥填到 API Key")
    if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1"}:
        raise ValueError("非本机地址请使用 https://")

    host = parsed.hostname.lower().rstrip(".")
    # 阻断云元数据常见主机名
    if host in {"metadata.google.internal", "metadata", "169.254.169.254"}:
        raise ValueError("禁止访问云元数据地址")

    # 本机 Ollama 等：仅允许 localhost / 127.0.0.1
    if host in {"localhost", "127.0.0.1"}:
        return raw.rstrip("/")

    # 直接写 IP
    try:
        ip = ipaddress.ip_address(host)
        if _is_blocked_ip(ip):
            raise ValueError("禁止使用内网/回环 IP 作为 LLM Base URL")
    except ValueError as exc:
        if "禁止" in str(exc):
            raise
        # 不是 IP，继续按域名处理
        pass

    if host not in _TRUSTED_LLM_HOSTS:
        # 解析 DNS，拒绝落到私网
        try:
            infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
        except socket.gaierror as exc:
            raise ValueError(f"无法解析 Base URL 主机名：{host}") from exc
        for info in infos:
            sockaddr = info[4]
            try:
                ip = ipaddress.ip_address(sockaddr[0])
            except ValueError:
                continue
            if _is_blocked_ip(ip):
                raise ValueError(f"主机 {host} 解析到内网地址，已拒绝（防 SSRF）")

    # 规范化：去掉末尾 /
    cleaned = raw.rstrip("/")
    return cleaned


def assert_safe_llm_override(
    *,
    api_key: str | None = None,
    base_url: str | None = None,
) -> tuple[str | None, str | None]:
    """用于 chat/probe：规范化并校验用户覆盖项。"""
    key = (api_key or "").strip() or None
    if key and len(key) > 512:
        raise ValueError("API Key 过长")
    if key and any(ch in key for ch in ("\n", "\r", "\x00")):
        raise ValueError("API Key 含非法字符")
    url = validate_llm_base_url(base_url, allow_empty=True)
    return key, url


__all__ = [
    "redact_secrets", "format_llm_api_error", "ModelRequestError", "model_request_errors",
    "validate_llm_base_url",
    "assert_safe_llm_override",
]
