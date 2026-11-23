"""Web import compatibility for shared Agent C reproduction recipes."""
from __future__ import annotations

import sys

from agent_c import paper_reproduction as _shared_paper_reproduction

sys.modules[__name__] = _shared_paper_reproduction
