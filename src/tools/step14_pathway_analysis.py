"""Compatibility alias for :mod:`src.tools.pathway_enrichment._database_ora`; implementation has moved."""

import importlib
import sys

_implementation = importlib.import_module("src.tools.pathway_enrichment._database_ora")
sys.modules[__name__] = _implementation
