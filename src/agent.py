import asyncio
import json
import os
import sys
from datetime import datetime
from typing import TYPE_CHECKING

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from mcp.server.fastmcp import FastMCP

from src.llm_client import LLM_Client
from src.mcp_server.server import mcp
from src.multi_agent import (
    PlanCrossValidator,
    ReportFactExtractor,
    ReportVerifier,
    validate_params_against_template,
    verify_report_with_llm,
)
from src.prompt import _TOOL_CATEGORY_MAP, PromptGenerator
from src.run_directories import create_run_directory

if TYPE_CHECKING:  # pragma: no cover — 仅类型标注，避免 import 周期
    from src.plan_review import ReviewOutcome


def build_run_summary(stage_results, history_summary, tasks, goal_description,
                      run_output_dir, llm_fallback_records=None, timestamp=None):
    """M7 运行总结构造（纯函数，供 _save_run_summary 与单测复用，design §5.5）。

    在基础结构之上扩展四块（T7.3/T7.4/T7.5 + D4）：
    - qc_rule_hits：每阶段命中的 R1–R7 规则与阈值来源；
    - restricted_tool_issues：受限/未实现工具的缺失原因（不得静默跳过）；
    - llm_fallback_records：LLM 兜底触发的工具名 + 参数（审计）；
    - 每阶段 tool_usage 追加 issues / qc_issues / qc_metrics（缺失时为空列表/字典），
      与工具自身的 errors 分字段保存，避免"failed 但 errors=[]"掩盖 QC 失败原因（D4）。
    """
    tool_usage = []
    called_tools = []
    qc_rule_hits = {}
    restricted_issues = []
    for sr in stage_results:
        stage = sr.get("stage", "Unknown")
        tool_name = sr.get("tool")
        status = sr.get("status") or ("success" if sr.get("success") else "failed")
        success = status == "success"
        result = sr.get("result")
        qc = sr.get("qc")

        # D4：阶段 issue（QC 失败原因）与工具 errors 分开；旧版 stage_results 可能不带
        # issues/qc，缺失时回退到空列表/字典，保持向后兼容。
        stage_issues = sr.get("issues")
        if stage_issues is None and qc:
            stage_issues = qc.get("issues")
        usage = {
            "stage": stage,
            "tool": tool_name,
            "success": success,
            "status": status,
            # T7.1：输出目录与跳过原因（供审计/复现）
            "output_dir": sr.get("output_dir"),
            "skip_reason": sr.get("skip_reason"),
            "issues": list(stage_issues or []),
            # errors 仅表示工具自身错误，不混入 QC 失败（D4）
            "errors": [],
            "qc_issues": [],
            "qc_metrics": {},
            "metrics": {},
            "warnings": list(sr.get("warnings") or []),
        }

        if result and isinstance(result, dict):
            usage["metrics"] = dict(result.get("metrics") or {})
            usage["summary_contents"] = dict(result.get("summary_contents") or {})
            usage["total_files"] = result.get("total_files", 0)
            usage["errors"] = list(result.get("errors") or [])
            for warning in result.get("warnings") or []:
                if warning not in usage["warnings"]:
                    usage["warnings"].append(warning)
        usage["warnings_count"] = len(usage["warnings"])

        # T7.3：QC 规则命中明细 + 阈值来源；D4：QC 具体 issues/metrics
        # The shared executor evaluates QC after every attempted call, including
        # call exceptions. Input preparation failures and skipped stages have no QC.
        if tool_name and status != "skipped" and (success or qc is not None):
            called_tools.append(tool_name)
        if qc:
            usage["qc_passed"] = qc.get("passed")
            usage["qc_rule_results"] = dict(qc.get("rule_hits") or {})
            usage["qc_rules_hit"] = sorted(usage["qc_rule_results"])
            usage["qc_threshold_source"] = qc.get("threshold_source")
            usage["qc_issues"] = list(qc.get("issues") or [])
            usage["qc_metrics"] = dict(qc.get("metrics") or {})
            qc_rule_hits[stage] = {
                "rules_hit": usage["qc_rules_hit"],
                "rule_results": usage["qc_rule_results"],
                "threshold_source": usage["qc_threshold_source"],
            }

        # T7.4：受限/跳过工具的缺失原因显式记录，不得静默
        if not success and sr.get("skip_reason"):
            restricted_issues.append({
                "stage": stage,
                "tool": tool_name,
                "reason": sr.get("skip_reason"),
            })

        tool_usage.append(usage)

    # —— 从 history_summary 提取关键结果指标 ——
    key_results = {}
    for entry in history_summary:
        content = entry.get("content", "")
        if isinstance(content, str) and "Metrics:" in content:
            try:
                metrics_start = content.index("Metrics:") + len("Metrics:")
                metrics_str = content[metrics_start:].split(".")[0].strip()
                metrics = json.loads(metrics_str)
                key_results.update(metrics)
            except (ValueError, json.JSONDecodeError):
                pass

    # —— 计算整体统计 ——
    total_stages = len(stage_results)
    successful_stages = sum(1 for usage in tool_usage if usage["status"] == "success")
    failed_stages = sum(1 for usage in tool_usage if usage["status"] == "failed")
    skipped_stages = sum(1 for usage in tool_usage if usage["status"] == "skipped")

    return {
        "run_id": os.path.basename(run_output_dir),
        "timestamp": timestamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "goal": goal_description,
        "plan_summary": [
            {
                "stage": t.get("stage", ""),
                "mode": t.get("mode", "standard"),
                "tool_hint": t.get("task", "")[:120],
                "literature_source": t.get("literature_source", "")[:200] if t.get("literature_source") else None,
            }
            for t in tasks
        ],
        "statistics": {
            "total_stages": total_stages,
            "successful": successful_stages,
            "failed": failed_stages,
            "skipped": skipped_stages,
            "tools_used": list(dict.fromkeys(called_tools)),  # 去重保留顺序
        },
        "tool_usage": tool_usage,
        "key_results": key_results,
        # T7.3：QC 规则命中明细（每阶段命中的 R1–R7 与阈值来源）
        "qc_rule_hits": qc_rule_hits,
        # T7.4：受限/未实现工具的缺失原因（不得静默跳过）
        "restricted_tool_issues": restricted_issues,
        # M11 兜底审计记录（T11.5）：正常路径为空列表 = 0 次 LLM 兜底
        "llm_fallback_records": llm_fallback_records or [],
        "user_feedback": None,  # 预留：未来可让用户在报告末尾标注反馈
    }


class Tee:
    """同时输出到终端（stdout+stderr）和日志文件。

    同时保留常规输出和诊断输出。
    """
    def __init__(self, filepath):
        self.file = open(filepath, "w", encoding="utf-8")
        self.stdout = sys.stdout
        self.stderr = sys.stderr

    def write(self, message):
        self.stdout.write(message)
        self.file.write(message)
        self.file.flush()

    def flush(self):
        self.stdout.flush()
        self.file.flush()

    def close(self):
        self.file.close()

    def fileno(self):
        # MCP stdio_client 会把父进程 stderr 传给服务器子进程，Popen 需要 fileno
        if hasattr(self.stderr, "fileno"):
            return self.stderr.fileno()
        return 2


class Agent:
    """
    MOA V3.6 — 知识驱动代谢组学智能体（多 Agent 协作版）

    三阶段架构：
      Phase 1: 双 LLM 计划生成 + 交叉验证 + 参数约束检查（Plan A）
      Phase 2: MCP 工具执行 + 每步文件系统验证 + 失败自动修正
      Phase 3: 程序化事实提取 + LLM 报告撰写 + 验证 Agent（Plan B）

    多 Agent 协作选项：
      - enable_plan_cross_validation: 双 LLM 独立生成计划 + 审查裁决
      - enable_report_verification: 程序化数字提取 + LLM 叙述 + 验证修正
    """

    def __init__(self, data_list, goal_description,
                 metadata_csv=None, metadata_csv_path=None,
                 metadata_csv_description=None,
                 outputspace=None, PERSIST_DIR=None, SOURCE_DIR=None,
                 max_retries=3, similarity_top_k=5,
                 # —— V3.6: 多 Agent 协作选项 ——
                 enable_plan_cross_validation: bool = True,
                 enable_report_verification: bool = True,
                 # —— V3.8: M13 审核门（plan 与 execution 之间，默认开启；仅主流程生效 D-09）——
                 enable_review_gate: bool = True,
                 secondary_model_id: str = None):
        # 基础配置
        self.data_list = data_list
        self.goal_description = goal_description

        # —— metadata_csv 兼容处理 ——
        # 新格式: metadata_csv_path + metadata_csv_description (推荐)
        # 旧格式: metadata_csv = "path: description"
        if metadata_csv_path:
            self.metadata_csv_path = metadata_csv_path
            self.metadata_csv_description = metadata_csv_description or ""
        elif metadata_csv and ":" in metadata_csv:
            # 旧冒号格式：自动拆分
            parts = metadata_csv.split(":", 1)
            self.metadata_csv_path = parts[0].strip()
            self.metadata_csv_description = parts[1].strip() if len(parts) > 1 else ""
        elif metadata_csv:
            self.metadata_csv_path = metadata_csv
            self.metadata_csv_description = metadata_csv_description or ""
        else:
            self.metadata_csv_path = None
            self.metadata_csv_description = None

        # 保留旧格式兼容性 (report_phase 等处使用)
        self.metadata_csv = metadata_csv or (
            f"{self.metadata_csv_path}: {self.metadata_csv_description}"
            if self.metadata_csv_path else None
        )
        self.outputspace = outputspace
        self.max_retries = max_retries

        # 初始化状态
        self.tasks = []          # 结构化计划列表（每项含 task/expected_output/quality_check）
        self.history_summary = []
        self.stage_results = []  # 每个阶段的结构化执行结果（供 Phase 3 动态发现输出文件）
        self.stage_output_dirs = []  # 已成功阶段的实际输出路径表（stage/tool/output_dir/inputs），
                                     # 供后续 tool_match_prompt 做跨阶段路径锚定（V3.7）
        self.llm_fallback_records: list = []  # M11 兜底审计记录（T11.5，运行总结落盘）

        # 获取 MCP 工具列表
        self.tools_info = asyncio.run(self._get_all_mcp_tools_info(mcp))

        # 初始化核心组件
        self.llm_client = LLM_Client()
        self.prompt_generator = PromptGenerator(
            goal_description=self.goal_description,
            outputspace=self.outputspace,
            PERSIST_DIR=PERSIST_DIR,
            SOURCE_DIR=SOURCE_DIR,
            similarity_top_k=similarity_top_k,
        )

        # —— M11 LLM 兜底匹配器（唯一 LLM 触发点，见 src/llm_fallback.py）——
        # 复用 self.llm_client / self.prompt_generator，避免重复初始化 RAG 检索器
        from src.llm_fallback import LLMFallbackMatcher

        self._llm_fallback_matcher = LLMFallbackMatcher(
            llm_client=self.llm_client,
            prompt_generator=self.prompt_generator,
            outputspace=self.outputspace,
        )

        # —— V3.6: 多 Agent 协作组件 ——
        self.enable_plan_cross_validation = enable_plan_cross_validation
        self.enable_report_verification = enable_report_verification
        # —— V3.8: M13 审核门开关（D-09：仅主流程生效）——
        self.enable_review_gate = enable_review_gate

        # 从环境变量读取 secondary model ID，优先使用显式传入的值
        secondary_model = secondary_model_id or os.getenv("LLM_SECONDARY_MODEL_ID")
        if secondary_model:
            self.secondary_llm_client = LLM_Client(model=secondary_model)
        else:
            self.secondary_llm_client = None
            if enable_plan_cross_validation:
                print("⚠️ LLM_SECONDARY_MODEL_ID not set — plan cross-validation will "
                      "use the same model twice (reduced effectiveness).")

        # 初始化多 Agent 组件
        if enable_plan_cross_validation:
            self.plan_validator = PlanCrossValidator(
                primary_client=self.llm_client,
                secondary_client=self.secondary_llm_client,
            )
        else:
            self.plan_validator = None

        if enable_report_verification:
            self.report_fact_extractor = None  # initialized in report_phase with output dir
            self.report_verifier = ReportVerifier(llm_client=self.llm_client)
        else:
            self.report_fact_extractor = None
            self.report_verifier = None

    # ================ MCP 工具信息 ================

    async def _get_all_mcp_tools_info(self, mcp_server: FastMCP) -> list:
        """提取 MCP server 中所有已注册工具的名称和参数信息。"""
        tools_info = await mcp_server.list_tools()
        return tools_info

    # ================ JSON 解析 ================

    def _extract_json(self, response):
        """提取响应中的 JSON 内容，自动修复 LLM 常见的 JSON 格式错误。

        LLM 经常产生不合规的 JSON 转义（如 \\'），
        这里先尝试严格解析，失败后再进行修复尝试。
        """
        start = response.find("{")
        end = response.rfind("}") + 1
        if start < 0 or end <= start:
            return {}

        json_str = response[start:end]

        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            # 修复 LLM 常见错误：JSON 中不允许 \\'（单引号无需转义）
            try:
                fixed = json_str.replace("\\'", "'")
                result = json.loads(fixed)
                print("   ⚠️ JSON 需修复 \\' 转义后才能解析，已自动处理。")
                return result
            except json.JSONDecodeError as e2:
                print(f"   ❌ JSON 解析失败（已尝试修复）: {e2}")
                return {}
        except Exception as e:
            print(f"   ❌ 提取 JSON 异常: {e}")
            return {}

    # ================ Skill Matching (V3.3) ================

    def _match_skill(self) -> tuple[str, list[str]]:
        """基于用户目标匹配场景 Skill + 工具参考卡（触发器优先 + RAG 兜底）。

        Returns:
            (skill_context, matched_skill_names): 注入 plan_prompt 的文本块和命中列表
        """
        import os as _os

        registry_path = _os.path.join(
            _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
            "phase2_output", "skill_registry.json"
        )
        if not _os.path.exists(registry_path):
            print("   ⚠️ Skill registry not found, skipping skill matching.")
            return "", []

        with open(registry_path, encoding="utf-8") as f:
            registry = json.load(f)

        goal_lower = self.goal_description.lower()
        matched_skills = []
        matched_tools = []

        # Phase 1: 触发器匹配 — 关键词命中即加载
        for skill in registry.get("skills", []):
            keywords = skill.get("trigger_keywords", [])
            hits = [kw for kw in keywords if kw.lower() in goal_lower]
            if hits:
                skill_file = _os.path.join(
                    _os.path.dirname(registry_path),
                    skill.get("file", "")
                )
                if _os.path.exists(skill_file):
                    content = open(skill_file, encoding="utf-8").read()
                    matched_skills.append((skill, content, hits))
                    print(f"   🎯 Skill matched: {skill.get('skill_name', skill.get('file', '?'))} "
                          f"(hits: {hits[:4]})")

        # Phase 2: 工具卡匹配 — 如果用户 query 中提到了具体工具名
        for tool in registry.get("tool_cards", []):
            tool_name = tool.get("tool_name", "").lower()
            if tool_name and tool_name in goal_lower:
                card_file = _os.path.join(
                    _os.path.dirname(registry_path),
                    tool.get("file", "")
                )
                if _os.path.exists(card_file):
                    content = open(card_file, encoding="utf-8").read()
                    matched_tools.append((tool, content))
                    print(f"   🔧 Tool card matched: {tool.get('tool_name')}")

        if not matched_skills and not matched_tools:
            print("   ℹ️  No skill matched by trigger keywords — falling back to RAG-only mode.")
            return "", []

        # 组装 skill_context
        parts = []
        skill_names = []

        if matched_skills:
            parts.append("## 🎯 Scenario Skills (Trigger-Matched — HIGHEST PRIORITY)")
            parts.append("The following curated skill documents were MATCHED by your specific "
                         "research scenario. Their parameter consensus and tool recommendations "
                         "reflect patterns extracted from multiple published papers.\n")
            for skill, content, hits in matched_skills:
                name = skill.get('skill_name', 'unknown')
                domain = skill.get('functional_domain', '')
                skill_names.append(name)
                parts.append(f"### Skill: {domain} (`{name}`)")
                parts.append(f"*Triggered by keywords: {', '.join(hits[:5])}*\n")
                # 包含完整 skill 文档
                parts.append(content)
                parts.append("\n---\n")

        if matched_tools:
            parts.append("## 🔧 Tool Reference Cards (Trigger-Matched)")
            parts.append("The following tool reference cards were matched because you mentioned "
                         "specific tools by name. Use their parameter matrices as PRIMARY source.\n")
            for tool, content in matched_tools:
                parts.append(content)
                parts.append("\n---\n")

        skill_context = "\n".join(parts)
        print(f"   📋 Skill context size: {len(skill_context)} chars")
        return skill_context, skill_names

    def plan_phase(self):
        """
        Phase 1: RAG 检索知识库 → LLM 生成结构化计划

        V3.6: 支持双 LLM 交叉验证（Plan A）
        - 两个不同 LLM 独立生成计划
        - 程序化对比差异（阶段数、工具选择、参数）
        - 分歧交由审查 Agent 裁决

        计划中每步包含：
        - stage: 阶段编号和名称
        - task: 详细任务描述
        - expected_output: 预期输出文件和指标
        - quality_check: 质量检查标准
        """
        print("\n" + "="*60)
        mode_label = "知识驱动 + 双LLM交叉验证" if self.enable_plan_cross_validation else "知识驱动的计划生成"
        print(f"📋 Phase 1: {mode_label}")
        print("="*60)

        # —— V3.3: Skill 触发器匹配 ——
        skill_context, matched_skill_names = self._match_skill()
        self.matched_skill_names = matched_skill_names
        self.skill_context = skill_context  # M13 审核门修订上下文复用

        # —— 构建 plan_prompt 的 kwargs（一次性构建，双 LLM 共享）——
        plan_kwargs = dict(
            data_list=self.data_list,
            metadata_csv=self.metadata_csv,
            metadata_path=self.metadata_csv_path,
            metadata_description=self.metadata_csv_description,
            tools_info=self.tools_info,
            run_output_dir=self.run_output_dir,
            skill_context=skill_context,
        )

        if self.enable_plan_cross_validation and self.plan_validator:
            # ═══════════════════════════════════════════════════════════
            # V3.6 Plan A: 双 LLM 独立生成 + 交叉验证
            # ═══════════════════════════════════════════════════════════
            self.tasks, cv_report = self.plan_validator.generate_with_cross_validation(
                plan_prompt_func=self.prompt_generator.plan_prompt,
                prompt_kwargs=plan_kwargs,
            )

            # 保存交叉验证报告
            cv_path = os.path.join(self.run_output_dir, "plan_cross_validation.json")
            with open(cv_path, "w", encoding="utf-8") as f:
                json.dump(cv_report, f, ensure_ascii=False, indent=2)
            print(f"📄 交叉验证报告已保存至: {cv_path}")
        else:
            # ═══════════════════════════════════════════════════════════
            # 标准单 LLM 模式（兼容旧版）
            # ═══════════════════════════════════════════════════════════
            prompt = self.prompt_generator.plan_prompt(**plan_kwargs)
            messages = [{"role": "user", "content": str(prompt)}]
            print("✅ 正在调用 LLM 生成结构化计划...")
            resp = self.llm_client.think(messages)
            plan_data = self._extract_json(resp)
            self.tasks = plan_data.get("plan", [])

        # —— 后处理：清理 LLM 常见错误（内心独白、空条目、重复编号）——
        original_count = len(self.tasks)
        self.tasks = self._clean_and_validate_plan(self.tasks)
        if len(self.tasks) != original_count:
            print(f"   ⚠️ 计划从 {original_count} 个条目清理为 {len(self.tasks)} 个")

        # —— V3.6: 参数约束验证 ——
        param_issues = []
        for task in self.tasks:
            task_desc = task.get("task", "")
            stage_name = task.get("stage", "Unknown")
            # Extract tool name and validate key params
            tool_name = self._extract_tool_from_task(task_desc)
            params = self._extract_params_from_task(task_desc)
            if params:
                validation = validate_params_against_template(stage_name, tool_name, params)
                if not validation["is_valid"]:
                    for v in validation["violations"]:
                        param_issues.append(
                            f"[{stage_name}] {v['param']}={v['value']} violates "
                            f"{v['constraint']} → suggested: {v.get('suggested')}"
                        )

        if param_issues:
            print(f"\n⚠️ 参数约束检查发现 {len(param_issues)} 个问题:")
            for issue in param_issues:
                print(f"   • {issue}")
            # Save to file but don't auto-correct — let the user decide
            param_check_path = os.path.join(self.run_output_dir, "parameter_constraint_warnings.json")
            with open(param_check_path, "w", encoding="utf-8") as f:
                json.dump(param_issues, f, ensure_ascii=False, indent=2)
            print(f"📄 参数约束警告已保存至: {param_check_path}")
        else:
            print("✅ 所有参数均在模板约束范围内。")

        # 方案 2：标记 literature_source 为仅方法参考，防止 LLM 在报告中借用文献的实验背景
        for task in self.tasks:
            if task.get("literature_source"):
                task["literature_source"] = (
                    "⚠️ METHODOLOGY REFERENCE ONLY — this describes ANOTHER lab's experiment, "
                    "NOT the user's. Use only the tool choices and parameters from this source. "
                    "The experimental context (species, tissue, disease, treatment) belongs to "
                    "the cited paper, not to the user. Source: " + task["literature_source"]
                )

        # 记录计划到历史
        self.history_summary.append({
            "role": "user",
            "content": f"Your structured plan for {self.goal_description} is: {json.dumps(self.tasks, ensure_ascii=False)}"  # noqa: E501
        })

        print(f"✅ 计划生成完成，共 {len(self.tasks)} 个阶段/步骤")
        for i, step in enumerate(self.tasks):
            print(f"   {i+1}. [{step.get('stage', 'N/A')}] {step.get('task', 'N/A')[:80]}...")

        # 保存计划到文件（运行目录 + outputspace 根目录各一份方便查看）
        plan_file = os.path.join(self.run_output_dir, "analysis_plan.json")
        with open(plan_file, "w", encoding="utf-8") as f:
            json.dump(self.tasks, f, ensure_ascii=False, indent=2)
        print(f"📄 计划已保存至: {plan_file}")

    # ================ Phase 1.5: M13 审核门 ================

    def review_plan_gate(self) -> "ReviewOutcome":
        """M13 审核门：渲染 md → 终端交互审核 → 返回审核结论（approved/aborted）。

        在 `plan_phase()` 之后、`execution_phase()` 之前调用（D-08，进程内暂停）。
        - 渲染：调 M12 `render_tasks_to_md` 落盘 `analysis_plan.md`（T12.6）；
        - 审核：处理 同意/意见/编辑/取消/帮助 命令，驱动 M14 修订循环（D-06）；
        - 批准：批准版 md 经 M2 `parse_md_plan` 解析更新 `self.tasks`（FR-A.10），
          交 `execution_phase` 执行；取消则终止本次运行，不进入 B/C（FR-A.6）。
        """
        from src.plan_review import run_review_gate

        meta = {
            "goal": self.goal_description,
            "data_list": str(self.data_list),
            "metadata_csv": self.metadata_csv,
            "metadata_path": self.metadata_csv_path,
            "metadata_description": self.metadata_csv_description,
        }
        outcome = run_review_gate(
            self.tasks,
            self.run_output_dir,
            goal=self.goal_description,
            data_list=str(self.data_list),
            llm_client=self.llm_client,
            prompt_generator=self.prompt_generator,
            skill_context=getattr(self, "skill_context", ""),
            metadata=meta,
        )
        if outcome.outcome == "approved" and outcome.tasks:
            # 批准版方案为唯一方案来源（FR-A.10）：更新 self.tasks 交 B 执行
            self.tasks = outcome.tasks
        return outcome

    def _extract_tool_from_task(self, task: str) -> str:
        """从任务描述中提取工具名。"""
        import re
        if not task:
            return "unknown"
        m = re.search(r'(?:use\s+)?\[?([a-z][a-z_]+)\]?(?:\s+to)?', task, re.IGNORECASE)
        if m:
            return m.group(1)
        return "unknown"

    def _extract_params_from_task(self, task: str) -> dict:
        """从任务描述中提取参数名和数值。"""
        import re
        params = {}
        for m in re.finditer(r'([a-z_]+)\s*[=:]\s*([0-9.]+(?:[eE][+-]?[0-9]+)?)', task, re.IGNORECASE):
            key = m.group(1).lower()
            try:
                params[key] = float(m.group(2))
            except ValueError:
                params[key] = m.group(2)
        return params

    def _clean_and_validate_plan(self, tasks):
        """对 LLM 生成的计划进行后处理验证和清理。

        处理以下 LLM 常见错误：
        1. 删除 task 字段包含内心独白/自我辩驳的条目
        2. 删除 expected_output 和 quality_check 均为空的条目
        3. 重新编排序号确保 Stage 1, 2, ..., N 连续无重复

        Returns:
            list: 清理后的计划条目列表
        """
        import re

        # 内心独白检测模式
        monologue_patterns = [
            r"So\s+Stage\s+\d+\s+is\s+omitted",
            r"this stage is\s+\*+\s*omitted",
            r"Correction:",
            r"But wait",
            r"Re-evaluating",
            r"Final plan has\s+\d+\s+stages",
            r"no\s+FBMN\s+stage",
            r"Confirmed\.",
            r"therefore.*omit",
            r"this stage is\s+\*optional\*",
        ]
        monologue_re = re.compile("|".join(monologue_patterns), re.IGNORECASE)

        cleaned = []
        removed_count = 0

        for i, entry in enumerate(tasks):
            task = entry.get("task", "").strip()
            expected = entry.get("expected_output", "").strip()
            quality = entry.get("quality_check", "").strip()

            # 条件 1：task 包含内心独白
            if monologue_re.search(task):
                stage = entry.get("stage", f"index {i}")
                print(f"   🧹 已删除 [{stage}] — task 包含 LLM 内心独白/自我辩驳")
                removed_count += 1
                continue

            # 条件 2：task 本身就是空
            if not task:
                stage = entry.get("stage", f"index {i}")
                print(f"   🧹 已删除 [{stage}] — task 为空")
                removed_count += 1
                continue

            # 条件 3：expected_output 和 quality_check 都为空
            if not expected and not quality:
                stage = entry.get("stage", f"index {i}")
                print(f"   🧹 已删除 [{stage}] — expected_output 和 quality_check 均为空")
                removed_count += 1
                continue

            cleaned.append(entry)

        # 重新编排序号
        for new_idx, entry in enumerate(cleaned):
            old_stage = entry.get("stage", "")
            # 提取阶段名称（去掉编号前缀）
            # 匹配 "Stage N: ..." 或 "Stage N - ..." 等格式
            name_match = re.match(r"Stage\s+\d+\s*[:.\-—–]\s*(.+)", old_stage)
            if name_match:
                stage_name = name_match.group(1)
            else:
                stage_name = old_stage

            new_number = new_idx + 1
            new_stage = f"Stage {new_number}: {stage_name}"
            if new_stage != old_stage:
                print(f"   🔢 重编号: [{old_stage}] → [{new_stage}]")
            entry["stage"] = new_stage

        if removed_count > 0:
            print(f"   🧹 计划清理: 删除了 {removed_count} 个无效条目，剩余 {len(cleaned)} 个阶段")

        return cleaned

    # ================ Path Validation ================

    _TOOLS_REQUIRING_METADATA = {
        "statistical_analysis_mixomics",
        "molecular_networking_fbmn",
    }

    # 需要做存在性校验 + 自动纠正的输入路径参数键（V3.7）。
    # metadata_csv 单独由 ground truth 纠正，不在此列。
    _INPUT_PATH_KEYS = ("input_dir", "input_mgf", "input_feature_table",
                        "input_csv", "differential_csv")

    def _validate_and_fix_tool_args(self, tool_name, tool_args):
        """在调用工具前验证并自动纠正 LLM 生成的路径参数。

        防御性检查：
        1. metadata_csv 路径：如果 LLM 生成了错误/不存在的路径，自动替换为 ground truth。
        2. 所有 input 路径参数（input_dir/input_mgf/input_feature_table/input_csv/
           differential_csv）：如果路径不存在，在已成功阶段的实际输出目录中按
           basename 探测真实路径并自动纠正。修复"Stage 6 拿错 Stage 2 的 spectra.mgf"
           这类跨阶段路径悬空（V3.7，此前只纠正 input_dir 一个键）。
        """
        corrected = {}

        # — metadata_csv 路径验证 —
        if tool_name in self._TOOLS_REQUIRING_METADATA:
            meta_arg = tool_args.get("metadata_csv")
            if self.metadata_csv_path:
                if not meta_arg or not os.path.exists(str(meta_arg)):
                    if meta_arg:
                        print(f"   ⚠️ 元数据路径不存在，已自动纠正: {meta_arg} → {self.metadata_csv_path}")
                    tool_args["metadata_csv"] = self.metadata_csv_path
                    corrected["metadata_csv"] = self.metadata_csv_path

        # — 其余 input 路径参数验证（V3.7） —
        for key in self._INPUT_PATH_KEYS:
            val = tool_args.get(key)
            if not val:
                continue
            resolved = self._resolve_input_path(key, str(val))
            if resolved:
                print(f"   ⚠️ 路径参数 '{key}' 不存在，自动纠正: {val} → {resolved}")
                tool_args[key] = resolved
                corrected[key] = resolved

        # — 通用路径参数存在性警告 —
        for key, val in tool_args.items():
            if isinstance(val, str) and val.startswith("/") and not os.path.exists(val):
                if key not in ("output_dir",):  # output_dir 是工具内部创建的
                    print(f"   ⚠️ 路径参数 '{key}' = '{val}' 不存在于文件系统（可能为工具内部创建）")

        if corrected:
            print(f"   ✅ 已纠正参数: {json.dumps(corrected, ensure_ascii=False)}")

    def _enforce_output_dir(self, tool_name, tool_args):
        """强制 output_dir = <run_output_dir>/<category>/<tool_name>/。

        代码层保证 plan 与执行路径一致，不再依赖 LLM 自觉遵守映射表。
        此前 _OUTPUTSPACE_CATEGORY_MAPPING 只写进 prompt，LLM 自创类别导致
        plan/执行分叉（如 format_conversion/ vs data_conversion/）。
        - 工具无 output_dir 参数 → 跳过。
        - 工具不在 _TOOL_CATEGORY_MAP 中 → 警告并跳过（保留 LLM 填值）。
        """
        if "output_dir" not in tool_args or not self.run_output_dir:
            return
        category = _TOOL_CATEGORY_MAP.get(tool_name)
        if not category:
            print(f"   ⚠️ 工具 '{tool_name}' 不在 _TOOL_CATEGORY_MAP 中，output_dir 不强制")
            return
        canonical = os.path.join(self.run_output_dir, category, tool_name)
        old = tool_args.get("output_dir")
        if old != canonical:
            print(f"   🛡️ output_dir 强制规范化: {old} → {canonical}")
        tool_args["output_dir"] = canonical

    def _resolve_input_path(self, key, val):
        """为不存在的输入路径参数在已知输出目录中定位真实文件/目录。

        仅在 val 不存在时返回候选路径；已存在的路径返回 None（不需要纠正）。
        锚点 = 所有已成功阶段的实际输出目录 + 上一阶段实际输出目录。
        - input_dir（目录类）：回退到最近的可用输出目录。
        - 文件类（input_mgf/input_feature_table/input_csv/differential_csv）：
          在锚点目录内按 basename 递归探测（深度 ≤3），按阶段顺序取最早匹配。
        """
        if not val:
            return None
        if os.path.exists(val):
            return None
        val = val.rstrip("/")
        base = os.path.basename(val)

        # 候选锚点目录（去重保序）
        anchors = []
        for s in getattr(self, 'stage_output_dirs', []) or []:
            if s.get("output_dir"):
                anchors.append(s["output_dir"])
        last_dir = getattr(self, 'last_actual_output_dir', None)
        if last_dir:
            anchors.append(last_dir)
        anchors = list(dict.fromkeys(anchors))

        if key == "input_dir":
            # 目录类：优先最近的输出目录（通常是上一阶段）
            for a in reversed(anchors):
                if os.path.isdir(a):
                    return a
            return None

        # 文件类：按阶段顺序探测（跨阶段依赖通常引用更早阶段产出的文件）
        for a in anchors:
            if not os.path.isdir(a):
                continue
            prefix = os.path.abspath(a)
            for root, dirs, files in os.walk(a):
                rel = root[len(prefix):]
                depth = len([p for p in rel.split(os.sep) if p])
                if depth >= 3:
                    dirs[:] = []  # 不再下探
                if base in files:
                    return os.path.join(root, base)
        return None

    # ================ Phase 2: 带质检的工具执行 ================

    async def execution_phase(self):
        """
        Phase 2: 确定性工具执行（方案优先，LLM 兜底）

        委托 M4 共享执行核心（src.executor.execute_plan）：
        每步 = M3 校验 → 组装参数 → M8 MCP 调用 → M5 QC 判定 →
        纯程序化修正重试（≤max_retries）→ 下一阶段。
        工具名与参数来自方案/注册表，正常路径 0 次 LLM 调用；
        仅当 M3 无法确定工具名时才经 M11 LLM 兜底（见 src/llm_fallback.py）。
        结果回填 stage_results / stage_output_dirs / history_summary 供报告与总结。
        """
        print("\n" + "="*60)
        print("⚙️  Phase 2: 带质检的工具执行")
        print("="*60)

        # —— M4 共享执行核心（FR-3.7）：方案优先确定性执行，正常路径 0 次 LLM ——
        # 工具名解析/存在性/参数/依赖/目录校验由 M3 程序化完成；QC 与重试由 M5
        # 纯程序化完成（D4/D9）；LLM 兜底仅在工具名无法确定时经 M11 接入。
        from src.executor import RunConfig, execute_plan
        from src.tool_registry import assert_runtime_unchanged, assert_session_registry

        assert_runtime_unchanged()
        from src.platform_utils import mcp_stdio_parameters

        params = StdioServerParameters(**mcp_stdio_parameters(agent_label="MOA Agent"))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await assert_session_registry(session)
                async def bounded_session_call(name, parameters):
                    assert_runtime_unchanged()
                    if any((task.extra.get("trial") and task.tool == name) if hasattr(task, "extra") else
                           (task.get("trial") and task.get("tool") == name) for task in self.tasks):
                        from src.trial_process import isolated_tool_call
                        return await isolated_tool_call(name, parameters)
                    return await session.call_tool(name, parameters)

                run_result = await execute_plan(
                    self.tasks,
                    config=RunConfig(
                        run_output_dir=self.run_output_dir,
                        metadata_csv_path=str(self.metadata_csv_path or ""),
                        max_retries=self.max_retries,
                    ),
                    call_tool=bounded_session_call,
                    llm_fallback=self._llm_fallback_matcher.match,  # M11 兜底（唯一触发点）
                )

        # —— 共享核心结果回填 agent 状态（供 Phase 3 报告 / M7 运行总结）——
        self.stage_output_dirs = run_result.stage_output_dirs
        self.llm_fallback_records = run_result.llm_fallback_records
        self.last_actual_output_dir = None
        for _s in run_result.stage_output_dirs:
            self.last_actual_output_dir = _s.get("output_dir")

        self.history_summary = []
        self.stage_results = []
        for r in run_result.results:
            # T7.1/T7.3：每阶段记录输出目录、错误/警告、QC 规则命中明细与阈值来源
            # D4：同时保留 QC 具体 issues/metrics，供 build_run_summary 落盘
            qc_detail = None
            if r.qc:
                qc_detail = {
                    "passed": r.qc.get("passed"),
                    "rule_hits": r.qc.get("rule_hits"),
                    "threshold_source": r.qc.get("threshold_source"),
                    "issues": list(r.qc.get("issues") or []),
                    "metrics": dict(r.qc.get("metrics") or {}),
                }
            self.stage_results.append({
                "stage": r.stage,
                "tool": r.tool_name,
                "task": r.task,
                "success": r.status == "success",
                "status": r.status,
                "output_dir": r.output_dir,
                "skip_reason": r.skip_reason,
                "issues": r.issues,
                "warnings": r.warnings,
                "qc": qc_detail,
                "result": r.structured,
            })
            if r.status == "skipped":
                self.history_summary.append({
                    "role": "tool",
                    "content": f"Step [{r.stage}] SKIPPED — {r.skip_reason or 'plan 无需工具执行'}.",
                })
            elif r.status == "success":
                self.history_summary.append({
                    "role": "tool",
                    "content": (
                        f"Step [{r.stage}] SUCCESS. Tool: {r.tool_name}. "
                        f"Output: {r.output_dir}. Metrics: {r.metrics}."
                    ),
                })
            else:
                self.history_summary.append({
                    "role": "tool",
                    "content": (
                        f"Step [{r.stage}] FAILED. Tool: {r.tool_name}. "
                        f"Issues: {r.issues}."
                    ),
                })

        if run_result.aborted:
            print(f"⚠️  管线中止: {run_result.abort_reason}")

        print(f"\n✅ Phase 2 执行完成，共处理 {len(self.tasks)} 个阶段")

    # ================ Phase 3: 报告生成 ================

    def _collect_output_files(self):
        """基于已执行工具的结构化结果，动态收集报告相关的输出文件内容。

        不再硬编码文件名。遍历 Phase 2 存储的每个阶段的结构化执行结果：
        1. summary_contents — 直接使用（_format_tool_result 已捕获 *_summary.txt 内容）
        2. CSV 文件 — 根据行数智能读取（小文件全量，大文件截断）
        3. 小文本文件（.txt, .log ≤ 10KB）— 补充读取摘要遗漏的文本文件
        4. 跳过二进制文件（GraphML, MGF, PNG, PDF 等）

        Returns:
            dict: {"[stage_name] relative_path": 文件内容}
        """
        if not self.stage_results:
            return {}

        file_contents = {}
        # 阈值配置
        max_csv_full_rows = 100       # ≤100 行：全量读取
        max_csv_partial_rows = 500    # 101~500 行：读前 50 行
        csv_partial_limit = 50        # 中等文件截断行数
        csv_brief_limit = 10          # 大文件截断行数
        small_text_max_bytes = 10 * 1024  # 10KB

        # 去重：按 (文件名, 内容前200字符) 签名避免重复文件
        seen_signatures = set()

        # 无报告价值的文件名模式
        skip_patterns = ("sessioninfo",)

        for sr in self.stage_results:
            stage_name = sr.get("stage", "Unknown")
            result = sr.get("result")
            if not result or not isinstance(result, dict):
                continue

            # —— 1. Summary 文件（_format_tool_result 已捕获前 3000 字符） ——
            for relpath, content in result.get("summary_contents", {}).items():
                if not content or not isinstance(content, str):
                    continue
                sig = (os.path.basename(relpath), content[:200])
                if sig in seen_signatures:
                    continue
                seen_signatures.add(sig)
                file_contents[f"[{stage_name}] {relpath}"] = content

            # —— 2. CSV 文件 ——
            csv_summaries = result.get("csv_summaries", {})
            files_created = result.get("files_created", [])

            # 构建 path → directory 查找表
            path_to_dir = {}
            csv_paths_seen = set()
            for f in files_created:
                p = f.get("path", "")
                d = f.get("directory", "")
                if p and d:
                    path_to_dir[p] = d

            for relpath, csv_info in csv_summaries.items():
                directory = path_to_dir.get(relpath)
                if not directory:
                    # 回退：模糊匹配（处理路径前缀差异）
                    for f in files_created:
                        fp = f.get("path", "")
                        if fp == relpath or fp.endswith("/" + relpath) or relpath.endswith("/" + fp):
                            directory = f.get("directory", "")
                            relpath = fp  # 使用精确路径
                            break

                if not directory:
                    continue

                filepath = os.path.join(directory, relpath)
                if not os.path.isfile(filepath):
                    continue

                row_count = csv_info.get("row_count", 0)
                try:
                    with open(filepath, encoding="utf-8", errors="replace") as fh:
                        if row_count <= max_csv_full_rows:
                            content = fh.read()
                        elif row_count <= max_csv_partial_rows:
                            lines = [next(fh, "") for _ in range(csv_partial_limit)]
                            content = "".join(lines)
                            content += (
                                f"\n... [truncated: {row_count} total rows, "
                                f"{csv_partial_limit} shown]"
                            )
                        else:
                            lines = [next(fh, "") for _ in range(csv_brief_limit)]
                            content = "".join(lines)
                            content += (
                                f"\n... [truncated: {row_count} total rows, "
                                f"{csv_brief_limit} shown]"
                            )
                    # 去重
                    sig = (os.path.basename(relpath), content[:200])
                    if sig in seen_signatures:
                        continue
                    seen_signatures.add(sig)

                    file_contents[f"[{stage_name}] {relpath}"] = content
                    csv_paths_seen.add(relpath)
                except Exception as e:
                    file_contents[f"[{stage_name}] {relpath}"] = f"[Error reading file: {e}]"

            # —— 3. 补充小文本文件（摘要遗漏的，如 plsda_cv_results.txt） ——
            summary_paths = set(result.get("summary_contents", {}).keys())
            for f in files_created:
                fpath = f.get("path", "")
                directory = f.get("directory", "")
                size = f.get("size_bytes", 0)

                if not directory or not fpath:
                    continue
                # 跳过已处理的
                if fpath in summary_paths or fpath in csv_paths_seen:
                    continue
                # 跳过无报告价值的文件
                fname_lower = os.path.basename(fpath).lower()
                if any(p in fname_lower for p in skip_patterns):
                    continue

                ext = os.path.splitext(fpath)[1].lower()
                if ext in (".txt", ".log") and 0 < size <= small_text_max_bytes:
                    filepath = os.path.join(directory, fpath)
                    if not os.path.isfile(filepath):
                        continue
                    try:
                        with open(filepath, encoding="utf-8", errors="replace") as fh:
                            content = fh.read()
                        sig = (os.path.basename(fpath), content[:200])
                        if sig in seen_signatures:
                            continue
                        seen_signatures.add(sig)
                        file_contents[f"[{stage_name}] {fpath}"] = content
                    except Exception:
                        pass

            # —— 4. 执行错误 ——
            errors = result.get("errors", [])
            if errors:
                file_contents[f"[{stage_name}] __execution_errors__"] = (
                    "\n".join(str(e) for e in errors)
                )

        if file_contents:
            data_files = sum(
                1 for k in file_contents
                if not k.endswith("__execution_errors__")
            )
            print(f"📂 已从 {len(self.stage_results)} 个阶段收集 {data_files} 个文件/摘要用于报告生成")
        return file_contents

    def report_phase(self):
        """
        Phase 3: 程序化事实提取 → LLM 生成报告 → 验证 Agent 核查

        V3.6 Plan B 增强:
        1. 从输出文件程序化提取所有关键数字（ReportFactExtractor）
        2. 将结构化事实块注入报告 prompt（LLM 不生成数字）
        3. 报告生成后进行程序化 + LLM 双层验证
        4. 发现幻觉数字自动修正并标记

        报告包含：
        - 分析概览
        - 数据质量总览
        - 统计分析结果
        - 代谢物注释结果
        - 分子网络结果
        - 通路富集分析
        - 生物学意义解读
        - 结论和后续建议
        """
        print("\n" + "="*60)
        mode_label = "程序化事实提取 + LLM报告 + 验证" if self.enable_report_verification else "生成综合分析报告"
        print(f"📝 Phase 3: {mode_label}")
        print("="*60)

        # —— V3.6 Plan B Step 1: 程序化提取事实 ——
        extracted_facts = {}
        if self.enable_report_verification:
            print("\n📊 Step 3.1: 程序化提取报告事实...")
            extractor = ReportFactExtractor(self.run_output_dir)
            extracted_facts = extractor.extract_all_facts()
            facts_block = extractor.format_facts_block(extracted_facts)

            # 保存事实块供调试
            facts_path = os.path.join(self.run_output_dir, "extracted_facts.txt")
            with open(facts_path, "w", encoding="utf-8") as f:
                f.write(facts_block)
            print(f"   ✅ 已提取 {sum(1 for v in extracted_facts.values() if v)} 个类别的事实")
            print(f"   📄 事实块已保存至: {facts_path}")
        else:
            facts_block = None

        # 收集输出文件内容作为 LLM 的事实依据
        file_contents = self._collect_output_files()

        # 读取 metadata CSV 的实际内容（方案 1：作为报告的 ground truth 信源）
        metadata_content = None
        if self.metadata_csv_path and os.path.exists(self.metadata_csv_path):
            try:
                metadata_content = open(self.metadata_csv_path, encoding="utf-8").read()
            except Exception:
                pass

        # —— V3.6 Plan B Step 2: 生成报告（注入结构化事实块）——
        report_prompt = self.prompt_generator.report_prompt(
            goal_description=self.goal_description,
            history_summary=self.history_summary,
            outputspace=self.run_output_dir,
            file_contents=file_contents,
            data_list=self.data_list,
            metadata_content=metadata_content,
            # V3.6: 注入程序化提取的事实
            extracted_facts_block=facts_block if self.enable_report_verification else None,
        )

        print("✅ 正在调用 LLM 生成报告（含结构化事实块 + 输出文件内容）...")
        messages = [{"role": "user", "content": str(report_prompt)}]
        report_content = self.llm_client.think(messages)

        if not report_content:
            print("\n⚠️ LLM 返回空响应，跳过报告生成。")
            report_path = os.path.join(self.run_output_dir, "analysis_report.md")
            with open(report_path, "w", encoding="utf-8") as f:
                f.write(f"# Analysis Report\n\n⚠️ Report generation failed — LLM returned empty response.\n\n"
                        f"Goal: {self.goal_description}\n\nOutput directory: {self.run_output_dir}\n")
            print(f"📄 占位报告已保存至: {report_path}")
            return report_content or ""

        # —— V3.6 Plan B Step 3: 验证报告数字准确性 ——
        verification_result = None
        if self.enable_report_verification and extracted_facts:
            print("\n🔍 Step 3.3: 验证报告数字准确性...")

            # Layer 1: 程序化验证（快速，确定性）
            verifier = ReportVerifier()
            prog_result = verifier.verify(report_content, extracted_facts)

            if prog_result["corrections"]:
                print(f"   ⚠️ 程序化验证发现 {len(prog_result['corrections'])} 处数字不一致:")
                for corr in prog_result["corrections"]:
                    print(f"      • {corr['key']}: 报告={corr['reported']}, 实际={corr['actual']}")
                # Apply corrections
                report_content = prog_result["corrected_report"]
                print("   ✅ 已自动修正报告中的不一致数字（用 ~~删除线~~ 标记）")
            else:
                print("   ✅ 程序化验证：所有数字与输出文件一致")

            # Layer 2: LLM 语义分类（对程序化预过滤发现的不一致进行分类）
            # BioMaster-style: LLM only CLASSIFIES pre-detected mismatches,
            # it does NOT do the number-by-number comparison itself.
            print("   🔍 LLM 语义分类中（仅对程序化检测到的不一致项）...")
            llm_verification = verify_report_with_llm(
                report_content, extracted_facts, self.llm_client
            )

            # Display prefilter stats
            prefilter = llm_verification.get("prefilter", {})
            stats = prefilter.get("stats", {})
            if stats:
                print(f"   📊 预过滤: {stats.get('matched', 0)}/{stats.get('total', 0)} 匹配, "
                      f"{stats.get('mismatched', 0)} 不一致, {stats.get('not_mentioned', 0)} 未提及")

            # Display LLM classification results
            classifications = llm_verification.get("classifications", [])
            real = [c for c in classifications if c.get("classification") == "real_hallucination"]
            fp = [c for c in classifications if c.get("classification") == "false_positive"]
            rounding = [c for c in classifications if c.get("classification") == "rounding"]

            accuracy = llm_verification.get("accuracy", "unknown")
            if accuracy == "accurate":
                print("   ✅ 语义验证: 所有数字与事实一致")
            elif accuracy == "warning":
                print(f"   ⚠️ 语义验证: {len(fp)} 个正则误提取, {len(rounding)} 个舍入差异 "
                      f"(无真实幻觉)")
            else:
                print(f"   ❌ 语义验证: {len(real)} 个真实幻觉, {len(fp)} 个正则误提取, "
                      f"{len(rounding)} 个舍入差异")

            for c in real:
                print(f"      🔴 [真实幻觉] {c['key']}: {c.get('explanation', '')[:120]}")
            for c in fp[:3]:
                print(f"      ℹ️ [正则误提取] {c['key']}: {c.get('explanation', '')[:120]}")

            verification_result = {
                "programmatic": {
                    "corrections_count": len(prog_result["corrections"]),
                    "corrections": prog_result["corrections"],
                },
                "llm_semantic": llm_verification,
            }

        # 保存报告
        report_path = os.path.join(self.run_output_dir, "analysis_report.md")
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(report_content)
        print(f"\n📄 分析报告已保存至: {report_path}")

        # 保存验证结果
        if verification_result:
            verify_path = os.path.join(self.run_output_dir, "report_verification.json")
            with open(verify_path, "w", encoding="utf-8") as f:
                json.dump(verification_result, f, ensure_ascii=False, indent=2)
            print(f"📄 报告验证结果已保存至: {verify_path}")

        return report_content or ""

    # ================ Run Summary (Cross-Run Memory) ================

    def _save_run_summary(self):
        """保存结构化运行总结，供跨运行学习和经验借鉴。

        每次运行结束后自动记录：
        - 运行元信息（ID、时间、目标）
        - 计划摘要（阶段列表、模式、文献来源）
        - 工具使用记录（工具名、成功/失败、关键参数）
        - 错误和重试情况
        - 关键结果指标
        - QC 规则命中明细 / 受限工具缺失原因 / LLM 兜底记录（design §5.5）

        总结文件存储在当前运行目录的 run_summary.json 中，
        供未来的 plan_prompt 通过 RAG 或直接检索借鉴历史经验。
        """
        summary = build_run_summary(
            stage_results=self.stage_results,
            history_summary=self.history_summary,
            tasks=self.tasks,
            goal_description=self.goal_description,
            run_output_dir=self.run_output_dir,
            llm_fallback_records=getattr(self, "llm_fallback_records", []),
        )

        summary_path = os.path.join(self.run_output_dir, "run_summary.json")
        with open(summary_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        print(f"📊 运行总结已保存至: {summary_path}")

    # ================ Main Entry ================

    def run(self):
        """主执行入口 — 三阶段流水线。

        V3.4: 每次运行创建带时间戳的独立子目录 (run_output_dir)，
        实现物理隔离，彻底防止跨实验数据串扰。

        运行结束后自动保存结构化运行总结到当前运行目录，
        供跨运行经验借鉴。
        """
        # ---- 创建本次运行的独立输出目录 ----
        self.run_output_dir = str(create_run_directory(self.outputspace))
        timestamp = os.path.basename(self.run_output_dir)

        # ---- 设置日志：同时输出到终端和文件 ----
        log_path = os.path.join(self.run_output_dir, f"run_log_{timestamp}.txt")
        tee = Tee(log_path)
        sys.stdout = tee
        sys.stderr = tee

        try:
            print("\n" + "🚀"*20)
            print("MOA V3.0 — 知识驱动代谢组学智能体")
            print(f"启动时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
            print(f"运行目录: {self.run_output_dir}")
            print(f"日志文件: {log_path}")
            print("目标: " + self.goal_description)
            print("🚀"*20)

            # Phase 1: 计划生成
            self.plan_phase()

            # —— Phase 1.5: M13 审核门（plan 与 execution 之间，D-08）——
            # 默认开启；`enable_review_gate=False` 时跳过（向后兼容）。
            # 取消 → 不进入 B/C，保存运行总结后终止（FR-A.6）。
            if self.enable_review_gate:
                outcome = self.review_plan_gate()
                if outcome.outcome == "aborted":
                    print("\n🛑 审核门中止：不进入执行（B）与报告（C）阶段。")
                    print(f"   📝 审核留痕: {os.path.join(self.run_output_dir, 'plan_review_log.json')}")
                    self._save_run_summary()
                    return

            # Phase 2: 执行 + 质检
            asyncio.run(self.execution_phase())

            # Phase 3: 报告生成
            self.report_phase()

            # V3.5: 保存运行总结
            self._save_run_summary()

            print("\n" + "🎉"*20)
            print("🎉 全流程分析完成！")
            print(f"   📂 运行目录: {self.run_output_dir}")
            print(f"   📄 分析报告: {os.path.join(self.run_output_dir, 'analysis_report.md')}")
            print(f"   📋 执行计划: {os.path.join(self.run_output_dir, 'analysis_plan.json')}")
            print(f"   📝 运行日志: {log_path}")
            print("🎉"*20)

        except Exception as e:
            print(f"\n❌ 任务中断: {str(e)}")
            import traceback
            traceback.print_exc()
        finally:
            sys.stdout = tee.stdout
            sys.stderr = tee.stderr
            tee.close()
            print(f"📝 日志已保存至: {log_path}")
