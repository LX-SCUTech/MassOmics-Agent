"""Web import compatibility for the shared Agent C plotting pipeline."""
from __future__ import annotations

import sys

from agent_c import figure_pipeline as _shared_figure_pipeline

sys.modules[__name__] = _shared_figure_pipeline
