"""Web import compatibility for the shared Agent C report insights."""
from __future__ import annotations

import sys

from agent_c import report_insights as _shared_report_insights

sys.modules[__name__] = _shared_report_insights
