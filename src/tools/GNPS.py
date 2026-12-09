"""Compatibility alias for :mod:`src.tools.identification._gnps`; implementation has moved."""

import importlib
import sys

_implementation = importlib.import_module("src.tools.identification._gnps")
sys.modules[__name__] = _implementation
