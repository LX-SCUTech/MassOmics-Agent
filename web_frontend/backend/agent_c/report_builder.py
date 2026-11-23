"""Web import compatibility for the shared Agent C report builder."""
from __future__ import annotations

import sys

from agent_c import report_builder as _shared_report_builder

sys.modules[__name__] = _shared_report_builder
