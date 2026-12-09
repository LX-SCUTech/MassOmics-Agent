"""Compatibility alias for src.tools.statistics.validation._fold_validation; implementation exists only there."""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("src.tools.statistics.validation._fold_validation")
