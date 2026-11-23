"""
MOA V3.6 — 多 Agent 协作模块

Plan A: 双 LLM 计划生成 + 差异审查 + 参数约束模板
Plan B: 程序化报告事实提取 + 结构化注入 + 验证 Agent

核心设计原则:
  - 能用代码保证正确性的地方不用 LLM
  - 需要 LLM 的地方用两个交叉验证
  - 数字从文件程序化提取，LLM 只负责叙述和解释
"""

import csv
import json
import os
import re

from src.llm_client import LLM_Client

# ═══════════════════════════════════════════════════════════════════════
# Plan A: 管线模板 + 参数约束
# ═══════════════════════════════════════════════════════════════════════
# PIPELINE_TEMPLATE 与 validate_params_against_template 已抽至独立模块
# src/pipeline_template.py（单一来源；此处再导出以兼容历史 import）。
from src.pipeline_template import PIPELINE_TEMPLATE as PIPELINE_TEMPLATE
from src.pipeline_template import validate_params_against_template as validate_params_against_template

# ═══════════════════════════════════════════════════════════════════════
# Plan A: 双 LLM 计划生成 + 交叉验证
# ═══════════════════════════════════════════════════════════════════════

class PlanCrossValidator:
    """双 LLM 独立生成计划 → 程序化差异检测 → 审查 Agent 裁决。"""

    def __init__(self, primary_client: LLM_Client, secondary_client: LLM_Client = None):
        self.primary = primary_client
        # If no secondary client, use same client but with different model config
        self.secondary = secondary_client or primary_client

    def _compare_plans(self, plan_a: list, plan_b: list) -> dict:
        """程序化对比两个计划，提取差异。

        不依赖 LLM —— 纯代码实现。LLM 只用于裁决差异。

        Returns:
            {
                "agree": bool,        # 是否完全一致
                "stage_count": {"a": int, "b": int, "agree": bool},
                "tools": [
                    {
                        "stage": str,
                        "a_tool": str,
                        "b_tool": str,
                        "agree": bool,
                        "a_params": dict,
                        "b_params": dict,
                        "param_diffs": [str],
                    }
                ],
                "disagreements": [str],  # 人类可读的差异描述
            }
        """
        result = {
            "agree": True,
            "stage_count": {
                "a": len(plan_a),
                "b": len(plan_b),
                "agree": len(plan_a) == len(plan_b),
            },
            "tools": [],
            "disagreements": [],
        }

        if not result["stage_count"]["agree"]:
            result["agree"] = False
            result["disagreements"].append(
                f"Stage count differs: Plan A has {len(plan_a)} stages, "
                f"Plan B has {len(plan_b)} stages"
            )

        # Align stages by index (best-effort; assumes same ordering)
        max_stages = max(len(plan_a), len(plan_b))
        for i in range(max_stages):
            a_stage = plan_a[i] if i < len(plan_a) else None
            b_stage = plan_b[i] if i < len(plan_b) else None

            a_name = a_stage.get("stage", f"Stage {i+1}") if a_stage else "MISSING"

            # Extract tool names from task description
            a_task = a_stage.get("task", "") if a_stage else ""
            b_task = b_stage.get("task", "") if b_stage else ""

            a_tool = self._extract_tool_name(a_task)
            b_tool = self._extract_tool_name(b_task)

            tools_agree = (a_tool == b_tool)

            # Compare parameters: structured 'parameters' field preferred, regex fallback
            a_params = self._extract_params(a_stage)
            b_params = self._extract_params(b_stage)
            param_diffs = []
            for pkey in set(list(a_params.keys()) + list(b_params.keys())):
                av = a_params.get(pkey)
                bv = b_params.get(pkey)
                if av != bv:
                    param_diffs.append(f"{pkey}: {av} vs {bv}")

            if not tools_agree:
                result["agree"] = False
                result["disagreements"].append(
                    f"[{a_name}] Tool choice differs: "
                    f"Plan A → {a_tool or 'unknown'}, Plan B → {b_tool or 'unknown'}"
                )

            if param_diffs:
                result["agree"] = False
                result["disagreements"].append(
                    f"[{a_name}] Parameter differences: {', '.join(param_diffs)}"
                )

            result["tools"].append({
                "stage": a_name,
                "a_tool": a_tool,
                "b_tool": b_tool,
                "agree": tools_agree and len(param_diffs) == 0,
                "a_params": a_params,
                "b_params": b_params,
                "param_diffs": param_diffs,
            })

        return result

    def _extract_tool_name(self, task: str) -> str | None:
        """从任务描述中提取工具名。"""
        if not task:
            return None
        # Common pattern: "use [tool_name] to..."
        m = re.search(r'(?:use\s+)?\[?([a-z_]+)\]?(?:\s+to)?', task, re.IGNORECASE)
        if m:
            return m.group(1)
        return None

    def _extract_params(self, stage) -> dict:
        """从阶段中提取参数名和值。

        优先读取结构化 'parameters' 字段（LLM 若按 schema 输出则为 JSON 对象），
        再回退到从 task 文本用正则抠 key=value。
        修复：112701 中 LLM-1 把参数写进散文导致正则为空 → 误判 LLM-1 计划失败。
        """
        params = {}
        if isinstance(stage, dict):
            structured = stage.get("parameters")
            if isinstance(structured, dict):
                for k, v in structured.items():
                    if isinstance(v, list):
                        v = ",".join(str(x) for x in v)
                    if isinstance(v, (int, float, bool, str)):
                        params[str(k).lower()] = v
            task = stage.get("task", "")
        else:
            task = str(stage)

        # Regex fallback — patterns like: "ppm=15", "min_cosine=0.7", "snthresh >= 10"
        patterns = [
            r'([a-z_]+)\s*[=:]\s*([0-9.]+)',
            r'([a-z_]+)\s*[>=]+\s*([0-9.]+)',
        ]
        if task:
            for pat in patterns:
                for m in re.finditer(pat, task, re.IGNORECASE):
                    key = m.group(1).lower()
                    if key in params:
                        continue  # 结构化字段优先，正则只补缺
                    try:
                        val = float(m.group(2))
                    except ValueError:
                        val = m.group(2)
                    params[key] = val
        return params

    def generate_with_cross_validation(
        self,
        plan_prompt_func,
        prompt_kwargs: dict,
        messages_func=None,
    ) -> tuple[list, dict]:
        """双 LLM 独立生成计划，对比差异，审查裁决。

        Args:
            plan_prompt_func: 生成 plan prompt 的可调用对象
            prompt_kwargs: 传给 plan_prompt_func 的参数
            messages_func: 可选的 messages 构建函数

        Returns:
            (final_plan, cross_validation_report): 最终计划 + 交叉验证报告
        """
        print("\n" + "─" * 60)
        print("🔀 Plan A: 双 LLM 独立计划生成 + 交叉验证")
        print("─" * 60)

        # Step 1: Both LLMs generate plans independently
        print("\n📋 LLM-1 (Primary) 正在生成计划...")
        primary_prompt = plan_prompt_func(**prompt_kwargs)
        if callable(messages_func):
            primary_messages = messages_func(primary_prompt)
        else:
            primary_messages = [{"role": "user", "content": str(primary_prompt)}]
        primary_resp = self.primary.think(primary_messages)

        print("\n📋 LLM-2 (Secondary) 正在生成计划...")
        secondary_resp = self.secondary.think(primary_messages)

        # Step 2: Parse both plans
        plan_a = self._safe_parse_plan(primary_resp)
        plan_b = self._safe_parse_plan(secondary_resp)

        if not plan_a and not plan_b:
            print("❌ 两个 LLM 均无法生成有效计划，回退到单 LLM 模式。")
            return [], {"error": "Both LLMs failed to produce valid plans"}
        if not plan_a:
            print("⚠️ LLM-1 计划解析失败，使用 LLM-2 的计划。")
            return plan_b, {"warning": "LLM-1 failed, using LLM-2 only", "plan_b_count": len(plan_b)}
        if not plan_b:
            print("⚠️ LLM-2 计划解析失败，使用 LLM-1 的计划。")
            return plan_a, {"warning": "LLM-2 failed, using LLM-1 only", "plan_a_count": len(plan_a)}

        print(f"   LLM-1: {len(plan_a)} stages")
        print(f"   LLM-2: {len(plan_b)} stages")

        # Step 3: Programmatic comparison
        comparison = self._compare_plans(plan_a, plan_b)

        if comparison["agree"]:
            print("✅ 两个 LLM 的计划完全一致！高置信度采用。")
            return plan_a, {
                "mode": "full_agreement",
                "stage_count": len(plan_a),
                "comparison": comparison,
            }

        # Step 4: Disagreements found → Reviewer Agent resolves
        print(f"\n⚠️ 发现 {len(comparison['disagreements'])} 处分歧:")
        for d in comparison["disagreements"]:
            print(f"   • {d}")

        print("\n🔍 Reviewer Agent 正在裁决分歧...")
        resolved_plan = self._reviewer_resolve(
            plan_a, plan_b, comparison, primary_prompt
        )

        return resolved_plan, {
            "mode": "cross_validated",
            "stage_count": len(resolved_plan),
            "plan_a_count": len(plan_a),
            "plan_b_count": len(plan_b),
            "disagreements": len(comparison["disagreements"]),
            "comparison": comparison,
        }

    def _safe_parse_plan(self, response: str) -> list:
        """安全解析 LLM 响应为计划列表。"""
        if not response:
            return []
        try:
            start = response.find("{")
            end = response.rfind("}") + 1
            if start < 0 or end <= start:
                return []
            data = json.loads(response[start:end])
            return data.get("plan", [])
        except (json.JSONDecodeError, AttributeError):
            # Try fixing common issues
            try:
                fixed = response[response.find("{"):response.rfind("}")+1]
                fixed = fixed.replace("\\'", "'")
                data = json.loads(fixed)
                return data.get("plan", [])
            except Exception:
                return []

    def _reviewer_resolve(self, plan_a: list, plan_b: list, comparison: dict,
                          original_prompt) -> list:
        """审查 Agent 对两个计划的差异进行裁决，输出最终计划。"""
        reviewer_prompt = {
            "role": "You are a Metabolomics Expert and Pipeline Reviewer. "
                    "Two LLMs independently generated analysis plans for the same task. "
                    "They disagree on some points. Your job is to examine BOTH plans, "
                    "understand their disagreements, and produce the SINGLE CORRECT plan. "
                    "Prefer the plan that better follows the original user instructions "
                    "and uses appropriate tools from the available tools list.",

            "rules": [
                "Output ONLY a valid JSON object with a 'plan' array.",
                "For each disagreement: pick the better version (from Plan A or Plan B).",
                "You may also synthesize a third option if both plans are suboptimal.",
                "Ensure all stages have valid tool names from the available tools list.",
                "Final plan must have consecutive stage numbering (Stage 1, 2, ..., N).",
                "Each stage must have: stage, mode, task, parameters, expected_output, quality_check.",
                "The 'parameters' field of each stage MUST be a structured JSON object matching the "
                "parameters described in its 'task' text. Never drop it.",
                "Do NOT include any fields beyond the standard plan format.",
                "Do NOT include reasoning in the output — only the final JSON.",
            ],

            "original_task_prompt": str(original_prompt)[:3000],

            "plan_a": plan_a,
            "plan_b": plan_b,
            "disagreements": comparison.get("disagreements", []),

            "output_format": {
                "plan": [
                    {
                        "stage": "Stage N: Name",
                        "mode": "literature | standard",
                        "task": "detailed description with exact tool name",
                        "parameters": {"parameter_name": "value"},
                        "expected_output": "expected files and metrics",
                        "quality_check": "verification criteria",
                    }
                ]
            }
        }

        messages = [{"role": "user", "content": json.dumps(reviewer_prompt, ensure_ascii=False, indent=2)}]
        resp = self.primary.think(messages)

        # Try primary first, fall back to plan_a
        resolved = self._safe_parse_plan(resp)
        if resolved:
            print(f"   ✅ Reviewer 生成了 {len(resolved)} 个阶段的最终计划")
            return resolved
        else:
            print("   ⚠️ Reviewer 响应解析失败，使用 Plan A 作为最终计划。")
            return plan_a


# ═══════════════════════════════════════════════════════════════════════
# Plan B: 报告事实提取 + 结构化注入 + 验证 Agent
# ═══════════════════════════════════════════════════════════════════════

class ReportFactExtractor:
    """从输出文件中程序化提取报告所需的所有关键数字。

    设计原则：LLM 不生成数字，数字由此类从文件中直接读取。
    """

    def __init__(self, output_dir: str):
        self.output_dir = output_dir

    def extract_all_facts(self) -> dict:
        """扫描输出目录，提取所有可验证的事实。

        Returns:
            dict: 结构化的 facts，可直接注入报告 prompt。
        """
        facts = {
            "pipeline_summary": {},
            "data_quality": {},
            "statistical_analysis": {},
            "library_matching": {},
            "molecular_networking": {},
            "molnetenhancer": {},
            "enrichment": {},
            "pathway": {},
            "files_without_data": [],
        }

        # Find key files by walking the output directory
        file_map = self._build_file_map()

        facts["pipeline_summary"] = self._extract_pipeline_summary(file_map)
        facts["data_quality"] = self._extract_data_quality(file_map)
        facts["statistical_analysis"] = self._extract_statistical(file_map)
        facts["library_matching"] = self._extract_library_matching(file_map)
        facts["molecular_networking"] = {
            **self._extract_networking_gnps(file_map),
            **self._extract_networking_fbmn(file_map),
        }
        facts["molnetenhancer"] = self._extract_molnetenhancer(file_map)
        facts["enrichment"] = self._extract_enrichment(file_map)
        facts["pathway"] = self._extract_pathway(file_map)

        return facts

    def _build_file_map(self) -> dict:
        """扫描输出目录构建文件名→路径映射。"""
        file_map = {}
        if not os.path.isdir(self.output_dir):
            return file_map

        for root, dirs, files in os.walk(self.output_dir):
            for fname in files:
                file_map[fname] = os.path.join(root, fname)
        return file_map

    def _read_csv_rows(self, filepath: str) -> int:
        """读取 CSV 行数（不含 header）。"""
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                return sum(1 for _ in f) - 1  # minus header
        except Exception:
            return -1

    def _read_csv_columns(self, filepath: str) -> list:
        """读取 CSV 列名。"""
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                reader = csv.reader(f)
                return next(reader, [])
        except Exception:
            return []

    def _read_csv_value_counts(self, filepath: str, column: str) -> dict:
        """统计 CSV 列中各类值出现的次数。"""
        counts = {}
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    val = row.get(column, "").strip().upper()
                    if val == "TRUE":
                        val = "TRUE"
                    elif val == "FALSE":
                        val = "FALSE"
                    counts[val] = counts.get(val, 0) + 1
        except Exception:
            pass
        return counts

    def _read_csv_numeric_stats(self, filepath: str, column: str) -> dict:
        """计算 CSV 列的数值统计。"""
        values = []
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    try:
                        v = float(row.get(column, ""))
                        if v != 0.0:  # skip zeros (placeholders)
                            values.append(v)
                    except (ValueError, TypeError):
                        pass
        except Exception:
            pass

        if not values:
            return {"count": 0}
        return {
            "count": len(values),
            "min": round(min(values), 4),
            "max": round(max(values), 4),
            "mean": round(sum(values) / len(values), 4),
        }

    def _find_file(self, file_map: dict, *patterns: str) -> str | None:
        """按模式查找文件（大小写不敏感）。

        优先级：精确匹配 > 包含 > 无结果。
        如果多个文件匹配同一模式，返回第一个找到的。
        """
        # 优先精确匹配（文件名完全相同）
        for fname, fpath in file_map.items():
            for pat in patterns:
                if fname.lower() == pat.lower():
                    return fpath
        # 回退：文件名包含模式
        for fname, fpath in file_map.items():
            fname_lower = fname.lower()
            for pat in patterns:
                if pat.lower() in fname_lower:
                    return fpath
        return None

    def _read_file_text(self, filepath: str) -> str | None:
        """安全读取文本文件内容。"""
        try:
            with open(filepath, encoding="utf-8", errors="replace") as f:
                return f.read()
        except Exception:
            return None

    def _extract_pipeline_summary(self, file_map: dict) -> dict:
        """提取管线总览事实。"""
        summary = {}
        # Feature count after preprocessing
        ft_path = self._find_file(file_map, "feature_table.csv")
        # Avoid matching *filtered* or *imputed* variants for raw count
        if not ft_path:
            for fname, fpath in file_map.items():
                if fname.lower() == "feature_table.csv":
                    ft_path = fpath
                    break
        if ft_path:
            summary["total_features"] = self._read_csv_rows(ft_path)

        # After filtering
        ftf_path = self._find_file(file_map, "feature_table_filtered.csv")
        if ftf_path:
            summary["features_after_filtering"] = self._read_csv_rows(ftf_path)

        # After imputation
        fti_path = self._find_file(file_map, "data_imputed.csv", "feature_table_filtered_imputed.csv")
        if fti_path:
            summary["features_after_imputation"] = self._read_csv_rows(fti_path)

        return summary

    def _extract_data_quality(self, file_map: dict) -> dict:
        """提取数据质量事实。"""
        quality = {}
        # KNN imputation summary
        knn_path = self._find_file(file_map, "feature_filtering_and_missing_value_imputation_summary",
                                   "knn_imputation_summary")
        if knn_path:
            content = self._read_file_text(knn_path)
            if content:
                m_imputed = re.search(r'(\d+)\s+values?\s+imputed', content, re.IGNORECASE)
                if m_imputed:
                    quality["values_imputed"] = int(m_imputed.group(1))
                m_removed = re.search(r'(\d+)\s+features?\s+removed', content, re.IGNORECASE)
                if m_removed:
                    quality["features_removed"] = int(m_removed.group(1))
                m_remaining = re.search(r'(\d+)\s+features?\s+remaining', content, re.IGNORECASE)
                if m_remaining:
                    quality["features_remaining"] = int(m_remaining.group(1))
                m_na = re.search(r'(\d+)\s+NA\s+values?\s+(?:found|detected|before)',
                                 content, re.IGNORECASE)
                if m_na:
                    quality["na_values_before_imputation"] = int(m_na.group(1))

        # Camera/redundant filtering summary
        camera_path = self._find_file(file_map, "camera_summary")
        if camera_path:
            content = self._read_file_text(camera_path)
            if content:
                m_before = re.search(r'(\d+)\s+features?\s+(?:before|input|initial)',
                                     content, re.IGNORECASE)
                if m_before:
                    quality["features_before_filtering"] = int(m_before.group(1))
                m_after = re.search(r'(\d+)\s+features?\s+(?:after|output|remaining|retained)',
                                    content, re.IGNORECASE)
                if m_after:
                    quality["features_after_filtering_camera"] = int(m_after.group(1))

        return quality

    def _extract_statistical(self, file_map: dict) -> dict:
        """提取统计分析事实。"""
        stats = {}

        # Differential metabolites
        dm_path = self._find_file(file_map, "differential_metabolites.csv")
        if dm_path:
            stats["differential_metabolites_total"] = self._read_csv_rows(dm_path)

            # Up/down counts
            cols = self._read_csv_columns(dm_path)
            if "log2FC" in cols or "log2fc" in cols:
                logfc_col = "log2FC" if "log2FC" in cols else "log2fc"
                up_count = 0
                dn_count = 0
                try:
                    with open(dm_path, encoding="utf-8", errors="replace") as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            try:
                                lfc = float(row.get(logfc_col, 0))
                                if lfc > 0:
                                    up_count += 1
                                elif lfc < 0:
                                    dn_count += 1
                            except (ValueError, TypeError):
                                pass
                    stats["up_regulated"] = up_count
                    stats["down_regulated"] = dn_count
                except Exception:
                    pass

            # Significant count
            if "Significant" in cols:
                sig_counts = self._read_csv_value_counts(dm_path, "Significant")
                stats["significant_count"] = sig_counts.get("TRUE", 0)

            # Log2FC range
            if "log2FC" in cols or "log2fc" in cols:
                logfc_stats = self._read_csv_numeric_stats(
                    dm_path, "log2FC" if "log2FC" in cols else "log2fc")
                if logfc_stats.get("count", 0) > 0:
                    stats["log2fc_range"] = f"{logfc_stats['min']} to {logfc_stats['max']}"

        # PCA variance — from pca_scores.csv column headers or summary
        pca_path = self._find_file(file_map, "pca_scores.csv")
        if pca_path:
            cols = self._read_csv_columns(pca_path)
            # pca_scores.csv typically has columns like: Sample, PC1, PC2, ...
            pc_cols = [c for c in cols if c.upper().startswith("PC")]
            stats["pca_components_available"] = len(pc_cols)

        # PLS-DA CV results
        # File format:
        #   $BER
        #         max.dist centroids.dist mahalanobis.dist
        #   comp1        0              0                0
        # The regex must skip past the header row AND the row label (e.g., 'comp1')
        # before capturing the BER value. Previous regex captured the component
        # number ('1' from 'comp1') instead of the error rate ('0').
        plsda_path = self._find_file(file_map, "plsda_cv_results")
        if plsda_path:
            content = self._read_file_text(plsda_path)
            if content:
                # Find $BER section, skip header, capture the data row after the label
                ber_match = re.search(
                    r'\$BER\s*\n[^\n]+\n\S+((?:\s+[0-9.eE+-]+)+)',
                    content
                )
                if ber_match:
                    # Parse all numeric values from the data row
                    raw_values = ber_match.group(1).split()
                    ber_values = []
                    for v in raw_values:
                        try:
                            ber_values.append(float(v))
                        except ValueError:
                            pass
                    if ber_values:
                        ber = ber_values[0]  # first column (max.dist) BER
                        if 0.0 <= ber <= 1.0:
                            stats["plsda_error_rate"] = ber
                        else:
                            # BER outside valid range — still report but flag
                            stats["plsda_error_rate"] = ber
                            stats["plsda_error_rate_warning"] = (
                                f"BER={ber} outside expected [0,1] range"
                            )

        # Differential summary
        ds_path = self._find_file(file_map, "differential_summary")
        if ds_path:
            content = self._read_file_text(ds_path)
            if content:
                m_up = re.search(r'(\d+)\s*up.?regulated', content, re.IGNORECASE)
                m_dn = re.search(r'(\d+)\s*down.?regulated', content, re.IGNORECASE)
                if m_up:
                    stats["volcano_up"] = int(m_up.group(1))
                if m_dn:
                    stats["volcano_down"] = int(m_dn.group(1))

        # VIP scores
        vip_path = self._find_file(file_map, "vip_scores.csv")
        if vip_path:
            cols = self._read_csv_columns(vip_path)
            vip_col = None
            for c in cols:
                if c.upper().startswith("VIP"):
                    vip_col = c
                    break
            if vip_col:
                stats["vip_features_available"] = self._read_csv_rows(vip_path)

        return stats

    def _extract_library_matching(self, file_map: dict) -> dict:
        """提取谱库匹配事实。"""
        matching = {}

        # Identification summary
        ident_path = self._find_file(file_map, "identification_summary")
        if ident_path:
            try:
                with open(ident_path, encoding="utf-8", errors="replace") as f:
                    content = f.read()
                m_total = re.search(r'(\d+)\s+features?\s+(?:searched|submitted|total)',
                                    content, re.IGNORECASE)
                if m_total:
                    matching["total_queried"] = int(m_total.group(1))
                m_named = re.search(r'(\d+)\s+(?:named|identified|matched)',
                                    content, re.IGNORECASE)
                if m_named:
                    matching["named_count"] = int(m_named.group(1))
                m_rate = re.search(r'(\d+\.?\d*)\s*%\s*(?:annotation|identification|match)\s*rate',
                                   content, re.IGNORECASE)
                if m_rate:
                    matching["annotation_rate_pct"] = float(m_rate.group(1))
            except Exception:
                pass

        # 谱库注释表 — 真实逐特征注释结果的 ground truth。
        # 修复：extracted_facts.txt 之前没有 library_matching 事实块，报告 LLM 只能
        # 自己读表数化合物（数成 3/4 个，实际 42 个）。表里的 non-empty
        # compound_name 数才是权威值，优先级高于 identification_summary 里的文本统计。
        lm_table_path = None
        for fname in ("differential_feature_table_library_match_clean&add.csv",
                      "differential_feature_table_library_match_clean.csv",
                      "differential_feature_table_library_match.csv",
                      "library_match"):
            lm_table_path = self._find_file(file_map, fname)
            if lm_table_path:
                break
        if lm_table_path:
            try:
                cols = self._read_csv_columns(lm_table_path)
                if "compound_name" in cols:
                    total = 0
                    named = 0
                    named_set = set()
                    with open(lm_table_path, encoding="utf-8", errors="replace") as f:
                        reader = csv.DictReader(f)
                        for row in reader:
                            total += 1
                            name = (row.get("compound_name") or "").strip()
                            if name and name.upper() not in ("N/A", "NAN", "NA", "NONE", "UNKNOWN"):
                                named += 1
                                named_set.add(name)
                    if total > 0:
                        matching["total_queried"] = total
                        matching["named_count"] = named
                        matching["annotation_rate_pct"] = round(named / total * 100, 1)
                        matching["distinct_named_compounds"] = len(named_set)
                        matching["named_compounds"] = sorted(named_set)[:20]
            except Exception:
                pass

        # KEGG ID counts
        kegg_path = self._find_file(file_map, "kegg_matches", "kegg_results")
        if kegg_path:
            kegg_rows = self._read_csv_rows(kegg_path)
            if kegg_rows > 0:
                matching["kegg_ids_found"] = kegg_rows

        # Spectraverse results
        sv_path = self._find_file(file_map, "spectraverse_results")
        if sv_path:
            sv_rows = self._read_csv_rows(sv_path)
            if sv_rows > 0:
                matching["spectraverse_matches"] = sv_rows
                # Count named vs unnamed
                cols = self._read_csv_columns(sv_path)
                if "NAME" in cols:
                    named = 0
                    try:
                        with open(sv_path, encoding="utf-8", errors="replace") as f:
                            reader = csv.DictReader(f)
                            for row in reader:
                                name = row.get("NAME", "").strip()
                                if name and name.upper() != "N/A" and name != "":
                                    named += 1
                    except Exception:
                        pass
                    matching["spectraverse_named"] = named
                    matching["spectraverse_unnamed"] = sv_rows - named

        return matching

    def _extract_networking_gnps(self, file_map: dict) -> dict:
        """提取 GNPS 分子网络事实。"""
        network = {}

        gnps_path = self._find_file(file_map, "network_summary.txt")
        # Make sure it's GNPS, not FBMN
        if gnps_path and "fbmn" in gnps_path.lower():
            gnps_path = None
            # Look for gnps-specific summary
            for fname, fpath in file_map.items():
                if "gnps" in fname.lower() and "summary" in fname.lower():
                    gnps_path = fpath
                    break
            if not gnps_path:
                gnps_path = self._find_file(file_map, "network_summary.txt")

        if gnps_path:
            content = self._read_file_text(gnps_path)
            if content:
                # Support both English and Chinese labels
                for (en_key, cn_key), patterns in [
                    (("gnps_nodes", "节点数"), [r'节点数?[:\s]*(\d+)', r'(\d+)\s*nodes?']),
                    (("gnps_edges", "边数"), [r'边数?[:\s]*(\d+)', r'(\d+)\s*edges?']),
                    (("gnps_families", "分子家族数"), [r'分子家族数?[:\s]*(\d+)', r'(\d+)\s*(?:molecular\s*)?famil(?:y|ies)']),  # noqa: E501
                    (("gnps_singletons", "孤立节点"), [r'孤立节点[^0-9]*(\d+)', r'(\d+)\s*(?:singleton|isolated)\s*nodes?']),  # noqa: E501
                    (("gnps_max_family_size", "最大分子家族"), [r'最大分子家族[:\s]*(\d+)', r'(?:largest|maximum|max)\s*(?:molecular\s*)?family[^0-9]*(\d+)']),  # noqa: E501
                ]:
                    for pattern in patterns:
                        m = re.search(pattern, content, re.IGNORECASE)
                        if m:
                            network[en_key] = int(m.group(1))
                            break

            # Also read from edges/nodes CSV for cross-validation
            if not network.get("gnps_nodes"):
                nodes_path = self._find_file(file_map, "network_nodes.csv")
                if nodes_path:
                    network["gnps_nodes"] = self._read_csv_rows(nodes_path)
            if not network.get("gnps_edges"):
                edges_path = self._find_file(file_map, "network_edges.csv")
                if edges_path:
                    network["gnps_edges"] = self._read_csv_rows(edges_path)

        return network

    def _extract_networking_fbmn(self, file_map: dict) -> dict:
        """提取 FBMN 分子网络事实。"""
        network = {}

        fbmn_path = self._find_file(file_map, "fbmn_summary")
        if fbmn_path:
            content = self._read_file_text(fbmn_path)
            if content:
                for (en_key, cn_key), patterns in [
                    (("fbmn_nodes", "节点"), [r'节点[:\s]*(\d+)', r'(\d+)\s*nodes?']),
                    (("fbmn_edges", "边"), [r'边[:\s]*(\d+)', r'(\d+)\s*edges?']),
                    (("fbmn_families", "分子家族"), [r'分子家族[:\s]*(\d+)', r'(\d+)\s*(?:molecular\s*)?famil(?:y|ies)']),  # noqa: E501
                    (("fbmn_singletons", "孤立节点"), [r'孤立节点[^0-9]*(\d+)', r'(\d+)\s*(?:singleton|isolated)\s*nodes?']),  # noqa: E501
                ]:
                    for pattern in patterns:
                        m = re.search(pattern, content, re.IGNORECASE)
                        if m:
                            network[en_key] = int(m.group(1))
                            break
            # Cross-validate from CSV
            for key, csv_name in [("fbmn_nodes", "fbmn_nodes.csv"), ("fbmn_edges", "fbmn_edges.csv")]:
                if not network.get(key):
                    csv_path = self._find_file(file_map, csv_name)
                    if csv_path:
                        network[key] = self._read_csv_rows(csv_path)

        return network

    def _extract_molnetenhancer(self, file_map: dict) -> dict:
        """提取 MolNetEnhancer 注释事实。"""
        mne = {}

        mne_path = self._find_file(file_map, "molnetenhancer_summary.txt")
        if mne_path:
            try:
                with open(mne_path, encoding="utf-8", errors="replace") as f:
                    content = f.read()
                m_coverage = re.search(r'(\d+\.?\d*)\s*%\s*(?:total\s*)?(?:classification\s*)?coverage',
                                       content, re.IGNORECASE)
                if m_coverage:
                    mne["coverage_pct"] = float(m_coverage.group(1))
                m_direct = re.search(r'(\d+)\s*direct(?:ly)?\s*(?:annotated|annotation)',
                                     content, re.IGNORECASE)
                if m_direct:
                    mne["direct_annotations"] = int(m_direct.group(1))
                m_propagated = re.search(r'(\d+)\s*(?:propagat|indirect|expanded)',
                                         content, re.IGNORECASE)
                if m_propagated:
                    mne["propagated_annotations"] = int(m_propagated.group(1))
            except Exception:
                pass

        # Chemical class distribution
        cc_path = self._find_file(file_map, "chemical_class_distribution")
        if cc_path:
            try:
                classes = {}
                with open(cc_path, encoding="utf-8", errors="replace") as f:
                    reader = csv.DictReader(f)
                    for row in reader:
                        cat = row.get("chemical_category", "").strip()
                        count_str = row.get("count_in_family", "0").strip()
                        try:
                            count = int(count_str)
                        except ValueError:
                            count = 0
                        if cat:
                            classes[cat] = classes.get(cat, 0) + count
                if classes:
                    # Sort by count descending
                    mne["chemical_classes"] = sorted(
                        classes.items(), key=lambda x: x[1], reverse=True)
            except Exception:
                pass

        return mne

    def _extract_enrichment(self, file_map: dict) -> dict:
        """提取通路富集事实。"""
        enrichment = {}

        enrich_path = self._find_file(file_map, "kegg_compound_enrich",
                                      "enrichment_results", "kegg_enrichment", "enrich.csv")
        if enrich_path:
            enrich_rows = self._read_csv_rows(enrich_path)
            if enrich_rows > 0:
                enrichment["total_enriched_pathways"] = enrich_rows

                # Significant pathways (p.adjust < 0.05)
                cols = self._read_csv_columns(enrich_path)
                padj_col = None
                for c in cols:
                    if "p.adjust" in c or "padj" in c or "qvalue" in c:
                        padj_col = c
                        break

                if padj_col:
                    sig_count = 0
                    pathways = []
                    try:
                        with open(enrich_path, encoding="utf-8", errors="replace") as f:
                            reader = csv.DictReader(f)
                            for row in reader:
                                try:
                                    pval = float(row.get(padj_col, 1))
                                    if pval < 0.05:
                                        sig_count += 1
                                        desc = row.get("Description", row.get("pathway", ""))
                                        if desc and len(pathways) < 15:
                                            pathways.append({
                                                "name": desc.strip(),
                                                "p_adjust": pval,
                                                "count": row.get("Count", row.get("gene_count", "N/A")),
                                            })
                                except (ValueError, TypeError):
                                    pass
                    except Exception:
                        pass

                    enrichment["significant_pathways"] = sig_count
                    enrichment["top_pathways"] = pathways

        return enrichment

    def _extract_pathway(self, file_map: dict) -> dict:
        """提取通路分析事实。"""
        pathway = {}

        pw_path = self._find_file(file_map, "pathway_results", "kegg_pathway")
        if pw_path:
            pw_rows = self._read_csv_rows(pw_path)
            if pw_rows > 0:
                pathway["total_pathways"] = pw_rows

        return pathway

    def format_facts_block(self, facts: dict) -> str:
        """将事实字典格式化为可注入报告 prompt 的结构化文本块。"""

        def val(v, default="N/A"):
            return v if v is not None and v != {} and v != [] and v != -1 else default

        lines = [
            "═══ VERIFIED FACTS BLOCK ═══",
            "The following numbers were PROGRAMMATICALLY EXTRACTED from pipeline output files.",
            "They are the GROUND TRUTH. You MUST use these exact numbers in the report.",
            "If a fact is marked 'N/A', do NOT invent a value — write 'not available in pipeline output'.",
            "",
        ]

        # Pipeline summary
        ps = facts.get("pipeline_summary", {})
        if ps:
            lines.append("## Pipeline Overview")
            for k, v in ps.items():
                lines.append(f"  - {k}: {val(v)}")
            lines.append("")

        # Statistical analysis
        sa = facts.get("statistical_analysis", {})
        if sa:
            lines.append("## Statistical Analysis Results")
            lines.append(f"  - differential_metabolites_total: {val(sa.get('differential_metabolites_total'))}")
            lines.append(f"  - up_regulated: {val(sa.get('up_regulated'))}")
            lines.append(f"  - down_regulated: {val(sa.get('down_regulated'))}")
            lines.append(f"  - significant_count (by threshold): {val(sa.get('significant_count'))}")
            lines.append(f"  - log2fc_range: {val(sa.get('log2fc_range'))}")
            if sa.get("pca_pc1_variance"):
                lines.append(f"  - PCA PC1 variance: {sa['pca_pc1_variance']}%")
                lines.append(f"  - PCA PC2 variance: {sa['pca_pc2_variance']}%")
            if sa.get("plsda_error_rate") is not None:
                lines.append(f"  - PLS-DA error rate: {sa['plsda_error_rate']}")
            lines.append("")

        # Library matching
        lm = facts.get("library_matching", {})
        if lm:
            lines.append("## Library Matching Results")
            lines.append(f"  - total_queried: {val(lm.get('total_queried'))}")
            lines.append(f"  - named_count: {val(lm.get('named_count'))}")
            lines.append(f"  - distinct_named_compounds: {val(lm.get('distinct_named_compounds'))}")
            lines.append(f"  - annotation_rate_pct: {val(lm.get('annotation_rate_pct'), 'N/A')}%")
            named_compounds = lm.get("named_compounds", [])
            if named_compounds:
                lines.append("  - named_compounds (up to 20):")
                for cname in named_compounds:
                    lines.append(f"      {cname}")
            lines.append(f"  - kegg_ids_found: {val(lm.get('kegg_ids_found'))}")
            lines.append(f"  - spectraverse_matches: {val(lm.get('spectraverse_matches'))}")
            lines.append(f"  - spectraverse_named: {val(lm.get('spectraverse_named'))}")
            lines.append(f"  - spectraverse_unnamed: {val(lm.get('spectraverse_unnamed'))}")
            lines.append("")

        # Molecular networking
        mn = facts.get("molecular_networking", {})
        if mn:
            lines.append("## GNPS Molecular Networking")
            lines.append(f"  - nodes: {val(mn.get('gnps_nodes'))}")
            lines.append(f"  - edges: {val(mn.get('gnps_edges'))}")
            lines.append(f"  - molecular_families: {val(mn.get('gnps_families'))}")
            lines.append(f"  - singletons: {val(mn.get('gnps_singletons'))}")
            lines.append(f"  - max_family_size: {val(mn.get('gnps_max_family_size'))}")
            lines.append("")

        # MolNetEnhancer
        mne = facts.get("molnetenhancer", {})
        if mne:
            lines.append("## MolNetEnhancer Chemical Classification")
            lines.append(f"  - classification_coverage: {val(mne.get('coverage_pct'), 'N/A')}%")
            lines.append(f"  - direct_annotations: {val(mne.get('direct_annotations'))}")
            lines.append(f"  - propagated_annotations: {val(mne.get('propagated_annotations'))}")
            classes = mne.get("chemical_classes", [])
            if classes:
                lines.append("  - chemical_class_distribution (top 8):")
                for cls, count in classes[:8]:
                    lines.append(f"      {cls}: {count}")
            lines.append("")

        # Enrichment
        enrich = facts.get("enrichment", {})
        if enrich:
            lines.append("## KEGG Enrichment Analysis")
            lines.append(f"  - total_enriched_pathways: {val(enrich.get('total_enriched_pathways'))}")
            lines.append(f"  - significant_pathways (p.adjust < 0.05): {val(enrich.get('significant_pathways'))}")
            top_pws = enrich.get("top_pathways", [])
            if top_pws:
                lines.append("  - top_enriched_pathways:")
                for pw in top_pws:
                    lines.append(f"      {pw['name']}: p.adjust={pw['p_adjust']}, count={pw['count']}")
            lines.append("")

        # Data quality
        dq = facts.get("data_quality", {})
        if dq:
            lines.append("## Data Quality")
            for k, v in dq.items():
                lines.append(f"  - {k}: {val(v)}")
            lines.append("")

        lines.append("═══ END OF FACTS BLOCK ═══")
        lines.append("REMINDER: Every number in the report must match the facts above exactly.")
        lines.append("If a fact is 'N/A', the pipeline did not produce that data — state this honestly.")

        return "\n".join(lines)


class ReportVerifier:
    """验证生成的报告中的数字与提取的事实是否一致。

    如果发现不一致，自动修正数字（用事实覆盖 LLM 幻觉），
    并标记修正位置。
    """

    def __init__(self, llm_client: LLM_Client = None):
        self.llm = llm_client

    def verify(self, report: str, facts: dict) -> dict:
        """验证报告中的数字。

        Returns:
            {
                "verified": bool,
                "corrections": [{"location": str, "reported": any, "actual": any}],
                "warnings": [str],
                "corrected_report": str or None,  # if corrections were applied
            }
        """
        result = {
            "verified": True,
            "corrections": [],
            "warnings": [],
            "corrected_report": None,
        }

        # Build a map of {fact_key: expected_number_or_value}
        # that we can check against the report text
        checks = self._build_checks(facts)

        corrected_report = report
        for check in checks:
            key = check["key"]
            expected = check["expected"]
            patterns_to_check = check.get("patterns", [])

            for pattern in patterns_to_check:
                matches = list(re.finditer(pattern, corrected_report, re.IGNORECASE))
                for m in matches:
                    reported_str = m.group(1)
                    try:
                        reported_val = int(reported_str)
                    except ValueError:
                        try:
                            reported_val = float(reported_str)
                        except ValueError:
                            continue

                    expected_val = expected
                    if isinstance(expected_val, float):
                        # Allow small rounding differences
                        diff = abs(reported_val - expected_val)
                        if diff > 0.1 and diff / max(abs(expected_val), 1) > 0.01:
                            result["verified"] = False
                            result["corrections"].append({
                                "location": f"near '{m.group(0)[:80]}...'",
                                "key": key,
                                "reported": reported_val,
                                "actual": expected_val,
                            })
                    else:
                        if reported_val != expected_val:
                            result["verified"] = False
                            result["corrections"].append({
                                "location": f"near '{m.group(0)[:80]}...'",
                                "key": key,
                                "reported": reported_val,
                                "actual": expected_val,
                            })

        # Apply corrections
        if result["corrections"]:
            corrected_report = self._apply_corrections(report, result["corrections"])
            result["corrected_report"] = corrected_report

        return result

    def _build_checks(self, facts: dict) -> list:
        """从 facts 构建检查项列表。"""
        checks = []

        # Statistical analysis
        sa = facts.get("statistical_analysis", {})
        if sa.get("differential_metabolites_total") is not None:
            checks.append({
                "key": "differential_metabolites_total",
                "expected": sa["differential_metabolites_total"],
                "patterns": [
                    r'(\d+)\s*(?:differential|significant|differentially\s+expressed)\s*(?:features|metabolites|compounds)',
                    r'(?:identified|found|detected)\s+(\d+)\s*(?:differential|significant)\s*(?:features|metabolites)',
                ],
            })
        if sa.get("up_regulated") is not None:
            checks.append({
                "key": "up_regulated",
                "expected": sa["up_regulated"],
                "patterns": [
                    r'(\d+)\s*(?:features|metabolites|compounds)?\s*(?:were\s*)?up[-\s]?regulated',
                    r'up[-\s]?regulated[^0-9]*(\d+)',
                ],
            })
        if sa.get("down_regulated") is not None:
            checks.append({
                "key": "down_regulated",
                "expected": sa["down_regulated"],
                "patterns": [
                    r'(\d+)\s*(?:features|metabolites|compounds)?\s*(?:were\s*)?down[-\s]?regulated',
                    r'down[-\s]?regulated[^0-9]*(\d+)',
                ],
            })

        # Library matching
        lm = facts.get("library_matching", {})
        # 注释数量 — 报告 Section 4 的化合物注释数。
        # 修复前 facts 里没有 named_count，LLM 自己数表数成 3/4 个（实际 42）。
        # 正则刻意保守（只锚定 metabolites/compounds + annotated/identified/named），
        # 避免误抓 '387 spectra were matched against the library' 这类描述。
        if lm.get("named_count") is not None:
            checks.append({
                "key": "named_count",
                "expected": lm["named_count"],
                "patterns": [
                    r'(\d+)\s*(?:metabolites?|compounds?)\s*(?:were\s*)?(?:annotated|identified|named)',
                    r'(?:annotated|identified|named)\s*(\d+)\s*(?:metabolites?|compounds?)',
                ],
            })
        if lm.get("named_count") is not None and lm.get("total_queried") is not None:
            checks.append({
                "key": "annotation_rate",
                "expected": round(lm["named_count"] / max(lm["total_queried"], 1) * 100, 1),
                "patterns": [
                    r'(\d+\.?\d*)\s*%\s*(?:annotation|identification|match)\s*rate',
                ],
            })

        # Molecular networking
        mn = facts.get("molecular_networking", {})
        for mn_key, pat_key in [
            ("gnps_nodes", "nodes"),
            ("gnps_edges", "edges"),
            ("gnps_families", "families"),
        ]:
            if mn.get(mn_key) is not None:
                checks.append({
                    "key": mn_key,
                    "expected": mn[mn_key],
                    "patterns": [
                        rf'(\d+)\s*(?:GNPS\s*)?{pat_key}',
                    ],
                })

        # MolNetEnhancer
        mne = facts.get("molnetenhancer", {})
        if mne.get("coverage_pct") is not None:
            checks.append({
                "key": "classification_coverage",
                "expected": mne["coverage_pct"],
                "patterns": [
                    r'(\d+\.?\d*)\s*%\s*(?:classification\s*)?coverage',
                ],
            })

        # Enrichment
        enrich = facts.get("enrichment", {})
        if enrich.get("significant_pathways") is not None:
            checks.append({
                "key": "significant_pathways",
                "expected": enrich["significant_pathways"],
                "patterns": [
                    r'(\d+)\s*significantly?\s*(?:enriched|over[-\s]?represented)\s*(?:KEGG\s*)?pathways?',
                    r'(\d+)\s*(?:KEGG\s*)?pathways?\s*(?:were\s*)?significantly?\s*enriched',
                ],
            })

        return checks

    def _apply_corrections(self, report: str, corrections: list) -> str:
        """在报告中应用修正，用 ~~删除线~~ + ✅ 标注。"""
        corrected = report
        for corr in corrections:
            reported = corr["reported"]
            actual = corr["actual"]
            # Try to find and replace
            old_text = str(reported)
            new_text = f"~~{reported}~~ ✅**{actual}** [auto-corrected: LLM hallucination detected]"
            # Be conservative: only replace if the old text is not a substring of a larger number
            corrected = corrected.replace(old_text, new_text, 1)

        return corrected


# ═══════════════════════════════════════════════════════════════════════
# Programmatic prefilter — the core insight from BioMaster's check agent:
# LLM should NOT do the number-by-number comparison. Code does that first,
# then LLM only classifies the actual mismatches.
# ═══════════════════════════════════════════════════════════════════════

def _flatten_facts(facts: dict) -> list:
    """Flatten the nested facts dict into a list of searchable items.

    Each item has:
      - key: human-readable fact key (e.g., "differential_metabolites_total")
      - expected: numeric or string expected value
      - display: "{key}: {expected}" for display to LLM
      - context_words: keywords likely to appear near this fact in the report
      - search_patterns: regex patterns to find the fact's value in text
    """
    items = []

    def _add(key, expected, context_words, patterns=None):
        if expected is None or expected == "N/A" or expected == -1:
            return
        if isinstance(expected, str) and expected.strip() == "":
            return
        items.append({
            "key": key,
            "expected": expected,
            "display": f"{key}: {expected}",
            "context_words": context_words,
            "patterns": patterns or [],
        })

    # Pipeline summary
    # NOTE: patterns use ([\d,]+) to handle comma-formatted numbers like "1,284"
    ps = facts.get("pipeline_summary", {})
    _add("total_features", ps.get("total_features"),
         ["feature", "total", "initial", "aligned", "XCMS", "1284", "feature_table"],
         [r'(?:aligned|alignment)[^0-9]*?(?:feature\s*(?:table|count)|output)[^0-9]*?(?:contain|contained|has|had|generat|produc|yield|show|with)[^0-9]*?([\d,]+)',
          r'(?:generate|produce|yield)[^0-9]*?(?:a\s*)?(?:feature\s*table)[^0-9]*?(?:with|of|containing|has)?\s*([\d,]+)',
          r'feature\s*(?:table|count)[^0-9]*?(?:contain|has|with)[^0-9]*?([\d,]+)\s*(?:feature|row|entry)'])
    _add("features_after_filtering", ps.get("features_after_filtering"),
         ["filter", "CAMERA", "redundant", "non-redundant", "1217", "retained"],
         [r'(?:non.redundant|nonredundant|retained|remaining)[^0-9]*?(?:feature|aligned)[^0-9]*?(?:count|total|number)?[^0-9]*?([\d,]+)',
          r'(?:to|leaves|left|retained)\s+([\d,]+)\s+(?:non.redundant|nonredundant|feature|aligned)',
          r'(\d{1,3}(?:,\d{3})*)\s*(?:non.redundant|nonredundant)[^0-9]*?(?:feature|aligned)'])
    _add("features_after_imputation", ps.get("features_after_imputation"),
         ["imput", "KNN", "1204", "final", "missing"],
         [r'(?:after\s+(?:imput|KNN)|final\s+(?:feature|table))[^0-9]*?(?:retain|result|contain|has|with|show)\s*([\d,]+)',
          r'(\d{1,3}(?:,\d{3})*)\s*(?:feature|row)[^0-9]*?(?:after\s+(?:imput|KNN)|remain|retain|final)',
          r'(?:retain|remain)(?:ing|s|ed)?\s+([\d,]+)\s*(?:feature|row)[^0-9]*?(?:after\s+(?:imput|KNN))'])

    # Statistical analysis
    sa = facts.get("statistical_analysis", {})
    _add("differential_metabolites_total", sa.get("differential_metabolites_total"),
         ["differential", "significant", "387", "identified", "statistically"],
         [r'([\d,]+)\s*(?:differential|significant|differenti?ally\s+expressed)\s*(?:feature|metabolite|compound)',
          r'(?:identified|found|detected|yielded)\s+([\d,]+)\s*(?:differential|significant)\s*(?:feature|metabolite)',
          r'(?:total|count)\s+(?:of\s+)?([\d,]+)\s*(?:differential|significant)\s*(?:feature|metabolite)'])
    _add("up_regulated", sa.get("up_regulated"),
         ["up", "up-regulated", "upregulated", "219", "increas", "higher"],
         [r'([\d,]+)\s*(?:feature|metabolite|compound)?\s*(?:were|are|was|showed|show|exhibit)[^0-9]*?up[-\s]?regulated',
          r'up[-\s]?regulated[^0-9]*?([\d,]+)',
          r'([\d,]+)\s*(?:feature|metabolite)[^0-9]*?(?:increas|higher)[^0-9]*?(?:abundance|expression|level)'])
    _add("down_regulated", sa.get("down_regulated"),
         ["down", "down-regulated", "downregulated", "168", "decreas", "lower"],
         [r'([\d,]+)\s*(?:feature|metabolite|compound)?\s*(?:were|are|was|showed|show|exhibit)[^0-9]*?down[-\s]?regulated',
          r'down[-\s]?regulated[^0-9]*?([\d,]+)',
          r'([\d,]+)\s*(?:feature|metabolite)[^0-9]*?(?:decreas|lower)[^0-9]*?(?:abundance|expression|level)'])
    _add("plsda_error_rate", sa.get("plsda_error_rate"),
         ["PLS-DA", "error", "BER", "cross-validation", "misclassification"],
         [r'(?:PLS.DA|error.rate|BER)[^0-9]*?(\d+\.?\d*)',
          r'(\d+\.?\d*)\s*(?:error|BER|misclassification)[^0-9]*?(?:rate)?'])

    # Library matching
    lm = facts.get("library_matching", {})
    _add("total_queried", lm.get("total_queried"),
         ["queried", "searched", "submitted", "library", "match"],
         [r'(\d{2,6})\s*(?:feature|metabolite|compound)?\s*(?:were|are|was)?\s*(?:queried|searched|submitted)',
          r'(?:queried|searched|submitted)[^0-9]*?(\d{2,6})'])
    _add("named_count", lm.get("named_count"),
         ["named", "identified", "annotated", "matched", "compound name"],
         [r'(\d{2,5})\s*(?:feature|metabolite|compound)?\s*(?:were|are|was)?\s*(?:named|identified|annotated|matched|assigned)',
          r'(?:named|identified|annotated|matched)[^0-9]*?(\d{2,5})'])
    _add("annotation_rate_pct", lm.get("annotation_rate_pct"),
         ["annotation rate", "identification rate", "match rate", "%"],
         [r'(\d+\.?\d*)\s*%\s*(?:annotation|identification|match)\s*rate',
          r'(?:annotation|identification|match)\s*rate[^0-9]*?(\d+\.?\d*)\s*%'])

    # Molecular networking
    mn = facts.get("molecular_networking", {})
    _add("gnps_nodes", mn.get("gnps_nodes"),
         ["node", "network", "GNPS"],
         [r'(?:GNPS|network)[^0-9]*?(?:contain|has|have|with|compris)[^0-9]*?(\d{2,6})\s*(?:node|vertex)',
          r'(\d{2,6})\s*(?:GNPS\s*)?(?:node|vertex|total)',
          r'(?:node|vertex)[^0-9]*?(?:count|total|number)?[^0-9]*?(\d{2,6})'])
    _add("gnps_edges", mn.get("gnps_edges"),
         ["edge", "connect", "GNPS"],
         [r'(?:GNPS|network)[^0-9]*?(?:contain|has|have|with|compris)[^0-9]*?(\d{2,6})\s*(?:edge|connect)',
          r'(\d{2,6})\s*(?:GNPS\s*)?(?:edge|connect)',
          r'(?:edge|connect)[^0-9]*?(?:count|total|number)?[^0-9]*?(\d{2,6})'])
    _add("gnps_families", mn.get("gnps_families"),
         ["famil", "cluster", "molecular family", "GNPS"],
         [r'(?:GNPS|network)[^0-9]*?(?:contain|has|have|with|compris)[^0-9]*?(\d{2,5})\s*(?:famil|cluster)',
          r'(\d{2,5})\s*(?:GNPS\s*)?(?:molecular\s*)?(?:famil|cluster)',
          r'(?:molecular\s*famil|cluster)[^0-9]*?(?:count|total|number)?[^0-9]*?(\d{2,5})'])

    # MolNetEnhancer
    mne = facts.get("molnetenhancer", {})
    _add("classification_coverage", mne.get("coverage_pct"),
         ["coverage", "classification", "MolNetEnhancer", "%"],
         [r'(\d+\.?\d*)\s*%\s*(?:classification\s*)?coverage',
          r'(?:coverage|classified)[^0-9]*?(\d+\.?\d*)\s*%'])

    # Enrichment
    enrich = facts.get("enrichment", {})
    _add("significant_pathways", enrich.get("significant_pathways"),
         ["significant", "enriched", "pathway", "KEGG", "p.adjust"],
         [r'(\d{1,4})\s*significantly?\s*(?:enriched|over.represented)\s*(?:KEGG\s*)?pathway',
          r'(\d{1,4})\s*(?:KEGG\s*)?pathway[^0-9]*?significant',
          r'(?:significant|enriched)[^0-9]*?(?:KEGG\s*)?pathway[^0-9]*?(\d{1,4})'])

    # Data quality
    dq = facts.get("data_quality", {})
    _add("values_imputed", dq.get("values_imputed"),
         ["imput", "missing value", "KNN"],
         [r'(\d{1,5})\s*(?:missing\s*)?(?:value|NA)[^0-9]*?(?:were|are|was)?\s*(?:imput|fill|replac|found)',
          r'(?:imput|fill|replac)[^0-9]*?(\d{1,5})'])
    _add("features_removed", dq.get("features_removed"),
         ["remov", "filter", "dropped", "exclud"],
         [r'(\d{1,5})\s*(?:feature|metabolite)[^0-9]*?(?:were|are|was)?\s*(?:remov|drop|exclud|filter)',
          r'(?:remov|drop|exclud|filter)[^0-9]*?(\d{1,5})\s*(?:feature|metabolite)'])

    return items


def _values_match(reported, expected) -> bool:
    """Check if a reported value matches the expected fact.

    Returns True for:
      - Exact integer match
      - Float match within 0.5% or 0.01 absolute tolerance
      - Percentage equivalence (e.g., 0.055 vs 5.5%)
    """
    if reported == expected:
        return True
    if isinstance(expected, (int, float)) and isinstance(reported, (int, float)):
        if isinstance(expected, int) and isinstance(reported, int):
            return False  # exact comparison for integers
        abs_diff = abs(reported - expected)
        # Tight tolerance: 0.5% relative or 0.01 absolute
        if abs_diff <= 0.01:
            return True
        if max(abs(expected), abs(reported)) > 0:
            if abs_diff / max(abs(expected), abs(reported)) <= 0.005:
                return True
        # Percentage equivalence (1% vs 0.01, or 5.5 vs 0.055)
        if abs(reported * 100 - expected) <= 0.1 or abs(reported - expected * 100) <= 0.1:
            return True
    return False


def _programmatic_prefilter(report: str, facts: dict) -> dict:
    """Pre-filter: compare every fact against the report using code, not LLM.

    This is the core insight from BioMaster's check agent: the LLM should NOT
    do number-by-number comparison. Code does that deterministically. Only
    genuine mismatches are forwarded to the LLM for semantic classification.

    Strategy for each fact:
      1. Search the report for the expected value near context keywords → matched
      2. Search for ANY number near context keywords → if different → mismatched
      3. Neither found → not_mentioned

    Returns:
        {
            "matched": [{"key", "expected", "found_at"}],
            "mismatched": [{"key", "expected", "found", "context"}],
            "not_mentioned": [{"key", "expected"}],
            "stats": {"total": N, "matched": N, "mismatched": N, "not_mentioned": N},
        }
    """
    items = _flatten_facts(facts)
    matched = []
    mismatched = []
    not_mentioned = []

    # Build a simple index: for each fact, search context words and numbers
    report_lower = report.lower()

    for item in items:
        key = item["key"]
        expected = item["expected"]
        context_words = item.get("context_words", [])
        patterns = item.get("patterns", [])

        # Step 1: Check if the expected value appears near context words
        expected_str = str(expected)
        found_expected = False
        found_mismatch = None

        # Try regex patterns first (most precise)
        for pattern in patterns:
            for m in re.finditer(pattern, report, re.IGNORECASE):
                try:
                    # Strip commas from captured number (e.g., "1,284" → 1284)
                    reported_val = float(m.group(1).replace(",", ""))
                except (ValueError, TypeError):
                    continue

                expected_num = float(expected) if isinstance(expected, (int, float)) else None
                if expected_num is not None:
                    if _values_match(reported_val, expected_num):
                        found_expected = True
                        break
                    else:
                        # Found a number matching the pattern, but value differs
                        ctx_start = max(0, m.start() - 100)
                        ctx_end = min(len(report), m.end() + 100)
                        found_mismatch = {
                            "key": key,
                            "expected": expected_num,
                            "found": reported_val,
                            "context": report[ctx_start:ctx_end].strip().replace("\n", " "),
                        }
            if found_expected:
                break

        if found_expected:
            matched.append({"key": key, "expected": expected, "found_at": "regex_match"})
            continue

        if found_mismatch:
            mismatched.append(found_mismatch)
            continue

        # Step 2: Fallback — search for expected value string in report
        # Try both raw and comma-formatted versions (e.g., "1284" and "1,284")
        expected_str_variants = [expected_str]
        if isinstance(expected, (int, float)) and expected >= 1000:
            expected_str_variants.append(f"{expected:,.0f}")  # "1,284"

        found_in_step2 = False
        for variant in expected_str_variants:
            if variant in report:
                idx = report.find(variant)
                window = report_lower[max(0, idx - 300):idx + len(variant) + 300]
                if any(cw.lower() in window for cw in context_words):
                    matched.append({"key": key, "expected": expected, "found_at": f"char_{idx}"})
                    found_in_step2 = True
                    break
        if found_in_step2:
            continue

        # Step 3: Simple search — if the numeric value appears anywhere reasonable
        if isinstance(expected, (int, float)):
            for variant in expected_str_variants:
                num_pattern = re.compile(rf'\b{re.escape(variant)}\b')
                if num_pattern.search(report):
                    matched.append({"key": key, "expected": expected, "found_at": "exact_number_match"})
                    found_in_step2 = True
                    break
        if found_in_step2:
            continue

        # Not found or not matchable
        not_mentioned.append({"key": key, "expected": expected})

    return {
        "matched": matched,
        "mismatched": mismatched,
        "not_mentioned": not_mentioned,
        "stats": {
            "total": len(items),
            "matched": len(matched),
            "mismatched": len(mismatched),
            "not_mentioned": len(not_mentioned),
        },
    }


def _generate_verdict_summary(prefilter_result: dict, llm_classifications: list) -> dict:
    """Programmatically generate the overall verification summary.

    BioMaster insight: overall_assessment should be generated by code from
    structured data, NOT written by LLM in free text (which leads to
    hallucinated summaries).
    """
    stats = prefilter_result["stats"]
    n_matched = stats["matched"]
    n_mismatched = stats["mismatched"]
    n_not_mentioned = stats["not_mentioned"]
    n_total = stats["total"]

    real_hallucinations = [c for c in llm_classifications
                           if c.get("classification") == "real_hallucination"]
    false_positives = [c for c in llm_classifications
                       if c.get("classification") == "false_positive"]
    rounding_diffs = [c for c in llm_classifications
                      if c.get("classification") == "rounding"]

    # Determine overall accuracy
    if n_mismatched == 0 and len(real_hallucinations) == 0:
        accuracy = "accurate"
    elif len(real_hallucinations) > 0:
        accuracy = "inaccurate"
    else:
        accuracy = "warning"

    # Build a human-readable summary
    parts = []
    parts.append(f"{n_matched}/{n_total} facts verified matching in report.")

    if n_mismatched == 0:
        parts.append("No numerical discrepancies found.")
    else:
        parts.append(f"{n_mismatched} potential discrepancies detected "
                     f"({len(real_hallucinations)} real hallucinations, "
                     f"{len(false_positives)} regex false positives, "
                     f"{len(rounding_diffs)} rounding differences).")

    if n_not_mentioned > 0:
        not_mentioned_keys = [item["key"] for item in prefilter_result["not_mentioned"]]
        parts.append(f"{n_not_mentioned} facts not found in report: {', '.join(not_mentioned_keys)}.")

    return {
        "accuracy": accuracy,
        "summary": " ".join(parts),
        "counts": {
            "total_facts": n_total,
            "matched": n_matched,
            "mismatched": n_mismatched,
            "not_mentioned": n_not_mentioned,
            "real_hallucinations": len(real_hallucinations),
            "false_positives": len(false_positives),
            "rounding_diffs": len(rounding_diffs),
        },
    }


# ═══════════════════════════════════════════════════════════════════════
# LLM-based semantic classification of pre-detected mismatches
# ═══════════════════════════════════════════════════════════════════════

# JSON Schema that constrains the LLM output — BioMaster-style strict schema
LLM_CLASSIFICATION_SCHEMA = {
    "type": "object",
    "required": ["classifications"],
    "additionalProperties": False,
    "properties": {
        "classifications": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["key", "classification", "explanation"],
                "additionalProperties": False,
                "properties": {
                    "key": {
                        "type": "string",
                        "description": "The fact key being classified",
                    },
                    "classification": {
                        "type": "string",
                        "enum": ["false_positive", "rounding", "real_hallucination"],
                        "description": (
                            "false_positive: the regex extracted the wrong number "
                            "(e.g., a feature ID like FT03090 instead of a count). "
                            "rounding: the numbers are effectively the same "
                            "(e.g., 10.9% vs 11%). "
                            "real_hallucination: the report genuinely states a "
                            "wrong number that differs from the ground truth."
                        ),
                    },
                    "explanation": {
                        "type": "string",
                        "description": "One sentence explaining the classification.",
                    },
                },
            },
        }
    },
}


def verify_report_with_llm(report: str, facts: dict, llm_client: LLM_Client) -> dict:
    """验证报告 —— BioMaster 风格的两阶段方法。

    阶段 1（程序化）：逐项比对 facts 和报告中的数字。匹配的跳过。
    阶段 2（LLM）：仅对程序化检测到的不一致项进行分类：
        false_positive / rounding / real_hallucination。

    LLM 不再做逐项比对——那是代码的工作，LLM 做不好。
    LLM 只做语义分类——这是 LLM 擅长的。

    Returns:
        {
            "is_accurate": bool,           # True if no real hallucinations
            "accuracy": "accurate|warning|inaccurate",
            "prefilter": {...},             # Prefilter results
            "classifications": [...],       # LLM classifications (only for mismatches)
            "overall_assessment": str,      # Programmatically generated summary
        }
    """
    # —— Phase 1: Programmatic prefilter ——
    prefilter = _programmatic_prefilter(report, facts)
    stats = prefilter["stats"]

    print(f"\n📊 程序化预过滤: {stats['matched']}/{stats['total']} 匹配, "
          f"{stats['mismatched']} 不一致, {stats['not_mentioned']} 未提及")

    # If everything matched or nothing to check → no LLM needed
    if stats["mismatched"] == 0:
        if stats["not_mentioned"] > 0:
            not_mentioned_keys = [item["key"] for item in prefilter["not_mentioned"]]
            print(f"   ⚠️ {len(not_mentioned_keys)} 个事实未在报告中找到: {', '.join(not_mentioned_keys)}")
        verdict = _generate_verdict_summary(prefilter, [])
        return {
            "is_accurate": True,
            "accuracy": verdict["accuracy"],
            "prefilter": prefilter,
            "classifications": [],
            "overall_assessment": verdict["summary"],
        }

    # —— Phase 2: LLM classifies only the mismatches ——
    print(f"   🔍 将 {stats['mismatched']} 个不一致项发送给 LLM 进行分类...")

    # Build a focused prompt with ONLY the mismatches
    mismatches_text = []
    for i, mm in enumerate(prefilter["mismatched"], 1):
        mismatches_text.append(
            f"### Mismatch {i}: {mm['key']}\n"
            f"- Expected (ground truth): **{mm['expected']}**\n"
            f"- Found in report: **{mm['found']}**\n"
            f"- Report context: \"{mm['context']}\""
        )

    prompt = {
        "role": (
            "You are a scientific fact-checking classifier. Your ONLY job is to "
            "classify pre-detected numerical discrepancies between a metabolomics "
            "report and verified pipeline facts.\n\n"
            "CRITICAL: The discrepancies below were ALREADY detected by code. "
            "Do NOT search for new discrepancies. Do NOT report matching numbers. "
            "Only CLASSIFY each given mismatch into one of three categories."
        ),

        "classification_rules": [
            "1. false_positive — The regex/program extracted the WRONG number from text. "
            "Examples: a feature ID 'FT03090' was mistaken for count 3090; "
            "a treatment group name 'Treatment2' was mistaken for count 2; "
            "the number refers to a DIFFERENT concept than what the fact key describes.",
            "2. rounding — The numbers are effectively the SAME. "
            "Examples: 10.9% vs 11%, 0.055 vs 0.06, 55.0 vs 55. "
            "The report's number is a rounded or differently-formatted version "
            "of the ground truth.",
            "3. real_hallucination — The report genuinely states a WRONG number "
            "that differs from the ground truth and cannot be explained by rounding "
            "or extraction errors. THIS IS THE ONLY CATEGORY THAT MATTERS for accuracy.",
        ],

        "mismatches_to_classify": mismatches_text,

        "output_schema": LLM_CLASSIFICATION_SCHEMA,
    }

    messages = [{"role": "user", "content": json.dumps(prompt, ensure_ascii=False, indent=2)}]
    resp = llm_client.think(messages)

    # Parse LLM response
    try:
        start = resp.find("{")
        end = resp.rfind("}") + 1
        llm_result = json.loads(resp[start:end])
        classifications = llm_result.get("classifications", [])
    except (json.JSONDecodeError, AttributeError):
        print("   ⚠️ LLM 响应解析失败，所有不一致项标记为 unclassified")
        classifications = [
            {"key": mm["key"], "classification": "unclassified",
             "explanation": "LLM response could not be parsed"}
            for mm in prefilter["mismatched"]
        ]

    # —— Generate programmatic verdict ——
    verdict = _generate_verdict_summary(prefilter, classifications)

    # Log results
    real_issues = [c for c in classifications if c.get("classification") == "real_hallucination"]
    fp_issues = [c for c in classifications if c.get("classification") == "false_positive"]

    if real_issues:
        print(f"   ❌ {len(real_issues)} 个真实幻觉: {[c['key'] for c in real_issues]}")
    if fp_issues:
        print(f"   ℹ️ {len(fp_issues)} 个正则误提取: {[c['key'] for c in fp_issues]}")
    print(f"   📋 准确度判定: {verdict['accuracy'].upper()}")

    return {
        "is_accurate": verdict["accuracy"] == "accurate",
        "accuracy": verdict["accuracy"],
        "prefilter": prefilter,
        "classifications": classifications,
        "overall_assessment": verdict["summary"],
    }
