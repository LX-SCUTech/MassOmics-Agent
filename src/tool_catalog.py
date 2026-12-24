"""Current module catalog for public tools."""

from __future__ import annotations

import json
from copy import deepcopy
import importlib
import inspect
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.runtime_identity import assert_runtime_unchanged, read_runtime_source

CATALOG_PATH = Path(__file__).with_name("tool_catalog.json")
_SUPPORT_STATUSES = {"supported", "unsupported"}
_IMPLEMENTATION_STATUSES = {"implemented", "requires_external_runtime"}

_OPTIONAL_ENTRY_FIELDS = frozenset({
    "module",
    "submodule",
    "implementation_status",
    "entry_kind",
    "requires_external_runtime",
    "required_parameters",
    "resource_parameters",
    "output_filenames", "group_parameters", "primary_result", "result_views",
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
    """Validate metadata consumed by planning, execution and version checks."""
    for field in ("module", "submodule"):
        if field in entry:
            _require_string(entry[field], f"{context}.{field}")
    if "implementation_status" in entry:
        if entry["implementation_status"] not in _IMPLEMENTATION_STATUSES:
            raise ValueError(
                f"{context}.implementation_status must be one of {sorted(_IMPLEMENTATION_STATUSES)}"
            )
    if entry.get("entry_kind") != "module_method":
        raise ValueError(f"{context} requires a module method")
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
    if "output_filenames" in entry:
        files = entry["output_filenames"]
        if not isinstance(files, dict) or entry["primary_output"]["parameter"] not in files:
            raise ValueError(f"{context} missing primary output filename")
        for parameter, filename in files.items():
            _require_string(parameter, context)
            _require_string(filename, context)
            if Path(filename).name != filename or not filename.endswith(".csv"):
                raise ValueError(f"{context} invalid output filename")
        if len(set(files.values())) != len(files):
            raise ValueError(f"{context} duplicate output filenames")
    if "group_parameters" in entry:
        pair = entry["group_parameters"]
        if (not isinstance(pair, list) or len(pair) != 2 or not all(isinstance(p, str) and p for p in pair)
                or pair[0] == pair[1] or "rows" not in entry.get("required_parameters", [])):
            raise ValueError(f"{context} invalid group parameters")
    if "primary_result" in entry:
        _require_string(entry["primary_result"], context)
    if "result_views" in entry:
        views = entry["result_views"]
        if (not isinstance(views, dict) or not views
                or entry.get("primary_result", "").split(".")[-1] not in views
                or any(not isinstance(kind, str) or not kind for kind in views.values())
                or len(set(views.values())) != len(views)):
            raise ValueError(f"{context} invalid result views")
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
        required = {"when", "backend_tool", "implementation", "primary_input",
                    "additional_inputs", "primary_output", "required_parameters",
                    "parameters_required", "resource_parameters"}
        optional = {"result_files", "candidate_source", "input_preparation", "runtime_requirements"}
        if not isinstance(route, dict) or not required <= route.keys() <= required | optional:
            raise ValueError(f"{label} requires {sorted(required)}")
        if "input_preparation" in route and route["input_preparation"] != "spectra_with_features":
            raise ValueError(f"{label} unknown input preparation")
        if "runtime_requirements" in route:
            requirements = route["runtime_requirements"]
            if not isinstance(requirements, list) or not requirements:
                raise ValueError(f"{label} requires a list of runtime requirements")
            for item in requirements:
                _require_string(item, label)
        if "candidate_source" in route:
            _require_string(route["candidate_source"], f"{label}.candidate_source")
        if "result_files" in route:
            files = route["result_files"]
            if not isinstance(files, dict) or set(files) != {"table", "summary"}:
                raise ValueError(f"{label} requires table and summary filenames")
            for key, filename in files.items():
                _require_string(filename, key)
                if Path(filename).name != filename:
                    raise ValueError(f"{label} result filename must be local")
        when = route["when"]
        if (not isinstance(when, dict) or not set(when).issubset(selectors)
                or any(not isinstance(value, (str, bool, int, float)) for value in when.values())):
            raise ValueError(f"{label}.when must use declared selectors and scalar values")
        key = tuple(sorted(when.items()))
        if key in seen:
            raise ValueError(f"{label} duplicates a dispatch route")
        seen.add(key)
        _require_string(route["backend_tool"], f"{label}.backend_tool")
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
    Backend identity is separate from the public MCP name.
    """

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
    assert_runtime_unchanged(observe_disk=False)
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
        signature, parameters = _producer_parameters(implementation)
        # A method may retain internal arguments excluded from the public interface.
        module = importlib.import_module(implementation["module"])
        internal = getattr(module, "INTERNAL_PARAMETERS", ())
        parameters = {k: v for k, v in parameters.items() if k not in internal}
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
                       "accepts_extra_parameters": not hasattr(module, "FORWARDED_PARAMETERS") and any(
                           p.kind is inspect.Parameter.VAR_KEYWORD for p in signature.parameters.values())})
        if hasattr(module, "parameter_conditions"):
            result[-1]["conditions"] = module.parameter_conditions()
        if route.get("runtime_requirements"):
            result[-1]["runtime_requirements"] = list(route["runtime_requirements"])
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
    if not isinstance(catalog, dict) or set(catalog) != {"schema_version", "modules", "tools"}:
        raise ValueError("catalog must contain schema_version, modules and tools")
    if catalog["schema_version"] != 2 or not isinstance(catalog["tools"], list):
        raise ValueError("invalid catalog version or tool list")
    if not isinstance(catalog["modules"], dict) or not catalog["modules"]:
        raise ValueError("missing module definitions")

    required_entry_fields = {
        "keyword", "module", "module_methods", "implementation_status",
        "stage",
        "aliases",
        "support_status",
        "mcp_tools",
        "primary_input",
        "primary_output",
    }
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
        definition = catalog["modules"].get(entry["module"])
        if not isinstance(definition, dict) or not isinstance(definition.get("categories"), dict):
            raise ValueError(f"{context} unknown module {entry['module']}")
        for key in ("name_cn", "name_en"):
            _require_string(definition.get(key), key)
        _require_string(definition["categories"].get(entry["stage"]), "MCP category")
        aliases = entry["aliases"]
        if not isinstance(aliases, list) or any(not isinstance(alias, str) or not alias for alias in aliases):
            raise ValueError(f"{context}.aliases must be a list of non-empty strings")
        if len(aliases) != len(set(aliases)):
            raise ValueError(f"{context}.aliases contains duplicates")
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
        if len(tools) != 1 or set(tools) != set(entry["module_methods"]):
            raise ValueError(f"{context} requires exactly one corresponding public method")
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


def _usable_catalog(catalog):
    """Exclude only identifiable invalid declarations, never pick a duplicate winner."""
    import warnings
    from collections import defaultdict

    if not isinstance(catalog, dict) or not isinstance(catalog.get("tools"), list):
        raise ValueError("工具目录缺少工具列表")
    _validate_catalog({**catalog, "tools": []})
    owners = defaultdict(set)
    usable = {}
    for index, entry in enumerate(catalog["tools"]):
        if isinstance(entry, dict):
            for field in ("keyword", "aliases", "mcp_tools"):
                value = entry.get(field)
                for name in value if isinstance(value, list) else [value]:
                    if isinstance(name, str) and name.strip():
                        owners[name.strip().casefold()].add(index)
        try:
            if not isinstance(entry, dict):
                raise ValueError("tool must be an object")
            entry = dict(entry)
            extras = entry.pop("additional_outputs", [])
            _validate_catalog({**catalog, "tools": [entry]})
            if not isinstance(extras, list):
                warnings.warn(f"{entry['keyword']} 附加输出列表无效，停用附加输出", RuntimeWarning)
                extras = []
            for output in extras:
                try:
                    _validate_endpoint(output, "additional_outputs")
                    if output["parameter"] in entry.get("resource_parameters", []):
                        raise ValueError("output overlaps a resource")
                except (ValueError, TypeError) as exc:
                    warnings.warn(f"{entry['keyword']} 停用无效附加输出 {exc}", RuntimeWarning)
                else:
                    entry.setdefault("additional_outputs", []).append(output)
            usable[index] = entry
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            warnings.warn(f"停用工具 tools[{index}] {exc}", RuntimeWarning)
    for name, indices in owners.items():
        if len(indices) > 1:
            warnings.warn(f"名称 {name} 指向多个工具，停用 {sorted(indices)}", RuntimeWarning)
            for index in indices:
                usable.pop(index, None)
    if not usable:
        raise ValueError("工具目录中没有可可靠识别的工具")
    return {**catalog, "tools": list(usable.values())}


def read_disk_catalog(path: str | Path) -> dict[str, Any]:
    """Web discovery observes the current files independently of an active run."""
    return _usable_catalog(json.loads(Path(path).read_text(encoding="utf-8")))


def _protected_catalog(path):
    assert_runtime_unchanged(observe_disk=False)
    catalog = _usable_catalog(json.loads(read_runtime_source(Path(path)).decode("utf-8")))
    assert_runtime_unchanged(observe_disk=False)
    return catalog


def load_tool_catalog(path: str | Path = CATALOG_PATH) -> dict[str, Any]:
    if Path(path).resolve() != CATALOG_PATH.resolve():
        return _protected_catalog(path)
    assert_runtime_unchanged(observe_disk=False)
    return deepcopy(_CATALOG_SNAPSHOT)


_CATALOG_SNAPSHOT = _protected_catalog(CATALOG_PATH)
TOOL_CATALOG = deepcopy(_CATALOG_SNAPSHOT)
MODULE_DEFINITIONS = TOOL_CATALOG["modules"]
CATALOG_ENTRIES = TOOL_CATALOG["tools"]


def tool_category(entry, modules=MODULE_DEFINITIONS):
    return modules[entry["module"]]["categories"][entry["stage"]]


def candidate_source(record: dict[str, Any]) -> str | None:
    """Identify candidate providers by the actual registered output type."""
    labels = {route["candidate_source"] for entry in CATALOG_ENTRIES
              if record.get("tool_name") in entry["mcp_tools"]
              for route in entry.get("dispatch", {}).get("routes", [])
              if route.get("candidate_source")
              and route["primary_output"]["artifact_type"] in record.get("artifact_types", [])}
    return next(iter(labels)) if len(labels) == 1 else None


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

    包含 00 数据转换。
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
    """返回已登记方法的实际实现状态。"""
    for entry in CATALOG_ENTRIES:
        if tool_name in entry["mcp_tools"]:
            return entry["implementation_status"]
    raise KeyError(tool_name)
