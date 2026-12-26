"""Classify workspace images within one run. Display labels never grant editing capabilities."""
from __future__ import annotations

import hashlib
import json
import logging
from agent_c.delivery_history import active_results_root, current_delivery
from src.active_artifacts import allowed_run_roots, current_artifact_paths, is_invalidated_artifact, resolve_run_source_path
from src.run_directories import TIMESTAMP_PATTERN
from .session_storage import readonly_workspace
from pathlib import Path

from agent_c.plotting.gallery import CATEGORIES, REGISTRY, TYPES, check_label, clean
from agent_c.report_edits import edit_digest
from .plot_edit_registry import get_plot_spec, plot_spec_data_ready


def _record(path):
    if path.is_symlink() or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        json.dumps(data, allow_nan=False)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def _matches(path, digest):
    if not isinstance(digest, str) or len(digest) != 64:
        return False
    try:
        with path.open("rb") as stream:
            h = hashlib.sha256()
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                h.update(block)
        return h.hexdigest() == digest
    except OSError:
        return False


def _pages(rows):
    for row in rows:
        if not isinstance(row, dict):
            continue
        pages = row.get("pages")
        for page in [row, *(pages if isinstance(pages, list) else [])]:
            if not isinstance(page, dict):
                continue
            rel = page.get("rel") or page.get("png")
            if page is row:
                yield row
            else:
                item = dict(row, rel=rel, sha256=page.get("sha256"), svg=page.get("svg"))
                item.pop("png", None)
                yield item


def confirmed_binding(root, image):
    """按交付记录核对全部登记表和指纹，不按编号图名找表。"""
    if image.parent.name != "figures" or image.parent.parent.parent.name != "agent_c_output":
        return None
    from agent_c.plotting.plot_edit_registry import TABLE_COMPANIONS, TABLE_PLOT_TYPES, resolve_plot_data_file

    out = image.parent.parent
    run = out.parent.parent
    manifest = out / "agent_c_manifest.json"
    if not run.is_relative_to(root) or manifest.resolve() != manifest or image.resolve() != image:
        return None
    rows = _record(manifest).get("figures")
    if not isinstance(rows, list):
        return None
    selected = [row for row in rows if isinstance(row, dict) and row.get("rel") == image.relative_to(out).as_posix()]
    if len(selected) != 1:
        return None
    row = selected[0]
    hashes = row.get("sha256")
    if (row.get("panels") or len(row.get("pages") or []) > 1 or not isinstance(hashes, dict)
            or not _matches(image, hashes.get("png"))):
        return None
    inputs = row.get("input_sources")
    kind = row.get("plot_type")
    spec = get_plot_spec(kind) if isinstance(kind, str) else None
    if not spec or not isinstance(inputs, list) or not inputs:
        return None
    paired = kind == "mass2motif_association" or (
        kind == "heatmap_vip" and row.get("heatmap_presentation") == "vip_ranked_columns"
    )
    if kind not in TABLE_PLOT_TYPES and not paired and (len(inputs) != 1 or len(spec.data_files) != 1):
        return None
    allowed_roots = allowed_run_roots(run)
    tables = []
    for source in inputs:
        if not isinstance(source, dict):
            return None
        try:
            table = resolve_run_source_path(run, source, allowed_roots=allowed_roots)
        except ValueError:
            return None
        if not _matches(table, source.get("sha256")):
            return None
        tables.append(table)
    table = tables[0]
    selected_config = {}
    if kind in TABLE_PLOT_TYPES:
        companion = TABLE_COMPANIONS.get(kind)
        if (table.name not in spec.data_files or len(tables) > 2 or
                any(is_invalidated_artifact(item) for item in tables)):
            return None
        if len(tables) == 2 and (not companion or tables[1] != table.parent / companion
                                 or not inputs[0].get("owner") or inputs[1].get("owner") != inputs[0]["owner"]):
            return None
        selected_config.update(source_file=table.name, table_companion=companion if len(tables) == 2 else "")
        for key in ("metrics", "attributes", "assays", "language"):
            if key in row:
                selected_config[key] = row[key]
        transform = row.get("transform") or {}
        for key in ("figure_size", "font_size", "legend"):
            if key in transform:
                selected_config[key] = transform[key]
    elif paired:
        required = spec.data_files
        if kind == "heatmap_vip":
            required = ("heatmap_top_vip_matrix.csv", "vip_scores.csv")
            selected_config.update(source_file=required[0], heatmap_presentation="vip_ranked_columns")
        expected = [resolve_plot_data_file(table.parent, name) for name in required]
        if len(tables) != len(expected) or set(tables) != set(expected):
            return None
    elif kind == "heatmap_vip":
        selected_config["source_file"] = table.name
    elif resolve_plot_data_file(table.parent, spec.data_files[0]) != table:
        return None
    if not plot_spec_data_ready(table.parent, spec, source_stem=image.stem, config=selected_config):
        return None
    return dict(**selected_config, plot_type=kind, source_rel=image.relative_to(root).as_posix(),
                data_dir=table.parent.relative_to(root).as_posix(), title=clean(row.get("title")))


def verified_images(root, names):
    """Use paths from this run's file list, scoped to the recording directory."""
    root = root.resolve()
    for name in sorted(names):
        record = root / name
        custom = record.name == "source.json" and record.parent.parent == root / "custom_figures"
        merged = name.endswith(".merge.json") and record.parent == root / "merged_figures"
        if not (custom or merged or record.name == "agent_c_manifest.json"):
            continue
        data = _record(record)
        rows = [data] if custom or merged else data.get("figures")
        if not isinstance(rows, list):
            continue
        if record.resolve() != record or not record.is_relative_to(root):
            continue
        seen = set()
        for row in _pages(rows):
            if not isinstance(row, dict):
                continue
            hashes = row.get("image_sha256" if custom or merged else "sha256")
            if not isinstance(hashes, dict):
                continue
            if custom or merged:
                stem = record.parent.name if custom else record.name[:-len(".merge.json")]
                png = record.parent / (stem + ".png")
            else:
                path = row.get("rel") or row.get("png")
                if not isinstance(path, str):
                    continue
                png = record.parent / path
            if png.suffix != ".png" or ".." in png.parts or not png.is_relative_to(record.parent):
                continue
            found = {}
            for ext in ("png", "svg"):
                image = png.with_suffix("." + ext)
                key = image.relative_to(root).as_posix()
                if ext == "svg" and not (custom or merged) and row.get("svg"):
                    if not isinstance(row["svg"], str) or record.parent / row["svg"] != image:
                        continue
                if key in names and image.resolve() == image and _matches(image, hashes.get(ext)):
                    found[ext] = key
            identity = (tuple(found.items()), clean(row.get("plot_type")), clean(row.get("title")), str(row.get("gallery")), str(row.get("transform")))
            if found and identity not in seen:
                seen.add(identity)
                yield found, row, custom, merged


def _display(kind="", category="", name="", groups=""):
    if kind in TYPES:
        category, zh, en = TYPES[kind]
    elif kind == "custom" and name:
        zh = en = name
    else:
        kind = ""
        zh, en = "图型待确认", "Unspecified type"
    return dict(category=category, type=kind, name=name, groups=groups,
                category_labels=CATEGORIES.get(category, ("未分类", "Unclassified")),
                type_labels=(zh, en))


def _from_record(row, custom, merged):
    if merged:
        options = row.get("options")
        paper = isinstance(options, dict) and options.get("layout") == "paper"
        return _display("paper_figure" if paper else "merged_figure")
    kind = "custom" if custom else clean(row.get("plot_type"))
    transform = row.get("transform")
    groups = transform.get("groups") if isinstance(transform, dict) else None
    group = " / ".join(filter(None, map(clean, groups))) if isinstance(groups, list) else ""
    if kind not in ("custom", "heatmap_custom"):
        return _display(kind, name=clean(row.get("title")), groups=group)
    label, errors = check_label(row.get("gallery"), kind == "heatmap_custom")
    if not errors:
        return _display(label["type"], label["category"], label["name"], group)
    category = label["category"]
    if kind == "heatmap_custom":
        category = "heatmap"
    elif category not in CATEGORIES or (label["type"] in TYPES and TYPES[label["type"]][0] != category):
        category = ""
    return _display(category=category, groups=group)


def _standard(path):
    try:
        kind = REGISTRY.plot_type_from_stem(path.stem, path.parent)
        info = _display(kind)
        spec = get_plot_spec(kind)
        if path.suffix == ".png" and spec:
            info["score"] = kind in ("pca", "plsda")
            info["semantic"] = plot_spec_data_ready(path.parent, spec, source_stem=path.stem)
        return info
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError):
        return _display()


IMAGE_SUFFIXES = {".png", ".svg", ".jpg", ".jpeg", ".webp", ".gif"}
STATUS_LABELS = {"history": "历史图片", "review": "待复核", "invalid": "已失效", "unknown": "来源未核实"}


class ImageScope:
    """单次请求共用当前运行、交付和来源记录。文件名和图型标签不能授予操作权限。"""

    def __init__(self, root):
        self.root = root.resolve()
        self.run = self.delivery = None
        self.artifacts = set()
        self.states = {}
        self.generated = set()
        try:
            run = active_results_root(self.root)
            if run != self.root and (run.parent != self.root or not TIMESTAMP_PATTERN.fullmatch(run.name)):
                return
            self.run = run
            self.artifacts = current_artifact_paths(run)
        except (ValueError, OSError) as exc:
            logging.getLogger(__name__).warning("当前分析记录不可用，保留图片查看：%s", exc)
        if self.run:
            try:
                self.delivery = current_delivery(self.run / "agent_c_output")
            except (ValueError, OSError) as exc:
                logging.getLogger(__name__).warning("当前报告版本不可用，保留图片查看：%s", exc)

    def status(self, name):
        if not isinstance(name, str) or not name:
            return "unknown"
        if name not in self.states:
            # 组合图和改图可能引用另一张图。循环引用不能验证通过。
            self.states[name] = "unknown"
            try:
                self.states[name] = self._status(Path(name))
            except (OSError, ValueError, RuntimeError, TypeError, KeyError) as exc:
                logging.getLogger(__name__).warning("无法核实图件 %s：%s", name, exc)
        return self.states[name]

    def _status(self, rel):
        path = self.root / rel
        if (rel.is_absolute() or ".." in rel.parts or path.suffix.lower() not in IMAGE_SUFFIXES
                or any(p.startswith(".") for p in rel.parts)):
            return "unknown"
        if is_invalidated_artifact(path) or not path.is_file() or path.resolve() != path:
            return "invalid"
        if "needs_review" in rel.parts:
            return "review"
        if readonly_workspace.get():
            return "history"
        folder = rel.parts[0]
        if folder == "custom_figures":
            if len(rel.parts) != 3 or path.stem != path.parent.name:
                return "unknown"
            record = _record(path.parent / "source.json")
            if record.get("source_kind") == "output":
                source = Path(record.get("source") or "")
                if source.is_absolute() or ".." in source.parts or "_invalidated" in source.parts:
                    return "invalid"
                if source.parts and TIMESTAMP_PATTERN.fullmatch(source.parts[0]) and self.root / source.parts[0] != self.run:
                    return "history"
                table = self.root / source
                if "agent_c_output" in source.parts and (not self.delivery or not table.is_relative_to(self.delivery)):
                    return "history"
                if table.resolve() != table or not _matches(table, record.get("sha256")):
                    return "invalid"
            return self._recorded_image(path, record)
        if folder == "edited_plots":
            return self._revision(path)
        if folder == "merged_figures":
            if len(rel.parts) != 2:
                return "unknown"
            record = _record(path.with_suffix(".merge.json"))
            sources = record.get("sources")
            hashes = record.get("source_sha256")
            if (not isinstance(sources, list) or len(sources) < 2 or not isinstance(hashes, dict)
                    or not all(isinstance(s, str) and s for s in sources) or set(sources) != set(hashes)):
                return "unknown"
            for source in sources:
                state = self.status(source)
                if state != "current":
                    return state
                if not _matches(self.root / source, hashes[source]):
                    return "invalid"
            return self._recorded_image(path, record)
        if TIMESTAMP_PATTERN.fullmatch(folder) and self.root / folder != self.run:
            return "history"
        if not self.run or not path.is_relative_to(self.run):
            return "unknown"
        local = path.relative_to(self.run)
        if local.parts[0] == "agent_c_output":
            if not self.delivery or not path.is_relative_to(self.delivery):
                return "history"
            if not path.is_relative_to(self.delivery / "figures") or "attempts" in local.parts:
                return "unknown"
            manifest = self.delivery / "agent_c_manifest.json"
            names = {p.relative_to(self.root).as_posix() for p in (manifest, path, path.with_suffix(".png"))}
            for pair, *_ in verified_images(self.root, names):
                if "png" in pair and rel.as_posix() in pair.values():
                    return "current"
            return "unknown"
        if path in self.artifacts:
            return "current"
        # 网页由本次已登记的结果表补画的图，须同时核对表和图片。
        config = _record(path.with_suffix(".plot_config.json"))
        table = config.get("generated_from")
        if isinstance(table, dict) and isinstance(table.get("file"), str):
            source = path.parent / table["file"]
            if (source.parent == path.parent and source in self.artifacts and _matches(source, table.get("sha256"))
                    and config.get("source_rel") in (rel.with_suffix(".png").as_posix(), local.with_suffix(".png").as_posix())
                    and config.get("record_sha256") == edit_digest(config)):
                state = self._recorded_image(path, config)
                if state == "current":
                    self.generated.add(rel.as_posix())
                return state
        return "unknown"

    @staticmethod
    def _recorded_image(path, record):
        hashes = record.get("image_sha256")
        if not isinstance(hashes, dict) or not hashes.get(path.suffix[1:]):
            return "unknown"
        return "current" if _matches(path, hashes[path.suffix[1:]]) else "invalid"

    def _revision(self, path):
        from .image_merge_registry import _checked_revision
        from .plot_versioning import _recorded_source

        if path.parent.parent != self.root / "edited_plots" or not path.parent.name.startswith("revision-"):
            return "history"
        png = path.with_suffix(".png")
        rel = png.relative_to(self.root).as_posix()
        source = _recorded_source(self.root, rel)
        state = self.status(source)
        if state != "current":
            return state
        if not _checked_revision(self.root, rel, source):
            return "invalid"
        if path != png:
            config = _record(png.with_suffix(".plot_config.json"))
            if path.suffix != ".svg" or not _matches(path, config.get("svg_sha256")):
                return "unknown"
        return "current"


class UnavailableImages(ValueError):
    def __init__(self, unavailable):
        self.unavailable = unavailable
        details = "、".join(f"{name}（{STATUS_LABELS[state]}）" for name, state in unavailable.items())
        super().__init__(f"以下图片目前只能查看。{details}")


def require_current_images(root, names):
    scope = ImageScope(root)
    unavailable = {name: state for name in names if (state := scope.status(name)) != "current"}
    if unavailable:
        raise UnavailableImages(unavailable)


def annotate_gallery(root: Path, files: list[dict]) -> list[dict]:
    root = root.resolve()
    by_name = {item["name"]: item for item in files}
    names = set(by_name)
    recorded = set()
    for pair, row, custom, merged in verified_images(root, names):
        info = _from_record(row, custom, merged)
        if not custom and not merged and "png" in pair:
            info["semantic"] = bool(confirmed_binding(root, root / pair["png"]))
            info["score"] = info["semantic"] and info["type"] in {"pca", "plsda"}
        for name in pair.values():
            if name in recorded and by_name[name]["gallery"] != info:
                by_name[name]["gallery"] = _display()
            else:
                by_name[name]["gallery"] = info
            recorded.add(name)
        if len(pair) == 2:
            by_name[pair["png"]]["vector"] = pair["svg"]
    edits = []
    for name, item in by_name.items():
        path = root / name
        if path.suffix.lower() not in IMAGE_SUFFIXES or "gallery" in item:
            continue
        folder = Path(name).parts[0]
        if folder == "edited_plots":
            edits.append((path, item))
            item["gallery"] = _display()
        elif folder == "merged_figures":
            item["gallery"] = _display(category="composite")
        elif folder == "custom_figures":
            item["gallery"] = _display()
        else:
            item["gallery"] = _standard(path)
    for path, item in edits:
        for suffix in (".editable.json", ".plotly.json", ".plot_config.json"):
            side = path.with_suffix(suffix)
            if side.relative_to(root).as_posix() not in names:
                continue
            record = _record(side)
            source = record.get("source_rel")
            original = by_name.get(source, {}).get("gallery") if isinstance(source, str) else None
            if not original or source.startswith("edited_plots/"):
                continue
            if "source_sha256" in record and not _matches(root / source, record["source_sha256"]):
                continue
            if suffix == ".plot_config.json":
                if (record.get("record_sha256") != edit_digest(record)
                        or not _matches(root / source, record.get("source_sha256"))
                        or original["type"] != record.get("plot_type")):
                    continue
                if path.suffix == ".png" and record.get("image_rel") == item["name"] and _matches(path, record.get("image_sha256")):
                    item["gallery"] = dict(original, source=source)
                    vector = path.with_suffix(".svg")
                    if _matches(vector, record.get("svg_sha256")):
                        item["vector"] = vector.relative_to(root).as_posix()
                elif path.suffix == ".svg" and _matches(path, record.get("svg_sha256")):
                    item["gallery"] = dict(original, source=source, semantic=False, score=False)
            elif (record.get("image_rel") == item["name"] and _matches(path, record.get("image_sha256"))
                  and record.pop("record_sha256", None) == edit_digest(record)):
                item["gallery"] = dict(original, source=source, semantic=False, score=False)
            break
    scope = ImageScope(root)
    for name, item in by_name.items():
        if "gallery" in item:
            item["image_status"] = scope.status(name)
    for png in scope.generated:
        vector = Path(png).with_suffix(".svg").as_posix()
        if png.endswith(".png") and vector in scope.generated:
            by_name[png]["vector"] = vector
    return files
