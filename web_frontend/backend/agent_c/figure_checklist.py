"""Web import compatibility for the shared Agent C figure checklist."""
from __future__ import annotations

import sys

from agent_c import figure_checklist as _shared_figure_checklist

sys.modules[__name__] = _shared_figure_checklist
