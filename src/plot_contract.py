"""Verify score cohorts and permutation tables. Legacy figure planning remains isolated."""

from __future__ import annotations

import copy
import csv
import re
from pathlib import Path
from typing import Any

from src.tool_catalog import get_catalog_entry

_CURRENT_SUPERVISED_MODELS = {
    "statistics_supervised_pls_da": "plsda",
    "statistics_supervised_opls_da": "oplsda",
}


def supervised_permutation_schema(columns) -> str | None:
    """Identify actual table semantics; the shared SIMCA filename is not a method."""
    columns = set(columns)
    methods = set()
    if {"sim", "R2Y(cum)", "Q2(cum)"} <= columns:
        methods.add("oplsda")
    if {"permutation", "R2Y_last_component", "Q2_last_component"} <= columns:
        methods.add("plsda")
    return next(iter(methods)) if len(methods) == 1 else None


def supervised_permutation_file_schema(path) -> str | None:
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as handle:
            return supervised_permutation_schema(next(csv.reader(handle), []))
    except (OSError, UnicodeError, csv.Error):
        return None


def score_plot_specs():
    """Use C's registered files and method names as the planning vocabulary."""
    from agent_c.plotting.plot_edit_registry import PLOT_SPECS

    return tuple(spec for spec in PLOT_SPECS if spec.plot_type in {
        "pca", "plsda", "oplsda", "plsda_permutation", "oplsda_permutation"})


def supervised_method_names(text: str) -> set[str]:
    """Extract explicit method identities without PLS matching inside OPLS."""
    methods = set()
    if re.search(r"(?<![A-Za-z])OPLS[\s_-]*DA(?![A-Za-z])|正交偏最小二乘", text, re.I):
        methods.add("oplsda")
    if re.search(r"(?<![A-Za-z])PLS[\s_-]*DA(?![A-Za-z])|(?<!正交)偏最小二乘判别", text, re.I):
        methods.add("plsda")
    return methods


def _supervised_sources(document: dict[str, Any]) -> dict[int, set[str]]:
    from src.tool_capabilities import resolve_statistical_model

    sources = {}
    for step in document.get("steps") or []:
        methods = set()
        selected = step.get("selected_output_tool")
        selected_entry = None
        if selected:
            try:
                selected_entry = get_catalog_entry(str(step.get("stage") or ""), selected)
            except KeyError:
                pass
        for tool in step.get("tools") or []:
            try:
                entry = get_catalog_entry(str(step.get("stage") or ""), tool)
            except KeyError:
                continue
            if selected and (selected_entry is None or entry["keyword"] != selected_entry["keyword"]):
                continue
            names = entry.get("mcp_tools") or []
            params = next((value for key, value in (step.get("tool_parameters") or {}).items()
                           if key in {tool, entry.get("keyword"), *names}), {})
            current_methods = {_CURRENT_SUPERVISED_MODELS[name] for name in names
                               if name in _CURRENT_SUPERVISED_MODELS}
            if current_methods:
                methods.update(current_methods)
            elif "statistical_analysis_simca" in names:
                method = resolve_statistical_model(params)
                if method in {"oplsda", "plsda"}:
                    methods.add(method)
            elif "statistical_analysis_mixomics" in names:
                methods.add("plsda")
        if methods:
            sources[int(step.get("step_number") or 0)] = methods
    return sources


def supervised_view_intent(item: dict[str, Any]) -> str | None:
    """Identify a requested view, without treating generic wording as a model."""
    declared = (item.get("plot_config_hint") or {}).get("supervised_view_intent")
    if declared in {"permutation", "score"}:
        return declared
    text = " ".join(str(item.get(key) or "") for key in
                    ("name", "title", "chart_type", "plot_type", "statistical_method"))
    if re.search(r"permut|置换", text, re.I):
        return "permutation"
    if supervised_method_names(text) or re.search(r"supervised|监督", text, re.I):
        return "score"
    return None


def bound_supervised_producer(item: dict[str, Any], producer_facts: list[dict]) -> dict:
    """Bind a view to one physical current producer, intersecting explicit identities."""
    hint = item.get("plot_config_hint") or {}
    artifact = str(item.get("source_artifact") or hint.get("source_artifact") or "")
    step = int(item.get("source_step") or 0)
    matches = []
    for fact in producer_facts:
        bindings = fact.get("bindings") or []
        if fact.get("manifest_authoritative"):
            if not any((not artifact or binding.get("source_artifact") == artifact)
                       and (not step or binding.get("source_step") == step) for binding in bindings):
                continue
        elif artifact:
            continue  # An unrecorded artifact name is never a legacy alias.
        matches.append(fact)
    physical = {fact["producer_dir"]: fact for fact in matches}
    if len(physical) != 1:
        return {"status": "ambiguous" if physical else "unavailable", "methods": [],
                "reason": "supervised view needs one current producer matching source_step/source_artifact",
                "producer_dirs": sorted(physical)}
    return next(iter(physical.values()))


def _visualization_identity(item: dict[str, Any], sources: dict[int, set[str]], producer_facts=None):
    names = set().union(*(supervised_method_names(str(item.get(key) or ""))
                          for key in ("name", "title", "chart_type", "plot_type", "statistical_method")))
    if any(re.search(r"(?<![A-Za-z])PCA(?![A-Za-z])|主成分", str(item.get(key) or ""), re.I)
           for key in ("name", "title", "chart_type", "plot_type", "statistical_method")):
        names.add("pca")
    filename = str(item.get("source_file") or (item.get("plot_config_hint") or {}).get("source_file") or "").replace("\\", "/").split("/")[-1]
    for spec in score_plot_specs():
        if filename in spec.data_files:
            names.add(spec.plot_type.removesuffix("_permutation"))
    source = int(item.get("source_step") or 0)
    actual = sources.get(source, set()) if source else (
        next(iter(sources.values())) if len(sources) == 1 else set())
    if producer_facts is not None:
        fact = bound_supervised_producer(item, producer_facts)
        actual = set(fact.get("methods") or []) if fact.get("status") == "observed" else set()
    return names, actual


def visualization_method_identity_errors(document: dict[str, Any], *, producer_facts=None) -> list[dict[str, Any]]:
    """Contradictory explicit requests require A revision, never method relabeling."""
    errors = []
    sources = _supervised_sources(document)
    for group in ("visualizations", "figure_requirements", "plot_specs", "required_visualization"):
        for index, item in enumerate(document.get(group) or []):
            if item.get("applicability", "applicable") != "applicable":
                continue
            named, actual = _visualization_identity(item, sources, producer_facts)
            supervised = named - {"pca"}
            conflict = len(named) > 1 or (bool(supervised) and bool(actual) and not supervised <= actual)
            if producer_facts is not None and (supervised or supervised_view_intent(item)) and "pca" not in named:
                declared = sources.get(int(item.get("source_step") or 0), set())
                conflict = conflict or (bool(declared) and bool(actual) and not actual <= declared)
            if not conflict:
                continue
            errors.append({"step": item.get("source_step") or 0, "status": "error",
                "tool": "scientific_figure_dependencies", "type": "visualization_method_identity",
                "path": f"{group}[{index}]",
                "note": f"图型方法身份矛盾: {group}[{index}] 的名称/图型/来源文件声明"
                        f" {sorted(named)}，source_step 实际监督模型为 {sorted(actual) or '未确定'}。"
                        "PLS-DA 与 OPLS-DA 不能互换；请让名称、chart_type和真实模型来源一致。"
                        "若明确需要两种模型，请分别规划真实模型来源与图件；不得静默改名或删需求。"})
    return errors


def _is_pca_view(item: dict[str, Any]) -> bool:
    kind = str(item.get("chart_type") or item.get("plot_type") or "").strip().lower()
    generic = {"", "scatter", "score", "scores", "score_plot", "得分图"}
    if kind not in generic and not re.search(r"(?<![a-z])pca(?![a-z])|主成分", kind):
        return False
    return "pca" in _visualization_identity(item, {})[0]


def pca_requested_scope(item: dict[str, Any]) -> dict[str, Any]:
    """Extract a bounded display cohort request, never choose model parameters."""
    hint = item.get("plot_config_hint") or item.get("plot_config") or {}
    structured = hint.get("pca_sample_scope", item.get("pca_sample_scope"))
    text = "\n".join(str(item.get(key) or "") for key in
                    ("name", "title", "description", "theme", "purpose", "request"))
    token = r"(?:QC(?![a-z])|质控样本|质控(?=$|[\s，。；、]))"
    only_pattern = (rf"(?:(?:仅|只)\s*(?:显示|使用|保留|含|包含|包括)?|only\s+(?:includ(?:e|ing)\s+)?)"
                    rf"\s*{token}(?!\s*(?:和|及|与|、|\+|and\b))|QC[ -]only\b")
    optional_pattern = (rf"(?:无需|无须|不要求|不必|不需要)\s*(?:含|包含|包括)\s*{token}"
                        rf"|(?:not required to|no need to)\s+include\s+{token}")
    text = re.sub(optional_pattern, "", text, flags=re.I)
    exclude_pattern = rf"(?:(?:不|未)(?:含|包括|包含)|排除|without\s+|not\s+includ(?:e|ing)\s+|exclud(?:e|ing)\s+)\s*{token}"
    def positive_match(pattern, content):
        # Negation belongs to the local claim, not an earlier clause or a
        # statement about excluding biological/blank samples. Descriptive
        # phrases such as 不同等级/非挥发性 are not cohort negations.
        negation = (r"(?:\b(?:not|never|no|avoid|without)\b|不(?!同|足)|"
                    r"未(?!注释|知|检出|测)|并非|不是|无需|无须|避免|防止|禁止|拒绝)"
                    r"(?:(?!生物|样本|空白|分组|标签|监督|模型|QC|"
                    r"\b(?:samples?|blank|biological)\b)[^。；;，,\n]){0,16}$")
        for match in re.finditer(pattern, content, re.I):
            prefix = re.split(r"[。；;，,\n]", content[:match.start()])[-1]
            if not re.search(negation, prefix, re.I) and not re.search(r"非\s*$", prefix):
                return True
        return False

    only = positive_match(only_pattern, text)
    excluded = positive_match(exclude_pattern, text)
    remaining = re.sub(only_pattern + "|" + exclude_pattern, "", text, flags=re.I)
    included = positive_match(rf"(?:含|包含|包括|including\s+|include\s+|with\s+)\s*{token}", remaining)
    choices = ({"qc_only"} if only else set()) | ({"sample"} if excluded else set())
    if included:
        choices.add("sample_qc")
    inferred = next(iter(choices)) if len(choices) == 1 else None
    if structured is not None:
        scope = str(structured).strip()
        if scope not in {"sample", "sample_qc", "qc_only"}:
            raise ValueError(f"PCA pca_sample_scope={structured!r} is unsupported; use sample/sample_qc/qc_only")
        if inferred is not None and inferred != scope:
            raise ValueError(f"PCA structured pca_sample_scope={scope} contradicts explicit figure cohort text ({inferred})")
        return {"scope": scope, "source": "structured"}
    return {"scope": inferred, "source": "explicit_text" if inferred else "unspecified_or_ambiguous"}


def pca_sample_scope_errors(document: dict[str, Any]) -> list[dict[str, Any]]:
    """A producer's companion PCA scope is a scientific parameter, not a caption promise."""
    sources = {}
    for step in document.get("steps") or []:
        selected_entry = None
        if step.get("selected_output_tool"):
            try:
                selected_entry = get_catalog_entry(str(step.get("stage") or ""), step["selected_output_tool"])
            except KeyError:
                pass
        for tool in step.get("tools") or []:
            try:
                entry = get_catalog_entry(str(step.get("stage") or ""), tool)
            except KeyError:
                continue
            if step.get("selected_output_tool") and (selected_entry is None or entry["keyword"] != selected_entry["keyword"]):
                continue
            names = entry.get("mcp_tools") or []
            current = any(name in _CURRENT_SUPERVISED_MODELS for name in names)
            if "statistical_analysis_simca" not in names and not current:
                continue
            parameters = next((value for key, value in (step.get("tool_parameters") or {}).items()
                               if key in {tool, entry.get("keyword"), *names}), {})
            if not isinstance(parameters, dict):
                continue
            if current:
                parameters = parameters.get("parameters") or {}
                if not isinstance(parameters, dict):
                    continue
            sources.setdefault(int(step.get("step_number") or 0), set()).add(parameters.get("pca_sample_scope", "sample"))
    errors = []
    for group in ("visualizations", "figure_requirements", "plot_specs", "required_visualization"):
        for index, item in enumerate(document.get(group) or []):
            if not isinstance(item, dict):
                continue
            if item.get("applicability", "applicable") != "applicable" or not _is_pca_view(item):
                continue
            try:
                required = pca_requested_scope(item)["scope"]
                step_number = int(item.get("source_step") or 0)
                actual = sources.get(step_number, set()) if step_number else (
                    next(iter(sources.values())) if len(sources) == 1 else set())
                if required is None or not actual or actual == {required}:
                    continue
                note = (f"PCA figure requires sample scope={required}, but source_step actual producer scope={sorted(actual)}. "
                        "sample is biological only; sample_qc includes biological AND QC, never QC-only. "
                        "A must explicitly revise the scientific source/parameters and review; do not silently rename the request or drop QC.")
            except ValueError as exc:
                note = str(exc)
            errors.append({"step": item.get("source_step") or 0, "status": "error",
                "tool": "scientific_figure_dependencies", "type": "pca_sample_scope",
                "path": f"{group}[{index}]", "note": note})
    return errors


def require_pca_score_scope(scope: str | None, roles: list[str | None], *, source: str) -> None:
    """Check actual plotted rows; unknown roles cannot substantiate cohort claims."""
    if scope is None:
        return
    counts = {role: roles.count(role) for role in set(roles)}
    known = all(role in {"sample", "qc", "blank"} for role in roles)
    valid = (known and bool(roles) and (
        (scope == "sample" and set(roles) == {"sample"}) or
        (scope == "qc_only" and set(roles) == {"qc"}) or
        (scope == "sample_qc" and set(roles) == {"sample", "qc"})))
    if not valid:
        raise ValueError(f"PCA requested scope={scope} is not supported by actual score-row roles={counts}, "
                         f"source={source}. Missing roles remain unknown; no samples are synthesized or silently filtered.")


def check_pca_view(item, roles, *, source, single):
    """Validate just this panel against its measured rows and axes."""
    request = item.get("request")
    if request:
        # A generated title cannot cancel an explicit user requirement.
        require_pca_score_scope(pca_requested_scope({"request": request})["scope"], roles, source=source)
        item = {k: v for k, v in item.items() if k != "request"}
    require_pca_score_scope(pca_requested_scope(item)["scope"], roles, source=source)
    if single:
        text = "\n".join((str(request or ""), str(item.get("title") or ""), str(item.get("purpose") or "")))
        axis = r"二维|(?<![a-z0-9])(?:2[- ]?d|two[- ]dimensional|pc\s*2)(?![a-z0-9])"
        text = re.sub(rf"(?:不用|不必|不需要|无需|不要|无须|without|no)\s*(?:{axis})", "", text, flags=re.I)
        if re.search(axis, text, re.I):
            raise ValueError("本次 PCA 只有 PC1，无法提供所要求的二维得分图或 PC2")


def normalize_visualization_method_identities(document: dict[str, Any], *, strict: bool = True,
                                             producer_facts=None) -> dict[str, Any]:
    """Resolve generic supervised views only when their actual method is unique."""
    compiled = copy.deepcopy(document)
    errors = visualization_method_identity_errors(compiled, producer_facts=producer_facts) + pca_sample_scope_errors(compiled)
    if errors and strict:
        raise ValueError("; ".join(error["note"] for error in errors))
    conflicts = {error["path"] for error in errors}
    sources = _supervised_sources(compiled)
    generic = {"", "scatter", "score", "scores", "score_plot", "得分图", "监督模型得分图",
               "permutation", "permutation plot", "permutation test", "permutation test plot",
               "permutation test chart", "置换图", "置换检验", "置换检验图", "置换检验散点图"}
    for group in ("visualizations", "figure_requirements", "required_visualization"):
        for index, item in enumerate(compiled.get(group) or []):
            if f"{group}[{index}]" in conflicts or item.get("applicability", "applicable") != "applicable":
                continue
            if _is_pca_view(item):
                requested_scope = pca_requested_scope(item)["scope"]
                if requested_scope is not None:
                    # Preserve the explicit request through the C structural adapter.
                    item.setdefault("plot_config_hint", {})["pca_sample_scope"] = requested_scope
            chart_key = "chart_type" if "chart_type" in item else "plot_type"
            if str(item.get(chart_key) or "").strip().lower() not in generic:
                continue
            named, actual = _visualization_identity(item, sources, producer_facts)
            text = " ".join(str(item.get(key) or "") for key in ("name", "title", chart_key))
            # PCA and arbitrary scatters remain independent of the supervised
            # model; a generic permutation is a view intent, not implicit PLS.
            intent = supervised_view_intent(item)
            if not named and not intent:
                continue
            if intent and "pca" not in named:
                item.setdefault("plot_config_hint", {})["supervised_view_intent"] = intent
            if producer_facts is not None and "pca" not in named:
                fact = bound_supervised_producer(item, producer_facts)
                item.setdefault("plot_config_hint", {}).update(
                    method_identity_status=fact["status"],
                    method_identity_reason=fact.get("reason", ""))
                if fact.get("producer_dir"):
                    item["plot_config_hint"]["method_identity_producer"] = fact["producer_dir"]
                if fact["status"] != "observed" and not named:
                    continue
            methods = named or actual
            if len(methods) == 1:
                kind = next(iter(methods))
                if kind in {"oplsda", "plsda"} and intent == "permutation" and not re.search(r"score|得分", text, re.I):
                    kind += "_permutation"
                item[chart_key] = kind
    return compiled
