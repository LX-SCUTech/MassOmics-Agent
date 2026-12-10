"""Generic scientific figure vocabulary shared with planning, not a paper recipe."""

from pathlib import Path
import json
import re


def _validate_figure_requirements(result):
    from plan.schema import FigureRequirement
    rows = result.get('figure_requirements')
    if not isinstance(rows, list):
        raise ValueError('figure_requirements must be a list')
    for row in rows:
        FigureRequirement.model_validate(row)
    # Keep auxiliary source_caption_id for panel coverage accounting.
    return result


def reference_caption_targets(text: str) -> list[dict]:
    """Enumerate actual caption panels, without deciding their scientific scope."""
    targets = []
    seen = set()
    for paragraph in re.split(r"\n\s*\n", text):
        match = re.match(r"^\s*(?:\*\*)?((?:Fig(?:ure)?\.?|图)\s*[Ss]?\d+)[.：:]",
                         paragraph, re.I)
        if not match or paragraph.strip() in seen:
            continue
        seen.add(paragraph.strip())
        panels = list(dict.fromkeys(re.findall(r"[（(]([A-Z])[)）]", paragraph))) or [""]
        for panel in panels:
            targets.append({"source_caption_id": f"caption_{len(targets) + 1}",
                            "reference_panel": match.group(1) + panel,
                            "caption": paragraph.strip()})
    return targets


def extract_reference_figures(chat_json, reference_context: str, task_context: str) -> dict:
    """Ask the model about every observed panel; missing records cannot pass silently."""
    targets = reference_caption_targets(reference_context)
    if not targets:
        result = chat_json(REFERENCE_FIGURES_PROMPT + task_context + "\n参考资料：\n" + reference_context,
                           system_prompt="依据用户范围和参考资料返回figure_requirements JSON，不生成分析步骤。",
                           validate_candidate=_validate_figure_requirements)
        return (audit_figure_observations(chat_json, result["figure_requirements"], task_context)
                if "figure_requirements" in result else result)
    pending = {item["source_caption_id"]: item for item in targets}
    requirements = []
    for _ in range(2):
        result = chat_json(
            REFERENCE_FIGURES_PROMPT.replace('"name":"English title"',
                '"source_caption_id":"原样复制面板ID","name":"English title"') + task_context
            + "\n下面是从资料实际图注逐一枚举的面板。必须为每个source_caption_id返回至少一条"
              "figure_requirements记录，并附上原样source_caption_id。逐个判断图型和适用性，"
              "不能省略范围外或缺数据面板：它们仍返回not_applicable或blocked及真实理由。"
              "同面板含多个表达可返回多条。原始数据可生成的中间结果不构成阻塞。"
              "只核对下列尚未覆盖的面板，不编造图号；分类统计和网络拓扑分别判断。\n"
            + json.dumps(list(pending.values()), ensure_ascii=False),
            system_prompt="你是科研作图需求分析智能体。逐个分析实际图注面板，完整返回figure_requirements JSON。",
            validate_candidate=_validate_figure_requirements,
        )
        covered = set()
        for item in result.get("figure_requirements", []):
            source_id = item.get("source_caption_id")
            if not source_id:
                # Some models use the existing citation field rather than the
                # auxiliary ID. Accept only an unambiguous actual panel match.
                normalize = lambda value: re.sub(r"[\s.*]", "", str(value)).casefold().replace("figure", "fig")
                matches = [key for key, target in pending.items()
                           if normalize(target["reference_panel"]) == normalize(item.get("reference_panel", ""))]
                if len(matches) == 1:
                    source_id = matches[0]
            if source_id not in pending:
                continue
            requirement = dict(item)
            requirement.pop("source_caption_id", None)
            requirement["reference_panel"] = pending[source_id]["reference_panel"]
            requirements.append(requirement)
            covered.add(source_id)
        pending = {key: value for key, value in pending.items() if key not in covered}
        if not pending:
            return audit_figure_observations(chat_json, requirements, task_context)
    raise RuntimeError("参考图注面板仍未评估，不能宣称覆盖完整: "
                       + ", ".join(item["reference_panel"] for item in pending.values())
                       + "; 模型返回的面板标识: "
                       + repr([(r.get("source_caption_id"), r.get("reference_panel"))
                               for r in result.get("figure_requirements", [])]))


def audit_figure_observations(chat_json, requirements: list[dict], task_context: str) -> dict:
    """Separate scientific input feasibility from the model's choice of chart."""
    selected = {str(index): item for index, item in enumerate(requirements)
                if item.get("applicability", "applicable") == "applicable"}
    if not selected:
        return {"figure_requirements": requirements}
    def validate_audit(result):
        rows = result.get('input_audit')
        if not isinstance(rows, list):
            raise ValueError('input_audit must be a list')
        covered = set()
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError('input_audit entries must be objects')
            key = str(row.get('audit_id', ''))
            if key not in selected:
                raise ValueError('input_audit references an unknown audit_id')
            if row.get('applicability') not in {'applicable', 'blocked', 'not_applicable'}:
                raise ValueError('invalid input_audit applicability')
            if not isinstance(row.get('reason'), str) or not row['reason'].strip():
                raise ValueError('input_audit requires a nonempty reason')
            covered.add(key)
        if covered != set(selected):
            raise ValueError('input_audit must cover every audit_id')
        return result
    result = chat_json(
        "只审查每张图所需观测值是否真实存在或可由本次数据生成，不选择图型、不删需求。\n"
        "图型可绘制不代表测量值可获得；把柱图换成热图不能补出缺失的观测。"
        "LC-MS峰丰度/候选注释不能替代独立的总量测定、比色测定、活性实验、感官评分或临床测量。"
        "某一类候选峰面积之和也不自动等于经过标定的总含量。只有提供对应实测表或明确的"
        "测量/标定数据，才可支持这类图；否则必须blocked，理由写明缺什么输入。"
        "PCA、模型得分/验证、样本聚类、候选特征丰度、网络和候选类别可由LC-MS流程产生。"
        "必须区分独立实测缺失与尚未生成的流程中间结果：blocked时填写blocking_input_kind，"
        "external_measurement表示必须额外提供的独立实测；pipeline_output表示可由本次原始数据"
        "经规划工具生成的峰表、谱图、模型、候选注释或候选分类。后者可以在补齐上游步骤后修订。"
        "谱库匹配/明确声明的heuristic分类可支持候选化学类别分布（保留注释不确定性），"
        "不需要总多酚等独立含量标定；它也不能替代这些总量测定或宣称确证化合物结构。"
        "逐个audit_id返回JSON：{\"input_audit\":[{\"audit_id\":\"原ID\","
        "\"applicability\":\"applicable|blocked|not_applicable\","
        "\"blocking_input_kind\":\"external_measurement|pipeline_output\","
        "\"reason\":\"具体输入或上游产物依据\"}]}\n"
        + task_context + "\n待审查需求：\n"
        + json.dumps([{"audit_id": key, **item} for key, item in selected.items()], ensure_ascii=False),
        system_prompt="你是科研数据来源审查智能体。独立核查观测值依据，不以用户期望或绘图能力代替实测数据。",
        validate_candidate=validate_audit,
    )
    covered = set()
    for item in result.get("input_audit", []):
        key = str(item.get("audit_id", ""))
        if key not in selected:
            continue
        status = item.get("applicability")
        if status not in {"applicable", "blocked", "not_applicable"} or not item.get("reason"):
            continue
        selected[key]["applicability"] = status
        selected[key]["reason"] = item["reason"]
        # Only missing independent measurements remain immutable during plan
        # revision. Missing derived outputs can be supplied by added producers.
        # An absent/unknown classification stays conservative for older replies.
        if status == "blocked" and item.get("blocking_input_kind") != "pipeline_output":
            selected[key].setdefault("plot_config_hint", {})["unavailable_observations"] = item["reason"]
        covered.add(key)
    if covered != set(selected):
        raise RuntimeError("科研图观测值依据未完整审查: " + ", ".join(sorted(set(selected) - covered)))
    return {"figure_requirements": requirements}


def requests_permutation_view(request: dict) -> bool:
    """Share A/C's interpretation of each actual supervised validation view."""
    from src.plot_contract import score_plot_specs, supervised_method_names

    kind = str(request.get("chart_type") or request.get("plot_type") or "")
    if kind in {spec.plot_type for spec in score_plot_specs() if spec.plot_type.endswith("_permutation")}:
        return True
    text = " ".join(str(request.get(key) or "")
                    for key in ("name", "title", "description", "purpose"))
    return bool(re.search(r"permutation|置换", text, re.I)
                and bool(supervised_method_names(kind + " " + text)))


def _permutation_dependency_errors(plan: dict, requests: list[dict]) -> list[dict]:
    requested = [r for r in requests if r.get("applicability", "applicable") == "applicable"
                 and requests_permutation_view(r)]
    if not requested:
        return []
    from src.tool_registry import get_tool_registry
    from plan.type_repair import find_entry, step_params

    registry = get_tool_registry()
    aliases = {"mixOmics": "statistical_analysis_mixomics", "SIMCA": "statistical_analysis_simca"}
    # Current PLS/OPLS entries read the real nested `parameters` block and accept
    # only an explicit positive integer; no assumed default is credited here.
    nested_tools = {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}
    supported = set(aliases.values()) | nested_tools
    producers = []
    for step in plan.get("steps", []):
        stage = str(step.get("stage") or "")
        selected = step.get("selected_output_tool")
        selected_entry = find_entry(stage, str(selected)) if selected else None
        selected_name = selected_entry["keyword"] if selected_entry else aliases.get(selected, selected)
        for tool in step.get("tools", []):
            entry = find_entry(stage, str(tool))
            name = entry["keyword"] if entry else aliases.get(tool, tool)
            if selected_name and name != selected_name:
                continue
            if name in supported:
                values = step.get("tool_parameters") or {}
                params = step_params(step, entry) if entry else values.get(tool, values.get(name, {})) or {}
                if name in nested_tools:
                    nested = params.get("parameters")
                    value = dict(nested).get("n_permutations", 0) if isinstance(nested, dict) else 0
                else:
                    default = registry.get(name, {}).get("defaults", {}).get("n_permutations", 0)
                    value = params.get("n_permutations", default)
                producers.append((step.get("step_number"), name, value))
    errors = []
    seen = set()
    for request in requested:
        source = request.get("source_step") or 0
        if source in seen:
            continue
        seen.add(source)
        candidates = [item for item in producers if not source or item[0] == source]
        enabled = False
        if len(candidates) == 1:
            raw = candidates[0][2]
            if candidates[0][1] in nested_tools:
                # Current entries need a true positive integer; bool is not a count.
                enabled = type(raw) is int and raw > 0
            else:
                # Retired entries keep their original float/is_integer semantics.
                try:
                    value = float(raw)
                    enabled = value.is_integer() and value > 0
                except (TypeError, ValueError):
                    pass
        if not enabled:
            errors.append({
                "step": source, "status": "error", "tool": "scientific_figure_dependencies",
                "type": "figure_input_contract",
                "note": (
                    "方案要求监督模型置换结果/图，但指定统计来源未明确启用置换计算。"
                    "请绑定唯一正确的统计source_step，并在该工具tool_parameters中设置有方法依据的"
                    "正整数n_permutations；新版statistics_supervised_pls_da/opls_da需写在嵌套parameters中且不默认启用；"
                    "mixOmics默认0不生成置换数据，OPLS必须使用真实ropls置换输出。"
                    "保留已承诺的置换视图，不得仅删图或改文字来掩盖缺少计算。"
                ),
            })
    return errors


def validate_figure_dependencies(plan: dict) -> list[dict]:
    """Check scientific inputs, letting A choose the tool or a real supplied table."""
    from agent_c.plan_parser import resolve_plot_type
    from src.plot_contract import score_plot_specs, visualization_method_identity_errors, pca_sample_scope_errors

    requests = [*plan.get("visualizations", []), *plan.get("figure_requirements", [])]
    tools = {str(tool) for step in plan.get("steps", []) for tool in step.get("tools", [])}
    stages = {step.get("stage") for step in plan.get("steps", [])}
    errors = (visualization_method_identity_errors(plan) + pca_sample_scope_errors(plan)
              + _permutation_dependency_errors(plan, requests))
    generated_views = {spec.plot_type for spec in score_plot_specs()} | {
        "hca_dendrogram", "annotated_heatmap", "annotated_network", "chemical_class_bar"}
    for requirement in plan.get("figure_requirements", []):
        kind = requirement.get("chart_type")
        if requirement.get("applicability", "applicable") != "applicable" or kind in generated_views:
            continue
        selected = [requirement, *(v for v in plan.get("visualizations", [])
                     if v.get("reference_panel") == requirement.get("reference_panel"))]
        has_source = any(v.get("source_step") for v in selected)
        has_file = any(Path(str((v.get("plot_config_hint") or {}).get(key) or "")).is_file()
                       for v in selected for key in ("data_file", "input_file", "source_file"))
        if not has_source and not has_file:
            errors.append({"step": 0, "status": "error", "tool": "scientific_figure_dependencies",
                "type": "figure_input_contract",
                "note": f"参考面板 {requirement.get('reference_panel')} ({kind})被标为适用，却没有数据文件或上游来源。"
                f"面板需要：{requirement.get('description', '')}。能画这种图不等于具备这些观测值。"
                "请说明真实数据来源并规划source_step；不能由当前输入产生的实测值应将该需求改为blocked，"
                "在reason中写明缺失输入，不得从LC-MS信号推造外部实测含量/评分。"})
    for request in requests:
        raw_kind = request.get("chart_type") or request.get("plot_type")
        kind = resolve_plot_type(raw_kind) or raw_kind
        if (kind == "chemical_class_distribution"
                and request.get("applicability", "applicable") == "applicable"):
            hint = request.get("plot_config_hint") or {}
            supplied_counts = any(Path(str(hint.get(key) or "")).is_file()
                                  for key in ("data_file", "input_file", "source_file"))
            class_producer = any("molnetenhancer" in tool.lower() for tool in tools)
            if not supplied_counts and not class_producer:
                errors.append({
                    "step": request.get("source_step", 0), "status": "error",
                    "tool": "scientific_figure_dependencies", "type": "figure_input_contract",
                    "note": "chemical_class_distribution requires actual chemical_class_distribution.csv "
                            "from a classification producer or a supplied count table; a Cosine candidate "
                            "table is not this artifact. A may choose chemical_class_bar with an explicit "
                            "classification_method and its network/candidate inputs, or arrange a real "
                            "classification producer. Do not fabricate classes or count candidate rows "
                            "as unique compounds.",
                })
        if kind not in {"annotated_heatmap", "annotated_network", "chemical_class_bar"}:
            continue
        hint = request.get("plot_config_hint") or {}
        external = hint.get("annotation_file")
        supplied = bool(external and Path(str(external)).is_file())
        library_step = "library_matching" in stages or any(t.startswith("library_match_") for t in tools)
        if request.get("applicability", "applicable") != "applicable":
            # An explicitly chosen candidate-classification method and its
            # planned producers contradict an exclusion for missing raw-stage
            # intermediates. Ask A to reconcile; never invent an external assay.
            if (kind in {"annotated_network", "chemical_class_bar"}
                    and hint.get("classification_method") == "heuristic"
                    and "network_analysis" in stages and library_step):
                errors.append({"step": request.get("source_step", 0), "status": "error",
                    "tool": "scientific_figure_dependencies", "type": "figure_applicability_conflict",
                    "note": f"{kind}已明确选择heuristic候选分类，且计划包含网络和谱库匹配产物，"
                    f"但面板 {request.get('reference_panel', '')}（{request.get('name', '')}）"
                    f"仍被标{request.get('applicability')}，理由：{request.get('reason', '')}；"
                    f"观测缺失记录：{hint.get('unavailable_observations', '')}。"
                    "尚未执行不代表不可生成。请结合实际上游计划"
                    "修订figure_requirements中的applicability及reason，落实对应visualization；"
                    "若真正缺少外部实验，明确区分该外部相关图与本图，不删除参考要求。"})
            continue
        # C's all_selected view preserves unannotated statistical feature IDs.
        # Annotation remains required for the historical annotated_only scope
        # and any explicitly requested chemical labels or network structures.
        id_heatmap = (kind == "annotated_heatmap"
                      and str(hint.get("annotation_scope") or "annotated_only").strip() == "all_selected"
                      and str(hint.get("row_label") or "feature_id").strip().casefold() == "feature_id")
        if (kind in {"annotated_heatmap", "annotated_network"} and not id_heatmap
                and not supplied and not library_step):
            errors.append({"step": request.get("source_step", 0), "status": "error",
                           "tool": "scientific_figure_dependencies", "type": "figure_input_contract",
                           "note": f"{kind}需要真实谱库候选名称/结构：当前无已提供annotation_file且无library_matching步骤。"
                                   "请自主选择兼容当前MGF的谱库匹配工具并连接其产物；"
                                   "FBMN只计算拓扑，不自动产出候选注释；不能删除适用作图需求掩盖缺失。"})
        if kind in {"annotated_network", "chemical_class_bar"}:
            classified_tool = any("molnetenhancer" in tool.lower() for tool in tools)
            classification = hint.get("classification_method", "existing")
            if classification == "existing" and not classified_tool and not supplied:
                errors.append({"step":request.get("source_step",0),"status":"error",
                    "tool":"scientific_figure_dependencies","type":"figure_input_contract",
                    "note":f"{kind}选择existing分类，但当前FBMN/Cosine合同没有化学类别列，且无已提供分类表。"
                    "请自主选择：显式classification_method=heuristic（复用已存在的名称/SMILES分类规则，注明推断），"
                    "或安排真实分类产物；不能保持existing然后将全Unknown当成分类目的完成。"
                    "在visualizations与对应figure_requirements中同时保留你的选择与理由；不要改统计筛选。"})
    return errors

def _score_figure_capabilities() -> str:
    # Names/files come from the renderer registry; only scientific descriptions
    # live here. A must not see a smaller or differently named method vocabulary.
    descriptions = {
        "pca": "PCA得分，分组可用OriginalGroup保留原实验组。含QC要求对应真实SIMCA pca_sample_scope=sample_qc（生物样本与QC），sample仅生物样本。sample_qc不是QC-only；SIMCA不支持仅QC拟合。plot_config_hint.pca_sample_scope可明确sample/sample_qc/qc_only，但须匹配真实来源与score行角色，不能用标题补造QC。",
        "plsda": "真实PLS-DA预测成分得分，使用实际分析组；不是OPLS-DA。",
        "oplsda": "真实R/ropls OPLS-DA得分，横轴t1预测、纵轴to1正交；没有正交分量则不适用，不伪造第二预测轴。",
        "plsda_permutation": "PLS-DA实际标签置换分布，横轴置换序号；不能承诺缺数据的SIMCA相关性截距。",
        "oplsda_permutation": "真实R/ropls置换分布，首行为原模型，其余为实际置换模型，横轴响应相似度sim，纵轴累计R2Y/Q2；不估计回归截距。",
    }
    from src.plot_contract import score_plot_specs

    return "\n".join(f"- {spec.plot_type}: {descriptions[spec.plot_type]} 数据：{', '.join(spec.data_files)}。"
                     for spec in score_plot_specs())


def _statistical_figure_capabilities() -> str:
    from agent_c.plotting.plot_edit_registry import PLOT_SPECS

    descriptions = {
        "volcano": "实际统计效应量与显著性的火山图，阈值和检验口径须与执行统计一致；不需要候选注释，不能由图名补造p值或FC。",
        "vip_bar": "真实监督模型VIP排序柱图，display_top_n为正整数，按VIP降序仅限制实际展示，默认30；不改变源选集或统计筛选；feature ID不等于化合物鉴定。",
        "heatmap_vip": "真实统计产出的Top VIP丰度矩阵热图，行是feature ID、列是样本；展示Top VIP不等于完整差异集合或已注释集合，无需MGF或谱库候选。",
    }
    return "\n".join(
        f"- {spec.plot_type}: {descriptions[spec.plot_type]} 数据：{', '.join(spec.data_files)}。"
        for spec in PLOT_SPECS if spec.plot_type in descriptions)


FIGURE_CAPABILITIES = """
科研作图能力（由C消费真实B产物；不需要增加一个不存在的MCP绘图步骤）：
""" + _score_figure_capabilities() + "\n" + _statistical_figure_capabilities() + """
  名称、chart_type和source_step实际模型身份必须一致；PLS-DA与OPLS-DA不可替代。
  通用scatter可以由明确名称和唯一真实来源确定方法；PCA不由监督模型身份改名。
  同时要求PLS与OPLS时需要各自真实模型来源。明确要求置换图时，绑定统计source_step并设置有依据的正整数n_permutations（新版PLS/OPLS写入嵌套parameters.n_permutations）；mixOmics默认0不会产生置换数据。
- hca_dendrogram: 真正样本聚类树，消费pca_scores.csv；plot_config_hint可选components整数、method=ward/average/complete/single、metric=euclidean，默认4成分/Ward/Euclidean，排QC/blank。
- annotated_heatmap: 既有统计筛选集合的丰度聚类热图，保留原组和生物重复。selection=vip_only或joint须明确；默认vip_only。只显示统计特征时显式annotation_scope=all_selected、row_label=feature_id，无需MGF/谱库匹配，未注释项保留原ID，不能伪造名称或结构。annotation_scope=annotated_only（旧计划默认）只取真实已注释交集，要求候选注释；要求名称的row_label=annotated也要求候选注释。all_selected下row_label缺省为feature_id。展示transform=log2p1、row_scale=zscore，display_top_n/page_size只影响展示，不能改变筛选阈值或把展示数称为全部差异数。
- annotated_network: 真正网络边/节点+化学类别颜色+真实候选结构标注。classification_method=existing（默认，只用已有类别）或heuristic（显式选择现有名称/SMILES规则推断，并标为候选推断，未知保留）；不等于鉴定。需网络和谱库候选。
- chemical_class_bar: 相同候选主类别的一特征一次计数，含Unknown，分类来源分开，配置classification_method同上。不预设类别体系或组数。
展示分子家族时建议在annotated_network的plot_config_hint选择layout_method=component；
spring/auto保留整图布局，existing沿用已有坐标。网络边只代表MS2谱图相似，不能写成机制或活性证据。
类别可选择classification_level=class/superclass/subclass；默认category是互斥展示分组，不冒充同级ClassyFire分类。
标准FBMN节点和Cosine匹配表通常没有chemical_class列。要求分类着色/分类统计而上游未提供类别时，
可自主选择显式heuristic并解释这是既有名称/结构规则对候选的推断；不能仅选择existing就预期得到丰富分类。
若有更可靠的已有分类，existing优先。网络和对应分类图采用一致口径。
网络含结构与类别时选annotated_network，普通网络选network_topology；样本树选hca_dendrogram而非heatmap_vip；已注释差异丰度选annotated_heatmap而非TopVIP。
每个科研问题单独一个visualization，组合面板拆成独立请求；英文图标题，description用中文解释科学目的和替代限制。
不得把论文数量当筛选目标；不能把只有名字的图当作已完成。缺外部活性/感官实验值必须说明受限，不从LC-MS猜造。
"""

REFERENCE_FIGURES_PROMPT = """
本次只提取参考资料的科研作图需求，不输出分析步骤。返回JSON对象：
{"figure_requirements":[{"name":"English title","chart_type":"下方能力清单中的具体图型名",
"reference_panel":"资料中的图号/面板（没有则空）","description":"科研问题及必要表达",
"applicability":"applicable|blocked|not_applicable","reason":"适用、缺输入或范围外的依据",
"plot_config_hint":{}}]}
逐一阅读图注和相关结果，只把与当前数据平台/分析范围相关的图设为applicable；同平台图不能因当前模板少而遗漏。
其它平台/实验属not_applicable；目标中提及但缺配对实验的相关性图属blocked。不要将其它平台的同名PCA混入。
当前输入处于raw阶段不代表下游图不适用：峰表、统计、网络、谱库候选可由计划中的分析步骤生成。
未运行上游、尚无chemical_class列、没有预先生成的网络，都不能作为not_applicable理由；应规划相应输入生成或声明分类推断。
applicable的chart_type必须填写能力清单中的真实名称，不能输出字面值generic type。PCA/HCA及实际PLS-DA或OPLS-DA得分/置换必须各列一项，不混淆模型身份。
网络面板包含化学类别与结构时明确选择annotated_network，另列成分分类图；HCA、模型验证、已注释差异丰度各自记录。
根据真实参考决定图件数量和配置，不能预设某篇论文、固定图数或所有项目都需上述图型。
资料确实没有适用图件时允许空列表；仅有检索词或未读取的引用不等于参考全文。
reference_panel只能引用所给资料确实存在的图号；目标提出但参考未给图号时留空，不能编造附图编号。
description区分论文原表达与本机可支持表达；置换数据没有响应相关性时描述真实分布替代，不承诺截距。
""" + FIGURE_CAPABILITIES
