# Shared conversion

`proteowizard.py` contains the unique msconvert/ProteoWizard implementation;
`thermo_rawfile_parser.py` contains Thermo conversion and the legacy conversion example.
Legacy root modules remain aliases of these modules, including private helpers.
Existing native/container selection and explicit input/output paths are preserved.


## Enabled RAW conversion pre-step

The public MCP names `convert_raw_to_mzml_msconvert` and
`convert_raw_to_mzml_ThermoRawFileParser` are restored as `00_data_conversion`.
They accept `input_dir`, `output_dir`, and optional `peak_picking` (default `true`).
Use `false` to preserve profile spectra for the current OpenMS preprocessing chain.
Existing mzML input skips conversion. ThermoRawFileParser accepts Thermo RAW only;
its CLI output format is passed as `-f 1` (mzML).

Both producers discover `.raw` case-insensitively, process files sequentially and
refuse existing target outputs. `_mzml_validation.py` checks complete plain/indexed
mzML XML and matching nonzero spectrum counts with bounded-memory parsing. This
structural check does not establish downstream reader compatibility or numerical
scientific correctness. Failed/missing/truncated outputs raise an error and remain
available for diagnosis. Input files and instrument metadata are never rewritten.
