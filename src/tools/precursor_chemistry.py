"""Compatibility alias for src.tools.shared.precursor_chemistry; implementation exists only there."""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("src.tools.shared.precursor_chemistry")
