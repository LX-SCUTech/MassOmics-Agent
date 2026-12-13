"""按方案把 B 的结果渲染成科研图。"""
from __future__ import annotations

import json
import hashlib
import math
import os
import re
from pathlib import Path
from typing import Any

from agent_c.contract_inference import enrich_all_figures_contract
from agent_c.plotting import plot_language as pl
from agent_c.plotting.literature_figure_style import (
    build_initial_plot_config,
    style_provenance_line,
)
from agent_c.plotting.plot_edit_registry import get_plot_spec, resolve_plot_data_file
from agent_c.plotting.semantic_plot_renderer import (
    build_vegalite_spec,
    write_semantic_outputs,
)

_SUPERVISED_PLOT_TYPES = {
    "oplsda", "plsda", "oplsda_permutation", "plsda_permutation",
    "oplsda_model_metrics", "plsda_model_metrics",
}


def _score_model_metrics(
    data_dir: Path, plot_type: str, *, include_permutation_rmsee: bool = True
) -> tuple[dict, list]:
    """Read metrics from this score producer, never from another run or model."""
    import pandas as pd

    if plot_type not in {"oplsda", "plsda"}:
        return {}, []
    summary = data_dir / ("statistical_analysis_simca_model_summary.csv"
                          if plot_type == "oplsda" else "plsda_metrics.csv")
    if not summary.is_file():
        return {}, []
    frame = pd.read_csv(summary)
    if plot_type == "oplsda":
        if not {"metric", "value"} <= set(frame.columns) or frame.metric.duplicated().any():
            raise ValueError("Model summary requires unique metric/value rows")
        row = frame.set_index("metric").value.to_dict()
    else:
        if frame.empty or "component" not in frame:
            return {}, []
        from agent_c.model_components import select_final_component_row

        row, _ = select_final_component_row(frame)
    aliases = {"R2X": ("R2X(cum)", "R2X"), "R2Y": ("R2Y(cum)", "R2Y"),
               "Q2": ("Q2(cum)", "Q2"), "RMSEE": ("RMSEE",),
               "pR2Y": ("pR2Y",), "pQ2": ("pQ2",)}
    metrics = {}
    for target, names in aliases.items():
        for name in names:
            value = pd.to_numeric(row.get(name), errors="coerce")
            if pd.notna(value) and math.isfinite(float(value)):
                metrics[target] = float(value)
                break
    sources = [summary]
    permutation = data_dir / "statistical_analysis_simca_permutation.csv"
    if (include_permutation_rmsee and plot_type == "oplsda"
            and "RMSEE" not in metrics and permutation.is_file()):
        frame = pd.read_csv(permutation)
        if {"perm_i", "sim", "RMSEE"} <= set(frame.columns):
            observed = frame.loc[(pd.to_numeric(frame.perm_i, errors="coerce") == 1)
                                 & (pd.to_numeric(frame.sim, errors="coerce") == 1)]
            if len(observed) > 1:
                raise ValueError("Ambiguous original-model permutation record")
            if len(observed) == 1:
                original = observed.iloc[0]
                for key, field in (("R2X", "R2X(cum)"), ("R2Y", "R2Y(cum)"), ("Q2", "Q2(cum)")):
                    value = pd.to_numeric(original.get(field), errors="coerce")
                    if key not in metrics or not math.isclose(metrics[key], float(value), rel_tol=1e-8, abs_tol=1e-10):
                        raise ValueError("Original permutation record disagrees with model summary")
                rmsee = pd.to_numeric(original.RMSEE, errors="coerce")
                if pd.notna(rmsee) and math.isfinite(float(rmsee)):
                    metrics["RMSEE"] = float(rmsee)
                    sources.append(permutation)
    return metrics, [{"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                     for path in sources]


def _inventory_file_names(inventory: dict[str, Any]) -> dict[str, dict]:
    """文件名（小写）→ plottable 条目（用于 source_files 优先匹配）。"""
    index: dict[str, dict] = {}
    for item in inventory.get("plottable") or []:
        for fname in item.get("data_files") or []:
            index[str(fname).lower()] = item
    return index


def supervised_producer_facts(inventory: dict[str, Any]) -> list[dict]:
    """Read method evidence only inside current inventory producers, never global first hits."""
    from agent_c.compat.plot_contract import supervised_method_names, supervised_permutation_file_schema

    kinds = _SUPERVISED_PLOT_TYPES
    native = {"oplsda_scores.csv": "oplsda",
              "plsda_scores.csv": "plsda", "plsda_permutation.csv": "plsda",
              "plsda_metrics.csv": "plsda"}
    generic_permutation = "statistical_analysis_simca_permutation.csv"
    model_summary = "statistical_analysis_simca_model_summary.csv"
    directories = {}
    for item in inventory.get("plottable") or []:
        if item.get("plot_type") not in kinds or not item.get("data_dir"):
            continue
        directory = Path(item["data_dir"]).resolve()
        files = item.get("data_files") or {}
        paths = files.values() if isinstance(files, dict) else [directory / str(name) for name in files]
        directories.setdefault(directory, set()).update(Path(path).resolve() for path in paths if path)
    manifest = inventory.get("artifact_manifest")
    indexed = {}
    for step, models in (manifest or {}).get("step_models", {}).items():
        for model in models:
            if model.get("output_dir") and model.get("contrast_id") and model.get("logical_name"):
                key = (str(step), model["logical_name"], Path(model["output_dir"]).resolve())
                indexed[key] = model
    facts = []
    for directory, paths in sorted(directories.items()):
        if (directory / generic_permutation).is_file():
            paths.add(directory / generic_permutation)
        bindings = []
        for record in (manifest or {}).get("artifacts", []):
            stage = str(record.get("producer_stage") or "").split(":")
            if (stage[:1] != ["statistical_analysis"] or not record.get("output_dir")
                    or Path(record["output_dir"]).resolve() != directory):
                continue
            step = int(stage[1]) if len(stage) > 1 and stage[1].isdigit() else 0
            artifact = str(record.get("logical_name") or "")
            model = indexed.get((str(step), artifact, directory))
            binding = {"source_step": step, "source_artifact": artifact}
            if model:
                binding.update(contrast_id=model["contrast_id"], groups=list(model.get("groups") or []))
            bindings.append(binding)
        if manifest is not None and not bindings:
            continue
        evidence = {str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in paths
                    if path.is_file() and path.parent == directory
                    and path.name in {*native, generic_permutation, model_summary}}
        file_methods = {native[Path(path).name] for path in evidence if Path(path).name in native}
        permutation_error = ""
        for path in evidence:
            if Path(path).name != generic_permutation:
                continue
            method = supervised_permutation_file_schema(path)
            if method:
                file_methods.add(method)
            else:
                permutation_error = "unrecognized or ambiguous generic permutation schema"
        audit_methods, audit_error = set(), ""
        audit_path = directory / "method_audit.json"
        if audit_path.is_file():
            try:
                raw = audit_path.read_bytes()
                evidence[str(audit_path)] = hashlib.sha256(raw).hexdigest()
                audit = json.loads(raw)
                if not isinstance(audit, dict):
                    raise ValueError("method_audit must be an object")
                audit_methods |= supervised_method_names(str(audit.get("model") or ""))
                if audit.get("model_type") in {"oplsda", "plsda"}:
                    audit_methods.add(audit["model_type"])
                ortho = audit.get("orthogonal_components_used")
                if ortho is not None:
                    if (not isinstance(ortho, (int, float)) or isinstance(ortho, bool)
                            or not math.isfinite(ortho) or ortho < 0 or int(ortho) != ortho):
                        raise ValueError("invalid actual orthogonal component count")
                    audit_methods.add("oplsda" if ortho > 0 else "plsda")
                # ropls::opls is used for both methods; only explicit orthogonal capacity distinguishes it.
                model = str(audit.get("model") or "")
                if re.search(r"orthoI\s*=\s*0\b", model):
                    audit_methods.add("plsda")
                if re.search(r"orthoI\s*(?:>=|=)\s*[1-9]\d*\b", model):
                    audit_methods.add("oplsda")
            except (OSError, ValueError, TypeError) as exc:
                audit_error = str(exc)
        status, reason = "observed", "current producer method audit and native files"
        if permutation_error or audit_error or len(audit_methods) > 1 or (audit_methods and not file_methods <= audit_methods):
            detail = permutation_error or audit_error or (
                f"audit methods={sorted(audit_methods)}, native score/permutation methods={sorted(file_methods)}")
            status, reason = "conflict", "producer audit/native model evidence conflicts: " + detail
        elif (not file_methods and not (audit_methods and any(
                Path(path).name == model_summary for path in evidence
        ))) or (audit_path.is_file() and not audit_methods):
            status, reason = "unavailable", "producer method lacks recognized audit/native file evidence"
        elif not audit_methods and len(file_methods) != 1:
            status, reason = "ambiguous", "multiple native model outputs without a unique method audit"
        methods = audit_methods or file_methods
        facts.append({"producer_dir": str(directory), "bindings": bindings,
                      "manifest_authoritative": manifest is not None, "status": status,
                      "methods": sorted(methods) if status == "observed" else [],
                      "reason": reason, "evidence_sha256": evidence,
                      "evidence_kind": "method_audit_and_native_files" if audit_path.is_file() else "native_files_only"})
    return facts


def expand_supervised_figures(plan: dict, producer_facts: list[dict]) -> dict:
    figures = []
    for figure in plan.get("required_visualization") or []:
        hint = figure.get("plot_config_hint") or {}
        step = figure.get("source_step")
        candidates = [(fact, binding) for fact in producer_facts for binding in fact["bindings"]
                      if binding.get("contrast_id") and binding["source_step"] == step]
        if (not step or not supervised_view_intent_for_figure(figure)
                or any(figure.get(key) or hint.get(key) for key in ("source_artifact", "contrast_id"))
                or len({fact["producer_dir"] for fact, _binding in candidates}) < 2):
            figures.append(figure)
            continue
        for _fact, binding in candidates:
            comparison = " vs ".join(binding["groups"]) or binding["contrast_id"]
            identity = {key: binding[key] for key in ("source_artifact", "contrast_id", "groups")}
            figures.append({**figure, "figure_id": f"{figure['figure_id']} {binding['contrast_id']}",
                            "title": f"{figure.get('title') or figure['figure_id']} ({comparison})",
                            "plot_config_hint": {**hint, **identity}})
    return {**plan, "required_visualization": figures}


def supervised_view_intent_for_figure(figure: dict) -> bool:
    from agent_c.compat.plot_contract import supervised_view_intent

    kind = figure.get("plot_type")
    return kind in _SUPERVISED_PLOT_TYPES or (not kind and bool(supervised_view_intent(figure)))


def _pick_plottable(
    plot_type: str,
    *,
    by_type: dict[str, list[dict]],
    file_index: dict[str, dict],
    source_files: list[str],
    used: set[str],
) -> dict | None:
    """优先按 source_files 匹配，再按 plot_type 池取用。"""
    for sf in source_files:
        base = str(sf).split("/")[-1].lower()
        hit = file_index.get(base)
        if hit and str(hit.get("plot_type")) == plot_type:
            key = f"{hit['plot_type']}:{hit['data_dir']}"
            if key not in used:
                used.add(key)
                return hit
    pool = by_type.get(plot_type) or []
    for item in pool:
        key = f"{item['plot_type']}:{item['data_dir']}"
        if key in used:
            continue
        used.add(key)
        return item
    return pool[0] if pool else None


def match_figures(
    plan: dict[str, Any],
    inventory: dict[str, Any],
    *,
    figure_mode: str = "plan",
    producer_facts=None,
) -> list[dict[str, Any]]:
    """把计划中的图与 B 可渲染条目对齐。

    新增：自动推断图件契约（core_conclusion, panel_role, results_question）。
    """
    if producer_facts is None:
        producer_facts = supervised_producer_facts(inventory)
    from agent_c.compat.plot_contract import bound_supervised_producer, normalize_visualization_method_identities
    plan = normalize_visualization_method_identities(plan, producer_facts=producer_facts)
    plottable = list(inventory.get("plottable") or [])
    # The generic SIMCA permutation filename is registered as a legacy OPLS
    # alias. Do not supplement a phantom model after actual producer resolution.
    observed = {fact["producer_dir"]: fact["methods"][0] for fact in producer_facts
                if fact.get("status") == "observed" and len(fact.get("methods") or []) == 1}
    plottable = [item for item in plottable if not (
        item.get("plot_type") in {"oplsda", "plsda", "oplsda_permutation", "plsda_permutation"}
        and (method := observed.get(str(Path(item["data_dir"]).resolve())))
        and item["plot_type"].removesuffix("_permutation") != method)]
    # The generic SIMCA permutation filename is registered as a legacy OPLS
    # alias. Do not supplement a phantom model after actual producer resolution.
    observed = {fact["producer_dir"]: fact["methods"][0] for fact in producer_facts
                if fact.get("status") == "observed" and len(fact.get("methods") or []) == 1}
    def _model_kind(plot_type: str) -> str:
        return plot_type.removesuffix("_permutation").removesuffix("_model_metrics")

    plottable = [item for item in plottable if not (
        item.get("plot_type") in _SUPERVISED_PLOT_TYPES
        and (method := observed.get(str(Path(item["data_dir"]).resolve())))
        and _model_kind(str(item["plot_type"])) != method)]
    by_type: dict[str, list[dict]] = {}
    for item in plottable:
        by_type.setdefault(str(item.get("plot_type")), []).append(item)
    file_index = _inventory_file_names(inventory)

    used: set[str] = set()
    jobs: list[dict[str, Any]] = []
    planned = list(plan.get("required_visualization") or [])
    mode = (figure_mode or "plan").strip().lower()
    if mode not in {"plan", "available", "plan_then_available"}:
        mode = "plan"
    if mode == "plan" and not planned:
        mode = "available"

    def _take(plot_type: str, source_files: list[str] | None = None) -> dict | None:
        return _pick_plottable(
            plot_type,
            by_type=by_type,
            file_index=file_index,
            source_files=source_files or [],
            used=used,
        )

    if mode in {"plan", "plan_then_available"}:
        for fig in planned:
            plot_type = str(fig.get("plot_type") or "")
            source_files = [str(f) for f in (fig.get("source_files") or []) if f]
            job = {
                "figure_id": fig.get("figure_id") or "",
                "title": fig.get("title") or fig.get("theme") or plot_type,
                "plot_type": plot_type,
                "stem": fig.get("stem") or "",
                "theme": fig.get("theme") or "",
                "logic": fig.get("logic") or "",
                "purpose": fig.get("purpose") or "",
                "expected_observation": fig.get("expected_observation") or "",
                "source_step": fig.get("source_step") or 0,
                "reference_panel": fig.get("reference_panel") or "",
                "source_files": source_files,
                "panels": fig.get("panels") or [],
                "plot_config_hint": fig.get("plot_config_hint") or {},
                "source": "plan",
            }
            skip = (inventory.get("scientific_view_skips") or {}).get(job["figure_id"])
            if skip:
                jobs.append({**job, **skip, "status": "not_applicable"})
                continue
            bound_dir = None
            if supervised_view_intent_for_figure(fig):
                fact = bound_supervised_producer(fig, producer_facts)
                if fact["status"] != "observed":
                    job.update(status="missing_data", missing_reason=fact.get("reason", "supervised method unknown"))
                    jobs.append(job)
                    continue
                bound_dir = fact["producer_dir"]
            artifact = str(fig.get("source_artifact") or job["plot_config_hint"].get("source_artifact") or "")
            records = (inventory.get("artifact_manifest") or {}).get("artifacts", [])
            recorded_dirs = {str(Path(r["output_dir"]).resolve()) for r in records
                             if r.get("output_dir")}
            source_step = job["source_step"]
            authoritative = inventory.get("artifact_manifest") is not None and bool(artifact or source_step)
            allowed_dirs = None
            if authoritative:
                if artifact:
                    records = [r for r in records if r.get("logical_name") == artifact]
                if source_step:
                    records = [r for r in records
                               if len(parts := str(r.get("producer_stage") or "").split(":")) >= 2
                               and parts[1] == str(source_step)]
                allowed_dirs = {str(Path(r["output_dir"]).resolve()) for r in records
                                if r.get("output_dir")}
            candidates = [p for p in by_type.get(plot_type, [])
                          if (allowed_dirs is None or str(Path(p["data_dir"]).resolve()) in allowed_dirs)
                          and (bound_dir is None or str(Path(p["data_dir"]).resolve()) == bound_dir)]
            # Aliases may name the same physical producer; they are not distinct models.
            candidates = list({str(Path(p["data_dir"]).resolve()): p for p in candidates}.values())
            hit = candidates[0] if len(candidates) == 1 else None
            prepared = [p for p in by_type.get(plot_type, []) if p.get("figure_id") == job["figure_id"]]
            if len(prepared) == 1:
                prepared_hit = prepared[0]
                compatible = allowed_dirs is None
                if allowed_dirs is not None:
                    audit_path = Path(prepared_hit["data_dir"]) / "data_audit.json"
                    try:
                        audit = json.loads(audit_path.read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        audit = {}
                    anchor_keys = ("selection_file", "input", "nodes_file")
                    if plot_type in {"annotated_network", "chemical_class_bar"}:
                        anchor_keys += ("annotation_file",)
                    source_keys = (*anchor_keys, "annotation_file", "vip_file")
                    sources = [audit[key] for key in dict.fromkeys(source_keys) if audit.get(key)]
                    anchors = [audit[key] for key in anchor_keys if audit.get(key)]
                    compatible = bool(anchors) and all(isinstance(source, str) for source in sources)
                    if compatible:
                        source_dirs = {str(Path(source).resolve().parent) for source in sources}
                        anchor_dirs = {str(Path(source).resolve().parent) for source in anchors}
                        # Derived plots can combine current network, annotation
                        # and statistics producers. Keep the declared primary
                        # anchor, and reject any unrecorded secondary source.
                        compatible = bool(anchor_dirs & allowed_dirs) and source_dirs <= recorded_dirs
                if compatible:
                    hit = prepared_hit
                    source_files = []  # The audited prepared view binds its own files.
            if hit and source_files and any(
                not (Path(hit["data_dir"]) / Path(source).name).is_file()
                for source in source_files if str(source).endswith(".csv")
            ):
                hit = None
            if hit:
                used.add(f"{hit['plot_type']}:{hit['data_dir']}")
            if hit:
                job.update(
                    {
                        "data_dir": hit["data_dir"],
                        "data_files": hit["data_files"],
                        "existing_png": hit.get("existing_png"),
                        "stem": hit.get("stem") or job["stem"],
                        "status": "ready",
                    }
                )
            else:
                job["status"] = "missing_data" if plot_type else "unsupported"
                if authoritative and not allowed_dirs:
                    job["missing_reason"] = (
                        f"方案需要 {plot_type}，但 source_step={source_step or '未指定'} 与 "
                        f"source_artifact={artifact or '未指定'} 未匹配同一已记录 producer"
                    )
                elif plot_type and candidates:
                    # 数据存在但分布在多个工具目录（同一逻辑表的副本），上游规则不猜
                    job["missing_reason"] = (
                        f"方案需要 {plot_type}，但结果目录有 {len(candidates)} 处候选数据"
                        f"（{'；'.join(str(c['data_dir']) for c in candidates)}），无法唯一确定"
                    )
                else:
                    job["missing_reason"] = (
                        f"方案需要 {plot_type or '未识别图型'}"
                        + (f"（Step {job.get('source_step')} 预期 {', '.join(source_files)}）" if source_files else "")
                        + "，但结果目录没有对应数据文件"
                        if plot_type
                        else "方案未给出可映射的 plot_type"
                    )
            preparation_error = (inventory.get("scientific_view_errors") or {}).get(job["figure_id"])
            if preparation_error:
                job["missing_reason"] = preparation_error
            jobs.append(job)

    # A prepared scientific network view is the canonical consumer for the
    # same producer. Do not append the raw fbmn_* directory as a second job.
    bound_network_sources: set[str] = set()
    network_plot_types = {"annotated_network", "chemical_class_bar"}
    for job in jobs:
        if job.get("plot_type") not in network_plot_types:
            continue
        data_dir = job.get("data_dir")
        if not data_dir:
            continue
        audit_path = Path(data_dir) / "data_audit.json"
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for key in ("nodes_file", "edges_file", "layout_file"):
            source = audit.get(key)
            if source:
                bound_network_sources.add(str(Path(source).resolve().parent))

    # Also bind the original producer directory for planned network views.
    for job in jobs:
        if job.get("plot_type") not in network_plot_types or not job.get("source_step"):
            continue
        for record in (inventory.get("artifact_manifest") or {}).get("artifacts", []):
            stage = str(record.get("producer_stage") or "").split(":")
            if (len(stage) < 2 or stage[1] != str(job["source_step"])
                    or not record.get("output_dir")):
                continue
            bound_network_sources.add(str(Path(record["output_dir"]).resolve()))

    if mode in {"available", "plan_then_available"}:
        for item in plottable:
            key = f"{item['plot_type']}:{item['data_dir']}"
            if key in used:
                continue
            if item.get("plot_type") in {"annotated_network", "chemical_class_bar"}:
                item_dir = str(Path(item["data_dir"]).resolve())
                if item_dir in bound_network_sources:
                    continue
            used.add(key)
            jobs.append(
                {
                    "figure_id": f"Figure {len(jobs) + 1}",
                    "title": item.get("title") or item["stem"],
                    "plot_type": item["plot_type"],
                    "stem": item["stem"],
                    "theme": "",
                    "logic": "",
                    "purpose": "方案未点名；因结果中已有数据而补出",
                    "expected_observation": "",
                    "panels": [],
                    "plot_config_hint": {},
                    "data_dir": item["data_dir"],
                    "data_files": item["data_files"],
                    "existing_png": item.get("existing_png"),
                    "status": "ready",
                    "source": "available",
                }
            )

    # 补充契约信息（推断缺失的 core_conclusion, panel_role, results_question）
    jobs = enrich_all_figures_contract(jobs, plan)

    return jobs


def extract_figure_facts(plot_type: str, data_dir: str | Path) -> list[str]:
    """只从结果文件计数，不编造显著性结论。"""
    facts: list[str] = []
    root = Path(data_dir)
    try:
        import pandas as pd
    except ImportError:
        return facts

    spec = get_plot_spec(plot_type)
    if not spec:
        return facts
    try:
        if plot_type in {"pca", "plsda", "oplsda"}:
            path = resolve_plot_data_file(root, spec.data_files[0])
            if path is not None:
                n = len(pd.read_csv(path))
                facts.append(f"得分数 {n} 行")
        elif plot_type == "volcano":
            path = root / spec.data_files[0]
            if path.is_file():
                df = pd.read_csv(path)
                facts.append(f"火山表 {len(df)} 行")
                if "Significant" in df.columns:
                    n_sig = int(df["Significant"].fillna(False).astype(bool).sum())
                    facts.append(f"Significant=True {n_sig} 行")
        elif plot_type in {"kegg_bubble", "kegg_dotplot", "kegg_barplot"}:
            path = root / spec.data_files[0]
            if path.is_file():
                facts.append(f"富集表 {len(pd.read_csv(path))} 行")
        elif plot_type == "network_topology":
            path = root / spec.data_files[0]
            if path.is_file():
                facts.append(f"布局表 {len(pd.read_csv(path))} 个节点")
        elif plot_type == "vip_bar":
            path = root / spec.data_files[0]
            if path.is_file():
                facts.append(f"VIP 表 {len(pd.read_csv(path))} 行")
        elif plot_type in {"oplsda_model_metrics", "plsda_model_metrics"}:
            base = "oplsda" if plot_type == "oplsda_model_metrics" else "plsda"
            metrics, _sources = _score_model_metrics(
                root, base, include_permutation_rmsee=False)
            if metrics:
                rendered = "、".join(f"{key}={value:.4g}" for key, value in metrics.items())
                facts.append(f"报告模型指标 {len(metrics)} 项：{rendered}")
            facts.append("仅显示生产者实际提供的指标；未提供的指标不补造，也不推断过拟合或预测可靠性。")
        elif plot_type in {"pcatest_global", "pcatest_axes"}:
            path = root / spec.data_files[0]
            if path.is_file():
                frame = pd.read_csv(path)
                facts.append(f"PCAtest 结构检验表 {len(frame)} 行")
                p_columns = [c for c in frame.columns
                             if str(c).strip().casefold() in
                             {"p_value", "pvalue", "p", "p.value", "permutation_p", "perm_p",
                              "p_perm", "permutation_p_value"}]
                if p_columns:
                    p = pd.to_numeric(frame[p_columns[0]], errors="coerce")
                    reported = int(p.notna().sum())
                    zero_n = int((p == 0).sum())
                    facts.append(f"报告 p 值 {reported} 行（其中 {zero_n} 行 p=0；"
                                 "p=0 表示置换分布中无超越，保留为 0，不改写成有限 p）")
                facts.append("PCAtest 检验多变量结构，不检验组间差异，也不产生激活/抑制方向。")
        elif plot_type == "fella_subnetwork":
            path = root / "pathway_analysis_fella_audit.json"
            if path.is_file():
                subnetwork = (json.loads(path.read_text(encoding="utf-8")).get("display") or {}).get("subnetwork") or {}
                facts.append(f"FELLA 官方结果子网络状态 {subnetwork.get('status')}："
                             f"{subnetwork.get('n_nodes')} 个节点、{subnetwork.get('n_edges')} 条边。")
                facts.append("边表示 KEGG 知识传播关系，不是 MS/MS 谱相似边；p-score 不是 BH-FDR，也不提供激活/抑制方向。")
        elif plot_type == "fella_pathway_ranking":
            path = root / spec.data_files[0]
            if path.is_file():
                frame = pd.read_csv(path)
                node_type = frame.get("node_type")
                if node_type is not None:
                    counts = node_type.astype(str).str.strip().str.casefold().value_counts()
                    pathway_n = int(counts.get("pathway", 0) + counts.get("pathways", 0))
                    other = len(frame) - pathway_n
                    facts.append(f"FELLA 结果表 {len(frame)} 行：pathway {pathway_n} 个，"
                                 f"module/enzyme/reaction 等其它节点 {other} 个")
                else:
                    facts.append(f"FELLA 结果表 {len(frame)} 行；缺少 node_type，不能把全部行称为通路")
                facts.append("FELLA p_score 不是 BH-FDR；结果不提供激活/抑制方向。")
        elif plot_type == "plsda_permutation":
            path = root / "plsda_permutation.csv"
            if path.is_file():
                facts.append(f"实际标签置换 {len(pd.read_csv(path))} 次；横轴为置换序号，"
                             "不是响应相关性；本图不估计SIMCA回归截距，也不能单独证明不存在过拟合")
        elif plot_type == "oplsda_permutation":
            path = root / spec.data_files[0]
            if path.is_file():
                facts.append(f"真实 R/ropls OPLS-DA 置换表 {len(pd.read_csv(path))} 行；"
                             "首行为原模型，其余为置换模型；横轴为响应相似度 sim，"
                             "不是置换序号；未估计回归截距，不能单独证明不存在过拟合")
    except Exception:
        return facts
    return facts


def _quality_note(job: dict[str, Any], zh: bool) -> str:
    """把质量门判定写入图注：缺 PDF/依赖记 unverified，不冒充 PASS。"""
    quality = job.get("quality") if isinstance(job.get("quality"), dict) else {}
    collision = quality.get("collision") if isinstance(quality.get("collision"), dict) else {}
    panel = quality.get("panel_alignment") if isinstance(quality.get("panel_alignment"), dict) else {}
    parts: list[str] = []
    pdf_ready = bool(quality.get("pdf"))
    col_status = str(collision.get("status") or "")
    if col_status in {"unverified", "error", "skipped"}:
        label = "unverified" if col_status == "unverified" else col_status
        parts.append(("PDF 质量检查：" if zh else "PDF QA: ") + label
                     + ("（" if zh else " (") + str(collision.get("reason") or "PDF/dependency unavailable")
                     + ("）" if zh else ")"))
    else:
        verdict = str(collision.get("verdict") or "UNKNOWN")
        parts.append(("PDF 碰撞检查：" if zh else "PDF collision QA: ")
                     + f"{verdict} (fail={collision.get('fail_count', 0)}, warn={collision.get('warn_count', 0)})")
    panel_verdict = str(panel.get("verdict") or "")
    if panel_verdict:
        parts.append(("面板几何：" if zh else "Panel geometry: ") + panel_verdict)
    if not pdf_ready:
        parts.append("final PDF 缺失，矢量可审查性未验证。" if zh else "final PDF missing; vector review unverified.")
    return "；".join(parts)


def _build_caption(job: dict[str, Any], facts: list[str], language: str) -> str:
    """生成图注，增加契约信息（核心结论优先）。"""
    fig_id = job.get("figure_id") or "Figure"
    title = pl.title_for(job.get("plot_type"), job.get("title") or job.get("plot_type") or "", language)
    zh = (language or "zh").lower().startswith("zh")
    fig_label = pl.figure_label(fig_id, language)
    if job.get("plot_type") == "pca" and job.get("data_dir"):
        audit_path = Path(job["data_dir"]) / "method_audit.json"
        try:
            method = json.loads(audit_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            method = {}
        backend = method.get("pca_backend") if isinstance(method, dict) else None
        if isinstance(backend, str) and backend.strip().casefold() not in {"", "unknown", "unavailable", "unverified", "none"}:
            job["caption_audit"] = {
                "source_status": "observed", "source": str(audit_path),
                "source_sha256": hashlib.sha256(audit_path.read_bytes()).hexdigest(),
                "pca_backend": backend,
                "pca_sample_scope": method.get("pca_sample_scope", "unknown"),
                "transform_method": method.get("transform_method", "unknown"),
                "scale_method": method.get("scale_method", "unknown"),
                "unverified_plan_intent": (job.get("caption_audit") or {}).get("unverified_plan_intent") or {key: job.get(key) for key in (
                    "core_conclusion", "theme", "purpose", "logic", "panels", "expected_observation") if job.get(key)},
            }
            scope = method.get("pca_sample_scope", "unknown")
            transform, scale = method.get("transform_method", "unknown"), method.get("scale_method", "unknown")
            independent = backend == "R stats::prcomp"
            theme = (("同一统计输入上的独立无监督PCA" if independent else "实际无监督PCA")
                     + f"；实际后端：{backend}；样本范围={scope}；输入变换={transform}；缩放={scale}。"
                     if zh else ("Independent unsupervised PCA on the same statistical input" if independent else "Observed unsupervised PCA")
                     + f"; backend={backend}; sample scope={scope}; transform={transform}; scale={scale}.")
            # A's purpose and expected patterns are retained as unverified
            # intent in the audit, never published as observed method facts.
            job.update({"core_conclusion": "", "theme": theme,
                   "purpose": ("描述样本结构；组轮廓是描述性的，不是组间显著性检验。" if zh else
                               "Describe sample structure; group contours are descriptive, not significance tests."),
                   "logic": "", "panels": [], "expected_observation": ""})
            title = pl.title_for("pca", "", language)

    # 第一段：核心结论（新增）
    parts = []
    core_conclusion = job.get("core_conclusion", "")
    if core_conclusion and core_conclusion != "（未指定核心结论）":
        parts.append(f"**{fig_label}.** {core_conclusion}")
    else:
        parts.append(f"**{fig_label}.** {title}".strip())

    # 证据角色（新增）
    panel_role = job.get("panel_role", "")
    if panel_role:
        from agent_c.contract_inference import _translate_role
        role_text = _translate_role(panel_role, zh=zh)
        parts.append(("证据角色：" if zh else "Evidence role: ") + role_text)

    # 原有字段
    if job.get("source_step"):
        parts.append(("来源步骤：" if zh else "Source step: ") + f"Step {job['source_step']}")
    if job.get("theme"):
        parts.append(("总体主题：" if zh else "Theme: ") + str(job["theme"]))
    if job.get("purpose"):
        parts.append(("目的：" if zh else "Purpose: ") + str(job["purpose"]))
    if job.get("logic"):
        parts.append(("逻辑链：" if zh else "Logic: ") + str(job["logic"]))
    panels = job.get("panels") or []
    if panels and isinstance(panels[0], dict):
        p0 = panels[0]
        if p0.get("design"):
            parts.append(("设计：" if zh else "Design: ") + str(p0["design"]))
        if p0.get("rationale"):
            parts.append(("存在理由：" if zh else "Rationale: ") + str(p0["rationale"]))
    if job.get("expected_observation"):
        parts.append(("方案预期观察：" if zh else "Planned observation: ") + str(job["expected_observation"]))
    # Prefer the files actually bound by inventory over planned source names.
    bound = job.get("data_files") or {}
    paths = bound.values() if isinstance(bound, dict) else []
    sources = list(dict.fromkeys(Path(str(path)).name for path in paths
                                if path and Path(str(path)).is_file()))
    if sources:
        parts.append(("文件来源：" if zh else "Source files: ") + ", ".join(sources))
    elif job.get("source_files"):
        planned = [Path(str(path)).name for path in job["source_files"] if path]
        parts.append(("方案数据文件（实际来源待核验）：" if zh else
                      "Planned data files (actual source unverified): ") + ", ".join(planned))
    if job.get("plot_type") in {"volcano", "vip_bar"}:
        from agent_c.report_execution_facts import figure_execution_facts, execution_sentence

        execution = figure_execution_facts(job)
        parts.append(("统计方法与阈值：" if zh else "Statistical methods and thresholds: ")
                     + execution_sentence(execution, zh=zh))
    if facts:
        parts.append(("结果文件事实：" if zh else "File facts: ") + "；".join(facts))
    if job.get("style_note"):
        parts.append(str(job["style_note"]))
    quality_note = _quality_note(job, zh)
    if quality_note:
        parts.append(quality_note)
    parts.append(
        ("图注只陈述方案要求与文件计数，不把预期观察当成已证实结论。" if zh else "Caption states the plan and file counts only.")
    )
    return "\n".join(parts)


def _color_keys_for_job(
    plot_type: str,
    data_dir: Path,
    metadata_csv: str | Path | None,
) -> list[str]:
    """首次出图的 palette 键（分组名/语义色键），失败时返回空表示用默认色序。"""
    from agent_c.plotting.render_png import _color_keys_for_plot

    upload = Path(metadata_csv) if metadata_csv else data_dir
    try:
        if plot_type == "pca" and metadata_csv:
            from agent_c.plotting.plot_renderer import load_scores_and_groups

            source = resolve_plot_data_file(data_dir, "pca_scores.csv")
            if source is not None and source.name == "scores.csv":
                _, groups, _, _ = load_scores_and_groups(source, metadata_csv)
                return list(dict.fromkeys(str(group) for group in groups))
        return _color_keys_for_plot(plot_type, data_dir, upload)
    except Exception:
        return []


def _current_pca_spec(source: Path, metadata_csv, config: dict[str, Any]) -> dict[str, Any]:
    """Adapt current producer scores in memory to the existing shared score renderer."""
    from agent_c.plotting.plot_renderer import load_scores_and_groups, score_component_indices
    from agent_c.plotting.plot_theme import resolve_score_style

    scores, groups, samples, axes = load_scores_and_groups(source, metadata_csv, plot_config=config)
    x, y = score_component_indices(scores, config)
    style = resolve_score_style(config, plot_type="pca")
    variance_source = source.parent / "result_explained_variance.csv"
    ratios = None
    variance_evidence = {}
    if variance_source.is_file():
        import pandas as pd

        variance = pd.read_csv(variance_source)
        # Only this explicitly fractional producer field is evidence for PC ratios.
        # Eigenvalues and cumulative ratios cannot supply per-component percentages.
        if {"component", "explained_variance_ratio"} <= set(variance.columns):
            if variance["component"].duplicated().any():
                raise ValueError("PCA explained variance contains duplicate components")
            values = pd.to_numeric(variance["explained_variance_ratio"], errors="raise")
            if any(not math.isfinite(value) or not 0 <= value <= 1 for value in values):
                raise ValueError("PCA explained_variance_ratio must contain finite fractions in [0, 1]")
            by_component = dict(zip(variance["component"], values))
            ratios = [by_component.get(axis) for axis in axes]
            axes = [f"{axis} ({ratio * 100:.2f}%)" if ratio is not None else axis
                    for axis, ratio in zip(axes, ratios)]
            axes_config = config.setdefault("axes", {})
            for key, index in (("x_title", x), ("y_title", y)):
                if not axes_config.get(key):
                    axes_config[key] = axes[index]
            variance_evidence = {
                "explained_variance_source": str(variance_source.resolve()),
                "explained_variance_sha256": hashlib.sha256(variance_source.read_bytes()).hexdigest(),
            }
    return {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "title": config.get("title", "PCA"),
        "data": {"values": [{"x": float(row[x]), "y": float(row[y]), "group": str(group), "sample": sample}
                            for row, group, sample in zip(scores, groups, samples)]},
        "mark": {"type": "point", "tooltip": True},
        "encoding": {
            "x": {"field": "x", "type": "quantitative", "title": axes[x]},
            "y": {"field": "y", "type": "quantitative", "title": axes[y]},
            "color": {"field": "group", "type": config.get("color_type", "nominal")},
        },
        "usermeta": {
            "plot_type": "pca", "axis_names": [axes[x], axes[y]], "score_style": style,
            "score_source": str(source.resolve()),
            "score_source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
            **variance_evidence,
            "score_render": {"plot_type": "pca", "style": style, "scores": scores.tolist(),
                             "groups": [str(group) for group in groups], "samples": samples,
                             "axis_names": axes, "metadata_csv": str(metadata_csv), "ratios": ratios},
        },
    }


# --------------------------------------------------------------------------- generic heatmap_vip adapter

# The generic ``heatmap_vip`` plot keeps the historical single-figure contract. Squeezing a
# large full selection into one axes (the reported 1925-row case) produces unreadable labels
# and thousands of collisions. ``scientific_plots`` already provides readable row pagination
# and sample-column pitch. Nonempty selections share that audited renderer at every size,
# keeping the supplied rows/values unless a different selection is explicitly requested.
# Verified zero-selection panels retain the existing empty contract, and
# nothing here reselects rows, hides labels, applies another transform or disables QA.
_HEATMAP_VIP_PAGE_ROWS = 60  # mirrors scientific_plots._DEFAULT_HEATMAP_PAGE_ROWS
_HEATMAP_VIP_GROUP_COLUMNS = ("ActualGroup", "OriginalGroup", "Group")
_HEATMAP_VIP_SAMPLE_COLUMNS = ("Sample", "sample", "SampleID", "sample_id")


def _as_bool_flag(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().casefold() not in {"", "false", "0", "no", "off"}
    return bool(value)


def _safe_slug(text: Any, fallback: str = "heatmap_vip") -> str:
    slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in str(text)).strip("_")
    return slug or fallback


def _heatmap_vip_should_paginate(frame: Any) -> bool:
    """Large full selections use scientific pagination; small/zero keep the legacy contract."""
    try:
        return int(len(frame)) > _HEATMAP_VIP_PAGE_ROWS
    except TypeError:
        return False


def _heatmap_vip_sample_groups(
    sample_columns: list[str], metadata_csv: str | Path | None
) -> tuple[dict[str, str], dict[str, Any]]:
    """Map the current matrix sample columns to metadata group labels; never guess roles."""
    groups = {str(sample): "" for sample in sample_columns}
    info: dict[str, Any] = {
        "metadata_csv": str(metadata_csv) if metadata_csv else None,
        "sample_column": None,
        "group_column": None,
        "n_matrix_samples": len(sample_columns),
        "n_mapped": 0,
        "missing_samples": [],
    }
    if metadata_csv:
        meta = None
        try:
            import pandas as pd

            meta = pd.read_csv(metadata_csv, dtype=str).fillna("")
        except Exception as exc:
            info["error"] = f"metadata could not be read: {exc}"
        if meta is not None:
            sample_col = next((c for c in _HEATMAP_VIP_SAMPLE_COLUMNS if c in meta.columns), None)
            group_col = next((c for c in _HEATMAP_VIP_GROUP_COLUMNS if c in meta.columns), None)
            info["sample_column"] = sample_col
            info["group_column"] = group_col
            if sample_col and group_col:
                if meta[sample_col].duplicated().any():
                    raise ValueError("Heatmap metadata contains duplicate sample IDs")
                mapping = {
                    str(rec[sample_col]): str(rec[group_col]) for rec in meta.to_dict("records")
                }
                for sample in sample_columns:
                    groups[str(sample)] = mapping.get(str(sample), "")
    missing = [str(sample) for sample in sample_columns if not groups[str(sample)]]
    info["n_mapped"] = len(sample_columns) - len(missing)
    info["missing_samples"] = missing
    return groups, info


def _build_heatmap_vip_view(
    frame: Any,
    view_dir: Path,
    *,
    source_file: str,
    metadata_csv: str | Path | None = None,
) -> dict[str, Any]:
    """Write the local annotated_heatmap view from the exact loaded matrix.

    Only display-contract files are produced: the abundance matrix keeps the loaded feature
    IDs/values/order, and every feature is explicitly left unannotated (no compound name, no
    invented VIP, candidate_count=0). Sample groups come from the current metadata rows.
    """
    import hashlib

    import pandas as pd

    view_dir = Path(view_dir)
    view_dir.mkdir(parents=True, exist_ok=True)
    feature_ids = [str(value) for value in frame.index]
    sample_columns = [str(value) for value in frame.columns]

    abundance = frame.copy()
    abundance.index = pd.Index(feature_ids, name="feature_id")
    abundance.columns = sample_columns
    abundance_path = view_dir / "annotated_abundance.csv"
    abundance.to_csv(abundance_path)

    annotations = pd.DataFrame(
        {
            "feature_id": feature_ids,
            "compound_name": [""] * len(feature_ids),
            "VIP": [""] * len(feature_ids),
            "annotation_source": ["unannotated feature"] * len(feature_ids),
            "candidate_count": [0] * len(feature_ids),
            "annotation_status": ["unannotated"] * len(feature_ids),
        }
    )
    # Attach measured VIPs from this exact producer for an explicit TopN display;
    # this is a join, never a VIP threshold or a new feature selection.
    vip_source = {}
    if frame.attrs.get("producer_dir"):
        vip_path = Path(frame.attrs["producer_dir"]) / "vip_scores.csv"
        if vip_path.is_file():
            vip = pd.read_csv(vip_path, dtype=str)
            id_column = next((c for c in ("feature_id", "Feature") if c in vip), None)
            if id_column and "VIP" in vip and not vip[id_column].duplicated().any():
                mapping = dict(zip(vip[id_column], pd.to_numeric(vip["VIP"], errors="coerce")))
                annotations["VIP"] = annotations["feature_id"].map(mapping)
                vip_source = {"path": str(vip_path), "sha256": hashlib.sha256(vip_path.read_bytes()).hexdigest()}
    annotations.to_csv(view_dir / "feature_annotations.csv", index=False)

    groups, group_info = _heatmap_vip_sample_groups(sample_columns, metadata_csv)
    if metadata_csv and group_info["missing_samples"]:
        raise ValueError("Heatmap metadata does not bind every matrix sample: "
                         + ", ".join(group_info["missing_samples"][:5]))
    samples = pd.DataFrame(
        {"Sample": sample_columns, "Group": [groups[sample] for sample in sample_columns]}
    )
    if metadata_csv:
        metadata = pd.read_csv(metadata_csv, dtype=str).fillna("").set_index(group_info["sample_column"])
        for column in ("SampleType", "Role", "is_qc", "OriginalGroup", "AnalysisGroup"):
            if column in metadata and column not in samples:
                samples[column] = metadata.loc[sample_columns, column].to_numpy()
    samples.to_csv(view_dir / "sample_annotations.csv", index=False)

    data_audit = {
        "plot_type": "heatmap_vip",
        "source_file": source_file,
        "selection": "joint" if source_file == "heatmap_differential_matrix.csv" else "vip_display_source",
        "features": len(feature_ids),
        "selected_ids": len(feature_ids),
        "n_samples": len(sample_columns),
        "sample_ids": sample_columns,
        "display_source": frame.attrs.get("display_source", "as_provided"),
        "producer_dir": frame.attrs.get("producer_dir"),
        "source_path": frame.attrs.get("source_path"),
        "source_sha256": frame.attrs.get("source_sha256"),
        "producer_transform": frame.attrs.get("producer_transform", "unknown"),
        "vip_source": vip_source or None,
        "annotation_scope": "all_selected",
        "annotation_evidence_status": "unavailable",
        "transform": frame.attrs.get("display_transform", "none"),
        "row_scale": frame.attrs.get("display_row_scale", "none"),
        "row_scale_definition": frame.attrs.get("display_row_scale_definition"),
        "value_transform": frame.attrs.get("display_transform", "none"),
        "transformations": ([f"{frame.attrs['display_transform']}: canonical unscaled abundance; ranked identities preserved"]
                            if frame.attrs.get("display_reconstruction") else
                            ["none: no additional value transform on the provided heatmap matrix"])
                           + ([frame.attrs["display_row_scale_definition"]]
                              if frame.attrs.get("display_row_scale_definition") else []),
        "notes": "Prepared view for the generic heatmap_vip plot; the legacy renderer reads the same matrix.",
        "limitations": [
            "Rows are features from the generic heatmap source; no compound name or VIP was inferred.",
        ],
    }
    data_audit.update(frame.attrs.get("display_reconstruction") or {})
    (view_dir / "data_audit.json").write_text(
        json.dumps(data_audit, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    values = frame.to_numpy(dtype=float)
    return {
        "adapter": "generic_heatmap_vip_to_annotated_heatmap_view",
        "source_file": source_file,
        "view_dir": str(view_dir),
        "inputs": [
            "annotated_abundance.csv",
            "feature_annotations.csv",
            "sample_annotations.csv",
            "data_audit.json",
        ],
        "n_features": len(feature_ids),
        "n_samples": len(sample_columns),
        "feature_ids": feature_ids,
        "sample_columns": sample_columns,
        "feature_ids_sha256": hashlib.sha256("\n".join(feature_ids).encode("utf-8")).hexdigest(),
        "matrix_sha256": hashlib.sha256(abundance_path.read_bytes()).hexdigest(),
        "matrix_value_range": [float(values.min()), float(values.max())],
        "value_transform": data_audit["value_transform"],
        "row_scale": data_audit["row_scale"],
        "display_source": data_audit["display_source"],
        "scope": "all_selected",
        "annotation_scope": "all_selected",
        "annotations": {
            "compound_name": "",
            "VIP": None,
            "annotation_source": "unannotated feature",
            "candidate_count": 0,
            "annotation_status": "unannotated",
            "fabricated": False,
        },
        "sample_annotations": group_info,
    }


def _summarize_heatmap_vip_page_quality(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate per-page PDF QA; a failing page is reported, never silently dropped."""
    audited = [rec for rec in records if str(rec.get("status")) == "completed"]
    unverified = [rec for rec in records if str(rec.get("status")) == "unverified"]
    errored = [rec for rec in records if str(rec.get("status")) == "error"]
    fail_pages = [rec.get("page") for rec in records if int(rec.get("fail_count") or 0) > 0]
    warn_pages = [
        rec.get("page")
        for rec in records
        if int(rec.get("warn_count") or 0) > 0 and int(rec.get("fail_count") or 0) == 0
    ]
    return {
        "n_pages": len(records),
        "n_audited": len(audited),
        "n_unverified": len(unverified),
        "n_error": len(errored),
        "fail_pages": fail_pages,
        "warn_pages": warn_pages,
        "total_fail": sum(int(rec.get("fail_count") or 0) for rec in records),
        "total_warn": sum(int(rec.get("warn_count") or 0) for rec in records),
        "all_pages_audited": bool(records) and len(audited) == len(records),
    }


def _heatmap_vip_scientific_config(
    item: dict[str, Any],
    *,
    hint: dict[str, Any],
    config: dict[str, Any],
    frame: Any,
) -> tuple[dict[str, Any], bool, bool]:
    """Build the annotated_heatmap config for a large generic heatmap_vip selection.

    Keeps the full selection (no ``display_top_n`` and no selection filter) and requests no
    additional value transform. Clustering flags default to off so the generic path is not
    silently changed; an explicit ``cluster_rows``/``cluster_columns`` request is preserved.
    No ``page_size`` is set so the renderer's readability default (60 rows/page) applies and the
    main output is explicitly titled page 1/N of the full selection.
    """
    requested = item.get("plot_config_hint") if isinstance(item.get("plot_config_hint"), dict) else {}
    hint = hint if isinstance(hint, dict) else {}
    cluster_rows = _as_bool_flag(
        requested.get("cluster_rows", hint.get("cluster_rows")), default=False
    )
    cluster_columns = _as_bool_flag(
        requested.get("cluster_columns", hint.get("cluster_columns")), default=False
    )
    sci_cfg: dict[str, Any] = {
        "title": item.get("title") or "VIP-selected features",
        "row_label": "feature_id",
        "annotation_scope": "all_selected",
        "sample_group_bar": True,
        "group_samples": False,
        "cluster_rows": cluster_rows,
        "cluster_columns": cluster_columns,
        "transform": "none",
        "row_scale": "none",
    }
    if isinstance(config.get("palette"), dict) and config.get("palette"):
        sci_cfg["palette"] = dict(config["palette"])
    value_label = frame.attrs.get("value_label") if hasattr(frame, "attrs") else None
    if value_label and frame.attrs.get("display_row_scale") != "zscore":
        sci_cfg["colorbar_label"] = str(value_label)
    return sci_cfg, cluster_rows, cluster_columns


def _adapt_heatmap_vip_to_scientific(
    item: dict[str, Any],
    *,
    data_dir: Path,
    png_path: Path,
    config: dict[str, Any],
    hint: dict[str, Any],
    metadata_csv: str | Path | None,
    language: str = "zh",
    enable_quality_gates: bool = True,
) -> bool:
    """Render explicit scientific choices or a large generic selection through the shared renderer.

    Returns True when the job was rendered here; False retains the verified zero-selection
    legacy panel. Invalid numerical sources fail rather than fall back to an unaudited image.
    Explicit scientific choices are validated and never silently downgraded to legacy behavior.
    """
    import numpy as np

    from agent_c.plotting.volcano_data import load_heatmap_frame
    from agent_c.scientific_plots import render_scientific_plot

    hint = hint if isinstance(hint, dict) else {}
    requested = item.get("plot_config_hint") or {}
    scientific_keys = {"selection", "transform", "row_scale", "annotation_scope", "row_label",
                       "display_top_n", "page_size", "group_samples", "sample_group_bar",
                       "cluster_rows", "cluster_columns", "cluster_method"}
    # Display options do not request a different feature-selection population.
    explicit_science = ("selection" in requested or
                        requested.get("source_file") == "heatmap_differential_matrix.csv")
    slug = _safe_slug(item.get("figure_id") or item.get("stem") or "heatmap_vip")
    view_dir = Path(png_path).parent / "data_views" / slug
    if explicit_science:
        import pandas as pd
        from agent_c.scientific_plot_data import prepare_generic_heatmap_view

        outcome = prepare_generic_heatmap_view(
            {**item, "plot_config_hint": config}, data_dir, view_dir, metadata_csv)
        prepared_audit = outcome["audit"]
        frame = pd.read_csv(view_dir / "annotated_abundance.csv", index_col=0,
                            dtype={"feature_id": str})
        view_audit = {
            **prepared_audit, "adapter": "generic_heatmap_explicit_scientific_contract",
            "view_dir": str(view_dir), "feature_ids": list(frame.index.astype(str)),
            "n_features": len(frame), "n_samples": len(frame.columns),
        }
    else:
        frame = load_heatmap_frame(data_dir, config)
        if "transform" in requested:
            from agent_c.scientific_plot_data import rebuild_ranked_heatmap_display
            # Keep the saved Top-N population, not the separate VIP-threshold
            # selection. Rebuild only from this producer's canonical raw input.
            frame = rebuild_ranked_heatmap_display(frame, data_dir, requested["transform"])
        if requested.get("annotation_scope", "all_selected") != "all_selected":
            raise ValueError("Provided ranked heatmap has no evidence for annotated_only filtering")
        if requested.get("row_label", "feature_id") != "feature_id":
            raise ValueError("Provided ranked heatmap requires feature_id labels without annotation evidence")
        if "row_scale" in requested:
            from agent_c.scientific_plot_data import _apply_display
            source_attrs = dict(frame.attrs)
            display_audit = {}
            frame = _apply_display(frame.copy(), {"transform": "none", "row_scale": requested["row_scale"]},
                                   display_audit)
            frame.attrs.update(source_attrs)
            frame.attrs["display_row_scale"] = requested["row_scale"]
            frame.attrs["display_row_scale_definition"] = display_audit.get("row_scale_definition")
        # Even a short selection can contain hundreds of sample columns. All nonempty
        # generic heatmaps need the same readable, audited numerical consumer.
        if frame.empty:
            return False
    if int(frame.shape[1]) == 0:
        if explicit_science:
            raise ValueError("Scientific heatmap has no sample columns")
        return False
    if bool(frame.index.duplicated().any()) or bool(frame.columns.duplicated().any()):
        if explicit_science:
            raise ValueError("Scientific heatmap requires unique feature and sample IDs")
        raise ValueError("Scientific heatmap requires unique feature and sample IDs")
    try:
        finite = bool(np.isfinite(frame.to_numpy(dtype=float)).all())
    except (TypeError, ValueError):
        finite = False
    if not finite:
        if explicit_science:
            raise ValueError("Scientific heatmap requires finite numeric values")
        raise ValueError("Scientific heatmap requires finite numeric values")

    source_file = str((config or {}).get("source_file") or "heatmap_top_vip_matrix.csv")
    if not explicit_science:
        view_audit = _build_heatmap_vip_view(
            frame, view_dir, source_file=source_file, metadata_csv=metadata_csv
        )

    sci_cfg, cluster_rows, cluster_columns = _heatmap_vip_scientific_config(
        item, hint=hint, config=config, frame=frame
    )
    if not explicit_science:
        for key in ("display_top_n", "page_size", "group_samples", "sample_group_bar", "cluster_method"):
            if key in requested:
                sci_cfg[key] = requested[key]
        sci_cfg["row_scale"] = frame.attrs.get("display_row_scale", "none")
    if not metadata_csv:
        if requested.get("sample_group_bar") is True or requested.get("group_samples") is True:
            raise ValueError("Requested heatmap sample grouping requires metadata")
        sci_cfg["sample_group_bar"] = False
    if explicit_science:
        # Values have already been transformed/scaled exactly once by the shared data view.
        # The scientific renderer consumes that view and records its actual display choices.
        sci_cfg.update({key: value for key, value in config.items()
                        if key in scientific_keys or key in {"palette", "font_size", "figure_size"}})
        sci_cfg["group_samples"] = config.get("group_samples", True)
        sci_cfg["cluster_rows"] = config.get("cluster_rows", True)
        cluster_rows = sci_cfg["cluster_rows"]
        cluster_columns = sci_cfg.get("cluster_columns", False)
        sci_cfg.pop("colorbar_label", None)
        sci_cfg["transform"] = prepared_audit["transform"]
        sci_cfg["row_scale"] = prepared_audit["row_scale"]
    sci_cfg["language"] = pl.language_of(config)
    sci_cfg["title_requested"] = str(item.get("title") or "")
    from agent_c.plotting.plot_theme import plot_config_path_for_png
    Path(plot_config_path_for_png(png_path)).write_text(
        json.dumps(sci_cfg, ensure_ascii=False, indent=2), encoding="utf-8")

    # No page_size/display_top_n is passed: the renderer's readability default (60) applies for
    # selections above 60 rows, which also titles the main output as page 1/N of the full set.
    audit = render_scientific_plot("annotated_heatmap", view_dir, png_path, sci_cfg)
    semantic = audit.get("semantic_audit") or {}
    pagination = semantic.get("pagination") or {}
    pages = list(pagination.get("pages") or [])

    page_quality: list[dict[str, Any]] = []
    page_format_errors: list[dict[str, Any]] = []
    for page in pages:
        outputs = page.get("outputs") or {}
        for fmt in ("png", "svg", "pdf"):
            path = outputs.get(fmt)
            if not (path and Path(path).is_file()):
                page_format_errors.append({"page": page.get("page"), "format": fmt})
        if not enable_quality_gates:
            record = {
                "status": "unverified",
                "verdict": "NOT AUDITABLE",
                "reason": "quality gates disabled",
                "fail_count": 0,
                "warn_count": 0,
            }
        elif outputs.get("pdf") and Path(outputs["pdf"]).is_file():
            record = _run_collision_detection(
                Path(outputs["pdf"]),
                Path(outputs.get("png") or Path(outputs["pdf"]).with_suffix(".png")),
                write_overlay=False,
            )
        else:
            record = {
                "status": "unverified",
                "verdict": "NOT AUDITABLE",
                "reason": "page PDF not available",
                "fail_count": 0,
                "warn_count": 0,
            }
        page_quality.append({"page": page.get("page"), "n_rows": page.get("n_rows"), **record})
    page_qa = _summarize_heatmap_vip_page_quality(page_quality)

    feature_ids = list(view_audit["feature_ids"])
    union: set[str] = set()
    total_page_rows = 0
    for page in pages:
        ids = [str(value) for value in (page.get("feature_ids") or [])]
        total_page_rows += len(ids)
        union.update(ids)
    matrix_info = semantic.get("matrix") or {}
    row_label_mode = str(semantic.get("row_label_mode") or "")

    adapter_audit = {
        **view_audit,
        "renderer": "scientific_matplotlib",
        "render_plot_type": "annotated_heatmap",
        "job_plot_type": item.get("plot_type") or "heatmap_vip",
        "row_label_mode": row_label_mode,
        "page_size": pagination.get("page_size"),
        "page_size_source": pagination.get("page_size_source"),
        "auto_page_applied": pagination.get("auto_page_applied"),
        "requested_page_size": hint.get("page_size"),
        "cluster_rows_requested": cluster_rows,
        "cluster_columns_requested": cluster_columns,
        "main_title": semantic.get("title"),
        "main_page_feature_ids": list(pagination.get("main_page_feature_ids") or []),
        "pagination": {
            "n_pages": int(pagination.get("n_pages") or 0),
            "total_selected_rows": int(pagination.get("total_selected_rows") or 0),
            "main_page_rows": int(pagination.get("main_page_rows") or 0),
            "page_row_counts": [int(page.get("n_rows") or 0) for page in pages],
            "union_matches_all": union == set(feature_ids),
            "no_duplicate_rows": total_page_rows == len(union),
            "shared_color_limits": pagination.get("shared_color_limits"),
        },
        "page_qa": page_qa,
        "page_quality": page_quality,
        "page_format_errors": page_format_errors,
        "matrix": {
            "transform": matrix_info.get("transform"),
            "value_range": matrix_info.get("value_range"),
            "cmap": matrix_info.get("cmap"),
            "vmin": matrix_info.get("vmin"),
            "vmax": matrix_info.get("vmax"),
        },
        "annotations_fabricated": False,
        "formats": ["png", "svg", "pdf"],
    }
    (view_dir / "adapter_audit.json").write_text(
        json.dumps(adapter_audit, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )

    item["semantic_audit"] = audit
    item["adapter_audit"] = adapter_audit
    item["facts"] = list(audit.get("facts") or [])
    item["limitations"] = list(audit.get("limitations") or [])
    item["status"] = "rendered"
    item["renderer"] = "scientific_matplotlib"
    item["render_plot_type"] = "annotated_heatmap"
    item["quality"] = {
        "pdf": (audit.get("outputs") or {}).get("pdf"),
        "collision": audit.get("quality")
        or {"status": "unverified", "reason": "PDF QA unavailable"},
        "panel_alignment": semantic.get("panel_alignment"),
    }
    item["layout_manifest"] = semantic.get("layout_manifest")
    item["collision_audit"] = item["quality"]["collision"]
    item["page_quality"] = page_quality
    item["page_qa"] = page_qa

    # Persist the adapter audit beside the renderer result so the existing publication
    # discovery (report/manifest/audit files) can see it without a coordinator patch.
    audit["adapter_audit"] = adapter_audit
    semantic["adapter_audit"] = adapter_audit
    render_audit = Path((audit.get("outputs") or {}).get("render_audit") or "")
    if render_audit.is_file():
        try:
            payload = json.loads(render_audit.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                payload["adapter_audit"] = adapter_audit
                payload.setdefault("semantic_audit", {})["adapter_audit"] = adapter_audit
                render_audit.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8",
                )
        except (OSError, ValueError):
            pass

    if pages:
        item["facts"].append(
            f"Complete selection ({pagination.get('total_selected_rows')} rows) retained in "
            f"{pagination.get('n_pages')} page(s); main view contains "
            f"{pagination.get('main_page_rows')} rows."
        )
    if page_qa["n_audited"]:
        item["facts"].append(
            f"Per-page PDF collision QA ran on {page_qa['n_audited']}/{page_qa['n_pages']} page(s): "
            f"fail={page_qa['total_fail']}, warn={page_qa['total_warn']}."
        )
    if page_qa["fail_pages"]:
        item["limitations"].append(
            f"PDF collision QA reported FAIL on page(s) {page_qa['fail_pages']} "
            f"(fail_count={page_qa['total_fail']}); failing pages are retained and reported, not hidden."
        )
    if page_qa["n_unverified"]:
        item["limitations"].append(
            f"PDF collision QA could not audit {page_qa['n_unverified']} page(s); vector readability "
            "is unverified for those pages."
        )
    if page_format_errors:
        item["limitations"].append(f"Missing page output format(s): {page_format_errors[:5]}.")
    if sci_cfg.get("row_label") == "feature_id" and row_label_mode != "feature_id":
        item["limitations"].append(
            f"Row label mode {row_label_mode!r} is not feature_id; readable feature IDs were requested."
        )

    item["caption"] = _build_caption(item, item["facts"] + item["limitations"], language)
    return True


def render_jobs(
    jobs: list[dict[str, Any]],
    *,
    output_dir: Path,
    metadata_csv: str | Path | None,
    language: str = "zh",
    figure_language: str = "en",
    goal_text: str = "",
    project_root: Path | None = None,
    use_literature: bool = True,
    use_existing_when_available: bool = False,
    enable_quality_gates: bool = True,
    knowledge_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Render figures in English by default; ``language`` controls report captions."""
    figures_dir = Path(output_dir) / "figures"
    figures_dir.mkdir(parents=True, exist_ok=True)
    figure_language = pl.normalize_language(figure_language)
    rendered: list[dict[str, Any]] = []
    results_root = Path(output_dir).parent

    sticky_skill_ids: list[str] = []
    metadata_columns: list[str] = []
    if use_literature:
        from agent_c.plotting.literature_plot_knowledge import load_sticky_literature_skills

        sticky_skill_ids = load_sticky_literature_skills(results_root)
    if metadata_csv:
        try:
            from agent_c.plotting.metadata_csv import list_metadata_columns

            metadata_columns = [
                str(c["name"]) for c in list_metadata_columns(Path(metadata_csv))
            ]
        except Exception:
            metadata_columns = []

    # Resolve one original-group palette for this run; individual plot subsets must not re-index it.
    shared_group_palette = {}
    if metadata_csv:
        try:
            import pandas as pd

            from agent_c.plotting.plot_theme import DEFAULT_PALETTE, QC_NEUTRAL_COLOR
            meta_frame = pd.read_csv(metadata_csv, dtype=str).fillna("")
            if "Group" in meta_frame:
                role = meta_frame.get("SampleType", meta_frame.get("Role", pd.Series("sample", index=meta_frame.index)))
                controls = role.str.lower().isin(["qc", "blank", "pool", "solvent", "quality control"])
                if "is_qc" in meta_frame:
                    controls |= meta_frame["is_qc"].str.lower().isin(["true", "1", "yes"])
                groups = sorted(meta_frame.loc[~controls, "Group"].unique())
                shared_group_palette = {g: DEFAULT_PALETTE[i % len(DEFAULT_PALETTE)] for i, g in enumerate(groups)}
                shared_group_palette.update({g: QC_NEUTRAL_COLOR for g in meta_frame.loc[controls, "Group"].unique()})
        except (OSError, ValueError):
            pass
    (Path(output_dir) / "group_palette.json").write_text(
        json.dumps({"OriginalGroup": shared_group_palette}, ensure_ascii=False, indent=2), encoding="utf-8")

    for index, job in enumerate(jobs, start=1):
        item = dict(job)
        fig_id = str(item.get("figure_id") or f"Figure {index}")
        slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in fig_id).strip("_") or f"figure_{index}"
        stem = item.get("stem") or item.get("plot_type") or "plot"
        png_path = figures_dir / f"{slug}__{stem}.png"
        requested_output = str((item.get("plot_config_hint") or {}).get("output_file") or "")
        if requested_output:
            if "/" in requested_output or "\\" in requested_output or not requested_output.lower().endswith(".png"):
                raise ValueError("PlotSpec output_file must be a PNG filename without directories")
            png_path = figures_dir / requested_output
        if not png_path.resolve().is_relative_to(figures_dir.resolve()):
            raise ValueError("PlotSpec output_file must remain within the figure directory")
        item["png"] = str(png_path)
        item["svg"] = str(png_path.with_suffix(".svg"))
        item["facts"] = []
        item["caption"] = ""

        plot_type = str(item.get("plot_type") or "")
        # 部署版从绑定的生产者数据出图，不在渲染前复制 B 的旧 PNG。

        if item.get("status") != "ready":
            for output_key in ("png", "pdf", "svg"):
                item.pop(output_key, None)
            item["caption"] = _build_caption(item, [], language)
            rendered.append(item)
            continue

        plot_type = str(item.get("plot_type") or "")
        data_dir = Path(item["data_dir"])
        spec = get_plot_spec(plot_type)
        if not spec:
            item["status"] = "unsupported"
            item["missing_reason"] = f"C 侧尚未注册图类型: {plot_type}"
            item["caption"] = _build_caption(item, [], language)
            rendered.append(item)
            continue

        if plot_type in {"pca", "plsda", "oplsda"} and not metadata_csv:
            item["status"] = "missing_metadata"
            item["missing_reason"] = "样本得分图需要 metadata.csv 才能按样本着色"
            item["caption"] = _build_caption(item, [], language)
            rendered.append(item)
            continue

        if plot_type == "oplsda":
            import pandas as pd

            columns = pd.read_csv(data_dir / "oplsda_scores.csv", nrows=0).columns
            if "to1" not in columns:
                item["status"] = "not_applicable"
                item["missing_reason"] = "真实 OPLS 模型没有正交分量，预测/正交二维得分图不适用；未构造第二预测轴。"
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue

        if plot_type in {"pca", "plsda"}:
            from agent_c.plotting.plot_renderer import load_scores_and_groups

            scores, _, _, axes = load_scores_and_groups(
                (resolve_plot_data_file(data_dir, spec.data_files[0]) or data_dir / spec.data_files[0]), metadata_csv)
            if scores.shape[1] < 2:
                import hashlib

                score_source = (resolve_plot_data_file(data_dir, spec.data_files[0]) or data_dir / spec.data_files[0]).resolve()
                item["status"] = "not_applicable"
                item["missing_reason"] = (
                    f"真实 {plot_type.upper()} 模型仅有 {scores.shape[1]} 个得分分量，"
                    "二维得分图不适用；未重复第一轴或构造第二轴。")
                for output_key in ("png", "pdf", "svg"):
                    item.pop(output_key, None)
                item["semantic_audit"] = {"available_score_axes": axes,
                                           "n_score_components": scores.shape[1],
                                           "score_source": str(score_source),
                                           "score_source_sha256": hashlib.sha256(score_source.read_bytes()).hexdigest()}
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue

        if plot_type == "oplsda_permutation":
            import pandas as pd

            if len(pd.read_csv(data_dir / spec.data_files[0])) < 2:
                item["status"] = "not_applicable"
                item["missing_reason"] = "真实 OPLS 输出没有实际标签置换，置换分布图不适用；未补造置换点。"
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue
        if plot_type == "volcano":
            from agent_c.figure_checklist import observed_anova_volcano_evidence

            evidence = observed_anova_volcano_evidence(data_dir, item.get("plot_config_hint"))
            if evidence is not None:
                item["status"] = "not_applicable"
                item["missing_reason"] = (
                    "实际多组 ANOVA 只提供总体显著性，没有两组效应量；火山图不适用。"
                    "保留原请求及来源证据，未补造效应量、选择对照组或改绑其他组对。")
                item["semantic_audit"] = evidence
                for output_key in ("png", "pdf", "svg"):
                    item.pop(output_key, None)
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue

        if plot_type == "oplsda":
            import pandas as pd

            columns = pd.read_csv(data_dir / "oplsda_scores.csv", nrows=0).columns
            if "to1" not in columns:
                item["status"] = "not_applicable"
                item["missing_reason"] = "真实 OPLS 模型没有正交分量，预测/正交二维得分图不适用；未构造第二预测轴。"
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue

        if plot_type in {"pca", "plsda"}:
            from agent_c.plotting.plot_renderer import load_scores_and_groups

            scores, _, _, axes = load_scores_and_groups(
                (resolve_plot_data_file(data_dir, spec.data_files[0]) or data_dir / spec.data_files[0]), metadata_csv)
            if scores.shape[1] == 1 and plot_type == "plsda":
                import hashlib

                score_source = (resolve_plot_data_file(data_dir, spec.data_files[0]) or data_dir / spec.data_files[0]).resolve()
                item["semantic_audit"] = {
                    "available_score_axes": axes,
                    "n_score_components": 1,
                    "score_view_mode": "single_component_group_strip",
                    "display_group_axis_is_not_model_score": True,
                    "score_source": str(score_source),
                    "score_source_sha256": hashlib.sha256(score_source.read_bytes()).hexdigest(),
                }
            elif scores.shape[1] < 2:
                import hashlib

                score_source = (resolve_plot_data_file(data_dir, spec.data_files[0]) or data_dir / spec.data_files[0]).resolve()
                item["status"] = "not_applicable"
                item["missing_reason"] = (
                    f"真实 {plot_type.upper()} 模型仅有 {scores.shape[1]} 个得分分量，"
                    "二维得分图不适用；未重复第一轴或构造第二轴。")
                for output_key in ("png", "pdf", "svg"):
                    item.pop(output_key, None)
                item["semantic_audit"] = {"available_score_axes": axes,
                                           "n_score_components": scores.shape[1],
                                           "score_source": str(score_source),
                                           "score_source_sha256": hashlib.sha256(score_source.read_bytes()).hexdigest()}
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue

        if plot_type == "oplsda_permutation":
            import pandas as pd

            if len(pd.read_csv(data_dir / spec.data_files[0])) < 2:
                item["status"] = "not_applicable"
                item["missing_reason"] = "真实 OPLS 输出没有实际标签置换，置换分布图不适用；未补造置换点。"
                item["caption"] = _build_caption(item, [], language)
                rendered.append(item)
                continue

        from agent_c.publication_defaults import publication_config

        hint = publication_config(plot_type, item.get("plot_config_hint")
                                  if isinstance(item.get("plot_config_hint"), dict) else {})
        config, style = build_initial_plot_config(
            plot_type=plot_type,
            plan_hint=hint,
            title=item.get("title") or spec.default_title,
            color_keys=_color_keys_for_job(plot_type, data_dir, metadata_csv),
            goal_text=goal_text,
            project_root=project_root,
            use_literature=use_literature,
            weak_titles=[fig_id, plot_type, spec.default_title, item.get("stem") or ""],
            sticky_skill_ids=sticky_skill_ids,
            metadata_columns=metadata_columns,
        )
        from agent_c.plotting.plot_theme import normalize_plot_config

        config = normalize_plot_config({**config, **hint}, plot_type=plot_type,
                                       color_keys=_color_keys_for_job(plot_type, data_dir, metadata_csv))
        if plot_type in {"plsda", "oplsda"}:
            config["model_metrics"], config["model_metric_sources"] = _score_model_metrics(data_dir, plot_type)
        if plot_type in {"hca_dendrogram", "annotated_heatmap", "annotated_network", "chemical_class_bar", "feature_abundance"}:
            # Generic theme normalization covers legacy plots; keep the explicit
            # scientific choices (clustering, transforms, structure selection).
            config.update(hint)
        if plot_type in {"pca", "plsda", "oplsda", "hca_dendrogram", "annotated_heatmap", "feature_abundance"}:
            config["palette"] = {**(config.get("palette") or {}), **shared_group_palette,
                                 **(hint.get("palette") or {})}
            config["group_semantics"] = "AnalysisGroup" if plot_type in {"plsda", "oplsda"} else "OriginalGroup"
        # The renderers read ``language`` from the same plot config that is saved as
        # the plot sidecar.  Set it after normalization so it cannot be dropped by
        # the theme whitelist or overwritten by a plan hint.
        config["language"] = figure_language
        config["title_requested"] = str(item.get("title") or "")
        default_title = pl.title_for(plot_type, spec.default_title, config["language"])
        title_audit = pl.title_audit(
            plot_type,
            item.get("title"),
            config["language"],
            default=default_title,
        )
        # Some renderers (e.g. the publication score page) draw config["title"]
        # directly.  Materialize the localized title here while keeping the
        # requested text and status in the audit.
        config["title"] = str(title_audit["rendered"])
        item["language"] = config["language"]
        item["title_audit"] = title_audit
        evidence = {"text": "", "mode": "disabled", "sources": [], "error": None}
        if use_literature:
            from agent_c.plotting.literature_plot_knowledge import supplement_plot_literature_rag

            evidence = supplement_plot_literature_rag(
                plot_type=plot_type, goal_text=goal_text, knowledge_context=knowledge_context)
        item["literature_evidence"] = evidence
        item["literature_style"] = {
            "source": style.get("source"),
            "journal": style.get("journal"),
            "matched": style.get("matched") or [],
            "applied_fields": style.get("applied_fields") or [],
            "warnings": style.get("warnings") or [],
        }
        item["style_note"] = style_provenance_line(style, language=language)
        facts = extract_figure_facts(plot_type, data_dir)
        if (plot_type == "plsda"
                and (item.get("semantic_audit") or {}).get("score_view_mode") == "single_component_group_strip"):
            facts.append(
                "实际 PLS-DA 仅拟合 1 个分量；横轴显示 comp1，纵向按组别分行展示，不代表第二得分分量。"
            )
        item["facts"] = facts

        def _fallback_png(target: Path, ptype: str = plot_type, ddir: Path = data_dir, cfg: dict = config) -> None:
            from agent_c.plotting.render_png import _render_and_build_echarts

            upload = Path(metadata_csv) if metadata_csv else ddir
            _render_and_build_echarts(
                plot_type=ptype,
                data_dir=ddir,
                upload_dir=upload,
                plot_config=cfg,
                output_path=target,
            )

        try:
            if plot_type in {"hca_dendrogram", "annotated_heatmap", "annotated_network", "chemical_class_bar", "feature_abundance"}:
                from agent_c.plotting.plot_theme import plot_config_path_for_png
                from agent_c.scientific_plots import render_scientific_plot

                Path(plot_config_path_for_png(png_path)).write_text(
                    json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
                audit = render_scientific_plot(plot_type, data_dir, png_path, config)
                item["semantic_audit"] = audit
                item["facts"] = list(audit.get("facts") or [])
                item["limitations"] = list(audit.get("limitations") or [])
                item["status"] = "rendered"
                item["renderer"] = "scientific_matplotlib"
                semantic = audit.get("semantic_audit") or {}
                item["quality"] = {
                    "pdf": (audit.get("outputs") or {}).get("pdf"),
                    "collision": audit.get("quality") or {"status": "unverified",
                                                          "reason": "PDF QA unavailable"},
                    "panel_alignment": semantic.get("panel_alignment"),
                }
                item["layout_manifest"] = semantic.get("layout_manifest")
                item["collision_audit"] = item["quality"]["collision"]
                if (plot_type == "annotated_network" and
                    (semantic.get("counts") or {}).get("n_nodes", 0) > 0 and
                    not (semantic.get("network") or {}).get("structures") and
                    hint.get("require_structures", True)):
                    item["status"] = "incomplete"
                    item["missing_reason"] = "Annotated network requested real candidate structures, but none were rendered."
                item["caption"] = _build_caption(item, item["facts"] + item["limitations"], language)
                rendered.append(item)
                continue
            if plot_type == "heatmap_vip":
                # Generic selections share the audited scientific heatmap renderer;
                # verified zero-selection panels retain their explicit empty contract.
                adapted = _adapt_heatmap_vip_to_scientific(
                    item,
                    data_dir=data_dir,
                    png_path=png_path,
                    config=config,
                    hint=hint if isinstance(hint, dict) else {},
                    metadata_csv=metadata_csv,
                    language=language,
                    enable_quality_gates=enable_quality_gates,
                )
                if adapted:
                    rendered.append(item)
                    continue
            # 论文专用图型属于「复现专供」部分，与
            # plot_edit_registry.available_plot_specs() 共用同一开关：MOA_REPRO_RECIPES_DIR
            # 通用PLS-DA置换图不依赖论文复现开关；其余论文图型保留现有边界。
            if plot_type == "plsda_permutation" or os.environ.get("MOA_REPRO_RECIPES_DIR", "").strip():
                from agent_c.tea_paper_plots import (
                    TEA_PAPER_PLOT_TYPES,
                    render_tea_paper_plot,
                )

                if plot_type in TEA_PAPER_PLOT_TYPES:
                    from agent_c.plotting.plot_theme import plot_config_path_for_png

                    Path(plot_config_path_for_png(png_path)).write_text(
                        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8")
                    render_tea_paper_plot(
                        plot_type,
                        data_dir,
                        png_path,
                        config,
                    )
                    item["status"] = "rendered"
                    item["renderer"] = "tea_paper_matplotlib"
                    item["png"] = str(png_path)
                    item["svg"] = str(png_path.with_suffix(".svg"))
                    item["quality"] = {"pdf": str(png_path.with_suffix(".pdf")),
                                       "collision": _run_collision_detection(png_path.with_suffix(".pdf"), png_path)}
                    item["caption"] = _build_caption(item, facts, language)
                    rendered.append(item)
                    continue

            score_source = resolve_plot_data_file(data_dir, "pca_scores.csv") if plot_type == "pca" else None
            if score_source is not None and score_source.name == "scores.csv":
                vega = _current_pca_spec(score_source, metadata_csv, config)
            else:
                vega = build_vegalite_spec(
                    plot_type=plot_type,
                    data_dir=data_dir,
                    metadata_csv=metadata_csv,
                    plot_config=config,
                )
            write_semantic_outputs(
                png_path=png_path,
                plot_config=config,
                vega_spec=vega,
                source_rel=_rel_maybe(data_dir, png_path),
                png_renderer=lambda p: _fallback_png(p),
            )
            score_style = str(config.get("score_style") or "")
            if plot_type in {"pca", "plsda"} and score_style:
                # Record which layout and ellipse definition produced the panel;
                # the scores themselves are unchanged by the style.
                item["score_style"] = {
                    "style": score_style,
                    "source": config.get("score_style_source"),
                    "renderer": "shared_score_core",
                    "ellipse_definition": (
                        "Hotelling's T2 (95%)" if score_style == "simca"
                        else "covariance / 95% chi-square equal-density contour"
                    ),
                    "png_svg_same_source": True,
                }
                item["renderer"] = "score_style_matplotlib"
            score_audit = png_path.with_suffix(".render_audit.json")
            if plot_type in {"pca", "plsda", "oplsda"} and config.get("publication_style") and score_audit.is_file():
                item["semantic_audit"] = {
                    **(item.get("semantic_audit") or {}),
                    **json.loads(score_audit.read_text(encoding="utf-8")),
                }
                facts.append("Score contours and group ranges are descriptive; they are not tests of group significance.")
            item["status"] = "rendered"
            item["plot_config"] = str(png_path.with_suffix(".plot_config.json"))
        except Exception as exc:
            from web_frontend.backend.agent_c.lx_preserved_features import reuse_existing_png_on_failure

            if not reuse_existing_png_on_failure(item, png_path, plot_type, exc):
                item["status"] = "render_failed"
                item["missing_reason"] = str(exc)
                for output_key in ("png", "pdf", "svg"):
                    item.pop(output_key, None)
        item["caption"] = _build_caption(item, facts, language)
        if item.get("status") == "rendered" and png_path.is_file():
            item["png"] = str(png_path)
            svg = png_path.with_suffix(".svg")
            item["svg"] = str(svg) if svg.is_file() else None
            pdf_path = png_path.with_suffix(".pdf")

            # 质量门：PDF 存在才做碰撞检测；缺 PDF 记 unverified，绝不默认 PASS。
            if enable_quality_gates:
                if pdf_path.is_file():
                    collision_result = _run_collision_detection(pdf_path, png_path)
                else:
                    collision_result = {
                        "status": "unverified",
                        "verdict": "NOT AUDITABLE",
                        "reason": "final PDF not available for collision audit",
                        "fail_count": 0,
                        "warn_count": 0,
                        "auditable": False,
                    }
                item["collision_audit"] = collision_result
                item["quality"] = {
                    "pdf": str(pdf_path) if pdf_path.is_file() else None,
                    "collision": collision_result,
                    "panel_alignment": item.get("panel_alignment"),
                    "svg_editable": bool(item.get("svg")),
                }
                item["caption"] = _build_caption(item, facts + list(item.get("limitations") or []), language)

        item["caption"] = _build_caption(item, facts, language)
        rendered.append(item)
    # All render paths (including paginated scientific/tea figures) converge here.
    from agent_c.plotting.journal_export import load_journal_export

    for item in rendered:
        if item.get("status") == "rendered" and item.get("png"):
            journal = load_journal_export(item["png"])
            if journal:
                item["journal_export"] = journal
    for item in rendered:
        if item.get("status") != "rendered" or figure_language != "en":
            continue
        png = Path(item["png"])
        svg_paths = [png.with_suffix(".svg")]
        svg_paths.extend(sorted(png.parent.glob(png.stem + "_page[0-9]*.svg")))
        audit = pl.audit_svg_text(svg_paths)
        item.setdefault("quality", {})["language"] = audit
        item["language_audit"] = audit
        png.with_suffix(".language_audit.json").write_text(
            json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        if audit["status"] == "fail":
            item["status"] = "incomplete"
            item["missing_reason"] = "English figure contains untranslated text; see language_audit."
    return rendered


def _rel_maybe(data_dir: Path, png: Path) -> str:
    try:
        return str(png.relative_to(data_dir)).replace("\\", "/")
    except ValueError:
        return png.name


def _run_collision_detection(
    pdf_path: Path, png_path: Path, *, write_overlay: bool = True
) -> dict[str, Any]:
    """运行 PDF 碰撞检测（可选）。``write_overlay=False`` 只返回 QA 元数据供聚合。"""
    try:
        from agent_c.quality_gates.collision_detection import audit_pdf
        result = audit_pdf(pdf_path)

        # 生成诊断 PDF（如果有碰撞）；分页 QA 用元数据聚合，不额外落诊断页。
        if write_overlay and result.get("findings"):
            try:
                from agent_c.quality_gates.collision_detection import write_overlay_pdf
                overlay_path = png_path.with_name(f"{png_path.stem}.collision_audit.pdf")
                write_overlay_pdf(pdf_path, overlay_path, result["findings"])
                result["overlay_pdf"] = str(overlay_path)
            except Exception:
                pass  # 诊断 PDF 失败不阻断主流程

        return {
            "status": "completed",
            "verdict": result.get("verdict", "UNKNOWN"),
            "fail_count": result.get("summary", {}).get("fail", 0),
            "warn_count": result.get("summary", {}).get("warn", 0),
            "auditable": result.get("auditable", False),
            "detail": result,
        }
    except ImportError:
        return {
            "status": "unverified",
            "verdict": "NOT AUDITABLE",
            "reason": "PyMuPDF not installed",
        }
    except RuntimeError as exc:
        message = str(exc)
        if "PyMuPDF" in message:
            return {"status": "unverified", "verdict": "NOT AUDITABLE", "reason": message}
        return {"status": "error", "verdict": "NOT AUDITABLE", "reason": message}
    except Exception as exc:
        return {
            "status": "error",
            "verdict": "NOT AUDITABLE",
            "reason": str(exc),
        }


def write_captions_json(figures: list[dict[str, Any]], output_dir: Path) -> Path:
    path = Path(output_dir) / "captions.json"
    payload = [
        {
            "figure_id": f.get("figure_id"),
            "plot_type": f.get("plot_type"),
            "status": f.get("status"),
            "png": f.get("png"),
            "caption": f.get("caption"),
            "facts": f.get("facts") or [],
            "missing_reason": f.get("missing_reason"),
            "quality": f.get("quality") or f.get("collision_audit"),
            **({"journal_export": f["journal_export"]} if f.get("journal_export") else {}),
            **({"caption_audit": f["caption_audit"]} if f.get("caption_audit") else {}),
            **({"title_audit": f["title_audit"]} if f.get("title_audit") else {}),
            **({"language": f["language"]} if f.get("language") else {}),
        }
        for f in figures
    ]
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
