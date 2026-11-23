"""Web import compatibility for shared Agent C figure cards."""
from __future__ import annotations

import sys

from agent_c import figure_ecb as _shared_figure_ecb

sys.modules[__name__] = _shared_figure_ecb
