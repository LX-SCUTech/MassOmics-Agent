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
    declared_count: str | None  # raw @count of the first such spectrumList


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
    """Stream-parse ``path`` into a compact structure summary.

    Only local names are kept on a start-tag stack, so no element objects are
    retained between events; each closed element is detached from its parent
    and cleared.  Attributes of the target ``spectrumList`` are copied out
    *before* the element is cleared.  ``iterparse`` raises ``ParseError`` when
    the document is truncated (root element never closed) or malformed.
    """
    root_tag: object = None
    open_elements: list[ET.Element] = []
    names: list[str] = []  # local names of open elements, parallel to the stack
    spectrum_count = 0
    list_paths = 0
    declared_count: str | None = None

    for event, elem in ET.iterparse(path, events=("start", "end")):
        name = _local_name(elem.tag)
        if event == "start":
            if root_tag is None:
                root_tag = elem.tag
            # mzML/run/spectrumList: the root, <run> and this list are open.
            if name == SPECTRUM_LIST_TAG and names[-2:] == [MZML_TAG, RUN_TAG]:
                list_paths += 1
                if declared_count is None:
                    declared_count = elem.get("count")
            elif name == SPECTRUM_TAG and list_paths and names[-1:] == [SPECTRUM_LIST_TAG]:
                spectrum_count += 1
            open_elements.append(elem)
            names.append(name)
            continue

        # event == "end": detach the completed element so its subtree (large
        # binaryDataArray payloads) can be freed, then release its own content.
        open_elements.pop()
        names.pop()
        if open_elements:
            try:
                open_elements[-1].remove(elem)
            except ValueError:  # pragma: no cover - defensive
                pass
        elem.clear()

    if root_tag is None:
        raise MzmlValidationError("输出文件不含任何 XML 元素")
    return _MzmlStructure(root_tag, spectrum_count, list_paths, declared_count)


def validate_mzml(path: str | os.PathLike[str], *, require_spectra: bool = True) -> int:
    """Validate an mzML file and return its actual spectrum count.

    Args:
        path: mzML file to check (opened read-only).
        require_spectra: when True (default), the file must contain at least one
            spectrum; the declared-vs-actual count check always applies.

    Raises:
        MzmlValidationError: with a readable reason when the file is missing,
            empty, truncated, not mzML, lacks a declared count, or the declared
            and actual spectrum counts disagree.
    """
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
        raise MzmlValidationError(
            f"根元素不是 mzML（实际为 {root_name!r}；仅接受 mzML 或 indexedmzML）"
        )
    namespace = _tag_namespace(structure.root_tag)
    if namespace and namespace != MZML_NAMESPACE:
        raise MzmlValidationError(f"mzML 命名空间无法识别: {namespace}")

    if structure.spectrum_list_paths == 0:
        raise MzmlValidationError("缺少 mzML/run/spectrumList 子元素")
    if structure.spectrum_list_paths > 1:
        raise MzmlValidationError(
            f"mzML/run 下找到 {structure.spectrum_list_paths} 个 spectrumList，只允许一个"
        )

    declared_raw = structure.declared_count
    if declared_raw is None or not declared_raw.strip():
        raise MzmlValidationError("spectrumList 缺少 count 属性")
    try:
        declared = int(declared_raw.strip())
    except ValueError:
        raise MzmlValidationError(f"spectrumList count 不是整数: {declared_raw!r}") from None
    if declared < 0:
        raise MzmlValidationError(f"spectrumList count 为负数: {declared}")
    if declared != structure.spectrum_count:
        raise MzmlValidationError(
            f"spectrumList 声明 {declared} 张谱图，实际解析到 {structure.spectrum_count} 张"
        )
    if require_spectra and structure.spectrum_count == 0:
        raise MzmlValidationError("mzML 中谱图数为 0")
    return structure.spectrum_count
