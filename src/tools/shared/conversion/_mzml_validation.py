"""Shared mzML output validation for RAW -> mzML producers.

The conversion helpers in this package must never report success based on a
converter exit code alone: msconvert / ThermoRawFileParser can exit 0 while
writing an empty, truncated or spectrum-less file, and the old wrappers then
logged "Success" and discarded the stderr that explained the failure.  This
module parses the *whole* output with ``xml.etree.ElementTree.iterparse``
(bounded memory: closed elements are detached and cleared as they are read) and
enforces:

* the file exists and is non-empty;
* it is a complete XML document (root element closed, no parse error such as a
  truncated tail);
* the root is a namespaced ``mzML`` element, either plain (``<mzML>``) or the
  standard indexed form (``<indexedmzML><mzML>...``) that msconvert emits by
  default; scientific metadata is not altered in any way;
* the document contains exactly one ``mzML/run/spectrumList`` whose declared
  ``count`` is a non-negative integer equal to the number of actual
  ``spectrum`` children, and (by default) is greater than zero.

The file is only ever opened read-only: nothing is modified or deleted, so
incomplete outputs stay on disk for diagnostics.
"""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

MZML_NAMESPACE = "http://psi.hupo.org/ms/mzml"

# Element names checked by the validator (case-sensitive, as in the mzML spec).
MZML_TAG = "mzML"
INDEXED_MZML_TAG = "indexedmzML"
RUN_TAG = "run"
SPECTRUM_LIST_TAG = "spectrumList"
SPECTRUM_TAG = "spectrum"

_ACCEPTED_ROOTS = (MZML_TAG, INDEXED_MZML_TAG)


class MzmlValidationError(RuntimeError):
    """A produced mzML file is missing, empty, truncated or otherwise invalid."""


@dataclass(frozen=True)
class _MzmlStructure:
    """Compact summary of one streamed mzML document."""

    root_tag: object
    spectrum_count: int
    spectrum_list_paths: int  # count of spectrumList elements at mzML/run/
    declared_count: str | None  # raw @count of the mzML run spectrumList
    start_time: str | None


def _local_name(tag: object) -> str:
    """Return the namespace-stripped tag name (empty for comments/PIs)."""
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _tag_namespace(tag: object) -> str:
    """Return the namespace URI of a ``{ns}local`` tag, or ``""``."""
    if isinstance(tag, str) and tag.startswith("{"):
        return tag[1:].split("}", 1)[0]
    return ""


def _parse_mzml_structure(path: Path) -> _MzmlStructure:
    """流式读取标准 mzML 层级，只统计目标 run 的直接谱图。"""
    root_tag: object = None
    stack: list[tuple[str, str]] = []
    spectrum_count = 0
    run_count = 0
    run_element_count = 0
    list_paths = 0
    spectrum_list_element_count = 0
    declared_count: str | None = None
    start_time: str | None = None
    inner_mzml_count = 0
    indexed_children: list[str] = []
    spectrum_element_count = 0

    for event, elem in ET.iterparse(path, events=("start", "end")):
        local = _local_name(elem.tag)
        namespace = _tag_namespace(elem.tag)
        if event == "start":
            if local == SPECTRUM_TAG:
                spectrum_element_count += 1
            elif local == RUN_TAG:
                run_element_count += 1
            elif local == SPECTRUM_LIST_TAG:
                spectrum_list_element_count += 1
            if root_tag is None:
                root_tag = elem.tag
                expected_root = local
                if expected_root not in _ACCEPTED_ROOTS or namespace != MZML_NAMESPACE:
                    raise MzmlValidationError("根元素必须是 PSI mzML 命名空间中的 mzML 或 indexedmzML")
            expected_namespace = MZML_NAMESPACE
            depth = len(stack)
            if depth == 1:
                indexed_children.append(local)
            if namespace != expected_namespace:
                raise MzmlValidationError(f"mzML 层级元素命名空间无效: {local}")
            if depth == 0:
                if local != _local_name(root_tag):
                    raise MzmlValidationError("mzML 根元素层级无效")
            elif _local_name(root_tag) == MZML_TAG:
                if depth == 1 and local == RUN_TAG:
                    run_count += 1
                    start_time = elem.get("startTimeStamp")
                elif depth == 2 and local == SPECTRUM_LIST_TAG and stack[-1][0] == RUN_TAG:
                    list_paths += 1
                    declared_count = elem.get("count")
                elif depth == 3 and local == SPECTRUM_TAG and stack[-1][0] == SPECTRUM_LIST_TAG:
                    spectrum_count += 1
            else:
                if depth == 1 and local == MZML_TAG:
                    inner_mzml_count += 1
                elif depth == 2 and local == RUN_TAG and stack[-1][0] == MZML_TAG:
                    run_count += 1
                    start_time = elem.get("startTimeStamp")
                elif depth == 3 and local == SPECTRUM_LIST_TAG and stack[-1][0] == RUN_TAG:
                    list_paths += 1
                    declared_count = elem.get("count")
                elif depth == 4 and local == SPECTRUM_TAG and stack[-1][0] == SPECTRUM_LIST_TAG:
                    spectrum_count += 1
            stack.append((local, namespace))
            continue

        if not stack or stack.pop()[0] != local:
            raise MzmlValidationError("mzML XML 层级无法配对")
        elem.clear()

    root_name = _local_name(root_tag)
    if root_name == INDEXED_MZML_TAG:
        required_children = [MZML_TAG, "indexList", "indexListOffset", "fileChecksum"]
        if inner_mzml_count != 1 or indexed_children != required_children:
            raise MzmlValidationError(
                "indexedmzML 必须包含且只包含按顺序排列的 mzML、indexList、indexListOffset 和 fileChecksum"
            )
    if root_name == MZML_TAG and any(
        child in {"indexList", "indexListOffset", "fileChecksum"} for child in indexed_children
    ):
        raise MzmlValidationError("普通 mzML 根元素不能包含 indexedmzML 层级")
    if run_count != 1:
        raise MzmlValidationError(f"mzML 必须恰好包含一个 run，实际找到 {run_count} 个")
    if run_element_count != run_count:
        raise MzmlValidationError("run 必须是标准 mzML 直接子层级")
    if spectrum_list_element_count != list_paths:
        raise MzmlValidationError("spectrumList 必须是唯一 run 的直接子元素")
    if spectrum_element_count != spectrum_count:
        raise MzmlValidationError("spectrum 必须是唯一 mzML/run/spectrumList 的直接子元素")
    return _MzmlStructure(root_tag, spectrum_count, list_paths, declared_count, start_time)


def _validate_mzml(path: str | os.PathLike[str], *, require_spectra: bool = True) -> tuple[int, str | None]:
    target = Path(path)
    try:
        size = target.stat().st_size
    except FileNotFoundError:
        raise MzmlValidationError("输出文件不存在") from None
    except OSError as exc:
        raise MzmlValidationError(f"无法读取输出文件信息: {exc}") from exc
    if size == 0:
        raise MzmlValidationError("输出文件为空 (0 字节)")
    try:
        structure = _parse_mzml_structure(target)
    except ET.ParseError as exc:
        raise MzmlValidationError(f"mzML 不是完整有效的 XML（可能被截断）: {exc}") from exc
    except OSError as exc:
        raise MzmlValidationError(f"无法读取 mzML 文件: {exc}") from exc
    root_name = _local_name(structure.root_tag)
    if root_name not in _ACCEPTED_ROOTS:
        raise MzmlValidationError(f"根元素不是 mzML（实际为 {root_name!r}）")
    if structure.spectrum_list_paths != 1:
        raise MzmlValidationError(
            f"mzML/run 下必须恰好包含一个 spectrumList，实际找到 {structure.spectrum_list_paths} 个")
    declared_raw = structure.declared_count
    if declared_raw is None or not declared_raw.strip():
        raise MzmlValidationError("spectrumList 缺少 count 属性")
    if not declared_raw.strip().isascii() or not declared_raw.strip().isdigit():
        raise MzmlValidationError(f"spectrumList count 不是非负整数: {declared_raw!r}")
    declared = int(declared_raw.strip())
    if declared != structure.spectrum_count:
        raise MzmlValidationError(
            f"spectrumList 声明 {declared} 张谱图，实际解析到 {structure.spectrum_count} 张")
    if require_spectra and structure.spectrum_count == 0:
        raise MzmlValidationError("mzML 中谱图数为 0")
    return structure.spectrum_count, structure.start_time


def validate_mzml(path: str | os.PathLike[str], *, require_spectra: bool = True) -> int:
    """校验 PSI mzML 结构与真实谱图数量，返回谱图数。"""
    return _validate_mzml(path, require_spectra=require_spectra)[0]


def validate_mzml_details(path: str | os.PathLike[str]) -> dict:
    """校验转换产物，并返回本文件谱图数量及其 run 采集时间。"""
    spectra, start_time = _validate_mzml(path)
    return {"spectrum_count": spectra, "start_time": start_time}



def collect_output_metrics(output_dir, converted_files=()):
    """仅使用当前转换工具回报的成功产物登记采集信息，不扫描旧文件。"""
    from src.tools.shared.acquisition import acquisition_sample_facts
    from src.measurement_provenance import write_acquisition_samples

    converted_files = list(converted_files)
    entries = [(record["path"], record.get("start_time")) for record in converted_files]
    acquisition = acquisition_sample_facts(entries)
    if converted_files:
        write_acquisition_samples(output_dir, acquisition["samples"])
    return {"acquisition_samples": acquisition}
