"""Canonical V4 semantic tool catalog loader."""

from __future__ import annotations

import json
import importlib
import inspect
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.runtime_identity import assert_runtime_unchanged

CATALOG_PATH = Path(__file__).with_name("tool_catalog.json")
_SUPPORT_STATUSES = {"supported", "unsupported"}
#: ``implementation_status``：已实现；已有真实可调用函数但结论受外部运行时限制的声明。
#: ``not_implemented`` 的条目不得带有 ``mcp_tools``（不提供空壳入口）。
_IMPLEMENTATION_STATUSES = {"implemented", "requires_external_runtime"}

#: 条目级可选字段：旧条目不带这些字段时按默认值解释，因此旧目录读取保持兼容。
_OPTIONAL_ENTRY_FIELDS = frozenset({
    "module",
    "submodule",
    "implementation_status",
    "entry_kind",
    "requires_external_runtime",
    "required_parameters",
    "resource_parameters",
    "dispatch",
})


def _require_string(value: Any, context: str) -> None:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{context} must be a non-empty string")


def _validate_endpoint(endpoint: Any, context: str) -> None:
    if not isinstance(endpoint, dict):
        raise ValueError(f"{context} must be an object")
    required = {"parameter", "artifact_type"}
    if not required.issubset(endpoint) or not set(endpoint).issubset(
        required | {"when", "required_fields", "contract_note", "alternative_artifact_types"}
    ):
        raise ValueError(f"{context} must contain parameter and artifact_type with optional table contract")
    _require_string(endpoint["parameter"], f"{context}.parameter")
    _require_string(endpoint["artifact_type"], f"{context}.artifact_type")
    if "when" in endpoint and (not isinstance(endpoint["when"], dict) or not endpoint["when"]):
        raise ValueError(f"{context}.when must be a non-empty object")
    if "alternative_artifact_types" in endpoint:
        alternatives = endpoint["alternative_artifact_types"]
        if not isinstance(alternatives, list) or any(not isinstance(value, str) or not value for value in alternatives):
            raise ValueError(f"{context}.alternative_artifact_types must be non-empty strings")
    if "required_fields" in endpoint:
        fields = endpoint["required_fields"]
        if not isinstance(fields, list) or any(not isinstance(field, str) or not field for field in fields):
            raise ValueError(f"{context}.required_fields must be a list of non-empty strings")
    if "contract_note" in endpoint:
        _require_string(endpoint["contract_note"], f"{context}.contract_note")


def _validate_optional_entry_fields(entry: dict[str, Any], context: str) -> None:
    """校验模块元数据字段；缺省字段不改变旧条目语义（旧目录读取兼容）。

    - ``module`` / ``submodule``：字符串模块标识（如 ``03_statistics`` / ``univariate``）；
    - ``implementation_status``：``implemented`` 或 ``requires_external_runtime``；
    - ``entry_kind``：``legacy``（旧兼容入口）或 ``module_method``（五模块方法入口）；
    - ``requires_external_runtime``：布尔，表示真实执行仍依赖 R/CLI/模型/数据库；
    - ``required_parameters``：模块工具签名中所有无默认值的 MCP 参数名；
    - ``module_methods``：``{"callable", "file"}`` 映射，callable 是当前可导入的真实函数。
    """
    for field in ("module", "submodule"):
        if field in entry:
            _require_string(entry[field], f"{context}.{field}")
    if "implementation_status" in entry:
        if entry["implementation_status"] not in _IMPLEMENTATION_STATUSES:
            raise ValueError(
                f"{context}.implementation_status must be one of {sorted(_IMPLEMENTATION_STATUSES)}"
            )
    if "entry_kind" in entry and entry["entry_kind"] not in {"legacy", "module_method"}:
        raise ValueError(f"{context}.entry_kind must be legacy or module_method")
    if "requires_external_runtime" in entry:
        if not isinstance(entry["requires_external_runtime"], bool):
            raise ValueError(f"{context}.requires_external_runtime must be boolean")
    if "required_parameters" in entry:
        parameters = entry["required_parameters"]
        if (
            not isinstance(parameters, list)
            or any(not isinstance(name, str) or not name for name in parameters)
            or len(parameters) != len(set(parameters))
        ):
            raise ValueError(f"{context}.required_parameters must be a unique list of non-empty strings")
    if "resource_parameters" in entry:
        resources = entry["resource_parameters"]
        if (not isinstance(resources, list)
                or any(not isinstance(name, str) or not name.strip() for name in resources)
                or len(resources) != len(set(resources))):
            raise ValueError(f"{context}.resource_parameters must be unique non-empty strings")
        endpoints = [entry.get("primary_input", {}), entry.get("primary_output", {}),
                     *entry.get("additional_inputs", []), *entry.get("additional_outputs", [])]
        overlap = set(resources) & {item.get("parameter") for item in endpoints}
        if overlap:
            raise ValueError(f"{context}.resource_parameters overlaps artifact endpoints: {sorted(overlap)}")
    if "module_methods" in entry:
        methods = entry["module_methods"]
        if not isinstance(methods, dict) or not methods:
            raise ValueError(f"{context}.module_methods must be a non-empty object")
        for tool_name, method in methods.items():
            _require_string(tool_name, f"{context}.module_methods key")
            if tool_name not in entry["mcp_tools"]:
                raise ValueError(
                    f"{context}.module_methods lists {tool_name!r}, which is not in mcp_tools"
                )
            if not isinstance(method, dict) or set(method) != {"callable", "file"}:
                raise ValueError(f"{context}.module_methods[{tool_name!r}] requires callable and file")
            _require_string(method["callable"], f"{context}.module_methods[{tool_name!r}].callable")
            _require_string(method["file"], f"{context}.module_methods[{tool_name!r}].file")


def _validate_dispatch(entry: dict[str, Any], context: str) -> None:
    dispatch = entry.get("dispatch")
    if dispatch is None:
        return
    if not isinstance(dispatch, dict) or set(dispatch) != {"selector_parameters", "routes"}:
        raise ValueError(f"{context}.dispatch requires selector_parameters and routes")
    selectors = dispatch["selector_parameters"]
    if (not isinstance(selectors, list) or any(not isinstance(x, str) or not x for x in selectors)
            or len(set(selectors)) != len(selectors)):
        raise ValueError(f"{context}.dispatch selectors must be unique parameter names")
    routes = dispatch["routes"]
    if not isinstance(routes, list) or not routes:
        raise ValueError(f"{context}.dispatch.routes must not be empty")
    seen = set()
    for index, route in enumerate(routes):
        label = f"{context}.dispatch.routes[{index}]"
        required = {"when", "backend_tool", "legacy_tool", "implementation", "primary_input",
                    "additional_inputs", "primary_output", "required_parameters",
                    "parameters_required", "resource_parameters"}
        if not isinstance(route, dict) or set(route) != required:
            raise ValueError(f"{label} requires {sorted(required)}")
        when = route["when"]
        if (not isinstance(when, dict) or not set(when).issubset(selectors)
                or any(not isinstance(value, (str, bool, int, float)) for value in when.values())):
            raise ValueError(f"{label}.when must use declared selectors and scalar values")
        key = tuple(sorted(when.items()))
        if key in seen:
            raise ValueError(f"{label} duplicates a dispatch route")
        seen.add(key)
        for field in ("backend_tool", "legacy_tool"):
            _require_string(route[field], f"{label}.{field}")
        implementation = route["implementation"]
        if not isinstance(implementation, dict) or set(implementation) != {"module", "callable"}:
            raise ValueError(f"{label}.implementation requires module/callable")
        for field in ("module", "callable"):
            _require_string(implementation[field], f"{label}.implementation.{field}")
        _validate_endpoint(route["primary_input"], f"{label}.primary_input")
        _validate_endpoint(route["primary_output"], f"{label}.primary_output")
        if not isinstance(route["additional_inputs"], list):
            raise ValueError(f"{label}.additional_inputs must be a list")
        for endpoint in route["additional_inputs"]:
            _validate_endpoint(endpoint, f"{label}.additional_inputs")
        for field in ("required_parameters", "parameters_required", "resource_parameters"):
            values = route[field]
            if (not isinstance(values, list) or any(not isinstance(x, str) or not x for x in values)
                    or len(set(values)) != len(values)):
                raise ValueError(f"{label}.{field} must contain unique parameter names")


def resolve_dispatch_route(entry: dict[str, Any], parameters: dict[str, Any] | None = None,
                           *, strict: bool = True) -> dict[str, Any] | None:
    """Resolve one actual producer contract; unresolved selectors never imply all routes.

    required_parameters are top-level frontdoor inputs. parameters_required and
    resource_parameters name fields in its nested producer ``parameters`` object.
    Internal backend_tool/legacy_tool identities do not enable legacy MCP names.
    """
    from copy import deepcopy

    dispatch = entry.get("dispatch")
    if not dispatch:
        return None
    supplied = dict(parameters or {})
    matches = [route for route in dispatch["routes"]
               if all(supplied.get(key) == value for key, value in route["when"].items())]
    if len(matches) == 1:
        return deepcopy(matches[0])
    if strict:
        raise ValueError(f"{entry['keyword']}: explicit supported dispatch selection required")
    return None


def dispatch_selection_error(entry, parameters):
    if (entry.get("dispatch", {}).get("selector_parameters")
            and resolve_dispatch_route(entry, parameters, strict=False) is None):
        choices = [route["when"] for route in entry["dispatch"]["routes"]]
        return f"{entry['keyword']}: explicit supported dispatch selection required; choose one of {choices}"
    return None


@lru_cache(maxsize=None)
def _producer_signature(module: str, function: str, *, resolve_types: bool = False) -> inspect.Signature:
    # Importing the producer resolves thin aliases; it never runs the analysis.
    return inspect.signature(getattr(importlib.import_module(module), function), eval_str=resolve_types)


def _producer_parameters(implementation, *, resolve_types=False):
    signature = _producer_signature(implementation["module"], implementation["callable"],
                                    resolve_types=resolve_types)
    parameters = dict(signature.parameters)
    adapter = importlib.import_module(implementation["module"])
    if hasattr(adapter, "FORWARDED_PARAMETERS") and hasattr(adapter, "EXISTING_IMPLEMENTATION"):
        module, function = adapter.EXISTING_IMPLEMENTATION.rsplit(".", 1)
        forwarded = _producer_signature(module, function, resolve_types=resolve_types)
        parameters = {name: parameter for name, parameter in forwarded.parameters.items()
                      if name in adapter.FORWARDED_PARAMETERS}
        parameters.update({name: parameter for name, parameter in signature.parameters.items()
                           if parameter.kind not in {
                               inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}})
        if "group_mapping" in parameters:
            parameters["group_mapping"] = parameters["group_mapping"].replace(
                annotation=(dict | str | None) if resolve_types else "dict | str | None")
    return signature, parameters


def producer_parameter_contracts(entry: dict[str, Any], *, include_reserved: bool = False) -> list[dict[str, Any]]:
    """Describe nested producer arguments from the same callables used at dispatch.

    Runtime validation may include reserved fields hidden from model decisions. Each
    route retains its own parameter domain; fields are never unioned across
    GNPS operations or ORA backends. Direct module methods cover pathway tools
    whose registered frontdoor forwards a generic ``parameters`` object.
    """
    assert_runtime_unchanged()
    routes = entry.get("dispatch", {}).get("routes")
    if routes is None:
        routes = []
        for method in (entry.get("module_methods") or {}).values():
            path = str(method.get("file", ""))
            if path.startswith("src/tools/") and path.endswith(".py"):
                routes.append({**entry, "when": {}, "implementation": {
                    "module": path[:-3].replace("/", "."), "callable": method["callable"],
                }})
    result = []
    for route in routes:
        implementation = route["implementation"]
        supervised = entry["keyword"] in {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}
        signature, parameters = _producer_parameters(implementation)
        endpoints = [route.get("primary_input", {}), route.get("primary_output", {}),
                     *(route.get("additional_inputs") or [])]
        reserved = {endpoint["parameter"].removeprefix("parameters.") for endpoint in endpoints
                    if endpoint.get("parameter")}
        reserved.update(route.get("required_parameters") or [])
        reserved.discard(None)
        fields = {}
        for name, parameter in parameters.items():
            if (not include_reserved and name in reserved) or parameter.kind in {
                    inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD}:
                continue
            field = {"required": parameter.default is inspect.Parameter.empty}
            if parameter.annotation is not inspect.Parameter.empty:
                field["annotation"] = (parameter.annotation if isinstance(parameter.annotation, str)
                                       else str(parameter.annotation))
            if parameter.default is not inspect.Parameter.empty:
                try:
                    field["default"] = json.loads(json.dumps(parameter.default, allow_nan=False))
                except (TypeError, ValueError):
                    field["default_repr"] = repr(parameter.default)
            fields[name] = field
        result.append({"when": dict(route.get("when") or {}),
                       "producer": f"{implementation['module']}.{implementation['callable']}",
                       "parameters": fields, "reserved_parameters": sorted(reserved),
                       "accepts_extra_parameters": not supervised and any(
                           p.kind is inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())})
        if supervised:
            from src.tool_capabilities import capability_contract

            adapter = importlib.import_module(implementation["module"])
            result[-1]["conditions"] = {
                "model_identity": adapter.METHOD,
                "shared_capability": capability_contract("statistical_analysis_simca"),
                "adapter_limitations": list(adapter.LIMITATIONS),
                "resource_fields": "input_dir/output_dir/metadata_csv are outer arguments only",
            }
    return result


def required_producer_parameter_error(entry, arguments, *, outer, managed):
    """Validate the selected contract's required nested scientific arguments."""
    from pydantic import TypeAdapter, ValidationError

    selected = [contract for contract in producer_parameter_contracts(entry) if all(
        arguments.get(key) == value for key, value in contract["when"].items())]
    if len(selected) != 1:
        return None
    contract = selected[0]
    required = [name for name, field in contract["parameters"].items()
                if field["required"] and name not in outer and name not in managed]
    if not required:
        return None
    nested = arguments.get("parameters")
    if nested is not None and not isinstance(nested, dict):
        return "parameters 必须是对象"
    nested = nested or {}
    for name in required:
        if name not in nested:
            return f"缺少必填科学参数 parameters.{name}"
        if nested[name] is None:
            return f"必填科学参数 parameters.{name} 不能为 null"
    module, function = contract["producer"].rsplit(".", 1)
    _, parameters = _producer_parameters({"module": module, "callable": function},
                                         resolve_types=True)
    for name in required:
        annotation = parameters[name].annotation
        if annotation is inspect.Parameter.empty:
            continue
        try:
            TypeAdapter(annotation).validate_python(nested[name], strict=True)
        except ValidationError:
            return f"科学参数 parameters.{name} 类型错误，期望 {contract['parameters'][name]['annotation']}"
    return None


def _validate_catalog(catalog: Any) -> None:
    if not isinstance(catalog, dict) or set(catalog) != {"schema_version", "stages", "tools"}:
        raise ValueError("catalog must contain schema_version, stages, and tools")
    if catalog["schema_version"] != 1:
        raise ValueError("unsupported tool catalog schema_version")
    if not isinstance(catalog["stages"], dict) or not catalog["stages"]:
        raise ValueError("catalog stages must be a non-empty object")
    if not isinstance(catalog["tools"], list):
        raise ValueError("catalog tools must be a list")

    for stage, definition in catalog["stages"].items():
        _require_string(stage, "stage key")
        required = {"name_cn", "name_en", "mandatory", "mcp_category"}
        if not isinstance(definition, dict) or set(definition) != required:
            raise ValueError(f"stage {stage!r} must contain {sorted(required)}")
        _require_string(definition["name_cn"], f"stage {stage}.name_cn")
        _require_string(definition["name_en"], f"stage {stage}.name_en")
        _require_string(definition["mcp_category"], f"stage {stage}.mcp_category")
        if not isinstance(definition["mandatory"], bool):
            raise ValueError(f"stage {stage}.mandatory must be boolean")

    required_entry_fields = {
        "keyword",
        "stage",
        "aliases",
        "support_status",
        "mcp_tools",
        "primary_input",
        "primary_output",
    }
    seen_keys: set[tuple[str, str]] = set()
    seen_keywords: set[str] = set()
    seen_names: set[tuple[str, str]] = set()
    for index, entry in enumerate(catalog["tools"]):
        context = f"tools[{index}]"
        allowed_entry_fields = required_entry_fields | {
            "additional_inputs", "additional_outputs", "conditional_outputs", "input_dependent_outputs",
            "backend", "commercial_software", "limitations", "module_methods",
        } | _OPTIONAL_ENTRY_FIELDS
        if (
            not isinstance(entry, dict)
            or not required_entry_fields.issubset(entry)
            or not set(entry).issubset(allowed_entry_fields)
        ):
            raise ValueError(f"{context} must contain {sorted(required_entry_fields)}")
        _validate_optional_entry_fields(entry, context)
        _validate_dispatch(entry, context)
        _require_string(entry["keyword"], f"{context}.keyword")
        _require_string(entry["stage"], f"{context}.stage")
        if entry["stage"] not in catalog["stages"]:
            raise ValueError(f"{context} references unknown stage {entry['stage']!r}")
        key = (entry["stage"], entry["keyword"])
        if key in seen_keys or entry["keyword"] in seen_keywords:
            raise ValueError(f"duplicate catalog keyword {entry['keyword']!r}")
        seen_keys.add(key)
        seen_keywords.add(entry["keyword"])

        aliases = entry["aliases"]
        if not isinstance(aliases, list) or any(not isinstance(alias, str) or not alias for alias in aliases):
            raise ValueError(f"{context}.aliases must be a list of non-empty strings")
        if len(aliases) != len(set(aliases)):
            raise ValueError(f"{context}.aliases contains duplicates")
        for name in [entry["keyword"], *aliases]:
            name_key = (entry["stage"], name)
            if name_key in seen_names:
                raise ValueError(f"duplicate catalog keyword or alias {name!r} in {entry['stage']}")
            seen_names.add(name_key)
        status = entry["support_status"]
        if status not in _SUPPORT_STATUSES:
            raise ValueError(f"{context}.support_status must be supported or unsupported")
        tools = entry["mcp_tools"]
        if not isinstance(tools, list) or any(not isinstance(tool, str) or not tool for tool in tools):
            raise ValueError(f"{context}.mcp_tools must be an ordered list of tool names")
        if len(tools) != len(set(tools)):
            raise ValueError(f"{context}.mcp_tools contains duplicates")
        if (status == "supported") != bool(tools):
            raise ValueError(f"{context} support_status does not match mcp_tools")
        _validate_endpoint(entry["primary_input"], f"{context}.primary_input")
        additional_inputs = entry.get("additional_inputs", [])
        if not isinstance(additional_inputs, list):
            raise ValueError(f"{context}.additional_inputs must be a list")
        for endpoint_index, endpoint in enumerate(additional_inputs):
            _validate_endpoint(
                endpoint,
                f"{context}.additional_inputs[{endpoint_index}]",
            )
        input_parameters = [
            entry["primary_input"]["parameter"],
            *(endpoint["parameter"] for endpoint in additional_inputs),
        ]
        if len(input_parameters) != len(set(input_parameters)):
            raise ValueError(f"{context} input parameters contain duplicates")
        _validate_endpoint(entry["primary_output"], f"{context}.primary_output")
        dependent_outputs = entry.get("input_dependent_outputs", [])
        if not isinstance(dependent_outputs, list):
            raise ValueError(f"{context}.input_dependent_outputs must be a list")
        for dependent in dependent_outputs:
            if not isinstance(dependent, dict) or set(dependent) != {"input_artifact_type", "artifact_type"}:
                raise ValueError(f"{context}.input_dependent_outputs require input_artifact_type and artifact_type")
            _require_string(dependent["input_artifact_type"], f"{context}.input_dependent_outputs.input_artifact_type")
            _require_string(dependent["artifact_type"], f"{context}.input_dependent_outputs.artifact_type")
        conditional_outputs = entry.get("conditional_outputs", [])
        if not isinstance(conditional_outputs, list):
            raise ValueError(f"{context}.conditional_outputs must be a list")
        for condition in conditional_outputs:
            if not isinstance(condition, dict) or set(condition) != {"artifact_type", "when"}:
                raise ValueError(f"{context}.conditional_outputs require artifact_type and when")
            _require_string(condition["artifact_type"], f"{context}.conditional_outputs.artifact_type")
            if not isinstance(condition["when"], dict) or not condition["when"]:
                raise ValueError(f"{context}.conditional_outputs.when must be a non-empty object")
            for parameter, value in condition["when"].items():
                _require_string(parameter, f"{context}.conditional_outputs.when parameter")
                if not isinstance(value, (str, bool, int, float)):
                    raise ValueError(f"{context}.conditional_outputs.when values must be scalar")


def load_tool_catalog(path: str | Path = CATALOG_PATH) -> dict[str, Any]:
    """Load and validate a semantic catalog without consulting the MCP registry."""
    assert_runtime_unchanged()
    with Path(path).open(encoding="utf-8") as catalog_file:
        catalog = json.load(catalog_file)
    _validate_catalog(catalog)
    assert_runtime_unchanged()
    return catalog


TOOL_CATALOG = load_tool_catalog()
STAGE_DEFINITIONS = TOOL_CATALOG["stages"]
CATALOG_ENTRIES = TOOL_CATALOG["tools"]


def get_keywords() -> list[str]:
    """Return legacy V4 keywords in catalog order; module methods use get_module_entries."""
    return [entry["keyword"] for entry in CATALOG_ENTRIES if "module" not in entry]


def get_pipeline_stages() -> dict[str, dict[str, Any]]:
    """Return the legacy V4 PIPELINE_STAGES public shape."""
    pipeline_stages: dict[str, dict[str, Any]] = {}
    for stage, definition in STAGE_DEFINITIONS.items():
        pipeline_stages[stage] = {
            "name_cn": definition["name_cn"],
            "name_en": definition["name_en"],
            "keywords": [
                entry["keyword"] for entry in CATALOG_ENTRIES
                if entry["stage"] == stage and "module" not in entry
            ],
            "mandatory": definition["mandatory"],
        }
    return pipeline_stages


def get_catalog_entry(stage: str, keyword: str) -> dict[str, Any]:
    """Resolve a canonical keyword, alias, or registered MCP name within a stage."""
    matches = [
        entry
        for entry in CATALOG_ENTRIES
        if entry["stage"] == stage
        and (
            entry["keyword"] == keyword
            or keyword in entry["aliases"]
            or keyword in entry["mcp_tools"]
        )
    ]
    if not matches:
        raise KeyError((stage, keyword))
    if len(matches) != 1:
        raise ValueError(f"ambiguous catalog alias for {(stage, keyword)!r}")
    return matches[0]


def get_module_entries(module: str) -> list[dict[str, Any]]:
    """返回属于某个五模块条目（如 ``"03_statistics"``）的目录条目，顺序即目录顺序。

    不带 ``module`` 字段的旧条目不会被归入任何模块，因此旧查询方式不变。
    """
    return [entry for entry in CATALOG_ENTRIES if entry.get("module") == module]


def get_module_method(tool_name: str) -> dict[str, Any] | None:
    """返回某个 MCP 工具名对应的真实模块方法 ``{"callable", "file"}``，未声明时 ``None``。"""
    for entry in CATALOG_ENTRIES:
        method = entry.get("module_methods", {}).get(tool_name)
        if method is not None:
            return dict(method)
    return None


def get_implementation_status(tool_name: str) -> str:
    """返回工具的实现状态；未声明时按 ``supported`` 与 ``unsupported`` 推断旧语义。"""
    for entry in CATALOG_ENTRIES:
        if tool_name in entry["mcp_tools"]:
            declared = entry.get("implementation_status")
            if declared is not None:
                return declared
            return "implemented" if entry["support_status"] == "supported" else "not_implemented"
    raise KeyError(tool_name)


def legacy_stage_keywords() -> dict[str, list[str]]:
    """旧 stage→keywords 视图：只含**不带** ``module`` 的旧条目。

    新模块条目不会混入旧的 ``PIPELINE_STAGES``/``KEYWORDS`` 公开形状，因此依赖旧形状的
    读取方（``scripts/compat/paper_method_extractor_V4``）行为不变。
    """
    return {
        stage: [entry["keyword"] for entry in CATALOG_ENTRIES
                if entry["stage"] == stage and "module" not in entry]
        for stage in STAGE_DEFINITIONS
    }
