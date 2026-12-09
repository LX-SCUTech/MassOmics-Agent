# 数据转换
# 涉及到的工具：“Wizard", "ThermoRawFileParser", "msconvert", "OpenMS FileConverter",

import os  # 操作系统接口：用于创建目录、路径拼接等

# ===== M15/M16: msconvert / OpenMS FileConverter / ProteoWizard 迁移至软件脚本，
# 此处 re-export 占位保持旧导入路径可用（单一事实来源，FR-S.4）=====
from src.tools.OpenMS import convert_raw_to_mzml_OpenMS_FileConverter_impl
from src.tools.ProteoWizard import (
    convert_raw_to_mzml_msconvert_impl,
    data_transformation_proteowizard_batch_impl,
    data_transformation_proteowizard_impl,
)
from src.tools.shared.conversion.proteowizard import (
    RawConversionError,
    _discover_raw_files,
    _guard_conversion_target,
    _run_conversion_and_validate,
)


# ThermoRawFileParser
def convert_raw_to_mzml_ThermoRawFileParser_impl(
    input_dir: str,
    output_dir: str,
    peak_picking: bool = True,
):
    """使用 ThermoRawFileParser 将 ``input_dir`` 下所有 ``.raw`` 转为 mzML。

    ThermoRawFileParser 是 Thermo Fisher 官方推荐的跨平台转换工具；二进制通过
    ``src.platform_utils.resolve_thermo_rawfile_parser`` 解析。文件按文件名顺序
    逐个转换，使用文档化 CLI ``-f 1``（mzML）/ ``-f 2``（indexed mzML）。
    任何文件失败（启动错误、超时、非零退出码、输出缺失/为空/截断/非法/零谱图）
    都在批次结束后汇总抛出 ``RawConversionError``，不删除任何输入或输出。

    Args:
        input_dir: 含 ``.raw`` 文件的目录（扩展名大小写不敏感）。
        output_dir: mzML 输出目录（不存在时创建）。
        peak_picking: 默认 True 由解析器执行峰拾取（centroid，与既有行为一致）；
            False 时附加 ``--noPeakPicking``，保留 profile 数据（OpenMS 管道需要）。
    """
    from pathlib import Path

    input_abs = Path(input_dir).resolve()
    output_abs = Path(output_dir).resolve()

    # 先确认输入与目标状态，失败时不启动转换器、不创建输出目录。
    raw_files = _discover_raw_files(input_abs)
    if output_abs.exists() and not output_abs.is_dir():
        raise NotADirectoryError(f"输出路径已存在且不是目录: {output_abs}")
    for raw in raw_files:
        _guard_conversion_target(output_abs, f"{raw.stem}.mzML")

    from src.platform_utils import resolve_thermo_rawfile_parser

    binary = resolve_thermo_rawfile_parser()
    if not binary:
        raise FileNotFoundError(
            "ThermoRawFileParser 不可用；请安装它或设置 MOA_THERMO_RAW_FILE_PARSER_PATH"
        )

    print("\nUsing data conversion tool: ThermoRawFileParser")
    print("Input format: .raw     |     Output format: mzML")
    print(f"Peak picking: {'centroid (default parser peak picking)' if peak_picking else 'profile (--noPeakPicking)'}")

    output_abs.mkdir(parents=True, exist_ok=True)

    success_count = 0
    failures: list[tuple[str, str]] = []

    for raw in raw_files:
        filename = raw.name
        output_name = f"{raw.stem}.mzML"
        print(f"Converting: {filename} -> {output_name}", end="")
        output_path = output_abs / output_name

        cmd = [
            binary,
            "-i", str(raw),
            "-o", str(output_abs),
            "-f", "1",  # 文档化格式编号：1 = mzML（2 = indexed mzML）
        ]
        if not peak_picking:
            cmd.append("--noPeakPicking")

        try:
            spectra = _run_conversion_and_validate(cmd, output_path)
        except RuntimeError as exc:
            print(f"     ❌ Failed: {exc}")
            failures.append((filename, str(exc)))
            continue

        print(f"     ✅ Success ({spectra} spectra)")
        success_count += 1

    print(f"Conversion complete:     Success: {success_count}/{len(raw_files)}")
    print(f"Output directory: {output_abs}")
    if failures:
        print(f"  Failed files: {', '.join(name for name, _ in failures)}")
        raise RawConversionError(
            "ThermoRawFileParser", [f"{name}: {reason}" for name, reason in failures]
        )



if __name__ == "__main__":
    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..", ".."))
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
