"""Compatibility alias for src.tools.ms_preprocessing.internal_methods.isotope_identification; implementation exists only there."""

import sys
from importlib import import_module

sys.modules[__name__] = import_module("src.tools.ms_preprocessing.internal_methods.isotope_identification")
