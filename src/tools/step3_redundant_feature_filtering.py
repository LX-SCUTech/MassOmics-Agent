"""Compatibility alias for src.tools.ms_preprocessing.internal_methods.redundant_feature_filtering; implementation exists only there."""

if __name__ == "__main__":
    from runpy import run_module

    run_module("src.tools.ms_preprocessing.internal_methods.redundant_feature_filtering", run_name="__main__")
else:
    import sys
    from importlib import import_module

    sys.modules[__name__] = import_module("src.tools.ms_preprocessing.internal_methods.redundant_feature_filtering")
