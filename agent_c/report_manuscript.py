"""Evidence-bound manuscript composition shared by model and request assembly.

This module reads supplied text references and presents existing facts; it never
fits models, selects features, or treats reference-paper results as run facts.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

_PRIVATE_TEXT = re.compile(
    r"(?:(?<![\w)])/[^\s，；。]+|[A-Za-z]:\\\S+|(?:steps|inputspace|outputspace)/\S+|"
    r"(?:数据路径|metadata\s*CSV\s*路径|参考文献/资料)\s*[:：])",
    re.I,
)
_OPERATIONS = re.compile(
    r"^(?:(?:请)?(?:生成|制定|执行|运行|保存|撰写|输出).{0,12}(?:计划|报告|图片|图表)|"
    r"(?:please\s+)?(?:generate|create|execute|save|write)\s+(?:an?\s+|the\s+)?"
    r"(?:analysis\s+|scientific\s+)?(?:plan|report|figures?))[。.!！]*$",
    re.I,
)


def sanitize_user_text(text: str) -> str:
    """Replace path tokens while keeping surrounding research and figure requests."""
    quoted_path = r"""(["'])(?:/|[A-Za-z]:[\\/]|(?:steps|inputspace|outputspace)/)[^"'\n]+\1"""
    redacted = re.sub(quoted_path, "[path]", text)
    return re.sub(
        r"(?<![A-Za-z0-9_/:])(?:/(?!/)|[A-Za-z]:[\\/]|(?:steps|inputspace|outputspace)/)"
        r"""[^\s"'，；。！？、,;()（）<>]+""",
        "[path]", redacted, flags=re.I,
    )


def research_context(text: str) -> dict:
    """Extract labelled science fields without discarding unlabelled prose."""
    objective, description, references = [], [], []
    mode = "objective"
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        # The Web goal composer also uses standalone headings such as 【数据描述】.
        line = re.sub(r"^【([^】]+)】\s*[:：]?\s*", r"\1：", line)
        hit = re.match(
            r"^(分析目标|研究目标|研究问题|objective|research question|数据描述|data description|"
            r"参考文献/资料|参考文献|参考资料|references?)\s*[:：]\s*(.*)",
            line,
            re.I,
        )
        if hit:
            label, line = hit.groups()
            mode = (
                "references"
                if re.search(r"参考|reference", label, re.I)
                else "description"
                if re.search(r"描述|description", label, re.I)
                else "objective"
            )
        else:
            field = re.match(
                r"^(?:数据路径|metadata\b[^：:]*路径|data\s*(?:path|directory)|metadata\s*(?:path|csv)|"
                r"路径|\[已上传附件\])\s*[:：]?\s*",
                line, re.I,
            )
            if field:
                line = sanitize_user_text(line[field.end():])
                line = line.removeprefix("[path]").lstrip(" ,;，；。")
                if not line:
                    continue
        if _OPERATIONS.match(line):
            continue
        if mode == "references":
            references.append(line)
        elif mode == "description":
            description.append(sanitize_user_text(line))
        elif mode == "objective":
            objective.append(sanitize_user_text(line))
    return {
        "objective": "\n".join(objective),
        "description": "\n".join(description),
        "references": "\n".join(references),
    }


def local_reference_evidence(raw: str, *, enabled: bool) -> dict:
    """Read only explicit text sources; no recursive discovery, OCR or indexing."""
    evidence: dict = {"text": "", "sources": [], "errors": [], "mode": "supplied" if enabled else "disabled"}
    if not enabled:
        return evidence
    supplied = research_context(raw)["references"]
    paths = re.findall(r"(?:\"([^\"]+)\"|'([^']+)'|(/[^\n]+))", supplied)
    seen = set()
    for match in paths:
        path = Path(next(x for x in match if x).strip().rstrip("。;；")).expanduser()
        if path.is_dir():
            primary = path / "main.md"
            candidates = [primary] if primary.is_file() else sorted(path.glob("*.md"))
            if len(candidates) != 1:
                evidence["errors"].append({"source": str(path), "reason": "text_source_not_unique"})
                continue
            path = candidates[0]
        if path.suffix.lower() not in {".md", ".markdown", ".txt"}:
            evidence["errors"].append({"source": str(path), "reason": "text_source_required"})
            continue
        if str(path.resolve()) in seen:
            continue
        seen.add(str(path.resolve()))
        try:
            body = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            evidence["errors"].append({"source": str(path), "reason": type(exc).__name__})
            continue
        sid = f"L{len(evidence['sources']) + 1}"
        # Preserve source lines; only background is eligible for introduction.
        lines = body.splitlines()
        headings = [x.lstrip("# ").strip("* ") for x in lines if x.startswith("#")]
        title = max(headings[:3], key=len) if headings else path.stem
        background, active = [], False
        for number, line in enumerate(lines, 1):
            if line.startswith("#"):
                active = bool(re.search(r"introduction|background|引言|背景", line, re.I))
            if active and line.strip():
                background.append(f"{number}: {line}")
        source = {
            "source_id": sid,
            "title": title,
            "source_path": str(path.resolve()),
            "sha256": hashlib.sha256(body.encode()).hexdigest(),
            "source_type": "user_supplied",
        }
        evidence["sources"].append(source)
        evidence["text"] += f"\n[{sid}] {title}\nBackground source lines:\n" + "\n".join(background)[:10000] + "\n"
    return evidence


def writing_context(context: dict) -> dict:
    """Deduplicate producer audits in requests; retain full evidence on disk.

    A real 94-figure report repeated the same execution record in three places,
    producing a 2.6-million-character request. Keep all figure IDs and actual
    aggregate facts, with one method record per producer and explicit list
    projections. No numerical evidence is inferred from a preview.
    """
    from agent_c.report_insights import _compact_model_audit

    def compact(value):
        if isinstance(value, dict):
            return {
                k: compact(v)
                for k, v in value.items()
                if k
                not in {
                    "by_source",
                    "differential_statistics",
                    "input_label_provenance",
                    "raw_value",
                    "per_feature_audit",
                    "feature_ids",
                    "selected_feature_ids",
                    "input_feature_ids",
                    "source_path",
                    "source_sha256",
                    "full_significance_rule",
                    "simca_result_significance_rule",
                }
            }
        if isinstance(value, list) and len(value) > 12:
            return {
                "item_count": len(value),
                "omitted_items": len(value) - 5,
                "sha256": hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                "preview": [compact(v) for v in value[:5]],
            }
        if isinstance(value, list):
            return [compact(v) for v in value]
        return value

    projected = dict(context)
    figures: list[dict] = []
    producers: dict[str, dict] = {}
    producer_ids: dict[str, str] = {}
    for fig in context.get("figures") or []:
        execution = fig.get("execution_facts") or {}
        source = execution.get("source")
        if source:
            pid = producer_ids.setdefault(source, f"P{len(producer_ids) + 1}")
            producers.setdefault(
                pid,
                {
                    "source": source,
                    **compact(
                        {
                            k: v
                            for k, v in execution.items()
                            if k in {"statistics", "counts", "axes", "source_status", "annotation_evidence"}
                        }
                    ),
                },
            )
        else:
            pid = None
        stats = compact((fig.get("data_narrative") or {}).get("stats") or {})
        figures.append(
            {
                "figure_id": fig.get("figure_id"),
                "plot_type": fig.get("plot_type"),
                "status": fig.get("status"),
                "producer": pid,
                "data_narrative": {"stats": stats},
                "facts": [
                    _reader_fact(t) for t in (fig.get("data_narrative") or {}).get("bullets") or [] if _reader_fact(t)
                ][:5],
                "vision_observation": fig.get("vision_observation") or {},
                "image_geometry": fig.get("image_geometry") or {},
                "has_internal_panels": fig.get("has_internal_panels", False),
            }
        )
    projected["figures"] = figures
    projected["figure_deterministic_facts"] = {
        fid: compact({k: v for k, v in facts.items() if k != "execution"})
        for fid, facts in (context.get("figure_deterministic_facts") or {}).items()
    }
    projected["source_facts"] = {
        k: compact(v) for k, v in (context.get("source_facts") or {}).items() if not isinstance(v, (dict, list))
    }
    assessment = context.get("method_assessment") or {}
    projected["method_assessment"] = {
        k: compact(v)
        for k, v in assessment.items()
        if k
        in {
            "execution_status",
            "execution_counts",
            "method_status",
            "execution_method_facts",
            "statistical_selections",
            "candidate_quality",
            "scope_coverage",
            "feature_entities",
            "method_conflicts",
            "limitations",
            "read_errors",
        }
    }
    # Each statistical selection already carries its producer-local rule.
    projected["method_assessment"]["statistical_selections"] = [
        {**compact(s), "differential_statistics": compact(s.get("differential_statistics") or {})}
        for s in assessment.get("statistical_selections") or []
    ]
    projected["method_assessment"]["producer_execution"] = producers
    if assessment.get("execution_method_facts"):
        projected["method_assessment"]["execution_method_facts"] = compact(
            {
                k: v
                for k, v in assessment["execution_method_facts"].items()
                if k in {"actual", "ambiguous", "conflicts", "planned_not_executed", "status"}
            }
        )
    # Keep explicit method-audit input in small/legacy callers, including its
    # omission metadata. Real runs use the producer records above instead.
    if not producers and assessment.get("execution_audits"):
        projected["method_assessment"]["execution_audits"] = _compact_model_audit(assessment["execution_audits"])
    return projected


def validate_sections(sections, figures: list[dict], source_facts: dict) -> list[str]:
    """Validate the complete manuscript contract before accepting model prose."""
    if not isinstance(sections, dict):
        return ["manuscript_sections missing"]
    errors = []
    for key in ("abstract", "introduction", "methods", "discussion", "conclusion"):
        if not isinstance(sections.get(key), str) or not sections[key].strip():
            errors.append(f"{key} missing")
    blocks = sections.get("results")
    if not isinstance(blocks, list) or not blocks:
        return errors + ["results blocks missing"]
    allowed = {str(f.get("figure_id")) for f in figures}
    refs = set(source_facts) | {f"figure:{fid}/data_narrative" for fid in allowed}
    figures_by_id = {str(f.get("figure_id")): f for f in figures}
    for i, block in enumerate(blocks):
        if not isinstance(block, dict):
            errors.append(f"results[{i}] invalid")
            continue
        if not block.get("title") or not block.get("text"):
            errors.append(f"results[{i}] prose missing")
        if re.search(r"不能[^。；]{0,8}(?:说明|证明)|(?:不是|并非)[^。；]{0,40}而是", str(block.get("text") or "")):
            errors.append(f"results[{i}] move generic interpretation boundaries to discussion")
        fids = block.get("figure_ids") or []
        erefs = block.get("evidence_refs") or []
        if not isinstance(fids, list) or any(fid not in allowed for fid in fids):
            errors.append(f"results[{i}] unknown figure")
        if not isinstance(erefs, list) or not erefs or any(ref not in refs for ref in erefs):
            errors.append(
                f"results[{i}] unknown evidence: evidence_refs must be a nonempty list using only "
                f"these exact IDs: {json.dumps(sorted(refs), ensure_ascii=False)}. "
                "Every result block, including blocks without figures, requires source evidence. "
                "Move unsupported scope/method commentary to discussion or remove the block; "
                "never invent a citation or attach an unrelated source."
            )
        elif isinstance(fids, list):
            for ref in erefs:
                if ref.startswith("figure:") and ref.split("/", 1)[0][7:] not in fids:
                    errors.append(f"results[{i}] evidence/figure scope mismatch")
            # Reuse producer-derived figure facts, scoped to the cited evidence.
            from agent_c.report_insights import _figure_deterministic_facts, _figure_fact_conflicts

            if len(fids) == 1 and fids[0] in figures_by_id:
                text = str(block.get("text") or "")
                sentences = re.split(r"(?<=[。！？])|(?<=[.!?])\s+", text)
                figure_claims = []
                for index, sentence in enumerate(sentences):
                    if not re.search(r"图\s*\d|figure\s*\d|热图|heatmap|绘制|展示", sentence, re.I):
                        continue
                    # Resolve explicit local references without borrowing unrelated global selections.
                    if (index and re.search(r"这些(?:差异)?(?:特征|变量|代谢物)|上述(?:特征|选集)|该集合|其丰度|(?:these|those) features", sentence, re.I)
                            and not re.search(r"联合|joint|VIP", sentence, re.I)):
                        sentence = sentences[index - 1] + sentence
                    figure_claims.append(sentence)
                conflicts = [reason for claim in (figure_claims or [text])
                             for reason in _figure_fact_conflicts(
                                 claim, _figure_deterministic_facts(figures_by_id[fids[0]]))]
                errors.extend(f"results[{i}] {reason}" for reason in conflicts)
    for key, value in sections.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        # evidence IDs may contain '/', so inspect prose separately.
        if key == "results":
            text = "\n".join(str(b.get("title", "")) + str(b.get("text", "")) for b in blocks if isinstance(b, dict))
        if key in {"abstract", "conclusion"}:
            diagnostics = re.findall(r"(?<![a-z])(?:R(?:²|2)[XY]?|Q(?:²|2)|BER|RMSE|AUROC)\s*(?:[=:：]|为|of|was)?\s*[-+]?\d", text, re.I)
            if len(diagnostics) >= 3 or re.search(r"finite\(vip\)|n_permutations\s*=", text, re.I):
                errors.append(f"{key}: summarize the observed finding and move the diagnostic list to the audit")
        if _PRIVATE_TEXT.search(text) or "请生成分析计划" in text:
            errors.append(f"{key} contains task/path text")
        if re.search(r"(?:^|\n)#{1,4}\s*统计结果|PDF 碰撞检查|来源步骤：|作图规范：", text):
            errors.append(f"{key} contains audit prose")
    return list(dict.fromkeys(errors))


def _reader_fact(text: str) -> str:
    """Drop technical bookkeeping sentences, keep observed zero/negative results."""
    # Remove a trailing provenance sentence without discarding its observation.
    text = re.split(r"(?:。|\.\s+)\s*(?:来源|Source)\s*[:：]", str(text), maxsplit=1, flags=re.I)[0].strip()
    if _PRIVATE_TEXT.search(text) or re.search(
        r"\.(?:csv|json|txt)\b|vip_display_source|坐标轴使用|列存在|文件计数|^来源[:：]|"
        r"VIP.{0,6}最高若干|(?:R2Y|Q2|R²Y|Q²)\s*[:=为]?\s*\d+\.\d{5,}", text, re.I
    ):
        return ""
    return text.rstrip("。")


def _lead_fact(finding: dict) -> str:
    facts = list(filter(None, (_reader_fact(f["text"]) for f in finding.get("facts") or [])))
    # Pick an intact observation. Keep qualifiers, negative results and scope
    # attached; deleting individual clauses can reverse their scientific meaning.
    observation = re.compile(r"未发现|无显著|重叠|聚集|入选|升高|降低|高于|低于|候选注释|overlap|higher|lower|no significant|selected", re.I)
    return next((fact for fact in facts if observation.search(fact)), facts[0] if facts else "")


def evidence_blocks(findings: list[dict], *, zh: bool) -> list[dict]:
    """Compact offline evidence, grouped by scientific subject and producer scope."""
    groups: dict = {}
    themes = {
        "pca": ("整体样本结构", "Overall sample structure"),
        "hca": ("整体样本结构", "Overall sample structure"),
        "pls": ("监督模型与分组特征", "Supervised models and group profiles"),
        "vip": ("差异特征及丰度模式", "Differential features and abundance patterns"),
        "heatmap": ("差异特征及丰度模式", "Differential features and abundance patterns"),
        "volcano": ("差异特征及丰度模式", "Differential features and abundance patterns"),
        "abundance": ("差异特征及丰度模式", "Differential features and abundance patterns"),
        "network": ("谱相似网络与候选注释", "Spectral networks and candidate annotations"),
        "chemical": ("候选化学类别", "Candidate chemical classes"),
    }
    for finding in findings:
        pt = str(finding.get("plot_type") or "")
        theme = next((v for k, v in themes.items() if k in pt), ("其他观测结果", "Other observations"))[0 if zh else 1]
        group = groups.setdefault(theme, {"title": theme, "sentences": [], "figure_ids": [], "evidence_refs": []})
        fid = str(finding.get("figure_id") or "")
        # One contribution per source/plot type; preserve distinct biological scopes.
        text = _lead_fact(finding)
        if text and text not in group["sentences"]:
            if len(group["sentences"]) >= 4:
                continue
            group["sentences"].append(text)
            group["evidence_refs"].append(f"figure:{fid}/data_narrative")
        if text and finding.get("image") and fid not in group["figure_ids"]:
            group["figure_ids"].append(fid)
    return [
        {
            "title": g["title"],
            "text": ("。" if zh else " ").join(g["sentences"]) + ("。" if zh else ""),
            "figure_ids": g["figure_ids"],
            "evidence_refs": g["evidence_refs"],
        }
        for g in groups.values()
        if g["sentences"]
    ]


def method_prose(presentation: dict, *, zh: bool) -> str:
    """Use existing scientific labels rather than raw audit parameter keys."""
    sentences = []
    # Keep the analysis and its decision rule; fold counts, software settings
    # and diagnostics remain available verbatim in the presentation audit.
    items = [i for i in presentation.get("method_items") or []
             if re.fullmatch(r"method_(?:transform|scaling|univariate_test|multiple_testing|vip)(?:_\d+)?", i.get("id", ""))]
    for section in presentation.get("statistics") or []:
        if section.get("id") == "univariate":
            items.extend(i for i in section.get("items") or []
                         if re.match(r"univariate_(?:test|contrast|significance|effect_gate)_", i.get("id", ""))
                         and not i.get("evidence_gap"))
    if not items:
        items = [i for i in presentation.get("method_items") or [] if not i.get("evidence_gap")][:1]
    for item in items:
        label, value = item.get("label", ""), item.get("display_value", "")
        if re.search(r"[（(]steps/", label):
            continue  # ambiguous producer-specific values remain in the audit
        sentence = f"{label}：{value}" if zh else f"{label}: {value}"
        if sentence not in sentences and not _PRIVATE_TEXT.search(sentence):
            sentences.append(sentence)
    return ("；" if zh else "; ").join(sentences) + ("。" if zh and sentences else "." if sentences else "")


def statistical_blocks(presentation: dict, *, zh: bool) -> list[dict]:
    """Existing validation values stay readable when no plot is available."""
    blocks = []
    for section in presentation.get("statistics") or []:
        if section.get("id") != "model_validation":
            continue
        items = [item for item in section.get("items") or [] if item.get("display_value")]
        if not items:
            continue
        by_id = {item.get("id"): item for item in items}
        score = by_id.get("model_Q2")
        if score:
            value = score["display_value"]
            text = (f"模型在本批样本中的内部验证 Q² 为 {value}。独立样本的预测表现需另行评估。"
                    if zh else f"Internal validation yielded a Q² of {value}. Performance on independent samples requires separate evaluation.")
        else:
            observed = next((item for item in items if not item.get("evidence_gap")), None)
            if not observed:
                continue
            text = f"{observed['label']}{'为' if zh else ': '}{observed['display_value']}{'。' if zh else '.'}"
        blocks.append(
            {
                "title": "模型内部验证" if zh else "Internal model validation",
                "text": text,
                "figure_ids": [],
                "evidence_refs": [i.get("source") for i in items if i.get("source")],
            }
        )
    return blocks


def reader_caption(finding: dict, *, zh: bool) -> str:
    """Scientific caption only; complete technical captions remain in findings."""
    types = {
        "pca": ("主成分分析得分图", "Principal component score plot"),
        "hca_dendrogram": ("样本层次聚类", "Sample hierarchical clustering"),
        "chemical_class_bar": ("候选化学类别分布", "Candidate chemical class distribution"),
        "plsda": ("PLS-DA 得分图", "PLS-DA score plot"),
        "oplsda": ("OPLS-DA 得分图", "OPLS-DA score plot"),
        "plsda_permutation": ("PLS-DA 标签置换检验", "PLS-DA label permutation test"),
        "oplsda_permutation": ("OPLS-DA 标签置换检验", "OPLS-DA label permutation test"),
        "volcano": ("组间差异特征火山图", "Volcano plot of between-group feature differences"),
        "vip_bar": ("模型变量重要性", "Variable importance in the fitted model"),
        "annotated_network": ("谱相似网络及候选结构", "Spectral similarity network and candidate structures"),
        "annotated_heatmap": ("入选特征丰度分布", "Selected-feature abundance patterns"),
    }
    pt = str(finding.get("plot_type") or "")
    title = types.get(pt, (pt.replace("_", " "), pt.replace("_", " ")))[0 if zh else 1]
    stats = next((f.get("stats") for f in finding.get("facts") or [] if f.get("stats")), {}) or {}
    groups = stats.get("groups") or {}
    if groups:
        title += "；" + "，".join(f"{g} (n={n})" for g, n in groups.items())
    return title + ("。" if zh else ".")


def render_results(model: dict, *, zh: bool) -> list[str]:
    if model.get("figure_layout", {}).get("version") == 1:
        from agent_c.report_layout import render_layout_results

        return render_layout_results(model, zh=zh)
    findings = {f["figure_id"]: f for f in model.get("findings") or []}
    blocks = (model.get("manuscript_sections", {}).get("results") or {}).get("blocks") or []
    lines: list[str] = []
    shown: dict[str, int] = {}
    for block in blocks:
        for fid in block.get("figure_ids") or []:
            if fid not in shown and fid in findings and findings[fid].get("image"):
                shown[fid] = len(shown) + 1
    emitted = set()
    for block in blocks:

        def renumber(match):
            fid = "Figure " + match[1]
            return (("图 " if zh else "Figure ") + str(shown[fid])) if fid in shown else match[0]

        text = re.sub(r"(?:Figure\s*|图\s*)(\d+)", renumber, block["text"])
        numbers = [shown[fid] for fid in block.get("figure_ids") or [] if fid in shown]
        if numbers and not re.search(r"图\s*\d|Figure\s*\d", text):
            text += ("（图 " if zh else " (Figures ") + ", ".join(map(str, numbers)) + ("）。" if zh else ").")
        lines += [f"### {block['title']}", "", text, ""]
        for fid in block.get("figure_ids") or []:
            if fid in emitted or fid not in shown:
                continue
            emitted.add(fid)
            f = findings[fid]
            label = f"图 {shown[fid]}" if zh else f"Figure {shown[fid]}"
            lines += [f"![{label}]({f['image']})", "", f"**{label}** {reader_caption(f, zh=zh)}", ""]
    return lines
