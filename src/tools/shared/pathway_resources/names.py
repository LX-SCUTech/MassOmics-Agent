"""Local KEGG labels for ORA, Agent C and the web. Never infer identity from a name."""
from functools import lru_cache
from pathlib import Path
import re
import warnings

NAME_DIR = Path(__file__).resolve().parent


@lru_cache(maxsize=2)
def _read_names(path, entity, file_version):
    """Cache by file identity and revision. Keep cached alias lists immutable."""
    compound = entity == "compound"
    prefix, pattern = ("cpd:", r"C[0-9]{5}") if compound else ("path:", r"map[0-9]{5}")
    names = {}
    conflicts = set()
    with path.open("rb") as handle:
        for number, raw in enumerate(handle, 1):
            try:
                line = raw.decode("utf-8-sig").rstrip("\r\n")
            except UnicodeDecodeError:
                warnings.warn(f"{path}:{number} KEGG 名称行编码损坏，已跳过", stacklevel=2)
                continue
            if not line.strip() or line.startswith("#"):
                continue
            fields = line.split("\t")
            key = fields[0].strip().removeprefix(prefix)
            label = fields[1].strip() if len(fields) == 2 else ""
            value = tuple(n.strip() for n in label.split(";") if n.strip()) if compound else label
            if not re.fullmatch(pattern, key) or not value:
                warnings.warn(f"{path}:{number} KEGG 名称行格式错误，已跳过", stacklevel=2)
                continue
            if key in names or key in conflicts:
                if names.get(key) != value:
                    conflicts.add(key)
                    names.pop(key, None)
                reason = "名称冲突，保留编号" if key in conflicts else "已合并相同记录"
                warnings.warn(f"{path}:{number} KEGG 编号 {key} 重复，{reason}", stacklevel=2)
                continue
            names[key] = value
    return names


def _names(entity):
    path = NAME_DIR / f"kegg_{entity}_names.tsv"
    try:
        info = path.stat()
        version = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
        names = _read_names(path, entity, version)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        warnings.warn(f"KEGG 名称表 {path} 无法读取，保留编号。{exc}", stacklevel=2)
        return {}
    if entity == "compound":
        return {key: list(values) for key, values in names.items()}
    return names.copy()


def kegg_pathway_names() -> dict[str, str]:
    return _names("pathway")


def kegg_compound_names() -> dict[str, list[str]]:
    return _names("compound")
