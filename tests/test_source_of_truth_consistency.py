"""Skill executable guidance and the current26 public MCP contract must agree.

Historical Python references are locally marked, and parameter evidence stored in
text fences cannot enter parse_skill_requirements. No legacy tool allowlist is
used to excuse executable calls. Scientific method equivalence is not inferred.
"""

import ast
from functools import lru_cache
import importlib
import inspect
import json
import re
from pathlib import Path

import pytest
import yaml

from plan.validate_tools import validate_catalog_runtime
from src.tool_registry import get_tool_registry

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "src" / "tool_catalog.json"
SKILLS_DIR = ROOT / "skills"
_BACKTICKED_SNAKE_CASE = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)+)`")
_FENCED_DECLARATION = re.compile(r"```(?:yaml|yml|json)\s*\n(.*?)```", re.S)
_FRONT_MATTER = re.compile(r"\A---\s*\n.*?\n---\s*\n", re.S)
_BACKUP_LABEL = "Python 备份（未注册 MCP）："
_TOOL_CONTEXT = re.compile(r"(?:MCP\s*(?:工具|入口)|调用|工具|入口|tool)\s*[:：=]?\s*$", re.I)


def _catalog() -> dict:
    return json.loads(CATALOG_PATH.read_text(encoding="utf-8"))


def _catalogued_tool_names(catalog: dict | None = None) -> set[str]:
    return {name for entry in (catalog or _catalog())["tools"]
            for name in entry.get("mcp_tools", [])}


def _known_tool_names() -> set[str]:
    return set(get_tool_registry()) | _catalogued_tool_names()


@lru_cache(maxsize=1)
def _python_interface_symbols() -> tuple[set[str], set[str], set[str]]:
    """Read definitions without importing/executing legacy producers.

    Symbols are evidence for Python references and parameter names, never a
    public-tool allowlist. Explicit call contexts still require registration.
    """
    symbols, parameters, published = set(), set(), set()
    for path in sorted((ROOT / "src/mcp_server/registrations").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        published.update(re.findall(r"\bname\s*=\s*[\"']([a-z][a-z0-9_]+)[\"']", text))
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                symbols.add(node.name)
                parameters.update(arg.arg for arg in [*node.args.posonlyargs,
                                  *node.args.args, *node.args.kwonlyargs])
            elif isinstance(node, ast.ImportFrom):
                symbols.update(alias.asname or alias.name for alias in node.names)
    return symbols, parameters, published


def _registered_param_names() -> set[str]:
    parameters = set(_python_interface_symbols()[1])
    for info in get_tool_registry().values():
        parameters.update(info.get("params") or {})
    return parameters


def _declared_calls(text: str) -> list[tuple[str, dict]]:
    """Only the existing machine parser's YAML/JSON fence formats are executable."""
    calls = []
    for block in _FENCED_DECLARATION.findall(text):
        parsed = yaml.safe_load(block)
        if isinstance(parsed, dict):
            calls.extend((name, params) for name, params in parsed.items()
                         if isinstance(name, str) and isinstance(params, dict))
    return calls


def _tool_name_tokens(text: str) -> set[str]:
    # The document's own metadata is not an execution instruction.
    text = _FRONT_MATTER.sub("", text, count=1)
    symbols, _, published = _python_interface_symbols()
    prefixes = {name.split("_")[0] for name in _known_tool_names() | published}
    parameters = _registered_param_names()
    found = {name for name, _ in _declared_calls(text)}
    for line in text.splitlines():
        for match in _BACKTICKED_SNAKE_CASE.finditer(line):
            token = match.group(1)
            preceding = line[:match.start()]
            if preceding.endswith(_BACKUP_LABEL):
                continue  # Local annotation only; another call to this name is still checked.
            explicit_call = bool(_TOOL_CONTEXT.search(preceding))
            if explicit_call or (token.split("_")[0] in prefixes
                                 and token not in parameters and token not in symbols):
                found.add(token)
    return found


def _skill_tool_name_tokens() -> dict[str, set[str]]:
    found = {}
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        for name in _tool_name_tokens(path.read_text(encoding="utf-8")):
            found.setdefault(name, set()).add(path.relative_to(ROOT).as_posix())
    return found


def test_skill_scanner_is_not_vacuous():
    tokens = _skill_tool_name_tokens()
    assert {"ms_preprocessing_mzmine", "ms_preprocessing_xcms", "identification_gnps"} <= set(tokens)
    assert any(_declared_calls(path.read_text(encoding="utf-8"))
               for path in SKILLS_DIR.rglob("SKILL.md"))


def test_skill_tool_names_resolve_to_registry_or_catalog():
    unknown = {name: sorted(paths) for name, paths in _skill_tool_name_tokens().items()
               if name not in _known_tool_names()}
    assert not unknown, f"skill 中出现未注册的执行工具引用: {unknown}"


@pytest.mark.parametrize("text, expected", [
    ("调用 `imaginary_quantifier_v2`", {"imaginary_quantifier_v2"}),
    ("MCP 工具：`data_preprocessing_mzmine`", {"data_preprocessing_mzmine"}),
    ("```yaml\nimaginary_quantifier_v2: {}\n```", {"imaginary_quantifier_v2"}),
    ("```yaml\nidentification_gnps:\n  operation: fbmn\n  parameters:\n    qc_rsd_max: 0.3\n    ratio_tolerance: 0.2\n```", {"identification_gnps"}),
    ("参数 `ms_level` / `qc_rsd_max` / `ratio_tolerance`", set()),
    ("Python 备份（未注册 MCP）：`library_match_cosine`", set()),
    ("Python 备份（未注册 MCP）：`library_match_cosine`；调用 `library_match_cosine`", {"library_match_cosine"}),
    ("```text\nlibrary_match_cosine:\n  min_score: 0.7\n```", set()),
])
def test_scanner_distinguishes_calls_parameters_and_local_backup_references(text, expected):
    assert _tool_name_tokens(text) == expected


def test_backups_are_not_injected_by_the_existing_skill_parser():
    from plan.planner_extension import parse_skill_requirements
    known = _known_tool_names()
    seen = []
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        requirements = parse_skill_requirements(path.read_text(encoding="utf-8"))
        seen.extend(requirements)
        assert {record["tool"] for record in requirements} <= known, path
    assert seen, "参数解析检查必须经过真实的机器声明"


def _values(declarations: dict) -> dict:
    return {name: value["value"] if isinstance(value, dict) and "value" in value else value
            for name, value in declarations.items()}


def test_current_skill_declarations_follow_real_frontdoor_and_producer_signatures():
    from src.tool_catalog import resolve_dispatch_route
    registry = get_tool_registry()
    entries = {name: entry for entry in _catalog()["tools"] for name in entry["mcp_tools"]}
    checked = set()
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        for tool, declaration in _declared_calls(path.read_text(encoding="utf-8")):
            assert tool in registry, (path, tool)
            values = _values(declaration)
            assert not set(values) - set(registry[tool]["params"]), (path, tool, values)
            if "dispatch" not in entries[tool]:
                continue
            route = resolve_dispatch_route(entries[tool], values)
            producer = getattr(importlib.import_module(route["implementation"]["module"]),
                               route["implementation"]["callable"])
            nested = values.get("parameters", {})
            assert isinstance(nested, dict), (path, tool)
            # A producer receives runtime values; scientific envelopes stay in
            # the read-only evidence, with only the outer transfer gate retained.
            assert not any(isinstance(value, dict) and
                           {"evidence_kind", "requirement", "method_relation", "source"} & set(value)
                           for value in nested.values()), (path, tool, nested)
            assert not set(nested) - set(inspect.signature(producer).parameters), (path, tool, nested)
            assert not set(nested) & set(route["required_parameters"]), (path, tool)
            checked.add((tool, tuple(sorted(route["when"].items()))))
    assert ("ms_preprocessing_mzmine", ()) in checked
    assert ("identification_gnps", (("operation", "fbmn"),)) in checked
    assert ("pathway_enrichment_ora", (("backend", "clusterprofiler"), ("database", "biocyc"))) in checked


def test_duyun_skill_uses_current_nested_mzmine_and_explicit_fbmn():
    from plan.planner_extension import parse_skill_requirements
    skill = SKILLS_DIR / "lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md"
    text = skill.read_text(encoding="utf-8")
    assert "mzmine_complete_workflow" not in text
    calls = {tool: _values(params) for tool, params in _declared_calls(text)}
    assert set(calls) == {"ms_preprocessing_mzmine", "identification_gnps"}
    assert calls["ms_preprocessing_mzmine"]["parameters"]["workflow"] == "official"
    assert calls["ms_preprocessing_mzmine"]["parameters"]["export_ms2"] is True
    assert calls["ms_preprocessing_mzmine"]["parameters"]["gap_filling"] is False
    assert calls["identification_gnps"]["operation"] == "fbmn"
    assert "method" not in calls["identification_gnps"]
    requirements = parse_skill_requirements(text)
    assert any(record["tool"] == "ms_preprocessing_mzmine"
               and record["parameter"] == "parameters"
               and record["requested_value"]["workflow"] == "official"
               for record in requirements)
    fbmn = [record for record in requirements if record["tool"] == "identification_gnps"]
    assert {record["parameter"] for record in fbmn} == {"operation", "parameters"}
    assert all(record["method_relation"] == "alternative_method"
               and record["status"] == "reference_only" for record in fbmn)
    from plan.planner_extension import parse_skill_param_blocks
    assert "identification_gnps" not in parse_skill_param_blocks(text)


@pytest.mark.parametrize("relative, tool, unknown", [
    ("lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md", "ms_preprocessing_mzmine", {"min_search_range_rt"}),
    ("lcms-untargeted/gnps-fbmn-2020/SKILL.md", "identification_gnps", {"min_cosine"}),
    ("software-params/fbmn/nothias-2020-fbmn/SKILL.md", "identification_gnps", {"min_cosine"}),
    ("lcms-untargeted/xcms-autotuner-2020/SKILL.md", "ms_preprocessing_xcms", {"ppm", "peakwidth"}),
    ("software-params/xcms/mclean-2020-autotuner/SKILL.md", "ms_preprocessing_xcms", {"ppm", "peakwidth"}),
])
def test_unknown_paper_parameters_remain_evidence_and_are_not_injected(relative, tool, unknown):
    from plan.planner_extension import parse_skill_requirements
    text = (SKILLS_DIR / relative).read_text(encoding="utf-8")
    calls = {name: _values(params) for name, params in _declared_calls(text)}
    assert not unknown & set(calls[tool]["parameters"])
    evidence = {}
    for block in re.findall(r"```text\s*\n(.*?)```", text, re.S):
        parsed = yaml.safe_load(block)
        if isinstance(parsed, dict):
            evidence.update(parsed.get("producer_parameter_evidence") or {})
    assert unknown <= set(evidence)
    assert all("value" not in evidence[name] and evidence[name]["evidence_kind"] == "not_reported"
               for name in unknown)
    records = [record for record in parse_skill_requirements(text)
               if record["tool"] == tool and record["parameter"] == "parameters"]
    assert records
    assert all(not unknown & set(record["requested_value"]) for record in records)


# ------------------------------------------------- (b) catalog → registry


def test_catalog_supported_tools_exist_in_registry():
    """supported 条目的 mcp_tools 必须已注册（直接复用运行时校验，避免重复实现）。"""
    registry = validate_catalog_runtime()  # 不一致时抛 CatalogRuntimeError
    supported = [
        entry for entry in _catalog().get("tools", [])
        if entry.get("support_status") == "supported"
    ]

    assert supported, "catalog 里没有 supported 条目，测试会空转"
    missing = [
        f"{entry['stage']}/{entry['keyword']} -> {tool}"
        for entry in supported
        for tool in (entry.get("mcp_tools") or [])
        if tool not in registry
    ]
    assert not missing, f"catalog 指向了未注册的 MCP 工具: {missing}"


# ------------------------------------------------- (c) registry → catalog


def test_registry_and_catalog_are_exactly_closed():
    """现行28入口双向闭合，退休入口不能通过旧漂移白名单复活。"""
    registered = set(get_tool_registry())
    catalogued = _catalogued_tool_names()
    assert len(registered) == 28
    assert registered == catalogued
    from src.mcp_server.server import REGISTERED_TOOL_GROUPS
    assert {key: len(value) for key, value in REGISTERED_TOOL_GROUPS.items()} == {
        "data_conversion": 2, "ms_preprocessing": 3, "pre_statistics": 2, "statistics": 12,
        "identification": 4, "pathway_enrichment": 5,
    }


@pytest.mark.parametrize("retired", [
    "data_preprocessing_mzmine", "molecular_networking_fbmn",
    "statistical_analysis_simca", "library_match_cosine",
    "pathway_analysis_hmdb", "pathway_enrichment_chemrich",
    "statistics_validation_subject_permutation",
])
def test_retired_public_calls_are_rejected(retired):
    import asyncio
    from mcp.server.fastmcp.exceptions import ToolError
    from src.mcp_server.server import mcp
    assert retired not in get_tool_registry()
    assert retired not in _catalogued_tool_names()
    with pytest.raises(ToolError, match="Unknown tool"):
        asyncio.run(mcp.call_tool(retired, {}))


# ------------------------------------------------- (d) 记录性差异（不改代码）


def _template_mandatory_by_catalog_stage() -> dict[str, bool]:
    from src.pipeline_template import PIPELINE_TEMPLATE

    catalog = _catalog()
    category_to_stage = {
        spec["mcp_category"]: name for name, spec in catalog["stages"].items()
    }
    out: dict[str, bool] = {}
    for stage in PIPELINE_TEMPLATE["stages"]:
        key = category_to_stage.get(stage.get("output_category"))
        if key is not None:
            out.setdefault(key, bool(stage.get("mandatory")))
    return out


@pytest.mark.xfail(
    strict=False,
    reason=(
        "src/pipeline_template.py（12 步模板）全部 mandatory=True，而 "
        "src/tool_catalog.json 只把 data_conversion/feature_detection/peak_alignment/"
        "statistical_analysis 标为 mandatory=true。该文件不在本次修复的改动白名单内，"
        "故用记录性 xfail 固化差异，不在这条 PR 里强改。"
    ),
)
def test_pipeline_template_mandatory_matches_catalog():
    """记录性用例：模板 mandatory 与 catalog mandatory 目前**不一致**。

    差异明细（template 依据 ``output_category`` 映射到 catalog stage）：
    - catalog ``mandatory=true``：data_conversion、feature_detection、peak_alignment、
      statistical_analysis（4 个）；
    - template 中 mandatory=True 而 catalog 为 false 的 stage：redundant_filtering、
      missing_value_imputation、differential_feature_extraction、library_matching、
      network_analysis、enrichment_analysis、pathway_analysis（7 个）；
    - template 没有对应 stage 的 catalog 阶段：batch_correction、isotope_analysis、
      unknown_identification，以及 peak_alignment（template 第 2 步把
      peak_detection 与 peak_alignment 合并成一步）。

    结论：``PIPELINE_TEMPLATE`` 的 mandatory 是“默认全跑”的模板语义，catalog 的
    mandatory 是“流程必需”的语义，两者没有对齐。本用例不修代码，只做记录。
    """
    template_mandatory = _template_mandatory_by_catalog_stage()
    catalog_mandatory = {
        name: bool(spec.get("mandatory"))
        for name, spec in _catalog()["stages"].items()
    }

    mismatched = {
        stage: {"template": template_mandatory[stage], "catalog": catalog_mandatory[stage]}
        for stage in sorted(set(template_mandatory) & set(catalog_mandatory))
        if template_mandatory[stage] != catalog_mandatory[stage]
    }

    assert not mismatched, f"pipeline_template 与 catalog 的 mandatory 不一致: {mismatched}"
