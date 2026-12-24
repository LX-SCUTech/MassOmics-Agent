"""Web 端 Agent 改图服务：核验来源、准备预览、发布独立版本。"""
from __future__ import annotations

from pathlib import Path
import tempfile
import hashlib
import json
import logging
import os
import uuid
from typing import Any

import pandas as pd

from src.platform_utils import normalize_display_path

from web_frontend.backend.plot_edit_agent import parse_plot_edit_instruction, requests_literature_style
from web_frontend.backend.plot_edit_registry import (
    extract_plot_edit_tasks,
    get_plot_spec,
    is_redraw_only_request,
    list_editable_plots,
    plot_spec_data_ready,
    plot_type_from_stem,
    resolve_plot_data_file,
    resolve_plot_source_rel,
)
from agent_c.plotting.plot_renderer import load_scores_and_groups, _family_size_payload
from agent_c.plotting.vip_direction import render_vip_bar_png
from agent_c.report_edits import edit_digest
from .image_edits import read_edit
from .gallery import require_current_images
from .plot_versioning import current_files
from agent_c.plotting.literature_figure_style import build_initial_plot_config
from web_frontend.backend.plot_theme import (
    diff_plot_config,
    merge_plot_config,
    normalize_plot_config,
    plot_config_path_for_png,
)
from web_frontend.backend.session_metadata import list_metadata_columns, uploaded_metadata
from web_frontend.backend.session_storage import edited_plots_dir, session_upload_dir, session_work_dir
from web_frontend.backend.plot_versioning import (
    canonical_plot_base,
    find_effective_plot_rel,
    stable_intent_filename,
    file_digest, retry_io,
    write_current_pointer,
)
from web_frontend.backend.semantic_plot_renderer import (
    build_vegalite_spec,
    write_semantic_metadata_files,
    write_semantic_outputs,
    svg_path_for_png, write_svg_sidecar, attach_score_preview,
)


class PlotEditError(Exception):
    pass


_PUBLICATION_PLOT_TYPES = {"pca", "plsda"}


def _prefer_publication_config(plot_type: str, config: dict[str, Any]) -> dict[str, Any]:
    """仅在首次创建编辑配置时补全缺失项。"""
    from agent_c.plotting.plot_theme import publication_config

    if plot_type == "heatmap_vip" and config.get("publication_style") is not False:
        config.setdefault("display_top_n", 30)
        if not config.get("cmap"):
            config["cmap"] = "RdBu_r"
    if plot_type not in _PUBLICATION_PLOT_TYPES or config.get("publication_style") is False:
        return config
    return publication_config(plot_type, config)


def _existing_style(kind, config):
    """Preserve score files from before layouts were recorded."""
    if kind in _PUBLICATION_PLOT_TYPES and not any(
        key in config for key in ("score_style", "publication_style", "score_region")
    ):
        return {**config, "score_style": "simca"}
    return config


def _score_metadata(upload_dir: Path) -> Path | None:
    source = uploaded_metadata(upload_dir)
    return Path(source) if source else None


def _plot_metadata(kind, upload_dir, data_dir, config):
    if kind == "hca_heatmap" and "table_companion" in config:
        return data_dir / "metadata.csv" if config["table_companion"] == "metadata.csv" else None
    if kind in {"pca", "plsda", "heatmap_vip", "hca_heatmap"}:
        return _score_metadata(upload_dir)
    return None


def plot_evidence_run(output_root: Path, source_rel: str) -> Path | None:
    """用已发布回执和原图共同确定运行，不能用会话根的规划账本替代。"""
    from agent_c.delivery_history import active_results_root
    from src.active_artifacts import is_invalidated_artifact
    from web_frontend.backend.image_edits import editable_json_path
    from web_frontend.backend.plot_versioning import _recorded_source
    from web_frontend.backend.session_storage import EDITED_PLOTS_SUBDIR

    try:
        root = output_root.resolve()
        run = active_results_root(root)
        if run != root and run.parent != root:
            return None
        if not all((run / name).is_file() and not (run / name).is_symlink()
                   for name in ("plan_final.json", "artifact_manifest.json")):
            return None
        rel = Path(source_rel)
        if rel.is_absolute() or ".." in rel.parts:
            return None
        source = root / rel
        if source.resolve() != source or not source.is_file():
            return None
        if rel.parts[0] == EDITED_PLOTS_SUBDIR:
            if any(path.is_symlink() for path in (source.with_suffix(".plot_config.json"),
                                                  editable_json_path(source), source.with_suffix(".plotly.json"))):
                return None
            original = _recorded_source(root, source_rel)
            if not isinstance(original, str) or not original:
                return None
            rel = Path(original)
            if rel.is_absolute() or ".." in rel.parts or rel.suffix.lower() != ".png" or rel.parts[0] == EDITED_PLOTS_SUBDIR:
                return None
            source = root / rel
        if (source.is_relative_to(run) and source.resolve() == source and source.is_file()
                and not is_invalidated_artifact(source)):
            return run
    except (OSError, ValueError, TypeError, RuntimeError, PlotEditError, KeyError, IndexError) as exc:
        logging.getLogger(__name__).warning("无法核验原图所属运行（%s），跳过文献建议", type(exc).__name__)
    return None


def requested_plot_style(root: Path, sources: list[str], topic: str, instruction: str, goal_text="") -> dict:
    """只在明确要求借鉴论文且全部原图属于同一次发布时检索。"""
    from agent_c.plotting.literature_plot_knowledge import env_enabled, match_plot_literature
    from src.run_directories import existing_run_directory
    from .analysis_intent import mask_visual_text

    query = mask_visual_text(instruction)
    if not env_enabled() or not requests_literature_style(query):
        return {}
    runs = {plot_evidence_run(root, source) for source in sources}
    if len(runs) != 1 or None in runs:
        return {"warnings": ["无法确认原图属于同一次运行，跳过文献建议。"]}
    run = runs.pop()
    try:
        existing_run_directory(root, run)
        writable = os.access(run, os.W_OK)
    except (OSError, ValueError):
        writable = False
    try:
        payload = match_plot_literature(results_dir=run, refresh=writable, goal_text=goal_text or "",
                                        plot_type=topic, instruction=query)
    except Exception as exc:
        payload = {"warnings": [f"本地绘图文献不可用（{type(exc).__name__}）。"]}
    if writable:
        warnings = payload.setdefault("warnings", [])
        try:
            from agent_c.plotting.paper_visuals import visual_guidance

            payload["text"] = visual_guidance(run, topic, query, warnings, local_text=payload.get("text", ""))
        except Exception as exc:
            warnings.append(f"论文原图参考不可用（{type(exc).__name__}），保留本地建议。")
    return payload


def ensure_default_plot_configs(
    directory: str | Path,
    *,
    session_root: Path | None = None,
    counts: dict | None = None,
    upload_dir: str | Path | None = None,
    goal_text: str = "",
    use_literature: bool = True,
) -> list[Path]:
    """为可语义编辑的 PNG 补写 plot_config / Vega-Lite / SVG sidecar。

    递归扫描子目录（如 fbmn/、ms2lda_results/），跳过 edited_plots / merged_figures。

    首次创建时只在明确要求参考文献风格时记录匹配资料。
    已存在的 sidecar 视为用户已确认的样式，不再覆盖。
    """
    from web_frontend.backend.session_storage import EDITED_PLOTS_SUBDIR, MERGED_FIGURES_SUBDIR

    root = Path(directory).resolve()
    session_root = (session_root or root).resolve()
    if root != session_root and root.parent != session_root:
        raise ValueError("运行目录不属于当前会话")
    if counts is None:
        counts = {}
    counts.update(configs=0, previews=0, images=0, failed=0)
    from .plot_session_goal import run_goal_text
    goal_text = run_goal_text(root) or run_goal_text(None, goal_text)
    use_literature = use_literature and requests_literature_style(goal_text)
    if not root.is_dir():
        return []
    created: list[Path] = []
    upload = Path(upload_dir) if upload_dir else None

    png_files = []
    for png in sorted(current_files(root, "*.png")):
        try:
            rel_parts = png.relative_to(root).parts
        except ValueError:
            continue
        if rel_parts and rel_parts[0] in {EDITED_PLOTS_SUBDIR, MERGED_FIGURES_SUBDIR}:
            continue
        if "agent_c_output" in rel_parts or png.stem.endswith("_edited") or png.stem.startswith("tmp_"):
            continue
        png_files.append(png)

    for png in png_files:
        try:
            stem = png.stem
            plot_type = plot_type_from_stem(stem, png.parent)
            if not plot_type:
                continue
            spec = get_plot_spec(plot_type)
            if not spec:
                continue
            data_root = png.parent
            if not plot_spec_data_ready(data_root, spec, source_stem=stem):
                continue

            config_path = Path(plot_config_path_for_png(str(png)))
            color_keys: list[str] = []
            score_config = {}
            try:
                if upload is not None:
                    color_keys = _color_keys_for_plot(plot_type, data_root, upload, score_config)
                elif plot_type == "volcano":
                    color_keys = [
                        "upregulated",
                        "downregulated",
                        "nonsignificant",
                        "threshold_color",
                    ]
                elif plot_type == "family_size":
                    nodes = resolve_plot_data_file(data_root, "network_nodes.csv")
                    labels, _, _ = _family_size_payload(nodes) if nodes else ([], [], [])
                    color_keys = labels
                elif plot_type in ("degree_hist", "cosine_hist", "precursor_mass_diff", "pearson_hist"):
                    color_keys = ["histogram_color", "threshold_color", "median_color", "scatter_color"]
                elif plot_type == "vip_bar":
                    color_keys = ["bar_color"]
                elif plot_type == "mass2motif_fragments":
                    color_keys = ["fragment_color"]
                elif plot_type == "annotation_propagation":
                    color_keys = ["direct", "propagated", "unknown"]
                elif plot_type == "kegg_barplot":
                    color_keys = ["bar_color"]
                elif plot_type == "network_topology":
                    color_keys = _topology_family_keys(data_root)
            except Exception as exc:
                logging.getLogger(__name__).warning("未获取 %s 的调色选项：%s",png,exc)
                color_keys = []

            if config_path.is_file():
                try:
                    existing = _load_existing_config(png) or {}
                    if score_config.get("_score_roles") and not existing.get("color_by"):
                        existing["_score_roles"] = score_config["_score_roles"]
                    config = normalize_plot_config(_existing_style(plot_type, existing or {}), plot_type=plot_type, color_keys=color_keys)
                except (OSError, ValueError, PlotEditError) as exc:
                    counts["failed"] += 1
                    logging.getLogger(__name__).warning("保留原图，无法读取 %s 的配置：%s", png, exc)
                    continue
            else:
                config, _style = build_initial_plot_config(
                    results_dir=plot_evidence_run(root, png.relative_to(root).as_posix()) if use_literature else None,
                    normalize_config=normalize_plot_config,
                    plan_hint={"_score_roles": score_config["_score_roles"]} if score_config.get("_score_roles") else None,
                    plot_type=plot_type,
                    color_keys=color_keys,
                    goal_text=goal_text,
                    use_literature=use_literature,
                )
                config = _prefer_publication_config(plot_type, config)
            config["source_rel"] = png.relative_to(session_root).as_posix()
            config["source_sha256"] = file_digest(png)
            try:
                vega_spec = build_vegalite_spec(
                    plot_type=plot_type,
                    data_dir=data_root,
                    metadata_csv=_score_metadata(upload) if upload and plot_type in {"pca", "plsda", "heatmap_vip"} else None,
                    plot_config=config,
                )
            except Exception as exc:
                counts["failed"] += 1
                logging.getLogger(__name__).warning("无法准备 %s 的编辑预览：%s", png, exc)
                try:
                    with config_path.open("x", encoding="utf-8") as stream:
                        json.dump(config, stream, ensure_ascii=False, indent=2)
                except FileExistsError:
                    pass  # 已有配置由原写入方保留。
                else:
                    created.append(config_path)
                continue

            # 初始化只补齐缺失的编辑资料，原始图件、已有配置及已保存预览均保持原样。
            write_semantic_metadata_files(
                png_path=png, plot_config=config, vega_spec=vega_spec,
                source_rel=config["source_rel"], missing_only=True, created=created,
            )
            if not svg_path_for_png(png).exists() and plot_type not in {
                    "pca", "plsda", "oplsda_permutation", "feature_group_plot", "ordered_group_trend", "class_subset_bar"}:
                write_svg_sidecar(vega_spec, png, missing_only=True)

        except Exception as exc:
            counts["failed"] += 1
            logging.getLogger(__name__).warning("未能为 %s 准备编辑资料：%s", png, exc)

    # vip_scores.csv 存在但无 PNG 时，生成可 SVG 编辑的 VIP 柱状图
    for vip_csv in current_files(root, "vip_scores.csv"):
        if any(part in {EDITED_PLOTS_SUBDIR, MERGED_FIGURES_SUBDIR, "agent_c_output"} for part in vip_csv.parts):
            continue
        vip_png = vip_csv.with_name("vip_scores.png")
        if vip_csv.is_file() and not vip_png.exists():
            try:
                table_digest = file_digest(vip_csv)
                existing = _load_existing_config(vip_png)
                if existing is None:
                    config, _ = build_initial_plot_config(
                        results_dir=plot_evidence_run(root, vip_csv.relative_to(root).as_posix()) if use_literature else None,
                        normalize_config=normalize_plot_config,
                        plot_type="vip_bar",
                        color_keys=["bar_color"],
                        goal_text=goal_text,
                        use_literature=use_literature,
                    )
                else:
                    config = normalize_plot_config(existing, plot_type="vip_bar", color_keys=["bar_color"])
                config["source_rel"] = vip_png.relative_to(session_root).as_posix()
                vega_spec = build_vegalite_spec(
                    plot_type="vip_bar",
                    data_dir=vip_csv.parent,
                    metadata_csv=None,
                    plot_config=config,
                )
                import vl_convert as vlc

                image = vlc.vegalite_to_png(json.dumps(vega_spec, ensure_ascii=False, allow_nan=False), scale=2)
                if file_digest(vip_csv) != table_digest:
                    raise PlotEditError("补画期间结果表已改变")
                config.update(generated_from={"file": vip_csv.name, "sha256": table_digest},
                              image_sha256={"png": hashlib.sha256(image).hexdigest()})
                if not svg_path_for_png(vip_png).exists():
                    vector = write_svg_sidecar(vega_spec, vip_png, missing_only=True)
                    if vector:
                        config["image_sha256"]["svg"] = file_digest(vector)
                config["record_sha256"] = edit_digest(config)
                write_semantic_metadata_files(png_path=vip_png, plot_config=config, vega_spec=vega_spec,
                                              source_rel=config["source_rel"], missing_only=True, created=created)
                with vip_png.open("xb") as stream:
                    stream.write(image)
                counts["images"] += 1
            except Exception as exc:
                counts["failed"] += 1
                logging.getLogger(__name__).warning("无法为 %s 生成 VIP 图：%s", vip_csv, exc)
    # 配置和预览逐个关闭后即登记，后续预览或 PNG 失败也保留已完成项。
    written = [path for path in created if path.name.endswith(".plot_config.json")]
    counts["previews"] = sum(path.name.endswith(".vl.json") for path in created)
    counts["configs"] = len(written)
    return written


def _load_existing_config(png_path: Path, root: Path | None = None) -> dict[str, Any] | None:
    sidecar = Path(plot_config_path_for_png(png_path))
    if sidecar.is_symlink():
        raise PlotEditError("图件配置路径异常")
    if not sidecar.is_file():
        if png_path.parent.name.startswith("revision-semantic-"):
            raise PlotEditError("缺少本版图件配置")
        if root:
            from .gallery import confirmed_binding
            return confirmed_binding(root, png_path)
        return None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise PlotEditError(f"图片配置损坏：{sidecar.name}")
        if root:
            rel = png_path.relative_to(root)
            if png_path.parent.name.startswith("revision-semantic-"):
                if (data.get("record_sha256") != edit_digest(data) or data.get("image_rel") != rel.as_posix()
                        or data.get("image_sha256") != file_digest(png_path)):
                    raise PlotEditError("编辑图片与记录不一致")
            elif rel.parts[0] == "edited_plots":
                if not data.get("source_rel"):
                    raise PlotEditError("旧编辑记录没有可核实的原图")
            elif data.get("source_rel"):
                old = data["source_rel"]
                if old not in (rel.as_posix(), Path(*rel.parts[1:]).as_posix(), png_path.name):
                    raise PlotEditError("原图与记录来源不一致")
                data["source_rel"] = rel.as_posix()
            original = root / (data.get("source_rel") or rel)
            if original.resolve() != original or not original.is_relative_to(root):
                raise PlotEditError("原图来源超出当前会话")
            if data.get("source_sha256") and file_digest(original) != data["source_sha256"]:
                raise PlotEditError("原图已改变，请重新选择")
        return data
    except json.JSONDecodeError as exc:
        raise PlotEditError(f"图片配置损坏：{sidecar.name}") from exc


def _validated_source(
    output_root: Path,
    source_rel: str,
    *,
    hint_message: str | None = None,
) -> Path:
    rel = str(source_rel or "").strip().lstrip("/")
    if rel:
        direct = (output_root / rel).resolve()
        try:
            direct.relative_to(output_root.resolve())
        except ValueError as exc:
            raise PlotEditError("只能编辑本会话的图片") from exc
        if direct.is_file() and direct.suffix.lower() == ".png":
            require_current_images(output_root, [rel])
            return direct
    if "/" in rel:
        raise PlotEditError(f"找不到指定路径的原图：{rel}")
    try:
        # 已定位到具体文件时不要再用 instruction 别名重解析，避免跳回分析原图
        canonical = resolve_plot_source_rel(
            output_root,
            source_rel,
            hint_message=None if rel else hint_message,
        )
    except ValueError as exc:
        raise PlotEditError(str(exc)) from exc
    require_current_images(output_root, [canonical])
    source = (output_root / canonical).resolve()
    try:
        source.relative_to(output_root.resolve())
    except ValueError as exc:
        raise PlotEditError("只能编辑 outputspace 中的图片") from exc
    if not source.is_file() or source.suffix.lower() != ".png":
        raise PlotEditError("source_rel 必须是 output 目录下的 PNG 文件")
    return source


def _resolve_source_and_data_dir(
    output_root: Path,
    source_rel: str,
    existing_config: dict[str, Any] | None = None,
) -> tuple[Path, Path]:
    source = _validated_source(output_root, source_rel, hint_message=None)

    original_rel = (existing_config or {}).get("source_rel")
    if isinstance(original_rel, str) and original_rel.strip():
        original = (output_root / original_rel.strip().lstrip("/")).resolve()
        if not original.is_relative_to(output_root.resolve()) or not original.is_file():
            raise PlotEditError(f"找不到当前图片记录的原始来源：{original_rel}")
        if original.suffix.lower() != ".png":
            raise PlotEditError("当前图片记录的来源不是 PNG")
        if (existing_config or {}).get("data_dir") and existing_config["data_dir"] != original.parent.relative_to(output_root).as_posix():
            from .gallery import confirmed_binding
            bound = confirmed_binding(output_root, original)
            if (not bound or bound["data_dir"] != existing_config["data_dir"]
                    or bound["plot_type"] != existing_config.get("plot_type")
                    or bound.get("table_companion") != existing_config.get("table_companion")
                    or (bound.get("source_file") and bound["source_file"] != existing_config.get("source_file", "heatmap_top_vip_matrix.csv"))):
                raise PlotEditError("无法核对当前交付图件的输入表")
            return source, output_root / bound["data_dir"]
        return source, original.parent
    return source, source.parent


class SemanticUnavailable(PlotEditError):
    """The selected file has no semantic editing support."""


def _apply_display_patch(current, patch, plot_type, data_dir, upload_dir):
    from .visual_validation import check_colors

    patch = dict(patch)
    warnings = []
    mapping = {k: v for k, v in patch.items() if k not in ("palette", "colors")}
    mapped = merge_plot_config(current, mapping) if mapping else dict(current)
    keys = _color_keys_for_plot(plot_type, data_dir, upload_dir, mapped)
    scores = plot_type in {"pca", "plsda"}
    check_colors(patch, set(keys) if keys or scores else None, warnings)
    if scores and any(mapped.get(k) != current.get(k) for k in ("color_by", "cluster", "color_type")):
        current = {**current, "palette": {}}
    updated = merge_plot_config(current, patch)
    if scores:
        for key in ("color_by", "color_type", "cluster", "_score_roles"):
            if key in mapped:
                updated[key] = mapped[key]
    config = normalize_plot_config(updated, plot_type=plot_type, color_keys=keys)
    return config, keys, patch, warnings


def get_semantic_plot_payload(
    *,
    project_root: Path,
    storage_slug: str,
    source_rel: str,
    plot_config_patch: dict[str, Any] | None = None,
    include_preview: bool = True,
) -> dict[str, Any]:
    """Load normalized semantic config and a self-contained Vega-Lite spec."""
    output_root = session_work_dir(project_root, storage_slug).resolve()
    canonical_rel = resolve_plot_source_rel(output_root, source_rel)
    initial_source = _validated_source(output_root, canonical_rel)
    if read_edit(output_root, initial_source)["kind"]:
        raise SemanticUnavailable("手工图层请从原编辑器继续修改")
    existing = _load_existing_config(initial_source, output_root)
    source, data_dir = _resolve_source_and_data_dir(output_root, canonical_rel, existing)
    original_stem = Path((existing or {}).get("source_rel") or source.name).stem
    plot_type = (existing or {}).get("plot_type") if (existing or {}).get("data_dir") else plot_type_from_stem(original_stem, data_dir) or (existing or {}).get("plot_type")
    spec = get_plot_spec(plot_type) if isinstance(plot_type, str) else None
    if not spec or not plot_spec_data_ready(data_dir, spec, source_stem=original_stem, config=existing):
        raise SemanticUnavailable(f"暂不支持语义编辑：{source.name}")

    upload_dir = session_upload_dir(project_root, storage_slug)
    existing = existing or {}
    color_keys = _color_keys_for_plot(plot_type, data_dir, upload_dir, existing)
    config = normalize_plot_config(_existing_style(plot_type, existing or {}), plot_type=plot_type, color_keys=color_keys)
    config, color_keys, _, warnings = _apply_display_patch(
        config, plot_config_patch or {}, plot_type, data_dir, upload_dir
    )

    metadata_csv = None
    metadata_columns: list[dict[str, Any]] = []
    color_by_columns: list[str] = []
    if plot_type in {"pca", "plsda", "heatmap_vip", "hca_heatmap"}:
        metadata_csv = _plot_metadata(plot_type, upload_dir, data_dir, config)
        if metadata_csv and plot_type in {"pca", "plsda"}:
            metadata_columns = list_metadata_columns(metadata_csv)
    elif plot_type == "network_topology":
        color_by_columns = _topology_color_by_columns(data_dir)
    inputs = _inputs(data_dir, spec, config, metadata_csv)
    vega_spec = build_vegalite_spec(
        plot_type=plot_type,
        data_dir=data_dir,
        metadata_csv=metadata_csv,
        plot_config=config,
    )
    if include_preview:
        attach_score_preview(vega_spec, config, data_dir=data_dir, metadata_csv=metadata_csv)
    if inputs != _inputs(data_dir, spec, config, metadata_csv):
        raise PlotEditError("预览过程中数据发生变化，请刷新")
    config["_preview_inputs"] = inputs
    config["_preview_image"] = file_digest(initial_source)
    if "preview_svg" in (vega_spec.get("usermeta") or {}):
        del vega_spec["usermeta"]["preview_svg"]
    return {
        "source_rel": canonical_rel,
        "plot_type": plot_type,
        "color_keys": color_keys,
        "visual_warnings": warnings,
        "plot_config": config,
        "vega_spec": vega_spec,
        "metadata_columns": metadata_columns,
        "color_by_columns": color_by_columns,
    }


def _topology_color_by_columns(data_dir: Path) -> list[str]:
    """拓扑图可选着色列（layout + 可 join 的节点属性）。"""
    from agent_c.plotting.semantic_plot_renderer import (
        _join_topology_node_attrs,
        _network_layout_frame,
    )

    try:
        layout = _network_layout_frame(data_dir, {})
        layout = _join_topology_node_attrs(data_dir, layout)
    except (ValueError, OSError, KeyError) as exc:
        logging.getLogger(__name__).warning("网络节点着色选项不可用：%s", exc)
        return []
    preferred = (
        "family",
        "chemical_category",
        "degree",
        "log2FC",
        "molecular_family",
        "category_confidence",
    )
    skip = {"node_id", "x", "y", "_join_id"}
    found: list[str] = []
    for col in preferred:
        if col in layout.columns and col not in found:
            found.append(col)
    for col in layout.columns:
        name = str(col)
        if name in skip or name in found:
            continue
        # 跳过坐标/过多唯一值的纯数值 id
        if name.lower().endswith("_id"):
            continue
        found.append(name)
    return found


def _topology_family_keys(data_dir: Path) -> list[str]:
    """拓扑图调色键：优先 network_layout.csv 的 family，缺失时回落节点表。"""
    layout = data_dir / "network_layout.csv"
    if layout.is_file():
        frame = pd.read_csv(layout)
        if "family" in frame.columns:
            return list(dict.fromkeys(str(v) for v in frame["family"].fillna("singleton")))
    nodes = resolve_plot_data_file(data_dir, "network_nodes.csv")
    if nodes is None:
        return []
    frame = pd.read_csv(nodes)
    for column in ("family", "molecular_family"):
        if column in frame.columns:
            return list(dict.fromkeys(str(v) for v in frame[column].fillna("singleton")))
    return []


def _color_keys_for_plot(
    plot_type: str,
    data_dir: Path,
    upload_dir: Path,
    plot_config: dict[str, Any] | None = None,
) -> list[str]:
    if plot_type in ("pca", "plsda"):
        from agent_c.plotting.plot_renderer import score_color_meta

        spec = get_plot_spec(plot_type)
        if not spec:
            return []
        scores_path = resolve_plot_data_file(data_dir, spec.data_files[0]) or (
            data_dir / spec.data_files[0]
        )
        metadata_csv = _score_metadata(upload_dir)
        cfg = dict(plot_config) if isinstance(plot_config, dict) else {}
        _, groups, _, _ = load_scores_and_groups(scores_path, metadata_csv, plot_config=cfg)
        # 回写解析后的 color_by / color_type
        if isinstance(plot_config, dict):
            plot_config["color_by"] = cfg.get("color_by", plot_config.get("color_by"))
            plot_config["color_type"] = cfg.get("color_type", plot_config.get("color_type"))
            plot_config["cluster"] = cfg.get("cluster")
            plot_config["_score_roles"] = cfg.get("_score_roles", {})
        _legend, color_type = score_color_meta(cfg)
        if color_type == "quantitative":
            return []
        seen: set[str] = set()
        ordered: list[str] = []
        for g in groups:
            gs = str(g)
            if gs not in seen:
                seen.add(gs)
                ordered.append(gs)
        return ordered
    if plot_type == "volcano":
        return [
            "upregulated",
            "downregulated",
            "nonsignificant",
            "threshold_color",
        ]
    if plot_type == "family_size":
        nodes = resolve_plot_data_file(data_dir, "network_nodes.csv")
        if nodes is None:
            return []
        labels, _, _ = _family_size_payload(nodes)
        return labels
    if plot_type in ("degree_hist", "cosine_hist", "precursor_mass_diff", "pearson_hist"):
        return ["histogram_color", "threshold_color", "median_color", "scatter_color"]
    if plot_type in {"vip_bar", "rf_importance"}:
        return ["bar_color"]
    if plot_type == "mass2motif_overview":
        return []
    if plot_type == "mass2motif_fragments":
        return ["fragment_color", "loss_color"]
    if plot_type in ("motif_spectrum_heatmap", "heatmap_vip"):
        return []
    if plot_type in ("chemical_class_distribution", "family_chemical_consensus"):
        try:
            counts = None
            from agent_c.plotting.semantic_plot_renderer import _chemical_category_counts

            if plot_type == "chemical_class_distribution":
                counts = _chemical_category_counts(data_dir)
                return [str(v) for v in counts["chemical_category"].tolist()]
            path = resolve_plot_data_file(data_dir, "chemical_class_distribution.csv")
            if path is None:
                return []
            frame = pd.read_csv(path)
            if "chemical_category" in frame.columns:
                return list(dict.fromkeys(str(v) for v in frame["chemical_category"].fillna("unknown")))
        except (OSError, ValueError, KeyError) as exc:
            logging.getLogger(__name__).warning("%s 调色选项不可用：%s", plot_type, exc)
            return []
        return []
    if plot_type == "annotation_propagation":
        return ["direct", "propagated", "unknown"]
    if plot_type in ("kegg_bubble", "kegg_dotplot"):
        return []
    if plot_type == "kegg_barplot":
        return ["bar_color"]
    if plot_type == "fbmn_group_intensity":
        try:
            path = resolve_plot_data_file(data_dir, "fbmn_group_intensity.csv")
            if path is None:
                return []
            frame = pd.read_csv(path)
            if "group" in frame.columns:
                return list(dict.fromkeys(str(v) for v in frame["group"].tolist()))
        except (OSError, ValueError, KeyError) as exc:
            logging.getLogger(__name__).warning("%s 调色选项不可用：%s", plot_type, exc)
            return []
        return []
    if plot_type == "mass2motif_network":
        return ["motif_color", "spectrum_color", "edge_color"]
    if plot_type == "network_topology":
        return _topology_family_keys(data_dir)
    if plot_type == "splot":
        return ["significant", "nonsignificant"]
    if plot_type == "opls_outlier":
        return ["outlier", "normal", "threshold_color"]
    if plot_type in ("roc_auc_hist", "log2fc_hist"):
        return ["histogram_color", "threshold_color", "median_color"]
    if plot_type in {"plsda_permutation", "oplsda_permutation"}:
        return ["r2_color", "q2_color"]
    if plot_type == "significance_venn":
        try:
            path = resolve_plot_data_file(
                data_dir, "statistical_analysis_metax_significance_sets.csv"
            )
            if path is None:
                return []
            frame = pd.read_csv(path)
            if "intersection" in frame.columns:
                sets = [s for s in dict.fromkeys(frame["intersection"].fillna("").astype(str)) if s]
                return sets
        except (OSError, ValueError, KeyError) as exc:
            logging.getLogger(__name__).warning("%s 调色选项不可用：%s", plot_type, exc)
            return []
        return []
    if plot_type in {"constituent_bar", "bioactivity_bar"}:
        filename = (
            "tea_constituents.csv" if plot_type == "constituent_bar" else "bioactivity_assays.csv"
        )
        path = resolve_plot_data_file(data_dir, filename)
        if path is None:
            return []
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        if "grade" in frame.columns:
            return list(dict.fromkeys(str(v) for v in frame["grade"].tolist()))
        return []
    if plot_type == "sensory_scores":
        path = resolve_plot_data_file(data_dir, "sensory_scores.csv")
        if path is None:
            return []
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        if "attribute" in frame.columns:
            return list(dict.fromkeys(str(v) for v in frame["attribute"].tolist()))
        return []
    if plot_type in {"hca_heatmap", "correlation_heatmap", "relative_abundance_heatmap"}:
        return []
    return []


def _inputs(data_dir, spec, config, metadata=None):
    names = set(spec.data_files)
    if spec.plot_type == "relative_abundance_heatmap":
        from agent_c.plotting.table_plots import abundance_source
        config["source_file"] = abundance_source(data_dir, config).name
        names = {config["source_file"]}
    extras = {
        "correlation_heatmap": ["correlation_pvalue.csv"] if config.get("table_companion", True) else [],
        "network_topology": ["network_nodes.csv", "network_edges.csv", "enhanced_nodes.csv"],
        "mass2motif_network": ["motif_network_display.json"],
        "vip_bar": ["vip_scores_matrix.csv", "volcano_data.csv", "vip_selected_features.csv"],
        "pca": ["pca_explained_variance.csv"],
        "plsda": ["plsda_explained_variance.csv"],
        "feature_group_plot": ["metadata.csv", "vip_scores.csv"],
        "ordered_group_trend": ["metadata.csv", "vip_scores.csv"],
        "class_subset_bar": ["vip_scores.csv", "differential_metabolites_abundance.csv"],
    }
    names.update(extras.get(spec.plot_type, ()))
    if spec.plot_type == "plsda" and config.get("model_metric_sources"):
        from agent_c.plotting.plot_edit_registry import get_plot_spec as core_spec
        names.update(core_spec("plsda_model_metrics").data_files)
    if spec.plot_type == "rf_importance" and config.get("source_file") not in (None, *spec.data_files):
        raise PlotEditError("随机森林图必须使用登记的特征重要性表")
    if spec.plot_type == "heatmap_vip":
        from agent_c.plotting.plot_edit_registry import heatmap_matrix_name
        matrix = heatmap_matrix_name(config.get("source_file"))
        names = {matrix, "method_audit.json"}
        if matrix == "heatmap_top_vip_matrix.csv":
            names.add("vip_scores.csv")
        else:
            from agent_c.plotting.heatmap_data import differential_companions
            names.update(differential_companions(data_dir))
    files = [resolve_plot_data_file(data_dir, name) for name in sorted(names)]
    files.extend(data_dir / name for name in names if (data_dir / name).is_file())
    result = {}
    for path in files:
        if path:
            if path.resolve() != path or path.parent != data_dir:
                raise PlotEditError("数据表不属于原图所在目录")
            result[path.name] = file_digest(path)
    if metadata:
        result["@metadata"] = file_digest(Path(metadata))
    return result


def _publish_version(root, source, name, base, config, spec, instruction, data_dir, inputs, metadata):
    from PIL import Image
    from xml.etree import ElementTree

    folder = edited_plots_dir(root)
    if folder.resolve() != folder:
        raise PlotEditError("改图目录异常")
    final = folder / ("revision-semantic-" + uuid.uuid4().hex)
    target = final / (Path(name).stem + ".png")
    original_rel = source.relative_to(root).as_posix()
    original_digest = file_digest(source)
    rel = target.relative_to(root).as_posix()
    warnings = []
    with tempfile.TemporaryDirectory(prefix=".draft-", dir=folder) as temp:
        draft = Path(temp) / final.name
        draft.mkdir()
        image = draft / target.name
        def write():
            return write_semantic_outputs(
                png_path=image, plot_config=config, vega_spec=spec, instruction=instruction,
                data_dir=data_dir, metadata_csv=metadata,
                source_rel=original_rel, png_renderer=lambda path: render_vip_bar_png(data_dir, config, path))
        cfg, vega, svg, _ = retry_io(write)
        if svg is None and image.with_suffix(".svg").exists():
            image.with_suffix(".svg").rename(Path(temp) / "incomplete.svg")
        with Image.open(image, formats=["PNG"]) as check:
            check.load()
        if svg:
            try:
                if not ElementTree.parse(svg).getroot().tag.endswith("svg"):
                    raise ValueError("生成的 SVG 无效")
            except (ElementTree.ParseError, ValueError, OSError) as exc:
                if svg.exists():
                    svg.rename(Path(temp) / "invalid.svg")
                svg = None
                warnings.append(f"PNG 已保存，SVG 未通过检查（{exc}）")
        else:
            warnings.append("PNG 已保存，本次未生成 SVG")
        kind = config["plot_type"]
        if kind == "heatmap_vip":
            rows = (spec.get("data") or {}).get("values", [])
            labels = list(dict.fromkeys(row["feature"] for row in rows if "feature" in row))
            pd.DataFrame({"feature": labels}).to_csv(draft / "heatmap_features.csv", index=False)
            samples = {r["sample"]: r.get("group") for r in rows if "sample" in r}
            pd.DataFrame({"sample": list(samples), "group": list(samples.values())}).to_csv(
                draft / "heatmap_samples.csv", index=False)
        if (file_digest(source) != original_digest
                or inputs != _inputs(data_dir, get_plot_spec(kind), config, metadata)):
            raise PlotEditError("原图或数据在出图期间发生变化，请重新预览")
        record = json.loads(cfg.read_text(encoding="utf-8"))
        from agent_c.plotting.journal_export import JOURNAL_DPI
        record.update(version=2, image_rel=rel, source_sha256=original_digest,
                      image_sha256=file_digest(image), input_sha256=inputs,
                      data_dir=data_dir.relative_to(root).as_posix(),
                      svg_sha256=file_digest(svg) if svg else None,
                      export_dpi=JOURNAL_DPI)
        record["record_sha256"] = edit_digest(record)
        retry_io(lambda: cfg.write_text(json.dumps(record, ensure_ascii=False, allow_nan=False, indent=2),
                                         encoding="utf-8"))
        for audit in draft.glob("*.json"):
            if audit in (cfg, vega):
                continue
            raw = audit.read_text(encoding="utf-8")
            if str(draft) in raw:
                audit.write_text(raw.replace(str(draft), str(final)), encoding="utf-8")
        require_current_images(root, [source.relative_to(root).as_posix()])
        retry_io(lambda: draft.rename(final))
        try:
            write_current_pointer(root, base, rel)
        except Exception:
            final.rename(draft)
            raise
    return target, final / cfg.name, final / vega.name, final / svg.name if svg else None, warnings


def apply_plot_config(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    source_rel: str,
    plot_config_patch: dict[str, Any],
    instruction: str | None = None,
    filename: str | None = None,
    overwrite_intent: bool = True,
) -> dict[str, Any]:
    """语义重绘。各版独立保存 ``{base}_intent.png`` 并更新 current 指针，支持连续改图。"""
    output_root = session_work_dir(project_root, storage_slug).resolve()
    # 1) 先按用户/LLM 提示定位「逻辑图」，并升到当前生效版
    try:
        requested_rel = resolve_plot_source_rel(
            output_root, source_rel, hint_message=instruction
        )
    except ValueError as exc:
        raise PlotEditError(str(exc)) from exc

    info = find_effective_plot_rel(output_root, requested_rel)
    base = info.get("base") or canonical_plot_base(requested_rel)
    effective_rel = info.get("effective_rel") or requested_rel
    original_rel = info.get("original_rel")

    # 连续改图：从 effective（intent/edited）读 config；数据目录仍回原始分析图
    edit_source_rel = effective_rel or requested_rel
    initial_source = _validated_source(
        output_root, edit_source_rel, hint_message=None
    )
    if read_edit(output_root, initial_source)["kind"]:
        raise SemanticUnavailable("手工图层请从原编辑器继续修改")
    if "_preview_image" in plot_config_patch and plot_config_patch["_preview_image"] != file_digest(initial_source):
        raise PlotEditError("预览后当前图片已切换，请重新预览")
    base_existing = _load_existing_config(initial_source, output_root)

    # data_dir：优先 config.source_rel / original_rel
    data_anchor = (
        str((base_existing or {}).get("source_rel") or "").strip()
        or original_rel
        or edit_source_rel
    )
    source, data_dir = _resolve_source_and_data_dir(
        output_root, data_anchor, base_existing
    )

    stem_for_type = Path(data_anchor).stem
    stem_for_type = canonical_plot_base(stem_for_type) or stem_for_type
    existing_plot_type = str((base_existing or {}).get("plot_type") or "")
    plot_type = existing_plot_type if (base_existing or {}).get("data_dir") else plot_type_from_stem(stem_for_type, data_dir) or existing_plot_type
    spec = get_plot_spec(plot_type or "")
    if spec is None:
        raise PlotEditError(
            f"暂不支持语义重绘：{initial_source.name}。"
            "请使用 Agent 通用改图（标题/字号/颜色）。"
        )
    if not plot_spec_data_ready(data_dir, spec, source_stem=stem_for_type, config=base_existing):
        raise PlotEditError(f"{initial_source.name} 缺少配套数据或无法保持原图形式，请使用通用改图。")

    upload_dir = session_upload_dir(project_root, storage_slug)
    base_existing = base_existing or {}
    color_keys = _color_keys_for_plot(plot_type, data_dir, upload_dir, base_existing)

    before_cfg = normalize_plot_config(_existing_style(plot_type, base_existing), plot_type=plot_type, color_keys=color_keys)
    merged, _, applied, color_warnings = _apply_display_patch(
        before_cfg, plot_config_patch, plot_type, data_dir, upload_dir
    )
    config_diff = diff_plot_config(before_cfg, merged)

    if instruction and not any(config_diff[key] for key in ("changed", "added", "removed")) and not is_redraw_only_request(instruction) and "重绘" not in instruction:
        raise PlotEditError("当前设置与要求一致，未生成重复版本。" + " ".join(color_warnings))
    out_name = filename or stable_intent_filename(base or stem_for_type)
    metadata_csv = _plot_metadata(plot_type, upload_dir, data_dir, merged)
    inputs = _inputs(data_dir, spec, merged, metadata_csv)
    for previous in (plot_config_patch.get("_preview_inputs"), base_existing.get("input_sha256")):
        if previous is not None and previous != inputs:
            raise PlotEditError("数据表或样本分组已改变，请从原图重新预览")
    vega_spec = build_vegalite_spec(
        plot_type=plot_type,
        data_dir=data_dir,
        metadata_csv=metadata_csv,
        plot_config=merged,
    )

    preserved_source = source.relative_to(output_root).as_posix()
    target_png, config_path, vega_path, svg_path, warnings = _publish_version(
        output_root, source, out_name, base, merged, vega_spec, instruction, data_dir, inputs, metadata_csv)
    stat = target_png.stat()
    rel_png = target_png.relative_to(output_root).as_posix()
    result = {
        "file": {
            "name": rel_png,
            "path": normalize_display_path(target_png),
            "size": stat.st_size,
        },
        "plot_config": {
            "name": config_path.relative_to(output_root).as_posix(),
            "path": normalize_display_path(config_path),
            "data": merged,
        },
        "vega": {
            "name": vega_path.relative_to(output_root).as_posix(),
            "path": normalize_display_path(vega_path),
        },
        "source_rel": preserved_source,
        "effective_rel": rel_png,
        "plot_base": base,
        "plot_type": plot_type,
        "config_diff": config_diff,
        "visual_warnings": warnings + color_warnings,
    }
    if instruction:
        result["agent_patch"] = {k: v for k, v in applied.items() if not k.startswith("_")}
    if svg_path is not None:
        result["svg"] = {
            "name": svg_path.relative_to(output_root).as_posix(),
            "path": normalize_display_path(svg_path),
        }
    return result



def agent_apply_plot_edit(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    source_rel: str,
    instruction: str,
    model: str | None = None,
    filename: str | None = None,
    goal_text: str | None = None,
    score_style: str | None = None,
    preview_image: str | None = None,
    preview_inputs: dict[str, str] | None = None,
) -> dict[str, Any]:
    output_root = session_work_dir(project_root, storage_slug).resolve()
    try:
        canonical_rel = resolve_plot_source_rel(
            output_root,
            source_rel,
            hint_message=instruction,
        )
    except ValueError as exc:
        raise PlotEditError(str(exc)) from exc

    # 连续改图：解析当前生效版（intent/edited），而非总是原图
    eff = find_effective_plot_rel(output_root, canonical_rel)
    if eff.get("effective_rel"):
        canonical_rel = eff["effective_rel"]
    base = eff.get("base") or canonical_plot_base(canonical_rel)

    source = _validated_source(output_root, canonical_rel, hint_message=instruction)
    existing = _load_existing_config(source, output_root)
    upload_dir = session_upload_dir(project_root, storage_slug)
    data_anchor = str((existing or {}).get("source_rel") or "").strip() or (
        eff.get("original_rel") or canonical_rel
    )
    _, data_dir = _resolve_source_and_data_dir(output_root, data_anchor, existing)

    type_stem = canonical_plot_base(Path(data_anchor).stem)
    plot_type = (
        plot_type_from_stem(type_stem, data_dir)
        or plot_type_from_stem(source.stem, data_dir)
        or str((existing or {}).get("plot_type") or "")
    )
    if (existing or {}).get("data_dir"):
        plot_type = existing["plot_type"]
    # 语义改图：有 PlotSpec 且数据齐全
    spec = get_plot_spec(plot_type) if plot_type else None
    can_semantic = bool(not read_edit(output_root, source)["kind"] and spec and plot_spec_data_ready(data_dir, spec, source_stem=type_stem, config=existing))
    if plot_type == "volcano" and not can_semantic:
        from agent_c.plotting.volcano_instruction import reference_lines_from_text
        from web_frontend.backend.analysis_intent import split_title_instruction
        try:
            references = reference_lines_from_text(split_title_instruction(instruction)[1])
        except ValueError as exc:
            raise PlotEditError(str(exc)) from exc
        if references:
            raise PlotEditError("添加参考线需要原图对应的统计表，当前图件未修改")
    if score_style and (not can_semantic or plot_type not in {"pca", "plsda"}):
        raise PlotEditError("所选得分图风格需要可重绘的 PCA 或 PLS-DA 数据")
    if is_redraw_only_request(instruction) and not can_semantic:
        raise PlotEditError(
            f"{source.name} 缺少配套数据或当前工具无法保持原图形式，不能直接重绘"
        )
    if can_semantic:
        color_keys = _color_keys_for_plot(
            plot_type, data_dir, upload_dir, existing if isinstance(existing, dict) else None
        )
        current = normalize_plot_config(_existing_style(plot_type, existing or {}), plot_type=plot_type, color_keys=color_keys)
        metadata_columns: list[str] = []
        if plot_type in {"pca", "plsda"}:
            metadata_path = _score_metadata(upload_dir)
            if metadata_path:
                metadata_columns = [str(c["name"]) for c in list_metadata_columns(metadata_path)]
        from web_frontend.backend.visual_edit_journal import record_edit
        from .visual_ir import evidence_refs
        from .analysis_intent import parse_analysis_intent
        from web_frontend.backend.visual_validation import validate_plot_patch

        from .plot_session_goal import image_goal_text
        goal_text = image_goal_text(output_root, canonical_rel, instruction)
        # 老图配置可能含已失效的手册摘录，不向模型再次注入。
        current.pop("literature_style", None)
        lit_payload = requested_plot_style(output_root, [canonical_rel, data_anchor], plot_type, instruction, goal_text)
        evidence_cards = lit_payload.get("cards", [])
        refs = evidence_refs(evidence_cards)
        intent = parse_analysis_intent(instruction, plot_type=plot_type, metadata_columns=metadata_columns)
        if plot_type in {"pca", "plsda"} and intent.get("color_by") and not intent.get("errors"):
            mapped = merge_plot_config(current, intent)
            color_keys = _color_keys_for_plot(plot_type, data_dir, upload_dir, mapped)
        literature_context = lit_payload.get("text")
        patch = parse_plot_edit_instruction(
            intent=intent,
            instruction=instruction,
            plot_type=plot_type,
            color_keys=color_keys,
            current_config=current,
            model=model,
            metadata_columns=metadata_columns,
            literature_context=literature_context or None,
        )
        # 文献作为模型参考，不能把整张示例图的分组、标题等设置合入本图。
        visual_warnings = list(patch.pop("_warnings", [])) + list(lit_payload.get("warnings") or [])

        validation = validate_plot_patch(
            patch=patch, intent=intent, user_instruction=instruction, plot_type=plot_type,
        )
        accepted_patch = validation["accepted_patch"]
        if score_style:
            from agent_c.plotting.plot_theme import normalize_score_style
            accepted_patch["score_style"] = normalize_score_style(score_style)
        visual_warnings.extend(list(validation.get("warnings") or []))
        from web_frontend.backend.agent_c.figure_engine.edit_scope import classify_plot_patch

        if not accepted_patch and not is_redraw_only_request(instruction):
            raise PlotEditError("没有可以应用的改动。" + " ".join(visual_warnings))
        out_name = filename or stable_intent_filename(base or type_stem or source.stem)
        checked_patch = dict(accepted_patch)
        if preview_image is not None:
            checked_patch["_preview_image"] = preview_image
        if preview_inputs is not None:
            checked_patch["_preview_inputs"] = preview_inputs
        result = apply_plot_config(
            project_root=project_root,
            session_id=session_id,
            storage_slug=storage_slug,
            source_rel=canonical_rel,
            plot_config_patch=checked_patch,
            instruction=instruction,
            filename=out_name,
            overwrite_intent=True,
        )
        result["edit_mode"] = "semantic"
        result["edit_scope"] = classify_plot_patch(result.get("agent_patch"))
        result["recompute"] = False
        result["evidence_refs"] = refs
        result["visual_warnings"].extend(visual_warnings)
        after_cfg = (result.get("plot_config") or {}).get("data") or {}
        record_edit(result,output_root=output_root,subdir="edited_plots",event_type="plot_edit",
                    before=current, after=after_cfg, input_files=[canonical_rel], user_instruction=instruction)
        return result

    # 通用改图：任意结果 PNG（标题/字号/颜色）
    from web_frontend.backend.generic_plot_edit import (
        GenericPlotEditError,
        apply_generic_plot_edit,
    )

    try:
        result = apply_generic_plot_edit(
            project_root=project_root,
            storage_slug=storage_slug,
            source_rel=canonical_rel,
            instruction=instruction,
            model=model,
            filename=filename,
        )
    except GenericPlotEditError as exc:
        raise PlotEditError(str(exc)) from exc
    except ValueError as exc:
        raise PlotEditError(str(exc)) from exc
    return result


def resolve_chat_plot_edit_tasks(
    *,
    project_root: Path,
    storage_slug: str,
    message: str,
) -> tuple[list[tuple[str, str]], list[dict[str, Any]]]:
    output_root = session_work_dir(project_root, storage_slug).resolve()
    plots = list_editable_plots(output_root)
    tasks = extract_plot_edit_tasks(message, plots)
    if not tasks:
        raise PlotEditError(
            "未找到可 Agent 改图的图片。请先完成分析生成结果图，"
            "或在消息中指明图名/文件名（如 PCA、余弦分布、chemical_class_distribution.png）。"
        )
    return tasks, plots
