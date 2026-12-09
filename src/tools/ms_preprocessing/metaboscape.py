"""Import a MetaboScape bucket-table export; does not run the software."""
from src.tools.ms_preprocessing._vendor_result_import import import_vendor_feature_table


def import_metaboscape_results_impl(
    input_file: str,
    output_dir: str,
    feature_id_column: str,
    mz_column: str,
    rt_column: str,
    sample_columns: dict[str, str],
    rt_unit: str,
) -> dict:
    """Import an explicitly mapped MetaboScape CSV/XLS bucket table."""
    return import_vendor_feature_table(
        source_tool="MetaboScape",
        input_file=input_file,
        output_dir=output_dir,
        feature_id_column=feature_id_column,
        mz_column=mz_column,
        rt_column=rt_column,
        sample_columns=sample_columns,
        rt_unit=rt_unit,
    )
