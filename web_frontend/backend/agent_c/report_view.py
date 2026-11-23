"""Web import compatibility for the shared Agent C report viewer."""
from __future__ import annotations

import sys

from agent_c import report_view as _shared_report_view

sys.modules[__name__] = _shared_report_view

