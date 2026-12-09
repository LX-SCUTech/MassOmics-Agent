"""Planner扩展方法：增强Skill匹配（已更新）"""
import os
import re
from pathlib import Path


def build_enriched_query(goal: str, data_desc: str, data_profile: dict | None) -> str:
    """构建增强的检索查询，兼容多种profile格式"""
    query_parts = [goal]

    if data_desc:
        query_parts.append(data_desc)

    if not data_profile:
        return " ".join(query_parts)

    # 1. 平台/阶段是高信号的数据事实，纳入查询（不做品种/项目名硬编码推断）。
    #    不投放文件名与分组名：它们是低信号噪声，会把散文式 token 命中堆高，
    #    让描述啰嗦的 skill 盖过真正点名本次任务的 skill。
    platform = str(data_profile.get('platform') or '').strip()
    stage = str(data_profile.get('stage') or '').strip()
    if platform:
        query_parts.append(platform)
    if stage:
        query_parts.append(stage)

    # 2. QC/Blank 角色影响方法选择（归一化、背景扣除）
    sample_groups = data_profile.get('sample_groups') or []
    groups_str = ' '.join(str(g) for g in sample_groups)
    if 'QC' in groups_str and ('Blank' in groups_str or 'BK' in groups_str):
        query_parts.append("QC样本 Blank对照")

    # 3. 检测DOI（从goal和data_desc）
    combined = goal + ' ' + data_desc
    doi_pattern = r'10\.\d{4,}/[\w\.\-]+'
    if re.search(doi_pattern, combined):
        query_parts.append("DOI 论文复现 paper reproduction")

    # 4. 检测方法组合
    text_lower = combined.lower()
    if 'mzmine' in text_lower:
        query_parts.append("MZmine")
    if 'gnps' in text_lower or 'fbmn' in text_lower:
        query_parts.append("GNPS FBMN 分子网络")
    if '复现' in combined or 'reproduction' in text_lower or 'replicate' in text_lower:
        query_parts.append("方法复现")

    return " ".join(query_parts)


def _default_reference_library() -> str:
    """参考谱库路径：可用环境变量 MOA_REFERENCE_LIBRARY 覆盖，缺省使用项目内谱库。"""
    return os.environ.get("MOA_REFERENCE_LIBRARY") or str(
        Path(__file__).resolve().parents[1] / 'database_file' / 'GNPS'
        / 'GNPS-NIH-NATURALPRODUCTSLIBRARY_ROUND2_POSITIVE.msp'
    )


def _registry_param_names(tool: str) -> set[str]:
    """该 MCP 工具在注册表中接受的参数名；不可用时返回空集，不自动放行。"""
    try:
        from src.tool_registry import get_tool_registry

        params = (get_tool_registry().get(tool) or {}).get("params")
    except Exception:  # noqa: BLE001 - 注册表不可用不应阻断规划
        return set()
    return set(params) if isinstance(params, dict) else set()


def parse_skill_requirements(skill_text: str) -> list[dict]:
    """Keep executable values and capability gaps; never pass unknown keys to tools.

    Plain values are method recommendations. An envelope with ``value`` and
    ``requirement: required`` identifies a cited method condition, not permission
    to override a user's or agent's explicit choice.
    """
    import json
    import yaml

    relations = {"direct_method", "component_method", "related_method", "alternative_method"}
    kinds = {"literature_example", "protocol_start", "tool_default", "inferred", "not_reported"}
    # A paper card may declare its relation once in frontmatter. A per-parameter
    # envelope may narrow it, but cannot turn a related paper into direct support.
    frontmatter = re.match(r"^\ufeff?---\s*\n(.*?)\n---", skill_text or "", re.S)
    relation_matches = re.findall(r"(?mi)^[ \t]*method_relation:[ \t]*([^\n]+)",
                                  frontmatter.group(1) if frontmatter else "")
    relation_values = [value.strip().strip("'\"") for value in relation_matches]
    global_relation = (relation_values[0] if len(set(relation_values)) == 1
                       else "conflicting_declarations") if relation_values else ""
    requirements = {}
    for block in re.findall(r"```(?:yaml|yml|json)\s*\n(.*?)```", skill_text or "", re.S):
        try:
            parsed = yaml.safe_load(block)
        except yaml.YAMLError:
            continue
        if not isinstance(parsed, dict):
            continue
        for tool, params in parsed.items():
            if not isinstance(tool, str) or not isinstance(params, dict):
                continue
            accepted = _registry_param_names(tool)
            for name, declaration in params.items():
                if not isinstance(name, str):
                    continue
                envelope = isinstance(declaration, dict) and (
                    "value" in declaration or "evidence_kind" in declaration or "method_relation" in declaration
                )
                value = declaration.get("value") if envelope else declaration
                try:
                    json.dumps(value, allow_nan=False)
                except (TypeError, ValueError):
                    continue
                evidence_kind = declaration.get("evidence_kind", "") if envelope else ""
                relation = declaration.get("method_relation", global_relation) if envelope else global_relation
                status = "supported" if name in accepted else "unsupported"
                if not isinstance(evidence_kind, str) or not isinstance(relation, str):
                    status = "invalid_declaration"
                elif evidence_kind == "not_reported" or value == "not_reported":
                    status = "not_reported"
                elif (global_relation in {"related_method", "alternative_method"}
                      or relation in {"related_method", "alternative_method"}):
                    status = "reference_only"
                elif ((evidence_kind and evidence_kind not in kinds) or (relation and relation not in relations)
                      or (global_relation and global_relation not in relations)
                      or (envelope and "value" not in declaration)):
                    status = "invalid_declaration"
                record = {
                    "tool": tool, "parameter": name, "requested_value": value,
                    "requirement": declaration.get("requirement", "recommended") if envelope else "recommended",
                    "source_detail": declaration.get("source", "") if envelope else "",
                    "status": status,
                }
                # Optional metadata preserves the exact legacy shape when absent.
                if evidence_kind:
                    record["evidence_kind"] = evidence_kind
                if relation:
                    record["method_relation"] = (
                        global_relation if global_relation in {"related_method", "alternative_method"} else relation
                    )
                if envelope:
                    for key in ("unit", "source_id", "source_locator", "mapping", "validation_status"):
                        if key in declaration:
                            record[key] = declaration[key]
                requirements[(tool, name)] = record
    return list(requirements.values())


def parse_skill_param_blocks(skill_text: str) -> dict:
    """Compatibility view containing only registered tool parameters."""
    collected = {}
    for requirement in parse_skill_requirements(skill_text):
        if requirement["status"] == "supported":
            collected.setdefault(requirement["tool"], {})[requirement["parameter"]] = requirement["requested_value"]
    return collected


def extract_skill_parameters(skill_text: str, skill_id: str = "") -> dict:
    return parse_skill_param_blocks(skill_text or "")


def _selected_tool_name(step: dict, tool: str) -> str | None:
    from .type_repair import find_entry
    for name in step.get("tools", []):
        if name == tool:
            return name
        entry = find_entry(step.get("stage", ""), name)
        if entry and tool in entry.get("mcp_tools", []):
            return name
    return None


def _same_parameter_value(tool: str, parameter: str, left, right) -> bool:
    if left == right:
        return True
    # MCP validates numeric strings as numbers. Do not report a scientific
    # deviation merely because the planner serialized 0.02 as "0.02".
    try:
        from src.tool_registry import get_tool_registry
        schema = get_tool_registry().get(tool, {}).get("params", {}).get(parameter, {})
        branches = schema.get("anyOf") or [schema]
        if any(branch.get("type") == "boolean" for branch in branches):
            values = {"true": True, "false": False}
            normalized_left = values.get(left.casefold(), left) if isinstance(left, str) else left
            normalized_right = values.get(right.casefold(), right) if isinstance(right, str) else right
            return normalized_left == normalized_right
        if any(branch.get("type") == "object" for branch in branches):
            import json
            normalized_left = json.loads(left) if isinstance(left, str) else left
            normalized_right = json.loads(right) if isinstance(right, str) else right
            return normalized_left == normalized_right
        numeric = any(branch.get("type") in {"number", "integer"} for branch in branches)
        if numeric and not isinstance(left, bool) and not isinstance(right, bool):
            return float(left) == float(right)
    except (ImportError, TypeError, ValueError):
        pass
    return False


def inject_skill_parameters(plan_dict: dict, skill_id: str | list[str], skill_text: str = "",
                            *, skill_texts: dict[str, str] | None = None) -> dict:
    """Merge ordered Skills: primary choices win and supporting conflicts stay visible."""
    skills = list(dict.fromkeys(skill_id if isinstance(skill_id, list) else [skill_id]))
    skills = [skill for skill in skills if skill]
    for position, skill in enumerate(skills):
        text = skill_texts[skill] if skill_texts is not None else (skill_text if position == 0 else "")
        if skill_texts is not None and not text:
            raise ValueError(f"Skill {skill!r} has no admitted text")
        _inject_one_skill_parameters(plan_dict, skill, text,
                                     selected_skills=skills)
    if skills:
        trace = plan_dict.setdefault("method_trace", {})
        trace["applied_skill"] = skills[0]
        trace["applied_skills"] = skills
    return plan_dict


def _inject_one_skill_parameters(plan_dict: dict, skill_id: str, skill_text: str = "",
                                 *, selected_skills: list[str] | None = None) -> dict:
    """Fill missing/default values and retain reasoned choices with visible deviations."""
    if not skill_text:
        from .skill_loader import load_skill_text
        skill_text = load_skill_text(skill_id)
    trace = plan_dict.setdefault("method_trace", {})
    trace["applied_skill"] = skill_id
    # Re-evaluate this skill after revisions; stale conflicts are not current facts.
    previous = trace.get("method_requirements", [])
    records = [item for item in previous if item.get("source") != skill_id]
    decisions = {(item.get("tool"), item.get("parameter"), item.get("step_number")): item for item in previous
                 if item.get("source") == skill_id and item.get("decision_reason")}

    requirements = []
    for requirement in parse_skill_requirements(skill_text):
        if (requirement["parameter"] == "parameters"
                and requirement["status"] == "supported"
                and isinstance(requirement["requested_value"], dict)):
            requirements.extend({**requirement, "parameter": f"parameters.{name}",
                                 "requested_value": value}
                                for name, value in requirement["requested_value"].items())
        else:
            requirements.append(requirement)
    for requirement in requirements:
        base = {**requirement, "source": skill_id}
        prior = decisions.get((requirement["tool"], requirement["parameter"], None), {})
        if prior.get("requested_value") == requirement["requested_value"]:
            for key in ("decision", "decision_reason"):
                if key in prior:
                    base[key] = prior[key]

        tool, param, value = (requirement[k] for k in ("tool", "parameter", "requested_value"))
        if requirement["status"] != "supported":
            reasons = {
                "unsupported": "工具未注册此参数；由规划智能体选择实现、明确替代或报告阻塞",
                "not_reported": "论文未报告此参数；不能自动采用论文值或工具默认值，需独立选择依据",
                "reference_only": "相关或替代方法仅供比较；不自动向当前工具写入参数",
                "invalid_declaration": "参数证据或方法关系声明无效；需修复来源合同后再采用",
            }
            records.append({**base, "reason": reasons[requirement["status"]]})
            continue
        steps = [step for step in plan_dict.get("steps", []) if _selected_tool_name(step, tool)]
        if not steps:
            records.append({**base, "status": "not_planned", "reason": "该方法未入计划；保留智能体的工具选择，需说明替代或不适用依据"})
        for step in steps:
            base = {**requirement, "source": skill_id}
            prior = decisions.get((tool, param, step.get("step_number")), {})
            if prior.get("requested_value") == value:
                for key in ("decision", "decision_reason"):
                    if key in prior:
                        base[key] = prior[key]
            selected = _selected_tool_name(step, tool)
            from .type_repair import entry_names, find_entry
            catalog_entry = find_entry(step.get("stage", ""), selected or tool)
            evidence_tools = {tool, selected} | (entry_names(catalog_entry) if catalog_entry else set())
            params = step.setdefault("tool_parameters", {}).setdefault(selected, {})
            evidence = step.setdefault("parameter_evidence", [])
            if param.startswith("parameters."):
                nested = params.setdefault("parameters", {})
                if not isinstance(nested, dict):
                    records.append({**base, "step_number": step.get("step_number"),
                                    "status": "deviation", "actual_value": nested,
                                    "reason": "保留显式配置；parameters必须是对象，需规划智能体修订"})
                    continue
                # Keep evidence attached to each producer argument, so a supporting
                # Skill cannot replace the primary Skill's entire parameter object.
                expanded = []
                for item in evidence:
                    if (item.get("tool") in evidence_tools and item.get("parameter") == "parameters"
                            and isinstance(item.get("value"), dict)):
                        expanded.extend({**item, "parameter": f"parameters.{name}", "value": value}
                                        for name, value in item["value"].items())
                    else:
                        expanded.append(item)
                evidence[:] = expanded
                params = nested
                value_key = param.split(".", 1)[1]
            else:
                value_key = param
            matching = [e for e in evidence if e.get("tool") in evidence_tools and e.get("parameter") == param]
            # Unattributed existing values are also preserved: do not invent consent.
            default_only = bool(matching) and all(e.get("source_kind") == "tool_default" for e in matching)
            refreshed_skill = bool(matching) and all(
                e.get("source_kind") == "skill" and e.get("source") == skill_id
                and _same_parameter_value(tool, param, e.get("value"), params.get(value_key)) for e in matching
            )
            if value_key not in params or default_only or refreshed_skill:
                params[value_key] = value
                evidence[:] = [e for e in evidence if e not in matching]
                evidence.append({"tool": selected, "parameter": param, "value": value,
                                 "source_kind": "skill", "source": skill_id,
                                 "rationale": requirement["source_detail"] or "方法 Skill 的条件/推荐值"})
                status, reason = "planned", "已配置；实际执行仍需工具产物证明"
            elif _same_parameter_value(tool, param, params[value_key], value):
                status, reason = "planned", "已有配置符合方法值；实际执行仍需工具产物证明"
                # A model-authored paraphrase must not strengthen the actual Skill
                # claim (e.g. an export adaptation is not an author-reported method).
                for entry in matching:
                    if (entry.get("source_kind") == "skill"
                            and (entry.get("source") == skill_id
                                 or entry.get("source") not in (selected_skills or []))):
                        entry.update(source=skill_id,
                                     rationale=requirement["source_detail"] or "方法 Skill 的条件/推荐值")
            else:
                status = "deviation"
                reason = "; ".join(str(e.get("rationale") or "") for e in matching).strip("; ")
                reason = reason or "保留已有选择；需要规划智能体说明与方法要求不同的理由"
            # A changed value must not keep a false old-value citation.
            for entry in evidence:
                if (entry.get("tool") in evidence_tools and entry.get("parameter") == param
                        and not _same_parameter_value(tool, param, entry.get("value"), params[value_key])):
                    entry.update(value=params[value_key], source_kind="unknown", source="",
                                 rationale="参数已修订，旧值证据不再支持；待智能体补充当前选择依据")
            if prior.get("actual_value") != params[value_key]:
                base.pop("decision", None)
                base.pop("decision_reason", None)
            records.append({**base, "step_number": step.get("step_number"), "status": status,
                            "actual_value": params[value_key], "reason": reason})
    trace["method_requirements"] = records
    return plan_dict
