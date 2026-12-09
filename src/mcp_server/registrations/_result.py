"""Registrations 共享的薄结果封装。

这里**没有**任何统计、鉴定或通路算法，也不检查外部依赖是否可用：
每个 ``register_<method>`` 只在被调用时导入各自的真实入口函数并原样调用，
再把结果序列化为 JSON 文本返回给 MCP 客户端。

序列化是逐项显式的（``pandas.DataFrame`` / ``numpy`` 数组 / ``pathlib.Path`` /
嵌套 dict、list、tuple 标量），而不是 ``default=str`` 之类的宽松回退：无法序列化的
对象直接 ``TypeError``，不会把对象 repr 混进工具结果冒充数据。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

#: 单个表格 / 数组直接嵌入 JSON 的上限；超过时要求调用方先落盘再返回路径。
INLINE_TABLE_LIMIT = 1000

#: 所有注册文件的统一声明：注册本身不等于外部 R/CLI/模型/数据库已可用。
EXTERNAL_EXECUTION_NOT_CLAIMED = (
    "本次注册只证明函数可导入、可调用并返回结构化结果；不声明外部 R/CLI/模型/数据库后端"
    "已在本机实际执行。真实后端是否可用以各生产者写下的审计与运行证据为准。"
)


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (int, np.integer)):
        return int(value)
    if isinstance(value, (float, np.floating)):
        number = float(value)
        return number if np.isfinite(number) else None
    if isinstance(value, np.datetime64):
        return np.datetime_as_string(value)
    return value


def jsonable(value: Any, *, name: str = "result") -> Any:
    """把生产者返回值转换成可 JSON 序列化的结构；未知类型直接失败。"""
    value = _scalar(value)
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, pd.DataFrame):
        if len(value) > INLINE_TABLE_LIMIT:
            raise ValueError(
                f"{name} contains {len(value)} rows (> {INLINE_TABLE_LIMIT}); "
                "export it to the run directory and return the path instead"
            )
        columns = [str(column) for column in value.columns]
        if len(set(columns)) != len(columns):
            raise ValueError(f"{name} has duplicate column labels; refusing to merge them")
        return {
            "type": "table",
            "columns": columns,
            "index": [str(entry) for entry in value.index],
            "index_name": None if value.index.name is None else str(value.index.name),
            "rows": [[_scalar(cell) for cell in row] for row in value.itertuples(index=False)],
        }
    if isinstance(value, pd.Series):
        return jsonable(value.to_frame(name=str(value.name or "value")), name=name)
    if isinstance(value, pd.Index):
        return [str(entry) for entry in value]
    if isinstance(value, np.ndarray):
        if value.size > INLINE_TABLE_LIMIT:
            raise ValueError(
                f"{name} is an array with {value.size} values (> {INLINE_TABLE_LIMIT}); "
                "export it to the run directory and return the path instead"
            )
        return jsonable(value.tolist(), name=name)
    if isinstance(value, dict):
        output: dict[str, Any] = {}
        for key, item in value.items():
            text = str(key)
            if text in output:
                raise ValueError(f"{name} has duplicate keys after string conversion: {text!r}")
            output[text] = jsonable(item, name=f"{name}[{text}]")
        return output
    if isinstance(value, (list, tuple)):
        return [jsonable(item, name=f"{name}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, (set, frozenset)):
        raise TypeError(
            f"{name} contains an unordered {type(value).__name__}; "
            "return a deterministically ordered sequence instead"
        )
    raise TypeError(f"{name} contains unsupported type {type(value).__name__}")


def tool_payload(tool: str, result: Any, *, extra: dict[str, Any] | None = None) -> str:
    """统一返回结构：``{"tool", "execution_kind": "python_callable", "result", ...}``。"""
    payload: dict[str, Any] = {
        "tool": str(tool),
        "execution_kind": "python_callable",
        "external_runtime_claimed": False,
        "external_runtime_note": EXTERNAL_EXECUTION_NOT_CLAIMED,
        "result": jsonable(result, name=f"{tool}.result"),
    }
    if extra:
        payload.update(jsonable(extra, name=f"{tool}.extra"))
    return json.dumps(payload, ensure_ascii=False, allow_nan=False)


def dataframe_from_table(table: Any, *, name: str) -> pd.DataFrame:
    """把 MCP 传入的行式表（list[dict] 或 ``{"columns": [...], "rows": [[...]]}``）转成 DataFrame。

    只做形状与列名校验，不改数值：MCP 客户端传矩阵本身不会经过 CSV 往返丢失精度。
    """
    if isinstance(table, pd.DataFrame):
        frame = table
    elif isinstance(table, dict):
        columns = table.get("columns")
        rows = table.get("rows")
        if not isinstance(columns, list) or not isinstance(rows, list):
            raise ValueError(f"{name} must provide 'columns' and 'rows' lists")
        frame = pd.DataFrame([list(row) for row in rows], columns=[str(c) for c in columns])
    elif isinstance(table, list):
        if not table:
            raise ValueError(f"{name} must not be empty")
        frame = pd.DataFrame.from_records(table)
    else:
        raise ValueError(f"{name} must be a list of records or an object with columns/rows")
    if frame.columns.duplicated().any():
        raise ValueError(f"{name} has duplicate column labels")
    frame.columns = [str(column) for column in frame.columns]
    return frame


def resolve_run_dir(output_dir: str) -> Path:
    """校验调用方给出的是已分配的运行目录（索引 API 不创建目录、不复用运行）。"""
    path = Path(output_dir)
    if not path.is_dir():
        raise FileNotFoundError(
            f"output_dir 必须是已存在的运行目录（src.run_directories 分配）: {output_dir}"
        )
    return path


def write_frame(frame: pd.DataFrame, output_dir: str, filename: str) -> tuple[str, str]:
    """在调用方分配的运行目录内写出一个 CSV，返回 (路径, SHA256)。"""
    import hashlib

    if Path(filename).name != filename:
        raise ValueError("filename must be a plain file name inside output_dir")
    target = resolve_run_dir(output_dir) / filename
    if target.exists():
        raise FileExistsError(f"refusing to overwrite an existing file: {target}")
    frame.to_csv(target, index=False)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    return str(target), digest
