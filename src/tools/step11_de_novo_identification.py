"""Compatibility alias for :mod:`src.tools.identification._de_novo`; implementation has moved."""

import importlib
import sys

_implementation = importlib.import_module("src.tools.identification._de_novo")
sys.modules[__name__] = _implementation
