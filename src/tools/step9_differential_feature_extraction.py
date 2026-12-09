"""Compatibility alias for src.tools.statistics.differential._legacy_extraction; implementation exists only there."""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("src.tools.statistics.differential._legacy_extraction")
