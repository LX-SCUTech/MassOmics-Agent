import re

from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Any, Dict, List, Literal, Union

from plan.param_domains import check_param


def resolve_analysis_context(value: str | None = None, *, user_text: str = "") -> str:
    """Resolve a host/user-held context; empty references alone never imply blind testing."""
    if value is not None and str(value).strip():
        context = str(value).strip().casefold()
        if context not in {"expert", "benchmark_blind"}:
            raise ValueError("analysis_context must be expert or benchmark_blind")
        return context
    if re.search(r"按盲测|本次.{0,24}盲测|blind\s+(?:benchmark|evaluation)", user_text or "", re.I):
        return "benchmark_blind"
    return "expert"

# 显式分组要求的判定（单一来源，CLI/Web 共用）：
# 只应用于**程序持有的真实用户原文**。模型自称的 user_provided/user_modification
# 不经过这里，因此不能凭自称获得"用户要求优先"。
_INDEPENDENT_GROUP_PATTERNS = (
    "各组独立", "组间独立", "保持独立", "独立分组", "不要合并", "不合并",
    "不得合并", "不能合并", "不要做合并", "各自独立", "分别独立", "一一对应",
    "逐一对应", "独立比较", "keep groups independent",
)
_PRESERVE_LABEL_PATTERN = "保留原始等级"
_MERGE_GROUP_PATTERNS = (
    "合组", "并为一组", "归为一组", "合成一组", "合并分组",
    "merge groups", "merged group", "group merge",
)


def classify_group_requirement(text: str) -> str:
    """从真实用户文本判定显式分组要求：``independent`` / ``merge`` / ``""``。

    - 否定式（"不合并"）优先判为 independent，避免把"不要合并"误读成合并要求；
    - 空文本或未表达分组偏好时返回空串，由方法证据决定是否允许合并。
    """
    compact = re.sub(r"\s+", "", text or "").casefold()
    if not compact:
        return ""
    preserve_labels = re.sub(r"\s+", "", _PRESERVE_LABEL_PATTERN).casefold() in compact
    explicit_independent = (
        any(re.sub(r"\s+", "", pattern).casefold() in compact for pattern in _INDEPENDENT_GROUP_PATTERNS)
        or re.search(r"(?:保持|保留)[^。；;\n]{0,12}(?:分组|组别|等级)[^。；;\n]{0,4}独立|(?:各|所有|每|五|5)组独立|donot(?:merge|combine)", compact)
    )
    if explicit_independent:
        return "independent"
    if preserve_labels and not re.search(r"(?:将|把|merge\s+).{1,30}(?:合并|merge)", text, re.I):
        return "independent"
    if any(re.sub(r"\s+", "", pattern).casefold() in compact for pattern in _MERGE_GROUP_PATTERNS):
        return "merge"
    clauses = re.split(r"[。；;.!?！？\n]", text or "")
    if any(re.search(r"(?:合并|合组).{0,24}(?:分析组|分组|等级|组别|一组)|"
                     r"(?:组别|等级|两组|分组).{0,24}合并|"
                     r"合并\s*[A-Za-z0-9_.-]+\s*(?:和|与|及|、|&)\s*[A-Za-z0-9_.-]+",
                     clause) for clause in clauses):
        return "merge"
    return ""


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

    applied_skill: str | None = None
    applied_skills: List[str] = Field(default_factory=list)
    tool_decisions: List[Dict[str, Any]] = Field(default_factory=list)
    selection_basis: List[str] = Field(default_factory=list)
    execution_transformations: List[MethodTransformation] = Field(default_factory=list)
    method_requirements: List[Dict[str, Any]] = Field(default_factory=list)
    # 程序构建的来源边界（原始目标/用户反馈/程序校验/metadata事实）。
    # LLM 输出中的同名字段一律清空，由 Planner 按真实调用来源回填，防止模型
    # 自行声称"用户要求"。旧计划缺该字段时默认为空，保持向后兼容。
    input_provenance: List[Dict[str, Any]] = Field(default_factory=list)


class ReplanRecord(BaseModel):
    """A single autonomous replanning decision, kept for audit A → B → C.

    Populated by :meth:`Planner.replan_from_diagnostics`; the model may propose
    reasons/plan changes, while diagnostic facts and version are program-owned.
    """

    version: int = Field(default=0, ge=0)
    trigger_phase: str = ""
    adopted_methods: List[str] = Field(default_factory=list)
    diagnostic_facts: List[str] = Field(default_factory=list)
    deferred_methods: List[str] = Field(default_factory=list)
    unanswered_questions: List[str] = Field(default_factory=list)
    plan_changes: List[str] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)


STAGED_EXECUTION_STRATEGY = "staged_autonomous_replanning"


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
    description: str
    input_filename: Union[str, List[str]] = ""
    output_filename: Union[str, List[str]] = ""
    tools: List[str] = Field(default_factory=list)
    expected_output: str = ""
    mode: Literal["sequential", "comparison"] = "sequential"
    tool_parameters: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    selected_output_tool: str | None = None
    trial: Dict[str, Any] | None = None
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
        if not v or any(not tool.strip() for tool in v):
            raise ValueError("每个步骤至少需要一个非空工具名")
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

    @model_validator(mode="after")
    def tool_parameters_in_domain(self):
        """校验 tool_parameters 的工具归属与参数值域。

        两条规则：
          1. tool_parameters 的 key 必须是本步 ``tools`` 中的工具（防止参数挂到未选中的
             工具上——执行器永远不会读到它）；
          2. 已登记值域的参数（plan/param_domains），其值必须能归一化为合法值。
             可归一的别名（如 ``polarity="POS"``）**视为合法**——归一化由显式清洗步骤
             plan/type_repair.sanitize_tool_parameters 完成，本 validator 只拒绝真非法值，
             避免"校验器偷偷改值"。

        参考 run_20260916_161223：`polarity="POS"` 未被任何环节拦截，一路透传到 R 侧，
        CAMERA 的 findAdducts() 报 "polarity mode unknown"，第 3 步失败、下游 4 步连锁跳过。
        """
        tools = {str(tool) for tool in (self.tools or [])}
        for tool, params in (self.tool_parameters or {}).items():
            if not isinstance(params, dict):
                raise ValueError(
                    f"步骤 {self.step_number}: 工具 {tool!r} 的参数必须是对象，"
                    f"实际为 {type(params).__name__}"
                )
            if tools and tool not in tools:
                raise ValueError(
                    f"步骤 {self.step_number}: tool_parameters 的工具 {tool!r} "
                    f"不在本步 tools={sorted(tools)} 中"
                )
            for name, value in params.items():
                error = check_param(tool, name, value)
                if error:
                    raise ValueError(f"步骤 {self.step_number}: {error}")
        return self


class VisualizationItem(BaseModel):
    """单张图表：图名、类型、取自哪一步输出、内容要点。"""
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


class PlotSpec(BaseModel):
    plot_id: str
    chart_type: Literal["volcano", "scatter", "bar", "heatmap"]
    source_step: int = 0
    source_artifact: str
    source_file: str = ""
    field_mapping: Dict[str, str]
    transforms: List[str] = Field(default_factory=list)
    thresholds: Dict[str, float] = Field(default_factory=dict)
    sort_by: str = ""
    sort_order: Literal["asc", "desc"] = "asc"
    limit: int | None = Field(default=None, ge=1, le=1000)
    statistical_method: str = ""
    output_file: str
    title: str = ""
    caption: str = ""
    plot_config_hint: Dict[str, Any] = Field(default_factory=dict)
    evidence_refs: List[EvidenceRef] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0, description="Legacy field; not a scientific probability")
    relevance_score: float = Field(default=0.0, ge=0.0, le=1.0)
    evidence_status: Literal["unverified", "ok", "insufficient", "unavailable", "disabled"] = "unverified"
    evidence_reason: str = ""

    @field_validator("chart_type", mode="before")
    @classmethod
    def normalize_chart_type(cls, v):
        """LLM 可能输出枚举外值（如通路气泡图 bubble），归一化到已支持类型。"""
        if v in {"volcano", "scatter", "bar", "heatmap"}:
            return v
        raise ValueError(f"Unsupported chart_type: {v}")

    @field_validator("plot_id", "source_artifact")
    @classmethod
    def required_name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("plot_id and source_artifact must not be empty")
        return v.strip()

    @field_validator("output_file")
    @classmethod
    def safe_png_basename(cls, v: str) -> str:
        import os

        value = v.strip()
        if not value or os.path.basename(value) != value or not value.lower().endswith(".png"):
            raise ValueError("output_file must be a .png basename")
        return value

    @field_validator("source_file")
    @classmethod
    def safe_csv_basename(cls, v: str) -> str:
        import os

        value = v.strip()
        if value and (os.path.basename(value) != value or not value.lower().endswith(".csv")):
            raise ValueError("source_file must be a .csv basename")
        return value


class InterpretationItem(BaseModel):
    """结果解读要点：针对哪个结果、关键判断标准与倾向性解读。"""
    target: str = ""            # 指向某一步输出
    criteria: str = ""          # 判断标准(如 VIP>1 & p<0.05)
    note: str = ""              # 可能的解读方向或注意事项


class ReportPlan(BaseModel):
    """报告撰写方案：目标读者、章节结构、引用文献。"""
    audience: str = ""
    required_formats: List[Literal["markdown", "pdf"]] = Field(default_factory=lambda: ["markdown", "pdf"])
    sections: List[str] = Field(default_factory=list)
    references: List[str] = Field(default_factory=list)
    decision_to_report: str = ""   # 从哪些结果引出哪些结论


class PlanDocument(BaseModel):
    goal: str
    analysis_context: Literal["expert", "benchmark_blind"] = "expert"
    steps: List[PlanStep] = Field(default_factory=list)
    visualizations: List[VisualizationItem] = Field(default_factory=list)
    figure_requirements: List[FigureRequirement] = Field(default_factory=list)
    plot_specs: List[PlotSpec] = Field(default_factory=list)
    interpretations: List[InterpretationItem] = Field(default_factory=list)
    report: ReportPlan = Field(default_factory=ReportPlan)
    method_trace: MethodTrace = Field(default_factory=MethodTrace)
    risks: List[str] = Field(default_factory=list)
    assumptions: List[str] = Field(default_factory=list)
    references: List[str] = Field(default_factory=list)
    # Optional staged execution contract. Empty/legacy plans remain one-shot.
    execution_strategy: Literal["", "staged_autonomous_replanning"] = ""
    exploration_phase: str = ""
    replanning_budget: int = Field(default=0, ge=0, le=20)
    group_design_policy: Literal["", "preserve_input", "explicit_user_defined"] = "preserve_input"
    plan_version: int = Field(default=1, ge=1)
    tool_selection_version: int = Field(default=0, ge=0, le=1)
    # Audit trail of autonomous replanning decisions (empty for one-shot plans).
    replan_records: List[ReplanRecord] = Field(default_factory=list)

    @model_validator(mode="after")
    def staged_contract(self):
        if self.execution_strategy != STAGED_EXECUTION_STRATEGY:
            return self
        if not self.steps or any(not step.phase for step in self.steps):
            raise ValueError("staged plan must assign every step to a phase")
        if len({step.step_number for step in self.steps}) != len(self.steps):
            raise ValueError("staged step numbers must be unique")
        phases = self.ordered_phases()
        if self.exploration_phase != phases[0]:
            raise ValueError("exploration_phase must be the first dependency-ordered phase")
        seen = set()
        previous = None
        for step in self.steps:
            if step.phase != previous and step.phase in seen:
                layout = [(item.step_number, item.phase) for item in self.steps]
                raise ValueError(
                    "steps in each phase must be contiguous: "
                    f"step {step.step_number} reopens phase {step.phase!r} after {previous!r}; "
                    f"actual (step_number, phase) order={layout}. "
                    "Revise the actual steps array into dependency-ordered contiguous phase blocks; "
                    "keep every required analysis and update step numbers and figure source_step "
                    "references consistently. A must choose the order; the program will not reorder steps."
                )
            seen.add(step.phase)
            previous = step.phase
        return self

    @field_validator("goal")
    @classmethod
    def goal_nonempty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("goal 不能为空")
        return v.strip()

    def is_staged(self) -> bool:
        """True only for an explicit staged plan with at least one phased step."""
        return (self.execution_strategy == STAGED_EXECUTION_STRATEGY
                and bool(self.ordered_phases()))

    def ordered_phases(self) -> List[str]:
        """Phase identifiers in plan order; ignores empty/legacy phase fields."""
        phases: List[str] = []
        for step in self.steps:
            phase = (step.phase or "").strip()
            if phase and phase not in phases:
                phases.append(phase)
        return phases

    def steps_for_phases(self, phases) -> List[PlanStep]:
        wanted = {str(phase).strip() for phase in (phases or []) if str(phase).strip()}
        return [step for step in self.steps if (step.phase or "").strip() in wanted]

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)

    def to_markdown(self) -> str:
        """渲染为供评审/交付的 Markdown 计划文档。"""
        md = [f"<!-- 分析计划 Plan (代谢组学智能体生成) -->",
              f"# 代谢组学分析计划",
              "", f"## 分析目标", "", self.goal, ""]

        md += ["## 分析工作流", ""]
        for s in self.steps:
            md.append(f"### Step {s.step_number}: {s.description}")
            md.append("")
            if s.module:
                md.append(f"- **模块**: {s.module}")
            md.append(f"- **输入**: `{s.input_filename or '-'}`")
            md.append(f"- **输出**: `{s.output_filename or '-'}`")
            md.append(f"- **工具**: {', '.join(s.tools) or '-'}")
            md.append(f"- **阶段**: {s.stage}")
            if s.phase:
                md.append(f"- **执行轮次**: {s.phase}")
            md.append(f"- **执行模式**: {s.mode}")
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

        if self.visualizations:
            md += ["## 可视化方案", ""]
            for v in self.visualizations:
                src = f"(来源 Step{v.source_step})" if v.source_step else ""
                md.append(f"- **{v.name or '图'}** {src}: {v.chart_type}"
                          + (f" — {v.description}" if v.description else ""))
            md.append("")

        if self.plot_specs:
            md += ["## 可执行科研作图", ""]
            for plot in self.plot_specs:
                md.append(
                    f"- **{plot.plot_id}**: {plot.chart_type} <- "
                    f"`{plot.source_artifact}` -> `{plot.output_file}`"
                )
                if plot.evidence_refs:
                    md.append("  文献检索候选（尚未验证决策支持）: " + "；".join(
                        f"[{ref.source_id}] {ref.source_path}" for ref in plot.evidence_refs
                    ))
                if plot.evidence_status != "unverified":
                    md.append(f"  文献检索状态: {plot.evidence_status}"
                              + (f" ({plot.evidence_reason})" if plot.evidence_reason else ""))
            md.append("")

        if self.interpretations:
            md += ["## 结果解读要点", ""]
            for it in self.interpretations:
                line = f"- **{it.target or '-'}**: {it.criteria or ''}"
                if it.note:
                    line += f" | 解读: {it.note}"
                md.append(line)
            md.append("")

        md += ["## 报告撰写方案", ""]
        md.append(f"- **目标读者**: {self.report.audience or '-'}")
        if self.report.sections:
            md.append("- **章节结构**: " + "； ".join(self.report.sections))
        if self.report.decision_to_report:
            md.append(f"- **结论导出**: {self.report.decision_to_report}")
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
        if self.execution_strategy:
            md += ["## 自主分阶段执行", "", f"- **策略**: {self.execution_strategy}",
                   f"- **探索阶段**: {self.exploration_phase or '-'}",
                   f"- **重规划预算**: {self.replanning_budget}",
                   f"- **分组策略**: {self.group_design_policy}", ""]
        if self.replan_records:
            md += ["## 自主重规划记录", ""]
            for record in self.replan_records:
                md.append(f"- **版本 {record.version}**（触发阶段: {record.trigger_phase or '-'}）")
                for reason in record.reasons:
                    md.append(f"  - 依据: {reason}")
                for change in record.plan_changes:
                    md.append(f"  - 变更: {change}")
            md.append("")
        return "\n".join(md)

    def __str__(self) -> str:
        lines = [f"目标: {self.goal}", ""]
        for s in self.steps:
            lines.append(
                f"步骤{s.step_number}: {s.description}\n"
                f"    输入: {s.input_filename or '-'}\n"
                f"    输出: {s.output_filename or '-'}\n"
                f"    工具: {', '.join(s.tools) or '-'}\n"
                f"    预期结果: {s.expected_output or '-'}"
            )
        if self.visualizations:
            lines.append("\n可视化方案:")
            lines += [f"  - {v.name} ({v.chart_type}, 来源Step{v.source_step})"
                      for v in self.visualizations]
        if self.interpretations:
            lines.append("\n结果解读要点:")
            lines += [f"  - {it.target}: {it.criteria}"
                      for it in self.interpretations]
        if self.report and (self.report.audience or self.report.sections):
            lines.append("\n报告撰写方案:")
            lines.append(f"  - 读者: {self.report.audience or '-'}")
            if self.report.sections:
                lines.append(f"  - 章节: {'; '.join(self.report.sections)}")
        if self.assumptions:
            lines.append("\n假设:")
            lines += [f"  - {a}" for a in self.assumptions]
        if self.risks:
            lines.append("\n风险:")
            lines += [f"  - {r}" for r in self.risks]
        if self.references:
            lines.append("\n参考文献:")
            lines += [f"  - {r}" for r in self.references]
        return "\n".join(lines)
