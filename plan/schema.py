
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Any, Dict, List, Literal, Union



def resolve_analysis_context(value: str | None = None, *, user_text: str = "") -> str:
    """Only expert analysis is supported."""
    return "expert"

class GroupPermission(BaseModel, extra="forbid"):
    """A request interpreted in context and displayed before the plan is locked."""
    mode: Literal["preserve", "explicit", "conditional", "suggest", "forbid"] = Field(
        description="preserve by default or on withdrawal, forbid on explicit prohibition, suggest for advice only")
    source_index: int = Field(ge=0, strict=True, description="Zero-based index in source_boundaries of the actual user instruction")
    reviewed_through: int | None = Field(default=None, ge=0, strict=True, description="Index of the latest user feedback considered, including unrelated corrections")
    allowed_groups: list[str] = Field(default_factory=list, description="Only biological labels authorized to change. Empty for preserve, forbid or advice. Never predict a merge.")
    protected_groups: list[str] = Field(default_factory=list)
    condition: str = ""

    @model_validator(mode="after")
    def check_scope(self):
        if self.mode not in {"conditional", "explicit"} and self.allowed_groups:
            raise ValueError("Only explicit or conditional permission can allow group changes")
        for labels in (self.allowed_groups, self.protected_groups):
            if len(set(labels)) != len(labels) or any(not g or g != g.strip() for g in labels):
                raise ValueError("Use distinct nonempty metadata labels without surrounding whitespace")
        return self

    def review(self):
        label = {"preserve": "保留原组", "explicit": "按下列映射执行", "conditional": "保留原组模型。条件满足且无监督结果支持时，可另拟合一对组探索性合并的模型，证据不足则保留原组",
                 "suggest": "仅提出建议，保持原组", "forbid": "禁止调整"}[self.mode]
        return (f"分组权限（来源记录 {self.source_index + 1}）{label}。范围 {', '.join(self.allowed_groups) or '无调整'}。"
                f"受保护组 {', '.join(self.protected_groups) or '其余各组'}。条件 {self.condition or '无'}")


class ObjectiveEvidence(BaseModel, extra="forbid"):
    objective: str = Field(min_length=1, pattern=r"\S")
    artifact_type: str = Field(min_length=1, description="Exact output artifact_type of this step from tool_catalog")


class EvidenceRef(BaseModel):
    chunk_id: str
    source_id: str
    source_path: str
    title: str = ""
    purpose: Literal["workflow", "method", "parameter", "figure", "interpretation"]
    index_version: str
    score: float = Field(ge=0.0, le=1.0)
    quote: str = ""
    score_kind: Literal["relevance_rank"] = "relevance_rank"
    support: Literal["retrieved", "selected", "verified"] = "retrieved"
    entry_id: str = ""
    evidence_kind: str = "unknown"
    source_identity_status: str = "unverified"
    source_line: int = 0
    source_span: str = ""


class ArtifactContract(BaseModel):
    artifact_type: str = ""
    required_fields: List[str] = Field(default_factory=list)


class ParameterEvidence(BaseModel):
    """Records the rationale for one concrete tool parameter without prescribing it."""

    tool: str = ""
    parameter: str
    value: Any
    source_kind: Literal[
        "user_provided",
        "skill",
        "literature",
        "tool_default",
        "inferred",
        "unknown",
    ] = "unknown"
    source: str = ""
    rationale: str = ""


class MethodTransformation(BaseModel):
    """An execution-time method adjustment made by a general-purpose pipeline."""

    kind: Literal[
        "execution_adjustment",
        "tool_substitution",
        "parameter_override",
        "unavailable_dependency",
        "data_constraint",
    ] = "execution_adjustment"
    summary: str
    reason: str = ""


class MethodTrace(BaseModel):
    """Optional provenance shared by planning, execution, and reporting."""

    user_constraints: str = ""
    knowledge_brief: Dict[str, Any] = Field(default_factory=dict)
    applied_skill: str | None = None
    applied_skills: List[str] = Field(default_factory=list)
    planning_warnings: List[Dict[str, Any]] = Field(default_factory=list)
    tool_decisions: List[Dict[str, Any]] = Field(default_factory=list)
    selection_basis: List[str] = Field(default_factory=list)
    execution_transformations: List[MethodTransformation] = Field(default_factory=list)
    method_requirements: List[Dict[str, Any]] = Field(default_factory=list)
    # 程序构建的来源边界（原始目标/用户反馈/程序校验/metadata事实）。
    # LLM 输出中的同名字段一律清空，由 Planner 按真实调用来源回填，防止模型
    # 自行声称"用户要求"。旧计划缺该字段时默认为空，保持向后兼容。
    input_provenance: List[Dict[str, Any]] = Field(default_factory=list)


def supervised_models(tools):
    """Use the same catalog capabilities for route checks and review text."""
    from src.tool_catalog import CATALOG_ENTRIES
    from src.tool_capabilities import capability_contract

    return [capability_contract(entry["mcp_tools"][0])["model_scope"]
            for entry in CATALOG_ENTRIES
            if entry.get("support_status") == "supported" and entry.get("submodule") == "supervised"
            and any(name in tools for name in [entry["keyword"], *entry["mcp_tools"]])]


class SupervisedScope(BaseModel):
    permission: GroupPermission | None = None
    include_pls_da: bool = True
    opls_da_mode: Literal["all_pairs", "selected_pairs", "none"] = "all_pairs"
    selected_pairs: List[tuple[str, str]] = Field(default_factory=list)
    group_mapping: dict[str, str] = Field(default_factory=dict, description=(
        "Only for explicit user requests to merge or rename full-model groups. "
        "Map original biological group names to analysis labels. Other groups stay unchanged."))

    @model_validator(mode="after")
    def validate_pairs(self):
        if self.group_mapping and not self.include_pls_da:
            raise ValueError("分组映射仅用于全组监督模型")
        if any(not name or name != name.strip() for pair in self.group_mapping.items() for name in pair):
            raise ValueError("分组名称不能为空或带有首尾空白")
        if self.opls_da_mode == "selected_pairs" and not self.selected_pairs:
            raise ValueError("selected_pairs requires at least one group pair")
        for first, second in self.selected_pairs:
            if not first.strip() or not second.strip() or first == second:
                raise ValueError("group pairs require distinct nonempty groups")
        return self

    def analysis_groups(self, groups, controls=()):
        """Resolve the reviewed mapping against observed biological groups."""
        from src.tool_capabilities import parse_group_mapping

        labels = parse_group_mapping(self.group_mapping, groups)
        reserved = {"bk", "qc"} | {name.casefold() for name in controls}
        if any(label.casefold() in reserved for label in self.group_mapping.values()):
            raise ValueError("分析组名不能与 QC 或空白组重名")
        result = list(dict.fromkeys(labels[group] for group in groups))
        if self.group_mapping and len(result) < 2:
            raise ValueError("映射后监督分析至少需要两个生物分组")
        return result

    def review_lines(self, tools):
        models = supervised_models(tools)
        lines = []
        if self.permission:
            lines.append(self.permission.review())
        if "all_groups" in models:
            lines.append("**PLS-DA** 全部生物组")
        if "all_groups" in models and self.group_mapping:
            labels = "、".join(f"{source} → {target}" for source, target in self.group_mapping.items())
            lines.append(f"**PLS-DA 分组映射** {labels}。其余生物组保持原名。")
        if "two_groups" in models and self.opls_da_mode == "all_pairs":
            lines.append("**OPLS-DA** 全部生物组两两比较")
        if "two_groups" in models and self.opls_da_mode == "selected_pairs":
            lines.append("**OPLS-DA 原始组对** " + "、".join(f"{a} 与 {b}" for a, b in self.selected_pairs))
        return lines


ExecutionMode = Literal["choice", "sequential", "comparison"]


def execution_mode(mode, module, tools, version):
    """Before v2 only modules 00–02 treated sequential lists as alternatives."""
    if version in (0, 1) and not module and isinstance(tools, list) and tools:
        from plan.type_repair import find_entry

        module = (find_entry(None, tools[0]) or {}).get("module")
    if (version in (0, 1) and mode == "sequential" and isinstance(tools, list) and len(tools) > 1
            and module in {"00_data_conversion", "01_ms_preprocessing", "02_pre_statistics"}):
        return "choice"
    return mode


def tool_selection_markdown(mode: ExecutionMode, tools: list[str], *, version: int,
                            allow_replacement: bool, selected_output_tool: str | None) -> tuple[str, str]:
    """确认界面与存档共用已按计划版本解释的执行方式和实际替换许可。"""
    label = {"choice": "从中选择一个", "comparison": "全部执行并对比", "sequential": "按顺序全部执行"}[mode]
    selection = f"**{label}** " + "、".join(tools)
    if version < 2:
        return selection, ""
    allowed = allow_replacement and not selected_output_tool and (mode == "choice" or len(tools) == 1)
    label = "已核实不适用或失败后另找等效工具" if version >= 3 else "失败后另找等效工具"
    return selection, f"**{label}** " + ("允许" if allowed else "不允许")


class PlanStep(BaseModel):
    step_number: int
    stage: str = ""
    module: Literal[
        "",
        "00_data_conversion",
        "01_ms_preprocessing",
        "02_pre_statistics",
        "03_statistics",
        "04_identification",
        "05_pathway_enrichment",
    ] = Field(default="", description="转换前置步骤或五模块归属；与执行 phase 和旧 stage 字段分开")
    phase: str = ""
    depends_on: List[int] = Field(default_factory=list)
    description: str
    input_filename: Union[str, List[str]] = ""
    output_filename: Union[str, List[str]] = ""
    tools: List[str] = Field(default_factory=list)
    expected_output: str = ""
    mode: ExecutionMode = "sequential"
    allow_replacement: bool = Field(default=False, strict=True, description="核实当前方法不适用或调用失败后是否允许 B 寻找计划外的等效工具")
    tool_parameters: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    selected_output_tool: str | None = None
    supervised_scope: SupervisedScope | None = None
    objective_evidence: list[ObjectiveEvidence] = Field(default_factory=list)
    quality_check: str = ""
    input_contract: ArtifactContract = Field(default_factory=ArtifactContract)
    output_contract: ArtifactContract = Field(default_factory=ArtifactContract)
    evidence_refs: List[EvidenceRef] = Field(default_factory=list)
    parameter_evidence: List[ParameterEvidence] = Field(default_factory=list)
    applicability: str = ""
    assumptions: List[str] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Legacy field; not a scientific probability")
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_status: Literal["unverified", "ok", "insufficient", "unavailable", "disabled"] = "unverified"
    evidence_reason: str = ""

    @field_validator("input_filename", "output_filename", mode="before")
    @classmethod
    def reference_arrays(cls, value: Any) -> Any:
        from plan.type_repair import normalize_reference_value
        return normalize_reference_value(value)

    @field_validator("tools")
    @classmethod
    def tools_nonempty(cls, v: List[str]) -> List[str]:
        if any(not tool.strip() for tool in v):
            raise ValueError("工具候选名称不能为空")
        return [tool.strip() for tool in v]

    @field_validator("stage")
    @classmethod
    def stage_nonempty(cls, v: str) -> str:
        if not v.strip():
            return ""
        return v.strip()

    @field_validator("selected_output_tool")
    @classmethod
    def selected_tool_nonempty(cls, v: str | None) -> str | None:
        return v.strip() if isinstance(v, str) and v.strip() else None


class VisualizationItem(BaseModel):
    name: str = ""
    chart_type: str = ""        # PCA得分图 / 火山图 / 热图 / 通路气泡图 ...
    source_step: int = 0        # 依赖哪一步的输出
    description: str = ""
    reference_panel: str = ""
    plot_config_hint: Dict[str, Any] = Field(default_factory=dict)


class FigureRequirement(VisualizationItem):
    """Task-local scientific view, independent of available tool templates."""
    applicability: Literal["applicable", "blocked", "not_applicable"] = "applicable"
    reason: str = ""


class UserFigureIntentSource(BaseModel):
    """Verbatim user input for resolving figure intent in chronological order."""

    source: Literal["initial_prompt", "user_description", "plan_review"]
    text: str

    @classmethod
    def initial(cls, goal: str, description: str):
        return [cls(source=source, text=text) for source, text in (
            ("initial_prompt", goal), ("user_description", description)
        ) if text.strip()]

    @property
    def label(self) -> str:
        return {"initial_prompt": "原始分析目标", "user_description": "数据描述",
                "plan_review": "计划审阅"}[self.source]


def require_current_route(document: dict) -> None:
    """Check raw input before model parsing can discard retired instructions."""
    # Ordinary routes previously included these empty markers and a default budget.
    if (document.get("execution_strategy") or document.get("exploration_phase")
            or document.get("replan_records") or document.get("replanning_budget", 3) != 3):
        raise ValueError("旧分阶段计划只读，请重新生成并确认分析路线")
    steps = document.get("steps")
    if isinstance(steps, list) and any(isinstance(step, dict) and step.get("trial") is not None
                                       for step in steps):
        raise ValueError("旧试跑计划只读，请重新生成并确认分析路线")
    if isinstance(steps, list) and any(isinstance(step, dict) and step.get("alternative_tools")
                                       for step in steps):
        raise ValueError("旧 alternative_tools 计划只读，请用正式候选工具重新确认路线")


class PlanDocument(BaseModel):
    @model_validator(mode="before")
    @classmethod
    def check_current_route(cls, data):
        if isinstance(data, dict):
            require_current_route(data)
        return data

    goal: str
    constraints: List[str] = Field(default_factory=list)
    analysis_context: Literal["expert"] = "expert"
    steps: List[PlanStep] = Field(default_factory=list)
    user_figure_intent: List[UserFigureIntentSource] = Field(default_factory=list)
    figure_hints: List[VisualizationItem] = Field(default_factory=list)
    figure_requirements: List[FigureRequirement] = Field(default_factory=list)
    method_trace: MethodTrace = Field(default_factory=MethodTrace)
    risks: List[str] = Field(default_factory=list)
    assumptions: List[str] = Field(default_factory=list)
    references: List[str] = Field(default_factory=list)
    group_design_policy: Literal["", "preserve_input", "explicit_user_defined", "conditional"] = "preserve_input"
    plan_version: int = Field(default=1, ge=1)
    tool_selection_version: int = Field(default=0, ge=0, le=3)

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)

    def to_markdown(self) -> str:
        """渲染为供评审/交付的 Markdown 计划文档。"""
        md = ["# 代谢组学分析计划", "", "## 分析目标", "", self.goal, ""]

        if self.user_figure_intent:
            md += ["## 用户原始要求与审阅意见", ""]
            for record in self.user_figure_intent:
                label = record.label
                md += [f"**{label}**", "", record.text, ""]
        if self.figure_hints:
            md += ["## Agent A 图件建议", ""]
            md.extend(f"- {hint.name}: {hint.description}" for hint in self.figure_hints)
            md.append("")
        if self.constraints:
            md += ["## 分析约束", ""] + [f"- {item}" for item in self.constraints] + [""]
        md += ["## 分析工作流", ""]
        for s in self.steps:
            md.append(f"### Step {s.step_number}: {s.description}")
            md.append("")
            if s.module:
                md.append(f"- **模块**: {s.module}")
            if s.depends_on:
                md.append("- **依赖步骤** " + "、".join(map(str, s.depends_on)))
            mode = execution_mode(s.mode, s.module, s.tools, self.tool_selection_version)
            selection, replacement = tool_selection_markdown(
                mode, s.tools, version=self.tool_selection_version,
                allow_replacement=s.allow_replacement, selected_output_tool=s.selected_output_tool,
            )
            md.append(f"- {selection}")
            if s.tool_parameters:
                from plan.type_repair import find_entry
                for tool, options in s.tool_parameters.items():
                    dispatch = (find_entry(None, tool) or {}).get("dispatch") or {}
                    chosen = [f"{k}={options[k]}" for k in dispatch.get("selector_parameters", ()) if k in options]
                    if chosen:
                        md.append(f"- {tool} " + ", ".join(chosen))
            md.extend(f"- {e.objective} → {e.artifact_type}" for e in s.objective_evidence)
            scope = s.supervised_scope or SupervisedScope()
            md.extend(f"- {line}" for line in scope.review_lines(s.tools))
            md.append(f"- **阶段**: {s.stage}")
            if s.phase:
                md.append(f"- **执行轮次**: {s.phase}")
            md.append(f"- **执行模式**: {mode}")
            if replacement:
                md.append(f"- {replacement}")
            if s.selected_output_tool:
                md.append(f"- **选定输出工具**: {s.selected_output_tool}")
            md.append(f"- **预期结果**: {s.expected_output or '-'}")
            if s.input_contract.artifact_type:
                md.append(f"- **输入契约**: {s.input_contract.artifact_type}")
            if s.output_contract.artifact_type:
                md.append(f"- **输出契约**: {s.output_contract.artifact_type}")
            if s.evidence_refs:
                md.append("- **文献检索候选（尚未验证决策支持）**: " + "；".join(
                    f"[{ref.source_id}] {ref.source_path}" for ref in s.evidence_refs
                ))
            if s.evidence_status != "unverified":
                md.append(f"- **文献检索状态**: {s.evidence_status}"
                          + (f" ({s.evidence_reason})" if s.evidence_reason else ""))
            if s.parameter_evidence:
                md.append("- **参数依据**: " + "；".join(
                    f"{item.tool or '工具'}:{item.parameter}={item.value} "
                    f"({item.source_kind}{'；' + item.source if item.source else ''})"
                    for item in s.parameter_evidence
                ))
            md.append("")

        if self.assumptions:
            md += ["## 假设", ""] + [f"- {a}" for a in self.assumptions] + [""]
        if (self.method_trace.selection_basis or self.method_trace.execution_transformations
                or self.method_trace.method_requirements or self.method_trace.input_provenance):
            md += ["## 方法可追踪性", ""]
            md += [f"- **选择依据**: {item}" for item in self.method_trace.selection_basis]
            md += [
                f"- **方法要求**: {item.get('tool')}.{item.get('parameter')} "
                f"要求={item.get('requested_value')!r}；状态={item.get('status')}；"
                f"{item.get('reason', '')}"
                for item in self.method_trace.method_requirements
            ]
            md += [
                f"- **执行调整**: {item.summary}" + (f"；原因：{item.reason}" if item.reason else "")
                for item in self.method_trace.execution_transformations
            ]
            md += [
                f"- **来源边界** [{item.get('kind', 'unknown')}/{item.get('source', '')}]: "
                f"{str(item.get('text', ''))[:200]}"
                for item in self.method_trace.input_provenance if isinstance(item, dict)
            ]
            md.append("")
        if self.risks:
            md += ["## 风险", ""] + [f"- {r}" for r in self.risks] + [""]
        if self.references:
            md += ["## 参考文献", ""] + [f"- {r}" for r in self.references] + [""]
        return "\n".join(md)


class LightweightPlanStep(BaseModel):
    """Agent A route skeleton; execution parameters and artifact paths belong to B."""
    purpose: str
    step_number: int | None = Field(default=None, gt=0)
    phase: str = ""
    reason: str = ""
    tool_candidates: List[str] = Field(default_factory=list)
    selectors: dict[str, str] = Field(default_factory=dict, description="Only registered dispatch when fields for a single method, if needed to produce the requested evidence")
    depends_on: List[int] = Field(default_factory=list)
    mode: ExecutionMode = "sequential"
    allow_replacement: bool = Field(default=False, strict=True, description="核实当前方法不适用或调用失败后是否允许 B 寻找计划外的等效工具")
    selected_output_tool: str | None = None
    supervised_scope: SupervisedScope | None = None
    objective_evidence: list[ObjectiveEvidence] = Field(default_factory=list)

    @model_validator(mode="after")
    def registered_selectors(self):
        if self.selectors:
            from plan.type_repair import find_entry
            entry = (find_entry(None, self.tool_candidates[0]) or {}) if len(self.tool_candidates) == 1 else {}
            allowed = (entry.get("dispatch") or {}).get("selector_parameters", [])
            if set(self.selectors) - set(allowed):
                raise ValueError(f"selectors require a single method and registered dispatch keys {allowed}")
        return self


def load_historical_plan_readonly(path_or_dict):
    import json
    from copy import deepcopy
    from pathlib import Path

    if isinstance(path_or_dict, dict):
        return deepcopy(path_or_dict)
    document = json.loads(Path(path_or_dict).read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ValueError("historical plan must be an object")
    return document


class LightweightRoute(BaseModel):
    assumptions: list[str] = Field(default_factory=list, description="Revisable method assumptions, separate from user constraints")
    limitations: list[str] = Field(default_factory=list)
    goal: str
    constraints: List[str] = Field(default_factory=list)
    steps: List[LightweightPlanStep] = Field(min_length=1)
    figure_hints: List[VisualizationItem] = Field(default_factory=list)

    @field_validator("goal")
    @classmethod
    def goal_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("goal 不能为空")
        return v.strip()


class LightweightPlan(LightweightRoute):
    """Host view with the confirmed tool selection version and original user messages."""

    tool_selection_version: int = Field(default=0, ge=0, le=3)
    user_figure_intent: List[UserFigureIntentSource] = Field(default_factory=list)
