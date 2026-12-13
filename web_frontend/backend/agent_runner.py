"""
Web 端编排：A 规划、B 执行、C 出图（三个独立智能体）。

Agent B 使用 MassOmics 独立进程，执行用户确认且摘要匹配的计划。
RAG 索引目录由 webapp 传入（softwares_database / softwares_database_RAG）。
"""
from __future__ import annotations

import sys
from pathlib import Path
if str(Path(__file__).resolve().parents[2]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import asyncio
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Optional


from src.platform_utils import is_windows, normalize_display_path, preferred_raw_converter
from web_frontend.backend.agent_jobs import is_cancelled, run_bound_executor
from web_frontend.backend.tool_registry import ALL_AGENT_TOOL_NAMES, LOCAL_TOOL_ALIASES, is_local_tool, load_all_tools, normalize_agent_tool_name
from web_frontend.backend.plan_utils import guess_tool_name_from_task
from web_frontend.backend.pipeline_utils import differential_csv_has_rows, differential_downstream_blocked, ensure_empty_differential_csv, prune_differential_dependent_tasks
from web_frontend.backend.session_storage import session_upload_dir, session_work_dir
from web_frontend.backend.session_file_resolver import (
    mzml_ready_for_xcms,
    summarize_session_files,
)
from web_frontend.backend.web_llm import WebLLMClient


def build_session_paths(
    session_id: str,
    project_root: Path,
    storage_slug: Optional[str] = None,
) -> dict[str, str]:
    slug = storage_slug or session_id
    upload_path = session_upload_dir(project_root, slug)
    base_path = session_work_dir(project_root, slug)
    paths = {
        "upload": normalize_display_path(upload_path),
        "outputspace": normalize_display_path(base_path),
        "raw": normalize_display_path(upload_path / "raw"),
        "converted_mzml": normalize_display_path(base_path / "converted_mzml"),
        "peaks": normalize_display_path(base_path / "peak_detection_results"),
        "filtered": normalize_display_path(base_path / "filtered_features"),
        "statistical": normalize_display_path(base_path / "statistical_results"),
        "differential": normalize_display_path(base_path / "differential_features"),
        "annotated": normalize_display_path(base_path / "annotation_results"),
        "kegg": normalize_display_path(base_path / "kegg_enrichment_results"),
        "molecular_network": normalize_display_path(base_path / "molecular_network_results"),
        "deepmass": normalize_display_path(base_path / "deepmass_annotation_results"),
    }
    for key in (
        "converted_mzml",
        "peaks",
        "filtered",
        "statistical",
        "differential",
        "annotated",
        "kegg",
        "molecular_network",
        "deepmass",
    ):
        Path(paths[key]).mkdir(parents=True, exist_ok=True)
    return paths


def _prune_remaining_differential_tasks(
    tasks: list[str],
    paths: dict[str, str],
) -> tuple[list[str], str | None]:
    """统计完成后裁剪无法执行的差异相关步骤。"""
    ensure_empty_differential_csv(Path(paths["statistical"]))
    blocked, reason = differential_downstream_blocked(paths)
    if not blocked:
        return tasks, None
    kept, removed = prune_differential_dependent_tasks(tasks)
    if not removed:
        return tasks, None
    return kept, reason


def build_data_list(upload_dir: str, paths: dict[str, str], *, meta_report: dict | None = None) -> str:
    return "\n".join(summarize_session_files(paths, upload_dir, meta_report=meta_report))


def build_metadata_csv(upload_dir: str, *, report: dict | None = None) -> str:
    from web_frontend.backend.session_metadata import format_metadata_file_description

    return format_metadata_file_description(upload_dir, report=report)


def _scan_existing_outputs(paths: dict[str, str]) -> list[str]:
    """列出 inputspace/outputspace 中已存在的关键产物，供计划阶段跳过重复步骤。"""
    found: list[str] = []
    if mzml_ready_for_xcms(paths, paths["upload"]):
        found.append("mzML input (inputspace and/or converted_mzml)")
    file_checks: list[tuple[Path, str]] = [
        (Path(paths["peaks"]) / "feature_table.csv", "XCMS feature_table.csv"),
        (Path(paths["peaks"]) / "spectra.mgf", "XCMS spectra.mgf"),
        (Path(paths["filtered"]) / "feature_table_filtered_imputed.csv", "filtered imputed table"),
    ]
    if differential_csv_has_rows(paths):
        file_checks.append(
            (Path(paths["statistical"]) / "differential_metabolites.csv", "differential_metabolites.csv")
        )
    file_checks.extend([
        (Path(paths["differential"]) / "differential_spectra.mgf", "differential_spectra.mgf"),
        (
            Path(paths["annotated"]) / "differential_feature_table_library_match_clean&add.csv",
            "annotation results",
        ),
        (Path(paths["molecular_network"]) / "molecular_network.graphml", "GNPS molecular network"),
        (Path(paths["deepmass"]) / "top1_annotations.csv", "DeepMASS2 annotations"),
    ])
    for path, label in file_checks:
        if path.is_file():
            found.append(label)
    return found


_PLAN_REVIEW_FOOTER = (
    "\n\n---\n\n"
    "请审阅上述计划后回复 **确认计划**；修改意见将重新规划。未确认前不会执行。\n"
)


def _plan_preview_for_chat(preview: str) -> str:
    """计划正文后附审阅提示；若文末已有「确认计划」则不再重复。"""
    body = (preview or "").rstrip()
    if not body:
        return _PLAN_REVIEW_FOOTER
    if "确认计划" in body[-1200:]:
        return body + "\n"
    return body + _PLAN_REVIEW_FOOTER


def build_web_goal_description(
    user_message: str,
    paths: dict[str, str],
    *,
    existing_outputs: Optional[list[str]] = None,
    recent_messages: Optional[list[dict]] = None,
) -> str:
    """Web 专用目标描述：白名单工具流程 + 已有产物 + 本轮用户意图。"""
    pref = preferred_raw_converter()
    convert_tool = str(pref["tool"])
    if is_windows():
        platform_note = (
            "Windows: use convert_raw_to_mzml_msconvert for .raw (Docker required). "
            "Do NOT use ThermoRawFileParser."
        )
    else:
        platform_note = (
            f"Linux: prefer {convert_tool} ({pref.get('reason', '')}). "
            "Use convert_raw_to_mzml_msconvert only when ThermoRawFileParser is unavailable."
        )

    upload = paths["upload"]
    raw_in = paths.get("raw") or str(Path(upload) / "raw")
    converted = paths["converted_mzml"]
    peaks = paths["peaks"]
    filtered = paths["filtered"]
    statistical = paths["statistical"]
    annotated = paths["annotated"]

    history_lines: list[str] = []
    if recent_messages:
        for msg in recent_messages[-8:]:
            role = msg.get("role", "")
            content = (msg.get("content") or "").strip()
            if not content or role not in ("user", "assistant"):
                continue
            if len(content) > 400:
                content = content[:400] + "..."
            history_lines.append(f"- [{role}] {content}")

    existing = existing_outputs or []
    existing_block = (
        "None yet."
        if not existing
        else "\n".join(f"  - {x}" for x in existing)
    )

    history_block = (
        "No prior messages in this session."
        if not history_lines
        else "\n".join(history_lines)
    )

    return f"""
CURRENT user request (highest priority — plan must reflect THIS message, not only defaults):
{user_message.strip()}

Recent conversation (for context only):
{history_block}

Already generated outputs (SKIP redundant steps if these exist unless user asks to re-run):
{existing_block}

Platform: {platform_note}

You MUST call tools to execute when the user asks for analysis, plot editing, or figure merging; do not only give textual advice.
Do NOT claim files were created unless a tool actually returned a file path.
ANTI-HALLUCINATION: emit a plan of Use <tool> steps only — never fake progress logs, success reports, or invented paths.

Allowed tools: use ONLY exact names from available_tools (MCP whitelist + local visual).

Default recommended pipeline (when user does not ask for alternatives):
1. {convert_tool} — input_dir={raw_in}, output_dir={converted} (skip if user uploaded .mzML only, or mzML already covers all .raw)
2. data_preprocessing_xcms — input_dir: mzML from inputspace or {converted} (auto-synced), output_dir={peaks}
3. feature_filtering_and_missing_value_imputation_knn — input_dir={peaks} (feature_table.csv), output_dir={filtered}
4. statistical_analysis_mixomics — input_dir={filtered}, metadata_csv under {upload}, output_dir={statistical}
   (runtime auto-aligns metadata.csv Sample names to the feature table; stale DY-* rows are regenerated)
   Optional args from user intent: group_column (PLS-DA Y, default Group), contrast_group1/contrast_group2 (volcano A vs B)
5. extract_differential_features — differential_csv + input_mgf from prior steps or outputspace, output_dir under outputspace
6. spectral_annotation — input_dir/output_dir under outputspace
7. kegg_compound_enrichment — input_dir/output_dir under outputspace
8. molecular_networking_gnps — input_mgf from differential_spectra.mgf, spectra.mgf, or uploaded .mgf; output_dir={paths.get('molecular_network', paths['outputspace'] + '/molecular_network_results')}
9. deepmass_annotation — input_dir={paths.get('deepmass', paths['outputspace'] + '/deepmass_annotation_results')} (uploaded .mgf auto-copied to differential_spectra.mgf), output_dir={paths.get('deepmass', paths['outputspace'] + '/deepmass_annotation_results')}
10. plot_edit — edit ANY existing result PNG via natural language (title/colors/fonts); for PCA/PLS-DA also supports color_by metadata column or k-means cluster coloring on existing scores (no mixOmics re-run); semantic SVG re-render when data CSV exists, otherwise generic title/style edit; writes edited_plots/
11. image_merge — merge multiple PNGs into one composite under merged_figures/
12. merge_edit — re-layout an existing merged figure (labels/font size/cols) using its .merge.json

Alternatives (pick when user explicitly asks, or when default tool is unsuitable):
- Conversion: convert_raw_to_mzml_OpenMS_FileConverter, data_transformation_proteowizard(_batch), mzml_directory_to_mgf
- Preprocessing: data_preprocessing_openms / mzmine / kpic / pitracer / tracmass / peakonly, mzmine_lcms_datapreprocess
- Peak steps: peak_detection_*, peak_picking_openms, feature_detection_openms, align_*, group_peaks_*, fill_missing_peaks_*, filter_redundant_*, redundant_feature_filtering_*, isotope_analysis_openms, identify_isotopes_openms_IsotopeTools, peak_group_alignment_openms, align_features_mzmine_joint_aligner
- Networking: molecular_networking_fbmn / ms2lda / molnetenhancer
- Library match: library_match_* (cosine/jaccard/spectral_entropy/spec2vec/ms2deepscore/blink/msbert/pair_from_mgf/full_workflow)

CRITICAL path rules after XCMS (default pipeline):
- Do NOT call peak_group_alignment_openms unless *.featureXML already exists under openms_feature_detection_results.
- For molecular_networking_fbmn after XCMS: use peak_detection_results/spectra.mgf (or differential_spectra.mgf) + feature_table.csv / feature_table_filtered_imputed.csv — NEVER require openms_aligned_features/.
- For molecular_networking_ms2lda: use peak_detection_results/spectra.mgf (feature-aligned full MS2 corpus). Do NOT use differential_spectra.mgf for Motif discovery.
- metadata.csv Sample must match feature-table column names; runtime will auto-align/regenerate if mismatched.

If user uploads .mzML only (no .raw), start with data_preprocessing_xcms (or an alternative preprocessing tool if requested) — do NOT require raw conversion.
If user uploads .mgf only and asks for DeepMASS, plan ONLY deepmass_annotation (no XCMS). Empty differential_metabolites.csv is OK.
If the user asks to edit plot style (title/color/font/align) or recolor existing PCA/PLS WITHOUT re-running analysis, plan plot_edit only — never invent PNG paths.
If user asks analysis AND mapping together (做PCA并按Batch着色 / FBMN按化学类看拓扑 / 火山p<0.01 / KEGG按Count着色): plan analysis tools ONLY; runtime auto-recolors/rethresholds afterward. Do NOT plan a chain of plot_edit recolor/threshold/channel steps.
If the user asks to merge images / make a panel figure, plan image_merge AFTER the analysis steps that produce those PNGs (and merge_edit only to adjust an existing merge).
Never invent tool names like plot_merge; the only merge tools are image_merge and merge_edit.
Merged outputs go under merged_figures/ (never merged_plots/).
Preferred plan shape: [analysis tools…] → optional image_merge → optional merge_edit. Keep plot_edit out of analysis+mapping plans.
Figures from statistical_analysis_mixomics / molecular_networking_* / kegg are frontend-editable afterward.

Path roots: upload={upload}, outputspace={paths['outputspace']}

If the user message is casual chat or unrelated to mass spec analysis / plotting / merging, return a plan with ZERO steps (empty plan array).
If outputs already exist in inputspace or outputspace, only plan the steps still needed for the user's current request.
If .raw files exist under {raw_in} but no matching mzML in inputspace or {converted}, the FIRST step MUST be {convert_tool}.
"""


async def _load_allowed_tools():
    return await load_all_tools()


def _append_output_png_visuals(
    visual_results: list[dict[str, Any]],
    out_dir: str | Path | None,
    root: Path,
    *,
    kind: str,
    limit: int = 24,
) -> int:
    """把工具输出目录下的 PNG 记入 visual_results（供聊天预览 / 图库刷新）。"""
    if not out_dir:
        return 0
    base = Path(str(out_dir))
    if not base.is_dir():
        return 0
    existing = {
        str(item.get("file") or "").strip()
        for item in visual_results
        if isinstance(item, dict)
    }
    pngs = [
        p
        for p in base.rglob("*.png")
        if p.is_file() and "edited_plots" not in p.parts
    ]
    pngs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    added = 0
    root_res = root.resolve()
    for png in pngs:
        if added >= limit:
            break
        try:
            rel = png.resolve().relative_to(root_res).as_posix()
        except Exception:
            continue
        if rel in existing:
            continue
        visual_results.append({"kind": kind, "file": rel})
        existing.add(rel)
        added += 1
    return added


def _needs_mcp_session(tasks: list[str]) -> bool:
    """计划中是否包含需要 MCP stdio 的工具（非本地 visual）。"""
    for task in tasks:
        name = guess_tool_name_from_task(task, ALL_AGENT_TOOL_NAMES)
        name = normalize_agent_tool_name(name)
        if name and not is_local_tool(name):
            return True
        # 未猜到工具名时保守打开 MCP
        if not name:
            lower = task.lower()
            if any(
                alias in lower
                for alias in (
                    "plot_edit",
                    "image_merge",
                    "merge_edit",
                    *LOCAL_TOOL_ALIASES.keys(),
                )
            ):
                continue
            return True
    return False


async def stream_agent_pipeline(
    *, user_message: str, session_id: str, storage_slug: Optional[str] = None,
    project_root: Path, persist_dir: str, source_dir: str, model: Optional[str] = None,
    temperature: float = 0.0, llm_api_key: Optional[str] = None, llm_base_url: Optional[str] = None,
    cancel_event: Optional[asyncio.Event] = None,
    is_disconnected: Optional[Callable[[], Awaitable[bool]]] = None,
    recent_messages: Optional[list[dict]] = None, mode: str = "full",
    is_plan_review: bool = False,
) -> AsyncIterator[dict]:
    from web_frontend.backend.agent_a.massomics_planner import (
        run_massomics_planning, save_massomics_plan_files, write_web_analysis_plan_from_massomics,
    )
    from web_frontend.backend.agent_b.massomics_executor import stream_massomics_b_execution
    from web_frontend.backend.plan_lock import revoke_plan_confirmation, validate_plan_lock

    paths = build_session_paths(session_id, project_root, storage_slug=storage_slug)

    async def should_stop():
        return is_cancelled(cancel_event) or (is_disconnected is not None and await is_disconnected())

    if await should_stop():
        yield {"cancelled": True}
        return
    if mode == "execute":
        try:
            locked_path, _document = validate_plan_lock(paths["outputspace"])
        except ValueError as error:
            yield {"error": str(error)}
            return
        async for event in stream_massomics_b_execution(paths=paths, session_id=session_id,
            project_root=Path(project_root), plan_path=locked_path, goal_text=user_message,
            cancel_event=cancel_event, should_stop=should_stop):
            yield event
        return

    revoke_plan_confirmation(paths["outputspace"])
    try:
        prior_plan = None
        if is_plan_review:
            _, prior_plan = validate_plan_lock(paths["outputspace"], require_confirmed=False)
        from web_frontend.backend.session_metadata import ensure_metadata_from_inputs
        try:
            _, metadata = ensure_metadata_from_inputs(paths["upload"], paths=paths)
        except FileNotFoundError:
            metadata = None
        data_list = build_data_list(paths["upload"], paths, meta_report=metadata)
        goal = build_web_goal_description(user_message, paths, existing_outputs=_scan_existing_outputs(paths),
                                           recent_messages=recent_messages)
        tools = await _load_allowed_tools()
        llm = WebLLMClient(model=model, api_key=llm_api_key, base_url=llm_base_url)
        yield {"delta": "正在生成分析计划，请在生成后确认。\n"}
        cancelled, result = await run_bound_executor(
            lambda: run_massomics_planning(user_message=user_message, goal=goal,
                data_list=str(data_list), paths=paths, registered_tools=[tool.name for tool in tools],
                llm_client=llm, temperature=temperature, project_root=Path(project_root),
                prior_plan=prior_plan),
            session_id=session_id, cancel_event=cancel_event, should_stop=should_stop)
        if cancelled or await should_stop():
            yield {"cancelled": True}
            return
        tasks, document, metadata = result
        if not document.get("steps"):
            raise ValueError("规划没有返回分析步骤")
        output = Path(paths["outputspace"])
        _json_path, markdown_path = save_massomics_plan_files(output, document,
            knowledge_context=metadata.get("knowledge_context"))
        write_web_analysis_plan_from_massomics(output, plan_doc=document, tasks=tasks,
            data_understanding=str(data_list), user_message=user_message, project_root=Path(project_root))
        yield {"delta": _plan_preview_for_chat(markdown_path.read_text(encoding="utf-8"))}
        yield {"plan_ready": True, "n_steps": len(document["steps"])}
    except Exception as error:
        yield {"error": f"规划失败：{error}"}
