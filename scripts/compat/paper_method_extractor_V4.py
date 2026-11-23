"""Compatibility constants for the legacy B catalog test.

The network crawler itself lives under ``temporary_script/`` and is not part of
the runtime pipeline. Keeping this import surface local avoids importing its
network client during catalog validation.
"""

from src.tool_catalog import get_keywords, get_pipeline_stages

KEYWORDS = get_keywords()
PIPELINE_STAGES = get_pipeline_stages()
