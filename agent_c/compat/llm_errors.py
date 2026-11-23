import re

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
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", {}) or {}
    public_headers = {name: _safe_error_text(headers[name]) for name in (
        "retry-after", "retry-after-ms", "x-request-id", "request-id", "cf-ray") if name in headers}
    return {"type": type(error).__name__, "status_code": getattr(error, "status_code", None),
            "response_headers": public_headers,
            "body": summary, "message": summary.get("message") or _safe_error_text(error)}

def safe_llm_error_summary(error):
    meta = safe_llm_error(error)
    status = f" HTTP {meta['status_code']}" if meta["status_code"] is not None else ""
    return f"{meta['type']}{status}: {meta['message']}"
