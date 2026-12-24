"""Lightweight model gateway identity helper shared by planning and transport clients."""

from urllib.parse import urlsplit
from uuid import uuid4


def gateway_session_headers(base_url: str, session_id: str | None = None) -> dict[str, str]:
    """Give each OpenCode Go client its own stable routing identity."""
    endpoint = urlsplit(base_url)
    if (endpoint.scheme == "https" and endpoint.hostname == "opencode.ai"
            and (endpoint.path == "/zen/go" or endpoint.path.startswith("/zen/go/"))):
        return {"x-opencode-session": session_id or str(uuid4())}
    return {}
