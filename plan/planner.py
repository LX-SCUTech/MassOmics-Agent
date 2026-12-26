"""Shared Agent A entry points, input provenance and route context."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

from openai import OpenAI

import config as cfg
from src.llm_security import model_request_errors
from src.llm_session import gateway_session_headers

from .knowledge import KnowledgeBase
from .orchestrator import PlanningOrchestrator
from .schema import PlanDocument, classify_group_requirement, resolve_analysis_context


def _local_library_root() -> Path:
    return Path(__file__).resolve().parents[1] / "database_file"


def _catalog_produced_types(entries: list[dict]) -> set[str]:
    produced: set[str] = set()
    for entry in entries:
        primary_out = (entry.get("primary_output") or {}).get("artifact_type")
        if primary_out:
            produced.add(primary_out)
        for key in ("additional_outputs", "conditional_outputs", "input_dependent_outputs"):
            for port in entry.get(key) or []:
                art = port.get("artifact_type")
                if art:
                    produced.add(art)
        for route in (entry.get("dispatch") or {}).get("routes") or []:
            route_out = (route.get("primary_output") or {}).get("artifact_type")
            if route_out:
                produced.add(route_out)
            for port in route.get("additional_outputs") or []:
                art = port.get("artifact_type")
                if art:
                    produced.add(art)
    return produced


def _annotate_input_port(port: dict, produced_types: set[str]) -> dict:
    from src.type_planner import artifact_compatible

    annotated = deepcopy(port)
    if "artifact_type" in annotated:
        wanted = [annotated["artifact_type"], *annotated.get("alternative_artifact_types", [])]
        required_fields = annotated.get("required_fields", ())
        compat = sorted(
            actual
            for actual in produced_types
            if actual not in wanted
            and any(artifact_compatible(actual, target, required_fields=required_fields) for target in wanted)
        )
        if compat:
            annotated["compatible_types"] = compat
    return annotated


def _lightweight_catalog_row(entry: dict, produced_types: set[str]) -> dict:
    row = {
        "tool": entry["mcp_tools"][0],
        "stage": entry["stage"],
        "module": entry.get("module", ""),
        "input": _annotate_input_port(entry.get("primary_input", {}), produced_types),
        "output": deepcopy(entry.get("primary_output", {})),
        "purpose": entry.get("backend", ""),
    }
    if entry.get("additional_inputs"):
        row["additional_inputs"] = [_annotate_input_port(p, produced_types) for p in entry["additional_inputs"]]
    for key in ("additional_outputs", "conditional_outputs", "input_dependent_outputs"):
        if entry.get(key):
            row[key] = deepcopy(entry[key])
    dispatch = entry.get("dispatch") or {}
    if dispatch.get("selector_parameters"):
        routes = []
        for route in dispatch.get("routes") or []:
            item = {
                "when": deepcopy(route.get("when", {})),
                "input": _annotate_input_port(route["primary_input"], produced_types),
                "output": deepcopy(route["primary_output"]),
            }
            if route.get("additional_inputs"):
                item["additional_inputs"] = [_annotate_input_port(p, produced_types) for p in route["additional_inputs"]]
            routes.append(item)
        if routes:
            row["routes"] = routes
    return row


class Planner:
    def __init__(self, kb: KnowledgeBase, memory=None, *, completion=None, analysis_context=None):
        self.kb = kb
        self.memory = memory
        self._context_override = analysis_context
        self.analysis_context = resolve_analysis_context(analysis_context)
        self._completion = completion
        self.client = None
        self.prompt_audit = []
        self.planning_attempts = []
        self._logical_request_count = 0
        self._reference_audit = []
        self._data_profile = {}
        self._provenance = []

        if completion is None:
            if not cfg.MOA_PLANNING_API_KEY:
                raise RuntimeError("未配置 Agent A 的模型 API Key，请检查规划模型配置。")
            self._planning_session_id = str(uuid4())
            header = cfg.MOA_PLANNING_CONVERSATION_HEADER
            headers = ({header: self._planning_session_id} if header else
                       gateway_session_headers(cfg.MOA_PLANNING_BASE_URL, self._planning_session_id))
            with model_request_errors():
                self.client = OpenAI(api_key=cfg.MOA_PLANNING_API_KEY, base_url=cfg.MOA_PLANNING_BASE_URL,
                                     default_headers=headers, timeout=600, max_retries=2)
        self.orchestrator = PlanningOrchestrator(self)

    @staticmethod
    def _build_input_provenance(goal: str, user_description: str,
                                data_desc: str, references: str = "") -> list[dict]:
        """程序构建的来源边界：真实用户原文、输入文件事实、用户参考资料。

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
                "source": "input_files",
                "group_requirement": "",
            })
        reference_text = str(references or "").strip()
        if reference_text:
            records.append({
                "kind": "user_reference",
                "citation": f"User supplied reference. SHA-256 {hashlib.sha256(reference_text.encode()).hexdigest()}.",
                "source": "user",
                "group_requirement": "",
            })
        return records

    @staticmethod
    def _provenance_snapshot(plan: PlanDocument) -> list[dict]:
        """只使用当前计划的来源记录，重复指令以最后一次出现的位置为准。"""
        existing = plan.method_trace.input_provenance
        merged: list[dict] = []
        seen: set[str] = set()
        # Repeated instructions after a withdrawal must keep their latest position.
        for record in reversed(existing):
            if not isinstance(record, dict):
                continue
            key = json.dumps(record, sort_keys=True, ensure_ascii=False, default=str)
            if key in seen:
                continue
            seen.add(key)
            merged.append(deepcopy(record))
        merged.reverse()
        return merged

    @staticmethod
    def _provenance_record(kind: str, text: str, origin: str,
                          group_requirement: str = "") -> dict:
        if kind in {"reference_content", "user_reference"}:
            text = f"[{origin}] SHA-256 {hashlib.sha256(str(text or '').encode()).hexdigest()}"
        return {
            "kind": kind,
            "text": str(text or "").strip(),
            "source": origin,
            "group_requirement": group_requirement,
        }

    def _record_provenance(self, kind: str, text: str, origin: str,
                           group_requirement: str = "") -> None:
        record = self._provenance_record(kind, text, origin, group_requirement)
        if record not in self._provenance:
            self._provenance.append(record)

    def _reference_library_ctx(self, data_profile: dict | None = None) -> str:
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
        profile = (data_profile if data_profile is not None
                   else getattr(self, "_data_profile", None)) or {}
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

    def _lightweight_tool_catalog_ctx(self) -> str:
        from src.tool_registry import planning_entries

        entries = planning_entries()
        produced_types = _catalog_produced_types(entries)
        rows = [_lightweight_catalog_row(entry, produced_types) for entry in entries]
        return json.dumps(rows, ensure_ascii=False)

    def generate(self, data_path: str, data_desc: str, goal: str,
                 references: str = "", data_inspect: str = "",
                 data_profile: dict | None = None,
                 user_description: str | None = None) -> PlanDocument:
        from plan.validate_tools import plan_with_tool_check

        plan, _ = plan_with_tool_check(
            self, self.kb, goal, data_path, data_desc, references=references,
            data_inspect=data_inspect, data_profile=data_profile, user_description=user_description)
        return plan

    def revise(self, plan: PlanDocument, feedback: str, origin: str = "user", *,
               data_profile: dict | None = None, references=None) -> PlanDocument:
        if origin not in {"user", "validation"}:
            raise ValueError("origin must be user or validation")
        return self.orchestrator.revise_plan(plan, feedback=feedback, origin=origin,
                                             data_profile=data_profile, references=references)
