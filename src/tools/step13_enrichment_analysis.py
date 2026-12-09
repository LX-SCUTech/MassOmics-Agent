"""Compatibility alias for :mod:`src.tools.pathway_enrichment._enrichment`; implementation has moved."""

import importlib
import sys

_implementation = importlib.import_module("src.tools.pathway_enrichment._enrichment")
sys.modules[__name__] = _implementation
