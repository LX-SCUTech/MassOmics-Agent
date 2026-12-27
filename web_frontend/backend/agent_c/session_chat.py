"""会话内跑 Agent C，或在缺少 B 结果时给出交接说明。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator

from agent_c.runner import run_agent_c
from agent_c.delivery_history import active_results_root as _active_results_root, handoff_digests, report_source
from web_frontend.backend.session_storage import session_upload_dir, session_work_dir


def stream_session_agent_c(
    *,
    project_root: Path,
    session_id: str,
    storage_slug: str,
    user_message: str,
    intent: str,
    goal_text: str = "",
    allow_report_reuse: bool = True,
    execution_run: str | None = None,
    cancelled=None,
) -> Iterator[dict[str, Any]]:
    """产出 SSE 事件：delta / visual_results / chat_image / error。"""
    output_root = session_work_dir(project_root, storage_slug)
    try:
        if execution_run is None and allow_report_reuse:
            results_root = _active_results_root(output_root)
        else:
            from src.run_directories import existing_run_directory
            if not execution_run:
                raise ValueError("缺少本次 B 交接目录")
            results_root = existing_run_directory(output_root, execution_run)
        required = (
            ("plan_final.json", "最终执行记录"),
            ("artifact_manifest.json", "产物总清单"),
        )
        missing = [f"{label}（{name}）" for name, label in required if not (results_root / name).is_file()]
        if missing:
            yield {"error": (
                f"未找到可用于生成报告的分析结果。本次缺少新版 B 的{'、'.join(missing)}。"
                "请先在本会话中查看 B 的分析进度，确认结果已保存后再重试。"
            )}
            return
        base = results_root / "agent_c_output"
        from web_frontend.backend.agent_intent import classify_frontend_intent

        redraw = re.search(r"(?:重新.{0,4}|按方案)(作图|出图|画图|绘图)|重画|重绘|redraw|rerender",
                           user_message, flags=re.IGNORECASE)
        report_only = (allow_report_reuse and intent == "c_report" and not redraw
                       and classify_frontend_intent(user_message) != "c_from_results"
                       and report_source(base, results_root, handoff_digests(results_root)) is not None)
        yield {"delta": ("正在复用已审核图件并更新报告…\n\n" if report_only
                         else "正在根据 B 的实际结果作图并撰写报告…\n\n")}
        manifest = run_agent_c(
            results_dir=results_root,
            external_table_dirs=[session_upload_dir(project_root, storage_slug)],
            goal_text=goal_text or user_message,
            report_only=report_only,
            cancelled=cancelled,
        )
        out = Path(manifest["manifest"]).parent
    except Exception as exc:
        yield {"error": f"Agent C 失败: {exc}"}
        return

    checklist_md = manifest.get("figure_checklist_md") or ""
    if checklist_md:
        yield {"delta": checklist_md + "\n\n"}

    for preview in manifest.get("review_required", []):
        path = Path(preview["png"]).resolve()
        if path.is_file() and path.is_relative_to((out / "figures").resolve()) and path.is_relative_to(output_root.resolve()):
            yield {"delta": f"排版待复核，未纳入报告 · {preview['title']}\n"}
            yield {"chat_image": {"file": path.relative_to(output_root.resolve()).as_posix(), "kind": "agent_c"}}

    status = manifest.get("status")
    if status == "failed":
        yield {"error": "Agent C 未生成有效图件或完整报告"}
        return
    n_ok = manifest.get("n_rendered") or 0
    n_bad = manifest.get("n_incomplete") or 0
    report = (manifest.get("report") or {}).get("markdown") or ""
    report_pdf = (manifest.get("report") or {}).get("pdf") or ""
    yield {
        "delta": (
            f"**状态**：{status}；" + (f"复用 {n_ok} 张已有图" if manifest.get("report_only") else f"完成 {n_ok} 张图")
            + (f"，{n_bad} 张未完成" if n_bad else "")
            + "。\n\n"
        )
    }
    for warning in (manifest.get("warnings") or [])[:3]:
        yield {"delta": f"ℹ️ {warning}\n"}

    if report:
        yield {
            "delta": (
                "📄 **分析报告已生成** — 聊天下方可点击 **「查看分析报告」** 一键预览"
                "（含图表与深度解读），无需到 outputspace 找文件。\n\n"
            )
        }
    if report_pdf:
        yield {"delta": f"PDF：`{report_pdf}`\n\n"}

    visual: list[dict[str, Any]] = []
    for fig in manifest.get("figures") or []:
        png = fig.get("png")
        st = fig.get("status")
        if st != "rendered" or not png:
            cap = (fig.get("caption") or "").strip()
            if cap:
                yield {"delta": cap + "\n\n"}
            elif fig.get("missing_reason"):
                yield {"delta": f"- {fig.get('figure_id')}: {fig['missing_reason']}\n"}
            continue
        try:
            rel = str(Path(png).resolve().relative_to(output_root.resolve())).replace("\\", "/")
        except ValueError:
            continue
        # 聊天区只预览 C 新渲染图；B 侧已有 PNG 仅在报告/图库中展示
        if st == "rendered" and not manifest.get("report_only") and Path(png).resolve().is_relative_to((out / "figures").resolve()):
            visual.append({"kind": "agent_c", "file": rel})
            yield {"chat_image": {"file": rel, "kind": "agent_c"}}
        cap = (fig.get("caption") or "").strip()
        if cap:
            yield {"delta": cap + "\n\n"}
        elif fig.get("missing_reason"):
            yield {"delta": f"- {fig.get('figure_id')}: {fig['missing_reason']}\n"}

    if visual:
        yield {"visual_results": visual}

    report_md = (manifest.get("report") or {}).get("markdown") or ""
    if report_md:
        try:
            rel = str(Path(report_md).resolve().relative_to(output_root.resolve())).replace("\\", "/")
        except ValueError:
            yield {"error": "报告路径不属于当前会话"}
            return
        yield {
            "agent_c_report": {
                "report_rel": rel,
                "status": status,
                "view_url": f"/api/sessions/{session_id}/agent-c/report",
                "n_rendered": manifest.get("n_rendered"),
                "insights_enabled": bool((manifest.get("report") or {}).get("insights_enabled")),
            }
        }
