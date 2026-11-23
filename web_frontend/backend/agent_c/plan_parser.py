"""Web import compatibility for the shared Agent C plan parser."""
from __future__ import annotations

import sys

from agent_c import plan_parser as _shared_plan_parser

sys.modules[__name__] = _shared_plan_parser
