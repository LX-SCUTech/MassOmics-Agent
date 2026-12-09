"""Bind report observations to each figure's executed producer and render audit."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def _read_object(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _producer_audit(directory: Path | None, data_audit: dict) -> tuple[Path | None, dict, str]:
    """Follow explicit saved sources only; never walk directories to find another fit."""
    if directory is None:
        return None, {}, "unknown"

    def explicit_path(value):
        if not isinstance(value, str) or not value.strip():
            return None
        path = Path(value)
        return path if path.is_absolute() else directory / path

    selection = explicit_path(data_audit.get("selection_file"))
    abundance = explicit_path(data_audit.get("abundance_file"))
    producer = explicit_path(data_audit.get("producer_dir"))
    # A generic display adapter binds its own exact numerical source, never another fit.
    if producer is not None and data_audit.get("source_path") is not None:
        source = explicit_path(data_audit.get("source_path"))
        if source is None or source.parent.resolve() != producer.resolve():
            return None, {}, "unverified_display_producer"
        import hashlib
        expected = data_audit.get("source_sha256")
        if not expected or not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            return None, {}, "unverified_display_source"
        directory = producer
    local = directory / "method_audit.json"
    selected = selection.parent / "method_audit.json" if selection else None
    # This is the documented exact model-input subdirectory, not an ancestor search.
    input_audit = ((abundance.parent.parent if abundance.parent.name == "_canonical_inputs"
                    else abundance.parent) / "method_audit.json") if abundance else None
    candidates = [path.resolve() for path in (local, selected, input_audit)
                  if path is not None and path.is_file()]
    if len(set(candidates)) > 1:
        return None, {}, "conflicting_explicit_producers"
    primary = selected or input_audit or local
    if primary is None or not primary.is_file():
        return primary, {}, "unknown"
    # An explicit selection owns the model; an unrelated abundance input cannot rebind it.
    if selected and abundance:
        try:
            abundance.resolve().relative_to(selected.parent.resolve())
        except ValueError:
            return None, {}, "unverified_abundance_producer"
    audit = _read_object(primary)
    return primary, audit, "observed" if audit else "unknown"


def _direction_scopes(path: Path | None, audit: dict) -> dict:
    """Count signed effects in saved sets; no thresholding or significance re-selection."""
    import pandas as pd
    import numpy as np

    rule = audit.get("differential_statistics") or {}
    known = rule.get("effect_size_method") in {"legacy", "log2_mean_ratio"} and rule.get("effect_label") not in {None, "", "unknown"}
    outputs = audit.get("selective_outputs") or {}
    filenames = {"full": "differential_feature_table.csv",
                 "vip_only": outputs.get("vip_only_file", "vip_selected_features.csv"),
                 "joint": outputs.get("joint_subset_file", "statistical_analysis_simca_differential.csv")}
    expected = audit.get("counts") or {}
    count_keys = {"full": "n_features", "vip_only": "n_vip_only", "joint": "n_selected"}
    frames = {}
    id_columns = {}
    effect_columns = {}
    namespaces = {}
    for scope, name in filenames.items():
        if path is None or not isinstance(name, str) or Path(name).name != name:
            continue
        try:
            frame = pd.read_csv(path.parent / name, dtype=str, keep_default_na=False)
        except (OSError, ValueError, pd.errors.EmptyDataError):
            continue
        columns = {str(column).casefold(): column for column in frame.columns}
        id_column = next((columns[name] for name in ("feature_id", "feature") if name in columns), None)
        effect_column = next((columns[name] for name in ("log2fc", "log2foldchange") if name in columns), None)
        frames[scope] = frame
        id_columns[scope] = id_column
        effect_columns[scope] = effect_column
        namespace_column = columns.get("feature_namespace")
        namespaces[scope] = set(frame[namespace_column]) if namespace_column else set()
    if not frames:
        return {}
    full = frames.get("full")
    full_effects = None
    if full is not None and id_columns.get("full") and effect_columns.get("full"):
        ids = full[id_columns["full"]]
        if not ids.duplicated().any() and ids.ne("").all():
            full_effects = pd.Series(pd.to_numeric(full[effect_columns["full"]], errors="coerce").to_numpy(), index=ids)
    result = {}
    for scope, name in filenames.items():
        frame = frames.get(scope)
        item = {"source": str(path.parent / name) if path else None,
                "n_features": len(frame) if frame is not None else None,
                "negative": None, "positive": None, "zero": None, "nonfinite": None,
                "status": "unknown", "effect_label": rule.get("effect_label") or "unknown"}
        result[scope] = item
        if frame is None or not known or not id_columns.get(scope):
            continue
        ids = frame[id_columns[scope]]
        if len(namespaces.get(scope, set())) > 1 or (namespaces.get(scope) and namespaces.get("full") and namespaces[scope] != namespaces["full"]):
            item["status"] = "saved_namespace_conflict"
            continue
        if ids.duplicated().any() or ids.eq("").any() or (expected.get(count_keys[scope]) is not None and len(frame) != expected[count_keys[scope]]):
            item["status"] = "saved_set_conflict"
            continue
        effects = pd.to_numeric(frame[effect_columns[scope]], errors="coerce") if effect_columns.get(scope) else None
        if full_effects is not None:
            if not ids.isin(full_effects.index).all():
                item["status"] = "saved_set_conflict"
                continue
            parent_effects = full_effects.reindex(ids).to_numpy()
            if effects is None:
                effects = pd.Series(parent_effects)
            elif not np.allclose(effects.to_numpy(), parent_effects, rtol=1e-12, atol=0, equal_nan=True):
                item["status"] = "saved_effect_conflict"
                continue
        if effects is None:
            continue
        finite = np.isfinite(effects.to_numpy())
        item.update(negative=int((effects[finite] < 0).sum()), positive=int((effects[finite] > 0).sum()),
                    zero=int((effects[finite] == 0).sum()), nonfinite=int((~finite).sum()), status="observed")
    return result


def _actual_axes(figure: dict) -> dict:
    """Read the generated encoding, not selection thresholds or a planned figure hint."""
    png = figure.get("png")
    spec = _read_object(Path(png).with_suffix(".vl.json")) if png else {}
    if not spec:
        return {"status": "unknown"}
    def encodings(node):
        mark = node.get("mark")
        kind = mark.get("type") if isinstance(mark, dict) else mark
        if kind in {"point", "circle"} and isinstance(node.get("encoding"), dict):
            yield node["encoding"]
        for child in node.get("layer") or []:
            yield from encodings(child)
    found = list(encodings(spec))
    if len(found) != 1:
        return {"status": "unknown"}
    encoding = found[0]
    axes = {"status": "observed", "source": str(Path(png).with_suffix(".vl.json")),
            "x": encoding.get("x") or {}, "y": encoding.get("y") or {}}
    # The persisted title is an actual rendered label, not an inferred FDR plotting choice.
    title = str(axes["y"].get("title") or (axes["y"].get("axis") or {}).get("title") or "")
    lowered = title.casefold().replace(" ", "")
    metadata = (spec.get("usermeta") or {}).get("moa_axes") or {}
    ordinate = metadata.get("y") or {}
    axes["y_probability"] = (ordinate.get("source_field") if ordinate.get("source_field") in {"pvalue", "padj"} else
                             "padj" if any(token in lowered for token in ("padj", "fdr", "adjusted")) else
                             "pvalue" if any(token in lowered for token in ("p-value", "pvalue")) else None)
    axes["y_transform"] = ordinate.get("transform") or ("-log10" if "-log10" in lowered else "unknown")
    axes["y_variable_basis"] = "generated source-field audit" if ordinate.get("source_field") else "actual rendered axis title"
    return axes


def direction_sentence(facts: dict, *, zh: bool = True) -> str:
    parts = []
    for scope, item in (facts.get("direction_scopes") or {}).items():
        total = item.get("n_features")
        total = "unknown" if total is None else total
        if item.get("status") == "observed":
            parts.append(f"{scope}：{total} 个特征；负向 {item['negative']}；正向 {item['positive']}；零效应 {item['zero']}；非有限 {item['nonfinite']}"
                         if zh else f"{scope}: {total} features; negative {item['negative']}; positive {item['positive']}; zero {item['zero']}; nonfinite {item['nonfinite']}")
        else:
            parts.append(f"{scope}：{total} 个特征；方向 unknown" if zh else f"{scope}: {total} features; direction unknown")
    separator = "。" if zh else "; "
    return separator.join(parts) + (("。" if zh else ".") if parts else "")


def axis_sentence(facts: dict, *, zh: bool = True) -> str:
    axes = facts.get("axes") or {}
    if axes.get("status") != "observed":
        return ("实际图轴 unknown（未提供唯一的生成 encoding 审计）。" if zh
                else "Actual plot axes unknown (no unique generated encoding audit).")
    x_title = (axes.get('x') or {}).get('title') or 'unknown'
    y_title = (axes.get('y') or {}).get('title') or 'unknown'
    probability = axes.get('y_probability') or 'unknown'
    transform = axes.get('y_transform') or 'unknown'
    if zh:
        return (f"实际图轴：X={x_title}；Y={y_title}"
                f"（变量={probability}；变换={transform}）。")
    return (f"Actual axes: X={x_title}; Y={y_title} "
            f"(variable={probability}; transform={transform}).")


def format_direction_scope_section(figures: list[dict], *, zh: bool = True) -> list[str]:
    producers = {}
    for figure in figures:
        facts = figure.get("execution_facts") or figure_execution_facts(figure)
        if facts.get("direction_scopes"):
            producers[facts.get("source")] = facts
    if not producers:
        return []
    lines = ["### 保存选集的方向计数（程序核对）" if zh else "### Signed effects in saved sets (program checked)", "",
             "仅对各已保存集合计数，不重新筛选；正/负表示审计效应量的符号，不等同于鉴定或因果。" if zh else
             "Counts use saved sets without re-selection; signs describe the audited effect, not identification or causality.", ""]
    for source, facts in producers.items():
        lines.extend([f"来源 `{source}`：{facts.get('statistics', {}).get('effect_label') or 'unknown'}", direction_sentence(facts, zh=zh), ""])
    return lines


def figure_execution_facts(figure: dict) -> dict:
    directory = Path(figure["data_dir"]) if figure.get("data_dir") else None
    render = figure.get("semantic_audit") or {}
    if not isinstance(render, dict):
        render = {}
    if isinstance(render.get("semantic_audit"), dict):
        render = render["semantic_audit"]
    data_audit = _read_object(directory / "data_audit.json") if directory else {}
    if not data_audit and isinstance(render.get("data_audit"), dict):
        data_audit = render["data_audit"]
    path, audit, status = _producer_audit(directory, data_audit)
    from agent_c.annotation_evidence import annotation_evidence, input_label_provenance

    labels = input_label_provenance(path.parent if path else None, data_audit)
    annotation = annotation_evidence(data_audit, directory,
                                     feature_namespace=labels.get("feature_namespace"))
    rule = audit.get("differential_statistics") or {}
    narrative = (figure.get("data_narrative") or {}).get("stats") or {}
    selection = data_audit.get("selection") or narrative.get("selection")
    selected = data_audit.get("selected_ids", data_audit.get("features",
        (render.get("counts") or {}).get("n_selected_features", narrative.get("n_selected"))))
    if isinstance(selected, list):
        selected = len(selected)
    facts: dict[str, Any] = {
        "figure_id": figure.get("figure_id"), "plot_type": figure.get("plot_type"),
        "source": str(path) if path else None, "source_status": status,
        "statistics": rule, "counts": audit.get("counts") or {},
        "direction_scopes": _direction_scopes(path, audit) if path else {},
        "axes": _actual_axes(figure) if figure.get("plot_type") == "volcano" else {},
        "selection": selection or "unknown", "n_selected": selected,
        "n_samples": (render.get("counts") or {}).get("n_samples", data_audit.get("n_samples")),
        "display_source": data_audit.get("display_source") or "unknown",
        "annotation_evidence": annotation,
        "input_label_provenance": labels,
        "selection_file": data_audit.get("selection_file"),
        "annotation_scope": data_audit.get("annotation_scope"),
        "matrix_features": data_audit.get("features", (render.get("counts") or {}).get("n_selected_features")),
        "rendered_features": (render.get("counts") or {}).get("n_unique_features"),
        "display_transform": data_audit.get("transform"),
        "row_scale": data_audit.get("row_scale"),
        "row_scale_definition": data_audit.get("row_scale_definition"),
        "display_top_n": (render.get("pagination") or {}).get("display_top_n"),
        "display_default_origin": data_audit.get("default_origin"),
    }
    for key in ("row_clustering", "column_clustering"):
        item = render.get(key)
        facts[key] = item.get("applied") if isinstance(item, dict) else item if isinstance(item, bool) else None
    for key in ("column_ordering", "row_ordering", "sample_group_bar"):
        facts[key] = render.get(key)
    if facts.get("sample_group_bar") is None:
        facts["sample_group_bar"] = (render.get("pagination") or {}).get("sample_group_bar")
    return facts


def annotation_sentence(facts: dict, *, zh: bool = True) -> str:
    evidence = facts.get("annotation_evidence") or {}
    labels = facts.get("input_label_provenance") or {}
    if evidence.get("status") == "observed":
        sentence = (f"已提供的注释结果中，本选集有 {evidence['candidate_features']} 个特征对应 "
                    f"{evidence['candidate_rows']} 条候选记录；仅为注释候选，不等同于标准品确证。"
                    if zh else f"Provided annotation evidence contains {evidence['candidate_rows']} candidate rows "
                    f"for {evidence['candidate_features']} selected features; candidates are not confirmed identities.")
    else:
        sentence = ("未提供可验证的本图鉴定候选证据；候选数量 unknown，不能据此声称零命中或已鉴定。"
                    if zh else "Verifiable annotation candidate evidence is unavailable; candidate counts are unknown, "
                    "not zero, and identification is not established.")
    if labels.get("status") == "declared":
        sentence += (f" 名称仅沿用输入标签，不等同于本轮重新鉴定；来源声明：{labels.get('evidence_ref')}。"
                     if zh else f" Names are declared input labels, not new identification; provenance: {labels.get('evidence_ref')}.")
    return sentence


def selection_sentence(facts: dict, *, zh: bool = True) -> str:
    selection = facts.get("selection") or "unknown"
    count = facts.get("n_selected")
    count = "unknown" if count is None else count
    if zh:
        result = f"本图选集：{selection}；入选特征 {count} 个。"
        if selection == "vip_display_source":
            result += "这是按VIP排名的展示源，不代表VIP阈值筛选子集。"
        if facts.get("n_samples") is not None:
            result += f"展示 {facts['n_samples']} 个样本。"
        if facts.get("matrix_features") is not None:
            result += f"展示矩阵包含 {facts['matrix_features']} 个特征（annotation_scope={facts.get('annotation_scope') or 'unknown'}）。"
        if facts.get("rendered_features") is not None:
            result += f"主面板绘制 {facts['rendered_features']} 个特征。"
        if facts.get("display_transform") is not None or facts.get("row_scale") is not None:
            result += (f"显示变换={facts.get('display_transform') or 'unknown'}；"
                       f"行尺度={facts.get('row_scale') or 'unknown'}。")
        if facts.get("display_top_n") is not None:
            result += f"主面板TopN={facts['display_top_n']}。"
        return result
    return (f"Figure selection: {selection}; selected features: {count}; "
            + ("VIP-ranked display source, not a VIP-threshold subset; " if selection == "vip_display_source" else "") +
            f"matrix features: {facts.get('matrix_features', 'unknown')}; "
            f"main-panel features: {facts.get('rendered_features', 'unknown')}; "
            f"display transform: {facts.get('display_transform') or 'unknown'}; "
            f"row scale: {facts.get('row_scale') or 'unknown'}; "
            f"main-panel TopN: {facts.get('display_top_n') or 'unknown'}.")


def execution_sentence(facts: dict, *, zh: bool = True) -> str:
    rule = facts.get("statistics") or {}
    parts = []
    if rule:
        label = rule.get("effect_label") or "unknown"
        parts.append(("效应量：" if zh else "Effect: ") + str(label))
        if rule.get("effect_size_method") == "log2_mean_ratio":
            parts.append("log2(mean(group2)/mean(group1))")
        elif label == "difference of transformed means":
            parts.append("变换后均值之差，不等同于 Log2FC" if zh else
                         "difference of transformed means, not a log2 mean ratio")
        gate = rule.get("use_fc_threshold")
        if gate is False:
            parts.append("FC/效应量阈值未启用" if zh else "FC/effect threshold disabled")
        elif gate is True:
            parts.append(f"abs({label}) >= {rule.get('log2fc_threshold', 'unknown')}")
        else:
            parts.append("FC/效应量门槛 unknown" if zh else "FC/effect gate unknown")
        p = (f"BH-FDR < {rule.get('padj_threshold', 'unknown')}" if rule.get("use_fdr") is True else
             f"p < {rule.get('pvalue_threshold', 'unknown')}" if rule.get("use_fdr") is False else
             "significance rule unknown")
        parts.append(p)
        if rule.get("vip_threshold") is not None:
            parts.append(f"VIP {rule.get('vip_operator', 'unknown')} {rule['vip_threshold']}")
    if not parts:
        return "效应量定义与FC/显著性门槛 unknown（缺少生产者统计审计）。" if zh else "Effect identity and FC/significance gates unknown (producer statistical audit unavailable)."
    return "；".join(parts) + "。"


def _observed_method_sentence(facts: dict, *, zh: bool = True) -> str:
    sentence = execution_sentence(facts, zh=zh)
    if "heatmap" not in str(facts.get("plot_type")):
        return sentence
    label = "模型统计口径（不代表本图选集条件）：" if zh else "Model statistics (not this figure's selection rule): "
    return selection_sentence(facts, zh=zh) + " " + label + sentence


def render_sentence(facts: dict, *, zh: bool = True) -> str:
    def flag(value):
        return "unknown" if value is None else str(value).lower()
    return (("实际渲染审计：" if zh else "Render audit: ") +
            f"row_clustering={flag(facts.get('row_clustering'))}; "
            f"column_clustering={flag(facts.get('column_clustering'))}; "
            f"column_ordering={facts.get('column_ordering') or 'unknown'}; "
            f"sample_group_bar={flag(facts.get('sample_group_bar'))}。")


def bind_figure_execution_facts(figures: list[dict], *, zh: bool = True) -> None:
    for figure in figures:
        facts = figure_execution_facts(figure)
        figure["execution_facts"] = facts
        for field in ("vision_observation", "interpretation"):
            if isinstance(figure.get(field), dict):
                scoped = {"figure_interpretations": [{"figure_id": figure.get("figure_id"), **figure[field]}]}
                corrections = apply_execution_fact_fallback(scoped, [figure], zh=zh)
                figure[field] = {key: value for key, value in scoped["figure_interpretations"][0].items()
                                 if key != "figure_id"}
                if corrections:
                    if not isinstance(figure.get("execution_fact_corrections"), list):
                        figure["execution_fact_corrections"] = []
                    figure["execution_fact_corrections"].extend(corrections)
        pt = figure.get("plot_type")
        if pt not in {"volcano", "heatmap_vip", "annotated_heatmap", "hca_heatmap"}:
            continue
        # Plan titles/purposes are intentions, not observations. Captions use saved facts only.
        evidence = _observed_method_sentence(facts, zh=zh)
        if "heatmap" in str(pt):
            evidence += " " + render_sentence(facts, zh=zh)
            evidence += " " + annotation_sentence(facts, zh=zh)
        if pt == "volcano":
            evidence += " " + axis_sentence(facts, zh=zh) + " " + direction_sentence(facts, zh=zh)
        if not evidence.strip():
            continue
        old = figure.get("caption") or ""
        figure.setdefault("planned_caption", old)
        figure["core_conclusion"] = evidence.strip()
        kept = [line for line in old.splitlines() if line.startswith(("作图规范：", "PDF 碰撞检查：", "Style:", "PDF collision"))]
        bound = figure.get("data_files") or {}
        paths = bound.values() if isinstance(bound, dict) else []
        sources = list(dict.fromkeys(Path(str(path)).name for path in paths
                                    if path and Path(str(path)).is_file()))
        source_lines = [("文件来源：" if zh else "Source files: ") + ", ".join(sources)] if sources else []
        if pt == "volcano":
            evidence = ("统计方法与阈值：" if zh else "Statistical methods and thresholds: ") + evidence
        figure["caption"] = "\n".join([f"**{figure.get('figure_id') or 'Figure'}.** {pt}", evidence.strip(),
                                              *source_lines, *(figure.get("facts") or []), *kept])


def _non_observation(text: str) -> bool:
    return bool(re.search(r"假设|有待|待验证|建议|未来|计划|参考文献|文献报道|期望|hypothes|propos|future|planned|reference|expected", text, re.I))


def _annotation_claim(text: str) -> str | None:
    if re.search(r"未提供|未重建|不等同|不替代|不构成|不代表|并非|不能|无法|缺乏|unknown|未知|not |unavailable", text, re.I):
        return None
    if re.search(r"已(?:经)?(?:鉴定|确证)|(?:成功|完成).{0,6}鉴定|标准品.{0,6}确证|"
                 r"已(?:经)?确认.{0,8}(?:化合物|化学|代谢物|分子|身份)|chemically.?identified|"
                 r"\bidentified\s+(?:metabolites?|compounds?)|"
                 r"\bconfirmed\s+(?:chemical|metabolites?|compounds?|identit)", text, re.I):
        return "identification"
    if re.search(r"注释(?:代谢物|化合物|特征)|(?:谱库匹配|注释).{0,8}候选|"
                 r"\bannotated\s+(?:metabolites?|features?|compounds?)|"
                 r"(?:annotation|library).{0,8}(?:candidates?|matches|hits)", text, re.I):
        return "candidate"
    return None


def _conflicts(text: str, facts: dict, *, figure_local: bool) -> list[str]:
    rule = facts.get("statistics") or {}
    conflicts = []
    annotation_claim = _annotation_claim(text)
    if annotation_claim:
        evidence = facts.get("annotation_evidence") or {}
        qualified_candidate = bool(re.search(r"候选|candidate", text, re.I))
        if (annotation_claim == "identification" or evidence.get("status") != "observed"
                or not qualified_candidate):
            conflicts.append("annotation_evidence_identity")
        elif qualified_candidate:
            counts = re.findall(r"(\d+)\s*(?:个|条)?\s*(?:谱库匹配|注释|库匹配)?\s*(?:候选|candidates?)", text, re.I)
            if any(int(count) not in {evidence.get("candidate_features"), evidence.get("candidate_rows")}
                   for count in counts):
                conflicts.append("annotation_evidence_identity")
    if (rule or facts.get("plot_type") in {"volcano", "heatmap_vip", "annotated_heatmap"}) and rule.get("effect_size_method") != "log2_mean_ratio":
        # Column names such as log2FC do not establish the mathematical estimand.
        if re.search(r"Log2?FC|log2.?fold|倍数变化|变化倍数|fold.change", text, re.I) and not re.search(
                r"不(?:是|等同|代表)|不能|非|not |unknown|未知", text, re.I):
            conflicts.append("effect_identity")
    if rule.get("effect_size_method") == "log2_mean_ratio" and re.search(
            r"变换.{0,8}均值.{0,4}差|difference of transformed means", text, re.I) and not re.search(
                r"不(?:是|等同|代表)|不能|非|not ", text, re.I):
        conflicts.append("effect_identity")
    if rule.get("use_fc_threshold") is False and re.search(
            r"效应量?阈值|效应量?门槛|倍数阈值|变化倍数显著|FC\s*(?:门槛|阈值|[><=])|effect.{0,12}(?:threshold|gate)|fold.change.{0,12}(?:threshold|cutoff)", text, re.I):
        if not re.search(r"未启用|未使用|不(?:采用|使用|应用|启用)|disabled|without|no effect|not applied", text, re.I):
            conflicts.append("disabled_effect_gate")
    axes = facts.get("axes") or {}
    ordinate_claims = re.findall(r"-?log10\s*[(（]\s*(padj|fdr|p-value|pvalue)\s*[)）]", text, re.I)
    if ordinate_claims and (facts.get("plot_type") == "volcano" or axes.get("status") == "observed") and (figure_local or re.search(r"轴|火山图|axis|ordinate|volcano", text, re.I)):
        actual = axes.get("y_probability")
        claimed = {"padj" if name.casefold() in {"padj", "fdr"} else "pvalue" for name in ordinate_claims}
        if actual is None or claimed != {actual} or axes.get("y_transform") == "identity":
            conflicts.append("actual_ordinate")
    if figure_local:
        if "heatmap" in str(facts.get("plot_type")):
            method = rule.get("effective_test_method", rule.get("test_method"))
            if (method in {None, "one_way_anova"}
                    and re.search(r"显著(?:高于|低于|升高|降低|上调|下调)", text)
                    and not re.search(r"不能|无法|不足以|未(?:提供|执行|进行)|不代表|假设|可能", text)):
                conflicts.append("omnibus_not_pairwise_significance" if method else "pairwise_significance_unverified")
            for claimed in re.findall(r"(\d+)\s*(?:个)?\s*(?:样本|samples?)", text, re.I):
                if facts.get("n_samples") is None or int(claimed) != facts["n_samples"]:
                    conflicts.append("matrix_sample_count")
            # 'top VIP' names a ranked display, not the producer's VIP-threshold subset.
            if facts.get("selection") == "vip_display_source" and re.search(
                    r"VIP.only|VIP\s*[><≥≤]|VIP阈值|满足.{0,8}VIP|VIP\s*筛选|VIP[- ]selected|VIP[- ]filtered", text, re.I) and not re.search(
                    r"未|没有|不(?:代表|是|等同)|not |without|no (?:VIP|threshold)", text, re.I):
                conflicts.append("display_selection_identity")
            # Distinguish the final colour scale from a valid preceding log transform.
            color_claim = re.search(r"颜色|色条|色标|color|colour|displayed values|heatmap values", text, re.I)
            mentions_log = re.search(r"log\s*(?:2|10)|对数|logarithm", text, re.I)
            mentions_zscore = re.search(r"z[ -]?scores?|标准化|标准分数", text, re.I)
            if (facts.get("row_scale") == "zscore" and color_claim and mentions_log
                    and not mentions_zscore and not re.search(r"不(?:是|等同|代表)|not |without", text, re.I)):
                conflicts.append("display_value_scale")
        for key, pattern in (("row_clustering", r"行聚类|row.cluster"),
                             ("column_clustering", r"列聚类|column.cluster")):
            if re.search(pattern, text, re.I) and facts.get(key) is not True and not re.search(
                    r"未|没有|unknown|未知|not |false|skipped", text, re.I):
                conflicts.append(key)
        if re.search(r"列按.{0,16}(?:排序|分组)|(?:sort|order).{0,16}(?:Group|group)", text, re.I):
            if facts.get("column_ordering") != "group" and not re.search(r"未|unknown|未知|not ", text, re.I):
                conflicts.append("column_ordering")
    return conflicts


def apply_execution_fact_fallback(parsed: dict, figures: list[dict], *, zh: bool = True) -> list[dict]:
    """Check observed prose sentence by sentence; preserve hypotheses and reference methods."""
    by_id = {str(fig.get("figure_id")): fig.get("execution_facts") or figure_execution_facts(fig)
             for fig in figures}
    by_source = {facts.get("source"): facts for facts in by_id.values() if facts.get("statistics") or facts.get("plot_type") in {"volcano", "heatmap_vip", "annotated_heatmap"}}
    corrections = []

    def visit(value, path, local=None):
        if isinstance(value, str):
            pieces = re.split(r"(?<=[。！？；;\n])", value)
            for i, piece in enumerate(pieces):
                if not piece.strip() or _non_observation(piece):
                    continue
                numeric_direction = bool(re.search(r"正向|负向|正效应|负效应|上调|下调|(?:negative|positive)\s+(?:effects?|features?|changes?)|upregulated|downregulated", piece, re.I) and
                                         re.search(r"\d+\s*(?:个|features?|rows?)|\d+\s*[><]\s*\d+", piece, re.I))
                if numeric_direction:
                    direction_sources = [local] if local is not None else list(by_source.values())
                    replacement = " ".join(f"来源 `{facts.get('source')}`：" + direction_sentence(facts, zh=zh)
                                           for facts in direction_sources if facts.get("direction_scopes"))
                    if replacement:
                        corrections.append({"path": path, "original": piece, "replacement": replacement,
                                            "conflicts": ["direction_scope_program_bound"]})
                        pieces[i] = replacement
                        continue
                render_claim = bool(re.search(r"行聚类|列聚类|row.cluster|column.cluster|列按.{0,16}(?:排序|分组)|(?:sort|order).{0,16}(?:Group|group)|热图|heatmap|颜色|色条|色标|colou?r", piece, re.I))
                axis_claim = bool(re.search(r"-?log10\s*[(（]\s*(padj|fdr|p-value|pvalue)\s*[)）]", piece, re.I))
                annotation_claim = _annotation_claim(piece)
                candidates = [local] if local is not None else (
                    [facts for facts in by_id.values() if "heatmap" in str(facts.get("plot_type"))
                     or facts.get("annotation_evidence", {}).get("status") == "observed"]
                    if annotation_claim else
                    [facts for facts in by_id.values() if "heatmap" in str(facts.get("plot_type"))]
                    if render_claim else [facts for facts in by_id.values() if facts.get("plot_type") == "volcano"]
                    if axis_claim else list(by_source.values()))
                check_render = local is not None or render_claim
                bad = [facts for facts in candidates if _conflicts(piece, facts, figure_local=check_render)]
                if bad:
                    # Unbound global prose cannot choose one of several producer-local methods.
                    bound = candidates if local is None else bad
                    replacement = " ".join((f"来源 `{facts.get('source')}`：" +
                                             (annotation_sentence(facts, zh=zh) if "annotation_evidence_identity" in _conflicts(piece, facts, figure_local=check_render) else
                                              axis_sentence(facts, zh=zh) if "actual_ordinate" in _conflicts(piece, facts, figure_local=check_render) else _observed_method_sentence(facts, zh=zh)) +
                                             (render_sentence(facts, zh=zh) if check_render and any(
                                                 key in _conflicts(piece, facts, figure_local=True)
                                                 for key in ("row_clustering", "column_clustering", "column_ordering")) else ""))
                                            for facts in bound)
                    if any({"omnibus_not_pairwise_significance", "pairwise_significance_unverified"} & set(_conflicts(
                            piece, facts, figure_local=check_render)) for facts in bad):
                        replacement += (" 热图色阶仅描述相对丰度，组对显著性须有对应组对检验支持。" if zh
                                        else " Heatmap colours describe relative abundance; pairwise significance needs a corresponding test.")
                    corrections.append({"path": path, "original": piece, "replacement": replacement,
                                        "conflicts": sorted({key for facts in bad for key in _conflicts(piece, facts, figure_local=check_render)})})
                    pieces[i] = replacement
            return "".join(pieces)
        if isinstance(value, list):
            return [visit(item, f"{path}[{index}]", local) for index, item in enumerate(value)]
        if isinstance(value, dict):
            if value.get("type") in {"hypothesis", "reference", "recommendation"}:
                return value
            scoped = by_id.get(str(value.get("figure_id")), local)
            return {key: visit(item, f"{path}.{key}", scoped) if key not in {"figure_id", "source", "type"} else item
                    for key, item in value.items()}
        return value
    for key in ("summary", "key_findings", "figure_interpretations", "analysis_role", "scientific_value", "application_value", "limitations", "next_steps", "claims"):
        if key in parsed:
            parsed[key] = visit(parsed[key], key)
    return corrections
