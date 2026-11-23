"""MOA 格式转换器：将各种工具输出转换为 MOA 标准格式。"""
import os

from src.table_contracts import normalize_feature_table, read_table
from src.tool_schema import SCHEMA_REGISTRY, get_field_mapping


class FeatureTableConverter:
    """Compatibility entry point using the same read-only view as tool consumers."""

    @staticmethod
    def detect_format(csv_path: str) -> str | None:
        df = read_table(csv_path, nrows=1)
        if any(str(c).lower().startswith("datafile:") for c in df.columns):
            return "mzmine_v4_adap"
        keys = {str(c).strip().lower() for c in df.columns}
        if keys & {"into", "maxo", "mzmed", "rtmed"}:
            return "xcms_v3"
        try:
            normalize_feature_table(df, require_samples=False)
        except ValueError:
            return None
        return "moa_standard_v1"

    @staticmethod
    def convert_to_standard(input_csv: str, output_csv: str,
                            source_format: str | None = None) -> dict:
        if os.path.realpath(input_csv) == os.path.realpath(output_csv):
            raise ValueError("标准视图必须使用独立输出文件，不能覆盖原始特征表")
        source_format = source_format or FeatureTableConverter.detect_format(input_csv)
        if source_format is None:
            raise ValueError(f"无法识别特征表格式: {input_csv}")
        if source_format not in SCHEMA_REGISTRY:
            raise ValueError(f"未定义特征表格式: {source_format}")
        original = read_table(input_csv)
        frame, samples = normalize_feature_table(original, source_format=source_format)
        mapping = get_field_mapping(source_format, "moa_standard_v1")
        frame.to_csv(output_csv, index=False)
        return {"format_detected": source_format,
                "fields_mapped": dict(mapping.mappings) if mapping else {},
                "samples_count": len(samples)}


def convert_directory_to_standard(input_dir: str, output_dir: str) -> dict:
    """转换整个目录的特征表为标准格式。

    Parameters
    ----------
    input_dir : str
        输入目录（包含多个特征表 CSV）
    output_dir : str
        输出目录

    Returns
    -------
    dict
        转换统计 {total_files, converted, failed, format_counts}
    """
    import glob
    os.makedirs(output_dir, exist_ok=True)

    csv_files = glob.glob(os.path.join(input_dir, "*.csv"))
    converter = FeatureTableConverter()

    stats = {
        "total_files": len(csv_files),
        "converted": 0,
        "failed": 0,
        "format_counts": {}
    }

    for csv_file in csv_files:
        try:
            base_name = os.path.basename(csv_file)
            output_path = os.path.join(output_dir, base_name)

            result = converter.convert_to_standard(csv_file, output_path)

            fmt = result["format_detected"]
            stats["format_counts"][fmt] = stats["format_counts"].get(fmt, 0) + 1
            stats["converted"] += 1

            print(f"✓ 转换: {base_name} ({fmt})")

        except Exception as e:
            stats["failed"] += 1
            print(f"✗ 失败: {base_name} - {e}")

    return stats
