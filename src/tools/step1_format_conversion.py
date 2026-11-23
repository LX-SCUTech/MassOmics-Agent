# 数据转换
# 涉及到的工具：“Wizard", "ThermoRawFileParser", "msconvert", "OpenMS FileConverter",

import glob  # Unix 风格的文件名模式匹配，用于查找所有 .raw 文件
import os  # 操作系统接口：用于创建目录、路径拼接等
import subprocess  # 子进程管理：用于调用外部命令行工具

# ===== M15/M16: msconvert / OpenMS FileConverter / ProteoWizard 迁移至软件脚本，
# 此处 re-export 占位保持旧导入路径可用（单一事实来源，FR-S.4）=====
from src.tools.OpenMS import convert_raw_to_mzml_OpenMS_FileConverter_impl
from src.tools.ProteoWizard import (
    convert_raw_to_mzml_msconvert_impl,
    data_transformation_proteowizard_batch_impl,
    data_transformation_proteowizard_impl,
)


# ThermoRawFileParser
def convert_raw_to_mzml_ThermoRawFileParser_impl(input_dir: str, output_dir: str):
    """
    使用 ThermoRawFileParser 命令行工具，将 input_dir 下所有 .raw 文件批量转换为 .mzML 格式。
    ThermoRawFileParser 是 Thermo Fisher 官方推荐的跨平台转换工具。
    """
    os.makedirs(output_dir, exist_ok=True)
    output_abs = os.path.abspath(output_dir)

    raw_files = glob.glob(os.path.join(input_dir, "*.raw"))
    from src.platform_utils import resolve_thermo_rawfile_parser

    binary = resolve_thermo_rawfile_parser()
    if not binary:
        raise FileNotFoundError(
            "ThermoRawFileParser 不可用；请安装它或设置 MOA_THERMO_RAW_FILE_PARSER_PATH"
        )

    print("\nUsing data conversion tool: ThermoRawFileParser")
    print("Input format: .raw     |     Output format: mzML")

    success_count = 0
    failed_files = []

    for raw in raw_files:
        filename = os.path.basename(raw)
        name = os.path.splitext(filename)[0]
        print(f"Converting: {filename} -> {name}.mzML", end="")

        cmd = [
            binary,
            "-i", raw,
            "-o", output_dir,
            "-f", "mzML"
        ]
        try:
            subprocess.run(cmd, capture_output=True, check=True)
            print("     ✅ Success")
            success_count += 1
        except subprocess.CalledProcessError as e:
            err_msg = e.stderr.strip() if e.stderr else str(e)
            print(f"     ❌ Failed: {err_msg}")
            failed_files.append(filename)

    print(f"Conversion complete:     Success: {success_count}/{len(raw_files)}")
    if failed_files:
        print(f"  Failed files: {', '.join(failed_files)}")
    print(f"Output directory: {output_abs}")



if __name__ == "__main__":
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    raw_base = os.environ.get("MOA_RAW_INPUT_DIR", os.path.join(project_root, "inputspace", "raw"))
    mzml_base = os.environ.get(
        "MOA_CONVERSION_OUTPUT_DIR", os.path.join(project_root, "outputspace", "data_conversion")
    )

    # ThermoRawFileParser: 批量转换 .raw -> .mzML（Thermo 专用）
    convert_raw_to_mzml_ThermoRawFileParser_impl(
        input_dir=f"{raw_base}",
        output_dir=f"{mzml_base}/mzml_thermo"
    )

    # msconvert: 批量转换 .raw -> .mzML（通用，通过 Docker 运行）
    convert_raw_to_mzml_msconvert_impl(
        input_dir=f"{raw_base}",
        output_dir=f"{mzml_base}/mzml_msconvert"
    )

    # OpenMS FileConverter: 批量格式互转（需先安装 openms: conda install -c conda-forge openms）
    convert_raw_to_mzml_OpenMS_FileConverter_impl(
        input_dir=f"{mzml_base}/mzml_msconvert",
        output_dir=f"{mzml_base}/mzml_openms",
        input_format=".mzML",
        output_format="mzXML",
    )

    # ProteoWizard 完整转换管道（峰拾取 + 过滤 + 压缩）
    data_transformation_proteowizard_impl(
        input_dir=f"{raw_base}",
        output_dir=f"{mzml_base}/mzml_proteowizard",
        input_format=".raw",
        output_format="mzML",
        peak_picking=True,
        peak_picking_algorithm="vendor",
        peak_picking_ms_level="1-",
        ms_level="1-",
        precision_64=True,
    )

    # ProteoWizard 批量转换多个目录
    data_transformation_proteowizard_batch_impl(
        input_dirs=[f"{raw_base}"],
        output_base_dir=f"{mzml_base}/batch_converted",
        input_format=".raw",
        output_format="mzML",
        peak_picking=True,
    )

    # 默认执行：msconvert 批量转换 .raw -> .mzML
    convert_raw_to_mzml_msconvert_impl(
        input_dir=f"{raw_base}",
        output_dir=f"{mzml_base}/mzml_msconvert"
    )
