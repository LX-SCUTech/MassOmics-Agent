"""Compatibility alias for :mod:`src.tools.identification._library_matching`; implementation has moved."""

import importlib
import sys

_implementation = importlib.import_module("src.tools.identification._library_matching")
sys.modules[__name__] = _implementation
