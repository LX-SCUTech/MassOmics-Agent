"""Compatibility alias for src.tools.shared.conversion.thermo_rawfile_parser; implementation exists only there."""

if __name__ == "__main__":
    from runpy import run_module

    run_module("src.tools.shared.conversion.thermo_rawfile_parser", run_name="__main__")
else:
    import sys
    from importlib import import_module

    sys.modules[__name__] = import_module("src.tools.shared.conversion.thermo_rawfile_parser")
