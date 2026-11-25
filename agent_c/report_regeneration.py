"""Reuse the recorded figure versions when updating a report."""
from __future__ import annotations

import json
from pathlib import Path


def _bound_edited_source(root: Path, figure: dict) -> str | None:
    """An upstream edit can have a different filename from the generated C panel."""
    data_dir = figure.get("data_dir")
    if not data_dir:
        return None
    producer = Path(data_dir).resolve()
    sources = set()
    for path in (root / "edited_plots").glob("*.plot_config.json"):
        try:
            config = json.loads(path.read_text(encoding="utf-8"))
            source = (root / config["source_rel"]).resolve()
            if (source.is_relative_to(root) and source.parent == producer
                    and config.get("plot_type") == figure.get("plot_type")):
                sources.add(source.relative_to(root).as_posix())
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return next(iter(sources)) if len(sources) == 1 else None


def load_report_snapshot(results: Path, output: Path) -> dict | None:
    manifest_path = output / "agent_c_manifest.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        records = manifest["figures"]
        if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
            raise ValueError("invalid figure list")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("已有图表清单无法读取，请恢复 agent_c_manifest.json 后再更新报告") from exc

    from web_frontend.backend.plot_versioning import find_effective_plot_rel

    root = results.resolve()
    figures = []
    for record in records:
        figure = dict(record)
        raw = figure.get("png")
        if not raw:
            figures.append(figure)
            continue
        path = Path(raw)
        if not path.is_absolute():
            path = root / path
        path = path.resolve()
        if not path.is_relative_to(root):
            raise ValueError("已有图表清单引用了当前会话以外的图片")
        version = find_effective_plot_rel(root, path.relative_to(root).as_posix())
        if not version.get("is_derived"):
            edited_source = _bound_edited_source(root, figure)
            if edited_source:
                version = find_effective_plot_rel(root, edited_source)
        rejected_fallback = (figure.get("plot_type") == "volcano"
                             and figure.get("status") == "copied_existing"
                             and "语义渲染失败" in str(figure.get("missing_reason") or ""))
        if version.get("is_derived"):
            path = (root / version["effective_rel"]).resolve()
            if not path.is_relative_to(root):
                raise ValueError("编辑版本引用了当前会话以外的图片")
        if not path.is_file() or (rejected_fallback and not version.get("is_derived")):
            figure["status"] = "missing_data"
            if not rejected_fallback:
                figure["missing_reason"] = "已有图片文件缺失，请恢复图片或明确要求重新出图"
            for key in ("png", "svg", "pdf"):
                figure.pop(key, None)
        else:
            figure["png"] = str(path)
            svg = path.with_suffix(".svg")
            figure["svg"] = str(svg) if svg.is_file() else None
            if version.get("is_derived"):
                figure["status"] = "rendered"
                figure["missing_reason"] = None
                # A changed figure needs a fresh interpretation, not the old view's text.
                for key in ("vision_observation", "interpretation"):
                    figure.pop(key, None)
                figure["quality"] = {"language": {"status": "unverified"}}
        figures.append(figure)
    return {**manifest, "figures": figures}
