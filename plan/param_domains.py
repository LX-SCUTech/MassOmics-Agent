"""执行阶段只统一等价写法，按 MCP 注册信息校验已有参数的类型。"""

from typing import Any, Optional

from pydantic import TypeAdapter, ValidationError


_ALLOWED = {
    "presence_basis": ("legacy_finite", "detected", "detected_or_gapfilled"),
    "ion_mode": ("positive", "negative", None),
}
_ALIASES = {
    "ion_mode": {"pos": "positive", "+": "positive", "neg": "negative", "-": "negative"},
}


def normalize_param(tool: str, param: str, value: Any) -> Any:
    """保留已声明的空值，拒绝无法等价转换的枚举值。"""
    allowed = _ALLOWED.get(param)
    if allowed is None:
        return value
    if isinstance(value, str):
        key = value.strip().lower()
        canonical = _ALIASES.get(param, {}).get(key, key)
        if canonical in allowed:
            return canonical
    elif value is None and None in allowed:
        return None
    raise ValueError(f"工具 {tool} 参数 {param!r} 值非法: {value!r}，允许值为 {allowed}")


def _schema_branches(schema: dict) -> list[dict]:
    """展开 schema 的候选分支：``anyOf`` 联合（如 ``float | None``）逐支判定。"""
    branches = [schema]
    any_of = schema.get("anyOf")
    if isinstance(any_of, list):
        branches = [b for b in any_of if isinstance(b, dict)]
        if not branches:
            branches = [schema]
    return branches


def _matches_integer(value: Any) -> bool:
    """与 pydantic lax int 判定对齐（bool 是 int 子类，故接受）。"""
    if isinstance(value, (bool, int)):
        return True
    if isinstance(value, float):
        return value.is_integer()
    if isinstance(value, str):
        try:
            return float(value.strip()).is_integer()
        except ValueError:
            return False
    return False


_INTEGER_TYPES = frozenset({"integer", "int"})
_NUMBER_TYPES = frozenset({"number", "float"})
_BOOLEAN_ADAPTER = TypeAdapter(bool)


def _matches_number(value: Any) -> bool:
    if isinstance(value, (bool, int, float)):
        return True
    if isinstance(value, str):
        try:
            float(value.strip())
        except ValueError:
            return False
        return True
    return False


def check_value_type(schema: Optional[dict], value: Any, *, param: str = "") -> Optional[str]:
    """按单个参数 schema 校验值的类型；非法返回错误描述，合法/不判定返回 None。

    ``schema`` 取自 MCP 注册表 ``registry[tool]["params"][name]``（唯一权威来源，
    见 ``src/tool_registry.py``）。只对 ``integer`` 严格判定（含 ``anyOf`` 联合中的
    integer 分支），``number`` 拒绝非数值类型；纯string/nullable-string拒绝非字符串，
    boolean/nullable-boolean 与 MCP 的 Pydantic 布尔转换契约一致；array 检查序列、长度及元素类型。
    """
    if not isinstance(schema, dict) or not schema:
        return None
    branches = _schema_branches(schema)
    declared = [str(b.get("type") or "") for b in branches]
    if "array" in declared and set(declared) <= {"array", "null"}:
        if value is None and "null" in declared:
            return None
        if not isinstance(value, (list, tuple)):
            return f"参数 {param!r} 类型非法: {value!r}；期望 JSON 数组（array），不能用逗号字符串"
        branch = next(b for b in branches if b.get("type") == "array")
        if len(value) < branch.get("minItems", 0) or len(value) > branch.get("maxItems", float("inf")):
            return f"参数 {param!r} 数组长度不符合注册合同"
        prefix = branch.get("prefixItems") or []
        for index, item in enumerate(value):
            item_schema = prefix[index] if index < len(prefix) else branch.get("items", {})
            error = check_value_type(item_schema, item, param=f"{param}[{index}]")
            if error:
                return error
        return None
    if "boolean" in declared and set(declared) <= {"boolean", "null"}:
        if value is None and "null" in declared:
            return None
        try:
            _BOOLEAN_ADAPTER.validate_python(value)
        except ValidationError:
            return (
                f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；"
                "期望布尔开关（boolean，true/false），不能把比例阈值当作开关"
            )
        return None
    if "string" in declared and set(declared) <= {"string", "null"}:
        if isinstance(value, str) or (value is None and "null" in declared):
            return None
        return f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；期望字符串（string）"
    if not any(t in _INTEGER_TYPES or t in _NUMBER_TYPES for t in declared):
        return None
    if value is None:
        if "null" in declared:
            return None
        return f"参数 {param!r} 不接受 None（期望 {declared}）"
    if any(t in _INTEGER_TYPES for t in declared):
        if _matches_integer(value):
            return None
        return (
            f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；"
            f"期望整数（integer）"
        )
    if isinstance(value, bool):
        return (f"参数 {param!r} 类型非法: {value!r}；期望明确数值（number），"
                "布尔开关不能转换为数值强度或阈值")
    if _matches_number(value):
        numeric = float(value)
        numeric_branches = [b for b in branches if b.get("type") in _NUMBER_TYPES]
        if numeric_branches and not any(
            ("minimum" not in b or numeric >= b["minimum"])
            and ("maximum" not in b or numeric <= b["maximum"])
            for b in numeric_branches
        ):
            return f"参数 {param!r} 数值 {value!r} 不符合注册合同边界 {numeric_branches}"
        return None
    return (
        f"参数 {param!r} 类型非法: {value!r}（{type(value).__name__}）；期望数值（number）"
    )
