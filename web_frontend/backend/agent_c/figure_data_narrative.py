"""Web import compatibility for shared Agent C figure narratives."""
from __future__ import annotations

import sys

from agent_c import figure_data_narrative as _shared_figure_data_narrative

sys.modules[__name__] = _shared_figure_data_narrative
