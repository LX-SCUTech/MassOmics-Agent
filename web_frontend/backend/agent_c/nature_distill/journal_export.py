"""Web import compatibility for the shared figure exporter."""
from __future__ import annotations

import sys

from agent_c.plotting import journal_export as _shared_journal_export

sys.modules[__name__] = _shared_journal_export
