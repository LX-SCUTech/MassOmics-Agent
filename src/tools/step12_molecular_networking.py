"""Compatibility alias for :mod:`src.tools.identification._molecular_networking`; implementation has moved."""

import importlib
import sys

_implementation = importlib.import_module("src.tools.identification._molecular_networking")
sys.modules[__name__] = _implementation
