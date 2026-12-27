# src/tools/ms_preprocessing/openms.py
# OpenMS 软件平台族业务实现（P03 模块身份迁移的唯一实现位置）。
#
# 正式入口为 data_preprocessing_openms_impl。
# 2026-08-14 官方文档对齐轮（参照 test_py/XCMS 验证样式）：对照本机 OpenMS 3.5.0
# （-write_ini 导出的官方参数）修正参数名/取值、按官方文档扩展参数暴露、修复 bool
# 参数裸 flag 传参与 ms_levels 逗号解析等 bug。参数映射表见 test_py/OpenMS/sections/。
import base64
import csv
import glob
import os
import shlex
import shutil
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zlib

from ..shared.runtime_helpers import glob_ci


# ============================= 族内共享封装（FR-S.5） =============================
# OpenMS 官方 docker 镜像（信息性常量：当宿主机未安装 OpenMS 原生二进制时，
# 运维人员可借助该镜像提供 OpenMS 可执行文件。工具本身保持原生二进制调用，
# 不自动拉起 docker，以保持 D-11 要求的错误行为/错误信息不变）。
_OPENMS_DOCKER_IMAGE = "ghcr.io/openms/openms:latest"


def _resolve_openms_binary(binary: str, openms_path: str = "") -> str:
    """解析 OpenMS 可执行文件到可运行路径（族内 6 个工具共享，FR-S.5）。

    解析优先级（行为与原步骤脚本逐工具逻辑保持一致）：
      1. ``openms_path`` 参数非空：返回 ``os.path.join(openms_path, binary)``，
         与原代码 ``os.path.join(openms_path, "X") if openms_path else "X"`` 完全一致。
      2. 否则经 ``shutil.which(binary)`` 在 PATH 上定位（找到则返回绝对路径，
         同一二进制 + 同一参数，行为不变）。
      3. 兜底：返回裸二进制名，交给 ``subprocess`` 在执行时从 PATH 解析 ——
         复刻遗留行为（OpenMS 未安装时同样抛 ``FileNotFoundError``）。
         docker 镜像（``_OPENMS_DOCKER_IMAGE``）作为运维侧提供 OpenMS 的备选途径，
         不自动调用，避免改变错误路径与错误信息。
    """
    if openms_path:
        return os.path.join(openms_path, binary)
    found = shutil.which(binary)
    if found:
        return found
    return binary


def _openms_subprocess_env() -> dict[str, str]:
    """返回调用 OpenMS TOPP 工具的子进程环境，默认禁用启动联网更新检查。"""
    env = dict(os.environ)
    env.setdefault("OPENMS_DISABLE_UPDATE_CHECK", "ON")
    return env


def _require_nonempty_file(path: str, description: str) -> None:
    """Require an OpenMS output file to exist and contain data."""
    if not os.path.isfile(path) or os.path.getsize(path) == 0:
        raise RuntimeError(f"{description} was not produced or is empty: {path}")


def _write_featurexml_peak_table(feature_xml: str, output_csv: str) -> None:
    """Export top-level OpenMS features without mistaking subordinate peaks for features.

    FeatureXML_1_9.xsd positions dim=0/1 are RT (seconds) and m/z.
    The result remains a per-run peak table, not an aligned sample matrix.
    """
    import pandas as pd

    from src.table_contracts import normalize_feature_table

    root = ET.parse(feature_xml).getroot()
    feature_list = next((e for e in root if e.tag.rsplit("}", 1)[-1] == "featureList"), None)
    if feature_list is None:
        raise ValueError("featureXML 缺少 featureList")
    rows = []
    for feature in feature_list:
        if feature.tag.rsplit("}", 1)[-1] != "feature":
            continue
        positions, intensity, charge = {}, None, None
        for item in feature:
            tag = item.tag.rsplit("}", 1)[-1]
            if tag == "position":
                positions[item.get("dim")] = item.text
            elif tag == "intensity":
                intensity = item.text
            elif tag == "charge":
                charge = item.text
        if not feature.get("id") or set(positions) != {"0", "1"} or intensity is None:
            raise ValueError("featureXML 特征缺少 ID、m/z、RT 或 intensity")
        rows.append({"feature_id": feature.get("id"), "mz": positions["1"],
                     "rt_med": positions["0"], "intensity": intensity, "charge": charge})
    frame = pd.DataFrame(rows, columns=["feature_id", "mz", "rt_med", "intensity", "charge"])
    frame, _ = normalize_feature_table(frame, require_samples=False)
    frame["intensity"] = pd.to_numeric(frame["intensity"], errors="raise")
    frame.to_csv(output_csv, index=False)


def _write_consensus_feature_table(
    consensus_xml: str, output_csv: str, *, source_feature_files: list[str] | None = None,
) -> None:
    """Export the OpenMS consensusXML 1.7 measurement contract as a plain CSV.

    Schema: OpenMS/OpenMS share/OpenMS/SCHEMAS/ConsensusXML_1_7.xsd.
    Native TextExporter output is retained separately: it is a multi-section TSV.
    Missing map members remain missing, rather than becoming measured zeros.
    """
    import pandas as pd

    from src.table_contracts import normalize_feature_table, sample_name

    root = ET.parse(consensus_xml).getroot()
    def local(element):
        return element.tag.rsplit("}", 1)[-1]

    # FeatureLinker uses UNKNOWN when featureXML has no primary MS-run path.
    # Its unique_id still identifies the input FeatureMap; never guess by position.
    source_by_id = {}
    generated_centroids = {}
    for source_file in source_feature_files or []:
        source_root = ET.parse(source_file).getroot()
        source_id = source_root.get("id", "").removeprefix("fm_")
        if not source_id or source_id == "0":
            continue
        if source_id in source_by_id:
            raise ValueError("输入 featureXML map 唯一 ID 重复，不能恢复样本身份")
        source_by_id[source_id] = os.path.basename(source_file)
        # Only reverse our own PeakPicker path, with both map ID and path evidence.
        source_dir, filename = os.path.split(os.path.abspath(source_file))
        if os.path.basename(source_dir) == "featureXML":
            generated_centroids[source_id] = os.path.join(
                os.path.dirname(source_dir), "mzML_centroid", os.path.splitext(filename)[0] + "_centroid.mzML")
    maps = {}
    for element in root.iter():
        if local(element) != "map":
            continue
        map_id = element.get("id")
        raw_name = element.get("name", "").replace("\\", "/").rsplit("/", 1)[-1]
        uid = element.get("unique_id", "")
        if uid in generated_centroids and element.get("name") == generated_centroids[uid]:
            raw_name = os.path.splitext(source_by_id[uid])[0]
        elif not raw_name or raw_name.upper() == "UNKNOWN":
            raw_name = source_by_id.get(uid, "")
        # MapAligner uses <sample>_aligned.featureXML; remove only that known wrapper.
        if raw_name.lower().endswith(".featurexml"):
            raw_name = raw_name[:-len(".featureXML")]
            if raw_name.endswith("_aligned"):
                raw_name = raw_name[:-len("_aligned")]
        name = sample_name(raw_name)
        if map_id is None or not name or map_id in maps or name in maps.values():
            raise ValueError("consensusXML map ID/样本名缺失或重复")
        maps[map_id] = name
    if not maps:
        raise ValueError("consensusXML 缺少 map 样本身份，无法生成特征矩阵")
    rows = []
    for feature in root.iter():
        if local(feature) != "consensusElement":
            continue
        centroid = next((e for e in feature if local(e) == "centroid"), None)
        if centroid is None or not feature.get("id"):
            raise ValueError("consensusXML 特征缺少 centroid 或 ID")
        row = {"feature_id": feature.get("id"), "mz": centroid.get("mz"),
               "rt_med": centroid.get("rt"), "charge": feature.get("charge", "0"),
               **{name: float("nan") for name in maps.values()}}
        seen = set()
        for member in feature.iter():
            if local(member) != "element":
                continue
            map_id = member.get("map")
            if map_id not in maps or map_id in seen:
                raise ValueError("consensusXML 特征存在未知/重复样本映射")
            if member.get("it") is None:
                raise ValueError("consensusXML 特征缺少样本强度 it")
            seen.add(map_id)
            row[maps[map_id]] = member.get("it")
        rows.append(row)
    if not rows:
        raise ValueError("consensusXML 没有可导出的共识特征")
    from src.measurement_provenance import write_measurement_provenance

    df, samples = normalize_feature_table(pd.DataFrame(rows), metadata_ids=list(maps.values()))
    df.to_csv(output_csv, index=False)
    directory = os.path.dirname(os.path.abspath(output_csv))
    write_measurement_provenance(
        df, samples, directory, source_path=output_csv, kind="ms1_full",
        namespace=f"openms:{os.path.realpath(directory)}",
        operations={"producer": "openms", "rt_unit": "seconds"},
    )


def _openms_result_detail(result) -> str:
    """Return the most useful diagnostic text from an OpenMS subprocess result."""
    return (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()


def _count_xml_elements(path: str, local_name: str) -> int:
    """Count elements by local XML name without loading the whole document."""
    count = 0
    try:
        for _, elem in ET.iterparse(path, events=("end",)):
            if elem.tag.rsplit("}", 1)[-1] == local_name:
                count += 1
            elem.clear()
    except (OSError, ET.ParseError) as exc:
        raise RuntimeError(f"Unable to inspect XML output {path}: {exc}") from exc
    return count


def _validate_mzxml_scan_count(input_path: str, output_path: str, input_format: str) -> None:
    """Detect the known OpenMS mzML/mzXML -> mzXML duplicate-scan failure."""
    input_ext = input_format.lower().lstrip(".")
    if input_ext not in {"mzml", "mzxml"}:
        return
    input_count = _count_xml_elements(input_path, "spectrum" if input_ext == "mzml" else "scan")
    output_count = _count_xml_elements(output_path, "scan")
    if input_count != output_count:
        raise RuntimeError(
            f"FileConverter mzXML scan count mismatch for {os.path.basename(input_path)}: "
            f"input={input_count}, output={output_count}. "
            "The selected OpenMS binary produced an invalid duplicated/placeholder scan set. "
            "Use output_format='mzML' or 'mgf', or a fixed OpenMS build."
        )


# ============================= 私有 helper（随族迁入） =============================
def _extract_peaks_from_mzml(
    mzml_file: str,
    source_name: str,
    *,
    centroid_only: bool = False,
    ms_levels: set[int] | None = None,
) -> list:
    """
    从 PeakPickerHiRes 输出 mzML 中提取已标记为 centroid 的峰数据。

    解析 mzML XML 格式，读取每个谱图的 m/z、强度和保留时间，
    提取谱图中的峰数据点。

    Parameters
    ----------
    mzml_file : str
        centroided mzML 文件路径。
    source_name : str
        来源文件名（不含扩展名），用于标注峰来源。

    Returns
    -------
    list of dict
        每个峰包含: feature_id, filename, mz, rt, intensity, ms_level

    Notes
    -----
    ``centroid_only=True`` 用于排除未被处理而原样透传的 profile 谱图；
    ``ms_levels`` 用于匹配 PeakPickerHiRes 的显式 MS level 过滤。
    """
    peaks = []
    mzml_ns = "http://psi.hupo.org/ms/mzml"
    array_types = {"MS:1000514": "m/z array", "MS:1000515": "intensity array"}
    numpress_accessions = {"MS:1002312", "MS:1002313", "MS:1002314"}

    try:
        context = ET.iterparse(mzml_file, events=("end",))
        current_spectrum: dict = {}
        spectrum_index = 0

        for _, elem in context:
            local_name = elem.tag.rsplit("}", 1)[-1]
            if local_name == "spectrum":
                current_spectrum.setdefault("id", elem.get("id", ""))
                current_spectrum.setdefault("index", spectrum_index)
                spectrum_index += 1
                is_centroid = current_spectrum.get("spectrum_type") == "centroid"
                selected_level = (
                    ms_levels is None or current_spectrum.get("ms_level", 1) in ms_levels
                )
                mz_array = None
                intensity_array = None
                for bda in current_spectrum.get("binary_data_arrays", []):
                    if bda.get("name") == "m/z array":
                        mz_array = bda.get("values", [])
                    elif bda.get("name") == "intensity array":
                        intensity_array = bda.get("values", [])

                if (
                    mz_array is not None
                    and intensity_array is not None
                    and (not centroid_only or is_centroid)
                    and selected_level
                ):
                    if len(mz_array) != len(intensity_array):
                        raise ValueError(
                            f"mzML spectrum {current_spectrum['id']!r} has mismatched "
                            f"m/z ({len(mz_array)}) and intensity ({len(intensity_array)}) arrays"
                        )
                    for j, (mz, intensity) in enumerate(zip(mz_array, intensity_array)):
                        peaks.append({
                            "feature_id": f"{source_name}_spec{current_spectrum['index']}_peak{j}",
                            "filename": source_name,
                            "mz": mz,
                            "rt": current_spectrum.get("rt", 0.0),
                            "intensity": intensity,
                            "ms_level": current_spectrum.get("ms_level", 1),
                        })
                current_spectrum = {}
                elem.clear()
            elif local_name == "cvParam":
                accession = elem.get("accession", "")
                value = elem.get("value", "")
                if accession == "MS:1000511":
                    current_spectrum["ms_level"] = int(value)
                elif accession == "MS:1000127":
                    current_spectrum["spectrum_type"] = "centroid"
                elif accession == "MS:1000128":
                    current_spectrum["spectrum_type"] = "profile"
                elif accession == "MS:1000016":
                    rt = float(value)
                    if elem.get("unitAccession") == "UO:0000031":
                        rt *= 60.0
                    current_spectrum["rt"] = rt
            elif local_name == "binaryDataArray":
                cv_params = list(elem.findall(f"{{{mzml_ns}}}cvParam"))
                accessions = {cv.get("accession", "") for cv in cv_params}
                unsupported = accessions & numpress_accessions
                if unsupported:
                    raise ValueError(
                        f"Unsupported mzML Numpress compression in {mzml_file}: "
                        f"{', '.join(sorted(unsupported))}"
                    )
                name = next((array_types[a] for a in accessions if a in array_types), None)
                bda_info = {"name": name} if name else {}
                binary_elem = elem.find(f"{{{mzml_ns}}}binary")
                if binary_elem is not None and name:
                    encoded = (binary_elem.text or "").strip()
                    decoded = base64.b64decode(encoded, validate=True) if encoded else b""
                    if "MS:1000574" in accessions:
                        decoded = zlib.decompress(decoded)
                    if "MS:1000523" in accessions:
                        item_size, fmt = 8, "d"
                    elif "MS:1000521" in accessions:
                        item_size, fmt = 4, "f"
                    else:
                        raise ValueError(f"Missing mzML binary precision CV for {name}")
                    if len(decoded) % item_size:
                        raise ValueError(f"Invalid byte length for mzML {name}: {len(decoded)}")
                    bda_info["values"] = list(struct.unpack(f"<{len(decoded) // item_size}{fmt}", decoded))
                current_spectrum.setdefault("binary_data_arrays", []).append(bda_info)
                elem.clear()
    except ET.ParseError as e:
        raise ValueError(f"Invalid mzML XML: {e}") from e

    # 为每个峰添加索引
    for idx, peak in enumerate(peaks):
        peak['index'] = idx

    return peaks


def _mzml_spectrum_types(mzml_file: str) -> set[str] | None:
    """Return spectrum type CVs found in an mzML, or None for unreadable/empty input."""
    types: set[str] = set()
    try:
        context = ET.iterparse(mzml_file, events=("end",))
        current_type: str | None = None
        saw_spectrum = False
        for _, elem in context:
            local_name = elem.tag.rsplit("}", 1)[-1]
            if local_name == "cvParam":
                accession = elem.get("accession", "")
                if accession == "MS:1000127":
                    current_type = "centroid"
                elif accession == "MS:1000128":
                    current_type = "profile"
            elif local_name == "spectrum":
                saw_spectrum = True
                if current_type:
                    types.add(current_type)
                current_type = None
                elem.clear()
        return types if saw_spectrum else None
    except (OSError, ET.ParseError):
        return None


def _openms_write_peak_table(peaks: list, output_csv: str):
    """
    将峰列表写入 CSV 文件。

    Parameters
    ----------
    peaks : list of dict
        峰数据列表。
    output_csv : str
        输出 CSV 文件路径。
    """
    if not peaks:
        return

    fieldnames = ['feature_id', 'filename', 'mz', 'rt', 'intensity', 'ms_level']

    with open(output_csv, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(peaks)


def _filter_featurexml_top_intensity(input_path: str, output_path: str, top_n: int):
    """按强度排序，保留 top-N 个特征，写入过滤后的 featureXML。"""
    tree = ET.parse(input_path)
    root = tree.getroot()
    _ns = {"fm": root.tag.split("}")[0].strip("{")} if "}" in root.tag else {}  # noqa: F841

    # 收集 feature 元素及其强度
    features = []
    feature_list_el = root.find("featureList")
    if feature_list_el is None:
        return False

    for f in feature_list_el.findall("feature"):
        intensity_el = f.find("intensity")
        intensity = float(intensity_el.text) if intensity_el is not None and intensity_el.text else 0.0
        features.append((intensity, f))

    if len(features) <= top_n:
        return False  # 不需要过滤

    # 按强度降序排序，保留 top-N
    features.sort(key=lambda x: x[0], reverse=True)
    top_features = features[:top_n]

    # 从 featureList 中移除所有 feature，再添加 top-N
    for f in feature_list_el.findall("feature"):
        feature_list_el.remove(f)
    for _, f in top_features:
        feature_list_el.append(f)

    feature_list_el.set("count", str(len(top_features)))
    tree.write(output_path, encoding="ISO-8859-1", xml_declaration=True)
    return True


# ============================= convert_raw_to_mzml_OpenMS_FileConverter =============================
def convert_raw_to_mzml_OpenMS_FileConverter_impl(
    input_dir: str,
    output_dir: str,
    input_format: str = ".mzML",
    output_format: str = "mzXML",
    threads: int = 4,
    mgf_compact: bool = False,
    openms_path: str = "",
):
    """
    使用 OpenMS 的 FileConverter 工具，将 input_dir 下所有指定格式的文件批量转换为目标格式。
    支持 mzML/mzXML/mgf 等格式互转。输出文件名与输入文件名保持一致（仅扩展名不同）。

    适用于需要将 OpenMS 集成到代谢组学数据处理工作流中的场景。
    与项目中其他 OpenMS 工具（peak_picking_openms_impl 等）保持一致的调用方式。

    官方参数映射（OpenMS 3.5.0）：
    | 官方参数 | 官方默认 | 本工具参数 |
    |---|---|---|
    | `-in` / `-out` | 必选 | `input_dir` / `output_dir` 下按文件名转换 |
    | `-out_type` | 按扩展名推断 | `output_format`（显式声明，消除扩展名歧义） |
    | `-threads` | 1 | `threads` |
    | `-MGF_compact` | false | `mgf_compact`（仅输出 mgf 时生效） |

    Parameters
    ----------
    input_dir : str
        包含待转换文件的输入目录。
    output_dir : str
        转换后文件的输出目录。
    input_format : str, default=".mzML"
        输入文件的扩展名（大小写不敏感），如 ".mzML"、".mzXML"、".mgf"。
    output_format : str, default="mzXML"
        输出格式（不含点号），如 "mzML"、"mzXML"、"mgf"。
    threads : int, default=4
        并行线程数（FileConverter `-threads`，官方默认 1）。
    mgf_compact : bool, default=False
        输出 mgf 时用紧凑格式（`-MGF_compact`）：忽略零强度峰、限制小数位。
    openms_path : str, default=""
        OpenMS 可执行文件目录。留空则从系统 PATH 查找。
    """

    os.makedirs(output_dir, exist_ok=True)
    output_abs = os.path.abspath(output_dir)

    # 构建 FileConverter 路径
    fileconverter_bin = _resolve_openms_binary("FileConverter", openms_path)

    # 收集所有匹配的输入文件
    input_files = [f for f in os.listdir(input_dir) if f.lower().endswith(input_format.lower())]
    if not input_files:
        raise FileNotFoundError(
            f"在 {os.path.abspath(input_dir)} 中未找到匹配 {input_format} 的输入文件"
        )

    print("\nUsing data conversion tool: OpenMS FileConverter")
    print(f"Input format: {input_format}     |     Output format: {output_format}")

    success_count = 0
    failed_files = []
    failure_details = []

    for filename in input_files:
        name = os.path.splitext(filename)[0]
        input_file = os.path.join(input_dir, filename)
        output_file = os.path.join(output_dir, f"{name}.{output_format}")

        print(f"正在转换: {filename} -> {name}.{output_format}", end="")

        cmd = [fileconverter_bin, "-in", input_file, "-out", output_file]
        cmd += ["-out_type", output_format]
        if threads and threads > 0:
            cmd += ["-threads", str(threads)]
        if output_format.lower() == "mgf" and mgf_compact:
            cmd += ["-MGF_compact"]
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, check=True, env=_openms_subprocess_env())
            _require_nonempty_file(output_file, f"FileConverter output for {filename}")
            if output_format.lower().lstrip(".") == "mzxml":
                _validate_mzxml_scan_count(input_file, output_file, input_format)
            print("     ✅ Success")
            success_count += 1
        except subprocess.CalledProcessError as e:
            err_msg = e.stderr.strip() if e.stderr else str(e)
            print(f"     ❌ Failed: {err_msg}")
            failed_files.append(filename)
            failure_details.append(f"{filename}: {err_msg}")
        except RuntimeError as e:
            print(f"     ❌ Failed: {e}")
            failed_files.append(filename)
            failure_details.append(f"{filename}: {e}")

    print(f"Conversion complete:     Success: {success_count}/{len(input_files)}")
    if failed_files:
        print(f"  Failed files: {', '.join(failed_files)}")
        raise RuntimeError(
            f"FileConverter failed for {len(failed_files)}/{len(input_files)} files: "
            f"{'; '.join(failure_details)}"
        )
    print(f"Output directory: {output_abs}")


# ============================= data_preprocessing_openms =============================
def data_preprocessing_openms_impl(
        input_dir: str,
        output_dir: str,
        threads: int = 4,
        mass_error_ppm: float = 10.0,
        noise_threshold_int: float = 10.0,
        chrom_peak_snr: float = 3.0,
        chrom_fwhm: float = 5.0,
        min_fwhm: float = 1.0,
        max_fwhm: float = 60.0,
        signal_to_noise: float = 0.0,
        charge_upper_bound: int = 3,
        openms_path: str = ""
):
    """
    OpenMS 端到端预处理链：PeakPickerHiRes → FileConverter(mgf) → FeatureFinderMetabo
    → MapAlignerPoseClustering → FeatureLinkerUnlabeledQT → TextExporter。

    注意：该链要求至少两个 mzML 输入；对齐与链接输出分别写入 aligned/ 和 trafo/。

    链上各步骤官方参数映射（OpenMS 3.5.0，均按官方参数名/单位传递）：
    - PeakPickerHiRes：`signal_to_noise`（默认 0.0=关闭 SNR 估计）、`-threads`
    - FileConverter：`-threads`（mzML→mgf，扩展名推断格式）
    - FeatureFinderMetabo：`mtd:mass_error_ppm`、`common:noise_threshold_int`、
      `common:chrom_peak_snr`、`common:chrom_fwhm`（秒）、`epd:min_fwhm`/`epd:max_fwhm`
      （秒，width_filtering=fixed 时生效）、`ffm:charge_upper_bound`、`-threads`
    - MapAlignerPoseClustering / FeatureLinkerUnlabeledQT / TextExporter：`-threads`

    Parameters
    ----------
    input_dir : str
        包含 profile 模式 .mzML 文件的输入目录。
    output_dir : str
        输出目录（原生 feature_table.csv、标准 feature_table_openms.csv 和中间文件）。
    threads : int, default=4
        并行线程数，透传给链上各工具。
    mass_error_ppm : float, default=10.0
        FeatureFinderMetabo 质量容差（ppm），`mtd:mass_error_ppm`（官方默认 20.0）。
    noise_threshold_int : float, default=10.0
        FeatureFinderMetabo 噪声强度阈值，`common:noise_threshold_int`（官方默认 10.0）。
    chrom_peak_snr : float, default=3.0
        FeatureFinderMetabo 质量迹最小信噪比，`common:chrom_peak_snr`（官方默认 3.0）。
    chrom_fwhm : float, default=5.0
        FeatureFinderMetabo 期望色谱峰宽（秒），`common:chrom_fwhm`（官方默认 5.0）。
    min_fwhm : float, default=1.0
        FeatureFinderMetabo 最小色谱峰 FWHM（秒），`epd:min_fwhm`（官方默认 1.0）。
    max_fwhm : float, default=60.0
        FeatureFinderMetabo 最大色谱峰 FWHM（秒），`epd:max_fwhm`（官方默认 60.0）。
    signal_to_noise : float, default=0.0
        PeakPickerHiRes 峰检测最小信噪比，0.0=关闭 SNR 估计（拾取全部信号）。
    charge_upper_bound : int, default=3
        FeatureFinderMetabo 最高电荷态，`ffm:charge_upper_bound`（官方默认 3）。
    openms_path : str, default=""
        OpenMS 可执行文件目录。留空则从系统 PATH 查找。
    """
    print("\nPreprocess data including feature detection, align, group and export results...")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)
    mzml_inputs = glob_ci(input_abs, "*.mzML")
    if not mzml_inputs:
        raise FileNotFoundError(f"在 {input_abs} 中未找到 .mzML 输入文件")
    if len(mzml_inputs) < 2:
        raise ValueError(
            "data_preprocessing_openms requires at least 2 mzML inputs for cross-sample linking"
        )
    if len({os.path.splitext(os.path.basename(path))[0] for path in mzml_inputs}) != len(mzml_inputs):
        raise ValueError("OpenMS 输入去掉扩展名后样本名重复，不能写入相同的 featureXML")
    # PeakPickerHiRes is the first step of this formal chain and requires
    # profile spectra.  The RAW converters default to centroiding, so fail
    # before launching a partial OpenMS run when every spectrum is centroided.
    for mzml_file in mzml_inputs:
        spectrum_types = _mzml_spectrum_types(mzml_file)
        if spectrum_types is None:
            raise ValueError(
                f"无法确认 {mzml_file} 的谱型；OpenMS 预处理要求 profile 输入，"
                "请先提供可读的 mzML 或使用 peak_picking=false 重新转换。"
            )
        if "profile" not in spectrum_types:
            raise ValueError(
                f"OpenMS 预处理要求 profile 输入，但 {mzml_file} 未发现 profile 谱图；"
                "请使用 peak_picking=false 重新转换。"
            )

    # 如果指定了 openms_path，添加到 PATH 前；所有路径作为 shell literal 注入。
    path_prefix = f'export PATH={shlex.quote(openms_path)}:"$PATH"' if openms_path else ""

    cmd = f"""
#!/bin/bash
set -e

output_dir={shlex.quote(output_abs)}
threads={threads}
mass_error_ppm={mass_error_ppm}
noise_threshold_int={noise_threshold_int}
chrom_peak_snr={chrom_peak_snr}
chrom_fwhm={chrom_fwhm}
min_fwhm={min_fwhm}
max_fwhm={max_fwhm}
signal_to_noise={signal_to_noise}
charge_upper_bound={charge_upper_bound}

{path_prefix}


# -------------------------- 创建文件夹 --------------------------
mkdir -p "$output_dir"/{{mzML_centroid,featureXML,aligned,trafo,consensus,mgf}}


# -------------------------- 峰检测：质心化 + FeatureFinder --------------------------
echo "=== 峰检测（质心化 + FeatureFinder）==="
MZML_FILES=({shlex.join(mzml_inputs)})

for mzml in "${{MZML_FILES[@]}}"; do
  filename=${{mzml##*/}}
  filename=${{filename%.*}}
  centroid="$output_dir/mzML_centroid/${{filename}}_centroid.mzML"
  feature="$output_dir/featureXML/${{filename}}.featureXML"

  PeakPickerHiRes \\
    -in "$mzml" \\
    -out "$centroid" \\
    -threads "$threads" \\
    -algorithm:signal_to_noise "$signal_to_noise"

  FileConverter \\
    -in "$centroid" \\
    -out "$output_dir/mgf/${{filename}}.mgf" \\
    -threads "$threads"

  FeatureFinderMetabo \\
    -in "$centroid" \\
    -out "$feature" \\
    -threads "$threads" \\
    -algorithm:mtd:mass_error_ppm "$mass_error_ppm" \\
    -algorithm:common:noise_threshold_int "$noise_threshold_int" \\
    -algorithm:common:chrom_peak_snr "$chrom_peak_snr" \\
    -algorithm:common:chrom_fwhm "$chrom_fwhm" \\
    -algorithm:epd:min_fwhm "$min_fwhm" \\
    -algorithm:epd:max_fwhm "$max_fwhm" \\
    -algorithm:ffm:charge_upper_bound "$charge_upper_bound"
done


# -------------------------- 保留时间对齐 --------------------------
echo "=== 样本保留时间对齐 ==="
feature_files=("$output_dir"/featureXML/*.featureXML)
aligned_files=()
trafo_files=()
for feature in "${{feature_files[@]}}"; do
  filename=$(basename "$feature" .featureXML)
  aligned_files+=("$output_dir/aligned/${{filename}}_aligned.featureXML")
  trafo_files+=("$output_dir/trafo/${{filename}}.trafoXML")
done

MapAlignerPoseClustering \\
  -in "${{feature_files[@]}}" \\
  -out "${{aligned_files[@]}}" \\
  -trafo_out "${{trafo_files[@]}}" \\
  -threads "$threads"


# -------------------------- 生成统一峰表 --------------------------
echo "=== 生成合并峰表 ==="
FeatureLinkerUnlabeledQT \\
  -in "${{aligned_files[@]}}" \\
  -out "$output_dir/consensus/consensus.consensusXML" \\
  -threads "$threads"


# -------------------------- 生成定量表 --------------------------
echo "=== 生成定量表 txt ==="
TextExporter \
  -in "$output_dir/consensus/consensus.consensusXML" \
  -out "$output_dir/feature_table.csv"
"""

    with tempfile.NamedTemporaryFile(mode='w', suffix='.sh', delete=False) as f:
        f.write(cmd)
        script = f.name

    try:
        try:
            subprocess.run(
                ['bash', script],
                capture_output=True,
                text=True,
                encoding='utf-8',
                check=True,
                env=_openms_subprocess_env(),
            )
        except subprocess.CalledProcessError as exc:
            stdout = (exc.stdout or exc.output or "").strip()
            stderr = (exc.stderr or "").strip()
            details = []
            if stdout:
                details.append(f"stdout: {stdout[-3000:]}")
            if stderr:
                details.append(f"stderr: {stderr[-3000:]}")
            diagnostic = "\n".join(details) or "no subprocess output captured"
            raise RuntimeError(
                f"OpenMS preprocessing pipeline failed (exit code {exc.returncode}):\n{diagnostic}"
            ) from exc

        feature_files = sorted(glob.glob(os.path.join(output_abs, "featureXML", "*.featureXML")))
        if len(feature_files) != len(mzml_inputs) or any(os.path.getsize(path) == 0 for path in feature_files):
            raise RuntimeError("OpenMS pipeline completed without valid featureXML output for every input")
        aligned_files = sorted(glob.glob(os.path.join(output_abs, "aligned", "*.featureXML")))
        trafo_files = sorted(glob.glob(os.path.join(output_abs, "trafo", "*.trafoXML")))
        if len(aligned_files) != len(mzml_inputs) or any(os.path.getsize(path) == 0 for path in aligned_files):
            raise RuntimeError("OpenMS pipeline completed without valid aligned featureXML output for every input")
        if len(trafo_files) != len(mzml_inputs) or any(os.path.getsize(path) == 0 for path in trafo_files):
            raise RuntimeError("OpenMS pipeline completed without valid trafoXML output for every input")
        consensus = os.path.join(output_abs, "consensus", "consensus.consensusXML")
        feature_table = os.path.join(output_abs, "feature_table.csv")
        if not os.path.isfile(consensus) or os.path.getsize(consensus) == 0:
            raise RuntimeError("OpenMS pipeline did not produce a valid consensusXML")
        consensus_root = ET.parse(consensus).getroot()
        map_lists = [
            element
            for element in consensus_root.iter()
            if element.tag.rsplit("}", 1)[-1] == "mapList"
        ]
        if not map_lists or int(map_lists[0].get("count", "-1")) != len(mzml_inputs):
            observed = map_lists[0].get("count") if map_lists else "missing"
            raise RuntimeError(
                f"OpenMS consensus map count mismatch: expected {len(mzml_inputs)}, observed {observed}"
            )
        _require_nonempty_file(feature_table, "TextExporter native output")
        _write_consensus_feature_table(consensus, os.path.join(output_abs, "feature_table_openms.csv"),
                                       source_feature_files=feature_files)

    finally:
        os.unlink(script)


# ============================= peak_picking_openms =============================
def peak_picking_openms_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    signal_to_noise: float = 0.0,
    spacing_difference_gap: float = 4.0,
    spacing_difference: float = 1.5,
    missing: int = 1,
    ms_levels: str | None = None,
    report_fwhm: bool = False,
    report_fwhm_unit: str = "relative",
    win_len: float = 200.0,
    bin_count: int = 30,
    min_required_elements: int = 10,
    process_lowmemory: bool = False,
    threads: int | None = None,
    openms_path: str = "",
):
    """
    使用 OpenMS PeakPickerHiRes 对高分辨 LC-MS 数据进行峰检测（centroiding）。

    PeakPickerHiRes 实现了适用于高分辨质谱数据（FT-ICR-MS, Orbitrap）的快速峰检测算法：
    - 在 profile 模式质谱中检测离子信号
    - 通过三次样条插值重建峰形
    - 从样条最大值处报告 m/z 和强度
    - 信号检测基于可调信噪比阈值

    官方参数映射（OpenMS 3.5.0，与 `-write_ini` 导出一致）：
    | 官方参数 | 官方默认 | 本工具参数 |
    |---|---|---|
    | `algorithm:signal_to_noise` | 0.0 | `signal_to_noise` |
    | `algorithm:spacing_difference_gap` | 4.0 | `spacing_difference_gap`（advanced） |
    | `algorithm:spacing_difference` | 1.5 | `spacing_difference`（advanced） |
    | `algorithm:missing` | 1 | `missing`（advanced） |
    | `algorithm:ms_levels` | 空=auto | `ms_levels`（int list，空格/逗号分隔均可） |
    | `algorithm:report_FWHM` | false | `report_fwhm`（bool，命令行裸 flag 不带值） |
    | `algorithm:report_FWHM_unit` | relative | `report_fwhm_unit` |
    | `algorithm:SignalToNoise:win_len` | 200.0 | `win_len` |
    | `algorithm:SignalToNoise:bin_count` | 30 | `bin_count` |
    | `algorithm:SignalToNoise:min_required_elements` | 10 | `min_required_elements` |
    | `processOption` | inmemory | `process_lowmemory`（True→lowmemory 流式） |
    | `threads` | 1 | `threads` |

    参考文献: Pfeuffer, J. et al. OpenMS 3 enables reproducible analysis of
              large-scale mass spectrometry data. Nature Methods, 2024.

    Parameters
    ----------
    input_dir : str
        包含 profile 模式 .mzML 文件的输入目录。
    output_dir : str
        输出目录，保存 centroided .mzML 文件、MGF 谱图文件和峰表 CSV。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    signal_to_noise : float, default=0.0
        峰检测的最小信噪比阈值。0.0 表示禁用 SNR 估计，会拾取所有信号。
    spacing_difference_gap : float, default=4.0
        峰扩展停止条件：当相邻点间距超过 spacing_difference_gap * min_spacing 时停止。
        0 表示禁用。不适用于色谱图。
    spacing_difference : float, default=1.5
        峰扩展期间相邻点间最大允许间距差（以峰顶与相邻点的最小间距的倍数表示）。
        0 表示禁用。
    missing : int, default=1
        向峰左侧或右侧扩展时允许的最大缺失点数。
    ms_levels : str, optional
        要进行峰检测的 MS 级别，如 "1"（仅 MS1）或 "1,2"（MS1+MS2）。逗号或空格分隔均可。
        不指定则自动检测所有未拾取的扫描。
    report_fwhm : bool, default=False
        是否在输出中添加 FWHM（半峰宽）元数据。True 时以裸 flag 传给 OpenMS。
    report_fwhm_unit : str, default="relative"
        FWHM 单位："relative"（ppm）或 "absolute"（m/z）。
    win_len : float, default=200.0
        SignalToNoise 噪声估计滑窗长度（Thomson/m/z）。
    bin_count : int, default=30
        SignalToNoise 强度直方图分箱数。
    min_required_elements : int, default=10
        SignalToNoise 窗口内最少数据点数（低于则视为稀疏窗口）。
    process_lowmemory : bool, default=False
        True 时以 `-processOption lowmemory` 流式处理大文件（降低内存）。本地
        OpenMS 3.5.0-pre 构建已知会在该路径触发 StopWatch 前置条件错误；失败时
        wrapper 会直接抛出异常，建议使用默认的 inmemory 模式或升级 OpenMS。
    threads : int, optional
        并行线程数，None 表示使用 OpenMS 默认值（1）。
    openms_path : str, default=""
        OpenMS 可执行文件所在目录路径。留空则使用系统 PATH 中的默认路径。
    """

    print("\n[OpenMS-PeakPickerHiRes] 开始高分辨峰检测...")
    print(f"  输入目录: {input_dir}")
    print(f"  信噪比阈值: {signal_to_noise}")
    print(f"  MS 级别: {ms_levels if ms_levels else '自动检测'}")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    # 创建 MGF 输出子目录
    mgf_dir = os.path.join(output_abs, "mgf")
    os.makedirs(mgf_dir, exist_ok=True)

    # 构建可执行文件路径
    peak_picker_bin = _resolve_openms_binary("PeakPickerHiRes", openms_path)
    file_converter_bin = _resolve_openms_binary("FileConverter", openms_path)

    # 查找输入文件
    mzml_files = glob_ci(input_abs, file_pattern)
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 .mzML 文件")

    print(f"  找到 {len(mzml_files)} 个输入文件")

    # 收集所有峰数据用于构建统一特征表
    all_peaks = []  # list of dicts: {feature_id, filename, mz, rt, intensity, sn}

    for i, mzml_file in enumerate(mzml_files):
        basename = os.path.splitext(os.path.basename(mzml_file))[0]
        centroided_file = os.path.join(output_abs, f"{basename}_centroided.mzML")
        print(f"\n  处理文件 [{i+1}/{len(mzml_files)}]: {os.path.basename(mzml_file)}")

        input_spectrum_types = _mzml_spectrum_types(mzml_file)
        if input_spectrum_types and "profile" not in input_spectrum_types:
            raise ValueError(
                f"PeakPickerHiRes requires profile spectra; {mzml_file} contains no profile spectrum"
            )

        # 构建 PeakPickerHiRes 命令
        cmd = [peak_picker_bin]
        cmd += ["-in", mzml_file]
        cmd += ["-out", centroided_file]
        cmd += ["-algorithm:signal_to_noise", str(signal_to_noise)]
        cmd += ["-algorithm:spacing_difference_gap", str(spacing_difference_gap)]
        cmd += ["-algorithm:spacing_difference", str(spacing_difference)]
        cmd += ["-algorithm:missing", str(missing)]
        cmd += ["-algorithm:SignalToNoise:win_len", str(win_len)]
        cmd += ["-algorithm:SignalToNoise:bin_count", str(bin_count)]
        cmd += ["-algorithm:SignalToNoise:min_required_elements", str(min_required_elements)]

        if ms_levels is not None:
            # ms_levels 是 int list 参数，命令行需空格分隔；逗号分隔会 ConversionError
            ms_levels_str = str(ms_levels).replace(",", " ").split()
            if ms_levels_str:
                cmd += ["-algorithm:ms_levels"] + ms_levels_str
                selected_ms_levels = {int(level) for level in ms_levels_str}
            else:
                selected_ms_levels = None
        else:
            selected_ms_levels = None

        if report_fwhm:
            # report_FWHM 是裸 flag，不能带值（带值报 Trailing text argument Aborting）
            cmd += ["-algorithm:report_FWHM"]
            cmd += ["-algorithm:report_FWHM_unit", report_fwhm_unit]

        if process_lowmemory:
            cmd += ["-processOption", "lowmemory"]

        if threads is not None:
            cmd += ["-threads", str(threads)]

        # 执行峰检测
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=_openms_subprocess_env(),
        )

        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(
                f"PeakPickerHiRes failed for {mzml_file} (return code {result.returncode}): {detail[:1000]}"
            )

        if os.path.isfile(centroided_file) and os.path.getsize(centroided_file) > 0:
            file_size = os.path.getsize(centroided_file) / (1024 * 1024)
            print(f"  输出: {os.path.basename(centroided_file)} ({file_size:.1f} MB)")

            # 从 centroided mzML 中提取峰数据
            peaks = _extract_peaks_from_mzml(
                centroided_file,
                basename,
                centroid_only=True,
                ms_levels=selected_ms_levels,
            )
            all_peaks.extend(peaks)
            print(f"  检测到 {len(peaks)} 个峰")

            # 将 centroided mzML 转换为 MGF（MS/MS 谱图）
            mgf_file = os.path.join(mgf_dir, f"{basename}.mgf")
            convert_cmd = [file_converter_bin]
            convert_cmd += ["-in", centroided_file]
            convert_cmd += ["-out", mgf_file]

            convert_result = subprocess.run(convert_cmd, capture_output=True, text=True, env=_openms_subprocess_env())
            if convert_result.returncode == 0 and os.path.isfile(mgf_file) and os.path.getsize(mgf_file) > 0:
                mgf_size = os.path.getsize(mgf_file) / (1024 * 1024)
                print(f"  MGF 导出: {os.path.basename(mgf_file)} ({mgf_size:.1f} MB)")
            else:
                detail = convert_result.stderr.strip() or convert_result.stdout.strip()
                raise RuntimeError(
                    f"FileConverter failed for {centroided_file} (return code {convert_result.returncode}): "
                    f"{detail[:1000]}"
                )
        else:
            raise RuntimeError(f"PeakPickerHiRes produced no valid output: {centroided_file}")

    # 导出统一特征表 CSV
    if all_peaks:
        feature_csv = os.path.join(output_abs, "feature_table_peakpicking.csv")
        _openms_write_peak_table(all_peaks, feature_csv)
        print(f"\n✅ 峰表已保存: {feature_csv}")
        print(f"  总峰数: {len(all_peaks)}")
    else:
        raise RuntimeError("PeakPickerHiRes produced no peaks from any input file")


# ============================= feature_detection_openms =============================
def feature_detection_openms_featurefinder_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.mzML",
    mass_error: float = 10.0,
    intensity_threshold: float = 1000.0,
    min_peak_width: float = 0.05,
    max_peak_width: float = 0.5,
    snr_threshold: float = 3.0,
    width_filtering: str = "fixed",
    charge_upper_bound: int = 3,
    isotope_filtering_model: str | None = None,
    mz_scoring_13c: bool = False,
    enable_rt_filtering: bool = True,
    min_trace_length: float | None = None,
    max_trace_length: float | None = None,
    threads: int | None = None,
    openms_path: str = "",
):
    """
    使用 OpenMS FeatureFinderMetabo 对 LC-MS 数据进行基于质量轨迹的特征检测。

    FeatureFinderMetabo 是 OpenMS 为代谢组学设计的核心特征检测算法：
    - 在 m/z 维度上连接连续的质谱信号，构建质量轨迹（mass traces）
    - 在 RT 维度上检测色谱峰
    - 自动过滤同位素峰、加合物峰和噪声信号
    - 将属于同一化合物的同位素峰组装为特征（feature）

    适用于高分辨 LC-MS 非靶向代谢组学数据（Orbitrap, Q-TOF 等）。

    官方参数映射（OpenMS 3.5.0，与 `-write_ini` 导出一致）：
    | 官方参数 | 官方默认 | 本工具参数 |
    |---|---|---|
    | `algorithm:mtd:mass_error_ppm` | 20.0 | `mass_error` |
    | `algorithm:common:noise_threshold_int` | 10.0 | `intensity_threshold` |
    | `algorithm:common:chrom_peak_snr` | 3.0 | `snr_threshold` |
    | `algorithm:common:chrom_fwhm` | 5.0 | `(min_peak_width+max_peak_width)/2*60`（期望峰宽，秒） |
    | `algorithm:epd:min_fwhm` | 1.0 | `min_peak_width*60`（秒，硬过滤下界） |
    | `algorithm:epd:max_fwhm` | 60.0 | `max_peak_width*60`（秒，硬过滤上界） |
    | `algorithm:epd:width_filtering` | fixed | `width_filtering`（off/fixed/auto） |
    | `algorithm:ffm:charge_upper_bound` | 3 | `charge_upper_bound` |
    | `algorithm:ffm:isotope_filtering_model` | metabolites (5% RMS) | `isotope_filtering_model`（None=官方默认） |
    | `algorithm:ffm:mz_scoring_13C` | false | `mz_scoring_13c`（脂质组学推荐 true） |
    | `algorithm:ffm:enable_RT_filtering` | true | `enable_rt_filtering`（direct injection 设 false） |
    | `algorithm:mtd:min_trace_length` | 5.0 | `min_trace_length`（None=官方默认） |
    | `algorithm:mtd:max_trace_length` | -1.0 | `max_trace_length`（None=官方默认） |
    | `threads` | 1 | `threads` |

    参考文献: Pfeuffer, J. et al. OpenMS 3 enables reproducible analysis of
              large-scale mass spectrometry data. Nature Methods, 2024.

    Parameters
    ----------
    input_dir : str
        包含 centroided .mzML 文件的输入目录。
    output_dir : str
        输出目录，保存特征表 CSV 和 featureXML 文件。
    file_pattern : str, default="*.mzML"
        mzML 文件匹配模式。
    mass_error : float, default=10.0
        质量容差（ppm），用于连接相邻扫描中属于同一质量轨迹的信号。
    intensity_threshold : float, default=1000.0
        最小强度阈值，低于此值的信号被忽略。
    min_peak_width : float, default=0.05
        最小色谱峰宽度（分钟），映射到 epd:min_fwhm（秒）作为峰宽硬过滤下界。
    max_peak_width : float, default=0.5
        最大色谱峰宽度（分钟），映射到 epd:max_fwhm（秒）作为峰宽硬过滤上界。
    snr_threshold : float, default=3.0
        质量轨迹最小信噪比阈值。
    width_filtering : str, default="fixed"
        峰宽过滤方式：fixed（用 [min_fwhm,max_fwhm] 硬过滤）/ off / auto。
    charge_upper_bound : int, default=3
        特征组装时允许的最高电荷态。
    isotope_filtering_model : str, optional
        同位素过滤/打分模型："metabolites (2% RMS)"、"metabolites (5% RMS)"、"peptides"、"none"。
        默认 None 使用官方默认（metabolites (5% RMS)）。
    mz_scoring_13c : bool, default=False
        用 13C 同位素位移（~1.003355 Da）做 m/z 打分，脂质组学推荐 True。
    enable_rt_filtering : bool, default=True
        组装时是否要求质量轨迹 RT 充分重叠；direct injection 数据应设 False。
    min_trace_length : float, optional
        质量轨迹最小长度（秒），None 使用官方默认 5.0。
    max_trace_length : float, optional
        质量轨迹最大长度（秒），None 使用官方默认 -1.0（禁用上限检查）。
    threads : int, optional
        并行线程数。
    openms_path : str, default=""
        OpenMS 可执行文件所在目录路径。
    """

    print("\n[OpenMS-FeatureFinderMetabo] 开始代谢组特征检测...")
    print(f"  输入目录: {input_dir}")
    print(f"  质量容差: {mass_error} ppm")
    print(f"  强度阈值: {intensity_threshold}")
    print(f"  峰宽范围: {min_peak_width} - {max_peak_width} min")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    feature_finder_bin = _resolve_openms_binary("FeatureFinderMetabo", openms_path)
    text_exporter_bin = _resolve_openms_binary("TextExporter", openms_path)

    mzml_files = glob_ci(input_abs, file_pattern)
    if not mzml_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 .mzML 文件")

    print(f"  找到 {len(mzml_files)} 个输入文件")

    for i, mzml_file in enumerate(mzml_files):
        basename = os.path.splitext(os.path.basename(mzml_file))[0]
        feature_xml = os.path.join(output_abs, f"{basename}.featureXML")
        feature_csv = os.path.join(output_abs, f"{basename}_features.csv")

        print(f"\n  处理文件 [{i+1}/{len(mzml_files)}]: {os.path.basename(mzml_file)}")

        # Step 1: FeatureFinderMetabo（OpenMS 3.x 参数名）
        cmd = [feature_finder_bin]
        cmd += ["-in", mzml_file]
        cmd += ["-out", feature_xml]
        cmd += ["-algorithm:mtd:mass_error_ppm", str(mass_error)]
        cmd += ["-algorithm:common:noise_threshold_int", str(intensity_threshold)]
        cmd += ["-algorithm:common:chrom_peak_snr", str(snr_threshold)]
        # chrom_fwhm 单位秒：期望峰宽（平滑/检测估计值）；min/max 峰宽硬过滤走 epd:min/max_fwhm
        cmd += ["-algorithm:common:chrom_fwhm", str((min_peak_width + max_peak_width) / 2 * 60)]
        cmd += ["-algorithm:epd:width_filtering", width_filtering]
        cmd += ["-algorithm:epd:min_fwhm", str(min_peak_width * 60)]
        cmd += ["-algorithm:epd:max_fwhm", str(max_peak_width * 60)]
        cmd += ["-algorithm:ffm:charge_upper_bound", str(charge_upper_bound)]
        if isotope_filtering_model:
            cmd += ["-algorithm:ffm:isotope_filtering_model", isotope_filtering_model]
        cmd += ["-algorithm:ffm:mz_scoring_13C", "true" if mz_scoring_13c else "false"]
        cmd += ["-algorithm:ffm:enable_RT_filtering", "true" if enable_rt_filtering else "false"]
        if min_trace_length is not None:
            cmd += ["-algorithm:mtd:min_trace_length", str(min_trace_length)]
        if max_trace_length is not None:
            cmd += ["-algorithm:mtd:max_trace_length", str(max_trace_length)]

        if threads is not None:
            cmd += ["-threads", str(threads)]

        result = subprocess.run(cmd, capture_output=True, text=True, env=_openms_subprocess_env())

        if result.returncode != 0:
            detail = result.stderr.strip() or result.stdout.strip()
            raise RuntimeError(
                f"FeatureFinderMetabo failed for {mzml_file} (return code {result.returncode}): {detail[:1000]}"
            )

        if not os.path.isfile(feature_xml) or os.path.getsize(feature_xml) == 0:
            raise RuntimeError(f"FeatureFinderMetabo produced no valid featureXML: {feature_xml}")

        print(f"  featureXML 已生成: {os.path.basename(feature_xml)}")

        # Step 2: TextExporter 将 featureXML 转换为 CSV
        export_cmd = [text_exporter_bin]
        export_cmd += ["-in", feature_xml]
        export_cmd += ["-out", feature_csv]
        export_cmd += ["-no_ids"]

        export_result = subprocess.run(export_cmd, capture_output=True, text=True, env=_openms_subprocess_env())

        if export_result.returncode == 0 and os.path.isfile(feature_csv) and os.path.getsize(feature_csv) > 0:
            print(f"  特征表已导出: {os.path.basename(feature_csv)}")
            _write_featurexml_peak_table(
                feature_xml, os.path.splitext(feature_csv)[0] + "_feature_table.csv"
            )
        else:
            detail = export_result.stderr.strip() or export_result.stdout.strip()
            raise RuntimeError(
                f"TextExporter failed for {feature_xml} (return code {export_result.returncode}): {detail[:1000]}"
            )

    print(f"\n✅ FeatureFinderMetabo 处理完成，输出目录: {output_abs}")


# ============================= isotope_analysis_openms =============================
def isotope_analysis_openms_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.featureXML",
    max_charge: int = 3,
    max_features: int = 0,
    q_try: str = "heuristic",
    negative_mode: bool = False,
    mass_max_diff: float = 0.05,
    mass_unit: str = "Da",
    charge_span_max: int = 3,
    intensity_filter: bool = False,
    threads: int = 4,
    openms_path: str = "",
):
    """
    使用 OpenMS MetaboliteAdductDecharger 对已完成特征检测的数据进行电荷估计与加合物去卷积。

    OpenMS 3.x 起，原先的 FeatureDeconvolution 已合并入 MetaboliteAdductDecharger，
    本函数使用 MetaboliteFeatureDeconvolution 算法完成电荷状态估计。
    该工具基于特征间 m/z 差和加合物/电荷模型进行匹配，输出中性代谢物实体。

    官方参数映射（OpenMS 3.5.0，与 `-write_ini` 导出一致；算法参数前缀
    `-algorithm:MetaboliteFeatureDeconvolution:`）：
    | 官方参数 | 官方默认 | 本工具参数 |
    |---|---|---|
    | `in` / `out_fm` | — | `-in` / `-out_fm`（注意无 `out_md`） |
    | `algorithm:...:charge_max` | 3 | `max_charge` |
    | `algorithm:...:charge_min` | 1 | 固定 1 |
    | `algorithm:...:q_try` | feature | `q_try`（feature/heuristic/all） |
    | `algorithm:...:negative_mode` | false | `negative_mode`（bool，命令行裸 flag） |
    | `algorithm:...:mass_max_diff` | 0.05 | `mass_max_diff` |
    | `algorithm:...:unit` | Da | `mass_unit`（Da/ppm） |
    | `algorithm:...:charge_span_max` | 3 | `charge_span_max` |
    | `algorithm:...:intensity_filter` | false | `intensity_filter`（bool，裸 flag） |
    | `threads` | 1 | `threads` |

    > 注意：`q_try=feature`（旧默认）保留特征原电荷不动、**不做电荷估计**；
    > 本工具默认改用 `heuristic`（只试大概率电荷，兼顾速度与覆盖），
    > 若要遍历全部电荷区间可设 `all`。

    Parameters
    ----------
    input_dir : str
        包含 featureXML 文件的输入目录。
    output_dir : str
        输出目录。
    file_pattern : str, default="*.featureXML"
        用于匹配输入文件的 glob 模式。
    max_charge : int, default=3
        最大可能电荷数（charge_max）。
    max_features : int, default=0
        按强度保留的 top-N 特征数。0 表示不过滤，使用全部特征。
        MetaboliteAdductDecharger 的图优化对大特征集（>5000）非常慢，
        建议设为 2000~5000。低强度特征的同位素信噪比本身不可靠。
    q_try : str, default="heuristic"
        电荷尝试策略："feature"（保持原电荷，不估计）/ "heuristic"（大概率电荷）/
        "all"（全部电荷区间，较慢）。
    negative_mode : bool, default=False
        负离子电离模式。负离子数据必须开启，否则加合物模型错误。
    mass_max_diff : float, default=0.05
        特征质量容差（对称窗口），单位由 mass_unit 决定。
    mass_unit : str, default="Da"
        质量容差单位："Da" 或 "ppm"。
    charge_span_max : int, default=3
        单个分析物的电荷跨度上限，与 max_charge 联动控制同位素簇跨度。
    intensity_filter : bool, default=False
        开启后用强度约束剪枝低概率加合物变体，减少假加合物。
    threads : int, default=4
        并行线程数。
    openms_path : str, default=""
        OpenMS 可执行文件所在目录路径。需 OpenMS ≥ 3.0。
    """

    featurexml_list = sorted(glob.glob(os.path.join(input_dir, file_pattern)))

    if not featurexml_list:
        raise FileNotFoundError(
            f"在 {os.path.abspath(input_dir)} 中未找到匹配 {file_pattern} 的 featureXML 文件"
        )
    if max_charge < 1:
        raise ValueError("max_charge must be >= 1")
    if charge_span_max < 1:
        raise ValueError("charge_span_max must be >= 1")
    if q_try not in {"feature", "heuristic", "all"}:
        raise ValueError("q_try must be one of: feature, heuristic, all")
    if mass_unit not in {"Da", "ppm"}:
        raise ValueError("mass_unit must be one of: Da, ppm")

    print(f"\n[OpenMS-IsotopeTools] 开始同位素分析，共 {len(featurexml_list)} 个文件（{input_dir}/*{file_pattern}）...")
    if max_features > 0:
        print(f"  强度预过滤: 保留 top-{max_features} 特征")

    os.makedirs(output_dir, exist_ok=True)
    decharger_bin = _resolve_openms_binary("MetaboliteAdductDecharger", openms_path)
    text_exporter_bin = _resolve_openms_binary("TextExporter", openms_path)

    for i, fm in enumerate(featurexml_list, 1):
        input_abs = os.path.abspath(fm)
        basename = os.path.splitext(os.path.basename(fm))[0]
        tmp_dir = output_dir

        print(f"\n  [{i}/{len(featurexml_list)}] {os.path.basename(fm)}")

        # 可选：强度预过滤
        if max_features > 0:
            filtered_fm = os.path.join(tmp_dir, f"{basename}_top{max_features}.featureXML")
            filtered = _filter_featurexml_top_intensity(input_abs, filtered_fm, max_features)
            if filtered:
                processing_fm = filtered_fm
                print(f"    强度过滤: 保留 top-{max_features} 特征")
            else:
                processing_fm = input_abs
        else:
            processing_fm = input_abs

        # Step 1: 电荷估计 + 加合物去卷积 — MetaboliteAdductDecharger（OpenMS 3.x）
        charged_fm = os.path.join(output_dir, f"{basename}_charged.featureXML")

        cmd = [decharger_bin]
        cmd += ["-in", processing_fm]
        cmd += ["-out_fm", charged_fm]
        cmd += ["-algorithm:MetaboliteFeatureDeconvolution:charge_min", "1"]
        cmd += ["-algorithm:MetaboliteFeatureDeconvolution:charge_max", str(max_charge)]
        cmd += ["-algorithm:MetaboliteFeatureDeconvolution:q_try", q_try]
        cmd += ["-algorithm:MetaboliteFeatureDeconvolution:mass_max_diff", str(mass_max_diff)]
        cmd += ["-algorithm:MetaboliteFeatureDeconvolution:unit", mass_unit]
        cmd += ["-algorithm:MetaboliteFeatureDeconvolution:charge_span_max", str(charge_span_max)]
        if negative_mode:
            # negative_mode 是 bool 参数，命令行裸 flag 不带值
            cmd += ["-algorithm:MetaboliteFeatureDeconvolution:negative_mode"]
        if intensity_filter:
            cmd += ["-algorithm:MetaboliteFeatureDeconvolution:intensity_filter"]
        if threads is not None and threads > 0:
            cmd += ["-threads", str(threads)]

        result = subprocess.run(cmd, capture_output=True, text=True, env=_openms_subprocess_env())
        if result.returncode != 0:
            detail = _openms_result_detail(result)
            raise RuntimeError(
                f"MetaboliteAdductDecharger failed for {input_abs} "
                f"(return code {result.returncode}): {detail[:1000]}"
            )
        _require_nonempty_file(charged_fm, "MetaboliteAdductDecharger output")

        print(f"    电荷估计完成: {os.path.basename(charged_fm)}")

        # Step 2: 导出 CSV
        output_csv = os.path.join(output_dir, f"{basename}_isotope_annotated.csv")

        export_cmd = [text_exporter_bin]
        export_cmd += ["-in", charged_fm]
        export_cmd += ["-out", output_csv]
        export_cmd += ["-no_ids"]

        export_result = subprocess.run(export_cmd, capture_output=True, text=True, env=_openms_subprocess_env())
        if export_result.returncode != 0:
            detail = _openms_result_detail(export_result)
            raise RuntimeError(
                f"TextExporter failed for {charged_fm} "
                f"(return code {export_result.returncode}): {detail[:1000]}"
            )
        _require_nonempty_file(output_csv, "TextExporter isotope output")
        _write_featurexml_peak_table(
            charged_fm, os.path.splitext(output_csv)[0] + "_feature_table.csv"
        )

    print(f"\n✅ 同位素分析完成，输出目录: {output_dir}")


# ============================= peak_group_alignment_openms =============================
def peak_group_alignment_openms_impl(
    input_dir: str,
    output_dir: str,
    file_pattern: str = "*.featureXML",
    rt_max_difference: float = 100.0,
    mz_max_difference: float = 0.3,
    mz_unit: str = "Da",
    aligner_rt_max_difference: float = 100.0,
    aligner_mz_max_difference: float = 0.3,
    aligner_mz_unit: str = "Da",
    max_num_peaks_considered: int = -1,
    second_nearest_gap: float = 2.0,
    ignore_charge: bool = False,
    use_identifications: bool = False,
    max_rt_shift: float | None = None,
    reference_index: int = 0,
    aligner_mz_pair_max_distance: float | None = None,
    threads: int | None = None,
    openms_path: str = "",
):
    """
    使用 OpenMS 工具链对多样本 LC-MS 特征进行保留时间对齐和峰组跨越样本分组。

    处理流程:
    1. MapAlignerPoseClustering: 基于 PoseClustering 算法对多个特征图进行保留时间对齐
       - 在特征图中找到对应的 landmark 特征对
       - 通过聚类估计 affine RT 变换
       - 输出对齐后的 featureXML 和变换参数 trafoXML

    2. FeatureLinkerUnlabeled: 将对齐后的特征跨样本分组
       - 基于 m/z 和 RT 相似度将不同样本中代表同一代谢物的特征归入同一组
       - 输出 consensusXML（共识特征图）

    参考:
    - Kenar, E. et al. Mol. Cell. Proteomics, 2014, 13(1), 348-359.
    - Pfeuffer, J. et al. Nature Methods, 2024.

    官方参数映射（OpenMS 3.5.0，与 `-write_ini` 导出一致）：
    | 官方参数 | 官方默认 | 本工具参数 |
    |---|---|---|
    | `algorithm:pairfinder:distance_RT:max_difference` | 100.0 | `aligner_rt_max_difference` |
    | `algorithm:pairfinder:distance_MZ:max_difference` | 0.3 | `aligner_mz_max_difference` |
    | `algorithm:pairfinder:distance_MZ:unit` | Da | `aligner_mz_unit` |
    | `algorithm:superimposer:max_shift` | 1000.0 | `max_rt_shift`（RT 最大漂移，None=官方默认） |
    | `algorithm:superimposer:mz_pair_max_distance` | 0.5 | `aligner_mz_pair_max_distance`（None=官方默认） |
    | `algorithm:max_num_peaks_considered` | 1000 | `max_num_peaks_considered`（-1=全部特征，官方默认仅前 1000） |
    | `reference:index` | 0 | `reference_index`（0=算法自选参考） |
    | `algorithm:distance_RT:max_difference` | 100.0 | `rt_max_difference`（FeatureLinker） |
    | `algorithm:distance_MZ:max_difference` | 0.3 | `mz_max_difference`（FeatureLinker） |
    | `algorithm:distance_MZ:unit` | Da | `mz_unit`（FeatureLinker） |
    | `algorithm:second_nearest_gap` | 2.0 | `second_nearest_gap`（FeatureLinker） |
    | `algorithm:use_identifications` | false | `use_identifications`（bool，命令行裸 flag） |
    | `algorithm:ignore_charge` | false | `ignore_charge`（bool，命令行裸 flag） |
    | `threads` | 1 | `threads` |

    > 注意：`use_identifications` / `ignore_charge` 在 3.5.0 是**裸 flag**（advanced=false，
    > 但可命令行设置），只能以不带值的形式传 true；带值（`... true`）会触发
    > `Trailing text argument(s) '[true]' given. Aborting!`。

    适用于：
    - 多样本 LC-MS 非靶向代谢组学中校正保留时间漂移
    - 将多个样本中代表同一化合物的特征归入同一行
    - 作为后续统计分析和差异分析的基础

    Parameters
    ----------
    input_dir : str
        输入目录，包含 .featureXML 文件（来自 FeatureFinderMetabo 等特征检测工具）。
    output_dir : str
        输出目录，保存对齐后的特征文件和共识特征表。
    file_pattern : str, default="*.featureXML"
        featureXML 文件匹配模式。
    rt_max_difference : float, default=100.0
        特征链接时的最大 RT 距离（秒），超过此值的特征永远不会被配对。
    mz_max_difference : float, default=0.3
        特征链接时的最大 m/z 距离。
    mz_unit : str, default="Da"
        m/z 距离单位："Da"（道尔顿）或 "ppm"。
    aligner_rt_max_difference : float, default=100.0
        RT 对齐时的最大 RT 距离（秒）。
    aligner_mz_max_difference : float, default=0.3
        RT 对齐时的最大 m/z 距离。
    aligner_mz_unit : str, default="Da"
        RT 对齐时的 m/z 距离单位："Da" 或 "ppm"。
    max_num_peaks_considered : int, default=-1
        RT 对齐时每个图谱考虑的最大特征数，-1 表示全部使用（官方默认 1000）。
    second_nearest_gap : float, default=2.0
        特征链接时，只有当最近邻距离乘以该因子仍小于第二近邻距离时，
        才认为匹配可靠。值越大越严格。
    ignore_charge : bool, default=False
        特征链接时是否忽略电荷状态。False 表示要求相同电荷。
    use_identifications : bool, default=False
        是否使用肽段鉴定信息辅助特征链接。
    max_rt_shift : float, optional
        RT 对齐允许的最大 RT 漂移（秒，双向，对应 superimposer:max_shift）。
        None 使用官方默认 1000。
    reference_index : int, default=0
        用第 N 个输入文件作对齐参考（1=第一个）；0=算法自选参考（默认）。
    aligner_mz_pair_max_distance : float, optional
        landmark 配对的 m/z 容差（superimposer:mz_pair_max_distance，与
        pairfinder 的 distance_MZ:max_difference 是两个不同概念）。None 使用官方默认 0.5。
    threads : int, optional
        并行线程数。
    openms_path : str, default=""
        OpenMS 可执行文件所在目录路径。留空则使用系统 PATH 中的默认路径。
    """

    print("\n[OpenMS-PeakGroup] 开始峰组对齐与特征分组...")
    print(f"  输入目录: {input_dir}")
    print(f"  RT 对齐容差: {aligner_rt_max_difference}s, m/z: {aligner_mz_max_difference}{aligner_mz_unit}")
    print(f"  链接容差: RT={rt_max_difference}s, m/z={mz_max_difference}{mz_unit}")

    os.makedirs(output_dir, exist_ok=True)
    input_abs = os.path.abspath(input_dir)
    output_abs = os.path.abspath(output_dir)

    # 构建可执行文件路径
    map_aligner_bin = _resolve_openms_binary("MapAlignerPoseClustering", openms_path)
    feature_linker_bin = _resolve_openms_binary("FeatureLinkerUnlabeled", openms_path)
    text_exporter_bin = _resolve_openms_binary("TextExporter", openms_path)

    # 查找输入文件
    feature_files = glob_ci(input_abs, file_pattern)
    if not feature_files:
        raise FileNotFoundError(f"在 {input_abs} 中未找到匹配 {file_pattern} 的 featureXML 文件")

    if len(feature_files) < 2:
        raise ValueError(f"至少需要 2 个 featureXML 文件进行对齐，当前找到 {len(feature_files)} 个")

    print(f"  找到 {len(feature_files)} 个特征文件")

    # 中间文件路径
    aligned_dir = os.path.join(output_abs, "aligned")
    os.makedirs(aligned_dir, exist_ok=True)

    trafo_dir = os.path.join(output_abs, "trafo")
    os.makedirs(trafo_dir, exist_ok=True)

    aligned_files = []
    trafo_files = []

    # =========================== Step 1: MapAlignerPoseClustering ===========================
    print("\n  [Step 1/2] MapAlignerPoseClustering: 保留时间对齐...")

    for i, feat_file in enumerate(feature_files):
        basename = os.path.splitext(os.path.basename(feat_file))[0]
        aligned_out = os.path.join(aligned_dir, f"{basename}_aligned.featureXML")
        trafo_out = os.path.join(trafo_dir, f"{basename}.trafoXML")

        aligned_files.append(aligned_out)
        trafo_files.append(trafo_out)

    # MapAlignerPoseClustering 一次性处理所有文件
    align_cmd = [
        map_aligner_bin,
        "-in", *feature_files,
        "-out", *aligned_files,
        "-trafo_out", *trafo_files,
    ]

    align_cmd += ["-algorithm:pairfinder:distance_RT:max_difference", str(aligner_rt_max_difference)]
    align_cmd += ["-algorithm:pairfinder:distance_MZ:max_difference", str(aligner_mz_max_difference)]
    align_cmd += ["-algorithm:pairfinder:distance_MZ:unit", aligner_mz_unit]
    align_cmd += ["-algorithm:max_num_peaks_considered", str(max_num_peaks_considered)]
    if max_rt_shift is not None:
        align_cmd += ["-algorithm:superimposer:max_shift", str(max_rt_shift)]
    if aligner_mz_pair_max_distance is not None:
        align_cmd += ["-algorithm:superimposer:mz_pair_max_distance", str(aligner_mz_pair_max_distance)]
    if reference_index and reference_index > 0:
        align_cmd += ["-reference:index", str(reference_index)]

    if threads is not None:
        align_cmd += ["-threads", str(threads)]

    print(f"  对齐 {len(feature_files)} 个特征图...")
    result = subprocess.run(align_cmd, capture_output=True, text=True, env=_openms_subprocess_env())

    if result.returncode != 0:
        detail = _openms_result_detail(result)
        raise RuntimeError(
            f"MapAlignerPoseClustering failed (return code {result.returncode}): {detail[:1000]}"
        )
    if len(aligned_files) != len(feature_files) or len(trafo_files) != len(feature_files):
        raise RuntimeError(
            f"MapAlignerPoseClustering output count mismatch: expected {len(feature_files)} "
            f"aligned and trafo files"
        )
    for path in aligned_files:
        _require_nonempty_file(path, "MapAlignerPoseClustering aligned output")
    for path in trafo_files:
        _require_nonempty_file(path, "MapAlignerPoseClustering transformation output")
    print(f"  ✅ RT 对齐完成，变换文件已保存至: {trafo_dir}")

    # ========================= Step 2: FeatureLinkerUnlabeled ===========================
    print("\n  [Step 2/2] FeatureLinkerUnlabeled: 跨样本特征分组...")

    consensus_xml = os.path.join(output_abs, "consensus_map.consensusXML")
    consensus_csv = os.path.join(output_abs, "feature_table_peakgroup.csv")

    link_cmd = [feature_linker_bin, "-in", *aligned_files, "-out", consensus_xml]

    # 距离参数
    link_cmd += ["-algorithm:distance_RT:max_difference", str(rt_max_difference)]
    link_cmd += ["-algorithm:distance_RT:exponent", "1.0"]
    link_cmd += ["-algorithm:distance_RT:weight", "1.0"]
    link_cmd += ["-algorithm:distance_MZ:max_difference", str(mz_max_difference)]
    link_cmd += ["-algorithm:distance_MZ:unit", mz_unit]
    link_cmd += ["-algorithm:distance_MZ:exponent", "2.0"]
    link_cmd += ["-algorithm:distance_MZ:weight", "1.0"]
    link_cmd += ["-algorithm:distance_intensity:weight", "0.0"]

    # 链接参数
    link_cmd += ["-algorithm:second_nearest_gap", str(second_nearest_gap)]
    # use_identifications/ignore_charge 是 3.5.0 裸 flag（advanced=false），
    # 只能不带值传 true；带值会触发 "Trailing text argument" Aborting，故仅在开启时传裸 flag。
    if use_identifications:
        link_cmd += ["-algorithm:use_identifications"]
    if ignore_charge:
        link_cmd += ["-algorithm:ignore_charge"]

    if threads is not None:
        link_cmd += ["-threads", str(threads)]

    result = subprocess.run(link_cmd, capture_output=True, text=True, env=_openms_subprocess_env())

    if result.returncode != 0:
        detail = _openms_result_detail(result)
        raise RuntimeError(
            f"FeatureLinkerUnlabeled failed (return code {result.returncode}): {detail[:1000]}"
        )
    _require_nonempty_file(consensus_xml, "FeatureLinkerUnlabeled consensus output")
    consensus_root = ET.parse(consensus_xml).getroot()
    map_lists = [
        element
        for element in consensus_root.iter()
        if element.tag.rsplit("}", 1)[-1] == "mapList"
    ]
    if not map_lists or int(map_lists[0].get("count", "-1")) != len(feature_files):
        observed = map_lists[0].get("count") if map_lists else "missing"
        raise RuntimeError(
            f"FeatureLinkerUnlabeled consensus map count mismatch: "
            f"expected {len(feature_files)}, observed {observed}"
        )

    print(f"  ✅ 特征分组完成: {os.path.basename(consensus_xml)}")

    # ====================== Step 3: TextExporter 导出 CSV ======================
    print("\n  [导出] 共识特征表 → CSV...")

    export_cmd = [text_exporter_bin]
    export_cmd += ["-in", consensus_xml]
    export_cmd += ["-out", consensus_csv]

    export_result = subprocess.run(export_cmd, capture_output=True, text=True, env=_openms_subprocess_env())

    if export_result.returncode != 0:
        detail = _openms_result_detail(export_result)
        raise RuntimeError(
            f"TextExporter failed for {consensus_xml} "
            f"(return code {export_result.returncode}): {detail[:1000]}"
        )
    _require_nonempty_file(consensus_csv, "TextExporter consensus output")
    canonical_csv = os.path.join(output_abs, "feature_table.csv")
    _write_consensus_feature_table(consensus_xml, canonical_csv, source_feature_files=feature_files)
    print(f"  ✅ 共识特征表已导出: {os.path.basename(consensus_csv)}")

    # ============================ 输出汇总 ============================
    print("\n✅ OpenMS-PeakGroup 处理完成")
    print(f"  对齐特征文件: {aligned_dir}")
    print(f"  RT 变换参数: {trafo_dir}")
    print(f"  共识特征图: {consensus_xml}")
    if os.path.exists(consensus_csv):
        print(f"  共识特征表: {consensus_csv}")
