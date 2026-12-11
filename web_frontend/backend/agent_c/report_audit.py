"""报告可信度：分组、统计口径和步骤状态只从 metadata、统计摘要和执行回执读取。"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def find_mixomics_summary(root: Path) -> Path | None:
    if not root.is_dir():
        return None
    is_current = _current_file_filter(root)
    matches = [
        p for p in root.rglob("statistical_analysis_mixomics_summary.txt")
        if "agent_c_output" not in p.parts and is_current(p)
    ]
    return matches[0] if len(matches) == 1 else None


def _current_file_filter(root: Path):
    from agent_c.compat.active_artifacts import current_artifact_filter

    return current_artifact_filter(root)


def parse_kv_summary(path: Path | None) -> dict[str, str]:
    if path is None or not path.is_file():
        return {}
    out: dict[str, str] = {}
    for line in _read_text(path).splitlines():
        if line.startswith(" ") or not line.strip():
            continue
        if ":" in line:
            key, value = line.split(":", 1)
        elif "=" in line:
            key, value = line.split("=", 1)
        else:
            continue
        key = key.strip()
        if key and key not in out:
            out[key] = value.strip()
    return out


def find_named(root: Path, name: str, prefer_part: str | None = None) -> Path | None:
    if not root.is_dir():
        return None
    is_current = _current_file_filter(root)
    matches = [
        p for p in root.rglob(name)
        if p.is_file() and "agent_c_output" not in p.parts and is_current(p)
    ]
    if prefer_part:
        preferred = [p for p in matches if prefer_part in p.parts]
        if preferred:
            matches = preferred
    return matches[0] if len(matches) == 1 else None


def _rel_to(root: Path, path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return path.name


def _method_fact(name: str, value: str, source: str, *, status: str, notes: str = "") -> dict[str, str]:
    return {
        "name": name,
        "value": value,
        "source": source,
        "status": status,
        "notes": notes,
    }


def _unrecorded(name: str) -> dict[str, str]:
    return _method_fact(name, "结果文件未记录", "", status="unverified")


def _recorded(name: str, value: Any, source: str, notes: str = "") -> dict[str, str]:
    return _method_fact(name, str(value), source, status="verified", notes=notes)


def metadata_groups(metadata_csv: str | Path | None) -> list[tuple[str, int]]:
    path = Path(metadata_csv) if metadata_csv else None
    if path is None or not path.is_file():
        return []
    try:
        import pandas as pd

        df = pd.read_csv(path)
    except Exception:
        return []
    cols = {str(c).casefold(): c for c in df.columns}
    gcol = cols.get("group") or cols.get("class") or cols.get("condition")
    if not gcol:
        return []
    counts = Counter(str(v).strip() for v in df[gcol] if str(v).strip() and str(v).strip().lower() != "nan")
    return sorted(counts.items(), key=lambda kv: kv[0])


def _split_groups(value: str) -> list[str]:
    return [g.strip() for g in re.split(r"[|/]", value or "") if g.strip()]


def design_audit(
    *,
    results_dir: str | Path,
    metadata_csv: str | Path | None,
) -> dict[str, Any]:
    root = Path(results_dir)
    summary_path = find_mixomics_summary(root)
    kv = parse_kv_summary(summary_path)
    groups = metadata_groups(metadata_csv)
    supervised = _split_groups(kv.get("groups", ""))
    original = _split_groups(kv.get("original_groups", ""))
    meta_names = [name for name, _n in groups]
    qc_names = [name for name in meta_names if name.upper() == "QC"]
    bio_meta = [name for name in meta_names if name.upper() != "QC"]
    mismatch = bool(supervised) and bool(bio_meta) and set(supervised) != set(bio_meta)
    return {
        "summary_path": str(summary_path.relative_to(root)) if summary_path and summary_path.is_file() else "",
        "kv": kv,
        "metadata_groups": groups,
        "supervised_groups": supervised,
        "original_groups": original,
        "qc_groups": qc_names,
        "mismatch": mismatch,
    }


def _int_field(kv: dict[str, str], key: str) -> str:
    return kv.get(key, "—")


def format_design_markdown(audit: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    lines = ["## 实验设计与比较关系", ""]
    groups = audit.get("metadata_groups") or []
    if groups:
        lines.append("metadata 中的分组（样本数）：")
        lines.append("")
        lines.append("| 分组 | 样本数 |")
        lines.append("|---|---:|")
        for name, n in groups:
            lines.append(f"| {name} | {n} |")
        lines.append("")
    else:
        lines.append("未读到 metadata 的 Group 列，不能确认样本分组。")
        lines.append("")
    supervised = audit.get("supervised_groups") or []
    if supervised:
        lines.append(
            "监督统计实际使用的分组是：" + "、".join(supervised) + "。"
        )
        scope = (audit.get("kv") or {}).get("supervised_scope")
        if scope:
            lines.append(f"摘要写明的范围：{scope}。")
    if audit.get("mismatch"):
        lines.append("")
        lines.append(
            "> 监督模型用的分组和 metadata 里的全部分组不一致。"
            "下文统计数字只描述实际进入模型的那些组，不能改写成另一套比较（例如把多组结果写成两组对照）。"
        )
    elif not supervised:
        lines.append("结果目录里没有 mixOmics 统计摘要，不能确认实际比较组。")
    lines.append("")
    return "\n".join(lines)


def format_count_markdown(audit: dict[str, Any], *, zh: bool = True) -> str:
    kv = audit.get("kv") or {}
    if not zh or not kv:
        return ""
    rule = kv.get("selection_rule") or "摘要未写筛选规则"
    sig_rule = []
    if kv.get("use_fdr"):
        sig_rule.append(f"use_fdr={kv['use_fdr']}")
    if kv.get("padj_threshold"):
        sig_rule.append(f"padj<{kv['padj_threshold']}")
    elif kv.get("pvalue_threshold"):
        sig_rule.append(f"p<{kv['pvalue_threshold']}")
    lines = [
        "## 特征数量口径",
        "",
        "下面的数字都来自统计摘要，每一行是不同的筛选，不能互相代替。",
        "",
        "| 阶段 | 数量 | 摘要中的规则 |",
        "|---|---:|---|",
        f"| 进入统计的特征 | {_int_field(kv, 'n_features')} | n_features |",
        f"| 仅 VIP 筛选 | {_int_field(kv, 'vip_only features')} | {kv.get('vip_only_rule') or '—'} |",
        f"| 显著性筛选 | {_int_field(kv, 'significant features')} | {', '.join(sig_rule) or '摘要未写'} |",
        f"| 入选差异特征 | {_int_field(kv, 'selected features')} | {rule} |",
        "",
    ]
    src = audit.get("summary_path")
    if src:
        lines.append(f"来源：`{src}`。")
        lines.append("")
    if audit.get("mismatch"):
        lines.append("这些数量属于上一节写明的监督分组，不是 metadata 里另一套分组的结果。")
        lines.append("")
    return "\n".join(lines)


def load_stage_receipt(root: Path) -> list[dict[str, str]]:
    path = root / "agent_b_receipt.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    summary_exists = find_mixomics_summary(root) is not None
    out = []
    for stage in data.get("stages") or []:
        if not isinstance(stage, dict) or not stage.get("stage"):
            continue
        note_parts: list[str] = []
        skip = str(stage.get("skip_reason") or "").strip()
        if skip:
            note_parts.append(skip)
        issues = stage.get("issues") or []
        if isinstance(issues, list) and issues:
            note_parts.append("；".join(str(item) for item in issues))
        stage_name = str(stage.get("stage") or "")
        status = str(stage.get("status") or "unknown")
        if "mixomics" in stage_name.lower() and status == "failed" and summary_exists:
            note_parts.append("回执为 failed，但统计摘要文件存在。")
        note = "；".join(note_parts).replace("|", "/")
        if len(note) > 240:
            note = note[:237] + "..."
        out.append({"stage": stage_name, "status": status, "note": note})
    return out


def format_execution_markdown(
    *,
    results_dir: str | Path,
    incomplete_figures: list[dict[str, Any]] | None,
    zh: bool = True,
) -> str:
    if not zh:
        return ""
    stages = load_stage_receipt(Path(results_dir))
    lines = [
        "## 执行状态",
        "",
        "这里记录实际回执，不把方案里的计划步骤写成已经完成。",
        "",
    ]
    if stages:
        lines += ["| 步骤 | 状态 | 说明 |", "|---|---|---|"]
        for stage in stages:
            lines.append(f"| `{stage['stage']}` | {stage['status']} | {stage.get('note') or '—'} |")
        lines.append("")
    else:
        lines.append("未找到 `agent_b_receipt.json`，不能确认各步骤是否执行。")
        lines.append("")
    missing = list(incomplete_figures or [])
    if missing:
        lines.append("未生成、因此不进入正式图号的图：")
        lines.append("")
        for fig in missing:
            plot_type = str(fig.get("plot_type") or "").strip()
            plan_id = str(fig.get("plan_figure_id") or fig.get("figure_id") or "").strip()
            label = plan_id or plot_type or "未命名"
            if plot_type and plot_type not in label:
                label += f"（{plot_type}）"
            reason = str(fig.get("missing_reason") or "结果文件缺失").strip()
            lines.append(f"- {label}：{reason}")
        lines.append("")
    return "\n".join(lines)


def audit_report_facts(facts: dict[str, Any]) -> dict[str, Any]:
    """Check the fact store. Does not recompute statistics or edit result files."""
    issues: list[dict[str, str]] = []
    experiment = facts.get("experiment") or {}
    if experiment.get("grouping_conflict"):
        supervised = "、".join(experiment.get("supervised_groups") or []) or "（摘要未写）"
        meta = "、".join(item["name"] for item in experiment.get("metadata_groups") or []) or "（无 metadata）"
        issues.append({
            "severity": "critical",
            "code": "grouping_conflict",
            "message": (
                f"监督模型分组为 {supervised}，metadata 全部分组为 {meta}。"
                "该结果不能改写成另一套比较。"
            ),
        })
    if not experiment.get("supervised_groups") and not facts.get("statistics"):
        issues.append({
            "severity": "major",
            "code": "statistics_missing",
            "message": "未读到 mixOmics 统计摘要，特征数量无法核实。",
        })
    for item in facts.get("statistics") or []:
        if item.get("status") != "verified":
            issues.append({
                "severity": "major",
                "code": "unverified_count",
                "message": f"{item.get('name')} 的筛选标准{item.get('filter') or '摘要未写'}，不能当成已核实口径。",
            })
    for fig in facts.get("incomplete_figures") or []:
        label = fig.get("plot_type") or fig.get("plan_figure_id") or "未命名图"
        issues.append({
            "severity": "major",
            "code": "figure_not_completed",
            "message": f"{label} 未生成：{fig.get('reason') or '结果文件缺失'}。不得写成已完成，也不占用正式图号。",
        })
    return {"issues": issues, "blocking": any(item["severity"] == "critical" for item in issues)}


def _parse_semicolon_kv(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        if "=" not in line:
            continue
        for part in line.split(";"):
            if "=" not in part:
                continue
            key, value = part.split("=", 1)
            key = key.strip()
            if key and key not in out:
                out[key] = value.strip()
    return out


def _extract_param(blob: str, key: str) -> str:
    match = re.search(
        rf"['\"]?{re.escape(key)}['\"]?\s*[:=]\s*(\[[^\]]+\]|\"[^\"]+\"|'[^']+'|[^,\n}}]+)",
        blob,
        re.I,
    )
    if not match:
        return ""
    return match.group(1).strip().strip("\"'")


def load_roles(root: Path) -> dict[str, Any]:
    path = find_named(root, "statistical_input_metadata_roles.csv")
    if path is None:
        return {"source": "", "by_role": [], "note": ""}
    try:
        import pandas as pd

        frame = pd.read_csv(path)
    except Exception:
        return {"source": _rel_to(root, path), "by_role": [], "note": ""}
    cols = {str(col).casefold(): col for col in frame.columns}
    role_col = cols.get("role")
    group_col = cols.get("group")
    if not role_col:
        return {"source": _rel_to(root, path), "by_role": [], "note": ""}
    buckets: dict[str, dict[str, Any]] = {}
    for _, row in frame.iterrows():
        role = str(row[role_col]).strip()
        if not role or role.lower() == "nan":
            continue
        group = str(row[group_col]).strip() if group_col else ""
        slot = buckets.setdefault(role, {"n": 0, "groups": []})
        slot["n"] += 1
        if group and group.lower() != "nan" and group not in slot["groups"]:
            slot["groups"].append(group)
    return {
        "source": _rel_to(root, path),
        "by_role": [
            {"role": role, "n": slot["n"], "groups": slot["groups"]}
            for role, slot in sorted(buckets.items())
        ],
        "note": "Role 来自进入统计时的角色表。blank 只表示该表中的 Role 取值，不把 Group 名称改写成溶剂空白的化学结论。",
    }


def _xcms_blob(root: Path) -> tuple[str, str]:
    chunks: list[str] = []
    source = ""
    for name in ("grouping_audit.json", "group_mass_parameters.csv"):
        path = find_named(root, name)
        if path is None:
            continue
        chunks.append(_read_text(path))
        source = source or _rel_to(root, path)
    if not root.is_dir():
        return "", source
    is_current = _current_file_filter(root)
    for path in root.rglob("processing_audit.json"):
        if "agent_c_output" in path.parts or not is_current(path):
            continue
        text = str(path)
        if "XCMS" not in text and "centwave" not in text.lower():
            continue
        chunks.append(_read_text(path))
        source = source or _rel_to(root, path)
    return "\n".join(chunks), source


def _knn_value(kv: dict[str, str], *keys: str) -> str:
    for key in keys:
        if key in kv and str(kv[key]).strip():
            return str(kv[key]).strip()
    return ""


def load_xcms_runtime(root: Path) -> dict[str, Any]:
    """Read XCMS quality summary and process history. Do not copy parameters from the plan."""
    quality_path = find_named(root, "data_preprocessing_xcms_quality_summary.txt")
    history_path = find_named(root, "xcms_process_history.txt")
    quality = _read_text(quality_path) if quality_path else ""
    history = _read_text(history_path) if history_path else ""
    rt_method = ""
    if re.search(r"ObiwarpParam", history, re.I):
        rt_method = "Obiwarp"
    elif re.search(r"Retention time correction", history, re.I):
        rt_method = "已执行，参数类未写明"
    rt_shift = ""
    shift = re.search(
        r"RT correction: median abs shift = ([0-9.]+)s, max = ([0-9.]+)s",
        quality,
    )
    if shift:
        rt_shift = f"中位绝对偏移 {shift.group(1)} 秒，最大 {shift.group(2)} 秒"
    width = ""
    width_match = re.search(r"Peak width \(rtmax-rtmin, s\) quantiles: (.+)", quality)
    if width_match:
        width = width_match.group(1).strip()
    ms2_extracted = None
    if "extract_ms2=FALSE" in quality or "MS2 association skipped" in quality:
        ms2_extracted = False
    gap = ""
    gap_match = re.search(r"Gap-filling: (\d+)/(\d+) peaks filled \(([^)]+)\)", quality)
    if gap_match:
        gap = f"{gap_match.group(1)}/{gap_match.group(2)}（{gap_match.group(3)}）"
    return {
        "quality_source": _rel_to(root, quality_path),
        "history_source": _rel_to(root, history_path),
        "rt_method": rt_method,
        "rt_shift": rt_shift,
        "observed_peak_width": width,
        "ms2_extracted": ms2_extracted,
        "gap_filling": gap,
        "low_peak_warning": "部分文件峰数异常偏低" if "unusually low peak count" in quality else "",
    }


def _log2fc_fill(path: Path | None) -> tuple[int, int]:
    if path is None or not path.is_file():
        return 0, 0
    try:
        import csv

        with path.open(encoding="utf-8", errors="ignore", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except OSError:
        return 0, 0
    filled = 0
    for row in rows:
        if str(row.get("log2fc") or "").strip():
            filled += 1
    return len(rows), filled


def load_recorded_methods(root: Path, kv: dict[str, str]) -> list[dict[str, str]]:
    methods: list[dict[str, str]] = []
    grouping_path = find_named(root, "grouping_audit.json")
    grouping: dict[str, Any] = {}
    if grouping_path is not None:
        try:
            grouping = json.loads(_read_text(grouping_path) or "{}")
        except ValueError:
            grouping = {}
    mass = grouping.get("mass_grouping") if isinstance(grouping, dict) else {}
    mass = mass if isinstance(mass, dict) else {}
    resolved = mass.get("resolved") if isinstance(mass.get("resolved"), dict) else {}
    grouping_source = _rel_to(root, grouping_path)
    if mass.get("centwave_ppm") not in (None, ""):
        methods.append(_recorded("centwave_ppm", mass.get("centwave_ppm"), grouping_source))
    else:
        methods.append(_unrecorded("centwave_ppm"))
    if resolved.get("group_ppm") not in (None, ""):
        methods.append(_recorded("group_ppm", resolved.get("group_ppm"), grouping_source))
    else:
        methods.append(_unrecorded("group_ppm"))

    blob, blob_source = _xcms_blob(root)
    runtime = load_xcms_runtime(root)
    for name, keys in (
        ("peakwidth", ("peakwidth",)),
        ("snthresh", ("snthresh",)),
        ("mzdiff", ("mzdiff",)),
        ("xcms_version", ("xcms_version", "packageVersion")),
    ):
        found = ""
        for key in keys:
            found = _extract_param(blob, key)
            if found:
                break
        if found:
            methods.append(_recorded(name, found, blob_source))
        else:
            methods.append(_unrecorded(name))
    if runtime.get("rt_method"):
        methods.append(_recorded(
            "retention_time_correction",
            runtime["rt_method"],
            runtime.get("history_source") or runtime.get("quality_source") or "",
            runtime.get("rt_shift") or "",
        ))
    else:
        methods.append(_unrecorded("retention_time_correction"))
    if runtime.get("observed_peak_width"):
        methods.append(_recorded(
            "observed_peak_width",
            runtime["observed_peak_width"],
            runtime.get("quality_source") or "",
            "这是检出峰的宽度分布，不是 CentWave 的 peakwidth 参数",
        ))
    else:
        methods.append(_unrecorded("observed_peak_width"))
    if runtime.get("ms2_extracted") is False:
        methods.append(_recorded(
            "ms2_extraction",
            "FALSE",
            runtime.get("quality_source") or "",
            "未关联 MS2，因此没有 MGF",
        ))
    else:
        methods.append(_unrecorded("ms2_extraction"))

    knn_path = find_named(root, "feature_filtering_and_missing_value_imputation_summary.txt")
    knn = parse_kv_summary(knn_path)
    knn_source = _rel_to(root, knn_path)
    knn_fields = (
        ("input_features", ("Input features",)),
        ("final_features", ("Final features after all selected filters",)),
        ("min_presence", ("min_presence",)),
        ("min_intensity", ("min_intensity",)),
        ("knn_neighbors", ("KNN neighbors",)),
        ("knn_metric", ("KNN metric",)),
        ("knn_weights", ("KNN weights",)),
        ("standardized_before_imputation", ("Standardized before imputation",)),
        ("imputed_values", ("Missing values imputed",)),
    )
    for name, keys in knn_fields:
        value = _knn_value(knn, *keys)
        if value:
            methods.append(_recorded(name, value, knn_source))
        else:
            methods.append(_unrecorded(name))

    summary_source = ""
    summary_path = find_mixomics_summary(root)
    if summary_path is not None:
        summary_source = _rel_to(root, summary_path)
    for name, key in (
        ("transform_method", "transform_method"),
        ("r_version", "R_version"),
        ("mixomics_version", "mixOmics_version"),
        ("log2fc_threshold", "log2fc_threshold"),
    ):
        if kv.get(key):
            methods.append(_recorded(name, kv[key], summary_source))
        else:
            methods.append(_unrecorded(name))

    validation_path = find_named(root, "plsda_validation_audit.txt")
    validation_kv = _parse_semicolon_kv(_read_text(validation_path) if validation_path else "")
    validation_source = _rel_to(root, validation_path)
    if validation_kv.get("scale_method"):
        methods.append(_recorded("scale_method", validation_kv["scale_method"], validation_source))
    else:
        methods.append(_unrecorded("scale_method"))
    direction = kv.get("log2fc_direction") or kv.get("log2fc_reference") or validation_kv.get("log2fc_direction")
    diff_table = find_named(root, "statistical_analysis_mixomics_differential.csv")
    table_rows, log2fc_filled = _log2fc_fill(diff_table)
    if direction:
        methods.append(_recorded("log2fc_direction", direction, summary_source or validation_source))
    elif diff_table is not None and table_rows and log2fc_filled == 0:
        methods.append(_method_fact(
            "log2fc_direction",
            "结果文件未记录",
            _rel_to(root, diff_table),
            status="unverified",
            notes=f"差异表 {table_rows} 行的 log2fc 列均为空",
        ))
    else:
        methods.append(_unrecorded("log2fc_direction"))

    audit_path = find_named(root, "processing_audit.json", prefer_part="kNN")
    rsd_value = None
    rsd_known = False
    if audit_path is not None:
        try:
            payload = json.loads(_read_text(audit_path) or "{}")
        except ValueError:
            payload = {}
        params = payload.get("parameters") if isinstance(payload, dict) else {}
        if isinstance(params, dict) and "qc_rsd_max" in params:
            rsd_known = True
            rsd_value = params.get("qc_rsd_max")
    if rsd_known and rsd_value not in (None, ""):
        methods.append(_recorded("qc_rsd_threshold", rsd_value, _rel_to(root, audit_path)))
    elif rsd_known:
        methods.append(_recorded(
            "qc_rsd_threshold", "未设置", _rel_to(root, audit_path), "未执行 RSD 过滤",
        ))
    else:
        methods.append(_unrecorded("qc_rsd_threshold"))

    tic = _find_tic(root)
    if tic is not None:
        methods.append(_recorded("tic", _rel_to(root, tic), _rel_to(root, tic)))
    else:
        methods.append(_unrecorded("tic"))
    return methods


def _find_tic(root: Path) -> Path | None:
    if not root.is_dir():
        return None
    is_current = _current_file_filter(root)
    pattern = re.compile(r"(?:^|[_\-.])(?:tic|bpc|total_ion)(?:[_\-.]|$)", re.I)
    for path in root.rglob("*"):
        if not path.is_file() or "agent_c_output" in path.parts or not is_current(path):
            continue
        if pattern.search(path.name):
            return path
    return None


def load_validation(root: Path) -> dict[str, Any]:
    audit_path = find_named(root, "plsda_validation_audit.txt")
    metrics_path = find_named(root, "plsda_metrics.csv")
    parsed = _parse_semicolon_kv(_read_text(audit_path) if audit_path else "")
    last: dict[str, str] = {}
    if metrics_path is not None:
        try:
            import csv

            with metrics_path.open(encoding="utf-8", errors="ignore", newline="") as handle:
                rows = list(csv.DictReader(handle))
            if rows:
                last = {str(key): str(value) for key, value in rows[-1].items() if key}
        except OSError:
            last = {}
    permutations = parsed.get("n_permutations", "")
    performed = permutations.isdigit() and int(permutations) > 0
    present = audit_path is not None or metrics_path is not None
    note = ""
    if permutations == "0":
        note = "未做置换检验"
    elif not present:
        note = "结果文件未记录"
    return {
        "source": _rel_to(root, audit_path),
        "metrics_source": _rel_to(root, metrics_path),
        "cv_folds": parsed.get("cv_folds", ""),
        "cv_repeats": parsed.get("cv_repeats", ""),
        "component": last.get("component", ""),
        "r2y": last.get("R2Y", ""),
        "q2": last.get("Q2", ""),
        "cv_overall_error": last.get("cv_overall_error", ""),
        "n_permutations": permutations,
        "permutation_performed": performed,
        "n_components": parsed.get("n_components", ""),
        "n_bio_samples": parsed.get("n_bio_samples", ""),
        "cv_ber": last.get("cv_BER", ""),
        "model_fully_validated": False,
        "pca_sample_scope": parsed.get("pca_sample_scope", ""),
        "n_qc_samples": parsed.get("n_qc_samples", ""),
        "status": "verified" if present else "unverified",
        "note": note,
    }


def load_quality(root: Path, *, kv: dict[str, str], roles: dict[str, Any], validation: dict[str, Any], figures: list[dict[str, Any]]) -> dict[str, Any]:
    methods_rsd = ""
    audit_path = find_named(root, "processing_audit.json", prefer_part="kNN")
    rsd_known = False
    rsd_applied = False
    if audit_path is not None:
        try:
            payload = json.loads(_read_text(audit_path) or "{}")
        except ValueError:
            payload = {}
        params = payload.get("parameters") if isinstance(payload, dict) else {}
        if isinstance(params, dict) and "qc_rsd_max" in params:
            rsd_known = True
            rsd_applied = params.get("qc_rsd_max") not in (None, "")
            methods_rsd = _rel_to(root, audit_path)
    n_qc = str(validation.get("n_qc_samples") or "")
    qc_source = validation.get("source") or ""
    if not n_qc:
        for item in roles.get("by_role") or []:
            if str(item.get("role") or "").lower() == "qc":
                n_qc = str(item.get("n") or "")
                qc_source = roles.get("source") or ""
                break
    scope = str(kv.get("supervised_scope") or validation.get("pca_sample_scope") or "")
    excludes_qc = "qc" in scope.lower() and "excluded" in scope.lower()
    pca_scope = str(validation.get("pca_sample_scope") or "")
    includes_qc = "qc" in pca_scope.lower() and pca_scope.lower() not in {"sample", ""}
    has_pca = any(
        "pca" in str(fig.get("plot_type") or "").lower() and fig.get("status") in {"completed", "rendered", "copied_existing"}
        for fig in figures
    )
    supported = bool(includes_qc and has_pca)
    tic = _find_tic(root)
    knn_path = find_named(root, "feature_filtering_and_missing_value_imputation_summary.txt")
    knn_text = _read_text(knn_path) if knn_path else ""
    knn = parse_kv_summary(knn_path)
    excluded = ""
    excluded_match = re.search(r"presence_below_[\d.]+\s*:\s*(\d+)", knn_text)
    if excluded_match:
        excluded = excluded_match.group(1)
    return {
        "n_qc_samples": n_qc,
        "qc_count_source": qc_source,
        "supervised_excludes_qc": excludes_qc,
        "rsd_filter_applied": rsd_applied,
        "rsd_recorded": rsd_known,
        "rsd_source": methods_rsd,
        "tic_present": tic is not None,
        "tic_source": _rel_to(root, tic),
        "pca_sample_scope": pca_scope,
        "qc_clustering_supported": supported,
        "note": "" if supported else "不能据此判断 QC 是否聚集",
        "missing_rate": knn.get("Missing rate before imputation", ""),
        "input_features": knn.get("Input features", ""),
        "after_presence_filtering": knn.get("After presence filtering", ""),
        "presence_excluded": excluded,
        "missing_source": _rel_to(root, knn_path),
    }


def _count_data_rows(path: Path | None) -> int:
    if path is None or not path.is_file():
        return 0
    try:
        import pandas as pd

        return int(len(pd.read_csv(path)))
    except Exception:
        text = _read_text(path)
        rows = [line for line in text.splitlines() if line.strip()]
        return max(0, len(rows) - 1)


def load_boundaries(root: Path, kv: dict[str, str]) -> dict[str, Any]:
    """注释、通路和差异分析只记录文件或回执里已经有的状态。"""
    stages = load_stage_receipt(root)

    def stage_note(*keys: str) -> dict[str, str]:
        for stage in stages:
            name = stage["stage"].lower()
            if any(key in name for key in keys):
                return stage
        return {}

    annotation_file = find_named(root, "enhanced_nodes.csv")
    annotation_stage = stage_note("annotation", "spectral")
    if annotation_file is not None:
        annotation_status = "present"
        n_annotated = _count_data_rows(annotation_file)
    elif annotation_stage.get("status") == "success":
        annotation_status = "present"
        n_annotated = 0
    else:
        annotation_status = "absent"
        n_annotated = 0

    from web_frontend.backend.agent_c.bio_targets import load_enrichment_outcomes, load_pathway_graphs

    outcomes = load_enrichment_outcomes(root)
    graphs = load_pathway_graphs(root)
    pathway_files = [root / outcome["source"] for outcome in outcomes]
    by_group: dict[str, dict[str, Any]] = {}
    for outcome in outcomes:
        source = outcome["source"]
        path = root / source
        details = {}
        if path.is_file():
            from web_frontend.backend.agent_c.bio_targets import _artifact_details

            details = _artifact_details(root, path)
        group = details.get("contrast_id") or str(path.parent.relative_to(root))
        item = by_group.setdefault(group, {
            "contrast_id": details.get("contrast_id", ""), "methods": [], "sources": [],
            "n_pathways": 0, "statuses": [], "reasons": [],
        })
        item["methods"].append(outcome["method"])
        item["sources"].append(source)
        item["statuses"].append(outcome["status"])
        if outcome.get("reason"):
            item["reasons"].append(outcome["reason"])
        if path.is_file():
            item["n_pathways"] += _count_data_rows(path)
    pathway_stage = stage_note("pathway", "enrich")
    outcome_statuses = {item["status"] for item in outcomes}
    if pathway_files and len(by_group) > 1:
        pathway_status = "multiple"
        n_pathways = None
    elif pathway_files and outcome_statuses == {"blocked"}:
        pathway_status = "blocked"
        n_pathways = 0
    elif pathway_files and outcome_statuses == {"no_hits"}:
        pathway_status = "no_hits"
        n_pathways = 0
    elif pathway_files and any(item["n_pathways"] for item in by_group.values()):
        pathway_status = "present"
        n_pathways = next(iter(by_group.values()))["n_pathways"] if by_group else 0
    elif pathway_files:
        pathway_status = "unverified"
        n_pathways = 0
    elif pathway_stage.get("status") == "success":
        pathway_status = "present"
        n_pathways = 0
    elif pathway_stage.get("status") in {"blocked", "failed"}:
        pathway_status = pathway_stage.get("status")
        n_pathways = 0
    else:
        pathway_status = "absent"
        n_pathways = 0

    if graphs and not pathway_files:
        pathway_status = "graph_only"
        n_pathways = None

    volcano = find_named(root, "volcano_results.csv")
    roc = find_named(root, "statistical_analysis_metax_roc.csv")
    differential_stage = stage_note("differential", "extract_differential")
    diff_table = find_named(root, "statistical_analysis_mixomics_differential.csv")
    table_rows, log2fc_filled = _log2fc_fill(diff_table)
    runtime = load_xcms_runtime(root)
    return {
        "annotation": {
            "status": annotation_status,
            "n_annotated": n_annotated,
            "source": _rel_to(root, annotation_file) or annotation_stage.get("stage", ""),
            "stage_status": annotation_stage.get("status", ""),
            "stage_note": annotation_stage.get("note", ""),
            "ms2_extracted": runtime.get("ms2_extracted"),
        },
        "pathway": {
            "status": pathway_status,
            "n_pathways": n_pathways,
            "source": "; ".join(_rel_to(root, path) for path in pathway_files) or pathway_stage.get("stage", ""),
            "comparisons": list(by_group.values()),
            "graphs": graphs,
            "graph_sources": [graph["source"] for graph in graphs],
            "reason": "; ".join(dict.fromkeys(
                reason for item in by_group.values() for reason in item["reasons"]
            )),
            "stage_status": pathway_stage.get("status", ""),
            "stage_note": pathway_stage.get("note", ""),
        },
        "differential": {
            "selected_features": kv.get("selected features", ""),
            "selection_rule": kv.get("selection_rule", ""),
            "log2fc_threshold": kv.get("log2fc_threshold", ""),
            "volcano_present": volcano is not None,
            "volcano_source": _rel_to(root, volcano),
            "roc_present": roc is not None,
            "roc_source": _rel_to(root, roc),
            "table_source": _rel_to(root, diff_table),
            "table_rows": table_rows,
            "log2fc_nonempty": log2fc_filled,
            "stage_status": differential_stage.get("status", ""),
            "stage_note": differential_stage.get("note", ""),
            "ms2_extracted": runtime.get("ms2_extracted"),
            "rt_method": runtime.get("rt_method") or "",
            "rt_shift": runtime.get("rt_shift") or "",
            "observed_peak_width": runtime.get("observed_peak_width") or "",
            "gap_filling": runtime.get("gap_filling") or "",
            "low_peak_warning": runtime.get("low_peak_warning") or "",
        },
    }


def _first_variance_rows(path: Path | None, limit: int = 2) -> list[dict[str, str]]:
    if path is None or not path.is_file():
        return []
    try:
        import csv

        with path.open(encoding="utf-8", errors="ignore", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except OSError:
        return []
    out = []
    for row in rows[:limit]:
        out.append({
            "component": str(row.get("component") or ""),
            "explained_variance": str(row.get("explained_variance") or ""),
        })
    return out


def load_score_variance(root: Path) -> dict[str, Any]:
    """PCA 解释方差和 PLS-DA 成分坐标比例是两套数，不能互相代替。"""
    pca = find_named(root, "pca_explained_variance.csv")
    plsda = find_named(root, "plsda_explained_variance.csv")
    return {
        "pca": _first_variance_rows(pca),
        "pca_source": _rel_to(root, pca),
        "plsda_x": _first_variance_rows(plsda),
        "plsda_x_source": _rel_to(root, plsda),
        "note": "plsda_explained_variance.csv 是成分坐标的解释比例，不是 R2Y，也不能写成 PCA 的方差解释率。",
    }


def collect_recorded_context(
    results_dir: str | Path,
    *,
    kv: dict[str, str] | None = None,
    figures: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    root = Path(results_dir)
    if not root.is_dir():
        return {
            "roles": {}, "recorded_methods": [], "validation": {}, "quality": {},
            "boundaries": {}, "score_variance": {},
        }
    roles = load_roles(root)
    validation = load_validation(root)
    return {
        "roles": roles,
        "recorded_methods": load_recorded_methods(root, kv or {}),
        "validation": validation,
        "boundaries": load_boundaries(root, kv or {}),
        "score_variance": load_score_variance(root),
        "quality": load_quality(
            root,
            kv=kv or {},
            roles=roles,
            validation=validation,
            figures=figures or [],
        ),
    }


def format_roles_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    roles = facts.get("roles") or {}
    lines = ["## 样本角色", ""]
    rows = roles.get("by_role") or []
    if not rows:
        lines.append("未读到角色表，不能确认进入统计时各样本的 Role。")
        lines.append("")
        return "\n".join(lines)
    lines += ["| Role | 样本数 | Group |", "|---|---:|---|"]
    for item in rows:
        groups = "、".join(item.get("groups") or []) or "—"
        lines.append(f"| {item.get('role') or ''} | {item.get('n') or ''} | {groups} |")
    lines.append("")
    comparison = (facts.get("experiment") or {}).get("comparison") or ""
    if comparison:
        lines.append(f"监督模型的比较组仍是 {comparison}。")
    if roles.get("note"):
        lines.append(str(roles["note"]))
    if roles.get("source"):
        lines.append(f"来源：`{roles['source']}`。")
    lines.append("")
    return "\n".join(lines)


def format_methods_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return "## Methods\n\nParameters are copied only from result files.\n\n"
    methods = facts.get("recorded_methods") or []
    lines = ["## 方法", "", "参数只来自结果文件。方案里写过、但结果审计没有的数值，不写成已经执行。", ""]
    if not methods:
        lines.append("未读到结果目录，这里不抄写方案中的工具名称或参数。")
        lines.append("")
        return "\n".join(lines)
    lines += ["| 参数 | 记录值 | 状态 | 来源 |", "|---|---|---|---|"]
    for item in methods:
        source = item.get("source") or "—"
        lines.append(
            f"| {item.get('name') or ''} | {item.get('value') or ''} | {item.get('status') or ''} | `{source}` |"
        )
    lines.append("")
    return "\n".join(lines)


def format_validation_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    validation = facts.get("validation") or {}
    lines = ["## 模型验证", ""]
    if not validation or validation.get("status") != "verified":
        lines.append("结果文件未记录交叉验证或置换检验。")
        lines.append("")
        return "\n".join(lines)
    folds = validation.get("cv_folds") or "—"
    repeats = validation.get("cv_repeats") or "—"
    lines += ["| 项目 | 记录 |", "|---|---|"]
    lines.append(f"| 交叉验证 | {folds} 折，重复 {repeats} 次 |")
    component = validation.get("component") or "最后一成分"
    if validation.get("r2y"):
        lines.append(f"| {component} R2Y | {validation['r2y']} |")
    if validation.get("q2"):
        lines.append(f"| {component} Q2 | {validation['q2']} |")
    if validation.get("cv_overall_error"):
        lines.append(f"| {component} 总体误差 | {validation['cv_overall_error']} |")
    if validation.get("cv_ber"):
        lines.append(f"| {component} BER | {validation['cv_ber']} |")
    if validation.get("n_components"):
        lines.append(f"| 成分数 | {validation['n_components']} |")
    if validation.get("n_bio_samples"):
        lines.append(f"| 生物样本数 | {validation['n_bio_samples']} |")
    perm = validation.get("n_permutations")
    if perm == "0":
        lines.append("| 置换检验 | 未做（n_permutations=0） |")
    elif perm:
        lines.append(f"| 置换次数 | {perm} |")
    else:
        lines.append("| 置换检验 | 结果文件未记录 |")
    if validation.get("note") and validation.get("note") != "未做置换检验":
        lines.append(f"| 说明 | {validation['note']} |")
    lines.append("")
    source = validation.get("source") or validation.get("metrics_source")
    if source:
        lines.append(f"来源：`{source}`。")
        lines.append("")
    if not validation.get("model_fully_validated"):
        n_features = ""
        for item in facts.get("statistics") or []:
            if item.get("name") == "total_features":
                n_features = str(item.get("value") or "")
                break
        bits = []
        if validation.get("n_bio_samples"):
            bits.append(f"生物样本 {validation['n_bio_samples']} 个")
        if n_features:
            bits.append(f"进入统计的特征 {n_features} 个")
        if validation.get("n_components"):
            bits.append(f"成分数 {validation['n_components']}")
        prefix = ("，".join(bits) + "。") if bits else ""
        lines.append(
            prefix + "未做置换检验。交叉验证误差只说明这次重抽样的误差，"
            "不能写成模型已经充分验证，得分图也不能单独作为验证。"
        )
        lines.append("")
    return "\n".join(lines)


def format_quality_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    quality = facts.get("quality") or {}
    lines = ["## 数据质量", ""]
    if not quality:
        lines.append("未读到质控记录。")
        lines.append("")
        return "\n".join(lines)
    n_qc = quality.get("n_qc_samples") or "结果文件未记录"
    if quality.get("supervised_excludes_qc"):
        supervised = "监督分析排除了 QC"
    else:
        supervised = "结果文件未写明监督分析是否排除 QC"
    if quality.get("rsd_recorded") and not quality.get("rsd_filter_applied"):
        rsd = "未执行"
    elif quality.get("rsd_filter_applied"):
        rsd = "已执行"
    else:
        rsd = "结果文件未记录"
    tic = quality.get("tic_source") if quality.get("tic_present") else "结果文件未记录"
    pca_scope = quality.get("pca_sample_scope") or "结果文件未记录"
    lines += ["| 项目 | 记录 |", "|---|---|"]
    lines.append(f"| QC 样本数 | {n_qc} |")
    lines.append(f"| 监督分析中的 QC | {supervised} |")
    lines.append(f"| QC-RSD 过滤 | {rsd} |")
    lines.append(f"| TIC/BPC | {tic} |")
    lines.append(f"| PCA 样本范围 | {pca_scope} |")
    if quality.get("missing_rate"):
        lines.append(f"| 填补前缺失率 | {quality['missing_rate']} |")
    if quality.get("input_features"):
        lines.append(f"| 过滤前特征 | {quality['input_features']} |")
    if quality.get("after_presence_filtering"):
        lines.append(f"| 存在率过滤后 | {quality['after_presence_filtering']} |")
    if quality.get("presence_excluded"):
        lines.append(f"| 因存在率不足剔除 | {quality['presence_excluded']} |")
    runtime = (facts.get("boundaries") or {}).get("differential") or {}
    if runtime.get("rt_method"):
        shift = f"；{runtime['rt_shift']}" if runtime.get("rt_shift") else ""
        lines.append(f"| 保留时间校正 | {runtime['rt_method']}{shift} |")
    if runtime.get("gap_filling"):
        lines.append(f"| 缺失峰填补 | {runtime['gap_filling']} |")
    if runtime.get("ms2_extracted") is False:
        lines.append("| MS2 | 未提取（extract_ms2=FALSE），没有 MGF |")
    if runtime.get("low_peak_warning"):
        lines.append(f"| 峰数 | {runtime['low_peak_warning']} |")
    scope = str(quality.get("pca_sample_scope") or "")
    includes_qc = "qc" in scope.lower() and scope.lower() not in {"sample", ""}
    if not includes_qc:
        lines.append(f"| 含 QC 的 PCA | 未生成（PCA 样本范围 {scope or '结果文件未记录'}） |")
    if quality.get("rsd_filter_applied"):
        lines.append("| QC-RSD 分布 | 过滤已执行，分布图另见结果文件 |")
    else:
        lines.append("| QC-RSD 分布 | 结果文件未记录 |")
    lines.append("")
    if quality.get("note"):
        lines.append(str(quality["note"]) + "。")
        lines.append("")
    return "\n".join(lines)


def format_differential_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    diff = ((facts.get("boundaries") or {}).get("differential") or {})
    comparison = (facts.get("experiment") or {}).get("comparison") or ""
    lines = ["## 差异分析边界", ""]
    if not diff and not comparison:
        lines.append("未读到差异分析记录。")
        lines.append("")
        return "\n".join(lines)
    if comparison:
        lines.append(f"入选特征只描述监督分组 {comparison}。")
    selected = diff.get("selected_features") or ""
    rule = diff.get("selection_rule") or "摘要未写"
    if selected:
        lines.append(f"入选差异特征 {selected} 个，规则是 `{rule}`。")
    threshold = diff.get("log2fc_threshold") or ""
    if threshold:
        lines.append(f"log2FC 阈值记录为 {threshold}。")
    if diff.get("table_rows"):
        filled = diff.get("log2fc_nonempty")
        if filled:
            lines.append(f"差异表 `{diff.get('table_source')}` 有 {diff['table_rows']} 行，其中 {filled} 行写了 log2FC。")
        else:
            lines.append(
                f"差异表 `{diff.get('table_source')}` 有 {diff['table_rows']} 行，log2fc 列均为空，不能判断哪一组相对哪一组升高。"
            )
    else:
        lines.append("log2FC 的比较方向结果文件未记录。")
    if diff.get("volcano_present"):
        lines.append(f"火山图数据文件：`{diff.get('volcano_source')}`。")
    else:
        reason = diff.get("stage_note") or diff.get("stage_status") or "未找到 volcano_results.csv"
        lines.append(f"火山图未生成。差异提取状态：{reason}。")
    if diff.get("roc_present"):
        lines.append(f"ROC 文件：`{diff.get('roc_source')}`。")
    else:
        lines.append("ROC 结果文件未记录。")
    lines.append("这些数字不能改写成另一套比较。")
    lines.append("")
    return "\n".join(lines)


def format_annotation_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    annotation = ((facts.get("boundaries") or {}).get("annotation") or {})
    lines = ["## 代谢物注释", ""]
    if annotation.get("status") == "present" and annotation.get("source"):
        lines.append(
            f"读到注释结果 {annotation.get('n_annotated') or 0} 行，来源 `{annotation.get('source')}`。"
            "这里不重新判定注释等级。"
        )
    else:
        lines.append("未执行谱库注释，注释特征为 0。")
        if annotation.get("ms2_extracted") is False:
            lines.append("XCMS 质量摘要写明 extract_ms2=FALSE，没有 MS2，因此没有 MGF，注释和分子网络都没有输入。")
        lines.append("知识卡片和文献不能写成这次测到的化合物。")
    lines.append("")
    return "\n".join(lines)


def format_pathway_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    pathway = ((facts.get("boundaries") or {}).get("pathway") or {})
    lines = ["## 通路分析", ""]
    if pathway.get("status") == "present" and pathway.get("source"):
        lines.append(
            f"读到通路结果 {pathway.get('n_pathways') or 0} 行，来源 `{pathway.get('source')}`。"
            "这里不重新计算富集显著性。"
        )
    elif pathway.get("status") == "multiple":
        comparisons = pathway.get("comparisons") or []
        details = "；".join(
            f"{item.get('contrast_id') or '、'.join(item.get('methods') or [])}: {item.get('n_pathways', 0)} 行"
            for item in comparisons
        )
        lines.append(f"检测到多组通路结果，分别保留：{details}。本报告不合并这些结果组的数量或显著性。")
    elif pathway.get("status") == "graph_only":
        lines.append("检测到反应图分析结果；富集结果行数不适用。")
    elif pathway.get("status") == "no_hits":
        lines.append(f"通路分析已运行，但没有可报告的通路结果。来源 `{pathway.get('source')}`。")
    elif pathway.get("status") in {"blocked", "failed", "unverified"}:
        lines.append(
            f"通路分析状态为 {pathway.get('status')}。{pathway.get('reason') or pathway.get('stage_note') or ''}"
            + (f"来源 `{pathway.get('source')}`。" if pathway.get("source") else "")
        )
    else:
        lines.append("未找到通路分析结果。没有化合物注释时不能做 KEGG 富集，也不能写成这次测到或调控了某条通路。")
    from web_frontend.backend.agent_c.bio_targets import pathway_graph_text

    for graph in pathway.get("graphs") or []:
        lines.append(pathway_graph_text(graph) + f" 来源 `{graph['source']}`；审计 `{graph['audit_source']}`。")
    lines.append("")
    return "\n".join(lines)


def format_glossary_markdown(facts: dict[str, Any], *, zh: bool = True) -> str:
    if not zh:
        return ""
    annotation = ((facts.get("boundaries") or {}).get("annotation") or {})
    lines = [
        "## 术语对照",
        "",
        "| 术语 | 在本报告中的含义 |",
        "|---|---|",
        "| 特征 | 统计表中的一行变量。没有化合物注释时不称为代谢物。 |",
        "| VIP | 监督模型中变量的贡献。VIP 筛选不等于显著性筛选。 |",
        "| P 与 FDR | 原始 P 和校正后的 padj 不是同一个标准。摘要使用 FDR 时，显著性以 padj 为准。 |",
        "",
    ]
    if annotation.get("status") != "present":
        lines.append("当前没有化合物注释。正文用「特征」指代这些变量。")
        lines.append("")
    return "\n".join(lines)


def design_fact_text(audit: dict[str, Any]) -> str:
    """One citable sentence for the biological-interpretation evidence pack."""
    bits = []
    supervised = audit.get("supervised_groups") or []
    if supervised:
        bits.append("监督模型分组为 " + "、".join(supervised))
    kv = audit.get("kv") or {}
    if kv.get("n_samples"):
        bits.append(f"样本数 {kv['n_samples']}")
    if kv.get("n_features"):
        bits.append(f"进入统计的特征 {kv['n_features']}")
    if kv.get("significant features"):
        if str(kv.get("use_fdr")).lower() == "true" and kv.get("padj_threshold"):
            sig_note = f"padj<{kv['padj_threshold']}"
        elif kv.get("pvalue_threshold"):
            sig_note = f"p<{kv['pvalue_threshold']}"
        else:
            sig_note = "标准见摘要"
        bits.append(f"显著性筛选 {kv['significant features']}（{sig_note}）")
    if kv.get("vip_only features"):
        bits.append(f"仅 VIP 筛选 {kv['vip_only features']}（{kv.get('vip_only_rule') or '见摘要'}）")
    if kv.get("selected features"):
        bits.append(f"入选差异特征 {kv['selected features']}（{kv.get('selection_rule') or '见摘要'}）")
    if audit.get("mismatch"):
        meta = "、".join(name for name, _n in audit.get("metadata_groups") or [])
        bits.append(f"metadata 全部分组为 {meta}，与监督模型不一致，不能把上述数字说成另一套比较的结果")
    return "；".join(bits)
