"""Web import compatibility for the shared Agent C results inventory."""
from __future__ import annotations

import sys

from agent_c import results_inventory as _shared_results_inventory

sys.modules[__name__] = _shared_results_inventory
