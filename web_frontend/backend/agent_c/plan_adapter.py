"""Web import compatibility for the shared Agent C plan adapter."""
from __future__ import annotations

import sys

from agent_c import plan_adapter as _shared_plan_adapter

sys.modules[__name__] = _shared_plan_adapter
