"""Web import compatibility for shared Agent C figure vision."""
from __future__ import annotations

import sys

from agent_c import figure_vision as _shared_figure_vision

sys.modules[__name__] = _shared_figure_vision
