import hashlib
import json
import os
import re
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

from openai import OpenAI
from pydantic import ValidationError

import config as cfg
from src.llm_client import gateway_session_headers
from src.result_tables import STATISTICAL_OUTPUT_ROLES_PROMPT

from .knowledge import KnowledgeBase
from .param_domains import lookup_domain
from .retrieval import RetrievalRequest, RetrievalResult
from .schema import (
    EvidenceRef,
    MethodTransformation,
    PlanDocument,
    ReplanRecord,
    STAGED_EXECUTION_STRATEGY,
    classify_group_requirement,
    resolve_analysis_context,
)
from .skill_loader import load_skill_text

# 导入Skill增强扩展
try:
    from .planner_extension import (
        build_enriched_query,
        inject_skill_parameters
    )
    _SKILL_ENHANCEMENT_AVAILABLE = True
except ImportError:
    _SKILL_ENHANCEMENT_AVAILABLE = False

# 导入后处理模块
try:
    from .planner_postprocess import (
        ensure_skill_workflow_completeness,
        apply_tool_correction
    )
    _POSTPROCESS_AVAILABLE = True
except ImportError:
    _POSTPROCESS_AVAILABLE = False



def _registered_param_names(entry: dict, registry: dict) -> list[str]:
    """该 catalog 条目对应 MCP 工具的已注册参数名（保持注册顺序）。

    工具目录原本只列工具名，LLM 只能靠语义猜参数名；猜错的会被
    ``type_repair.sanitize_tool_parameters`` 静默删除，造成"计划里写了参数、
    执行器从未收到"。这里把注册表里真实存在的参数名一并给出。
    """
    for mcp_name in entry.get("mcp_tools") or []:
        params = (registry.get(mcp_name) or {}).get("params")
        if isinstance(params, dict) and params:
            return [str(name) for name in params]
    return []


def _format_param_with_domain(mcp_tools: list, name: str, registry: dict | None = None) -> str:
    """渲染参数名；若该参数有值域定义，一并给出合法取值。

    参考 run_20260916_161223：LLM 把 CAMERA 的 ``polarity`` 写成 ``"POS"``，
    而工具只接受 ``"positive"``/``"negative"`` —— R 侧 findAdducts() 报
    ``polarity mode unknown``，第 3 步失败、下游 4 步连锁跳过。

    根因之一是规划 prompt 只给参数**名**（type/default/取值全丢），LLM 只能靠
    语义猜写法。这里把值域写进目录，让模型不必猜；执行侧的三层防御
    （plan/schema → executor 装配 → 工具实现）仍保留兜底。
    """
    if name == "group_mapping":
        return (
            'group_mapping（类型: object 或对象的JSON字符串；格式: {"原组":"分析组"}；'
            '保留metadata原分组时省略此参数；不是列名"Group"，不是分组名称数组）'
        )
    for tool in mcp_tools or []:
        domain = lookup_domain(str(tool), name)
        if domain and domain.get("allowed"):
            allowed = " | ".join(str(value) for value in domain["allowed"])
            return f"{name}（取值: {allowed}）"
        schema = ((registry or {}).get(str(tool), {}).get("params") or {}).get(name, {})
        if schema.get("description"):
            return f"{name}（{schema['description']}）"
        branches = schema.get("anyOf") or [schema]
        declared = {branch.get("type") for branch in branches if isinstance(branch, dict)}
        if "boolean" in declared and declared <= {"boolean", "null"}:
            allowed = "true/false/null" if "null" in declared else "true/false"
            return f"{name}（类型: boolean；取值: {allowed}，不是比例阈值）"
    if registry:
        for tool in mcp_tools or []:
            schema = (registry.get(tool) or {}).get("params", {}).get(name, {})
            if schema.get("type") == "array":
                return f"{name}（类型: array；必须用 JSON 数组，例如 [5,20]，禁止逗号字符串）"
    return name


def _local_library_root() -> Path:
    """Installed local spectrum-library manifests, resolved at runtime."""
    return Path(__file__).resolve().parents[1] / "database_file"


def _enum_domain_hint(param: str) -> str:
    """按值域单一来源列出某个参数在各已登记工具下的可取值。

    提示词不再硬编码"scale_method 只有 autoscale/none"：ropls(SIMCA) 实际支持
    pareto/center，硬编码会把有效方法错误禁止。这里直接复用 plan.param_domains。
    """
    from .param_domains import COMMON_PARAM_DOMAINS, TOOL_PARAM_DOMAINS

    entries = []
    for tool, params in sorted(TOOL_PARAM_DOMAINS.items()):
        domain = (params or {}).get(param)
        if domain and domain.get("allowed"):
            entries.append(f"{tool}={'/'.join(str(value) for value in domain['allowed'])}")
    if not entries:
        common = COMMON_PARAM_DOMAINS.get(param) or {}
        if common.get("allowed"):
            entries.append("common=" + "/".join(str(value) for value in common["allowed"]))
    if not entries:
        return ""
    return (
        f"参数 {param} 在不同工具下的可取值不同（以对应工具自己的列表为准，禁止跨工具套用）："
        + "；".join(entries) + "。"
    )


def _producer_enum_hint(keyword: str) -> str:
    """列出某工具由真实生产者校验的枚举取值（单一来源＝生产者常量）。

    ``statistics_differential_selection`` 的 fc_definition 等枚举只存在于生产者
    ``src.tools.statistics.differential.feature_selection``：注册表 schema 与
    plan/param_domains 都没有它，A 只能凭语义猜写法（例如 log2），执行期必失败。
    这里直接读生产者常量，不在提示词里另抄一份；导入生产者不会运行任何分析。
    """
    if keyword != "statistics_differential_selection":
        return ""
    from src.tools.statistics.differential import feature_selection

    return (
        "  statistics_differential_selection 顶层参数取值以真实生产者"
        " _validate_request 为准（规划期复用同一常量和函数，非法值提前报错）："
        f"fc_definition={' | '.join(feature_selection.FC_DEFINITIONS)}；"
        f"fdr_method={' | '.join(feature_selection.FDR_METHODS)}；"
        f"test_method={' | '.join(feature_selection.TEST_METHODS)}；"
        f"selection_rule={' | '.join(feature_selection.SELECTION_RULES)}；"
        "use_fdr=true 时必须 fdr_method=benjamini_hochberg，use_fdr=false 时必须 "
        "fdr_method=none；pvalue_threshold/padj_threshold 在 (0,1]，log2fc_threshold>=0。"
        "tool_catalog 的 required_parameters 所列科学字段必须显式给出；"
        "selection_rule/vip_threshold/vip_strict 在真实入口有默认值，"
        "省略即用该默认，不省略时必须合法（程序不补值、不改值）。"
        "使用statistics_and_vip时，vip_input_dir必须显式引用前面监督模型的artifact://输出逻辑名，"
        "且模型parameters.contrast_id与差异筛选contrast_id相同。模型与单因素计算可分别进行；"
        "联合筛选读取完整VIP表，不能把上游高阈值VIP子集当成完整分数。"
    )


class Planner:
    _JSON_PARSE_ATTEMPTS = 3
    _LOCAL_REFERENCE_SUFFIXES = {".md", ".markdown", ".txt"}
    # Shared scientific guidance for the specialized tool-decision review. It
    # states general principles only (stage order, input type, parameter
    # semantics, fact vs prior) and never a fixed route, threshold or H value.
    _SCIENTIFIC_REVIEW_GUIDANCE = (
        "科学审阅的通用判断原则（只作判断依据，不代表某条固定路线或阈值）：\n"
        "- 步骤顺序与输入衔接：每步输入必须来自真实上游产物或用户数据，阶段顺序要符合分析逻辑；"
        "发现顺序或输入类型问题时按其本身提出，不要凭空替换成不存在的产物。\n"
        "- 参数语义：同名参数在不同工具下的取值、单位和默认值不同，一律以该工具注册契约为准；"
        "峰持续时间下限之类的截断参数会直接删除所有更短的真实峰，不能仅凭植物类型或运行环境"
        "就断言这些信号是噪声，要有当前数据的实测峰宽或诊断依据。没有实测值时仍可采用适配的"
        "明确用户参数或有出处的文献值，标明尚待运行验证；二者也没有时才说明采用合法默认值的理由，"
        "或提出有界的原始数据诊断/试处理。不得以尚无实测为由无解释覆盖已知文献参数。\n"
        "- 方法及实参一致性：对实际选用或声称沿用的文献方法，核对原文/图内/OCR参数与完整注册默认值。"
        "若采用不同模型容量、阈值、运算符或预处理方法，要在对应参数依据中解释适用性和限制；"
        "工具默认只能标tool_default，不能冒充文献值。普通任务无需逐项论文清单，但不可无解释覆盖已读方法。\n"
        "- 步骤description承诺的科学操作必须有真实工具调用和有效参数；一个步骤只执行tools中的调用，"
        "文字描述“先做X再做Y”不能补出未列出的X；不接受占位工具冒充已支持方法。"
        "QC扣除/过滤、缺失填补、总面积归一化、响应漂移校正是不同操作，不能互相冒称；"
        "默认未启用的过滤不能称为已计划执行。发现不一致应提出scientific_concerns修订。\n"
        "- 证据分级：把当前实测事实、先验知识/文献推断和未验证假设分开；未知事实必须标为未知，"
        "不得用未经测量的典型值替代当前数据事实。\n"
        "- 当前工具能力以注册契约和当前源码核验的capability_facts为准；检索中的旧版工具说明"
        "不能推翻当前条件能力，也不能把工具A的文件名限制套给工具B。运行观测unknown不是不可用。\n"
        "- 自主性：不强制固定软件路线、固定成分数（如必须 H=4）、只走 MS2、强制 QC 校正或"
        "写入永久流程限制；只有当前证据支持时才这样要求。固定成分数在有独立依据时可以成立，"
        "但绘图显示用的两条坐标轴不是限制模型容量的理由，不能据此拒绝更高的成分上限。\n"
        "- 多类别one-hot响应秩不是PLS的X潜变量容量上限；上限需当前X秩与训练样本事实。"
        "独立选择保守候选上限可以成立，但不能伪称由类别数减一强制得到。\n"
    )
    # Shared reuse / analysis-group / local-library policy. It states the same
    # boundaries for initial generation and every revision/review entrypoint so
    # no prompt silently forbids an evidence-supported reuse or analysis group.
    _REUSE_AND_GROUP_GUIDANCE = (
        "流程复用与分组边界（生成、审阅、修订、重规划一致）：\n"
        "- 可以复用与当前数据、研究目标及工具能力相适配的论文流程和参数，无须为了自主设计而刻意改变；"
        "对不适用、缺失或不可执行的部分说明理由后选择有依据的替代。参考论文不是运行时观测或必须追求"
        "的结果；提供论文不自动等于要求严格复现，也不得因某篇论文或 Skill 的存在而沿用其不适用、"
        "未经验证的固定阈值或结果数字。用户明确指定的方法/参数优先，遇到真实能力或契约冲突时报告冲突，"
        "不能静默替换。\n"
        "- 原始样本标签和样本角色保持不变。分析分组遵循用户明确要求；用户未限定时，可以依据适用文献或"
        "足够的数据现状证据建立独立映射，记录依据、映射和适用模型。用户要求独立时禁止合并。不得把模型"
        "自述的 user_provided 当真实用户授权；不得凭提升 R2Y/Q2、追论文数字或一次得分图视觉分离决定合并。"
        "数据驱动分组须标为探索性，并在验证中披露其选择偏差。\n"
        "- 涉及谱库检索或匹配的任务，使用程序提供的本地可读谱库替代文献使用的公开库或自建库；依据离子"
        "模式、数据类型及覆盖范围选择，记录实际库来源和替代限制。未匹配不代表该成分不存在。无适配库时"
        "明确缺失，不虚构路径、不自动下载/调用在线库、不把正离子库用于负离子数据。用户明确指定另一个"
        "本地可读且适配的库时优先采用该库。\n"
        "- 参数迁移须核对作用对象，不因同为Da或与上游数值一致就复制：FBMN的"
        "filter_precursor_window剔除每张谱图前体附近的碎片峰；max_precursor_shift独立限制"
        "两候选谱图的前体质量差，与谱库前体误差或MS1–MS2配对容差不同。若选接近测量误差量级的"
        "极窄候选范围，网络只涉及近等质量特征，不能声称覆盖一般跨质量分子家族；按目标说明范围，"
        "不为增减连边数量自动改阈值。\n"
    )

    @staticmethod
    def _reference_context(references: str, max_chars: int | None = None,
                           *, goal: str = "", data_desc: str = "") -> str:
        """Compatibility view of the shared, read-only reference processor."""
        from plan.reference_processing import prepare_references
        prepared, _ = prepare_references(
            references, goal=goal, data_desc=data_desc,
            max_chars=cfg.MOA_REFERENCE_MAX_CHARS if max_chars is None else max_chars)
        return prepared

    @staticmethod
    def _sanitize_plan_dict(raw: dict) -> dict:
        """清洗 LLM 输出的计划 JSON，防御字段类型/取值不合规导致的校验崩溃。

        LLM（尤其开源系）常把列表字段写成字符串、把 evidence_refs 写成
        文件名、mode/图表类型写枚举外值。证据字段本由检索模块回填，这里
        一律丢弃不合规项；其余尽量规整为 schema 可接受形式。
        """
        if not isinstance(raw, dict):
            return {"goal": str(raw or "")}
        out = deepcopy(raw)

        def as_str(v, default=""):
            return v if isinstance(v, str) else (str(v) if v is not None else default)

        def as_list(v):
            if isinstance(v, list):
                return v
            if isinstance(v, str) and v.strip():
                return [item.strip() for item in v.split(",") if item.strip()]
            return []

        def as_str_list(v):
            return [str(item).strip() for item in as_list(v) if str(item).strip()]

        def as_bool_dict(v):
            return v if isinstance(v, dict) else {}

        for step in out.get("steps") or []:
            if not isinstance(step, dict):
                continue
            # 工具列表：非列表规整为单元素；空列表给占位符走校验循环自愈
            if not isinstance(step.get("tools"), list):
                step["tools"] = as_list(step.get("tools")) or ["unknown"]
            elif not step["tools"]:
                step["tools"] = ["unknown"]
            step["tools"] = [as_str(t, "unknown") or "unknown" for t in step["tools"]]
            if step.get("mode") not in {"sequential", "comparison"}:
                step["mode"] = "sequential"
            if not isinstance(step.get("tool_parameters"), dict):
                step["tool_parameters"] = {}
            else:
                step["tool_parameters"] = {
                    k: v for k, v in step["tool_parameters"].items() if isinstance(v, dict)
                }
            # 证据引用一律由检索模块回填，LLM 输出（缺字段/类型错）直接清空
            step["evidence_refs"] = []
            step["evidence_status"] = "unverified"
            step["evidence_reason"] = ""
            step["confidence"] = 0.0
            step["relevance_score"] = 0.0
            parameter_evidence = step.get("parameter_evidence")
            if isinstance(parameter_evidence, list):
                cleaned_evidence = []
                for item in parameter_evidence:
                    if not isinstance(item, dict) or not str(item.get("parameter") or "").strip():
                        continue
                    source_kind = str(item.get("source_kind") or "unknown")
                    if source_kind not in {
                        "user_provided", "skill", "literature", "tool_default",
                        "inferred", "unknown",
                    }:
                        source_kind = "unknown"
                    if source_kind in {"user_provided", "user_modification"}:
                        source_kind = "inferred"  # Only caller records establish user provenance.
                    cleaned_evidence.append({
                        "tool": as_str(item.get("tool")),
                        "parameter": as_str(item.get("parameter")),
                        "value": item.get("value"),
                        "source_kind": source_kind,
                        "source": as_str(item.get("source")),
                        "rationale": as_str(item.get("rationale")),
                    })
                step["parameter_evidence"] = cleaned_evidence
            elif "parameter_evidence" in step:
                step["parameter_evidence"] = []
            for key in ("description", "stage", "phase", "input_filename", "output_filename",
                        "expected_output", "selected_output_tool", "quality_check",
                        "applicability"):
                if key in step and not isinstance(step[key], (str, list)):
                    step[key] = as_str(step[key])
            if isinstance(step.get("confidence"), (int, float)):
                step["confidence"] = min(1.0, max(0.0, float(step["confidence"])))
            elif "confidence" in step:
                step["confidence"] = 0.0

        # 可执行 PlotSpec 由注册工具的真实输出模板确定性生成，不接受 LLM 自由编写。
        out["plot_specs"] = []
        out.pop("analysis_context", None)

        method_trace = out.get("method_trace")
        if not isinstance(method_trace, dict):
            out["method_trace"] = {"input_provenance": []}
        else:
            method_trace["selection_basis"] = [
                item for item in as_list(method_trace.get("selection_basis"))
                if isinstance(item, str)
            ]
            method_trace["execution_transformations"] = []
            numbers = {step.get('step_number') for step in out.get('steps', [])
                       if isinstance(step, dict) and type(step.get('step_number')) is int}
            decisions = method_trace.get('tool_decisions')
            if isinstance(decisions, list):
                retained = [row for row in decisions if isinstance(row, dict)
                            and type(row.get('step_number')) is int and row['step_number'] in numbers]
                removed = len(decisions) - len(retained)
                method_trace['tool_decisions'] = retained
                if removed:
                    method_trace['execution_transformations'].append({
                        'kind': 'execution_adjustment', 'summary': 'Removed unbound tool decisions',
                        'reason': f'{removed} records lacked a valid retained step_number'})
            # 来源边界只能由程序按真实调用方回填；LLM 自述的 "用户要求" 一律丢弃。
            method_trace["input_provenance"] = []
            method_trace.pop("applied_skill", None)

        for key in ("visualizations", "interpretations", "risks", "assumptions",
                    "references"):
            if key in out and not isinstance(out.get(key), list):
                out[key] = as_list(out[key])
        if "goal" in out and not isinstance(out.get("goal"), str):
            out["goal"] = as_str(out["goal"])
        report = out.get("report")
        if isinstance(report, dict):
            for key in ("audience", "decision_to_report"):
                value = report.get(key)
                if isinstance(value, list):
                    report[key] = "；".join(as_str(item) for item in value if as_str(item))
                elif value is not None and not isinstance(value, str):
                    report[key] = as_str(value)
            for key in ("sections", "references"):
                if key in report and not isinstance(report[key], list):
                    report[key] = as_list(report[key])
        elif report is not None:
            out["report"] = {}
        # 分阶段执行契约：非法枚举/类型回落到兼容的一次性执行，不因自愈循环失败。
        if out.get("execution_strategy") not in {"", STAGED_EXECUTION_STRATEGY}:
            out["execution_strategy"] = ""
        if out.get("group_design_policy") not in {"", "preserve_input", "explicit_user_defined"}:
            out["group_design_policy"] = "preserve_input"
        if "exploration_phase" in out and not isinstance(out["exploration_phase"], str):
            out["exploration_phase"] = as_str(out["exploration_phase"])
        budget = out.get("replanning_budget")
        if isinstance(budget, bool) or not isinstance(budget, int):
            budget = int(budget) if isinstance(budget, float) else 0
        out["replanning_budget"] = min(20, max(0, budget))
        version = out.get("plan_version")
        if isinstance(version, bool) or not isinstance(version, int):
            version = 1
        out["plan_version"] = max(1, version)
        records = out.get("replan_records")
        if isinstance(records, list):
            cleaned_records = []
            for item in records:
                if not isinstance(item, dict):
                    continue
                item_version = item.get("version")
                cleaned_records.append({
                    "version": item_version if isinstance(item_version, int)
                    and not isinstance(item_version, bool) else 0,
                    "trigger_phase": as_str(item.get("trigger_phase")),
                    "adopted_methods": as_str_list(item.get("adopted_methods")),
                    "diagnostic_facts": as_str_list(item.get("diagnostic_facts")),
                    "deferred_methods": as_str_list(item.get("deferred_methods")),
                    "unanswered_questions": as_str_list(item.get("unanswered_questions")),
                    "plan_changes": as_str_list(item.get("plan_changes")),
                    "reasons": as_str_list(item.get("reasons")),
                })
            out["replan_records"] = cleaned_records
        elif "replan_records" in out:
            out["replan_records"] = []
        return out

    SYSTEM_PROMPT = """你是代谢组学分析流程规划专家。你的任务是依据用户提供的【数据路径、数据描述、分析目标，
以及用户可能附上的参考文献】，结合喂给你的各类知识素材，**原创设计**一套贴合该数据与目标的分析计划。

知识素材的角色：(模板、文献流程、RAG 文献、参数依据)都是证据，不是固定路由规则——
- 不要机械照抄模板或 Skill；应根据数据探测结果、研究目标和可执行工具选择方法。
- 可以复用与当前数据、研究目标及工具能力相适配的论文流程和参数，无须为了自主设计而刻意改变；
  对不适用、缺失或不可执行的部分说明理由后选择有依据的替代。
- 参考论文不是运行时观测或必须追求的结果；提供论文不自动等于要求严格复现，也不得因某篇论文
  或 Skill 的存在而沿用其不适用、未经验证的固定阈值或结果数字。用户明确指定的方法/参数优先，
  遇到真实能力或契约冲突时报告冲突，不能静默替换。
- 涉及谱库检索或匹配的任务，使用程序提供的本地可读谱库替代文献使用的公开库或自建库；依据离子
  模式、数据类型及覆盖范围选择，记录实际库来源和替代限制。未匹配不代表该成分不存在。无适配库时
  明确缺失，不虚构路径、不自动下载/调用在线库、不把正离子库用于负离子数据。

【数据探测结果优先】若用户 prompt 中提供了"[数据探测结果]"段落(依据实际文件内容扫描得出)，
则以它为准，而非常凭数据描述/模板/技能臆断：
- 探测结果 > 用户数据描述 > 模板/技能/RAG 推测。探测说的是"文件里到底有什么"。
- 依据探测的阶段(stage)裁剪流程，不要把不存在的预处理强加进去：
  - stage=raw / vendor_dir(供应商原始目录、mzML 之外的原始下机数据)：先做数据转换/峰检测等预处理；
  - stage=converted(mzML/mzXML/netCDF)：做峰检测/对齐/特征提取，无需再"转换"；
  - stage=table / matrix / peak / spectrum(已是表格)：**跳过原始数据预处理**，直接从"读表→归一化/质控→统计"开始，
    不要设计 xcms/峰检测 这类需要原始数据图谱的步骤；
  - stage=metadata(仅分组表)：它只是设计信息，不作为单独分析步骤；
  - stage=library(MSP/MGF/SDF 谱库)：作为注释/匹配的输入库，不单独成"分析"步骤。
- 依据探测的平台选择适用方法，并按当前输入输出、运行能力和核验知识比较工具；平台本身不指定默认软件。
- 表格数据的第一个实质步骤应是"读表/结构检查/归一化"，而非"加载数据"或"峰检测"。

设计时务必：
- 通读数据描述，推断数据类型/平台(LC-MS/GC-MS、靶向/非靶向)、组间设计、样本量与重复数，
  让每个步骤的意义都与该数据直接相关；
- 用户不需要知道 MOA 的内部目录名，也不应被要求在数据描述中填写 feature table、metadata.csv
  或工具 keyword；优先依据数据探测结果和实际文件自动判断输入与分组信息。
- 步骤顺序符合分析逻辑：预处理/峰检测 → 归一化 → 统计/差异 → 注释/分类 → 可视化；
  通路/功能富集是独立的可选科学问题，只有当前用户目标或明确提供的参考要求需要时才规划。
  化学类别归纳不等于通路富集；仅比较样本差异、相似关系和差异成分时，聚焦这些问题，
  不因工作流模板、Skill或历史经验默认追加通路分析。必需分析不得为规避失败而删除。
- PCA、PLS-DA、VIP、t 检验、FDR、Pareto scaling 和性能评估是统计方法或参数，不是独立工具。
  同一次后端调用产生的这些子分析合并到一个 `statistical_analysis` 步骤；普通任务由 A 根据数据事实和候选能力选择可执行统计后端。
  明确独立的模型、输入矩阵或参数配置须分别规划真实注册工具调用，各有唯一output_filename，
  每项图件的source_step绑定实际产出该方法的调用；不得合并覆盖模型或参数，不得将统计结果目录当成下一模型的输入矩阵。
  默认统计规则（只有用户明确取消对应分析或明确排除比较范围才豁免相应项；文献/Skill不能覆盖）：
  有效生物组排除BK、QC及metadata标记的blank/qc；>2组时先做一次全部生物组的PLS-DA，
  再将全部无序组对逐一做OPLS-DA，共G*(G-1)/2个组对；恰好2组只做一次OPLS-DA，不默认做PLS-DA。
  每个模型单独一个sequential步骤、唯一output_filename，各得分/置换图绑定各自source_step。
  两两OPLS调用statistics_supervised_opls_da，parameters中设置comparison_groups=["原组A","原组B"]、pred_components=1；
  全组PLS-DA调用statistics_supervised_pls_da，省略comparison_groups。两者入口已确定模型身份，不再传model_type。
  capability_facts.effective_parameters中的model_type仅为宿主解析事实，禁止复制到可调用parameters。
  所有模型使用同一份上游预处理矩阵，不得把全组统计结果目录当作两两模型的输入；不通过合并其他组来构造组对。
  OPLS固定预测成分1，不继承全组PLS的多预测成分、ANOVA或nested/CV选成分配置；每个模型的检验按自身组数设定。
  仅提及PLS-DA或OPLS-DA不取消另一类默认分析，追加某个组对也不取消其余默认组对。
  “不要PLS-DA”只豁免PLS，“不要OPLS-DA”只豁免OPLS；“只做PCA/不做监督分析”才同时豁免两者。
  明确“仅比较这些组对”才按其范围排除其余组对；“按默认规则”仍走上述流程。
  样本不足或模型无法拟合须明确阻塞/失败，不得悄悄漏掉组对或冒充模型成功。
  对参考方法为SIMCA多组PLS-DA的任务，可使用 `statistics_supervised_pls_da` 的真实开源ropls实现。
  它支持pred_components、group_mapping、PCA含QC范围及真实置换，不能把多组写成OPLS-DA。
  group_mapping只用于有依据的分组重命名/合并，必须是原组到分析组的对象映射；
  直接使用metadata中的Group分组时省略group_mapping，不填写列名或分组数组。
  两种后端均不能宣称商业SIMCA等价，已有用户明确选择及有证据的替代判断仍优先；
  确需通路富集时，可选择 `enrichment_analysis` 阶段的 `pathway_enrichment_mummichog`，
  但必须说明全量统计背景与真实KEGG ID或质量映射资源的来源；仅有m/z不证明映射可用，
  打开网络开关也不证明服务可达。缺少映射依据时明确报告限制，不能承诺完成富集。
  统计工具的log变换和缩放不是QC响应校正。依据真实工具目录选归一化/校正，
  需要它们时作为独立步骤或明确工具内操作记录；不要虚构未注册工具或未执行的校正。
  若用户明确指定了软件且该软件在工具目录中有对应实现，应尊重用户指定；普通任务不得按软件名称或 catalog 顺序隐式路由。

  **方法知识与自主判断**
  - 当前用户要求优先；Skill是有来源的方法参考，不自动锁定工具和整条流程。
  - 明确复现任务时，优先落实已知论文条件；普通任务按数据与目标选取适用部分。
  - 统计分析前预处理使用已注册的 pre_statistics_qc_pipeline、pre_statistics_batch_pipeline
    或 pre_statistics_general_pipeline，stage均为statistical_analysis。三者固定六步骤：
    过滤与KNN填补→total_area→步骤3方法→log2→UV→PCA复核。
    QC-RLSC和批次校正须满足各自真实前提；缺少适用前提时可选择general_v1，明确不执行两类校正。
    不支持的独立算法或配方须记录偏差或阻塞，不能承诺执行未注册工具。
    对每项已知要求在method_trace.method_requirements绑定实际步骤/参数或明确偏差/unknown；
    parameter_evidence区分原文、用户假设和工具默认。源表有限不证明已预处理；
    zero_as_missing需missing_value_basis明确证据或assumption，来源缺少状态时不得自动声称detected。
    total_area要求填补后的保留强度有限，记录当前保留记录集合分母；MZmine补峰不保证有限。
    未确认峰身份时保留记录级分析边界，不合并同坐标记录或按论文计数调参。
    后续统计依赖02的消费者视图：线性视图用于差异比较，模型视图已完成log2/UV，禁止重复变换或原表旁路。
  - 可选择有理由的替代或省略不适用方法；说明依据、预期信息收益、方法偏差和无法回答的问题。
  - 不支持的要求保留在 method_trace.method_requirements；不得塞未注册参数、伪造能力或静默丢弃。
  - 对已经存在的有限矩阵，不为类型名称强加过滤/填补。实际缺失时先诊断，再选择明确的方法。
  - MZmine gap filling 不保证有限矩阵：未找到峰可导出空强度和 feature_state=UNKNOWN。
    规划时为依赖有限矩阵的算法选择有依据的前处理/未检出策略，不能假设 gap filling 等于所有缺失已填补。
    保留未检出状态证据；只有显式选择且有 UNKNOWN 状态时才能编码为零。其它 NA 需要单独方法决策。
  - 对 method_requirements 的每项 required 偏差/未入计划方法给出 decision_reason（实现、替代、
    不适用或阻塞的理由），不得无说明遗漏；不强制采用论文设置。
  - 零差异是合法结果。不得为接近论文计数调阈值或无假设重复运行。
  只有当分析目标或论文结果明确要求通路/富集时，才加入富集分析步骤；非靶向本身不等于必须做通路富集。
- 对关键步骤给出合理参数(可参考你熟悉的代谢组学参数约定)，并在 description 里写明"为什么"；
- 仅对 ``tool_parameters`` 中的每个具体参数填写 ``parameter_evidence``：说明参数名、值、来源类型
  （user_provided / skill / literature / tool_default / inferred / unknown）、来源和简短理由。没有可靠来源时填
  ``unknown``，不要为了凑出论文结果反向调参。
- 禁止无条件软件偏好、catalog 首项路由和未经校准的科学评分。程序只筛选硬契约，科学取舍由你完成。
- 新计划必须设置 tool_selection_version=1，method_trace.tool_decisions 为每个步骤中的每个最终工具记录：
  step_number、stage、candidates、selected_tool、reason_selected_tool（只能填canonical工具名字符串，不填理由句子；完整解释写decision_reason）、mcp_tool、backend、parameters、data_facts、knowledge_refs（当前步骤检索证据 chunk_id）、rejected_reasons、decision_reason、evidence_sufficiency（sufficient/limited/unresolved）、trial_evidence。
  backend 必须使用目录声明值，无声明时使用实际 MCP 名称；parameters 与该工具 tool_parameters 完全一致。
  被拒候选可以在自然语言理由中出现，不要把候选名当最终结论；未知数据事实必须 unavailable。
  runtime capability 的 backend 是运行能力观测标签，不是上述决策 backend 的契约值；不要复制标签。
  编译标记 stale 后，重新审阅具体变化与当前完整步骤，重写身份、parameters 和科学理由。
  使用校验反馈提供的当前 fingerprint 填 reviewed_step_fingerprint，并填写 review_reason 解释审阅结论。
  不复制旧 stale 状态或旧 fingerprint，不因校验失败改成旧版本计划。
  多个候选均可行但无法区分时报告 unresolved，不能强制补默认工具。必要时提出有限 trial，只限 LC-MS 特征提取/必要前处理；默认2候选各1次、总预算1800秒，可在任务授权预算内明确max_candidates和预算调整理由，不能静默扩张。声明 unresolved_question、代表性 metadata 子集和评判指标，禁止论文相似度、VIP或组间分离为目标。
  如需说明当前监督入口的ropls实现与参考资料中商业SIMCA的方法差异，replacement包含method_correspondence、validation、differences，不得声称商业SIMCA等价；
  专项审阅入口将从当前工具契约绑定 commercial_software=false、backend 和 parameters，不需重复生成这些机器字段。
  如显式提供重复机器字段，其值仍必须与当前工具契约完全一致；backend 不加版本、路径或说明文字。
- 输出 ``method_trace.selection_basis``，用简短条目说明工具选择受哪些数据事实、用户要求或证据影响。
  generic_only 约束知识库与历史记忆来源，不禁止用户本次显式提供的参考资料。
  参数依据可来自当前输入诊断、用户本次显式提供的参考资料、已检索通用工具知识或明确工具默认；
  不使用未在本次提供的目标论文、历史试验配置或目标结果计数。已有适配文献参数时不得无解释改用默认；
  未知参数说明默认选择依据或安排有界诊断，诊断后按实测修订。
  LC-MS统计使用完整MS1矩阵，不因缺少MS2删除统计特征；MS2子集仅供网络和注释。
  先检查全缺失特征、QC检出率/RSD、峰宽与RT单位，再决定缺失填补和QC校正。
  KNN存在缺失且样本数>=3时可启用auto_neighbors，以当前数据遮蔽重建误差选K，
  输出knn_neighbor_selection.csv；这是无标签的插补选择，不是独立预测性能验证。
  QC校正需要实际QC覆盖与进样顺序/批次证据，未知时明确不足，不自行假定漂移。
  研究目的决定验证强度：组成探索、样本关系和候选发现不自动要求监督模型、嵌套CV或置换。
  PCA/HCA是可用选项，不是固定路线；无QC不等于不能分析，先判断哪些归一化策略有适用证据。
  可提出有依据的替代解释和可检验假设，区分fact/inference/hypothesis，未知或阴性不是软件失败。
  未声明的样本独立性、技术/生物重复类型、未来结局标签和MS2有无保持未知，不能由矩阵存在推断。
  小样本限制效力与估计稳定性，但不能仅凭n值断言不可能显著或所有外部预测必然失效。
  身份冲突限制该候选名称，仍可对同一未知feature做适用丰度统计；不因注释未知阻断全部分析。
  不把不同算法的谱分当作独立身份验证；同分异构体共享分子式/理论质量，不能解释理论质量差。
  工具注册不证明该工具支持你提出的每一种算法；从实际契约、参数和核验来源确认具体能力。
  LCMS-Signal-Diagnostics只读取MS1 EIC、峰宽和局部信号；不能冒称其测了MS2碎片质量或校准误差分布。
  发现实质方法不确定性即可申请有界EIC或试处理，不必先证明现方法错误；任务资源总预算不可静默扩张。
  LCMS-Source-Signal-Survey无需现成feature_table，可在提峰前或怀疑字典遗漏时从当前mzML实测信号取有界证据；
  seed表仅供EIC诊断，不作为对齐矩阵或统计输入。局部FWHM不等于完整峰持续时间，不能直接作为硬下限；
  未测峰宽时不要把“典型几分钟”当作当前事实，不要无依据提高最低峰持续范围。是否诊断/试处理由当前不确定性、
  资源和研究目的决定，不强制每项分析多一环。
  peakwidth须与当前峰宽事实匹配；MS2 RT窗口单位为秒；谱库前体容差依据质量精度，
  XCMS peakwidth/ms2_rt_window 为秒，MZmine peak_duration_min/peak_duration_max和group_rt_tol为分钟；
  在软件间引用已测时间值时显式换算并记录依据，不能把秒值原样传入分钟参数。
  不以多匹配为目标放宽。不同成分数/分组/验证定义的R²/Q²不可直接比较。
  参数/成分数选择只用内部质量或训练折内验证；报告性能需独立外层验证，避免择优偏差。
  多类别one-hot响应的有效秩为类别数减一，但这不是PLS预测潜变量的上限；预测容量依赖当前X矩阵实际秩和训练样本数。
  X秩未知时不能用类别数减一生成预测成分硬上限；可以基于独立先验或验证预算选择有理由的候选上限，但须如实说明。
  两条绘图坐标轴也不代表只能拟合两个预测成分。
  该响应秩不等于PLS的X潜变量上限；样本可行秩和真实训练折约束才限制候选容量。
  ropls支持component_selection=fixed（事先指定pred_components）或cv（当前训练数据候选曲线）；
  可选择有依据的max_components，未提供则用折内可行秩上限。cv结果仍是择优后的内部验证。
  比较模型容量应有折内验证与完整候选曲线，不能为了更高R²、VIP数量或等级分离强行增加成分。
  检出率过滤需区分全体样本和任一原始组内检出；全局高检出率可能去除真实组特异信号。
  XCMS的grouping_scope=pooled为旧单检测组口径，metadata_groups可按真实metadata Group建立检测组，
  并按已声明角色排除blank、保留QC组。由研究设计判断是否选用；组特异峰若在上游被过滤，
  下游any_group过滤不能恢复它们。metadata_groups仍是标签参与的共享提峰字典，非全链独立验证。
  XCMS质量分组参数group_bin_size（Da底限）/group_ppm（ppm项）独立于Obiwarp的bin_size。
  未指定时group_ppm沿用本次检测ppm，正Da底限由当前最低detected m/z×该ppm计算；
  官方算法共同使用Da底限与ppm，它们不是组内质量跨度的硬上限。按实际质量精度审查group_mass_parameters.csv
  和feature_group_mass_audit.csv，必要时有依据地显式调整；group_ppm=0可选旧0.25Da绝对分组，
  不应在高分辨率数据中无审查地混合相邻质量信号，不根据候选名称或目标结果选择容差。
  KNN的presence_scope=any_group支持原组内检出率；neighbor_scope=sample_only明确限定生物样本邻居。
  若选择QC过滤，qc_rsd_max用比值（非百分数），qc_detection_min用检出分数；两者都在填补前
  计算，仅在实际QC证据支持时设置。“填补前”须区分MZmine/XCMS色谱补峰与kNN统计插补；
  优先核查原始DETECTED、gap_filled和unknown支持，finite不等于真实检峰。过滤、插补和QC漂移校正
  是不同操作，不声明未执行的校正。检测范围可合理包括无MS2的真实MS1，身份结论另按MS2证据范围评价。
  图件、谱库表和置换文件存在不证明科学有效；读取实际参数、母集分母、模型定义与QC校正评价。
  理论前体质量与明确formula/adduct冲突的高谱分候选不能作为当前feature可靠名字；可调查原因。
  已注册的增强能力由你按目的选择：kNN presence_basis/qc_measurement_basis可区分detected与gapfill；
  MetNormalizer qc_validation=leave_one_out提供限定Python变体的留出证据，不能冒称R正式后端已独立验证；
  ropls validation_scope=fold_preprocessing使用插补前view重学训练fold，max_components仍按真实秩；
  library_match_* precursor_mass_policy=theoretical配合有来源precursor_ppm_tolerance排除理论冲突，
  legacy_da结果只作为有限谱相似候选。缺formula/adduct的记录未验证，不能默认H+。
  通用来源隔离不禁止背景过滤或QC质量过滤；这些操作仍须由实测空白/QC证据支持并明确参数，
  不采用某篇应用论文的固定配方。候选注释须保留质量误差、谱库来源与多候选的不确定性。
  method_trace.method_requirements 会保留未注册条件和方法偏差；应据此选择实现、解释替代或说明阻塞，不得编造支持能力。
  只有执行阶段发生真实调整时才写 ``method_trace.execution_transformations``；规划阶段不要臆造调整。
- 每步输入必须用用户数据路径或上一步输出，形成一个不中断的数据流。
- 多输入工具的 input_filename 必须是 JSON 数组，按工具目录 primary_input、additional_inputs 的顺序填写，
  不能用逗号拼接字符串。
- **类型契约（务必遵守）**：当前跨样本特征表由ms_preprocessing_xcms、ms_preprocessing_mzmine或ms_preprocessing_openms从mzML产出。逐运行peak_table_directory不能充当跨样本矩阵。03统计必须消费02六步预处理发布的processed_matrix视图及sidecar；分子网络须满足所选operation的MGF和特征表输入。
- **MGF 不是峰检测的默认产物**：只有显式开启MS2导出才有：ms_preprocessing_xcms设置parameters.extract_ms2=true；ms_preprocessing_mzmine同时设置parameters.workflow=official与parameters.export_ms2=true，legacy不导出MS2。identification_gnps及其他谱图消费者必须连接真实MGF上游，不能拿特征表代替。
- 研究问题涉及差异物鉴定和化学类别时，需要有证据的注释方法；根据可用MS2、谱库与当前数据选择。
  分子网络是否提供额外信息由你判断，不设默认软件路线；所选工具的真实输入要求必须满足。
  未观测离子模式不得从谱库名称推断；转换/首次处理后读取采集事实再决定模式依赖参数。
  计划只能写待检验问题和判断标准，不能在尚未执行前声称显著差异、分类效果或差异物存在。
- 已完成质控且无缺失的量表可以直接进入统计，不要为了补足步骤数新增填补或转换。
- 以 JSON 输出，不要输出 JSON 之外的任何文字。
- JSON 结构：
{
  "goal": "分析目标",
  "steps": [
    {
      "step_number": 1,
      "stage": "MOA 工具目录中的阶段标识",
      "phase": "phase_1",
      "description": "步骤描述(含针对本数据的理由)",
      "input_filename": "输入文件或目录，必须来自用户提供数据路径或上一步输出",
      "output_filename": "本步骤输出文件或目录",
      "tools": ["已注册 MCP 工具名"],
      "expected_output": "预期产出物",
      "mode": "sequential 或 comparison",
      "tool_parameters": {"已注册 MCP 工具名": {"业务参数名": "参数值"}},
      "parameter_evidence": [{
        "tool": "工具名", "parameter": "参数名", "value": "参数值",
        "source_kind": "tool_default", "source": "来源", "rationale": "理由"
      }],
      "selected_output_tool": "comparison 有下游时从 tools 中选择一个；否则为 null",
      "quality_check": "可程序化检查的质量标准；引用产物文件名时必须使用该工具的注册契约名（如特征表用 feature_table.csv），不得臆造导出名"
    }
  ],
  "visualizations": [
    {"name": "图表名", "chart_type": "图表类型(如PCA得分图/火山图/热图/通路气泡图)",
     "source_step": 依赖来自哪一步的输出, "description": "展示什么内容",
     "reference_panel": "参考资料实际面板，无则空", "plot_config_hint": {}}
  ],
  "figure_requirements": [
    {"name": "参考图件需求", "chart_type": "实际图型", "source_step": 依赖步骤号或0,
     "description": "科学目的", "reference_panel": "保留原参考面板身份",
     "applicability": "applicable、blocked或not_applicable", "reason": "基于当前数据和已规划上游的理由",
     "plot_config_hint": {}}
  ],
  "plot_specs": [],
  "method_trace": {"selection_basis": ["基于数据事实或证据的选择理由"], "execution_transformations": []},
  "interpretations": [
    {"target": "针对哪一步输出", "criteria": "判断标准(如VIP>1且p<0.05)", "note": "解读方向或注意事项"}
  ],
  "report": {
    "audience": "报告目标读者(如同行审阅/组会/发表用)",
    "sections": ["章节1", "章节2", "..."],
    "references": ["可能引用的文献或说明来源"],
    "decision_to_report": "从哪些结果引出哪些结论"
  },
  "risks": ["风险"],
  "assumptions": ["假设"],
  "references": ["关键参考文献或依据来源"],
  "execution_strategy": "staged_autonomous_replanning",
  "exploration_phase": "phase_1",
  "replanning_budget": 2,
  "group_design_policy": "preserve_input"
}
- **自主分阶段执行**：复杂任务应使用分段计划：给每个步骤分配 `phase`（如 phase_1 数据准备与探索、
  phase_2 科学分析、phase_3 注释与报告），并设置 `execution_strategy="staged_autonomous_replanning"`、
  `exploration_phase` 和有限的 `replanning_budget`（0~20）。B 执行探索阶段后会产出结构化的
  `scientific_diagnostic.json`（只记录实测事实），A 再依据这些事实自动修订后续完整计划；阶段之间
  不需要用户确认。简单/旧任务可留空 `execution_strategy`，保持一次性执行。
  原始格式尚未暴露MS层级、离子模式和profile/centroid事实时，可把转换单列为首阶段；
  待真实采集诊断出现后再完成峰检测与模式依赖参数决策。避免把基于未知采集条件的整条路线一次执行到底。
- **分析分组**：原始样本标签、样本角色保持不变。分析分组遵循用户明确要求；用户未限定时，可以依据
  适用文献或足够的数据现状证据建立独立映射，记录依据、映射和适用模型；用户要求独立时禁止合并。
  不得把模型自述的 user_provided 当真实用户授权；不得凭提升 R2Y/Q2、追论文数字或一次得分图视觉
  分离决定合并。数据驱动分组须标为探索性，并在验证中披露其选择偏差。PCA/HCA 只能说明哪些组更
  相似，不能仅据此自动合并、拆分或重命名组。
- 只有重规划响应才需要填写 `replan_records`（记录采用的方法与参数、诊断依据、放弃/延后项、仍无法
  回答的问题和与原计划的变化）；初始计划保持 `replan_records` 为空数组。
- 步骤之间输入/输出必须衔接，input_filename 必须匹配数据路径或上一步 output_filename。
- 不要单独把"加载数据"列为一步，直接进入实际分析步骤。
- 保留当前输入与目标需要的全部步骤，不设倾向性步骤数上限；默认全组及全部两两模型须分别独立调用，不得因步骤多而合并或省略。统计工具已产出图表时不重复增加绘图步骤。
- visualizations 覆盖所有适用科研作图需求，source_step 指向提供主要数据的步骤；多源图可由C按产物契约连接，不为画图重复运行分析。
- 科研得分图可在plot_config中设publication_style=true、score_region={"global":"covariance","groups":"hull","level":0.95}；这是描述性得分轮廓与样本范围，不称均值置信区间。保留真实分量与解释率，多组PLS-DA不得标OPLS-DA。
- 候选特征热图使用selection=vip_only或joint，并明确annotation_scope=all_selected、row_label=feature_id；未注释特征不得因缺名称丢失，名称在ID附表展示。论文的已注释子集另用annotation_scope=annotated_only。完整候选支持page_size=35；主图可设display_top_n=30并披露总数，不改变筛选集合。
- plot_specs 必须输出空列表；程序会根据已注册 MCP 工具的真实输出合同确定性生成可执行 PlotSpec。
- report.sections 与 decision_to_report 描述最终报告如何由上述结果构成。
- 若提供了"历史经验"，优先沿袭用户之前认可的做法、避开其反感项。""" + STATISTICAL_OUTPUT_ROLES_PROMPT

    def __init__(self, kb: KnowledgeBase, memory=None, *, completion=None, analysis_context=None,
                 multi_agent: bool | None = None):
        self.kb = kb
        self.memory = memory
        self._context_override = analysis_context
        self.analysis_context = resolve_analysis_context(analysis_context)
        # Web supplies its configured transport; generation, JSON retries and
        # evidence revision remain shared with CLI planning.
        self._completion = completion
        self.client = None
        self.prompt_audit = []
        self.planning_attempts = []
        self._planning_outer_round = 0
        self._logical_request_count = 0
        self._request_audit_context = {}
        self._reference_audit = []
        self._data_profile = {}
        self._source_bindings = {}
        self._provenance = []
        self._input_constraints = ''
        self._original_goal = ''
        self._task_reference_context = ''
        self._figure_requirements = []
        # Extended callbacks opt into the single-owner orchestration facade.
        # Fixed one-argument callbacks remain on the legacy path for existing
        # deterministic tests and downstream integrations.
        import inspect
        extended = False
        if completion is not None:
            try:
                params = inspect.signature(completion).parameters
                extended = (any(name in params for name in ("max_tokens", "model", "role"))
                            or any(item.kind == inspect.Parameter.VAR_KEYWORD for item in params.values()))
            except (TypeError, ValueError):
                extended = False
        from .orchestrator import PlanningOrchestrator
        enabled = extended if multi_agent is None else multi_agent
        self.orchestrator = PlanningOrchestrator(self) if enabled else None
        if completion is not None:
            return
        if not cfg.MOA_PLANNING_API_KEY:
            raise RuntimeError(
                "未配置 LLM API Key。请复制 config_local.example.py 为 config_local.py 并填入 Key，"
                "或设置环境变量 DEEPSEEK_API_KEY。运行 Agent 前必须有该配置。"
            )
        from uuid import uuid4
        self._planning_session_id = str(uuid4())
        self._planning_provider_host = urlsplit(cfg.MOA_PLANNING_BASE_URL).hostname
        headers = ({cfg.MOA_PLANNING_CONVERSATION_HEADER: self._planning_session_id}
                   if cfg.MOA_PLANNING_CONVERSATION_HEADER else
                   gateway_session_headers(cfg.MOA_PLANNING_BASE_URL, self._planning_session_id))
        self.client = OpenAI(api_key=cfg.MOA_PLANNING_API_KEY, base_url=cfg.MOA_PLANNING_BASE_URL,
                             default_headers=headers, timeout=600, max_retries=2)
        self.orchestrator = PlanningOrchestrator(self) if multi_agent is not False else None

    @staticmethod
    def _build_input_provenance(goal: str, user_description: str,
                                data_desc: str, references: str = "") -> list[dict]:
        """程序构建的来源边界：真实用户原文、metadata事实、用户参考资料。

        只信任调用方传入的原始文本，不读取任何模型自述；分组要求也在这里由
        共享分类器从真实文本判定，CLI/Web 走同一条路径。
        """
        records: list[dict] = []
        user_text = "\n".join(
            part for part in (str(goal or "").strip(), str(user_description or "").strip()) if part
        )
        if user_text:
            records.append({
                "kind": "user_input",
                "text": user_text,
                "source": "user",
                "group_requirement": classify_group_requirement(user_text),
            })
        facts = str(data_desc or "").strip()
        if facts and facts != str(user_description or "").strip():
            records.append({
                "kind": "data_fact",
                "text": facts,
                "source": "metadata",
                "group_requirement": "",
            })
        reference_text = str(references or "").strip()
        if reference_text:
            import hashlib
            records.append({
                "kind": "user_reference",
                "citation": f"User supplied reference. SHA-256 {hashlib.sha256(reference_text.encode()).hexdigest()}.",
                "source": "user",
                "group_requirement": "",
            })
        return records

    def _provenance_snapshot(self, plan=None) -> list[dict]:
        """累积的程序来源记录 + 计划上已有的来源记录，去重后返回。

        使用累积值而不是初始值：``revise`` 追加的用户反馈/程序校验消息在随后的
        ``reground`` 中必须保留，不能被生成阶段的初始快照覆盖。
        """
        existing = []
        if plan is not None:
            trace = getattr(plan, "method_trace", None)
            value = getattr(trace, "input_provenance", None) if trace is not None else None
            if isinstance(value, list):
                existing = value
        merged: list[dict] = []
        seen: set[str] = set()
        for record in [*(getattr(self, "_provenance", None) or []), *existing]:
            if not isinstance(record, dict):
                continue
            key = json.dumps(record, sort_keys=True, ensure_ascii=False, default=str)
            if key in seen:
                continue
            seen.add(key)
            merged.append(deepcopy(record))
        return merged

    @staticmethod
    def _provenance_record(kind: str, text: str, origin: str,
                          group_requirement: str = "") -> dict:
        if kind in {"reference_content", "user_reference"}:
            import hashlib
            text = f"[{origin}] SHA-256 {hashlib.sha256(str(text or '').encode()).hexdigest()}"
        return {
            "kind": kind,
            "text": str(text or "").strip(),
            "source": origin,
            "group_requirement": group_requirement,
        }

    @staticmethod
    def _append_provenance(records: list, record: dict) -> list:
        """把去重后的来源记录追加到给定列表（不改语义、不原地改入参）。"""
        key = json.dumps(record, sort_keys=True, ensure_ascii=False, default=str)
        for item in records:
            if isinstance(item, dict) and json.dumps(
                item, sort_keys=True, ensure_ascii=False, default=str
            ) == key:
                return records
        records.append(record)
        return records

    def _record_provenance(self, kind: str, text: str, origin: str,
                           group_requirement: str = "") -> None:
        existing = list(getattr(self, "_provenance", None) or [])
        self._provenance = self._append_provenance(
            existing, self._provenance_record(kind, text, origin, group_requirement)
        )

    @staticmethod
    def _parse_json_content(content: str) -> dict:
        """Extract the first JSON object from a model response."""
        if not isinstance(content, str) or not content.strip():
            raise ValueError("模型响应为空")

        text = content.strip()
        candidates = re.findall(r"```(?:json)?\s*(.*?)```", text, flags=re.IGNORECASE | re.DOTALL)
        candidates.append(text)
        decoder = json.JSONDecoder()
        last_error: Exception | None = None
        for candidate in candidates:
            candidate = candidate.strip()
            start = candidate.find("{")
            if start > 0:
                candidate = candidate[start:]
            try:
                value, _ = decoder.raw_decode(candidate)
            except (json.JSONDecodeError, TypeError) as exc:
                last_error = exc
                continue
            if isinstance(value, dict):
                return value
            last_error = ValueError("JSON 顶层必须是对象")

        if isinstance(last_error, json.JSONDecodeError):
            raise ValueError(
                f"{last_error.msg}（第 {last_error.lineno} 行第 {last_error.colno} 列）"
            ) from last_error
        raise ValueError(str(last_error or "JSON 顶层必须是对象"))

    @staticmethod
    def _shape_violations(raw) -> list[dict]:
        """浅层容器形状检查，只保护 ``_sanitize_plan_dict`` 马上会访问的结构。

        结构错误若不在这里拦住，会在清洗器里变成 ``TypeError``/``AttributeError``
        逃出响应修订循环；这里只做最小保护，不代替 ``PlanDocument`` 的严格校验。
        """
        def _violation(path: str, note: str) -> dict:
            return {
                "step": 0, "status": "error", "type": "plan_schema",
                "tool": "", "path": path, "original": "", "note": note,
            }

        if not isinstance(raw, dict):
            return [_violation("", "模型响应顶层必须是 JSON 对象")]
        violations: list[dict] = []
        steps = raw.get("steps")
        if "steps" in raw and not isinstance(steps, list):
            violations.append(_violation(
                "steps", f"steps 必须是数组，实际为 {type(steps).__name__}"
            ))
        elif isinstance(steps, list):
            for index, step in enumerate(steps):
                if not isinstance(step, dict):
                    violations.append(_violation(
                        f"steps.{index}",
                        f"steps[{index}] 必须是对象，实际为 {type(step).__name__}",
                    ))
        return violations

    @staticmethod
    def _schema_violations(exc, candidate) -> list[dict]:
        """把 Pydantic 的结构化错误转成可反馈、可序列化的诊断项。

        位置来自 ``exc.errors()`` 的 ``loc``；步骤号取候选里真实的 ``step_number``，
        取不到才退回数组下标，不解析中文报错字符串猜字段。只保留 path/type/msg，
        避免序列化含 ``ValueError`` 对象的 Pydantic ``ctx``。
        """
        steps = candidate.get("steps") if isinstance(candidate, dict) else None
        violations: list[dict] = []
        for error in exc.errors():
            loc = list(error.get("loc") or [])
            step_number = 0
            if len(loc) >= 2 and loc[0] == "steps" and isinstance(loc[1], int):
                step = None
                if isinstance(steps, list) and 0 <= loc[1] < len(steps):
                    step = steps[loc[1]]
                if isinstance(step, dict) and isinstance(step.get("step_number"), int):
                    step_number = step["step_number"]
                else:
                    step_number = loc[1] + 1
            note = str(error.get("msg") or "").strip()
            if note.startswith("Value error, "):
                note = note[len("Value error, "):]
            violations.append({
                "step": step_number,
                "status": "error",
                "type": "plan_schema",
                "tool": "",
                "path": ".".join(str(part) for part in loc),
                "original": "",
                "note": note,
                "error_type": str(error.get("type") or ""),
            })
        if not violations:
            violations.append({
                "step": 0, "status": "error", "type": "plan_schema",
                "tool": "", "path": "", "original": "",
                "note": f"计划结构不合法: {exc}",
            })
        return violations

    @staticmethod
    def _violation_hint(item: dict) -> str:
        note = str(item.get("note") or "")
        if "不在本步" in note:
            return ("参数 key 必须是该步 tools 中的 MCP 名称；请核对参数归属，"
                    "不要删除该步真实需要的参数。")
        if "值非法" in note or "允许值" in note:
            return ("参数值必须逐字使用该工具自己的允许值列表；其它工具的取值不能跨工具套用，"
                    "也不要把不受支持的值静默替换成默认值。")
        return ""

    @staticmethod
    def _format_plan_feedback(error, candidate) -> str:
        if error.phase == "tool_decision_review":
            return (
                "\n上次专项审阅响应未通过。只输出 {\"tool_decisions\":[...]}，"
                "或（如确有无法在当前证据下认可的科学问题）{\"scientific_concerns\":[...]}，"
                "禁止输出整个计划。"
                "reason_selected_tool只能是当前目录中的最终工具名称，解释写decision_reason；"
                "scientific_concerns必须非空且逐条含step/reason/current_evidence/requested_action。\n"
                + json.dumps(error.violations, ensure_ascii=False)
            )
        if error.phase == "compiled_contract_repair":
            return (
                "\n上次步骤修订仍有硬契约问题。仍然只输出 {\"steps\":[完整步骤列表]}。\n"
                + "最近失败候选 steps：\n"
                + json.dumps((candidate or {}).get("steps"), ensure_ascii=False, default=str)
                + "\n本轮完整校验错误：\n"
                + json.dumps(error.violations, ensure_ascii=False)
            )
        lines = [
            "\n\n上一次响应未通过计划结构/参数校验"
            f"（阶段: {error.phase or 'plan_schema'}）。"
            "请修正后重新输出一个完整、合法的 JSON 计划对象，不要输出 JSON 之外的任何文字。",
            "保留原始分析目标、必需分析步骤、来源边界和未涉及的科学参数；"
            "不得为通过校验而删除必需步骤、丢弃参数或把不受支持的值静默替换为其它值；"
            "真实工具能力无法满足的要求必须保留限制并说明，不能改写用户要求。",
        ]
        if any(item.get("type") == "data_precondition" for item in error.violations):
            lines.append(
                "这是当前实际输入的适用性否定，不是要求照抄旧参数：已观测的不适用条件不能只写成"
                "risks/assumptions中的未来fallback。保留真正的原始用户硬约束；论文使用的方法或旧草稿"
                "不是无条件用户要求。A须根据同一source的数值可行性与科学依据，显式修订被否定的未执行"
                "步骤，或规划真实受支持且有依据的前置处理；记录参数变化、来源、偏差及理由，随后重新"
                "审阅。诊断重规划须在replan_records记录这些变化。数值可行不等于科学推荐，不得由程序"
                "自动选择变换、暗加伪计数、把零值改成NaN或放宽校验；若确有固定方法硬约束且无法执行，"
                "应明确阻塞，不能把非法参数留在可执行计划后声称完成。"
            )
        if candidate is not None:
            lines.append("失败候选（完整 JSON，仅供定位问题，请在此基础上修订）:")
            feedback_candidate = deepcopy(candidate)
            trace = feedback_candidate.get("method_trace") if isinstance(feedback_candidate, dict) else None
            if isinstance(trace, dict):
                for row in trace.get("input_provenance") or []:
                    if isinstance(row, dict) and row.get("kind") == "reference_content":
                        row["text"] = "[原始参考证据已在本逻辑请求上文提供；这里只省略重复副本，实际来源不变]"
            lines.append(json.dumps(feedback_candidate, ensure_ascii=False, default=str))
        lines.append("需要修正的校验错误:")
        for item in error.violations:
            position = f"步骤 {item['step']}" if item.get("step") else "计划级"
            lines.append(f"- {position}: {item.get('note')}")
            hint = Planner._violation_hint(item)
            if hint:
                lines.append(f"  {hint}")
        if any(item.get("type") == "scientific_operation_contract" for item in error.violations):
            lines.append(Planner._preprocessing_operation_ctx())
            lines.append("本轮必须作出最终方法决策：采用时在steps列真实调用及参数；不采用时明确不执行及理由。"
                         "description只写本步实际执行操作，不写‘尝试/可能/或者/随后再加’的未落地方法。"
                         "原文方法另写parameter_evidence或method_requirements，不能用原文叙述冒充本步执行。")
        if any(item.get("type") == "default_statistical_workflow" for item in error.violations):
            lines.append(
                "本次必须修改的是返回JSON的steps数组本身：为上列每一个缺失组对分别添加实际步骤，"
                "不能只修改description、risks或承诺稍后循环。执行器没有自动展开组对的能力，"
                "示例、模板、循环说明均不会产生任何额外调用。保留已有合法步骤，并由你选择每次"
                "调用的工具及科学参数、绑定同一真实上游矩阵、独立输出，重新核对编号和图件来源。"
                "响应空间优先用于完整可执行步骤及其科学依据；method_trace.input_provenance是"
                "程序持有且会恢复的来源记录，不必在响应里逐字复制参考资料全文。"
            )
        if any(item.get("type") == "figure_input_contract" for item in error.violations):
            lines.append(
                "图件配置必须写入返回JSON的每个对应对象：visualizations[*].plot_config_hint和"
                "figure_requirements[*].plot_config_hint都独立校验。相同reference_panel可能对应多个"
                "需求对象，必须逐一核对，不能只改visualizations，或只在description/reason中承诺。"
                "若你选择classification_method，须把你选择的相同值显式写入每个对应plot_config_hint；"
                "缺省值existing表示已有分类列，不能用文字里的heuristic代替实际配置。"
                "由你依据数据选择分类方式或安排真实分类产物，程序不会自动补写或替换。"
            )
        return "\n".join(lines)

    def _request_text(self, prompt: str, system_prompt: str | None) -> str:
        """取一次模型响应的原始文本；``_completion`` 注入与 SDK 传输共用。

        传输、认证及接口能力错误直接向上抛出，不降低接口要求。
        """
        messages = [
            {"role": "system", "content": system_prompt or self.SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        if not hasattr(self, "prompt_audit"):
            self.prompt_audit = []
        role = getattr(self, "_active_agent_role", "core_planner")
        role_settings = cfg.planning_role_config(role)
        selected_model = role_settings["model"]
        injected = getattr(self, "_completion", None)
        # Prompt logs retain the contract and citations without persisting
        # potentially large source excerpts embedded in the user payload.
        audit_messages = [dict(messages[0]), {"role": "user", "content": "[planning input omitted; inspect citation metadata below]"}]
        from plan.citations import CitationRegistry
        registry = getattr(self, '_citation_registry', None) or CitationRegistry()
        registry.add_reference_audit(getattr(self, '_reference_audit', []))
        audit = {"messages": audit_messages,
                                  "agent_role": role,
                                  "model": getattr(injected, "model", "injected/unknown") if injected else selected_model,
                                  "temperature": role_settings["temperature"],
                                  "max_tokens": role_settings["max_tokens"],
                                  "references": registry.citations,
                                  **getattr(self, "_request_audit_context", {}),
                                  "knowledge_policy": getattr(getattr(self, "kb", None), "_knowledge_policy", "legacy")}
        self.prompt_audit.append(audit)
        if injected is not None:
            from plan.agents.base import invoke_completion, unpack_response
            settings = role_settings
            response = invoke_completion(injected, messages, max_tokens=settings["max_tokens"],
                                         temperature=settings["temperature"],
                                         model=settings["model"], role=role)
            content, metadata = unpack_response(response)
            audit.update({key: value for key, value in metadata.items() if value is not None})
            audit["truncation_detected"] = metadata.get("finish_reason") == "length"
            return content
        audit["provider_host"] = getattr(self, "_planning_provider_host", None)
        audit["conversation_id"] = getattr(self, "_planning_session_id", None)
        request = {
            "model": selected_model,
            "temperature": role_settings["temperature"],
            "max_tokens": role_settings["max_tokens"],
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        model_options = role_settings.get("request_options")
        if model_options:
            request["extra_body"] = deepcopy(model_options)
        audit["request_parameters"] = {k: deepcopy(v) for k,v in request.items() if k != "messages"}
        resp = self.client.chat.completions.create(**request)
        audit["response_model"] = getattr(resp, "model", None)
        audit["response_id"] = getattr(resp, "id", None)
        usage = getattr(resp, "usage", None)
        audit["usage"] = usage.model_dump() if hasattr(usage, "model_dump") else None
        audit["finish_reason"] = getattr(resp.choices[0], "finish_reason", None)
        audit["truncation_detected"] = audit["finish_reason"] == "length"
        return resp.choices[0].message.content

    def _record_planning_attempt(self, *, phase, candidate=None, violations=None, **metadata):
        """Persist source-free task snapshots with host citation identities."""
        if not hasattr(self, "planning_attempts"):
            self.planning_attempts = []
        snapshot = deepcopy(candidate)
        if isinstance(snapshot, dict):
            from plan.citations import sanitize_plan_references
            registry = getattr(self, '_citation_registry', None)
            snapshot = sanitize_plan_references(snapshot, registry or [])
        self.planning_attempts.append({"phase": phase, "agent_role": getattr(self, "_active_agent_role", "core_planner"), "candidate": snapshot,
            "violations": deepcopy(violations or []),
            "outer_round": getattr(self, "_planning_outer_round", None), **metadata})

    def _chat_json(self, user_prompt: str, *, system_prompt: str | None = None,
                   validate_candidate=None, phase: str = "json") -> dict:
        """请求并解析一个 JSON 响应；可选地把计划候选校验并入同一预算。

        一个逻辑请求最多接收并检查 ``_JSON_PARSE_ATTEMPTS`` 个候选（首次 + 最多
        2 次修订）；JSON 解析错误与计划 schema 错误共享这同一预算，不嵌套成
        3 × 3。``validate_candidate`` 只处理本轮候选，不递归调用模型。
        """
        from plan.validate_tools import PlanConstraintError

        last_error: Exception | None = None
        last_plan_error: PlanConstraintError | None = None
        last_candidate = None
        request_id = getattr(self, "_logical_request_count", 0) + 1
        self._logical_request_count = request_id
        for _attempt in range(self._JSON_PARSE_ATTEMPTS):
            prompt = user_prompt
            scientific_repair = False
            if last_plan_error is not None:
                if (phase in {"initial", "contract_revision"}
                        and getattr(self, "_input_constraints", "")
                        and any(v.get("type") == "scientific_operation_contract"
                                for v in last_plan_error.violations)):
                    prompt = self._operation_repair_context(last_candidate, last_plan_error.violations)
                    scientific_repair = True
                prompt += self._format_plan_feedback(last_plan_error, last_candidate)
                if scientific_repair:
                    prompt += (
                        '\n本次仍返回完整计划 JSON，使用首次请求相同的PlanDocument合同。'
                        '依据报错修订科学方法、参数和解释，保留不受影响的步骤与原始用户约束。'
                        '必要的拆分、插入或重连须在完整steps及图件source_step中一致表达；'
                        '保留执行策略、探索阶段和预算，不用文字占位或仅改描述掩盖未执行方法。'
                        '程序不会合并局部补丁或自动绑定科学参数，仍对每个完整候选执行全部校验。\n'
                        + self._SCIENTIFIC_REVIEW_GUIDANCE
                    )
                if isinstance(last_error, ValueError):
                    prompt += (
                        "\n\n另外，上一次响应无法解析为 JSON。请修正后重新输出，"
                        "只能输出一个完整、合法 JSON 对象，不要 Markdown、注释或说明文字。"
                    )
            elif isinstance(last_error, ValueError):
                if "finish_reason=length" in str(last_error):
                    prompt += (
                        "\n\n上一次响应达到输出长度上限。请减少解释文字和单次修改数量，"
                        "优先保留完整、可解析且符合字段约束的 JSON 对象；不要截断字段、步骤或引用。"
                    )
                else:
                    prompt += (
                        "\n\n上一次响应无法解析为 JSON。请修正后重新输出，"
                        "只能输出一个完整、合法 JSON 对象，不要 Markdown、注释或说明文字。"
                    )
            self._request_audit_context = {"phase": phase, "logical_request": request_id,
                "candidate_attempt": _attempt + 1,
                "outer_round": getattr(self, "_planning_outer_round", None)}
            try:
                content = self._request_text(prompt, system_prompt)
            except Exception as exc:
                # Record the actual transport failure, then propagate unchanged;
                # it must never consume a candidate-revision attempt or retry here.
                self._record_planning_attempt(phase=phase, logical_request=request_id,
                    candidate_attempt=_attempt + 1, status="request_failed",
                    violations=[{"type": "request_error", "note": f"{type(exc).__name__}: {exc}"}])
                raise
            request_audit = (getattr(self, "prompt_audit", []) or [{}])[-1]
            if request_audit.get("finish_reason") == "length":
                from plan.agents.base import PlanningOutputTruncatedError
                self._record_planning_attempt(phase=phase, logical_request=request_id,
                    candidate_attempt=_attempt + 1, status="truncated",
                    truncation_detected=True, violations=[])
                if _attempt == self._JSON_PARSE_ATTEMPTS - 1:
                    raise PlanningOutputTruncatedError(
                        f"{getattr(self, '_active_agent_role', 'core_planner')} output truncated after {_attempt + 1} attempts")
                last_error = ValueError("finish_reason=length; reduce output size and return complete JSON")
                continue
            try:
                parsed = self._parse_json_content(content)
            except ValueError as exc:
                # 解析失败也保留此前最近一次可解析候选，供最终异常诊断；
                # 不能用 None 覆盖，否则 schema 失败后连续坏响应会丢失候选。
                last_error = exc
                self._record_planning_attempt(phase=phase, logical_request=request_id,
                    candidate_attempt=_attempt + 1, status="json_parse_failed",
                    violations=[{"type": "json_parse", "note": str(exc)}])
                continue
            last_candidate = parsed
            if validate_candidate is None:
                self._record_planning_attempt(phase=phase, candidate=parsed, logical_request=request_id,
                    candidate_attempt=_attempt + 1, status="parsed")
                return parsed
            try:
                validate_candidate(parsed)
            except PlanConstraintError as exc:
                last_error = exc
                last_plan_error = exc
                if exc.candidate is not None:
                    last_candidate = exc.candidate
                self._record_planning_attempt(phase=phase, candidate=last_candidate,
                    violations=exc.violations, logical_request=request_id,
                    candidate_attempt=_attempt + 1, status="rejected")
                continue
            self._record_planning_attempt(phase=phase, candidate=parsed, logical_request=request_id,
                candidate_attempt=_attempt + 1, status="validated")
            return parsed

        if validate_candidate is not None:
            if isinstance(last_error, PlanConstraintError):
                raise PlanConstraintError(
                    last_error.violations,
                    candidate=(last_error.candidate
                               if last_error.candidate is not None else last_candidate),
                    phase=phase, origin="model", attempts=self._JSON_PARSE_ATTEMPTS,
                ) from last_error
            raise PlanConstraintError(
                [{
                    "step": 0, "status": "error", "type": "json_parse",
                    "tool": "", "path": "", "original": "",
                    "note": f"模型响应无法解析为 JSON: {last_error}",
                }],
                candidate=last_candidate, phase=phase, origin="model",
                attempts=self._JSON_PARSE_ATTEMPTS,
            ) from last_error
        raise RuntimeError(
            f"LLM 输出不是合法 JSON，已尝试 {self._JSON_PARSE_ATTEMPTS} 次"
            f"（首次 + {self._JSON_PARSE_ATTEMPTS - 1} 次修订）：{last_error}"
        ) from last_error

    def _operation_repair_context(self, candidate: dict, violations=None) -> str:
        """Focus a bounded rejected-candidate retry, retaining actual source and choices.

        No new request budget or automatic recipe binding: the ordinary candidate
        validator still checks the complete returned plan.
        """
        from plan.validate_tools import _catalog, _runtime_registry
        registry = _runtime_registry()
        selected = set()
        stages = set()
        rejected_steps = {v.get("step") for v in violations or [] if v.get("step")}
        for step in (candidate or {}).get("steps") or []:
            if rejected_steps and step.get("step_number") not in rejected_steps:
                continue
            selected.update(step.get("tools") or [])
            stages.add(step.get("stage"))
        contracts = []
        for entry in _catalog().get("tools", []):
            if entry.get("support_status") != "supported":
                continue
            names = entry.get("mcp_tools") or []
            if not (entry.get("stage") in stages or entry.get("keyword") in selected
                    or selected.intersection(names)):
                continue
            for name in names:
                registered = registry.get(name)
                if not registered:
                    continue
                contracts.append({"keyword": entry["keyword"], "stage": entry["stage"],
                    "mcp_tool": name, "backend": entry.get("backend") or name,
                    "input": entry.get("primary_input"), "output": entry.get("primary_output"),
                    "parameters": registered.get("params"), "defaults": registered.get("defaults"),
                    "description": registered.get("description", "")})
        return (
            "修订刚被拒绝的完整计划，只解决指出的不一致，保留其它选择及原始用户硬要求。"
            "description只写本步真实操作；采用的方法必须列入steps，不采用的方法明确理由及限制，"
            "不能用‘可能/尝试/随后’代替调用。本文方法事实与本次观测分开。\n"
            + self._input_constraints + "\n当前数据事实：" + self._data_profile_context()
            + "\n当前步骤及同阶段替代工具的真实注册契约：" + json.dumps(contracts, ensure_ascii=False)
            + "\n" + self._preprocessing_operation_ctx()
            + "\n本次只读原始参考证据（仍保留完整来源和原文）：\n"
            + getattr(self, "_task_reference_context", "")
        )

    def _chat_plan(self, user_prompt: str, *, phase: str, prepare_candidate,
                   system_prompt: str | None = None) -> PlanDocument:
        """计划生成专用包装：在同一响应边界内返回已校验的 ``PlanDocument``。"""
        holder: dict[str, PlanDocument] = {}

        def _validate(raw: dict) -> None:
            holder["plan"] = prepare_candidate(raw)

        self._chat_json(user_prompt, system_prompt=system_prompt,
                        validate_candidate=_validate, phase=phase)
        return holder["plan"]

    def _build_plan_candidate(self, raw: dict, *, phase: str, goal: str | None = None,
                              figure_requirements=None, applied_skill: str | None = None,
                              selection_basis=None, provenance_plan=None,
                              origin: str = "model") -> PlanDocument:
        """清洗 + 程序持有字段恢复 + 严格模型校验；失败抛受控 ``PlanConstraintError``。"""
        from plan.validate_tools import PlanConstraintError

        shape = self._shape_violations(raw)
        if shape:
            raise PlanConstraintError(
                shape, candidate=raw if isinstance(raw, dict) else None,
                phase=phase, origin=origin,
            )
        sanitized = self._sanitize_plan_dict(raw)
        from plan.tool_decisions import complete_equivalent_replacement_parameters

        duplicate_bindings = complete_equivalent_replacement_parameters(sanitized)
        if duplicate_bindings:
            sanitized.setdefault("method_trace", {}).setdefault("execution_transformations", []).append({
                "kind": "execution_adjustment", "summary": "Completed equivalent duplicate replacement parameters",
                "reason": json.dumps(duplicate_bindings, ensure_ascii=False),
            })
        provenance = self._provenance_snapshot(provenance_plan)
        explicit_merge = any(item.get("kind") in {"user_input", "user_feedback"}
                             and item.get("group_requirement") == "merge" for item in provenance)
        sanitized["group_design_policy"] = "explicit_user_defined" if explicit_merge else "preserve_input"
        sanitized.setdefault("method_trace", {})["input_provenance"] = provenance
        # A candidate must use the same evidence decision as plan validation.
        # Metadata labels remain immutable; a reasoned AnalysisGroup mapping is
        # allowed only when its parameter-specific evidence is traceable.
        data_profile = getattr(self, "_data_profile", None) or {}
        groups = list(data_profile.get("biological_groups") or [])
        if groups:
            from plan.validate_tools import _group_mapping_error
            for step in sanitized.get("steps", []):
                for tool, params in (step.get("tool_parameters") or {}).items():
                    if not isinstance(params, dict) or "group_mapping" not in params:
                        continue
                    violation = _group_mapping_error(
                        sanitized, step, tool, params["group_mapping"], groups, data_profile)
                    if violation:
                        raise PlanConstraintError([violation], candidate=sanitized,
                                                  phase=phase, origin=origin)
        if goal:
            sanitized["goal"] = goal
        if figure_requirements is not None:
            sanitized["figure_requirements"] = [
                item.model_dump() if hasattr(item, "model_dump") else item
                for item in figure_requirements
            ]
        trace = sanitized.get("method_trace")
        if not isinstance(trace, dict):
            trace = {}
            sanitized["method_trace"] = trace
        if applied_skill:
            trace["applied_skill"] = applied_skill
        if selection_basis is not None:
            trace["selection_basis"] = [str(item) for item in selection_basis]
        sanitized["tool_selection_version"] = 1
        # Fill the auditable tool decision records from the final model tool
        # identities.  Semantic compilation may refresh them later after
        # alias normalization or deterministic contract repairs.
        trace.pop("tool_decisions", None)
        try:
            plan = PlanDocument(**sanitized)
        except ValidationError as exc:
            raise PlanConstraintError(
                self._schema_violations(exc, sanitized), candidate=sanitized,
                phase=phase, origin=origin,
            ) from exc
        plan.method_trace.input_provenance = self._provenance_snapshot(
            provenance_plan if provenance_plan is not None else plan
        )
        plan.analysis_context = getattr(self, "analysis_context", "expert")
        registry = getattr(self, '_citation_registry', None)
        if registry is not None:
            from plan.citations import sanitize_plan_references
            plan = PlanDocument.model_validate(sanitize_plan_references(plan.model_dump(mode='json'), registry))
        return plan

    def _apply_plan_postprocess(self, plan: PlanDocument, skill_id: str | None, *,
                                phase: str, skill_text: str | None = None,
                                full: bool = False) -> PlanDocument:
        """边界 2：Skill 确定性注入后再做严格校验；失败标记 ``origin=postprocess``。

        不向模型重复发送同样的请求（模型修订会被确定性注入再次覆盖）。可选增强
        模块不可用（``_SKILL_ENHANCEMENT_AVAILABLE`` 为假）才降级返回原计划；
        注入/后处理函数实际执行抛出的异常必须向上传播，不能吞掉后假装成功。
        """
        from plan.validate_tools import PlanConstraintError

        if not skill_id or not _SKILL_ENHANCEMENT_AVAILABLE:
            return plan
        payload = json.loads(plan.to_json())
        policy = "generic_only" if getattr(self.kb, "generic_only", False) else "legacy"
        text = load_skill_text(skill_id, knowledge_policy=policy,
                               source_review_manifest=getattr(self.kb, "source_review_manifest", None)) or ""
        if policy == "generic_only" and skill_id and not text:
            raise ValueError("Skill source is not admitted by the generic-only review manifest")
        if policy == "legacy" and skill_text is not None:
            text = skill_text
        payload = inject_skill_parameters(payload, skill_id, skill_text=text)
        if full and _POSTPROCESS_AVAILABLE:
            payload = apply_tool_correction(payload, skill_id)
            payload = ensure_skill_workflow_completeness(payload, skill_id)
        try:
            return PlanDocument(**payload)
        except ValidationError as exc:
            violations = self._schema_violations(exc, payload)
            for item in violations:
                item["skill"] = skill_id
            raise PlanConstraintError(
                violations, candidate=payload, phase=phase, origin="postprocess",
            ) from exc

    def _memory_ctx(self, query: str) -> str:
        if not self.memory:
            return ""
        parts = []
        hist = self.memory.similar_history(query)
        if "（无相关历史）" not in hist:
            parts.append(f"历史经验（用户过去类似任务的采纳与反馈）:\n{hist}")
        prefs = self.memory.preference_hints()
        if "暂无历史偏好" not in prefs:
            parts.append(prefs)
        return "\n".join(parts)

    def _reference_library_ctx(self) -> str:
        """Expose installed local resources dynamically; never substitute a path."""
        root = _local_library_root()
        resources = []
        for path in sorted(root.glob("*.json")):
            try:
                manifest = json.loads(path.read_text(encoding="utf-8"))
                libraries = manifest.get("libraries")
                if manifest.get("schema_version") != 1 or not isinstance(libraries, list) or not libraries:
                    continue
                members = []
                readable = True
                for item in libraries:
                    if not isinstance(item, dict) or not isinstance(item.get("path"), str):
                        readable = False
                        break
                    member_path = path.parent / item["path"]
                    members.append({
                        "id": item.get("id"),
                        "path": str(member_path.resolve()),
                        "format": item.get("format") or member_path.suffix.lstrip("."),
                        "source": item.get("source") or item.get("origin") or item.get("url"),
                        "exists": member_path.is_file(),
                    })
                    readable = readable and member_path.is_file()
                if not readable:
                    continue
                resources.append({"reference_path": str(path), "name": manifest.get("name"),
                                  "ion_mode": manifest.get("ion_mode"),
                                  "libraries": members,
                                  "description": manifest.get("description", "")})
            except (OSError, ValueError, AttributeError):
                continue
        profile = getattr(self, "_data_profile", None) or {}
        platform = str(profile.get("platform") or "").strip() or "unknown"
        polarity = profile.get("polarity")
        observed_mode = ""
        if isinstance(polarity, dict) and polarity.get("status") == "observed":
            values = polarity.get("value")
            if isinstance(values, str):
                values = [values]
            observed_mode = ", ".join(str(value) for value in values or [])
        if not resources:
            return ""
        return ("\n已安装的可选本地谱库（软件资源事实，非用户要求；由当前运行环境动态发现）：\n"
                + json.dumps(resources, ensure_ascii=False)
                + f"\n当前观测平台={platform}；观测离子模式={observed_mode or 'unknown'}。"
                "reference_path可选单个MSP/MGF或上述JSON清单；按离子模式、数据类型及覆盖范围选择适配库。"
                "对需要广泛公共注释覆盖的LC-MS/MS任务，结合离子模式、文献多库方法和用户约束选择清单；"
                "窄范围检索或用户指定单库时保留该选择。不得给负离子数据使用positive清单，也不得给"
                "GC-EI数据强套LC-MS/MS库。不要把清单当谱图传给input_dir，不要把公开多库称为作者私有库；"
                "增加候选不等于确证化合物或FDR受控。用户明确指定的其他本地可读且适配库优先。")

    def _tool_capability_facts(self, mcp_name: str, parameters: dict | None = None,
                               step: dict | None = None, steps: list | None = None) -> dict:
        """Derive A's current capability view from the registry and shared rules."""
        from src.tool_registry import get_tool_registry
        from src.tool_capabilities import (capability_contract, analysis_group_count, select_comparison_groups,
                                           resolve_statistical_model, statistical_capability_issues)
        from plan.validate_tools import _metadata_control_groups

        registered = get_tool_registry().get(mcp_name) or {}
        from plan.runtime_capabilities import inspect_tool
        facts = {"registered_parameters": deepcopy(registered.get("params") or {}),
                 "registered_defaults": deepcopy(registered.get("defaults") or {}),
                 "required_parameters": list(registered.get("required") or []),
                 "description": registered.get("description", ""),
                 "conditional_capability": capability_contract(mcp_name),
                 "runtime_observation": inspect_tool(mcp_name).to_dict()}
        if mcp_name == "data_preprocessing_mzmine":
            from src.tool_capabilities import mzmine_capability_facts
            facts.update(mzmine_capability_facts(parameters or {}))
            facts["explicit_parameters"] = deepcopy(parameters or {})
            return facts
        if mcp_name == "molecular_networking_fbmn":
            from plan.type_repair import as_names
            bound_inputs = as_names((step or {}).get('input_filename'))
            facts['input_resolution'] = {
                'producer_directory_allowed': True,
                'runtime_resolves_mgf_and_matrix': True,
                'resolver': 'agent_b.artifact_bridge.prepare_tool_args',
                'scope': 'Host resolves declared upstream producer directories to existing MGF and canonical matrix files before MCP invocation; missing or ambiguous MGF fails explicitly.',
                'review_boundary': 'input_filename identifies producer lineage; runtime file/output paths need not be duplicated in scientific tool_parameters. Review the matrix producer against the claimed raw/preprocessed scope.',
            }
            effective = {**facts['registered_defaults'], **(parameters or {})}
            limit = effective.get('max_precursor_shift')
            if isinstance(limit, (int, float)) and limit <= 0:
                limit = None
            facts['explicit_parameters'] = deepcopy(parameters or {})
            facts['effective_network_scope'] = {
                'node_abundance_source': bound_inputs[1] if len(bound_inputs) > 1 else bound_inputs[0] if bound_inputs else None,
                'min_correlation_changes_node_abundance_source': False,
                'precursor_pair_limit_da': limit,
                'removed_precursor_fragment_half_window_da': 17. if effective.get('filter_precursor_window') else None,
                'fragment_match_tolerance_da': effective.get('fragment_tol'),
                'precursor_tol_da_affects_edges': False,
                'shifted_fragment_matching': effective.get('allow_shifted_fragment_matching'),
                'abundance_correlation_threshold': effective.get('min_correlation'),
            }
            return facts
        if mcp_name == "normalize_quantitative_matrix":
            from src.tool_capabilities import matrix_normalization_capability_issues
            from plan.type_repair import normalization_source_facts
            prior = set()
            for candidate in steps or []:
                if candidate is step or candidate.get("step_number") == (step or {}).get("step_number"):
                    break
                output = candidate.get("output_filename")
                prior.update([output] if isinstance(output, str) else output or [])
            source = normalization_source_facts(step or {}, parameters,
                source_bindings=getattr(self, "_source_bindings", None), prior_outputs=prior)
            facts["explicit_parameters"] = deepcopy(parameters or {})
            facts["source_facts"] = source
            facts["issues"] = matrix_normalization_capability_issues(parameters, source_facts=source)
            return facts
        if mcp_name in {"feature_filtering_and_missing_value_imputation_knn", "preprocess_feature_matrix"}:
            from src.measurement_provenance import bound_preprocessing_state_facts
            from src.tool_capabilities import preprocessing_state_precondition_issues
            from src.tool_capabilities import feature_matrix_preprocessing_issues
            explicit = deepcopy(parameters or {})
            effective = {**facts["registered_defaults"], **explicit}
            prior = set()
            for candidate in steps or []:
                if candidate is step or candidate.get("step_number") == (step or {}).get("step_number"):
                    break
                output = candidate.get("output_filename")
                prior.update([output] if isinstance(output, str) else output or [])
            state = bound_preprocessing_state_facts(step or {}, effective,
                getattr(self, "_data_profile", None) or {}, prior_outputs=prior)
            guard = (feature_matrix_preprocessing_issues if mcp_name == "preprocess_feature_matrix"
                     else preprocessing_state_precondition_issues)
            facts.update(explicit_parameters=explicit, measurement_state=state,
                issues=guard(effective, state_facts=state))
            if mcp_name == "preprocess_feature_matrix":
                from src.tool_capabilities import feature_presence_facts
                facts['presence_filter'] = feature_presence_facts(effective, getattr(self, '_data_profile', None))
                from src.tools._artifact_resolve import FEATURE_TABLE_CANDIDATES
                facts["input_resolution"] = {
                    "resolver": "src.tools._artifact_resolve.resolve_feature_table_csv",
                    "accepted_table_filenames": list(FEATURE_TABLE_CANDIDATES),
                    "explicit_table_file_allowed": True,
                    "producer_scope": "Only the declared upstream producer; no raw-table fallback across stages",
                }
                facts["effective_operations"] = {
                    "constant_background_subtraction": False,
                    "qc_zero_ratio_filter": False,
                    "qc_response_correction": False,
                    "imputation_method": effective.get("imputation_method", "none"),
                    "normalization_method": effective.get("normalization_method", "none"),
                    "qc_rsd_filter": effective.get("qc_rsd_max"),
                    "min_presence_filter": effective.get("min_presence"),
                }
            else:
                fixed = effective.get("preprocessing_mode", "standard") == "fixed_background_qc"
                facts["effective_operations"] = {
                    "preprocessing_mode": effective.get("preprocessing_mode", "standard"),
                    "constant_background_subtraction": effective.get("background_subtract"),
                    "negative_to_zero": effective.get("negative_to_zero", True),
                    "drop_all_zero_features": effective.get("drop_all_zero_features", True),
                    "qc_zero_ratio_filter": effective.get("qc_zero_ratio_max", .1) if fixed else None,
                    "knn_imputation": False if fixed else effective.get("impute_missing", True),
                    "total_area_normalization": False,
                    "qc_response_correction": False,
                    "qc_detection_min": effective.get("qc_detection_min") if not fixed else None,
                    "qc_detection_measurement_basis": effective.get("qc_measurement_basis"),
                    "legacy_finite_zero_is_nonmissing": True,
                    "qc_detection_is_zero_ratio_filter": False,
                }
            return facts
        if mcp_name in {"statistics_supervised_pls_da", "statistics_supervised_opls_da"}:
            from src.tool_catalog import producer_parameter_contracts
            from plan.validate_tools import _find_any_supported

            contract, = producer_parameter_contracts(_find_any_supported(mcp_name))
            facts["nested_parameter_contract"] = contract
            facts["nested_defaults"] = {name: spec["default"] for name, spec in contract["parameters"].items()
                                        if "default" in spec}
            supplied = deepcopy(parameters or {})
            explicit = supplied.get("parameters", {}) if isinstance(supplied, dict) else {}
            if not isinstance(explicit, dict):
                explicit = {}
            model = "plsda" if mcp_name == "statistics_supervised_pls_da" else "oplsda"
            effective = {**facts["nested_defaults"], **explicit, "model_type": model}
            # Both public adapters delegate to the shared ropls capability
            # contract; expose those limits without changing the tool identity.
            facts["conditional_capability"] = capability_contract("statistical_analysis_simca")
        elif mcp_name == "statistical_analysis_simca":
            explicit = deepcopy(parameters or {})
            effective = {**facts["registered_defaults"], **explicit}
            model = None
        else:
            return facts
        facts["class_response_rank_is_predictive_capacity_limit"] = False
        facts["effective_vip_comparison"] = {
            "threshold": effective.get("vip_threshold"),
            "operator": ">" if effective.get("vip_strict") else ">=",
        }
        profile = getattr(self, "_data_profile", None) or {}
        biological = list(profile.get("biological_groups") or [])
        observed = biological + sorted(_metadata_control_groups(profile))
        count = None
        try:
            biological = select_comparison_groups(biological, effective.get("comparison_groups"))
            if biological:
                count = analysis_group_count(biological, effective.get("group_mapping"), observed_groups=observed)
        except ValueError as exc:
            facts["group_mapping_error"] = str(exc)
        from src.table_contracts import bound_statistical_numeric_facts
        prior = set()
        for candidate in steps or []:
            if candidate is step or candidate.get("step_number") == (step or {}).get("step_number"):
                break
            output = candidate.get("output_filename")
            prior.update([output] if isinstance(output, str) else output or [])
        numeric = bound_statistical_numeric_facts(step or {}, effective, profile, prior_outputs=prior)
        from src.tool_capabilities import statistical_transform_applicability
        current_supervised = mcp_name in {
            "statistics_supervised_pls_da", "statistics_supervised_opls_da"
        }
        shape_issues = []
        if current_supervised:
            supplied = deepcopy(parameters or {})
            if not isinstance(supplied, dict) or not isinstance(supplied.get("parameters"), dict):
                shape_issues.append({"status": "unsupported_capability", "parameter": "parameters",
                    "note": "当前监督模型入口要求科学参数放在 parameters 对象中。"})
            elif "model_type" in supplied["parameters"]:
                shape_issues.append({"status": "unsupported_capability", "parameter": "model_type",
                    "note": "PLS/OPLS 身份由已选 MCP 工具名固定；parameters 不接受 model_type。"})
        facts.update(explicit_parameters=explicit, effective_parameters=deepcopy(effective),
                     biological_groups=biological,
                     observed_groups=observed, analysis_group_count=count,
                     replicate_facts=deepcopy(profile.get("replicates") or {}),
                     numeric_facts={key: value for key, value in numeric.items()
                                    if key not in {"sample_ids", "feature_ids", "matrix_schema"}},
                     transform_constraints=profile.get("transform_constraints") or {},
                     transform_applicability=statistical_transform_applicability(effective,
                         group_count=count, numeric_facts=numeric,
                         transform_constraints=profile.get("transform_constraints")),
                     resolved_model=model or resolve_statistical_model(effective, group_count=count),
                     issues=shape_issues + statistical_capability_issues(effective, group_count=count, numeric_facts=numeric,
                         transform_constraints=profile.get("transform_constraints")))
        from src.tool_capabilities import feature_matrix_chain_issues
        facts["issues"].extend(issue for issue in feature_matrix_chain_issues(steps, profile)
                               if issue.get("step") == (step or {}).get("step_number"))
        return facts

    def _plan_capability_ctx(self, plan: PlanDocument) -> str:
        """Expose resolved conditions for actual steps to every plan revision."""
        from plan.type_repair import find_entry, step_params
        from src.tool_capabilities import capability_contract

        rows = []
        steps = json.loads(plan.to_json())["steps"]
        for step in steps:
            for tool in step.get("tools") or []:
                entry = find_entry(step["stage"], tool)
                for name in (entry or {}).get("mcp_tools") or []:
                    if capability_contract(name) or name in {
                        "statistics_supervised_pls_da", "statistics_supervised_opls_da"
                    }:
                        rows.append({"step_number": step["step_number"], "mcp_tool": name,
                                     "capability_facts": self._tool_capability_facts(name, step_params(step, entry), step, steps)})
        return "当前步骤条件能力与实际参数解析：" + json.dumps(rows, ensure_ascii=False)

    def _data_profile_context(self) -> str:
        profile = deepcopy(getattr(self, "_data_profile", None) or {})
        numeric = profile.get("matrix_numeric_facts")
        if isinstance(numeric, dict):
            profile["matrix_numeric_facts"] = {key: value for key, value in numeric.items()
                if key not in {"sample_ids", "feature_ids", "matrix_schema"}}
        return json.dumps(profile, ensure_ascii=False)

    def _statistical_workflow_ctx(self, plan=None, *, user_feedback=None) -> str:
        from plan.validate_tools import default_statistical_workflow_facts
        payload = json.loads(plan.to_json()) if plan is not None else {}
        payload.setdefault("method_trace", {})["input_provenance"] = self._provenance_snapshot(plan)
        if user_feedback is not None:
            payload["method_trace"]["input_provenance"].append(
                {"kind": "user_feedback", "source": "user", "text": user_feedback})
        facts = default_statistical_workflow_facts(payload, getattr(self, "_data_profile", None))
        return ("当前任务统计覆盖要求（与校验器共享；只允许真实用户明确取消对应范围）："
                + json.dumps(facts, ensure_ascii=False)
                + "\n每组对独立一步，comparison_groups只能是两个原始字符串，不能嵌套全部组对。"
                "全组模型及组对使用同一上游矩阵，独立output_filename；同步更新图件source_step和决策。"
                "执行器只执行steps中的显式工具调用，不解析description中的循环、模板或省略号；"
                "单个示例组对不能代替全部required_pairs，每一个必需组对必须实际列入steps。"
                "工具、预处理和科学参数由A按数据证据选择，程序不复制模型配方。")

    def _tool_catalog_ctx(self) -> str:
        from plan.validate_tools import _catalog, _profile_artifacts

        catalog = _catalog()
        from src.tool_capabilities import capability_contract
        from plan.runtime_capabilities import inspect_tool
        from src.type_planner import TypePlanner, runtime_available

        artifacts = _profile_artifacts(getattr(self, "_data_profile", None))
        graph = TypePlanner(catalog.get("tools", []))
        # allow_conditional=True：参数门控产物（如 XCMS extract_ms2=true / MZmine ADAP export_ms2=true
        # 产出的 mgf_file）也要算作可达。否则 MGF 分支被剪掉，library_matching /
        # unknown_identification / network_analysis 整类工具会从目录里消失，而本段又要求
        # "tools 必须逐字使用下列名称、禁止使用未列出的名称"，等于结构性禁止规划鉴定与分子网络。
        # 是否真的产出仍由执行期的参数与类型图逐步骤校验，这里只决定"可见性"。
        reachable = graph.reachable(artifacts, allow_conditional=True) if artifacts else None
        try:
            from src.tool_registry import get_tool_registry
            registry = get_tool_registry()
        except Exception:
            registry = {}
        by_stage: dict[str, list[str]] = {}
        for entry in catalog.get("tools", []):
            if entry.get("support_status") != "supported":
                continue
            if not runtime_available(entry):
                continue
            capability = inspect_tool(entry.get("keyword", ""))
            if capability.status == "unavailable":
                continue
            if reachable is not None and entry["keyword"] not in reachable:
                continue
            for mcp_name in entry.get("mcp_tools", []):
                if mcp_name in registry:
                    by_stage.setdefault(entry.get("stage", ""), []).append(mcp_name)
        lines = [
            "MOA 可执行 MCP 工具目录（tools 必须逐字使用下列已注册 MCP 名称；禁止使用语义名、算法名或未列出的名称）："
        ]
        lines.append(self._statistical_workflow_ctx())
        available_cpus = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 1)
        lines.append(f"运行资源事实：当前进程可用 CPU 逻辑核心数={available_cpus}。"
                     "n_cores 是执行资源参数，不是科学阈值；结合输入文件数、并发任务和内存选择并行度，"
                     "不要无依据固定为 4 核，也不要改变科学参数来缩短运行。")
        lines.extend(f"- {stage}: {', '.join(names)}" for stage, names in by_stage.items())
        lines.append("结构化决策身份契约（canonical keyword、MCP 与 backend 必须一致；能力观测标签不替代此处值）：")
        for entry in catalog.get("tools", []):
            if entry.get("support_status") != "supported":
                continue
            if reachable is not None and entry["keyword"] not in reachable:
                continue
            for name in entry.get("mcp_tools") or []:
                if name in registry:
                    lines.append(f"  keyword={entry['keyword']}; mcp_tool={name}; backend={entry.get('backend') or name}")
                    conditions = capability_contract(name)
                    if conditions or name in {
                        "statistics_supervised_pls_da", "statistics_supervised_opls_da"
                    }:
                        lines.append("    共享条件能力（禁止将参数并集当作任意组合）：" + json.dumps(conditions, ensure_ascii=False))
                        capability_facts = self._tool_capability_facts(name)
                        # Parameter schemas are rendered once below as callable domains.
                        # Keep all defaults/conditions here, without a second full schema.
                        capability_facts.pop("registered_parameters", None)
                        nested_contract = capability_facts.pop("nested_parameter_contract", None)
                        if nested_contract is not None:
                            # The full nested fields/defaults are rendered with the
                            # callable tool below, where their parameter locations are explicit.
                            capability_facts.pop("nested_defaults", None)
                            lines.append("    嵌套参数契约见该工具下方的parameters对象字段清单。")
                            description = capability_facts.get("description", "")
                            marker = "parameters 内层选项（名称、类型、默认值与适用条件；资源字段只在外层声明）："
                            prefix, separator, suffix = description.partition(marker)
                            if separator:
                                try:
                                    embedded, end = json.JSONDecoder().raw_decode(suffix)
                                except (ValueError, TypeError):
                                    pass
                                else:
                                    if embedded == [nested_contract]:
                                        capability_facts["description"] = (
                                            prefix + "parameters 内层选项见下方完整生产者契约。" + suffix[end:])
                        if capability_facts.get("conditional_capability") == conditions:
                            capability_facts.pop("conditional_capability", None)
                        lines.append("    完整注册参数/默认值与当前输入有效模型（默认值不是推荐配方，能力问题不能靠改变科学决定消除）：" +
                                     json.dumps(capability_facts, ensure_ascii=False))
                    numerical_contracts = {key: spec.get("default")
                        for key, spec in (registry[name].get("params") or {}).items()
                        if key in {"peakwidth", "ppm", "ms2_rt_window", "cv_folds", "pred_components",
                                   "component_selection", "max_components", "validation_scope",
                                   "presence_basis", "qc_measurement_basis", "qc_validation",
                                   "peak_duration_min", "peak_duration_max", "group_rt_tol", "grouping_scope",
                                   "group_bin_size", "group_ppm",
                                   "precursor_mass_policy", "precursor_ppm_tolerance"}
                        and "default" in spec}
                    if numerical_contracts:
                        lines.append("    当前注册默认值（不是本任务必选配方；偏离时给出当前依据）：" +
                                     json.dumps(numerical_contracts, ensure_ascii=False))
        lines.append("差异筛选使用当前目录的statistics_differential_selection及其真实特征表、metadata输入；它产出统计结果，不产出MGF。当前可调用入口以当前目录为准，不能把历史生产者标签当独立工具；谱图消费者连接真实MGF。")
        lines.append(_producer_enum_hint("statistics_differential_selection"))
        lines.append("当前02预处理只使用已注册的三种固定六步配方。独立内标比值归一化未在当前目录注册；如用户要求，记录未满足的方法要求与阻塞，不虚构工具。不得把03统计结果声明为归一化矩阵或沿用原始映射。")
        lines.append("stage 必须是上面列出的阶段；每步 tools 只能选择该 stage 后面的 MCP 名称。")
        lines.append("02统计分析前预处理使用pre_statistics_qc_pipeline、pre_statistics_batch_pipeline或pre_statistics_general_pipeline，stage=statistical_analysis；固定六步骤及前提见下文。下游消费其视图与sidecar，禁止重复log/scale或旁路原表。")
        lines.append(self._preprocessing_operation_ctx())
        lines.append(
            "tool_parameters 的 key 必须是该步 tools 中的 MCP 名称；"
            "selected_output_tool 也必须是该步 tools 中的 MCP 名称。"
        )
        lines.append(
            "参数名只能从下面各工具列出的『可传参数』里取；科学参数放在该工具声明的parameters对象中，不得使用未知字段或错误层级。"
            "但也不要为了填满而写：只填有依据（用户要求/skill/文献/数据特征）的参数，"
            "其余留空由工具默认值决定。"
        )
        lines.append(
            "参数值必须逐字使用『可传参数』里标注的取值，禁止改写为缩写、大写或同义写法："
            "电离模式只能写 positive 或 negative（不要写 POS / NEG / Pos / +）；"
            "执行引擎只能写 auto / r / python；"
            "同一参数名在不同工具下的可取值可能不同，一律以该工具对应的取值列表为准，"
            "不得用其它工具的值比对该参数。"
            "若你的文献依据与取值列表不一致，以取值列表为准。"
        )
        scale_hint = _enum_domain_hint("scale_method")
        if scale_hint:
            lines.append(scale_hint)
        lines.append(
            "quality_check 文本里引用产物文件名时，只允许写该工具的**注册契约名**"
            "（特征表统一写 feature_table.csv），不得臆造工具内部的导出名"
            "（例如 MZmine 的导出名带版本与工作流后缀，规划阶段无法预知）。"
            "质检按点名的文件名判存，写错名字会被判为『产物未产出』并中断整条流程。"
        )
        lines.append("候选顺序不是偏好。依据数据事实、能力、运行条件和核验通用证据比较，不能按首项选择。")
        from plan.runtime_capabilities import inspect_candidates
        lines.append("硬运行能力观测（unknown不是已验证可执行，缺依赖候选必须排除或明确blocked）：" +
                     json.dumps(inspect_candidates([entry["keyword"] for entry in catalog.get("tools", [])
                                if entry.get("support_status") == "supported"]), ensure_ascii=False))
        lines.append("下列输出文件说明含兼容的历史生产者标签；标签及文件名不新增可调用工具，调用入口仅以上述当前注册目录为准。")
        lines.append(STATISTICAL_OUTPUT_ROLES_PROMPT)
        lines.append(self._reference_library_ctx())
        lines.append("当前目录没有随机森林入口；用户明确要求时记录方法能力缺口，不得虚构工具或用PLS/OPLS冒充。")
        if artifacts:
            lines.append(f"已探测输入类型（高于 skills/RAG）: {', '.join(sorted(artifacts))}")
            lines.append("下游可达不代表可直接使用；必须逐步满足全部输入类型，不能把峰表视为 MGF。")
            for entry in graph.entries:
                if entry["keyword"] in reachable:
                    inputs = sorted(graph._inputs(entry))
                    lines.append(f"{', '.join(entry['mcp_tools'])}: {' + '.join(inputs)} -> {entry['primary_output']['artifact_type']}")
                    for endpoint in [entry.get("primary_input") or {}, *(entry.get("additional_inputs") or [])]:
                        fields = endpoint.get("required_fields") or []
                        if fields:
                            lines.append(f"  输入必需字段: {', '.join(fields)}")
                        if endpoint.get("contract_note"):
                            lines.append(f"  输入约束: {endpoint['contract_note']}")
                    for dependent in entry.get("input_dependent_outputs", []):
                        lines.append(
                            f"  仅当输入为 {dependent['input_artifact_type']} 时才额外产出 "
                            f"{dependent['artifact_type']}"
                        )
                    for condition in entry.get("conditional_outputs", []):
                        lines.append(f"  仅当参数 {json.dumps(condition['when'])} 时可产出 {condition['artifact_type']}；执行后仍需验证实际产物。")
                    lines.append(f"  决策 backend: {entry.get('backend') or (entry.get('mcp_tools') or ['unavailable'])[0]}; 限制: {entry.get('limitations') or '见输入输出契约；运行依赖需核验'}")
                    params = _registered_param_names(entry, registry)
                    if params:
                        rendered = [
                            _format_param_with_domain(entry.get("mcp_tools") or [], name, registry)
                            for name in params
                        ]
                        lines.append(f"  可传参数: {', '.join(rendered)}")
                    if "parameters" in params:
                        from src.tool_catalog import producer_parameter_contracts

                        try:
                            contracts = producer_parameter_contracts(entry)
                            lines.append("  parameters对象内部的实际生产者字段（按when选择分支，禁止跨工具借用字段；"
                                         "default仅说明实际默认值）：" +
                                         json.dumps(contracts, ensure_ascii=False))
                        except (ImportError, AttributeError, TypeError, ValueError) as exc:
                            lines.append(f"  生产者参数契约未能加载，当前不能确认可执行：{type(exc).__name__}: {exc}")
                        if entry["keyword"] == "ms_preprocessing_xcms":
                            lines.append("  grouping_scope=metadata_groups时，parameters.metadata_csv必须为真实元数据路径，"
                                         "并在input_filename中声明该输入依赖。")
                        if entry["keyword"] == "identification_cfmid":
                            lines.append("  CFM-ID需要逐特征候选结构（Feature_ID, SMILES）：parameters.candidate_csv、"
                                         "输入目录cfmid_candidates.csv或输入特征表的SMILES列；普通谱库JSON不能代替候选表。"
                                         "若XCMS上游尚无结构候选，先选择实际可执行的谱库匹配/结构预测步骤，不能假定候选已存在。")
            lines.append(
                "分支提醒: peak_table_directory 是逐运行峰表的吸收态——一旦选择 CSV 峰检测工具，"
                "需要跨样本矩阵时使用ms_preprocessing_xcms、ms_preprocessing_mzmine或ms_preprocessing_openms；"
                "03统计还必须消费02固定六步预处理发布的视图与sidecar。"
            )
            lines.append(
                "分支提醒: MGF需要ms_preprocessing_xcms的parameters.extract_ms2=true，或"
                "ms_preprocessing_mzmine的parameters.workflow=official与parameters.export_ms2=true。"
                "未导出时谱图消费者缺少输入；必要分析应记录阻塞并修订上游，不得假称特征表是MGF。"
            )
        return "\n".join(lines)

    def _retrieve_step_evidence(self, plan: PlanDocument, goal: str, data_desc: str,
                                data_profile: dict | None = None) -> dict[int, list[tuple[str, RetrievalResult]]]:
        profile = data_profile or {}
        platform = str(profile.get("platform") or "").lower()
        evidence: dict[int, list[tuple[str, RetrievalResult]]] = {}
        self._step_evidence_states = {}
        for step in plan.steps:
            query = " ".join(filter(None, [
                goal, data_desc, step.stage, step.description, " ".join(step.tools)
            ]))
            rows = []
            responses = []
            queries = [("method", query)]
            parameter_terms = []
            for tool, params in step.tool_parameters.items():
                if not params:
                    continue
                names = list(params)
                nested = params.get("parameters")
                if isinstance(nested, dict):
                    names.extend(nested)
                parameter_terms.append(f"{tool} {' '.join(dict.fromkeys(names))}")
            if parameter_terms:
                queries.append(("parameter", " ".join([
                    step.stage, platform, data_desc, "parameters", *parameter_terms,
                ])))
            for purpose, purpose_query in queries:
                response = self.kb.retrieve(RetrievalRequest(
                    purpose=purpose,
                    query=purpose_query,
                    platform=platform,
                    analysis_stage=step.stage,
                    top_k=2,
                ))
                responses.append(response)
                if response.status == "ok":
                    rows.extend((purpose, result) for result in response.results)
            evidence[step.step_number] = rows
            failed = next((r for r in responses if r.status in {"unavailable", "disabled"}), None)
            self._step_evidence_states[step.step_number] = (
                (failed.status, getattr(failed, "reason", "")) if failed else
                ("ok", "") if rows else
                ("insufficient", ",".join(dict.fromkeys(
                    getattr(r, "reason", "") for r in responses if getattr(r, "reason", "")
                )))
            )
        self._last_step_retrieval = (
            self._active_retrieval_context(), (goal, data_desc, platform), deepcopy(evidence))
        registry = getattr(self, '_citation_registry', None)
        if registry is not None:
            for rows in evidence.values():
                for _purpose, result in rows:
                    registry.add_retrieval_result(result)
        return evidence

    def _active_retrieval_context(self):
        """An approval cannot retain citations across a knowledge source/policy change."""
        manifest = getattr(self.kb, 'source_review_manifest', None)
        review_identity = None
        if manifest:
            path = Path(manifest).expanduser()
            try:
                review_identity = (str(path.resolve()), hashlib.sha256(path.read_bytes()).hexdigest())
            except OSError:
                review_identity = (str(path), 'unreadable')
        return (id(self.kb), id(getattr(self.kb, '_retriever', None)),
                getattr(self.kb, '_knowledge_policy', None), review_identity)

    @staticmethod
    def _retrieved_reference(purpose, result):
        return EvidenceRef(
            chunk_id=result.chunk_id, source_id=result.source_id,
            source_path=result.source_path, title=result.title, purpose=purpose,
            index_version=result.index_version, score=result.score,
            quote="", entry_id=result.entry_id,
            evidence_kind=result.evidence_kind,
            source_identity_status=result.source_identity_status,
            source_line=result.source_line, source_span=result.source_span,
        )

    def _remember_reviewed_step_evidence(self, payload):
        """Retain only host-retrieved citations actually accepted in this review.

        Canonical executable fingerprints make alias/binding normalization
        stable without granting an approval to changed scientific parameters.
        Model/client-supplied reference metadata never becomes the source copy.
        """
        from plan.tool_decisions import step_fingerprint
        from plan.validate_tools import to_mcp_plan

        context, scope, retrieved = getattr(self, '_last_step_retrieval', (None, None, {}))
        if context is None or context != self._active_retrieval_context() or not scope or scope[0] != payload.get('goal'):
            return
        previous_context, previous_scope, previous = getattr(
            self, '_reviewed_step_evidence', (None, None, {}))
        if (previous_context, previous_scope) != (context, scope):
            previous = {}
        canonical = to_mcp_plan(payload)
        decisions = (canonical.get('method_trace') or {}).get('tool_decisions') or []
        approved = {}
        for step in canonical.get('steps') or []:
            number = step['step_number']
            key = (number, step_fingerprint(step))
            owned = {result.chunk_id: self._retrieved_reference(purpose, result)
                     for purpose, result in retrieved.get(number, [])}
            for reference in previous.get(key, []):
                owned.setdefault(reference.chunk_id, reference)
            identities = (value.get('chunk_id') if isinstance(value, dict) else value
                          for row in decisions if row.get('step_number') == number
                          for value in row.get('knowledge_refs') or [])
            cited = {identity for identity in identities if isinstance(identity, str)}
            approved[key] = [owned[identity].model_copy(deep=True)
                             for identity in sorted(cited) if identity in owned]
        self._reviewed_step_evidence = (context, scope, approved)

    def _retain_reviewed_step_evidence(self, plan, goal, data_desc, data_profile):
        from plan.tool_decisions import step_fingerprint
        from plan.validate_tools import to_mcp_plan

        context, scope, approved = getattr(self, '_reviewed_step_evidence', (None, None, {}))
        current_scope = (goal, data_desc, str((data_profile or {}).get('platform') or '').lower())
        if (context, scope) != (self._active_retrieval_context(), current_scope):
            return plan
        canonical = to_mcp_plan(json.loads(plan.to_json()))
        fingerprints = {s['step_number']: step_fingerprint(s) for s in canonical.get('steps') or []}
        for step in plan.steps:
            if step.evidence_status not in {'ok', 'insufficient'}:
                continue  # Current unavailability/disabled state stays visible and fails closed.
            present = {reference.chunk_id for reference in step.evidence_refs}
            retained = [reference.model_copy(deep=True) for reference in
                        approved.get((step.step_number, fingerprints[step.step_number]), [])
                        if reference.chunk_id not in present]
            if retained:
                step.evidence_refs.extend(retained)
                step.evidence_status = 'ok'
                step.evidence_reason = ('Fresh top-k refreshed; retained same-index, host-retrieved '
                                        'reviewed citations: ' + ', '.join(r.chunk_id for r in retained))
        return plan

    @staticmethod
    def _evidence_prompt(evidence: dict[int, list[tuple[str, RetrievalResult]]]) -> str:
        blocks = []
        for step_number, rows in evidence.items():
            if not rows:
                continue
            blocks.append(f"Step {step_number} 检索证据:")
            for purpose, result in rows:
                blocks.append(
                    f"- chunk_id={result.chunk_id} purpose={purpose} source=[{result.source_id}] "
                    f"{result.source_path} kind={result.evidence_kind} identity={result.source_identity_status} "
                    f"(检索候选，未验证支持关系)\n  {result.text[:1800]}"
                )
        return "\n".join(blocks)

    @staticmethod
    def _attach_evidence(plan: PlanDocument,
                         evidence: dict[int, list[tuple[str, RetrievalResult]]],
                         states: dict | None = None) -> PlanDocument:
        for step in plan.steps:
            refs = []
            seen = set()
            scores = []
            for purpose, result in evidence.get(step.step_number, []):
                key = (purpose, result.chunk_id)
                if key in seen:
                    continue
                seen.add(key)
                refs.append(Planner._retrieved_reference(purpose, result))
                scores.append(result.score)
            step.evidence_refs = refs
            step.confidence = 0.0
            step.relevance_score = round(sum(scores) / len(scores), 4) if scores else 0.0
            step.evidence_status, step.evidence_reason = (states or {}).get(
                step.step_number, ("ok" if refs else "insufficient", "")
            )
        return plan

    def _retrieve_plot_evidence(self, plan: PlanDocument, goal: str,
                                data_desc: str) -> dict[str, list[RetrievalResult]]:
        evidence = {}
        self._plot_evidence_states = {}
        for plot in plan.plot_specs:
            query = " ".join(filter(None, [
                goal, data_desc, plot.chart_type, plot.title,
                plot.statistical_method, " ".join(plot.field_mapping.values()),
            ]))
            response = self.kb.retrieve(RetrievalRequest(
                purpose="figure", query=query, top_k=2
            ))
            evidence[plot.plot_id] = list(response.results) if response.status == "ok" else []
            self._plot_evidence_states[plot.plot_id] = (response.status, getattr(response, "reason", ""))
        return evidence

    def _attach_plot_evidence(self, plan: PlanDocument,
                              evidence: dict[str, list[RetrievalResult]],
                              states: dict | None = None) -> PlanDocument:
        for plot in plan.plot_specs:
            rows = evidence.get(plot.plot_id, [])
            plot.evidence_refs = [EvidenceRef(
                chunk_id=result.chunk_id,
                source_id=result.source_id,
                source_path=result.source_path,
                title=result.title,
                purpose="figure",
                index_version=result.index_version,
                score=result.score,
                quote="",
                entry_id=result.entry_id,
                evidence_kind=result.evidence_kind,
                source_identity_status=result.source_identity_status,
                source_line=result.source_line,
                source_span=result.source_span,
            ) for result in rows]
            plot.confidence = 0.0
            plot.relevance_score = round(sum(result.score for result in rows) / len(rows), 4) if rows else 0.0
            plot.evidence_status, plot.evidence_reason = (states or {}).get(
                plot.plot_id, ("ok" if rows else "insufficient", "")
            )
        if getattr(self, "_figure_requirements", None):
            plan.figure_requirements = list(self._figure_requirements)
        return plan

    def repair_compiled_contracts(self, plan: PlanDocument, failures: list[dict]) -> PlanDocument:
        """Let A repair concrete artifact failures in a bounded, narrow response."""
        if getattr(self, 'orchestrator', None) is not None:
            return self.orchestrator.revise_plan(plan, failures=failures, origin='validation')
        from plan import type_repair
        from plan.runtime_capabilities import inspect_tool
        from plan.tool_decisions import mark_changed_decisions
        from plan.validate_tools import _profile_artifacts, _prepare_candidate, PlanConstraintError
        from src.tool_registry import get_tool_registry

        payload = json.loads(plan.to_json())
        steps = payload["steps"]
        registry = get_tool_registry()
        candidates = {}
        for position, step in enumerate(steps):
            stage = step["stage"]
            entries = [entry for entry in type_repair.catalog_entries()
                       if entry.get("stage") == stage and entry.get("support_status") == "supported"]
            facts = {entry["keyword"]: inspect_tool(entry["keyword"]).to_dict() for entry in entries}
            choice = type_repair.choose_tool(steps, position, [entry["keyword"] for entry in entries],
                                            profile_artifacts=_profile_artifacts(getattr(self, "_data_profile", None)),
                                            runtime_facts=facts,
                                            source_bindings=getattr(self, "_source_bindings", None))
            feasible = choice.get("candidates") or []
            candidates[step["step_number"]] = {
                "feasible": [{"keyword": item["tool"], "mcp_tools": item["entry"]["mcp_tools"],
                              "input": item["entry"]["primary_input"],
                              "additional_inputs": item["entry"].get("additional_inputs", []),
                              "output": item["entry"]["primary_output"],
                              "conditional_outputs": item["entry"].get("conditional_outputs", []),
                              "contract_note": item["entry"].get("contract_note", ""),
                              "parameters": (registry.get(item["entry"]["mcp_tools"][0]) or {}).get("params", {}),
                              "proposed_parameters": item["params"],
                              "requires_parameter_repair": item.get("requires_parameter_repair", False),
                              "requires_source_validation": item.get("requires_source_validation", False),
                              "source_facts": item.get("source_facts"),
                              "capability_facts": self._tool_capability_facts(
                                  item["entry"]["mcp_tools"][0], item["params"], step, steps)}
                             for item in feasible],
                "selected": [{"keyword": entry["keyword"], "mcp_tools": entry["mcp_tools"],
                              "parameters": type_repair.step_params(step, entry),
                              "capability_facts": self._tool_capability_facts(
                                  entry["mcp_tools"][0], type_repair.step_params(step, entry), step, steps)}
                             for tool in step.get("tools") or []
                             if (entry := type_repair.find_entry(stage, tool))],
                "rejected": choice.get("rejected_reasons", [])}
        prompt = (
            "修复当前计划的硬输入输出契约，只输出 JSON {\"steps\":[完整步骤列表]}。\n"
            "程序筛选的候选顺序不是科学偏好。依据输入、下游产物与方法能力选择，无法选择则说明阻塞。"
            "proposed_parameters只是可行配置提案，requires_parameter_repair=true表示仍须由你明确修订参数；"
            "requires_source_validation=true表示实际输入适用性尚未验证，不能把unknown当可用或自动采用；"
            "程序不会自动采纳。selected提供当前工具的真实配置与能力问题，即使它已被候选筛除也须核对。"
            "不要用逐运行 peak_table_directory 作为跨样本 feature_table_directory；先产出合法跨样本矩阵。"
            "路径引用用上游声明的 output_filename，不能拼接不存在的文件名。工具适配器会解析目录内契约文件。\n"
            "参数只使用注册schema，未知科学参数保留工具合法默认；不得臆测离子模式、批次或顺序。"
            "但workflow是方法选择，必须由你明确决定：ms_preprocessing_mzmine仅parameters.workflow=official且"
            "parameters.export_ms2=true可产出MGF；legacy不能。ms_preprocessing_xcms需parameters.extract_ms2=true。"
            "程序不会替你切换workflow；需要MGF时显式选择满足条件的配置或其他可行工具。"
            "comparison有下游必须填写selected_output_tool；若科学证据不足只能提交完整trial"
            "（candidates、budget_seconds=1800、unresolved_question、representative_inputs），"
            "trial产物不得成为正式下游输入，后续A据试处理证据重规划全量处理。"
            "不要输出tool_decisions，此次只修订步骤，随后A将专项审阅最终工具决策。"
            "保留step_number、phase与必要目标，不恢复默认软件、不改变用户明确的分组要求。\n"
            "host已完成的结构/有限性检查无需创建业务工具占位；归一化不是identity检查。"
            "没有真实科学操作的待执行检查占位可以移除并解释理由，保留必要分析与已完成步骤身份。\n"
            "只修复已报告的硬契约；保留与失败无关的科学方法和科学参数（包括模型、变换和缩放），"
            "不得为修复输入输出而将OPLS替换为PLS或覆盖用户明确约束。真正必要的科学变更仍须后续专项审阅。\n"
            + self._REUSE_AND_GROUP_GUIDANCE
            + f"程序保存的原始输入约束：{getattr(self, '_input_constraints', '')}\n"
            f"可信输入来源：{json.dumps(self._provenance_snapshot(plan), ensure_ascii=False)}\n"
            f"{self._statistical_workflow_ctx(plan)}\n"
            f"分析目标：{plan.goal}\n数据事实：{self._data_profile_context()}\n"
            f"失败：{json.dumps([f for f in failures if f.get('type') != 'tool_decision'], ensure_ascii=False)}\n"
            f"共享工具能力、完整注册默认和输入分组事实：{self._tool_catalog_ctx()}\n"
            f"硬约束候选：{json.dumps(candidates, ensure_ascii=False)}\n"
            f"当前步骤：{json.dumps(steps, ensure_ascii=False)}"
        )
        holder = {}

        def validate(raw):
            candidate = deepcopy(payload)
            candidate["steps"] = raw.get("steps")
            anchor_adjustment = None
            candidate_steps = candidate["steps"]
            if (candidate.get("execution_strategy") == STAGED_EXECUTION_STRATEGY
                    and isinstance(candidate_steps, list) and candidate_steps
                    and all(isinstance(step, dict) and isinstance(step.get("phase"), str)
                            and step["phase"].strip() for step in candidate_steps)):
                phases = [step["phase"].strip() for step in candidate_steps]
                old_anchor = candidate.get("exploration_phase")
                if old_anchor and old_anchor not in phases:
                    # The narrow response can remove an invalid first phase,
                    # but cannot update host-owned plan fields. Rebind only a
                    # vanished anchor; a retained but reordered one is invalid.
                    candidate["exploration_phase"] = phases[0]
                    anchor_adjustment = MethodTransformation(
                        kind="execution_adjustment",
                        summary=f"exploration_phase: {old_anchor} → {phases[0]}",
                        reason="硬契约修订移除了原探索阶段的全部步骤；机械引用绑定到首个保留阶段，不改变科学参数或阶段顺序。",
                    )
            revised = self._build_plan_candidate(candidate, phase="compiled_contract_repair", provenance_plan=plan)
            if anchor_adjustment is not None:
                revised.method_trace.execution_transformations.append(anchor_adjustment)
            changed = json.loads(revised.to_json())
            mark_changed_decisions(payload, changed)
            compiled, _, errors = _prepare_candidate(PlanDocument(**changed), getattr(self, "_data_profile", None))
            hard_errors = [error for error in errors if error.get("type") != "tool_decision"]
            if hard_errors:
                raise PlanConstraintError(hard_errors, candidate=compiled, phase="compiled_contract_repair")
            holder["plan"] = PlanDocument(**compiled)

        self._chat_json(prompt, validate_candidate=validate, phase="compiled_contract_repair")
        return holder["plan"]

    @staticmethod
    def _preprocessing_operation_ctx() -> str:
        return (
            "固定流程阶段数量约束：00数据转换、01特征提取、02统计前预处理、03统计分析，每阶段只能选择一个工具/处理方式并执行一次；"
            "仅04结构鉴定和05通路分析允许多个工具对照。合法依赖包括00→01→02→03、01→04、03+04→05；"
            "01→02是特征提取产物进入统计前预处理的正常依赖，不是重复预处理。02由所选单个完整六步配方脚本一次完成，不拆成多个计划步骤。"
            "当前02已注册三个完整六步脚本（stage=statistical_analysis）："
            "pre_statistics_qc_pipeline(recipe=qc_rlsc_v1)与"
            "pre_statistics_batch_pipeline(recipe=batch_ratio_v1)以及"
            "pre_statistics_general_pipeline(recipe=general_v1，无漂移/批次校正)。"
            "固定步骤为过滤与KNN填补、total_area归一化、校正、log2、UV标度化、PCA异常复核。"
            "QC配方的第三步为QC-RLSC，须至少3个QC、真实唯一有限进样顺序、QC覆盖全部样本首尾且单批次；"
            "batch配方第三步为批内中位数比例校正，按注册参数和实际批次/角色条件选择，不能称为QC-RLSC。"
            "三个配方均要求真实metadata_csv与contrast_id；input_filename用数组同时列出真实特征表上游和元数据路径，"
            "统计入口同样声明其全部必需输入；不能只在参数里出现metadata_csv却漏列输入依赖。"
            "KNN是固定填补算法，missing_value_policy仅为"
            "preserve_zero或zero_as_missing，用于确定零值处理，不能写knn。knn_neighbors是正整数，不能写auto。"
            "presence_scope为all_samples或any_group，scaling为uv或auto，zero_policy仅error；"
            "不支持独立固定背景扣除、QC零比例过滤或最小正值比例填补，"
            "不能将KNN、total_area或QC-RLSC冒充这些方法。需要不受支持的方法时如实说明偏差或阻塞。"
            "source有限不证明已预处理，legacy_finite不证明原始detected；zero_as_missing需明确依据。"
            "02只执行一次log2/UV并发布线性与模型消费者视图；下游依赖真实输出及sidecar，禁止原表旁路或重复变换。"
            "description只声明实际调用的操作，未列入steps的方法不会发生。\n"
        )

    def _scientific_review_payload(self, plan: PlanDocument) -> dict:
        """Keep source evidence once in review prompts; preserve persisted provenance."""
        payload = json.loads(plan.to_json())
        if getattr(self, "_task_reference_context", ""):
            trace = payload.get("method_trace") or {}
            for row in trace.get("input_provenance") or []:
                if isinstance(row, dict) and row.get("kind") == "reference_content":
                    row["text"] = "完整只读原文见本消息的‘本次实际参考证据’，来源和省略/预算审计不变。"
        return payload

    def _scientific_review_catalog(self) -> str:
        """Review selected full contracts, retaining a compact alternative tool list."""
        from plan.validate_tools import _catalog
        rows = [{"stage": e.get("stage"), "keyword": e.get("keyword"),
                 "mcp_tools": e.get("mcp_tools")} for e in _catalog().get("tools", [])
                if e.get("support_status") == "supported"]
        return json.dumps(rows, ensure_ascii=False) + "\n" + self._preprocessing_operation_ctx()

    def review_tool_decisions(self, plan: PlanDocument, *, prepare_revision=None,
                              revision_context: str = "",
                              allow_revision: bool = True) -> PlanDocument:
        """Ask A to review compiled steps without rewriting their contracts.

        This is a scientific review, not a deterministic reason generator. A
        may return unresolved; that response remains non-executable.

        Besides the ordinary ``tool_decisions`` reply, A may return a structured
        ``scientific_concerns`` array when it cannot accept the current design.
        That triggers at most ONE bounded full-plan revision (through the shared
        ``_build_plan_candidate``/hard-compiler path, or the caller-supplied
        ``prepare_revision`` hook so the diagnostics-replan guard is reused)
        followed by one final review. A plan that still has concerns is reported
        as an unresolved ``PlanConstraintError`` and is never executed or
        silently approved.
        """
        if getattr(self, 'orchestrator', None) is not None:
            return self.orchestrator.review_core(plan, self.orchestrator.plan_inputs(plan),
                prepare=prepare_revision, allow_revision=allow_revision)
        from plan.tool_decisions import decision_errors, step_fingerprint
        from plan.type_repair import find_entry, step_params
        from plan.validate_tools import PlanConstraintError

        payload = json.loads(plan.to_json())
        contracts = []
        for step in payload["steps"]:
            for tool in step["tools"]:
                entry = find_entry(step["stage"], tool)
                if entry is None:
                    continue
                names = entry.get("mcp_tools") or []
                mcp = names[0] if len(names) == 1 else "unavailable"
                capability_facts = self._tool_capability_facts(mcp, step_params(step, entry), step, payload["steps"])
                capability_facts.pop("registered_parameters", None)
                contracts.append({"step_number": step["step_number"], "stage": step["stage"],
                                  "input_filename": deepcopy(step.get("input_filename")),
                                  "output_filename": deepcopy(step.get("output_filename")),
                                  "selected_tool": entry["keyword"], "mcp_tool": mcp,
                                  "backend": entry.get("backend") or mcp,
                                  "parameters": step_params(step, entry),
                                  "capability_facts": capability_facts,
                                  "step_fingerprint": step_fingerprint(step)})
        prompt = (
            "审阅当前已编译步骤的工具选择，只输出 JSON 对象。"
            "默认只输出 {\"tool_decisions\": [...]}，不要重写计划。\n"
            "每个最终工具一条记录，必须包含 step_number、selected_tool、review_reason，以及 candidates、reason_selected_tool、"
            "data_facts、knowledge_refs、rejected_reasons、decision_reason、evidence_sufficiency、trial_evidence。\n"
            "科学理由由你根据当前数据事实、候选能力和核验知识判断；程序修复不是充分的科学依据。"
            "reason_selected_tool只填当前目录canonical keyword（例如statistics_supervised_pls_da），禁止填解释句子；解释写decision_reason。"
            "运行能力unknown仅表示未执行验证，可选方案科学依据有限时填limited，并说明运行限制；"
            "unresolved表示无法作出工具选择，不能将所有未运行工具都标unresolved。"
            "知识引用只允许本步骤 evidence_refs 的 chunk_id，没引用填[]；未知事实填unavailable。\n"
            "如无法认可当前选择，返回 unresolved 并说明阻塞，不能虚构理由或改工具来隐藏冲突。"
            "如说明ropls实现与参考商业SIMCA方法的差异，可在replacement中填写method_correspondence、validation、differences三项科学说明。"
            "commercial_software=false、backend、parameters及hash由程序从当前已选工具的被审阅快照绑定。"
            "不要重复这些机器字段；若仍显式提供，值须完全一致，backend不得附版本、路径或说明；冲突仍拒绝。\n"
            "不追求论文结果数字、不使用历史默认软件，不预写显著差异；review_reason写本次审阅结论。\n"
            "审阅必须对照步骤description、expected_output、quality_check与实际参数/能力，不能只确认工具名。"
            "例如statistics_supervised_pls_da与statistics_supervised_opls_da执行监督模型，不能批准声称仅PCA且不监督的步骤；sample_qc含生物样本和QC，"
            "不能批准将其称为仅QC。输入来源尺度未知时不能在理由中声称已知线性或未预处理。"
            "发现此类矛盾应使用scientific_concerns修订科学设计与表述，不得编造认可理由。\n"
            f"最终身份契约：{json.dumps(contracts, ensure_ascii=False)}\n"
            f"当前数据事实：{self._data_profile_context()}\n"
            f"{self._statistical_workflow_ctx(plan)}\n"
            + self._REUSE_AND_GROUP_GUIDANCE
            + f"替代工具索引（可提出修订；完整参数以上述当前工具契约为准）：{self._scientific_review_catalog()}\n"
            + f"完整当前计划（包括允许的证据）：{json.dumps(self._scientific_review_payload(plan), ensure_ascii=False)}"
        )
        prompt += (
            f"\n必须返回恰好 {len(contracts)} 条记录，逐一覆盖："
            + json.dumps([(c["step_number"], c["selected_tool"]) for c in contracts], ensure_ascii=False)
            + "。comparison/trial 同一步的每个候选都是本次实际执行工具，均需独立记录；"
            "同step_number有多条是正确的，不能只记录selected_output_tool。"
            "每条selected_tool/reason_selected_tool为该候选名，decision_reason说明为何执行该候选，"
            "可声明有限证据与试处理意图，不能假装已有试处理结果。"
        )
        concerns_json = (
            "{\"scientific_concerns\": [{\"step\": 步骤号, \"reason\": \"无法认可的原因\", "
            "\"current_evidence\": \"当前实测数据事实或缺失\", "
            "\"requested_action\": \"希望修订的具体动作\"}]}"
        )
        if allow_revision:
            prompt += (
                "\n如确实无法在当前证据下认可某些步骤的科学设计，可以改为返回 "
                + concerns_json + "；"
                "scientific_concerns 必须是非空数组且逐条填写 step/reason/current_evidence/requested_action，"
                "不得把未经当前数据支持的阈值写成硬要求。程序最多据此修订一次完整计划并重新审阅；"
                "若重审仍无法解决，将按未解决上报，不会静默通过或执行未解决计划。"
            )
        else:
            prompt += (
                "\n这是最后一次审阅。如你仍无法在当前证据下认可某些步骤，可以返回 "
                + concerns_json + "；"
                "scientific_concerns 必须非空且逐条填写 step/reason/current_evidence/requested_action。"
                "程序不会再修订，会把该关切按未解决终止，既不执行也不静默通过；"
                "能认可时必须返回 tool_decisions。"
            )
        example = {
            "tool_decisions": [{"step_number": 1, "stage": "statistical_analysis",
                "candidates": ["statistics_supervised_pls_da"], "selected_tool": "statistics_supervised_pls_da",
                "reason_selected_tool": "statistics_supervised_pls_da", "mcp_tool": "statistics_supervised_pls_da",
                "data_facts": ["unavailable"],
                "knowledge_refs": [], "rejected_reasons": {}, "decision_reason": "由你写当前科学选择理由",
                "evidence_sufficiency": "limited", "trial_evidence": [], "review_reason": "由你写审阅结论",
                "replacement": {"method_correspondence": "由你说明方法对应",
                    "validation": "由你说明验证方式", "differences": "由你说明差异"}}]}
        concern_example = {"scientific_concerns": [{
            "step": 1,
            "reason": "由你写无法在当前证据下认可的科学问题",
            "current_evidence": "由你写当前实测事实或缺失事实",
            "requested_action": "由你写希望程序修订的具体动作"}]}
        prompt += ("\n本次实际参考证据（只读文献事实，非当前观测，不强制逐项复现）：\n"
                   + getattr(self, "_task_reference_context", ""))
        review_system = (
            "你是MOA的科学决策审阅者。此次只做审阅，不重写整个分析计划"
            "（程序据此发起的单次有界修订除外）。"
            "必须按用户消息逐步审阅所有最终工具，真实科学取舍归你负责，不套用默认软件。"
            "reason_selected_tool是最终工具名字符串，不是理由；不要重复parameters或hash，程序绑定本次快照。"
            "涉及参考商业SIMCA的方法替代时说明对应方法、验证方式和差异；"
            "commercial_software/backend/parameters由被审阅的真实工具契约绑定，不由模型重复生成。"
            "工具列表有多个工具时，对每个工具分别输出一条记录，不能按步骤只输出一条。\n"
            + self._SCIENTIFIC_REVIEW_GUIDANCE
            + "下面仅示意JSON字段；工具数量和身份以当前计划和当前目录为准："
            + json.dumps(example, ensure_ascii=False)
        )
        if allow_revision:
            review_system += (
                "\n如你确实无法认可当前设计，可按下面结构返回科学关切；字段必须非空，"
                "不得把未经当前数据支持的阈值写成硬要求："
                + json.dumps(concern_example, ensure_ascii=False)
            )
        else:
            review_system += (
                "\n这是最后一次审阅：能认可时必须返回 tool_decisions；"
                "如确实仍无法认可，可按下面结构返回科学关切，程序会按未解决终止且不再修订："
                + json.dumps(concern_example, ensure_ascii=False)
            )
        holder = {}

        def validate(raw):
            rows = raw.get("tool_decisions")
            if "tool_decisions" in raw and "scientific_concerns" in raw:
                raise PlanConstraintError([{
                    "step": 0, "status": "error", "type": "scientific_concern",
                    "tool": "", "path": "scientific_concerns",
                    "note": "响应不能同时包含 tool_decisions 与 scientific_concerns；"
                            "请只提交一种审阅结论，不得在决策回复中夹带无法表达的关切。",
                }], candidate=raw, phase="tool_decision_review")
            if "tool_decisions" in raw or "scientific_concerns" not in raw:
                if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                    raise PlanConstraintError([{"step": 0, "status": "error", "type": "tool_decision",
                                               "note": "Response must contain tool_decisions array"}], candidate=raw)
                candidate = deepcopy(payload)
                candidate.setdefault("method_trace", {})["tool_decisions"] = deepcopy(rows)
                from plan.tool_decisions import bind_review_contracts, complete_equivalent_replacement_parameters

                bind_review_contracts(candidate)

                duplicate_bindings = complete_equivalent_replacement_parameters(candidate)
                if duplicate_bindings:
                    candidate["method_trace"].setdefault("execution_transformations", []).append({
                        "kind": "execution_adjustment", "summary": "Completed equivalent duplicate replacement parameters",
                        "reason": json.dumps(duplicate_bindings, ensure_ascii=False),
                    })
                errors = decision_errors(candidate)
                if errors:
                    raise PlanConstraintError(errors, candidate=candidate, phase="tool_decision_review")
                self._remember_reviewed_step_evidence(candidate)
                holder["plan"] = PlanDocument(**candidate)
                return
            violations = self._review_concern_violations(
                raw.get("scientific_concerns"),
                {step["step_number"] for step in payload["steps"]},
            )
            if violations:
                raise PlanConstraintError(violations, candidate=raw, phase="tool_decision_review")
            holder["concerns"] = [{
                "step": int(row["step"]),
                "reason": str(row["reason"]).strip(),
                "current_evidence": row["current_evidence"],
                "requested_action": str(row["requested_action"]).strip(),
            } for row in raw["scientific_concerns"]]

        self._chat_json(prompt, system_prompt=review_system, validate_candidate=validate, phase="tool_decision_review")
        if "plan" in holder:
            return holder["plan"]
        concerns = holder["concerns"]
        if not allow_revision:
            raise PlanConstraintError([{
                "step": concerns[0]["step"], "status": "error", "type": "scientific_concern",
                "tool": "", "path": "scientific_concerns",
                "note": "重新审阅后仍有未解决的科学关切，计划不得执行；请依据新证据人工处理或重建任务: "
                        + json.dumps(concerns, ensure_ascii=False, default=str),
            }], candidate=json.loads(plan.to_json()), phase="tool_decision_review")
        return self._revise_from_scientific_concerns(
            plan, concerns, prepare_revision=prepare_revision, revision_context=revision_context)

    @staticmethod
    def _review_concern_violations(rows, step_numbers) -> list[dict]:
        """Strict, non-empty validation for a structured ``scientific_concerns`` reply."""
        if not isinstance(rows, list) or not rows:
            return [{"step": 0, "status": "error", "type": "scientific_concern",
                     "tool": "", "path": "scientific_concerns",
                     "note": "scientific_concerns 必须是非空数组；空数组不能表达任何审阅结论。"}]
        violations: list[dict] = []
        for index, row in enumerate(rows):
            path = f"scientific_concerns[{index}]"

            def fail(note: str) -> None:
                violations.append({"step": 0, "status": "error", "type": "scientific_concern",
                                   "tool": "", "path": path, "note": note})

            if not isinstance(row, dict):
                fail(f"{path} 必须是对象")
                continue
            step = row.get("step")
            if isinstance(step, bool) or not isinstance(step, int) or step not in step_numbers:
                fail(f"{path}.step 必须是当前计划中存在的步骤编号")
            if not str(row.get("reason") or "").strip():
                fail(f"{path}.reason 不能为空")
            evidence = row.get("current_evidence")
            if isinstance(evidence, list):
                evidence_text = " ".join(str(item).strip() for item in evidence if str(item).strip())
            else:
                evidence_text = str(evidence or "").strip()
            if not evidence_text:
                fail(f"{path}.current_evidence 必须写明当前数据事实或缺失事实")
            if not str(row.get("requested_action") or "").strip():
                fail(f"{path}.requested_action 不能为空")
        return violations

    _HOST_PLAN_FIELDS = (
        "execution_strategy", "exploration_phase",
        "replanning_budget", "group_design_policy",
    )

    def _prepare_concern_revision_candidate(self, original_plan: PlanDocument):
        """Default review-revision validator: candidate + existing hard compiler.

        Used when the review runs outside the diagnostics replan loop (initial
        compile). The diagnostics path passes its own ``_prepare_replan`` hook so
        completed-step reasons, invalidation, metadata-group policy and source
        boundaries are reused instead of a weaker review-only check.

        Program-owned host invariants (execution strategy, exploration phase,
        replanning budget, group design policy) are bound to the original plan:
        omitted values are restored and a supplied different value is rejected
        with a structured guard instead of silently changing phase/budget/group
        policy. Goal and analysis context stay program-bound as before.
        """
        from plan.tool_decisions import mark_changed_decisions
        from plan.validate_tools import PlanConstraintError, _prepare_candidate

        original_payload = json.loads(original_plan.to_json())
        host_bindings = {field: getattr(original_plan, field) for field in self._HOST_PLAN_FIELDS}

        def host_violations(raw: dict) -> list[dict]:
            violations = []
            for field, expected in host_bindings.items():
                if field not in raw:
                    continue
                supplied = raw.get(field)
                if isinstance(supplied, bool) and field == "replanning_budget":
                    supplied = None
                if supplied != expected:
                    violations.append({
                        "step": 0, "status": "error", "type": "host_contract",
                        "tool": "", "path": field,
                        "note": (f"审阅修订不得改动程序持有的 {field}"
                                 f"（原值 {expected!r}，提交值 {supplied!r}）；"
                                 "请省略该字段以沿用原值，不得放宽预算、改动分组策略或改变执行阶段契约。"),
                    })
            return violations

        def prepare(raw: dict) -> PlanDocument:
            violations = host_violations(raw)
            if violations:
                raise PlanConstraintError(violations, candidate=raw,
                                          phase="scientific_concern_revision")
            bound = dict(raw)
            bound.update(host_bindings)
            candidate = self._build_plan_candidate(
                bound, phase="scientific_concern_revision",
                goal=getattr(self, "_original_goal", None) or original_plan.goal,
                applied_skill=original_plan.method_trace.applied_skill,
                provenance_plan=original_plan,
            )
            for field, value in host_bindings.items():
                setattr(candidate, field, value)
            enriched, _mcp_plan, failures = _prepare_candidate(
                candidate, getattr(self, "_data_profile", None))
            hard = [item for item in failures if item.get("type") != "tool_decision"]
            if hard:
                raise PlanConstraintError(hard, candidate=enriched,
                                          phase="scientific_concern_revision")
            revised = json.loads(enriched.to_json()) if isinstance(enriched, PlanDocument) else enriched
            revised.update(host_bindings)
            mark_changed_decisions(original_payload, revised)
            try:
                return PlanDocument(**revised)
            except ValidationError as exc:
                raise PlanConstraintError(self._schema_violations(exc, revised),
                                          candidate=revised,
                                          phase="scientific_concern_revision") from exc

        return prepare

    def _revise_from_scientific_concerns(self, plan: PlanDocument, concerns: list[dict], *,
                                         prepare_revision=None,
                                         revision_context: str = "") -> PlanDocument:
        """Perform the single bounded full-plan revision requested by a review."""
        prompt = (
            "你在上一轮专项科学审阅中对当前计划提出了以下结构化科学关切：\n"
            + json.dumps(concerns, ensure_ascii=False, default=str)
            + "\n请据此修订完整计划，并以完整 PlanDocument JSON 输出，不要输出 JSON 之外的文字。\n"
            "这是本次审阅触发的**唯一一次**有界修订：\n"
            "- 只针对上述关切调整步骤顺序/输入衔接/参数语义/证据类型，其余步骤与用户要求保持不变。\n"
            "- 关切是科学判断依据，不是硬阈值或固定路线；没有当前实测依据时使用合法默认值，"
              "或提出有界原始数据诊断/试处理，不得把未实测值当作当前事实。\n"
            "- 不得删除必需分析步骤、不得伪造观测、不得放宽预算或改动 metadata 原始标签；"
              "分析分组只能按共享科学依据和用户明确要求处理。\n"
            "- 保持原计划的 execution_strategy / exploration_phase / replanning_budget / "
              "group_design_policy 不变（省略即沿用原值；提交不同值会被拒绝）。\n"
            + self._REUSE_AND_GROUP_GUIDANCE
            + (revision_context or "")
            + "\n" + self._statistical_workflow_ctx(plan)
            + "\n" + self._plan_capability_ctx(plan)
            + f"\n当前计划：\n{plan.to_json()}"
        )
        hook = prepare_revision if callable(prepare_revision) else \
            self._prepare_concern_revision_candidate(plan)
        revised = self._chat_plan(prompt, phase="scientific_concern_revision",
                                  prepare_candidate=hook)
        applied_skill = revised.method_trace.applied_skill or plan.method_trace.applied_skill
        if applied_skill:
            revised = self._apply_plan_postprocess(
                revised, applied_skill, phase="scientific_concern_revision")
        revised.method_trace.execution_transformations.append(MethodTransformation(
            kind="execution_adjustment",
            summary="依据专项科学审阅的结构化科学关切修订了完整计划",
            reason=json.dumps(concerns, ensure_ascii=False, default=str),
        ))
        return self.review_tool_decisions(revised, prepare_revision=hook,
                                          revision_context=revision_context,
                                          allow_revision=False)

    def reground(self, plan: PlanDocument, goal: str, data_desc: str,
                 data_profile: dict | None = None) -> PlanDocument:
        plan.goal = goal
        # 保留累积来源；不能用生成阶段的初始快照覆盖 revise 追加的反馈来源。
        plan.method_trace.input_provenance = self._provenance_snapshot(plan)
        if getattr(self, "_figure_requirements", None):
            plan.figure_requirements = list(self._figure_requirements)
        if not self.kb.has_curated():
            self._reviewed_step_evidence = (None, None, {})
            runtime = self.kb.rag_status()
            status = "disabled" if runtime["status"] == "disabled" else "unavailable"
            for item in [*plan.steps, *plan.plot_specs]:
                item.evidence_refs = []
                item.confidence = 0.0
                item.relevance_score = 0.0
                item.evidence_status = status
                item.evidence_reason = runtime.get("reason", "")
            return plan
        evidence = self._retrieve_step_evidence(plan, goal, data_desc, data_profile)
        plot_evidence = self._retrieve_plot_evidence(plan, goal, data_desc)
        plan = self._attach_plot_evidence(
            self._attach_evidence(plan, evidence, self._step_evidence_states),
            plot_evidence, self._plot_evidence_states,
        )
        return self._retain_reviewed_step_evidence(plan, goal, data_desc, data_profile)

    def _select_skill(self, query: str):
        """按分析目标从技能库挑一个方法 Skill，返回 ``(score, declared_hits, skill)`` 或 ``None``。

        判据（与具体论文无关）：
        - 必须命中作者在 frontmatter ``metadata.keywords`` 里声明的触发词，或
        - 松散 token 命中数 >= 2（说明描述/名称与目标有实质重叠）。
        仅 1 个松散 token 命中太弱（"氨基酸""关联"这类词几乎任何同类目标都会命中），
        宁可不用 Skill，也不要把无关方法当成本次任务的方法依据。
        """
        library = getattr(self.kb, "_redis", None)
        if library is None:
            return None
        query_lower = query.casefold()
        query_dois = re.findall(r"10\.\d{4,9}/[\w.\-]+", query_lower)
        ranked = library.rank(query, top_k=max(3, len(getattr(library, "skills", {}))))
        if not ranked:
            return None
        # Exact supplied paper identity outranks broad lexical overlap, including
        # long local paths or common method words. No paper-specific whitelist.
        ranked.sort(key=lambda item: (
            str((item[2].get("metadata") or {}).get("doi") or "").casefold() in query_dois,
            item[0],
        ), reverse=True)
        for score, declared_hits, skill in ranked:
            if declared_hits <= 0 and score < 2:
                continue
            metadata = skill.get("metadata") or {}
            if metadata.get("priority") == "paper_reproduction":
                doi = str(metadata.get("doi") or "").casefold()
                identity = (bool(doi) and doi in query_lower) or skill["name"].casefold() in query_lower
                reproduction = bool(re.search(r"复现|replicat|reproduc", query_lower)) and declared_hits > 0
                if query_dois and not identity:
                    reproduction = False
                if not identity and not reproduction:
                    continue
            return score, declared_hits, skill
        return None

    def generate(self, data_path: str, data_desc: str, goal: str,
                 references: str = "", data_inspect: str = "",
                 data_profile: dict | None = None,
                 user_description: str | None = None) -> PlanDocument:
        if getattr(self, 'orchestrator', None) is not None:
            from plan.validate_tools import validate_catalog_runtime
            validate_catalog_runtime()
            plan, _report = self.orchestrator.run_initial_planning(
                kb=self.kb, goal=goal, data_path=data_path, data_desc=data_desc, references=references,
                data_inspect=data_inspect, data_profile=data_profile, user_description=user_description)
            return plan
        return self._generate_legacy(data_path, data_desc, goal, references, data_inspect,
                                     data_profile, user_description)

    def _generate_legacy(self, data_path: str, data_desc: str, goal: str,
                         references: str = '', data_inspect: str = '',
                         data_profile: dict | None = None,
                         user_description: str | None = None) -> PlanDocument:
        self.analysis_context = resolve_analysis_context(
            getattr(self, "_context_override", None),
            user_text=f"{goal}\n{data_desc if user_description is None else user_description}",
        )
        if self.analysis_context == "benchmark_blind" and str(references or "").strip():
            raise RuntimeError("盲测规划不读取目标参考资料；请在expert任务中使用论文，或将盲测参考字段留空。")
        from src.tool_capabilities import explicit_transform_constraints
        self._data_profile = deepcopy(data_profile or {})
        self._data_profile["transform_constraints"] = explicit_transform_constraints(
            data_desc if user_description is None else user_description, goal)
        data_profile = self._data_profile
        from plan import type_repair
        from plan.validate_tools import _profile_artifacts
        self._source_bindings = type_repair.bind_profile_source(
            data_path, _profile_artifacts(data_profile), (data_profile or {}).get("matrix_mapping"))
        self._original_goal = goal
        self._input_constraints = (
            f"原始用户目标（不可由文献或草稿覆盖）: {goal}\n数据路径: {data_path}\n"
            f"用户原始数据描述: {data_desc if user_description is None else user_description}\n"
            f"程序提供的数据事实和约束（非用户要求）: {data_desc}\n实际数据探测: {data_inspect}\n"
        )
        # 程序构建的来源边界：真实用户原文与 metadata/约束事实分开保存。
        # CLI 传原始数据描述，Web 传原始用户消息；未单独提供时退回 data_desc。
        self._provenance = self._build_input_provenance(
            goal, data_desc if user_description is None else user_description, data_desc, references
        )
        self._record_provenance("analysis_context", self.analysis_context, "host_or_original_user_input")
        kb_ctx = self.kb.as_prompt_context(f"{goal} {data_desc}", goal=goal, data_desc=data_desc)
        mem = self._memory_ctx(f"{goal} {data_desc}")
        from plan.reference_processing import prepare_references
        reference_context, self._reference_audit = prepare_references(
            references, goal=goal, data_desc=data_desc,
            max_chars=cfg.MOA_REFERENCE_MAX_CHARS,
            cache_dir=str(Path(cfg.RUNTIME_PATHS.runtime) / "reference_ocr_cache"))
        from plan.citations import CitationRegistry
        self._citation_registry = CitationRegistry()
        if references:
            self._citation_registry.add_user_reference(references)
        if reference_context:
            self._citation_registry.add_user_reference(reference_context)
        self._citation_registry.add_reference_audit(self._reference_audit)
        from plan.method_packages import method_package_references
        package_context = dict(getattr(self.kb, "knowledge_context", {}) or {})
        package_context["analysis_context"] = self.analysis_context
        package_reference = method_package_references(package_context)
        # Package text is already materialized and hash checked; do not resolve
        # arbitrary local paths occurring inside this untrusted document.
        reference_context = "\n\n".join(
            part for part in (reference_context, package_reference) if part)
        self._task_reference_context = reference_context
        self._record_provenance("reference_content", reference_context, "supplied_reference")
        from plan.figure_requirements import FIGURE_CAPABILITIES, extract_reference_figures
        from plan.schema import FigureRequirement

        self._figure_requirements = list(getattr(self, "_figure_requirements", None) or [])
        if not self._figure_requirements and reference_context and "本地参考资料:" in reference_context:
            figure_context = extract_reference_figures(
                self._chat_json, reference_context,
                f"\n用户目标：{goal}\n实际数据：{data_desc}\n{data_inspect}",
            )
            self._figure_requirements = [FigureRequirement(**item) for item in
                                         figure_context.get("figure_requirements", [])]
            if "figure_requirements" not in figure_context:
                raise RuntimeError("参考作图需求提取未返回figure_requirements，不能宣称已核对参考图件")
        audit_summary = json.dumps([{k: v for k, v in row.items() if k != "images"} for row in self._reference_audit], ensure_ascii=False, default=str)
        refs = (f"用户补充文献/参考资料（若含本地路径，以下为其实际内容）:\n"
                f"参考清理审计（来源/区块/省略/预算/OCR状态，不是用户指令）:\n{audit_summary}\n"
                f"{reference_context}\n" if reference_context else "")
        inspc = (f"[数据探测结果 - 依据实际文件内容而非仅凭描述]\n{data_inspect}\n"
                 if data_inspect.strip() else "")
        catalog = self._tool_catalog_ctx()
        user_prompt = (
            f"任务语境（程序持有）: {self.analysis_context}\n"
            "expert任务可以审查本次提供的论文适用性；benchmark_blind只用当前数据和通用来源，"
            "目标答案、历史成功配置与外部评价不得作为方法选择依据。\n"
            f"数据路径: {data_path}\n"
            f"用户原始数据描述: {data_desc if user_description is None else user_description}\n"
            f"程序事实与约束（非用户要求）: {data_desc}\n"
            f"分析目标: {goal}\n\n"
            f"知识库中相关的工作流模板与文献: \n{kb_ctx}\n"
            + (f"\n记忆:\n{mem}\n" if mem else "")
            + (f"\n{inspc}" if inspc else "")
            + (f"\n{refs}" if refs else "")
            + (f"\n{catalog}\n" if catalog else "")
            + "\n请基于上述信息输出分析计划 JSON。"
            + "\n硬约束：每个工具的输入必须来自真实存在且类型匹配的文件；"
            + "统计表、metadata 和归一化表不是 MS2 MGF。MGF 必须来自已验证输入或显式开启 MS2 导出的上游步骤。"
            + "仅对非必要步骤允许省略并说明原因；必要步骤缺少输入时应报告阻塞，不能以删步骤冒充目标完成。"
        )
        picked = None
        selected_text = ""
        if _SKILL_ENHANCEMENT_AVAILABLE:
            reference_ids = " ".join(re.findall(r"10\.\d{4,9}/[\w.\-]+", reference_context))
            picked = self._select_skill(build_enriched_query(
                goal, data_desc + " " + references + " " + reference_ids, data_profile
            ))
            if picked is None:
                picked = self._select_skill(build_enriched_query(goal, data_desc, data_profile))
            if picked is not None:
                selected_text = load_skill_text(picked[2]["name"], knowledge_policy=
                    "generic_only" if getattr(self.kb, "generic_only", False) else "legacy",
                    source_review_manifest=getattr(self.kb, "source_review_manifest", None))
                user_prompt += "\n本任务匹配的方法参考（保留用户选择；偏差须有依据）：\n" + selected_text
        skill_id = picked[2]["name"] if picked is not None else None
        user_prompt += "\n" + FIGURE_CAPABILITIES
        if self._figure_requirements:
            user_prompt += "\n独立提取的作图需求（全部适用项需落实；缺外部实验值只说明限制）：\n" + json.dumps(
                [item.model_dump() for item in self._figure_requirements], ensure_ascii=False)

        def _prepare_initial(raw: dict) -> PlanDocument:
            plan = self._build_plan_candidate(
                raw, phase="initial", goal=goal,
                figure_requirements=self._figure_requirements,
                applied_skill=skill_id,
            )
            if picked is not None:
                score, declared_hits, _skill = picked
                plan.method_trace.selection_basis = [
                    *plan.method_trace.selection_basis,
                    f"按分析目标匹配到方法 Skill: {skill_id}"
                    f"（命中作者声明触发词 {declared_hits} 个，匹配分 {score}）",
                ]
            return plan

        draft = self._chat_plan(user_prompt, phase="initial", prepare_candidate=_prepare_initial)
        draft = self._apply_plan_postprocess(
            draft, skill_id, phase="initial", skill_text=selected_text or None
        )

        gaps = [item for item in draft.method_trace.method_requirements if item.get("status") != "planned"]
        if gaps:
            # One evidence-based planning decision, not a threshold-driven retry loop.
            review_skill_id = draft.method_trace.applied_skill
            reviewed_skill_text = load_skill_text(review_skill_id or "", knowledge_policy=
                "generic_only" if getattr(self.kb, "generic_only", False) else "legacy",
                    source_review_manifest=getattr(self.kb, "source_review_manifest", None))
            review_prompt = (
                "请审阅当前方法要求与能力缺口并自主修订完整计划 JSON。"
                "用户选择优先，不必照搬 Skill；对每项偏差在 method_trace.method_requirements 中保留"
                "原 tool/parameter/requested_value/source，填写 decision 和 decision_reason，"
                "说明选择适用实现、替代、not_applicable 或 blocked 的依据。"
                "未注册参数不得传给工具，无法落实的条件不能改状态假装支持；"
                "必要输入缺失须明确阻塞，不为接近论文结果计数改阈值。\n"
                f"{self._input_constraints}\n可执行 MCP 工具约束：\n{catalog}\n"
                f"{self._plan_capability_ctx(draft)}\n"
                f"方法参考全文：\n{reviewed_skill_text}"
                f"\n当前计划：\n{draft.to_json()}"
            )

            def _prepare_review(raw: dict) -> PlanDocument:
                return self._build_plan_candidate(
                    raw, phase="method_review", goal=goal,
                    figure_requirements=self._figure_requirements,
                    applied_skill=review_skill_id,
                )

            draft = self._chat_plan(review_prompt, phase="method_review",
                                    prepare_candidate=_prepare_review)
            draft = self._apply_plan_postprocess(draft, review_skill_id, phase="method_review")
        if not self.kb.has_curated():
            return self.reground(draft, goal, data_desc, data_profile)

        evidence = self._retrieve_step_evidence(draft, goal, data_desc, data_profile)
        plot_evidence = self._retrieve_plot_evidence(draft, goal, data_desc)
        evidence_prompt = self._evidence_prompt(evidence)
        for plot_id, rows in plot_evidence.items():
            if rows:
                evidence_prompt += f"\nPlot {plot_id} 图形证据:\n" + "\n".join(
                    f"- chunk_id={result.chunk_id} [{result.source_id}] {result.source_path}\n  {result.text[:1800]}"
                    for result in rows
                )
        if evidence_prompt:
            grounded_prompt = (
                "请根据逐步骤检索证据修订当前计划中的方法、业务参数、适用性说明和质量检查，"
                "保持工具名来自 MOA 目录、输入输出连续，并输出完整 JSON。"
                "证据只能支持方法决策，不能当作本次实验观察结果。不要自行编造文献标识。\n\n"
                f"{self._input_constraints}\n"
                f"可执行 MCP 工具约束:\n{self._tool_catalog_ctx()}\n\n"
                f"{self._plan_capability_ctx(draft)}\n"
                f"当前计划:\n{draft.to_json()}\n\n{evidence_prompt}"
            )
            # 保存applied_skill和强制修正信息
            saved_applied_skill = draft.method_trace.applied_skill
            saved_selection_basis = list(draft.method_trace.selection_basis)

            def _prepare_evidence(raw: dict) -> PlanDocument:
                return self._build_plan_candidate(
                    raw, phase="evidence_revision", goal=goal,
                    figure_requirements=self._figure_requirements,
                    applied_skill=saved_applied_skill,
                    selection_basis=saved_selection_basis,
                )

            draft = self._chat_plan(grounded_prompt, phase="evidence_revision",
                                    prepare_candidate=_prepare_evidence)
            # 应用后处理：工具修正 + workflow完整性检查（确定性注入后重新严格校验）
            draft = self._apply_plan_postprocess(
                draft, saved_applied_skill, phase="evidence_revision", full=True
            )
            evidence = self._retrieve_step_evidence(draft, goal, data_desc, data_profile)
            plot_evidence = self._retrieve_plot_evidence(draft, goal, data_desc)
        return self._attach_plot_evidence(
            self._attach_evidence(draft, evidence, self._step_evidence_states),
            plot_evidence, self._plot_evidence_states,
        )

    def revise(self, plan: PlanDocument, feedback: str, origin: str = "user") -> PlanDocument:
        """按来源修订计划。

        ``origin`` 区分真实用户意见与程序校验反馈；程序反馈不得再被包装成
        "用户修改意见"，避免把自动校验写进用户来源、或据此伪造用户要求。
        """
        from plan.figure_requirements import FIGURE_CAPABILITIES

        if origin not in {"user", "validation"}:
            raise ValueError("origin must be user or validation")
        if getattr(self, 'orchestrator', None) is not None:
            return self.orchestrator.revise_plan(plan, feedback=feedback, origin=origin)
        is_user = origin == "user"
        # 完整候选接受前不提交任何共享状态：来源与图形需求都先做独立副本，
        # 只有最后的确定性后处理校验通过才写回 self；失败时必须保留旧状态。
        working_provenance = deepcopy(self._provenance_snapshot(plan))
        had_figure_requirements = hasattr(self, "_figure_requirements")
        working_requirements = deepcopy(
            list(getattr(self, "_figure_requirements", None) or [])
        )
        if is_user:
            preamble = "用户对当前计划提出以下修改意见，请据此修订整个计划，仍然以完整 JSON 输出:"
            feedback_label = "用户修改意见"
        else:
            preamble = (
                "程序对当前计划做契约校验后发现不可执行项，请据此修订整个计划，"
                "仍然以完整 JSON 输出（这是程序校验反馈，不是用户意见）:"
            )
            feedback_label = "程序校验反馈"
        user_prompt = (
            f"{preamble}\n\n"
            f"{feedback_label}: {feedback}\n\n"
            f"{getattr(self, '_input_constraints', '')}\n"
            f"可执行 MCP 工具约束:\n{self._tool_catalog_ctx()}\n\n"
            f"{self._plan_capability_ctx(plan)}\n"
            f"当前计划 JSON:\n{plan.to_json()}\n\n"
            "如决策标记 stale，必须重新审阅当前步骤，填写反馈提供的 reviewed_step_fingerprint 和 review_reason；"
            "重写最终工具身份、backend、parameters及理由，不能简单沿用旧决策。\n"
            "修订后必须逐步核对输入 artifact 的实际类型；禁止用 metadata、feature table、"
            "normalized table 代替 MS2 MGF。没有有效 MGF 时，只能删除依赖 MGF 的步骤或选择真实存在的 MGF。"
            + "\n" + FIGURE_CAPABILITIES
            + "\n" + self._REUSE_AND_GROUP_GUIDANCE
            + "\n" + self._statistical_workflow_ctx(plan, user_feedback=feedback if is_user else None)
            + "\n响应须包含完整figure_requirements，保留全部原始参考需求身份。"
              "适用性、reason、source_step和plot_config_hint由你结合真实输入与已规划上游明确修订，"
              "不能只在visualizations中作选择却省略figure_requirements。"
              "可由已规划步骤生成的中间产物不等于缺少外部实测；未知外部测量不能伪造。"
              "图件source_step须绑定本次修订后的真实步骤号。"
        )
        phase = "user_revision" if is_user else "contract_revision"

        def _prepare_revision(raw: dict) -> PlanDocument:
            candidate = self._build_plan_candidate(
                raw, phase=phase,
                goal=getattr(self, "_original_goal", plan.goal),
                applied_skill=plan.method_trace.applied_skill,
                provenance_plan=plan,
            )
            if not is_user:
                from plan.validate_tools import _default_statistical_workflow_errors, PlanConstraintError

                failures = _default_statistical_workflow_errors(
                    json.loads(candidate.to_json()), getattr(self, "_data_profile", None))
                if failures:
                    raise PlanConstraintError(failures, candidate=json.loads(candidate.to_json()),
                                              phase=phase, origin="validation")
            return candidate

        revised = self._chat_plan(user_prompt, phase=phase, prepare_candidate=_prepare_revision)
        # 来源由程序按真实调用方记录；模型自述的用户要求已在 sanitize 中清空。
        self._append_provenance(
            working_provenance,
            self._provenance_record(
                "user_feedback" if is_user else "program_validation",
                feedback,
                "user" if is_user else "program_validation",
                classify_group_requirement(feedback) if is_user else "",
            ),
        )
        # 合并"累积来源 + 被修订计划已有来源"，避免修订丢掉此前的真实用户/程序来源。
        revised.method_trace.input_provenance = deepcopy(working_provenance)
        if working_requirements:
            # Keep the extracted scope, but allow evidence-based rendering choices
            # from the planner's revision to replace initial suggestions.
            for requirement in working_requirements:
                missing_observations = requirement.plot_config_hint.get("unavailable_observations")
                for candidates in (revised.figure_requirements, revised.visualizations):
                    same_kind = [v for v in candidates if v.chart_type == requirement.chart_type]
                    match = next((v for v in same_kind
                                  if v.reference_panel == requirement.reference_panel), None)
                    # A panel citation can be reformatted during revision. A
                    # unique chart is still the same request; ambiguous charts
                    # must retain their separate configurations.
                    if match is None:
                        def panel_tokens(value):
                            normalized = re.sub(r"[\s().*]", "", value).casefold()
                            return set(re.findall(r"s?\d+[a-z]?", normalized))
                        compatible = [v for v in same_kind
                                      if not v.reference_panel or not requirement.reference_panel
                                      or panel_tokens(v.reference_panel) & panel_tokens(requirement.reference_panel)]
                        if len(compatible) == 1:
                            match = compatible[0]
                    if match is not None:
                        requirement.plot_config_hint.update(match.plot_config_hint)
                        if candidates is revised.figure_requirements:
                            requirement.applicability = match.applicability
                            requirement.reason = match.reason
                            requirement.source_step = match.source_step
                if missing_observations:
                    # No new user measurements arrive during a plan revision.
                    requirement.applicability = "blocked"
                    requirement.reason = str(missing_observations)
                    requirement.plot_config_hint["unavailable_observations"] = missing_observations
            revised.figure_requirements = list(working_requirements)
        revised.method_trace.execution_transformations = deepcopy(
            plan.method_trace.execution_transformations
        )
        if plan.method_trace.applied_skill:
            revised = self._apply_plan_postprocess(
                revised, plan.method_trace.applied_skill, phase=phase
            )
        # 后处理校验全部通过，才提交来源与图形需求状态。
        self._provenance = working_provenance
        if had_figure_requirements:
            self._figure_requirements = working_requirements
        return revised

    # ------------------------------------------------------------------ 自主重规划

    @staticmethod
    def _preserve_equivalent_metadata_bindings(raw: dict, original_plan, diagnostic: dict, executed) -> list[dict]:
        """Treat an explicit spelling of the same auto-resolved column as an alias.

        Actual role/sample changes remain scientific changes. Only bindings
        proven equal by the real step6 resolver on program-read metadata are
        restored to the already executed representation for stable reuse.
        """
        from plan.type_repair import find_entry, step_params
        from src.metadata_roles import resolve_metadata_roles as _resolve_metadata_roles
        import pandas as pd

        design = (diagnostic.get("data_inventory") or {}).get("sample_design") or {}
        if design.get("status") != "observed" or not isinstance(design.get("value"), list):
            return []
        metadata = pd.DataFrame(design["value"])
        completed = {(item.get("phase"), row.get("step_number"))
                     for item in (executed or []) for row in item.get("steps", [])}
        originals = {(step.phase, step.step_number): step for step in original_plan.steps}
        records = []
        for step in raw.get("steps") or []:
            key = (step.get("phase"), step.get("step_number"))
            if key not in completed or key not in originals:
                continue
            for tool in step.get("tools") or []:
                entry = find_entry(step.get("stage", ""), tool)
                if not entry or entry.get("module") != "02_pre_statistics":
                    continue
                before = step_params(originals[key].model_dump(), entry)
                after = step_params(step, entry)
                try:
                    old_roles, old_sample, old_role = _resolve_metadata_roles(metadata, [],
                        sample_column=before.get("sample_column"), role_column=before.get("role_column"))
                    new_roles, new_sample, new_role = _resolve_metadata_roles(metadata, [],
                        sample_column=after.get("sample_column"), role_column=after.get("role_column"))
                except (ValueError, KeyError):
                    continue
                if old_roles is None or old_roles != new_roles or old_sample != new_sample or old_role != new_role:
                    continue
                for parameter in ("sample_column", "role_column"):
                    if before.get(parameter) == after.get(parameter):
                        continue
                    previous = after.get(parameter)
                    if parameter in before:
                        after[parameter] = before[parameter]
                    else:
                        after.pop(parameter, None)
                    for decision in (raw.get("method_trace") or {}).get("tool_decisions") or []:
                        if decision.get("step_number") == step.get("step_number"):
                            values = decision.get("parameters") or {}
                            if parameter in before:
                                values[parameter] = before[parameter]
                            else:
                                values.pop(parameter, None)
                    records.append({"step": step.get("step_number"), "tool": tool, "parameter": parameter,
                                    "explicit_value": previous, "preserved_value": before.get(parameter),
                                    "resolved_sample_column": old_sample, "resolved_role_column": old_role,
                                    "reason": "same actual metadata resolver result; representation only"})
        return records

    @staticmethod
    def _diagnostic_fact_lines(diagnostic: dict, *, prefix: str = "") -> list[str]:
        """Flatten the fact tree (value/status/source/method/unit/scope) to audit lines."""
        lines: list[str] = []

        def compact(value):
            # The full diagnostic stays on disk. Keep prompt payload bounded,
            # including its explicit count, rather than repeating matrix vectors.
            if isinstance(value, list):
                if len(value) > 20:
                    return {"item_count": len(value), "preview": [compact(v) for v in value[:12]],
                            "remaining_items": len(value) - 12, "full_value": "diagnostic artifact"}
                return [compact(v) for v in value]
            if isinstance(value, dict):
                if len(value) > 40:
                    items = list(value.items())
                    return {"item_count": len(value),
                            "preview": {key: compact(v) for key, v in items[:12]},
                            "remaining_items": len(value) - 12,
                            "full_value": "scientific_diagnostic.json"}
                return {key: compact(v) for key, v in value.items()}
            if isinstance(value, str) and len(value) > 6000:
                return {"character_count": len(value), "preview": value[:1500],
                        "full_value": "scientific_diagnostic.json"}
            return value

        def walk(node, path: str) -> None:
            if isinstance(node, dict):
                if {"value", "status"} <= set(node):
                    detail = (f"{path}: {json.dumps(compact(node.get('value')), ensure_ascii=False, default=str)}"
                              f" [{node.get('status') or 'observed'}")
                    for key in ("source", "method", "unit", "scope"):
                        if node.get(key):
                            detail += f"; {key}={compact(node[key])}"
                    lines.append(detail + "]")
                    return
                for key, value in node.items():
                    walk(value, f"{path}.{key}" if path else str(key))
            elif isinstance(node, list):
                shown = node[:12] if len(node) > 20 else node
                if len(shown) < len(node):
                    states = {}
                    for value in node:
                        if isinstance(value, dict):
                            status = value.get("status") or "unspecified"
                            states[status] = states.get(status, 0) + 1
                    lines.append(f"{path}: record_count={len(node)}, preview_count={len(shown)}, "
                                 f"status_counts={states}; full records in scientific_diagnostic.json")
                for index, value in enumerate(shown):
                    walk(value, f"{path}[{index}]")

        walk(diagnostic, prefix)
        return lines

    @staticmethod
    def _observed_groups(diagnostic: dict) -> dict:
        inventory = diagnostic.get("data_inventory") if isinstance(diagnostic, dict) else None
        fact = inventory.get("biological_groups") if isinstance(inventory, dict) else None
        value = fact.get("value") if isinstance(fact, dict) else None
        return value if isinstance(value, dict) else {}

    @staticmethod
    def _plan_change_summary(original: PlanDocument, revised: PlanDocument) -> list[str]:
        """Deterministic diff between the original and replanned steps/phases."""
        changes: list[str] = []
        old = {(s.phase or "", s.step_number): s for s in original.steps}
        new = {(s.phase or "", s.step_number): s for s in revised.steps}
        for key in sorted(set(old) | set(new)):
            phase, step_number = key
            if key not in old:
                changes.append(f"新增步骤 {step_number}（{phase or '-'}）: {new[key].description}")
                continue
            if key not in new:
                changes.append(f"移除步骤 {step_number}（{phase or '-'}）: {old[key].description}")
                continue
            before, after = old[key], new[key]
            if set(before.tools) != set(after.tools):
                changes.append(f"步骤 {step_number} 工具变化: {before.tools} -> {after.tools}")
            if before.tool_parameters != after.tool_parameters:
                changes.append(
                    f"步骤 {step_number} 参数变化: "
                    f"{json.dumps(before.tool_parameters, ensure_ascii=False, default=str)} -> "
                    f"{json.dumps(after.tool_parameters, ensure_ascii=False, default=str)}"
                )
        if original.ordered_phases() != revised.ordered_phases():
            changes.append(f"阶段变化: {original.ordered_phases()} -> {revised.ordered_phases()}")
        return changes

    def _enforce_group_design(self, original: PlanDocument, revised: PlanDocument) -> list[str]:
        """Keep metadata labels immutable and delegate analysis groups to the shared rule.

        Under ``preserve_input`` the original sample labels/roles never change, but
        an evidence-supported analysis mapping is a scientific decision handled by
        the same ``_group_mapping_error`` used by generation and validation. A
        mapping that fails that shared check is reported to the caller instead of
        being silently removed, and a valid mapping is never discarded.
        """
        adjustments: list[str] = []
        policy = original.group_design_policy or "preserve_input"
        if revised.group_design_policy not in {"", policy}:
            adjustments.append(
                f"分组策略恢复为原计划的 {policy!r}（模型输出 {revised.group_design_policy!r}）"
            )
        revised.group_design_policy = policy
        if policy != "preserve_input":
            return adjustments
        from plan.validate_tools import PlanConstraintError, _group_mapping_error

        payload = json.loads(revised.to_json())
        data_profile = getattr(self, "_data_profile", None) or {}
        groups = list(data_profile.get("biological_groups") or [])
        violations: list[dict] = []
        for step in payload.get("steps", []):
            for tool, params in (step.get("tool_parameters") or {}).items():
                if not isinstance(params, dict) or "group_mapping" not in params:
                    continue
                if not groups:
                    adjustments.append(
                        f"步骤 {step.get('step_number')} 保留分析分组映射；"
                        "当前没有可验证的metadata分组事实，原始标签不变"
                    )
                    continue
                violation = _group_mapping_error(
                    payload, step, tool, params["group_mapping"], groups, data_profile)
                if violation is None:
                    adjustments.append(
                        f"步骤 {step.get('step_number')} 的分析分组映射按共享校验保留；原始metadata标签不变"
                    )
                else:
                    violations.append(violation)
        if violations:
            raise PlanConstraintError(
                violations, candidate=payload,
                phase="replan_from_diagnostics", origin="host",
            )
        return adjustments

    def _replan_prompt(self, original_plan: PlanDocument, diagnostic: dict,
                       facts: list[str], group_facts: dict, catalog: str,
                       executed: list[dict] | None = None) -> str:
        from plan.figure_requirements import FIGURE_CAPABILITIES
        from plan.method_packages import method_package_references

        package_context = dict(getattr(self.kb, "knowledge_context", {}) or {})
        package_context["analysis_context"] = self.analysis_context
        package_references = method_package_references(package_context)
        constraints = getattr(self, "_input_constraints", "")
        limitations = diagnostic.get("limitations") if isinstance(diagnostic, dict) else []
        limitations_preview = (list(limitations[:12]) + [{"remaining_items": len(limitations) - 12,
                                "full_value": "scientific_diagnostic.json:limitations"}]
                              if isinstance(limitations, list) and len(limitations) > 20 else limitations)
        phase_id = str(diagnostic.get("phase_id") or "") if isinstance(diagnostic, dict) else ""
        executed_block = ""
        if executed:
            executed_block = (
                "已完成阶段与步骤（不可变输入事实）:\n"
                + json.dumps(executed, ensure_ascii=False, default=str)
                + "\n"
            )
        return (
            "这是同一分析任务在 B 执行探索阶段后的**自主重规划**。"
            "请依据下方 B 的实测诊断事实修订完整全过程计划，包含已完成的上游步骤和后续步骤。"
            "已完成步骤继续作为数据来源记录，程序自动复用有效产物，无需重复执行；"
            "不能因为步骤已经完成就删除它或重新编号。\n\n"
            f"原始科学目标（不可更改）: {original_plan.goal}\n"
            f"任务语境（程序持有，不由重规划改变）: {getattr(self, 'analysis_context', original_plan.analysis_context)}\n"
            + (("本任务实际参考资料（需审查适用性，不等于本次观测）:\n"
                + getattr(self, "_task_reference_context", "") + "\n")
               if getattr(self, "analysis_context", original_plan.analysis_context) == "expert" else "")
            + f"触发重规划的阶段: {phase_id or '-'}\n"
            f"metadata 原始分组事实（不可更改；PCA/HCA 只能说明组间相似性）: "
            f"{json.dumps(group_facts, ensure_ascii=False)}\n"
            f"分组策略: {original_plan.group_design_policy or 'preserve_input'}\n"
            f"重规划预算（程序限制，不可调高）: {original_plan.replanning_budget}\n"
            + self._REUSE_AND_GROUP_GUIDANCE
            + "\n"
            + executed_block
            + (f"{constraints}\n" if constraints else "")
            + "B 的实测科学诊断（权威事实，缺失项不得编造为数值）:\n"
            + "有限试处理证据（候选输出仅作诊断；正式步骤必须重新处理全量原始输入，"
              "不得引用 trials 目录；质量不可区分时保持 unresolved）:\n"
            + json.dumps(diagnostic.get("trial_evidence") or {}, ensure_ascii=False) + "\n"
            + ("\n".join(f"- {line}" for line in facts) if facts else "- （诊断没有可用事实）")
            + "\n"
            + (f"诊断限制: {json.dumps(limitations_preview, ensure_ascii=False)}\n" if limitations else "")
            + "\n"
            + f"可执行 MCP 工具约束:\n{catalog}\n\n"
            + f"原计划 JSON:\n{original_plan.to_json()}\n\n"
            + "重规划要求:\n"
            + "1. 输出完整的 PlanDocument JSON；保留尚未执行且仍然有效的步骤，删除或替换被诊断否定"
              "的步骤，必要时新增步骤。步骤之间输入/输出必须连续，工具名必须逐字来自工具目录。\n"
            + "2. 已完成且仍有效的步骤保留稳定 phase、step_number、tools、参数与输入输出。"
              "只有新的实测诊断否定上游条件时才修改上游，必须在 replan_records 记录具体事实和理由；"
              "reasons 必须逐一写明所改参数的原名、新名、值、单位与依据；"
              "添加下游处理不能作为无关上游参数改动的理由。"
              "程序将使受影响阶段及其下游产物失效并在预算内重算，禁止为了更高模型分数反复重试。\n"
            + "提峰工具附带的source_signal_observation来自当前原始MS1，独立于已保留特征，"
              "不是外部评价答案。核对其采样范围、角色与秒/分钟单位，审查过滤下限是否有当前依据；"
              "局部FWHM不是完整峰持续时间，不能直接代替resolver范围。若实际短峰证据与先验排噪理由"
              "不一致，说明不确定性，选择有界调查或有依据地修订上游，而不是自动提高阈值。\n"
            + "若新增 kNN 缺失值处理，role_column 必须使用 metadata 实际可解析的语义角色列（如 SampleType 或 Role，值为 sample/qc/blank）；"
              "is_qc 仅是布尔标志，不能作为 kNN 的三分类角色列。\n"
            + "3. 每步保留或填写 `phase`；保持 execution_strategy、exploration_phase、"
              "replanning_budget、group_design_policy 与原计划一致，不得自行放宽预算或改动分组策略。\n"
            + "4. 不得因数据不足而删除必需分析后声称完成；无法回答的问题写入 risks/assumptions 并说明限制。\n"
            + "5. 在 `replan_records` 中记录本次调整：adopted_methods（采用的方法与参数）、"
              "diagnostic_facts（依据的实测事实）、deferred_methods（放弃或延后的方法）、"
              "unanswered_questions（仍无法回答的问题）、plan_changes（与原计划相比的变化）、"
              "reasons（决策理由）。\n"
            + "6. 只依据上述实测事实和通用方法依据，不得为了接近任何论文结果而调参或改阈值。\n"
            + "适用性修订：当前输入已观测为不满足某方法前提时，不能仅在risks承诺将来fallback而保留"
              "同一非法参数。论文参考方法与旧草稿不等于无条件原始用户硬约束；保留真正的固定方法与"
              "禁止变换要求。对未执行步骤，A可依据同source的已核验数值域与科学依据显式修订方法，"
              "记录replan_records中的原参数、新参数、来源、偏差与理由并接受后续审阅；也可选择真实"
              "可执行且有依据的前置处理。数值可行性不是自动方法推荐，不允许伪计数/零改NaN等静默"
              "回退。若无可行且满足硬要求的方法，应如实说明阻塞。\n"
            + "host已核验的读表结构/有限性属于完成的观测，不必创建无操作的业务工具步骤；"
              "归一化不是identity检查。无科学操作的待执行检查占位可移除并记录理由，但保留真实"
              "已完成步骤的稳定身份及必需分析。\n"
            + "7. 以 JSON 输出，不要输出 JSON 之外的任何文字。\n"
            + (("\n专家任务已启用的方法参考（以当前数据验证适用性）：\n" + package_references)
               if package_references else "")
            + FIGURE_CAPABILITIES
        )

    def replan_from_diagnostics(self, original_plan: PlanDocument,
                                scientific_diagnostic: dict,
                                goal: str | None = None,
                                data_profile: dict | None = None,
                                *, executed: list[dict] | None = None) -> PlanDocument:
        if getattr(self, 'orchestrator', None) is not None:
            return self.orchestrator.run_replan(original_plan, scientific_diagnostic,
                goal=goal, data_profile=data_profile, executed=executed)
        return self._replan_from_diagnostics(original_plan, scientific_diagnostic,
            goal=goal, data_profile=data_profile, executed=executed)

    def _replan_from_diagnostics(self, original_plan: PlanDocument,
                                scientific_diagnostic: dict,
                                goal: str | None = None,
                                data_profile: dict | None = None,
                                *, executed: list[dict] | None = None) -> PlanDocument:
        """Replan the complete downstream analysis from B's observed facts.

        Reuses the initial planner's system prompt, tool catalog, parameter
        validation and provenance tracking. The returned ``PlanDocument`` is a
        validated full plan with ``plan_version`` incremented, bounded budget and
        unchanged ``preserve_input`` group design. Reasons are recorded in
        ``replan_records``/``method_trace``.

        ``executed`` lists the already-completed phases/steps; they are passed to
        the model as immutable facts. The orchestrator additionally rejects any
        replan that rewrites them (dependency invalidation is not yet supported).
        """
        if data_profile is not None:
            self._data_profile = data_profile
        if not isinstance(original_plan, PlanDocument):
            original_plan = PlanDocument(**dict(original_plan))
        if (getattr(self, 'orchestrator', None) is not None
                and original_plan.plan_version > original_plan.replanning_budget):
            raise RuntimeError('replanning_budget exhausted')
        fixed_goal = (goal or getattr(self, "_original_goal", "") or original_plan.goal).strip()
        self._original_goal = fixed_goal or original_plan.goal
        diagnostic = scientific_diagnostic if isinstance(scientific_diagnostic, dict) else {}
        from plan.validate_tools import PlanConstraintError
        from plan.diagnostic import materialized_source_bindings
        self._data_profile = deepcopy(getattr(self, "_data_profile", None) or {})
        current_bindings = materialized_source_bindings(diagnostic)
        self._data_profile["materialized_inputs"] = current_bindings
        self._source_bindings = {**getattr(self, "_source_bindings", {}), **current_bindings}
        facts = self._diagnostic_fact_lines(diagnostic)
        if current_bindings:
            facts.append("当前已物化输入绑定（matrix_schema仅属于其对应产物；原始输入schema不可全局复用）："
                         + json.dumps(current_bindings, ensure_ascii=False))
        group_facts = self._observed_groups(diagnostic)

        provenance = self._provenance_snapshot(original_plan)
        self._provenance = provenance
        self._record_provenance(
            "scientific_diagnostic",
            json.dumps({"phase_id": diagnostic.get("phase_id"), "facts": facts},
                       ensure_ascii=False, default=str),
            "agent_b",
        )

        prompt = self._replan_prompt(
            original_plan, diagnostic, facts, group_facts, self._tool_catalog_ctx(),
            executed=executed,
        )
        prompt += "\n" + self._plan_capability_ctx(original_plan)

        def _prepare_replan(raw: dict) -> PlanDocument:
            from plan.patch import PlanPatch, PatchApplyError, apply_plan_patch, renumber_replanned_plan
            if "operations" in raw or "full_replace_plan" in raw:
                completed_for_patch = {(item.get("phase"), row.get("step_number"))
                    for item in (executed or []) for row in item.get("steps", [])}
                patch = PlanPatch.model_validate(raw)
                if not any(operation.op == 'append_replan_record' for operation in patch.operations):
                    raise PlanConstraintError([{'type': 'replan_record', 'status': 'error',
                        'note': 'Diagnostic PlanPatch requires append_replan_record with facts and reasons.'}],
                        candidate=raw, phase='replan_from_diagnostics')
                for operation in patch.operations:
                    if operation.op == 'append_replan_record':
                        record = operation.data.get('record', operation.data)
                        if not record.get('trigger_phase'):
                            record['trigger_phase'] = str(diagnostic.get('phase_id') or '')
                try:
                    applied = apply_plan_patch(original_plan, patch,
                        completed_keys=completed_for_patch, replanning=True)
                except PatchApplyError as exc:
                    raise PlanConstraintError([{'type': 'patch', 'status': 'error',
                        'operation_index': exc.operation_index, 'note': str(exc)}],
                        candidate=original_plan.model_dump(mode='json'), phase='replan_from_diagnostics') from exc
                raw = json.loads(applied.to_json())
            if getattr(self, 'orchestrator', None) is not None:
                locked = ('goal', 'analysis_context', 'execution_strategy', 'exploration_phase',
                          'replanning_budget', 'group_design_policy', 'plan_version')
                # CorePlannerAgent may return a deliberately light route. Missing
                # host-owned fields inherit the immutable original contract.
                for field in locked:
                    raw.setdefault(field, getattr(original_plan, field))
                raw.setdefault('method_trace', {})
                if isinstance(raw['method_trace'], dict):
                    raw['method_trace'].setdefault(
                        'input_provenance', original_plan.method_trace.input_provenance
                    )
                    current_decisions = raw['method_trace'].get('tool_decisions') or []
                    decision_keys = {
                        (item.get('step_number'), item.get('selected_tool'))
                        for item in current_decisions if isinstance(item, dict)
                    }
                    raw['method_trace']['tool_decisions'] = [
                        *current_decisions,
                        *[dict(item) for item in original_plan.method_trace.tool_decisions
                          if (item.get('step_number'), item.get('selected_tool')) not in decision_keys],
                    ]
                changed = [field for field in locked if raw.get(field) != getattr(original_plan, field)]
                incoming_provenance = (raw.get('method_trace') or {}).get('input_provenance', [])
                if incoming_provenance not in [original_plan.method_trace.input_provenance,
                                               self._provenance_snapshot(original_plan)]:
                    changed.append('method_trace.input_provenance')
                if changed:
                    raise PlanConstraintError([{'type': 'host_contract', 'status': 'error',
                        'note': 'Replanning changed locked fields: ' + ', '.join(changed)}],
                        candidate=raw, phase='replan_from_diagnostics')
            metadata_aliases = self._preserve_equivalent_metadata_bindings(
                raw, original_plan, diagnostic, executed)
            candidate = self._build_plan_candidate(
                raw, phase="replan_from_diagnostics", goal=self._original_goal,
                provenance_plan=original_plan,
            )
            if getattr(self, 'orchestrator', None) is not None:
                from plan.validate_tools import _apply_skill_postprocess
                skills = list(dict.fromkeys([*([original_plan.method_trace.applied_skill]
                    if original_plan.method_trace.applied_skill else []), *original_plan.method_trace.applied_skills]))
                if skills:
                    candidate = _apply_skill_postprocess(candidate, skills, phase='replan_skill_merge', kb=self.kb)
            if metadata_aliases:
                candidate.method_trace.execution_transformations.append(MethodTransformation(
                    kind="execution_adjustment", summary="Preserved executed equivalent metadata binding",
                    reason=json.dumps(metadata_aliases, ensure_ascii=False)))
            from plan import validate_tools
            completed_keys = {(item.get("phase"), row.get("step_number"))
                              for item in (executed or []) for row in item.get("steps", [])}
            candidate_keys = {(step.phase, step.step_number) for step in candidate.steps}
            missing_completed = completed_keys - candidate_keys
            if missing_completed:
                raise validate_tools.PlanConstraintError([{
                    "step": number, "tool": "completed_step_contract", "status": "error",
                    "note": f"完整全过程计划缺少已完成步骤 {number}（phase={phase}）。"
                            "保留稳定 phase/step_number 及上游产物来源，不能只输出待办步骤或重新编号。"
                            "有新诊断依据时可修改原步骤的方法或参数，程序会使真正受影响产物失效。"
                } for phase, number in sorted(missing_completed)],
                    candidate=json.loads(candidate.to_json()), phase="replan_from_diagnostics")
            from plan.diagnostic import finite_input_issues
            finite_issues = finite_input_issues(candidate.steps, diagnostic,
                                                completed_keys=completed_keys)
            if finite_issues:
                raise validate_tools.PlanConstraintError(
                    finite_issues, candidate=json.loads(candidate.to_json()),
                    phase="replan_from_diagnostics")
            payload = (validate_tools.compile_semantic_plan(json.loads(candidate.to_json()), preserve_step_numbers=True)
                if getattr(self, 'orchestrator', None) is not None
                else validate_tools.compile_semantic_plan(json.loads(candidate.to_json())))
            try:
                payload = validate_tools.to_mcp_plan(payload)
            except validate_tools.UnsupportedToolParameterError as exc:
                raise validate_tools.PlanConstraintError([{
                    "step": 0, "status": "error", "type": "tool_parameters",
                    "tool": "tool_parameters", "note": str(exc),
                }], candidate=payload, phase="replan_from_diagnostics") from exc
            from plan.type_repair import find_entry, step_params
            originals = {(step.phase, step.step_number): step for step in original_plan.steps}
            current_records = [record for record in candidate.replan_records
                               if record.version > original_plan.plan_version]
            rationale = "\n".join(reason for record in current_records for reason in record.reasons)
            evidence = any(record.diagnostic_facts for record in current_records)
            unexplained = []
            for step in payload.get("steps", []):
                key = (step.get("phase"), step.get("step_number"))
                if key not in completed_keys or key not in originals:
                    continue
                previous = originals[key].model_dump()
                for tool in step.get("tools", []):
                    entry = find_entry(step.get("stage", ""), tool)
                    if entry is None:
                        continue
                    before = step_params(previous, entry)
                    after = step_params(step, entry)
                    from plan.diagnostic import changed_scientific_parameters
                    changed = changed_scientific_parameters(before, after)
                    missing_reasons = sorted(name for name in changed
                                             if not evidence or name.rsplit(".", 1)[-1] not in rationale)
                    if missing_reasons:
                        unexplained.append({"step": step.get("step_number"), "tool": tool,
                            "status": "error", "type": "completed_parameter_change",
                            "note": "已完成步骤的科学参数发生改变，但当前 replan_records.reasons 未逐一解释: "
                                    + ", ".join(missing_reasons)
                                    + "。请保留原参数，或明确说明每个改动的值、单位与本次诊断依据；"
                                      "不得用添加下游缺失处理的理由替代上游对齐/峰检测参数理由。"})
            if unexplained:
                raise validate_tools.PlanConstraintError(unexplained, candidate=payload,
                                                        phase="replan_from_diagnostics")
            payload = validate_tools.compile_registered_plot_specs(payload)
            payload = validate_tools.enrich_plan_contracts(payload)
            from plan.trial import record_trial_selection
            selected_trials = record_trial_selection(diagnostic.get("trial_evidence") or {},
                (payload.get("method_trace") or {}).get("tool_decisions") or [])
            for decision in (payload.get("method_trace") or {}).get("tool_decisions") or []:
                if decision.get("stage") in {"data_conversion", "feature_detection"}:
                    decision["trial_evidence"] = list(selected_trials.values())
            violations = [item for item in validate_tools.validate_mcp_plan(payload, data_profile=self._data_profile)
                          if item.get("status") != "ok" and item.get("type") != "tool_decision"]
            if violations:
                raise validate_tools.PlanConstraintError(violations, candidate=payload,
                                                        phase="replan_from_diagnostics")
            if getattr(self, 'orchestrator', None) is not None:
                numbered, _step_number_map = renumber_replanned_plan(payload, completed_keys)
                return numbered
            return PlanDocument.model_validate(payload)

        if getattr(self, "orchestrator", None) is not None:
            completed_keys = {(item.get("phase"), row.get("step_number"))
                              for item in (executed or []) for row in item.get("steps", [])}
            core = self.orchestrator.role_agents["core_planner"]
            role_inputs = {
                "goal": self._original_goal, "data_desc": getattr(self, "_input_constraints", ""),
                "data_profile": self._data_profile, "analysis_context": self.analysis_context,
                "tool_catalog": self._tool_catalog_ctx(),
                "knowledge_brief": getattr(self, "_knowledge_brief", {}).model_dump(mode="json")
                    if hasattr(getattr(self, "_knowledge_brief", None), "model_dump") else {},
                "current_plan": json.loads(original_plan.to_json()),
                "completed_steps": executed or [], "scientific_diagnostic": diagnostic,
            }
            last_errors = []
            revised = None
            for attempt in range(3):
                role_inputs["validation_errors"] = last_errors
                patch = core.replan(role_inputs)
                candidate_raw = patch.model_dump(mode="json") if hasattr(patch, "model_dump") else dict(patch)
                try:
                    revised = _prepare_replan(candidate_raw)
                    break
                except PlanConstraintError as exc:
                    last_errors = exc.violations
                    if attempt == 2:
                        raise
            if revised is None:
                raise RuntimeError("CorePlannerAgent exhausted replan validation budget")
        else:
            revised = self._chat_plan(prompt, phase="replan_from_diagnostics",
                                      prepare_candidate=_prepare_replan)
        applied_skill = original_plan.method_trace.applied_skill
        if getattr(self, 'orchestrator', None) is None and applied_skill:
            revised = self._apply_plan_postprocess(
                revised, applied_skill, phase="replan_from_diagnostics"
            )

        # Scientific decision review occurs after the bounded plan-response
        # validation, never recursively inside its candidate callback. A
        # concern-triggered revision is validated by the SAME ``_prepare_replan``
        # guard so completed-step reasons, invalidation and metadata-group policy
        # cannot be bypassed.
        from plan.tool_decisions import decision_errors
        replan_orchestrator = getattr(self, 'orchestrator', None)
        if replan_orchestrator is not None:
            review_inputs = {**role_inputs, 'data_desc': getattr(self, '_input_constraints', '')}
            stale_steps = sorted({item.get('step') for item in decision_errors(json.loads(revised.to_json()))
                                  if item.get('step')})
            if stale_steps:
                revised = replan_orchestrator.review_core(revised, review_inputs,
                    prepare=_prepare_replan, review_steps=stale_steps)
            from plan.patch import renumber_replanned_plan
            revised, number_map = renumber_replanned_plan(revised, completed_keys)
            from plan.tool_decisions import bind_review_contracts, step_fingerprint
            old_steps = {step.step_number: step for step in original_plan.steps}
            needs_visualization = (set(old_steps) != {step.step_number for step in revised.steps}
                or any(old_steps.get(step.step_number) is None or
                       step_fingerprint(old_steps[step.step_number].model_dump()) != step_fingerprint(step.model_dump())
                       for step in revised.steps))
            if needs_visualization:
                revised = replan_orchestrator.visualize(revised, review_inputs, number_map=number_map,
                    original_requirements=[item.model_dump(mode='json') for item in original_plan.figure_requirements])
            # Always run the same runtime guards after generated visualization fields.
            revised = _prepare_replan(revised.model_dump(mode='json'))
        elif decision_errors(json.loads(revised.to_json())):
            print("  [A] 正在审阅诊断重规划后的工具决策……", flush=True)
            revised = self.review_tool_decisions(
                revised, prepare_revision=_prepare_replan,
                revision_context=(
                    "这是对诊断重规划结果的审阅修订：保留已完成步骤的稳定 phase/step_number 与上游产物来源；"
                    "对已完成步骤科学参数或输入的任何改动，都必须在 replan_records 中逐项写明原名、新值、"
                    "单位与本次诊断依据；"
                    "保持 execution_strategy/exploration_phase/replanning_budget/group_design_policy 与原计划一致；"
                    "保留原始目标、任务语境与来源边界。\n"
                    + (f"{self._input_constraints}\n" if getattr(self, "_input_constraints", "") else "")
                    + f"可执行 MCP 工具约束:\n{self._tool_catalog_ctx()}\n"
                ),
            )

        adjustments = self._enforce_group_design(original_plan, revised)
        # Program-owned staged contract: bounded budget and stable version history.
        revised.execution_strategy = original_plan.execution_strategy
        revised.exploration_phase = original_plan.exploration_phase
        revised.replanning_budget = original_plan.replanning_budget
        revised.plan_version = original_plan.plan_version + 1

        changes = self._plan_change_summary(original_plan, revised)
        model_records = [record for record in revised.replan_records
                         if record.version > original_plan.plan_version]
        for record in model_records:
            record.version = revised.plan_version
            if not record.trigger_phase:
                record.trigger_phase = str(diagnostic.get("phase_id") or "")
        program_record = ReplanRecord(
            version=revised.plan_version,
            trigger_phase=str(diagnostic.get("phase_id") or original_plan.exploration_phase or ""),
            adopted_methods=[
                f"{step.step_number}. {step.description} | tools={step.tools} "
                f"| parameters={json.dumps(step.tool_parameters, ensure_ascii=False, default=str)}"
                for step in revised.steps
            ],
            diagnostic_facts=facts,
            deferred_methods=[
                method for record in model_records for method in record.deferred_methods
            ],
            unanswered_questions=list(dict.fromkeys([
                *[item for record in model_records for item in record.unanswered_questions],
                *(str(item) for item in (diagnostic.get("limitations") or [])),
            ])),
            plan_changes=list(dict.fromkeys(
                [*[item for record in model_records for item in record.plan_changes], *changes]
            )),
            reasons=list(dict.fromkeys([
                *[item for record in model_records for item in record.reasons],
                *adjustments,
                f"依据 {len(facts)} 条实测诊断事实重规划，产生 {len(changes)} 项计划变化",
            ])),
        )
        revised.replan_records = [*original_plan.replan_records, *model_records, program_record]
        for item in adjustments:
            revised.method_trace.execution_transformations.append(MethodTransformation(
                kind="parameter_override", summary=item,
                reason="preserve_input: metadata 原始分组不可变",
            ))
        revised.method_trace.selection_basis = list(dict.fromkeys([
            *revised.method_trace.selection_basis,
            f"依据 {program_record.trigger_phase or '探索阶段'} 的实测诊断自主重规划（plan_version="
            f"{revised.plan_version}，预算 {revised.replanning_budget}）",
        ]))
        revised.method_trace.input_provenance = self._provenance_snapshot(original_plan)
        from plan.citations import sanitize_plan_references
        revised = PlanDocument.model_validate(sanitize_plan_references(
            revised.model_dump(mode='json'), getattr(self, '_citation_registry', None) or original_plan.references))
        return revised
