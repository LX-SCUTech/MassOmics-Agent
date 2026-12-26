"""Explicit, version-bound figure revisions. Never infer a replacement by filename."""
import base64
import hashlib
import io
import json
import re
import shutil
from pathlib import Path

from agent_c.b_handoff import read_document
from src.active_artifacts import allowed_run_roots, is_invalidated_artifact, resolve_run_source_path
from agent_c.plotting.plot_edit_registry import (
    TABLE_COMPANIONS, TABLE_PLOT_TYPES, get_plot_spec, resolve_plot_data_file,
)


def edit_digest(record):
    data = json.dumps({k: v for k, v in record.items() if k != "record_sha256"},
                      sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(data.encode()).hexdigest()


class _UnusableEdit(ValueError):
    """Same main table, but this edit has unverifiable inputs or grouping."""


def _check_sources(row, kind):
    refs = row["inputs"]
    inputs = row["input_sources"]
    if [t["id"] for t in inputs] != refs or len(set(refs)) != len(refs):
        raise _UnusableEdit("sources")
    if len(refs) == 1:
        if kind in TABLE_PLOT_TYPES:
            spec = get_plot_spec(kind)
            if spec is None or inputs[0].get("name") not in spec.data_files:
                raise _UnusableEdit("sources")
        return
    if kind in TABLE_PLOT_TYPES:
        spec = get_plot_spec(kind)
        companion = TABLE_COMPANIONS.get(kind)
        if (spec is None or len(refs) != 2 or inputs[0].get("name") not in spec.data_files
                or not companion or inputs[1].get("name") != companion
                or any(item.get("owner") != inputs[0].get("owner") for item in inputs[1:])
                or any(item.get("source_run", "") != inputs[0].get("source_run", "")
                       or Path(item.get("relative_path", "")).parent != Path(inputs[0].get("relative_path", "")).parent
                       for item in inputs[1:])):
            raise _UnusableEdit("sources")
        return
    links = row.get("execution_facts", {}).get("fact_refs_by_input", {})
    models = {k for k in links.get(refs[0], []) if k.startswith("models[")}
    if (kind not in {"pca", "plsda"} or row["plot_type"] != kind or len(models) != 1
            or any(t.get("owner") != inputs[0].get("owner") or not models.intersection(links.get(t["id"], ()))
                   for t in inputs[1:])):
        raise _UnusableEdit("sources")


def _candidate(root, source, row, image):
    folder = root / "edited_plots"
    revision = image.parent.parent == folder and re.fullmatch("revision-(?:editable|semantic)-[a-f0-9]{32}", image.parent.name)
    if ((image.parent != folder and not revision) or image.suffix != ".png"
            or image.resolve() != image or not image.is_file() or row.get("panels")):
        raise ValueError("请选择本会话的单图编辑版")
    records = [p for p in (image.with_suffix(".editable.json"), image.with_suffix(".plot_config.json"))
               if p.is_file()]
    if len(records) != 1 or records[0].is_symlink():
        raise ValueError("缺少唯一的编辑记录")
    record = records[0].read_bytes()
    config = json.loads(record)
    if not isinstance(config, dict) or not isinstance(config.get("source_rel"), str):
        raise ValueError("编辑记录缺少原图")
    if revision and (config.get("version") != 2 or config.get("record_sha256") != edit_digest(config)
                     or config.get("image_rel") != image.relative_to(root).as_posix()):
        raise ValueError("编辑记录与图片版本不符")
    original = root / config["source_rel"]
    if (not original.is_relative_to(root) or ".." in original.parts
            or original.resolve() != original or not original.is_file()
            or original.suffix != ".png" or config["source_rel"] != original.relative_to(root).as_posix()):
        raise ValueError("原图不属于当前会话")
    run = source.parent.parent
    semantic = records[0].name.endswith(".plot_config.json")
    if revision and semantic:
        from agent_c.plotting.journal_export import JOURNAL_DPI
        if config.get("export_dpi") != JOURNAL_DPI:
            raise ValueError("编辑图分辨率不是本项目统一的 600 PPI")
    if revision and (semantic != image.parent.name.startswith("revision-semantic-")
                     or config.get("source_sha256") != hashlib.sha256(original.read_bytes()).hexdigest()):
        raise ValueError("编辑版与原图不一致")
    if semantic:
        kind = config.get("plot_type")
        spec = get_plot_spec(kind) if isinstance(kind, str) else None
        if not spec or (kind not in ("volcano", "pca", "plsda") and kind not in TABLE_PLOT_TYPES) \
                or not original.is_relative_to(run):
            raise ValueError("无法核实此编辑图的数据来源")
        allowed_roots = allowed_run_roots(run)
        folder = root / config["data_dir"] if revision else original.parent
        if (folder.resolve() != folder or folder.is_symlink() or is_invalidated_artifact(folder)
                or not any(folder.is_relative_to(base) for base in allowed_roots)):
            raise ValueError("图件来源目录异常")
        table_name = str(config.get("source_file") or spec.data_files[0])
        table = resolve_plot_data_file(folder, table_name)
        if revision and (not table or config.get("input_sha256", {}).get(table.name)
                         != hashlib.sha256(table.read_bytes()).hexdigest()):
            raise ValueError("编辑版来源表已改变")
        inputs = row.get("input_sources") or []
        expected_first = resolve_run_source_path(run, inputs[0], allowed_roots=allowed_roots) if inputs else None
        if (not table or table.resolve() != table or row.get("plot_type") not in (kind, "custom")
                or expected_first is None or expected_first != table):
            raise ValueError("编辑图和报告图未使用同一份结果表")
        _check_sources(row, kind)
        if kind in TABLE_PLOT_TYPES:
            for src_item in row.get("input_sources") or []:
                path = resolve_run_source_path(run, src_item, allowed_roots=allowed_roots)
                if (path.parent != folder
                        or config.get("input_sha256", {}).get(path.name)
                        != hashlib.sha256(path.read_bytes()).hexdigest()):
                    raise ValueError("编辑图的表格来源已改变")
        if kind in {"pca", "plsda"} and (config.get("thresholds") or config.get("cluster")
                or config.get("size_by") or config.get("color_by") not in (None, "Group")):
            raise _UnusableEdit("groups")
    elif original != source / row["rel"] or not original.is_relative_to(source / "figures"):
        raise ValueError("编辑图不属于当前报告的指定原图")
    if image.stat().st_size > 50 * 1024 * 1024:
        raise ValueError("编辑图超过 50 MB")
    png = image.read_bytes()
    if revision and config.get("image_sha256") != hashlib.sha256(png).hexdigest():
        raise ValueError("编辑图内容已变化")
    return dict(figure_id=row["figure_id"], file=image.relative_to(root).as_posix(),
                digest=hashlib.sha256(hashlib.sha256(png).digest() + record).hexdigest(),
                png=png, config=config, semantic=semantic)


def _manifest(root, source, snapshot_id):
    if not source.resolve().is_relative_to(root) or source.resolve() != source:
        raise ValueError("报告版本路径异常")
    record = read_document(source, "agent_c_manifest.json")
    if not snapshot_id or record.get("snapshot_id") != snapshot_id:
        raise ValueError("报告已变化，请重新打开当前报告")
    return record


def edit_options(root, source, snapshot_id, *, rejected=None):
    record = _manifest(root, source, snapshot_id)
    choices = []
    folder = root / "edited_plots"
    if folder.is_symlink():
        return choices
    for image in sorted((*folder.glob("*.png"), *folder.glob("revision-editable-*/*.png"),
                         *folder.glob("revision-semantic-*/*.png"))):
        for row in record["figures"]:
            try:
                item = _candidate(root, source, row, image)
            except _UnusableEdit as exc:
                if rejected is not None:
                    rejected.append(dict(figure_id=row["figure_id"], file=image.name, reason=str(exc)))
                continue
            except (ValueError, OSError, KeyError, IndexError, TypeError, AttributeError):
                # An unrelated or incomplete edit is never a candidate for this figure.
                continue
            choices.append(dict(snapshot_id=snapshot_id, **{k: item[k] for k in ("file", "figure_id", "digest")}))
    return choices


def selected_edit(root, source, choice):
    record = _manifest(root, source, choice["snapshot_id"])
    row = next((r for r in record["figures"] if r["figure_id"] == choice["figure_id"]), None)
    if not row or Path(choice["file"]).is_absolute():
        raise ValueError("当前报告没有该图号")
    try:
        item = _candidate(root, source, row, root / choice["file"])
    except _UnusableEdit as exc:
        reason = "分组或筛选条件已改变" if str(exc) == "groups" else "无法核实全部输入的来源"
        raise ValueError(f"{reason}，不能用这张编辑图重写报告") from exc
    if item["digest"] != choice["digest"] or item["file"] != choice["file"]:
        raise ValueError("编辑图或配置已变化，请重新选择")
    return dict(item, snapshot_id=choice["snapshot_id"])


def _annotate(original, image, png):
    """Preserve approved vectors. Add only the new pixels in an empty region."""
    import pymupdf
    from PIL import Image, ImageChops
    from xml.etree import ElementTree as ET
    from agent_c.paper_figure import SVG, XLINK, _vector

    with Image.open(original) as before, Image.open(io.BytesIO(png)) as after:
        if before.size != after.size or after.format != "PNG":
            raise ValueError("编辑图尺寸或格式改变，无法核对原图")
        old, new = before.convert("RGB"), after.convert("RGB")
        if before.convert("RGBA").getchannel("A").tobytes() != after.convert("RGBA").getchannel("A").tobytes():
            raise ValueError("透明度改变，无法核对原图")
        box = ImageChops.difference(old, new).getbbox()
        if not box:
            raise ValueError("编辑图没有变化")
        channels = ImageChops.difference(old.crop(box), new.crop(box)).split()
        mask = ImageChops.lighter(ImageChops.lighter(*channels[:2]), channels[2]).point(lambda v: 255 if v else 0)
        background = before.convert("RGBA").crop(box)
        if any(channel.getextrema() != (255, 255) for channel in
               Image.composite(background, Image.new("RGBA", mask.size, "white"), mask).split()):
            raise ValueError("仅支持在原图空白区添加标注。涉及数据或覆盖原图时请用源表重绘")
        overlay = io.BytesIO()
        layer = new.crop(box)
        layer.putalpha(mask)
        layer.save(overlay, format="PNG")
        width, height = old.size
    x, y, right, bottom = box
    data = overlay.getvalue()
    with pymupdf.open(original.with_suffix(".pdf")) as pdf:
        if len(pdf) != 1:
            raise ValueError("无法核对多页编辑图")
        page = pdf[0]
        rect = pymupdf.Rect(x / width, y / height, right / width, bottom / height)
        rect *= pymupdf.Rect(0, 0, 1, 1).torect(page.rect)
        page.insert_image(rect, stream=data, keep_proportion=False)
        pdf.save(image.with_suffix(".pdf"))
    doc, w, h = _vector(original.with_suffix(".svg"))
    left, top, _, _ = map(float, doc.get("viewBox").replace(",", " ").split())
    ET.SubElement(doc, f"{{{SVG}}}image", {
        "x": str(left + w*x/width), "y": str(top + h*y/height), "width": str(w*(right-x)/width),
        "height": str(h*(bottom-y)/height), "preserveAspectRatio": "none",
        f"{{{XLINK}}}href": "data:image/png;base64," + base64.b64encode(data).decode()})
    image.with_suffix(".svg").write_bytes(ET.tostring(doc, encoding="utf-8"))
    image.write_bytes(png)
    return {"annotation_pixels": list(box), "scope": "graphic annotation only"}


def _volcano(config, table, image, inventory, row):
    from agent_c.plotting.plot_renderer import render_volcano_plot_png
    from agent_c.plotting.volcano_data import load_volcano_file, volcano_label_top_n

    audit = table.with_name("method_audit.json")
    if audit.is_symlink() or (audit.exists() and not any(
            item["path"] == str(audit) and item["owner"] in row["owners"] for item in inventory["files"])):
        raise ValueError("该图的统计审计未由同一分析步骤交接")
    frame, _, _, _ = load_volcano_file(table, config)
    axes = frame.attrs["rendered_axes"]
    lines = frame.attrs["reference_lines"]
    render_volcano_plot_png(table, config, image)
    view = dict(axes=axes, plotted_points=len(frame),
                label_limit=volcano_label_top_n(frame.attrs["label_layout_config"]),
                **frame.attrs["coverage"],
                classification=frame.attrs["classification"],
                highlighted_points=frame.attrs["coverage"]["displayed_significant"])
    return view, lines


def _table(config, row, image, inventory):
    """Re-render a table figure through the same C renderer used at delivery."""
    from agent_c.evidence_figures import render_table

    kind = config["plot_type"]
    _check_sources(row, kind)
    root = Path(inventory["results_dir"])
    allowed_roots = allowed_run_roots(root, inventory.get("plan"))
    inputs = [dict(source, path=resolve_run_source_path(root, source, allowed_roots=allowed_roots))
              for source in row.get("input_sources", ())]
    _rendered_kind, audit = render_table(dict(config, kind=kind), inputs, image, 1)
    return audit, {}


def _scores(config, item, image, facts):
    from agent_c.analysis_facts import rows, score_model
    from agent_c.plotting.paper_plot_helpers import ellipse_enabled
    from agent_c.plotting.plot_renderer import pca_score_groups, render_score_plot_png_from_payload, single_score_axis

    model = score_model(facts, item)
    if (config.get("thresholds") or config.get("cluster") or config.get("size_by")
            or config.get("color_by") not in ("Group", None)):
        raise ValueError("无法用本次模型记录核对分组或筛选条件")
    pca = config["plot_type"] == "pca"
    columns = [k for k in item["columns"] if re.fullmatch(r"PC\d+" if pca else r"comp\d+", k)]
    data = list(rows(item))
    names = [r["sample_id" if pca else "Sample"] for r in data]
    if pca:
        groups, group_roles = pca_score_groups(model, names, config, item["id"], single=len(columns) == 1)
    else:
        mapping = model.get("sample_groups")
        groups = [r["Group"] for r in data]
        if mapping and any(mapping.get(name) != group for name, group in zip(names, groups)):
            raise ValueError("编辑图与分析分组不一致")
    single = columns == (["PC1"] if pca else ["comp1"])
    if single:
        indices = [single_score_axis(config)]
    else:
        indices = [n - 1 for n in config["components"]]
        if len(indices) != 2 or len(set(indices)) != 2 or min(indices) < 0 or max(indices) >= len(columns):
            raise ValueError("无法核对编辑图的分量")
    scores = [[float(r[c]) for c in columns] for r in data]
    ratios = model.get("explained_variance_ratio", {})
    payload = dict(plot_type=config["plot_type"], samples=names, groups=groups, scores=scores,
                   axis_names=columns, ratios=[ratios[c]*100 if c in ratios else None for c in columns] if ratios else None)
    if pca:
        payload["group_roles"] = group_roles
    render_score_plot_png_from_payload(payload=payload, plot_config=config, output_path=image)
    ranges = {}
    for i in indices:
        values = [r[i] for r in scores]
        ranges[columns[i]] = [min(values), max(values)]
    return dict(axes=[columns[i] for i in indices], samples=len(names), total_samples=len(names),
                groups=model["groups"], ellipse_requested=not single and ellipse_enabled(config),
                observed_ranges=ranges), {}


def _verified_inputs(row, inventory, facts, kind):
    from agent_c.analysis_facts import rows, score_model

    _check_sources(row, kind)
    catalog = {i["id"]: i for i in inventory["files"]}
    refs = row["inputs"]
    item = catalog[refs[0]]
    allowed_roots = allowed_run_roots(inventory["results_dir"], inventory.get("plan"))
    for source in row["input_sources"]:
        current = catalog[source["id"]]
        resolved_source = resolve_run_source_path(inventory["results_dir"], source, allowed_roots=allowed_roots)
        if (current["owner"] != item["owner"] or item["owner"] not in row["owners"]
                or source.get("owner", item["owner"]) != item["owner"]
                or Path(current["path"]).resolve() != resolved_source):
            raise ValueError("编辑图的数据与报告原始输入不一致")
    if len(refs) > 1:
        if kind in TABLE_PLOT_TYPES:
            _check_sources(row, kind)
            primary = catalog[refs[0]]
            companion = TABLE_COMPANIONS.get(kind)
            if (not companion or len(refs) != 2 or catalog[refs[1]].get("name") != companion
                    or any(catalog[ref].get("owner") != primary.get("owner") for ref in refs[1:])):
                raise ValueError("无法核实表格图的辅助输入")
            return item
        model = score_model(facts, item)
        for ref in refs[1:]:
            if ref in {model.get("variance"), model.get("metadata")}:
                continue
            # Earlier C versions listed a second table solely for sample labels.
            aux = catalog[ref]
            if kind != "plsda" or not {"Sample", "Group"} <= set(aux.get("columns", [])):
                raise ValueError("无法核实编辑图的辅助输入")
            labels = {}
            for entry in rows(aux):
                if entry["Sample"] in labels:
                    raise ValueError("辅助分组表样本重复")
                labels[entry["Sample"]] = entry["Group"]
            if not model.get("sample_groups") or any(labels.get(n) != g for n, g in model["sample_groups"].items()):
                raise ValueError("辅助分组表与本次模型不一致")
    return item


def refresh_score_inputs(figures, inventory, facts):
    """Update only a new copy of an earlier built-in score plot and its panel links."""
    changed = set()
    for row in figures:
        if (row.get("plot_type") != "plsda" or row.get("renderer") not in {"score", "semantic_edit"}
                or len(row["inputs"]) != 2):
            continue
        item = _verified_inputs(row, inventory, facts, "plsda")
        if not {"Sample", "Group", "comp1"} <= set(item["columns"]):
            raise ValueError("原得分图缺少可核实的样本分组")
        row["inputs"] = [item["id"]]
        changed.add(row["figure_id"])
    if changed:
        from agent_c.report_execution_facts import bind_report_figures

        by_id = {row["figure_id"]: row for row in figures}
        for row in figures:
            if changed.intersection(row.get("panels", [])):
                row["inputs"] = list(dict.fromkeys(
                    ref for panel in row["panels"] for ref in by_id[panel]["inputs"]))
        bind_report_figures(figures, inventory, facts)


def apply_report_edit(edit, figures, inventory, facts, out, vision):
    from agent_c.evidence_figures import inspect_image, review_svg
    from agent_c.paper_figure import compose_approved_panels, normalize_paper_options
    from PIL import Image, ImageChops

    by_id = {r["figure_id"]: r for r in figures}
    row = by_id[edit["figure_id"]]
    folder = out / "attempts" / "report_edit"
    folder.mkdir(parents=True)
    image = folder / "figure.png"
    cfg = edit["config"]
    if edit["semantic"]:
        item = _verified_inputs(row, inventory, facts, cfg["plot_type"])
        if cfg["plot_type"] == "volcano":
            view, lines = _volcano(cfg, Path(item["path"]), image, inventory, row)
        elif cfg["plot_type"] in TABLE_PLOT_TYPES:
            item = _verified_inputs(row, inventory, facts, cfg["plot_type"])
            view, lines = _table(cfg, row, image, inventory)
        else:
            view, lines = _scores(dict(cfg, request=row.get("request", "")), item, image, facts)
        with Image.open(image) as rendered, Image.open(io.BytesIO(edit["png"])) as selected:
            if rendered.size != selected.size or any(ImageChops.difference(a, b).getbbox()
                    for a, b in zip(rendered.convert("RGBA").split(), selected.convert("RGBA").split())):
                raise ValueError("从本次真实数据重画的图与所选编辑图不一致，未替换")
            row.update(transform=view, plot_type=cfg["plot_type"], title=cfg.get("title") or row["title"],
                   renderer="table" if cfg["plot_type"] in TABLE_PLOT_TYPES else "semantic_edit",
                   display_edit={"scope": "display only", "reference_lines": lines})
    else:
        annotation = _annotate(Path(row["png"]), image, edit["png"])
        row["display_edit"] = {**row.get("display_edit", {}), **annotation}
    context = {k: facts[k] for k in ("objective", "user_figure_intent", "models", "statistics", "annotations", "pathways")}
    details = {k: row.get(k) for k in ("title", "purpose", "request", "inputs", "input_sources",
                                       "execution_facts", "transform", "display_edit")}
    row["quality"] = inspect_image(vision, image, dict(context, **details))
    row["edit_source"] = {k: edit[k] for k in ("file", "digest", "snapshot_id")}
    row.pop("reused_from", None)
    row["attempts"] = 1
    for ext in ("png", "pdf", "svg"):
        shutil.copyfile(image.with_suffix("." + ext), row[ext])
    for group in figures:
        if row["figure_id"] not in group.get("panels", []):
            continue
        panels = group["panels"]
        layout = normalize_paper_options({"panel_text_policy": "unify", **group["layout"]})
        svg, edits = compose_approved_panels(out, by_id, panels, layout)
        work = folder / "composition"
        work.mkdir()
        approved = {i: {k: by_id[i].get(k) for k in details} for i in panels}
        quality, png, pdf = review_svg(vision, svg, dict(context, approved_figures=approved,
                                                       layout=layout, panel_order=panels, panel_edits=edits), work)
        for ext, content in (("png", png), ("pdf", pdf), ("svg", svg)):
            Path(group[ext]).write_bytes(content)
        group.update(quality=quality, attempts=1, layout=layout, panel_edits=edits)
        if facts.get("composition", {}).get("panels") == panels:
            facts["composition"].update(layout=layout, panel_edits=edits)
        group.pop("reused_from", None)
