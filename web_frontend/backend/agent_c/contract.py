"""Web import compatibility for the shared Agent C contract."""
from __future__ import annotations

import sys

from agent_c import contract as _shared_contract

sys.modules[__name__] = _shared_contract
