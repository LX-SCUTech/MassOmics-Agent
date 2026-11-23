"""Web import compatibility for the shared Agent C runner."""
from __future__ import annotations

import sys

from agent_c import runner as _shared_runner

sys.modules[__name__] = _shared_runner
