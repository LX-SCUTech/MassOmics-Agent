import hashlib
import logging
import os
import json
import re
import sys
import asyncio
import shutil
import tempfile
from functools import wraps
from urllib.parse import unquote, urlencode
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Literal, Optional

# 添加项目根目录到Python路径
_PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from web_frontend.backend.agent_jobs import (
    JobAlreadyActive, is_current_job, job_is_cancelling, session_request, session_write_access,
    JobEvent, cancel_job, clear_job, has_active_job, is_cancelled, register_job, run_bound_executor,
    attach_stream_hub, detach_stream_hub, get_live_stream, has_live_stream,
)
from web_frontend.backend.anti_hallucination import chat_guard_messages
from web_frontend.backend.plot_versioning import distinct_chat_files
from web_frontend.backend.gallery import UnavailableImages, annotate_gallery, require_current_images
from web_frontend.backend.session_storage import (
    REQUESTED_PLOT_LOCK, RequestedPlotBusy, RequestedPlotLockError,
    requested_plot_lock, requested_plot_running,
    default_session_title,
    existing_storage_slug,
    current_workspace_dirs, bind_workspace, MissingInputs,
    readonly_workspace,
    derive_title_from_message,
    is_placeholder_session_title,
    session_upload_dir as storage_upload_dir,
    session_work_dir,
    edited_plots_dir,
    merged_figures_dir,
    import_files_into_upload_dir,
    session_input_lock,
    ImportConflictError,
)

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from web_frontend.backend.session_repository import SessionRepository, message_planning_input
from web_frontend.backend.request_models import (
    ShareSessionRequest,
    ChatRequest,
    CreateSessionRequest,
    ImportServerPathRequest,
    RenameSessionRequest,
    ChatStreamRequest,
    LlmProbeRequest,
    ImageEditSaveRequest,
    PlotlyEditSaveRequest,
    SemanticPlotSaveRequest,
    PlotEditAgentRequest,
    ImageMergeEditRequest,
    PaperFigureRequest,
    RequestedPlotRequest,
    MetadataSaveRequest,
    AgentCInventoryRequest,
    AgentCRunRequest,
    AgentCSessionRunRequest,
)

from web_frontend.backend.web_llm import WebLLMClient as LLM_Client
from src.llm_security import ModelRequestError, format_llm_api_error
from web_frontend.backend.llm_security import redact_secrets
from src.platform_utils import check_agent_runtime, get_runtime_summary, normalize_display_path
from src.runtime_paths import load_project_environment, resolve_runtime_paths


load_project_environment(_PROJECT_ROOT)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
WEB_ROOT = Path(__file__).resolve().parents[1]
STATIC_DIR = WEB_ROOT / "static"


def _current_workspace(session):
    try:
        _, output = current_workspace_dirs(PROJECT_ROOT, session["storage_slug"])
    except (ValueError, OSError):
        return None
    return output


def _request_workspace(request, session_id, *, writing):
    session = db_get_session(session_id)
    if not session:
        raise HTTPException(404, "session not found")
    expected = request.headers.get("X-MOA-Run")
    expected = unquote(expected) if expected else request.query_params.get("run")
    if (writing or expected is not None) and expected != session["storage_slug"]:
        raise HTTPException(409, "会话运行目录已变化或未指定，请刷新后重试")
    slug = resolve_storage_slug(session_id)
    try:
        shared_directory = _session_repository().has_other_session_for_directory(session_id, slug)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if shared_directory:
        raise HTTPException(409, "多个会话关联同一目录，无法安全读取")
    paths = resolve_runtime_paths(PROJECT_ROOT)
    if any((root / slug).is_symlink() for root in (paths.inputspace, paths.outputspace)):
        raise HTTPException(409, "会话目录指向其他位置，无法安全读取")
    root = _current_workspace(session)
    if writing and not root:
        raise HTTPException(409, "历史分析只供查看，请新建分析")
    return root


async def _protect_session(request: Request):
    session_id = request.path_params.get("session_id")
    if not session_id:
        yield
        return
    endpoint = request.scope["endpoint"]
    exclusive = endpoint in (clear_session, delete_session, delete_workspace_file)
    async with session_request(session_id, exclusive=exclusive):
        # Clear, delete and share already compare the supplied run in their transaction.
        writing = request.method not in {"GET", "HEAD"} and endpoint not in (clear_session, delete_session, share_session)
        root = _request_workspace(request, session_id, writing=writing)
        token = readonly_workspace.set(root is None)
        try:
            if root is None:
                yield
            else:
                with bind_workspace(root):
                    if writing or exclusive:
                        with session_write_access(root, session_id=session_id, command=exclusive):
                            yield
                    else:
                        yield
        finally:
            readonly_workspace.reset(token)


async def _protect_chat(req: ChatStreamRequest, request: Request):
    async with session_request(req.session_id):
        root = _request_workspace(request, req.session_id, writing=True)
        with bind_workspace(root), session_write_access(root, session_id=req.session_id):
            yield


app = FastAPI(title="MOA Web UI", dependencies=[Depends(_protect_session)])


@app.exception_handler(JobAlreadyActive)
async def _session_busy(request: Request, exc: JobAlreadyActive):
    return JSONResponse({"detail": "会话正在使用或清理中，请稍后重试"}, status_code=409)


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

from web_frontend.backend.accounts import install as install_accounts

install_accounts(app)

_logger = logging.getLogger(__name__)


try:
    from web_frontend.backend.semantic_plot_renderer import is_vl_convert_available

    if is_vl_convert_available():
        _logger.info("vl-convert-python 可用 (python=%s)", sys.executable)
    else:
        _logger.warning(
            "vl-convert-python 未安装 (python=%s)，plot_edit 将回退 matplotlib 导出 PNG",
            sys.executable,
        )
except Exception as exc:
    _logger.warning("语义图表导出自检失败: %s", exc)


def _session_repository() -> SessionRepository:
    from web_frontend.backend.accounts import open_conversation_db, other_account_uses_directory
    try:
        return SessionRepository(Path(open_conversation_db()), PROJECT_ROOT,
                                 other_owner=other_account_uses_directory)
    except LookupError as exc:
        raise HTTPException(503, "当前账号的会话库暂时不可用，请重新登录或核对原库") from exc


def db_list_sessions() -> list[dict]:
    return _session_repository().db_list_sessions()


def db_get_session(session_id: str) -> Optional[dict]:
    return _session_repository().db_get_session(session_id)


def db_set_workflow(
    session_id: str,
    status: str,
    *,
    bump_plan: bool = False,
    lock_plan: bool = False,
) -> None:
    return _session_repository().db_set_workflow(session_id, status, bump_plan=bump_plan, lock_plan=lock_plan)


def db_create_session(title: str, model: Optional[str], temperature: float) -> str:
    return _session_repository().db_create_session(title, model, temperature)


def db_rename_session(session_id: str, title: str) -> None:
    return _session_repository().db_rename_session(session_id, title)


def db_get_messages(session_id: str) -> list[dict]:
    return _session_repository().db_get_messages(session_id)


def db_append_message(session_id: str, role: str, content: str) -> str:
    return _session_repository().db_append_message(session_id, role, content)


def maybe_update_title_from_first_user_message(session_id: str, new_title: str) -> None:
    sess = db_get_session(session_id)
    if not sess or not new_title:
        return
    current_title = (sess.get("title") or "").strip()
    if not is_placeholder_session_title(current_title):
        return
    db_rename_session(session_id, new_title)


def db_get_message(message_id: int) -> Optional[dict]:
    return _session_repository().db_get_message(message_id)


def db_truncate_messages_after(session_id: str, message_id: int) -> None:
    return _session_repository().db_truncate_messages_after(session_id, message_id)


def resolve_storage_slug(session_id: str) -> str:
    sess = db_get_session(session_id)
    if not sess:
        return session_id
    return existing_storage_slug(PROJECT_ROOT, session_id, sess.get("storage_slug") or session_id)


def _session_has_result_figures(session_id: str) -> bool:
    from web_frontend.backend.workflow import session_has_result_figures

    slug = resolve_storage_slug(session_id)
    return session_has_result_figures(PROJECT_ROOT, slug)


def _resolve_session_chat_action(
    session_id: str,
    user_message: str,
    sess: dict,
    *,
    has_figs: bool,
) -> tuple[str, str | None, dict]:
    """LLM 路由 + 规则兜底；返回 (action, clarify_message, meta)。"""
    from web_frontend.backend.chat_router import resolve_chat_action
    from web_frontend.backend.workflow import session_has_locked_plan
    from web_frontend.backend.web_llm import get_llm_override

    llm_client = None
    try:
        from web_frontend.backend.chat_router import llm_router_enabled

        if llm_router_enabled():
            llm_client = LLM_Client(
                model=get_llm_override().get("model") or os.getenv("MASSAGENT_ROUTER_MODEL", "").strip() or None
            )
    except Exception:
        llm_client = None

    slug = resolve_storage_slug(session_id)
    action, clarify, meta = resolve_chat_action(
        sess.get("workflow_status"),
        user_message,
        has_result_figures=has_figs,
        has_locked_plan=session_has_locked_plan(PROJECT_ROOT, slug),
        project_root=PROJECT_ROOT,
        storage_slug=slug,
        llm_client=llm_client,
    )
    return action, clarify, meta


def safe_filename(name: str) -> str:
    # 简单防御：去掉路径分隔符，避免目录穿越
    return name.replace("/", "_").replace("\\", "_")


def _session_metadata_paths(session_id: str) -> dict[str, str]:
    from web_frontend.backend.agent_runner import build_session_paths

    slug = resolve_storage_slug(session_id)
    return build_session_paths(session_id, PROJECT_ROOT, storage_slug=slug)


def parse_models_from_env() -> List[str]:
    configured = os.getenv("LLM_MODEL_CANDIDATES", "")
    values = [item.strip() for item in configured.split(",") if item.strip()]
    default_model = os.getenv("LLM_MODEL_ID", "").strip()
    if default_model and default_model not in values:
        values.insert(0, default_model)
    return values


async def _agent_c_session_results(request: Request, session_id: str):
    """Apply the same workspace guard to C endpoints without a session path parameter."""
    from agent_c.delivery_history import active_results_root

    async with session_request(session_id):
        root = _request_workspace(request, session_id, writing=True)
        with session_write_access(root, session_id=session_id), bind_workspace(root):
            try:
                run = active_results_root(root).resolve()
            except (OSError, ValueError) as exc:
                raise HTTPException(409, str(exc)) from exc
            yield run


def _check_agent_c_paths(run: Path, results_dir: str, output_dir: str | None = None):
    if not results_dir or (PROJECT_ROOT / results_dir).resolve() != run:
        raise HTTPException(400, "只能使用当前会话回执对应的结果目录")
    if output_dir and (PROJECT_ROOT / output_dir).resolve() != run / "agent_c_output":
        raise HTTPException(400, "会话报告只能写入本次分析的报告目录")


# 常见 OpenAI 兼容供应商预设（前端弹窗下拉）
LLM_PROVIDER_PRESETS: list[dict] = [
    {
        "id": "server",
        "models": [],
        "label": "使用服务端默认 (.env)",
        "base_url": "",
        "model_hint": "",
    },
    {
        "id": "dashscope",
        "models": ["qwen-plus", "qwen-turbo", "qwen-max", "qwen3-coder-plus"],
        "label": "阿里云百炼 DashScope",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_hint": "qwen-plus",
    },
    {
        "id": "deepseek",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model_hint": "deepseek-chat",
    },
    {
        "id": "openai",
        "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini"],
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model_hint": "gpt-4o-mini",
    },
    {
        "id": "siliconflow",
        "models": ["Qwen/Qwen2.5-7B-Instruct", "deepseek-ai/DeepSeek-V3"],
        "label": "硅基流动 SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "model_hint": "Qwen/Qwen2.5-7B-Instruct",
    },
    {
        "id": "moonshot",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"],
        "label": "月之暗面 Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "model_hint": "moonshot-v1-8k",
    },
    {
        "id": "zhipu",
        "models": ["glm-4-flash", "glm-4-air", "glm-4"],
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model_hint": "glm-4-flash",
    },
    {
        "id": "custom",
        "models": [],
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "model_hint": "",
    },
]


def _apply_request_llm_override(req: ChatStreamRequest | LlmProbeRequest):
    """启用本次请求的用户 API 覆盖，返回 reset token。"""
    from web_frontend.backend.web_llm import set_llm_override

    return set_llm_override(
        api_key=getattr(req, "llm_api_key", None),
        base_url=getattr(req, "llm_base_url", None),
        model=getattr(req, "model", None),
    )


def session_upload_dir(session_id: str) -> Path:
    slug = resolve_storage_slug(session_id)
    return storage_upload_dir(PROJECT_ROOT, slug)


def list_session_files(session_id: str) -> list[dict]:
    folder = session_upload_dir(session_id)
    items = []
    if not folder.is_dir():
        return items
    for item in sorted(folder.iterdir()):
        if item.is_file() and not item.name.startswith("."):
            items.append(
                {
                    "name": item.name,
                    "path": normalize_display_path(item),
                    "size": item.stat().st_size,
                }
            )
    return items


def _collect_tree_files(root: Path, *, ignore_hidden: bool = False) -> list[dict]:
    if not root.is_dir():
        return []
    files: list[dict] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as exc:
            raise HTTPException(503, "读取文件列表失败，请重试") from exc
        entries.sort(key=lambda entry: entry.name)
        for entry in entries:
            if current == root and entry.name == REQUESTED_PLOT_LOCK:
                continue
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
                is_file = entry.is_file(follow_symlinks=False)
            except OSError as exc:
                raise HTTPException(503, "无法确认文件类型，请重试") from exc
            if is_dir:
                if current in {root / "custom_figures", root / "edited_plots", root / "merged_figures"} and entry.name.startswith(".draft-"):
                    continue
                if ignore_hidden and entry.name.startswith("."):
                    continue
                stack.append(Path(entry.path))
                continue
            if not is_file:
                continue
            path = Path(entry.path)
            if ignore_hidden and any(part.startswith(".") for part in path.relative_to(root).parts):
                continue
            try:
                rel = path.relative_to(root).as_posix()
                stat = entry.stat(follow_symlinks=False)
            except (OSError, ValueError) as exc:
                raise HTTPException(503, "文件列表发生变化，请重试") from exc
            files.append(
                {
                    "name": rel,
                    "path": normalize_display_path(path),
                    "size": stat.st_size,
                    "modified": datetime.fromtimestamp(
                        stat.st_mtime, tz=timezone.utc
                    ).isoformat(timespec="seconds"),
                }
            )

    files.sort(key=lambda item: item["name"])
    return files


def _mark_publication_copies(root: Path, files: list[dict]) -> list[dict]:
    """Keep export files downloadable while linking image copies to their source."""
    root = root.resolve()
    import filecmp
    by_name = {item["name"]: item for item in files}
    for item in files:
        name = Path(item["name"])
        if name.name != "publication_manifest.json" or name.parent.name != "publication":
            continue
        try:
            manifest = json.loads((root / name).read_text(encoding="utf-8"))
            entries = manifest.get("zip_entries") or []
            if not entries:
                entries = [{"source": source, "dest": (figure.get("dest") or {}).get(fmt)}
                           for figure in manifest.get("figures", [])
                           for fmt, source in (figure.get("source") or {}).items()]
            for entry in entries:
                source = Path(entry.get("source") or "")
                if not source.is_absolute():
                    source = root / source
                source = source.resolve()
                target = (root / name.parent / (entry.get("dest") or "")).resolve()
                if not source.is_relative_to(root) or not target.is_relative_to(root):
                    continue
                original = source.relative_to(root).as_posix()
                copy = by_name.get(target.relative_to(root).as_posix())
                if copy and original in by_name and source != target and source.suffix.lower() in {".png", ".svg", ".jpg", ".jpeg", ".webp"}:
                    if (target.is_relative_to(root / name.parent) and not source.is_relative_to(root / name.parent)
                            and source.suffix == target.suffix and filecmp.cmp(source, target, shallow=False)):
                        copy["gallery_source"] = original
        except (OSError, ValueError, AttributeError, TypeError):
            # An incomplete old export must not prevent opening the workspace.
            continue
    return files


def _serialize_session_inputs(handler=None, *, upload=False, listing=False):
    if handler is None:
        return lambda fn: _serialize_session_inputs(fn, upload=upload, listing=listing)

    @wraps(handler)
    def serialized(session_id: str, *args, **kwargs):
        if not db_get_session(session_id):
            raise HTTPException(status_code=404, detail="session not found")
        if readonly_workspace.get():
            return handler(session_id, *args, **kwargs)
        folder = session_upload_dir(session_id)
        if not folder.is_dir():
            if listing:
                return handler(session_id, *args, **kwargs)
            if not upload:
                raise HTTPException(409, "本会话的输入目录暂不可用，请先恢复或补传数据")
            _metadata_write_allowed(session_id)
            folder.mkdir(parents=True, exist_ok=True)
        with session_input_lock(folder):
            return handler(session_id, *args, **kwargs)
    return serialized


def _input_file_kind(name: str) -> str:
    filename = Path(name).name.lower()
    if filename.startswith("metadata") or filename.startswith("readme"):
        return "auxiliary"
    return "data" if Path(filename).suffix in {
        ".raw", ".mzml", ".mzxml", ".mgf", ".csv", ".tsv", ".txt", ".xls", ".xlsx"
    } else "auxiliary"


@_serialize_session_inputs(listing=True)
def get_session_workspace_files(session_id: str) -> dict:
    slug = resolve_storage_slug(session_id)
    upload_root = storage_upload_dir(PROJECT_ROOT, slug)
    output_root = session_work_dir(PROJECT_ROOT, slug)
    inputs = _collect_tree_files(upload_root, ignore_hidden=True)
    for item in inputs:
        item["kind"] = _input_file_kind(item["name"])
    outputs = annotate_gallery(output_root, _mark_publication_copies(output_root, _collect_tree_files(output_root)))
    for item in outputs:
        item["deletable"] = item.get("image_status") == "current" and _deletable_image(Path(item["name"]))
    return {
        "input_counts": {
            "data": sum(item["kind"] == "data" for item in inputs),
            "auxiliary": sum(item["kind"] == "auxiliary" for item in inputs),
        },
        "storage_slug": slug,
        "inputs_dir": normalize_display_path(upload_root),
        "outputs_dir": normalize_display_path(output_root),
        "inputs": inputs,
        "outputs": outputs,
    }


@app.get("/")
def index():
    # index.html 引用带版本号的静态资源；禁止缓存入口，避免部署更新后仍加载旧版 JS/CSS。
    return FileResponse(
        str(WEB_ROOT / "index.html"),
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@app.get("/favicon.ico")
def favicon():
    icon = STATIC_DIR / "favicon.svg"
    if icon.is_file():
        return FileResponse(icon, media_type="image/svg+xml")
    raise HTTPException(status_code=404, detail="favicon not found")


@app.get("/api/runtime-summary")
def runtime_summary():
    return JSONResponse(get_runtime_summary(), headers={"Cache-Control": "no-store"})


@app.get("/api/info")
def app_info():
    runtime = check_agent_runtime()
    return {
        "name": "MOA Web UI",
        "share_hint": "请在当前会话使用分享功能生成只读链接。",
        "runtime": runtime,
        "agent_c": "/api/agent-c/contract",
        "abc_contract": "/api/abc/contract",
        "agent_backends": "/api/agent-backends",
    }


@app.get("/api/agent-backends")
def agent_backends_info():
    from web_frontend.backend.agent_backends import backend_status

    return backend_status()


@app.get("/api/abc/contract")
def abc_contract_info():
    from web_frontend.backend.abc_contract import contract_document
    from web_frontend.backend.agent_backends import backend_status

    doc = contract_document()
    doc["backends"] = backend_status()
    return doc


@app.get("/api/agent-c/contract")
def agent_c_contract():
    from agent_c import contract_document

    return contract_document()


@app.post("/api/agent-c/inventory")
def agent_c_inventory(req: AgentCInventoryRequest, results_dir: Path = Depends(_agent_c_session_results)):
    from agent_c import inventory_results

    _check_agent_c_paths(results_dir, req.results_dir)
    return inventory_results(results_dir)


async def _run_registered_c(session_id, run, **options):
    event = await register_job(session_id)
    async def stopping():
        return event.is_set()

    try:
        cancelled, result = await run_bound_executor(
            lambda: run(**options, cancelled=event.is_set), session_id=session_id,
            cancel_event=event, should_stop=stopping,
        )
        if cancelled:
            raise HTTPException(409, "已请求停止本次报告，后台清理完成后可继续操作")
        return result
    finally:
        await _finish_stream_job(session_id, event)


@app.post("/api/agent-c/run")
async def agent_c_run(session_id: str, req: AgentCRunRequest, results_dir: Path = Depends(_agent_c_session_results)):
    from agent_c import run_agent_c
    from web_frontend.backend.web_llm import llm_override_context

    _check_agent_c_paths(results_dir, req.results_dir, req.output_dir)
    try:
        with llm_override_context(model=req.model, api_key=req.llm_api_key,
                                  base_url=req.llm_base_url):
            return await _run_registered_c(session_id, run_agent_c,
                results_dir=results_dir,
                external_table_dirs=[storage_upload_dir(PROJECT_ROOT, resolve_storage_slug(session_id))],
                language=req.language,
                original_goal=req.original_goal,
                user_description=req.user_description,
                goal_text=req.goal_text,
                report_only=req.report_only,
                use_literature=req.use_literature,
            )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/agent-c/report")
def agent_c_report_view(session_id: str, history: bool = False, version: str = "", snapshot_id: str = ""):
    """一键查看 Agent C 报告：Markdown/HTML + 解读摘要 + 图表列表。"""
    from agent_c.report_view import load_report_bundle
    from web_frontend.backend.session_storage import session_work_dir

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    slug = resolve_storage_slug(session_id)
    output_root = session_work_dir(PROJECT_ROOT, slug)
    try:
        data = load_report_bundle(session_id=session_id, results_dir=output_root, history=history,
                                  version=version, snapshot_id=snapshot_id)
        if readonly_workspace.get():
            data["can_regenerate"] = False
        return data
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/agent-c/report-options")
def agent_c_report_options(session_id: str, snapshot_id: str = "", include_versions: bool = False):
    from agent_c.report_view import historical_report_dir
    from agent_c.delivery_history import active_results_root, current_delivery, list_deliveries
    from agent_c.report_edits import edit_options

    if not db_get_session(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    root = session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id)).resolve()
    result = {"has_history": historical_report_dir(root) is not None, "edits": []}
    if include_versions:
        try:
            result["versions"] = list_deliveries(active_results_root(root) / "agent_c_output")
        except (OSError, ValueError) as exc:
            result["versions_error"] = str(exc)
    if snapshot_id and not readonly_workspace.get():
        try:
            out = current_delivery(active_results_root(root) / "agent_c_output")
            if out:
                rejected = []
                result["edits"] = edit_options(root, out, snapshot_id, rejected=rejected)
                if rejected:
                    result["unavailable_edits"] = rejected
        except (ValueError, OSError) as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    return result


@app.post("/api/sessions/{session_id}/agent-c/regenerate-pdf")
def agent_c_regenerate_pdf(session_id: str, snapshot_id: str):
    """Re-export only the open snapshot from the current session."""
    from agent_c.delivery_history import active_results_root, regenerate_pdf

    if not db_get_session(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    root = session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id)).resolve()
    try:
        pdf = regenerate_pdf(active_results_root(root), snapshot_id)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=f"PDF 生成失败：{exc}") from exc
    return {"pdf_rel": pdf.relative_to(root).as_posix(),
            "markdown_rel": (pdf.parent / "final_report.md").relative_to(root).as_posix()}


@app.post("/api/sessions/{session_id}/agent-c/run")
async def agent_c_run_session(session_id: str, req: AgentCSessionRunRequest):
    """按 B 的运行回执定位本会话的实际结果。"""
    from agent_c.runner import run_agent_c
    from web_frontend.backend.agent_c.session_chat import _active_results_root
    from web_frontend.backend.web_llm import llm_override_context

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    slug = resolve_storage_slug(session_id)
    output_root = session_work_dir(PROJECT_ROOT, slug)
    try:
        results_dir = _active_results_root(output_root)
        if req.results_dir:
            _check_agent_c_paths(results_dir.resolve(), req.results_dir)
        options = {}
        if req.edit is not None:
            from agent_c.delivery_history import current_delivery
            from agent_c.report_edits import selected_edit

            if req.results_dir or not req.report_only:
                raise ValueError("编辑图只能用于本会话当前报告的重写")
            source = current_delivery(results_dir / "agent_c_output")
            if not source:
                raise ValueError("当前没有可更新的报告")
            options["figure_edit"] = selected_edit(output_root.resolve(), source, req.edit.model_dump())
        with llm_override_context(model=req.model, api_key=req.llm_api_key,
                                  base_url=req.llm_base_url):
            return await _run_registered_c(session_id, run_agent_c,
                results_dir=results_dir,
                **options,
                external_table_dirs=[storage_upload_dir(PROJECT_ROOT, resolve_storage_slug(session_id))],
                language=req.language,
                goal_text=req.goal_text,
                report_only=req.report_only,
                use_literature=req.use_literature,
            )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/mcp/inventory")
async def get_mcp_inventory_endpoint():
    """Probe Agent B's MCP server and return its read-only tool inventory."""
    from web_frontend.backend.mcp_inventory import get_mcp_inventory

    return await get_mcp_inventory()


@app.get("/api/mcp/capabilities")
async def get_mcp_capabilities_endpoint(snapshot_id: str):
    """Observe dependencies for a recent discovery, without executing tools."""
    from web_frontend.backend.mcp_capabilities import StaleInventory, get_mcp_capabilities

    try:
        return await get_mcp_capabilities(snapshot_id)
    except StaleInventory as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/models")
def get_models():
    models = parse_models_from_env()
    return {
        "default_model": os.getenv("LLM_MODEL_ID"),
        "default_base_url": (os.getenv("LLM_BASE_URL") or "").strip().rstrip("/"),
        "models": models,
        "providers": LLM_PROVIDER_PRESETS,
        "has_server_key": bool((os.getenv("LLM_API_KEY") or "").strip()),
    }


@app.post("/api/llm/probe")
def probe_llm(req: LlmProbeRequest):
    """用当前表单配置试连一次（不落库、不写会话）。"""
    from web_frontend.backend.web_llm import WebLLMClient, reset_llm_override

    try:
        token = _apply_request_llm_override(req)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=redact_secrets(str(exc))) from None
    try:
        client = WebLLMClient(model=req.model)
        reply = client.think_complete(
            [{"role": "user", "content": "Reply with exactly: ok"}],
            temperature=0.0,
            max_tokens=16,
        )
        text = (reply or "").strip()
        if not text:
            raise HTTPException(status_code=502, detail="LLM 返回为空")
        return {"ok": True, "model": client.model, "preview": text[:80]}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=redact_secrets(str(exc))) from None
    except Exception as exc:
        raise HTTPException(status_code=502, detail=format_llm_api_error(exc)) from None
    finally:
        reset_llm_override(token)


@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        client = LLM_Client(model=req.model)
        # 与 SSE 纯对话一致：注入防幻觉 system
        payload = chat_guard_messages() + [
            {"role": m.role, "content": m.content} for m in req.messages
        ]
        answer = client.think(payload, temperature=req.temperature)
        if not (answer or "").strip():
            raise HTTPException(status_code=500, detail="LLM returned empty response")
        return {"answer": answer}
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=redact_secrets(str(exc))) from None
    except Exception as exc:
        raise HTTPException(status_code=500, detail=format_llm_api_error(exc)) from None


@app.get("/api/sessions")
def list_sessions():
    return {"sessions": db_list_sessions()}


@app.post("/api/sessions")
def create_session(req: CreateSessionRequest):
    title = (req.title or default_session_title()).strip()
    session_id = db_create_session(title=title, model=req.model, temperature=req.temperature)
    return {"session_id": session_id}


@app.post("/api/sessions/{session_id}/references")
@_serialize_session_inputs
def upload_reference(session_id: str, file: UploadFile = File(...)):
    from web_frontend.backend.reference_files import store_reference

    root = Path(_session_metadata_paths(session_id)["outputspace"])
    try:
        return {"id": store_reference(root, file)}
    except (ValueError, OSError) as exc:
        raise HTTPException(
            status_code=400,
            detail="参考资料保存失败，请选择 Markdown、TXT、PDF 或 PNG/JPG",
        ) from exc


@app.post("/api/sessions/{session_id}/files")
@_serialize_session_inputs(upload=True)
def upload_session_files(
    session_id: str,
    files: List[UploadFile] = File(...),
):
    if not files:
        raise HTTPException(status_code=400, detail="no files uploaded")
    folder = session_upload_dir(session_id)
    # Multipart files are already spooled. Stage names privately, then use the
    # same conflict checks and publication contract as server-path imports.
    with tempfile.TemporaryDirectory(prefix=".upload-", dir=folder) as temp:
        names: set[str] = set()
        for upload in files:
            if not upload.filename:
                continue
            filename = safe_filename(upload.filename)
            if filename.startswith("."):
                raise HTTPException(status_code=400, detail="不支持隐藏文件")
            if filename in names:
                raise HTTPException(status_code=409, detail=f"上传批次包含重复文件名：{filename}")
            names.add(filename)
            target = Path(temp) / filename
            with target.open("wb") as handle:
                shutil.copyfileobj(upload.file, handle)
        if not names:
            raise HTTPException(status_code=400, detail="no valid files uploaded")
        return _import_session_inputs(session_id, folder, Path(temp), files=[Path(temp) / name for name in names])


@app.post("/api/sessions/{session_id}/files/from-path")
@_serialize_session_inputs(upload=True)
def import_session_files_from_path(session_id: str, req: ImportServerPathRequest):
    """从服务器导入独立副本，避免经浏览器代理上传大文件。"""
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    raw = (req.path or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="请填写服务器上的文件或目录路径")
    if not os.path.isabs(os.path.expanduser(raw)):
        raise HTTPException(
            status_code=400,
            detail="请使用绝对路径，例如 /home/.../raw",
        )
    source = Path(raw).expanduser()
    folder = session_upload_dir(session_id)
    return _import_session_inputs(session_id, folder, source)


def _import_session_inputs(
    session_id: str, folder: Path, source: Path, *, files: list[Path] | None = None,
) -> dict:
    _metadata_write_allowed(session_id)
    try:
        imported = import_files_into_upload_dir(folder, source, files=files)
    except ImportConflictError as exc:
        raise HTTPException(status_code=409, detail={
            "message": str(exc), "conflicts": exc.names,
            "counts": {"added": 0, "existing": 0, "conflict": len(exc.names), "failed": 0},
        }) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"导入失败：{exc}") from exc
    saved = [
        {
            "name": item["name"],
            "path": normalize_display_path(item["path"]),
            "size": int(item["size"]),
            "status": item["status"],
        }
        for item in imported
    ]
    if not saved:
        raise HTTPException(status_code=400, detail="没有可导入的文件")
    added = any(item["status"] == "added" for item in saved)
    if added:
        _invalidate_metadata_plan(session_id)
    result = _finalize_session_inputs(session_id, folder, saved)
    if added:
        _offer_restored_plan(session_id, folder)
    return result


def _finalize_session_inputs(session_id: str, folder: Path, saved: list[dict]) -> dict:
    metadata_info: dict | None = None
    metadata_error: str | None = None
    try:
        from web_frontend.backend.agent_runner import build_session_paths
        from web_frontend.backend.session_metadata import (
            ensure_metadata_from_inputs,
            format_metadata_report_summary,
        )

        slug = resolve_storage_slug(session_id)
        paths = build_session_paths(session_id, PROJECT_ROOT, storage_slug=slug)

        # 推断只生成预览，正式样本表由用户上传或确认保存。
        _, metadata_info = ensure_metadata_from_inputs(folder, paths=paths)
        metadata_info = {
            **metadata_info,
            "summary": format_metadata_report_summary(metadata_info),
        }
    except FileNotFoundError:
        metadata_info = None
    except Exception as exc:
        metadata_info = None
        metadata_error = str(exc)
        _logger.warning("Input metadata update failed for %s: %s", session_id, exc)
    return {
        "files": saved, "metadata": metadata_info, "metadata_error": metadata_error,
        "counts": {
            "added": sum(item.get("status", "added") == "added" for item in saved),
            "existing": sum(item.get("status") == "existing" for item in saved),
            "conflict": 0, "failed": 0,
        },
    }


@app.get("/api/sessions/{session_id}/workspace-files")
def session_workspace_files(session_id: str):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    return get_session_workspace_files(session_id)


def _resolve_workspace_file(session_id: str, rel: str, source_kind: Literal["input", "output"] | None = None) -> Path:
    rel_path = rel.strip().lstrip("/").replace("\\", "/")
    if not rel_path or ".." in rel_path.split("/"):
        raise HTTPException(status_code=400, detail="invalid file path")
    slug = resolve_storage_slug(session_id)
    roots = [
        storage_upload_dir(PROJECT_ROOT, slug).resolve(),
        session_work_dir(PROJECT_ROOT, slug).resolve(),
    ]
    matches = []
    for kind, root in zip(("input", "output"), roots):
        if source_kind and kind != source_kind:
            continue
        candidate = (root / rel_path).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            continue
        if kind == "output" and candidate == root / REQUESTED_PLOT_LOCK:
            continue
        if candidate.is_file():
            matches.append(candidate)
    if len(matches) > 1:
        raise HTTPException(409, "输入和输出都有该路径，请指定文件来源")
    if matches:
        return matches[0]
    raise HTTPException(status_code=404, detail="file not found")


@app.get("/api/sessions/{session_id}/workspace-file")
def get_workspace_file(session_id: str, rel: str, source_kind: Literal["input", "output"] | None = None):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    path = _resolve_workspace_file(session_id, rel, source_kind)
    media_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".gif": "image/gif",
        ".webp": "image/webp",
        ".svg": "image/svg+xml",
        ".json": "application/json",
        ".pdf": "application/pdf",
        ".zip": "application/zip",
    }
    media_type = media_types.get(path.suffix.lower())
    return FileResponse(
        path, media_type=media_type, filename=path.name,
        headers={"Cache-Control": "no-store, max-age=0"},
    )


_OUTPUT_IMAGE_SIDECAR_SUFFIXES = (
    ".editable.json",
    ".plotly.json",
    ".plot_config.json",
    ".vl.json",
    ".echarts.json",
    ".merge.json",
)


def _deletable_image(relative: Path) -> bool:
    return (len(relative.parts) >= 2 and relative.parts[0] in {"edited_plots", "merged_figures", "custom_figures"}
            and not any(part.startswith(".") for part in relative.parts)
            and relative.suffix.lower() in EDITABLE_IMAGE_SUFFIXES)


@app.delete("/api/sessions/{session_id}/workspace-file")
def delete_workspace_file(session_id: str, rel: str, source_kind: Literal["output"] = "output"):
    """删除 outputspace 中的结果文件（及同名 sidecar）。仅允许 output 目录。"""
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    rel_path = rel.strip().lstrip("/").replace("\\", "/")
    if not rel_path or ".." in rel_path.split("/"):
        raise HTTPException(status_code=400, detail="invalid file path")
    slug = resolve_storage_slug(session_id)
    output_root = session_work_dir(PROJECT_ROOT, slug).resolve()
    target = (output_root / rel_path).resolve()
    try:
        target.relative_to(output_root)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="只能删除会话输出目录中的文件") from exc
    if target == output_root / REQUESTED_PLOT_LOCK or not target.is_file():
        raise HTTPException(status_code=404, detail="file not found")

    if has_active_job(session_id) or sess.get("workflow_status") in {"PLANNING", "EXECUTING", "REPORTING", "CANCELLING"}:
        raise HTTPException(409, "当前任务尚未结束，请稍后管理图件")
    if not _deletable_image(target.relative_to(output_root)):
        raise HTTPException(409, "仅能删除本会话的改图、拼图和按需作图副本，正式分析及历史报告保留")

    _check_workspace_image(output_root, target)
    removed = [rel_path]
    target.unlink()
    stem = target.stem
    parent = target.parent
    # A same-stem SVG is a separate file. Never discard its shared recipe.
    paired = any((parent / f"{stem}{ext}").is_file() for ext in EDITABLE_IMAGE_SUFFIXES)
    for suffix in (_OUTPUT_IMAGE_SIDECAR_SUFFIXES if target.suffix.lower() in EDITABLE_IMAGE_SUFFIXES and not paired else ()):
        side = parent / f"{stem}{suffix}"
        if side.is_file():
            side.unlink()
            removed.append(side.relative_to(output_root).as_posix())
    return {"ok": True, "removed": removed}


EDITABLE_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}


def _check_workspace_image(root, path):
    try:
        require_current_images(root, [path.relative_to(root).as_posix()])
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/sessions/{session_id}/image-edit-record")
def image_edit_record(session_id: str, rel: str):
    from web_frontend.backend.image_edits import read_edit

    root = session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id)).resolve()
    source = _resolve_workspace_file(session_id, rel, "output")
    return JSONResponse(read_edit(root, source), headers={"Cache-Control": "private, no-store"})

@app.post("/api/sessions/{session_id}/image-edits")
def save_image_edit(session_id: str, req: ImageEditSaveRequest):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")

    source = _resolve_workspace_file(session_id, req.source_rel, "output")
    if source.suffix.lower() not in EDITABLE_IMAGE_SUFFIXES:
        raise HTTPException(status_code=400, detail="source file is not an editable image")

    slug = resolve_storage_slug(session_id)
    output_root = session_work_dir(PROJECT_ROOT, slug).resolve()
    try:
        source.relative_to(output_root)
    except ValueError:
        raise HTTPException(status_code=400, detail="only output images can be edited")

    _check_workspace_image(output_root, source)
    from web_frontend.backend.image_edits import publish_edit

    stem = Path(safe_filename(req.filename or f"{source.stem}_edited.png")).stem
    state = req.edit_state or {}
    target, json_target = publish_edit(output_root, edited_plots_dir(output_root), source, stem,
                                       req.image_data, state, "editable")
    stat = target.stat()
    return {
        "file": {
            "name": target.relative_to(output_root).as_posix(),
            "path": normalize_display_path(target),
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
        },
        "editable": {
            "name": json_target.relative_to(output_root).as_posix(),
            "path": normalize_display_path(json_target),
        },
    }


@app.post("/api/sessions/{session_id}/plotly-edits")
def save_plotly_edit(session_id: str, req: PlotlyEditSaveRequest):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")

    source = _resolve_workspace_file(session_id, req.source_rel, "output")
    if source.suffix.lower() not in EDITABLE_IMAGE_SUFFIXES:
        raise HTTPException(status_code=400, detail="source file is not an editable image")

    slug = resolve_storage_slug(session_id)
    output_root = session_work_dir(PROJECT_ROOT, slug).resolve()
    try:
        source.relative_to(output_root)
    except ValueError:
        raise HTTPException(status_code=400, detail="only output images can be edited")

    _check_workspace_image(output_root, source)
    from web_frontend.backend.image_edits import publish_edit

    stem = Path(safe_filename(req.filename or f"{source.stem}_edited.png")).stem
    png_target, json_target = publish_edit(output_root, edited_plots_dir(output_root), source,
                                           stem, req.image_data, req.figure_json, "plotly")
    stat = png_target.stat()
    return {
        "file": {
            "name": png_target.relative_to(output_root).as_posix(),
            "path": normalize_display_path(png_target),
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
        },
        "plotly": {
            "name": json_target.relative_to(output_root).as_posix(),
            "path": normalize_display_path(json_target),
        },
    }


@app.get("/api/sessions/{session_id}/semantic-plot")
def get_semantic_plot(session_id: str, source_rel: str, include_preview: bool = True):
    """Build an editable Vega-Lite preview from source data without writing files."""
    from web_frontend.backend.plot_edit_service import PlotEditError, SemanticUnavailable, get_semantic_plot_payload

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    try:
        return get_semantic_plot_payload(
            project_root=PROJECT_ROOT,
            storage_slug=resolve_storage_slug(session_id),
            source_rel=source_rel,
            include_preview=include_preview,
        )
    except SemanticUnavailable as exc:
        raise HTTPException(400, str(exc), headers={"X-MOA-Edit": "unavailable"}) from exc
    except (PlotEditError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/semantic-plot-edits")
def save_semantic_plot_edit(session_id: str, req: SemanticPlotSaveRequest):
    """Validate semantic controls and export matching Vega-Lite, SVG and PNG files."""
    from web_frontend.backend.plot_edit_service import PlotEditError, apply_plot_config

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    try:
        return apply_plot_config(
            project_root=PROJECT_ROOT,
            session_id=session_id,
            storage_slug=resolve_storage_slug(session_id),
            source_rel=req.source_rel,
            plot_config_patch=req.plot_config,
            filename=req.filename,
        )
    except (PlotEditError, ValueError, FileNotFoundError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/semantic-plot/preview")
def preview_semantic_plot(session_id: str, req: SemanticPlotSaveRequest):
    """Return a validated Vega-Lite preview without creating output files."""
    from web_frontend.backend.plot_edit_service import PlotEditError, get_semantic_plot_payload

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    try:
        return get_semantic_plot_payload(
            project_root=PROJECT_ROOT,
            storage_slug=resolve_storage_slug(session_id),
            source_rel=req.source_rel,
            plot_config_patch=req.plot_config,
        )
    except (PlotEditError, ValueError, FileNotFoundError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/plot-edits/agent")
def agent_plot_edit(session_id: str, req: PlotEditAgentRequest):
    """Agent 解析自然语言改图要求，并导出语义一致的 Vega-Lite/SVG/PNG。"""
    from web_frontend.backend.plot_edit_service import PlotEditError, agent_apply_plot_edit

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    if not req.instruction.strip():
        raise HTTPException(status_code=400, detail="instruction is required")

    slug = resolve_storage_slug(session_id)
    model = (req.model or "").strip() or (sess.get("model") or "").strip() or None
    from web_frontend.backend.web_llm import llm_override_context

    try:
        with llm_override_context(
            api_key=req.llm_api_key,
            base_url=req.llm_base_url,
            model=model,
        ):
            result = agent_apply_plot_edit(
                project_root=PROJECT_ROOT,
                session_id=session_id,
                storage_slug=slug,
                source_rel=req.source_rel,
                instruction=req.instruction.strip(),
                model=model,
                filename=req.filename,
                score_style=req.score_style,
                preview_image=req.preview_image, preview_inputs=req.preview_inputs,
            )
    except (PlotEditError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"plot edit failed: {exc}") from exc
    return result


@app.get("/api/sessions/{session_id}/requested-plot/table")
def requested_plot_table(session_id: str, source_kind: Literal["input", "output"], source_rel: str):
    from agent_c.requested_plot import read_plot_table, table_schema

    if not db_get_session(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    slug = resolve_storage_slug(session_id)
    root = storage_upload_dir(PROJECT_ROOT, slug) if source_kind == "input" else session_work_dir(PROJECT_ROOT, slug)
    try:
        frame, digest = read_plot_table(root, source_rel)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"rows": len(frame), "sha256": digest, "columns": [
        {"name": name, "numeric": kind != "string"} for name, kind in table_schema(frame).items()
    ]}


@app.get("/api/sessions/{session_id}/requested-plot/status")
def requested_plot_status(session_id: str):
    output = session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id))
    try:
        running = requested_plot_running(output)
    except RequestedPlotLockError as exc:
        raise HTTPException(503, str(exc)) from exc
    return JSONResponse({"running": running}, headers={"Cache-Control": "no-store"})


@app.post("/api/sessions/{session_id}/requested-plot")
def requested_plot(session_id: str, req: RequestedPlotRequest):
    from agent_c.requested_plot import TableChanged, generate_requested_plot
    from agent_c.plotting.web_llm import _vision_model
    from web_frontend.backend.web_llm import llm_override_context

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    if not req.instruction.strip():
        raise HTTPException(status_code=400, detail="请输入绘图要求")
    slug = resolve_storage_slug(session_id)
    output = session_work_dir(PROJECT_ROOT, slug)
    source = storage_upload_dir(PROJECT_ROOT, slug) if req.source_kind == "input" else output
    model = req.model or sess.get("model")
    try:
        with requested_plot_lock(output), llm_override_context(
            api_key=req.llm_api_key, base_url=req.llm_base_url, model=model
        ):
            return generate_requested_plot(
                table_root=source, source_rel=req.source_rel, source_kind=req.source_kind,
                output_root=output, instruction=req.instruction.strip(), client=LLM_Client(model=model),
                expected_sha256=req.source_sha256, vision=LLM_Client(model=_vision_model() or model),
            )
    except RequestedPlotBusy as exc:
        raise HTTPException(409, "此运行正在按需作图", headers={"X-MOA-Conflict": "running"}) from exc
    except RequestedPlotLockError as exc:
        raise HTTPException(503, str(exc)) from exc
    except TableChanged as exc:
        raise HTTPException(status_code=409, detail=str(exc), headers={"X-MOA-Conflict": "table"}) from exc
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="请在 Web 服务环境安装项目的 web 依赖") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


@app.get("/api/sessions/{session_id}/paper-figure/vectors")
def paper_vectors(session_id: str):
    from web_frontend.backend.paper_figure_service import verified_vectors

    root = session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id)).resolve()
    return JSONResponse(verified_vectors(root, {f["name"] for f in _collect_tree_files(root)}),
                        headers={"Cache-Control": "no-store"})


@app.post("/api/sessions/{session_id}/paper-figure")
def paper_figure(session_id: str, req: PaperFigureRequest, save: bool = False, preview_hash: str | None = None):
    from agent_c.paper_figure import compose_with_sources, normalize_paper_options
    from web_frontend.backend.paper_figure_service import SourceChanged, save_paper_figure
    from web_frontend.backend.web_llm import llm_override_context

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    root = session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id)).resolve()
    options = normalize_paper_options(req.model_dump(
        exclude={"sources", "llm_api_key", "llm_base_url", "model"}, exclude_none=True))
    try:
        require_current_images(root, req.sources)
        edits = []
        svg, coverage, hashes = compose_with_sources(root, req.sources, options, panel_edits=edits)
        preview = hashlib.sha256(svg)
        preview.update(json.dumps(hashes, sort_keys=True).encode())
        digest = preview.hexdigest()
        if save:
            if preview_hash != digest:
                raise SourceChanged("源图已更新，请重新预览后保存")
            from agent_c.plotting.web_llm import _vision_model

            with llm_override_context(api_key=req.llm_api_key, base_url=req.llm_base_url,
                                      model=req.model or sess.get("model")):
                return save_paper_figure(root, req.sources, options, svg, coverage, hashes=hashes, panel_edits=edits,
                                         vision=LLM_Client(model=_vision_model() or req.model))
    except UnavailableImages as exc:
        raise HTTPException(409, {"message": str(exc), "unavailable": list(exc.unavailable)},
                            headers={"X-MOA-Conflict": "sources"}) from exc
    except SourceChanged as exc:
        raise HTTPException(409, str(exc), headers={"X-MOA-Conflict": "preview"}) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(svg, media_type="image/svg+xml", headers={
        "X-Preview-Hash": digest,
        "X-Panel-Edits": json.dumps(edits, separators=(",", ":")),
        "X-Panel-Text": ",".join("1" if styled else "0" for styled in coverage),
        "Cache-Control": "no-store",
    })


@app.post("/api/sessions/{session_id}/image-merge/edit")
def agent_image_merge_edit(session_id: str, req: ImageMergeEditRequest):
    """Agent 调整已拼合 figure 的标签、字号、列数等，从原图重排并覆盖 merged_figures/ 中 PNG。"""
    from web_frontend.backend.image_merge_service import ImageMergeError, agent_edit_merged_figure

    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    if not req.instruction.strip():
        raise HTTPException(status_code=400, detail="instruction is required")

    slug = resolve_storage_slug(session_id)
    from web_frontend.backend.web_llm import llm_override_context

    model = req.model or sess.get("model")
    try:
        with llm_override_context(api_key=req.llm_api_key, base_url=req.llm_base_url, model=model):
            result = agent_edit_merged_figure(
                project_root=PROJECT_ROOT,
                session_id=session_id,
                storage_slug=slug,
                message=req.instruction.strip(),
                target_rel=req.source_rel,
                model=model,
            )
    except ImageMergeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"merge edit failed: {exc}") from exc
    return result


def _metadata_write_allowed(session_id: str) -> None:
    session = db_get_session(session_id) or {}
    if has_active_job(session_id) or session.get("workflow_status") in {"PLANNING", "EXECUTING", "REPORTING", "CANCELLING"}:
        raise HTTPException(status_code=409, detail="当前任务正在运行，请等待结束或终止后再修改输入和 metadata")


def _invalidate_metadata_plan(session_id: str) -> None:
    from web_frontend.backend.plan_lock import revoke_plan_confirmation

    db_set_workflow(session_id, "WAITING_INPUT", bump_plan=True)
    revoke_plan_confirmation(session_work_dir(PROJECT_ROOT, resolve_storage_slug(session_id)))


def _offer_restored_plan(session_id: str, folder: Path) -> None:
    """Re-offer the saved plan for explicit review only after an identical re-upload."""
    from web_frontend.backend.agent_b.massomics_executor import interrupted_attempt, input_snapshot
    from web_frontend.backend.plan_lock import finish_plan_preview, validate_plan_lock
    from web_frontend.backend.metadata_editor import analysis_metadata_state

    session = db_get_session(session_id)
    output = _current_workspace(session)
    if not output:
        return
    try:
        prior = interrupted_attempt(output)
        if not prior:
            return
        plan, document = validate_plan_lock(output, require_confirmed=False)
        record = json.loads((output / "analysis_plan.json").read_text(encoding="utf-8"))
        if (str(plan) != prior["plan_path"] or prior["plan_sha256"] != record["plan_sha256"]
                or input_snapshot(folder, expected=prior["inputs"]) != prior["inputs"]):
            return
        signature = record.get("metadata_signature")
        analysis_metadata_state(PROJECT_ROOT, folder, output.name, document=document, signature=signature)
        finish_plan_preview(output, session["plan_version"], signature)
        db_set_workflow(session_id, "AWAITING_APPROVAL")
    except (OSError, KeyError, ValueError, TypeError) as exc:
        _logger.info("补传后尚未恢复原分析条件：%s", exc)


@app.get("/api/sessions/{session_id}/metadata")
@_serialize_session_inputs
def get_session_metadata(session_id: str, selection: str | None = None):
    if readonly_workspace.get():
        raise HTTPException(409, "历史分析只供查看，请从会话文件查看原分组")
    from web_frontend.backend.metadata_editor import get_metadata_editor_state
    try:
        return get_metadata_editor_state(
            project_root=PROJECT_ROOT, storage_slug=resolve_storage_slug(session_id),
            paths=_session_metadata_paths(session_id), selection=selection,
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/sessions/{session_id}/metadata/preview")
@_serialize_session_inputs
def preview_session_metadata(session_id: str, req: ImportServerPathRequest):
    from web_frontend.backend.metadata_editor import (
        MetadataEditorError, preview_metadata_csv, resolve_metadata_source,
    )
    from web_frontend.backend.session_metadata import collect_input_sample_ids
    try:
        source = resolve_metadata_source(req.path)
        folder = session_upload_dir(session_id)
        samples = collect_input_sample_ids(folder, paths=_session_metadata_paths(session_id))
        return preview_metadata_csv(source.read_bytes(), samples, source="server", source_path=str(source))
    except (MetadataEditorError, OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/sessions/{session_id}/metadata/preview-upload")
@_serialize_session_inputs
def preview_uploaded_metadata(session_id: str, file: UploadFile = File(...)):
    from web_frontend.backend.metadata_editor import MetadataEditorError, preview_metadata_csv
    from web_frontend.backend.session_metadata import collect_input_sample_ids
    if not file.filename or Path(file.filename).suffix.lower() != ".csv":
        raise HTTPException(status_code=400, detail="请选择 metadata CSV 文件")
    try:
        samples = collect_input_sample_ids(
            session_upload_dir(session_id), paths=_session_metadata_paths(session_id),
        )
        return preview_metadata_csv(file.file.read(), samples, source="upload", source_path=file.filename)
    except (MetadataEditorError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/sessions/{session_id}/metadata")
@_serialize_session_inputs
def put_session_metadata(session_id: str, req: MetadataSaveRequest):
    from web_frontend.backend.metadata_editor import save_metadata_rows
    _metadata_write_allowed(session_id)
    try:
        result = save_metadata_rows(
            project_root=PROJECT_ROOT, storage_slug=resolve_storage_slug(session_id),
            rows=req.rows, paths=_session_metadata_paths(session_id),
            source=req.source, source_path=req.source_path,
        )
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if result["changed"]:
        _invalidate_metadata_plan(session_id)
    if (db_get_session(session_id) or {}).get("workflow_status") == "WAITING_INPUT":
        _offer_restored_plan(session_id, session_upload_dir(session_id))
    result["workflow_status"] = (db_get_session(session_id) or {}).get("workflow_status")
    return result


@app.post("/api/sessions/{session_id}/metadata/infer")
@_serialize_session_inputs
def infer_session_metadata(session_id: str):
    from web_frontend.backend.metadata_editor import MetadataEditorError, infer_metadata_from_inputs
    _metadata_write_allowed(session_id)
    try:
        return infer_metadata_from_inputs(
            project_root=PROJECT_ROOT, storage_slug=resolve_storage_slug(session_id),
            paths=_session_metadata_paths(session_id), preserve_user_locked=True,
        )
    except (MetadataEditorError, ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _analysis_metadata_state(session_id: str, user_message: str | dict | None) -> dict | None:
    from web_frontend.backend.metadata_editor import analysis_metadata_state
    from web_frontend.backend.plan_lock import ReviewedPlanError, validate_plan_lock

    paths = _session_metadata_paths(session_id)
    folder = Path(paths["upload"])
    signature = None
    if isinstance(user_message, str):
        if re.search(r"仅转换|只转换|只转格式|convert(?:sion)? only", user_message, re.I):
            return None
        document = None
    else:
        output = Path(paths["outputspace"])
        try:
            _, document = validate_plan_lock(output, require_confirmed=False)
            signature = json.loads((output / "analysis_plan.json").read_text(encoding="utf-8")).get("metadata_signature")
        except (ValueError, OSError, AttributeError) as exc:
            raise ReviewedPlanError(str(exc)) from exc
    return analysis_metadata_state(PROJECT_ROOT, folder, resolve_storage_slug(session_id),
                                   document=document, signature=signature, paths=paths)


def _check_plan_metadata(session_id: str, state: dict | None) -> None:
    from web_frontend.backend.plan_lock import ReviewedPlanError, validate_plan_lock
    try:
        validate_plan_lock(_session_metadata_paths(session_id)["outputspace"], require_confirmed=False)
    except ValueError as exc:
        raise ReviewedPlanError(str(exc)) from exc
    if state is None:
        return
    path = Path(_session_metadata_paths(session_id)["outputspace"]) / "analysis_plan.json"
    try:
        plan = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        plan = {}
    from web_frontend.backend.plan_lock import session_revision
    session = db_get_session(session_id) or {}
    if (not isinstance(plan, dict) or plan.get("metadata_signature") != state["signature"]
            or session_revision(plan) != session.get("plan_version")):
        from web_frontend.backend.plan_lock import ReviewedPlanError
        raise ReviewedPlanError("分组或输入已变化，旧计划不能执行；请重新生成并确认计划")


@app.get("/api/sessions/{session_id}/files")
def get_session_files(session_id: str):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    return {"files": list_session_files(session_id)}


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    sess["read_only"] = _current_workspace(sess) is None
    if job_is_cancelling(session_id):
        sess["workflow_status"] = "CANCELLING"
    return {"session": sess}


@app.get("/api/sessions/{session_id}/activity")
async def session_activity(session_id: str):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    status = sess["workflow_status"]
    if status == "CANCELLING" and not readonly_workspace.get() and not has_active_job(session_id):
        status = _unlock_status_after_abort(session_id)
    pending = job_is_cancelling(session_id) or status == "CANCELLING"
    return JSONResponse({
        "pending": pending, "active": has_active_job(session_id),
        "has_live_stream": has_live_stream(session_id),
        "workflow_status": "CANCELLING" if pending else status,
        "storage_slug": sess["storage_slug"],
    }, headers={"Cache-Control": "no-store"})


@app.get("/api/sessions/{session_id}/live-stream")
async def session_live_stream(session_id: str, request: Request):
    """只读重连会话正在运行的实时 SSE 流；连接断开不会取消后台任务。"""
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    hub = get_live_stream(session_id)
    if hub is None:
        async def _inactive():
            yield _sse_pack({
                "done": True,
                "reattached": False,
                "finished": False,
                "workflow_status": sess.get("workflow_status"),
            })
        return StreamingResponse(_inactive(), media_type="text/event-stream", headers=headers)

    async def _replay():
        async for payload in hub.subscribe(request, keepalive_seconds=15.0):
            yield ": keepalive\n\n" if payload is None else _sse_pack(payload)

    return StreamingResponse(_replay(), media_type="text/event-stream", headers=headers)


@app.get("/api/shared/{share_id}")
def shared_conversation(share_id: str, owner: str):
    from web_frontend.backend.accounts import current_username, db_path_for

    viewer = current_username.get()
    if not viewer:
        raise HTTPException(401, "请先登录")
    try:
        path = db_path_for(owner)
    except LookupError:
        raise HTTPException(404, "分享不存在或无权查看") from None
    if not path.is_file():
        raise HTTPException(404, "分享不存在或无权查看")
    data = SessionRepository(path, PROJECT_ROOT).shared_messages(share_id, viewer)
    if data is None:
        raise HTTPException(404, "分享不存在或无权查看")
    data["owner"] = owner
    return JSONResponse(data, headers={"Cache-Control": "private, no-store"})


def _session_shares(session_id: str, req: ShareSessionRequest | None = None):
    from web_frontend.backend.accounts import current_username, user_exists

    owner = current_username.get()
    if not owner:
        raise HTTPException(401, "请先登录")
    recipient = req.recipient.strip() if req else None
    if req and (not recipient or recipient == owner or (req.shared and not user_exists(recipient))):
        raise HTTPException(400, "请填写其他已注册账号的用户名")
    try:
        shares = _session_repository().session_shares(
            session_id, recipient=recipient, expected_slug=req.storage_slug if req else None,
            shared=req.shared if req else False,
        )
    except KeyError:
        raise HTTPException(404, "session not found") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    result = {"shares": []}
    for grant in shares:
        path = "/#" + urlencode({"share": grant["share_id"], "owner": owner})
        result["shares"].append({"recipient": grant["recipient"], "share_path": path})
        if recipient == grant["recipient"]:
            result["share_path"] = path
    return JSONResponse(result, headers={"Cache-Control": "private, no-store"})


@app.get("/api/sessions/{session_id}/share")
def list_session_shares(session_id: str):
    return _session_shares(session_id)


@app.post("/api/sessions/{session_id}/share")
def share_session(session_id: str, req: ShareSessionRequest):
    return _session_shares(session_id, req)


@app.get("/api/sessions/{session_id}/messages")
def get_session_messages(session_id: str):
    sess = db_get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")
    from web_frontend.backend.plan_lock import review_for_display

    root = _current_workspace(sess)
    review = None
    review_error = None
    if root and (sess["workflow_status"] == "AWAITING_APPROVAL" or (
            sess["workflow_status"] in {"COMPLETED", "PARTIAL", "FAILED"} and sess.get("plan_locked_at"))):
        try:
            review = review_for_display(root, sess)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            _logger.warning("无法核对会话 %s 的计划预览：%s", session_id, exc)
            review_error = "无法核对当前计划，请刷新或重新生成计划"
    from web_frontend.backend.agent_b.massomics_executor import interrupted_attempt, resume_option
    return JSONResponse({
        "restoring_inputs": bool(root and sess["workflow_status"] == "WAITING_INPUT" and interrupted_attempt(root)),
        "has_live_stream": has_live_stream(session_id),
        "session": {**sess, "read_only": root is None},
        "resume_attempt": resume_option(root, review["identity"]) if review else None,
        "missing_inputs": bool(root and not session_upload_dir(session_id).is_dir()),
        "messages": db_get_messages(session_id),
        "plan_review": review, "review_error": review_error,
    }, headers={"Cache-Control": "private, no-store"})


@app.put("/api/sessions/{session_id}")
def rename_session(session_id: str, req: RenameSessionRequest):
    try:
        sess = db_get_session(session_id)
        if not sess:
            raise KeyError(session_id)
        new_title = req.title.strip()
        db_rename_session(session_id, new_title)
        new_slug = sess.get("storage_slug") or session_id
    except KeyError:
        raise HTTPException(status_code=404, detail="session not found")
    return {"ok": True, "storage_slug": new_slug}


def _clear_or_delete(session_id: str, storage_slug: str, *, delete: bool):
    try:
        pending = _session_repository().clear_or_delete(session_id, storage_slug, delete=delete)
    except KeyError:
        raise HTTPException(404, "session not found") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except OSError as exc:
        _logger.exception("会话目录处理失败")
        raise HTTPException(500, "目录处理失败，请刷新查看会话状态并核对残留文件") from exc
    return {"ok": True, "pending_cleanup": pending}


@app.delete("/api/sessions/{session_id}")
def delete_session(session_id: str, storage_slug: str):
    return _clear_or_delete(session_id, storage_slug, delete=True)


@app.post("/api/sessions/{session_id}/clear")
def clear_session(session_id: str, storage_slug: str):
    return _clear_or_delete(session_id, storage_slug, delete=False)


def _sse_pack(data: dict) -> str:
    # SSE 一条消息格式：data: xxx\n\n
    return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"


def _append_chat_images_marker(text: str, files: list[str]) -> str:
    """助手消息末尾写入隐藏标记；保留本条消息中各版本的完整路径。"""
    clean = [str(f).strip() for f in files if str(f).strip()]
    if not clean:
        return text
    ordered = distinct_chat_files(clean)
    marker = f"<!--massagent:chat_images:{json.dumps(ordered, ensure_ascii=False)}-->"
    body = (text or "").rstrip()
    if "<!--massagent:chat_images:" in body:
        body = re.sub(
            r"\n*<!--massagent:chat_images:\[.*?\]-->\s*$",
            "",
            body,
            flags=re.DOTALL,
        )
    return f"{body}\n\n{marker}"


def _chat_file_rel(item: object) -> str:
    if isinstance(item, str):
        return item.strip()
    if isinstance(item, dict):
        return str(item.get("file") or item.get("name") or "").strip()
    return ""


def _visual_chat_files(events: list) -> list[str]:
    return distinct_chat_files([rel for item in events if (rel := _chat_file_rel(item))])


@app.post("/api/chat/stream", dependencies=[Depends(_protect_chat)])
async def chat_stream(req: ChatStreamRequest, request: Request):
    sess = db_get_session(req.session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="session not found")

    if sess.get("workflow_status") == "CANCELLING" or job_is_cancelling(req.session_id):
        raise HTTPException(409, "正在停止，请等待后台清理完成")
    from web_frontend.backend.plan_lock import ReviewedPlanError, check_review

    def verify_review():
        current = db_get_session(req.session_id)
        try:
            check_review(_current_workspace(current), current, req.plan_review)
        except ReviewedPlanError as exc:
            raise HTTPException(409, str(exc), headers={"X-MOA-Review": "refresh"}) from exc

    stream_user_message = req.user_message

    if req.regenerate_assistant:
        history = db_get_messages(req.session_id)
        last_user = next((m for m in reversed(history) if m["role"] == "user"), None)
        if not last_user:
            raise HTTPException(
                status_code=400,
                detail="没有可重新生成的用户提问，请先发送一条消息",
            )
        stream_user_message = last_user["content"]
    elif req.edit_message_id is not None:
        msg = db_get_message(req.edit_message_id)
        if not msg or msg["session_id"] != req.session_id:
            raise HTTPException(status_code=404, detail="message not found")
        if msg["role"] != "user":
            raise HTTPException(status_code=400, detail="only user messages can be edited for resend")
        original = message_planning_input(msg["planning_input"], msg["content"])
        if not original or original["run"] != sess["storage_slug"]:
            raise HTTPException(409, "原消息没有可核对的分析输入，请另发新消息")
        goal = original["goal"]
        req.goal = req.user_message.strip()
        if not req.goal:
            raise HTTPException(400, "请输入分析目标")
        req.data_description = original["data_description"]
        req.references = original["references"]
        req.reference_ids = original["reference_ids"]
        req.score_style = original.get("score_style")
        stream_user_message = req.goal + msg["content"][len(goal):]

    req.user_message = stream_user_message

    headers = {
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    }

    has_figs = False
    if req.b_action or req.resume_attempt:
        from web_frontend.backend.agent_b.massomics_executor import resume_option

        if req.regenerate_assistant or req.edit_message_id is not None:
            raise HTTPException(400, "请使用当前计划的操作按钮")
        verify_review()
        if req.b_action == "confirm" and sess.get("workflow_status") != "AWAITING_APPROVAL":
            raise HTTPException(409, "计划状态已变化，请刷新当前会话")
        if req.b_action == "resume":
            option = resume_option(_current_workspace(sess), req.plan_review.model_dump())
            if not option or option != req.resume_attempt:
                raise HTTPException(409, "续跑任务已变化，请刷新当前会话", headers={"X-MOA-Review": "refresh"})
        elif req.resume_attempt:
            raise HTTPException(400, "续跑需要明确选择原任务")
        action, clarify_msg, router_meta = "execute", None, {}
    else:
        from web_frontend.backend.web_llm import llm_override_context

        try:
            from web_frontend.backend.agent_intent import looks_like_c_visual_request
            if looks_like_c_visual_request(stream_user_message):
                has_figs = await asyncio.to_thread(_session_has_result_figures, req.session_id)
            with llm_override_context(api_key=req.llm_api_key, base_url=req.llm_base_url,
                                      model=req.model or sess.get("model")):
                action, clarify_msg, router_meta = await asyncio.to_thread(
                    _resolve_session_chat_action, req.session_id, stream_user_message, sess,
                    has_figs=has_figs,
                )
        except ValueError as exc:
            raise HTTPException(400, redact_secrets(str(exc))) from None
        if action == "execute":
            if req.regenerate_assistant or req.edit_message_id is not None:
                action, clarify_msg = "clarify", "未执行分析。如需启动，请确认当前计划。"
            else:
                verify_review()
    if await request.is_disconnected():
        return Response(status_code=204)

    planning = None
    if req.goal and req.user_message.startswith(req.goal):
        planning = json.dumps(dict(goal=req.goal, data_description=req.data_description,
                                   references=req.references, reference_ids=req.reference_ids,
                                   run=sess["storage_slug"], score_style=req.score_style), ensure_ascii=False)
    if req.regenerate_assistant:
        if history and history[-1]["role"] == "assistant":
            db_truncate_messages_after(req.session_id, last_user["id"])
    elif req.edit_message_id is not None:
        if not _session_repository().replace_and_truncate(msg, req.user_message, planning):
            raise HTTPException(409, "原消息已改变，请刷新后重新编辑")
        title_preview = derive_title_from_message(stream_user_message)
        if title_preview:
            maybe_update_title_from_first_user_message(req.session_id, title_preview)
    else:
        _session_repository().db_append_message(req.session_id, "user", req.user_message, planning)
        title_preview = derive_title_from_message(req.user_message)
        if title_preview:
            maybe_update_title_from_first_user_message(req.session_id, title_preview)

    if action == "clarify" and clarify_msg:
        return StreamingResponse(
            _stream_plain_sse_async(req, clarify_msg),
            media_type="text/event-stream",
            headers=headers,
        )

    if action == "remind_confirm":
        return StreamingResponse(
            _stream_plain_sse_async(
                req,
                (
                    "分析计划已在上方生成，当前处于 **待确认** 状态，无需重复发送完整分析目标。\n\n"
                    "请直接回复 **确认计划** 启动 Agent B 执行；"
                    "若需修改方案，请说明具体修改意见（例如「第三步改用 MZmine」）。"
                ),
            ),
            media_type="text/event-stream",
            headers=headers,
        )
    if action == "remind_rerun":
        return StreamingResponse(
            _stream_plain_sse_async(
                req,
                (
                    "本会话已有确认过的分析计划与结果。\n\n"
                    "若需 **重跑 Agent B 分析**，请回复 **重新分析** 或 **确认计划**；"
                    "若需 **写报告/出图**，请说「写报告」或「按方案出图」；"
                    "若需 **修订计划**，请说明修改意见。"
                ),
            ),
            media_type="text/event-stream",
            headers=headers,
        )

    if has_active_job(req.session_id):
        return StreamingResponse(
            _stream_plain_sse_async(req, "当前任务仍在运行或退出中，请等待结束后再启动新任务。"),
            media_type="text/event-stream", headers=headers,
        )

    if action == "refuse_unconfirmed":
        return StreamingResponse(
            _stream_plain_sse_async(
                req,
                (
                    "当前计划尚未确认，**不能启动分析**。"
                    "请回复「确认计划」，或直接说明修改意见（例如改用 MZmine、不要分子网络）。"
                ),
            ),
            media_type="text/event-stream",
            headers=headers,
        )
    if action == "refuse_visual_early" or (action == "visual" and not has_figs):
        return StreamingResponse(
            _stream_plain_sse_async(
                req,
                (
                    "当前没有找到可操作的结果图。"
                    "请先确认计划并执行；若要改方案，请直接说明修改意见。"
                ),
            ),
            media_type="text/event-stream",
            headers=headers,
        )

    # 执行/报告阶段绝不交给普通 LLM 描述“进度”。普通模型看不到真实任务，
    # 只能返回基于数据库状态的固定提示，避免伪造工具结果和耗时。
    workflow_status = sess.get("workflow_status")
    if action == "chat" and workflow_status in {"PLANNING", "EXECUTING", "REPORTING"}:
        phase = {"PLANNING": "计划生成", "EXECUTING": "分析执行", "REPORTING": "出图与报告"}[workflow_status]
        return StreamingResponse(
            _stream_plain_sse_async(
                req,
                (
                    f"当前会话状态为 **{phase}中**。我不会用普通聊天模型模拟工具进度或结果。\n\n"
                    "请等待当前任务结束，或点击「终止」后选择「重置分析 / + 新分析」。"
                    "只有右侧真实生成的文件和系统任务日志可作为执行依据。"
                ),
            ),
            media_type="text/event-stream",
            headers=headers,
        )

    if action == "visual":
        from web_frontend.backend.visual_message_router import split_compound_visual_message

        actions = split_compound_visual_message(stream_user_message)
        if actions:
            return StreamingResponse(
                _stream_registered_visual(req, request, actions=actions),
                media_type="text/event-stream", headers=headers,
            )

    if action == "plan":
        return StreamingResponse(
            _stream_orchestrated_sse_async(req, request, action="plan"),
            media_type="text/event-stream",
            headers=headers,
        )
    if action == "execute":
        return StreamingResponse(
            _stream_orchestrated_sse_async(req, request, action="execute"),
            media_type="text/event-stream",
            headers=headers,
        )
    if action == "report":
        if sess.get("workflow_status") == "AWAITING_APPROVAL":
            return StreamingResponse(_stream_plain_sse_async(
                req, "当前计划仍在等待确认，未执行新分析。请先确认或修改计划，已有报告可在历史交付中查看。"),
                media_type="text/event-stream", headers=headers)
        from agent_c.delivery_history import active_results_root
        try:
            root = _current_workspace(sess)
            run = active_results_root(root) if root else None
            if not run or not all((run / name).is_file() for name in ("plan_final.json", "artifact_manifest.json")):
                raise ValueError("当前会话尚无完整的 B 执行记录和产物清单。请先完成分析，当前计划已保留。")
        except (OSError, ValueError) as exc:
            return StreamingResponse(_stream_plain_sse_async(req, str(exc)),
                                     media_type="text/event-stream", headers=headers)
        return StreamingResponse(
            _stream_orchestrated_sse_async(req, request, action="report"),
            media_type="text/event-stream",
            headers=headers,
        )

    if action != "chat":
        return StreamingResponse(
            _stream_plain_sse_async(req, "请指定需要操作的图件及修改要求。"),
            media_type="text/event-stream", headers=headers,
        )

    from web_frontend.backend.web_llm import llm_override_context
    try:
        with llm_override_context(api_key=req.llm_api_key, base_url=req.llm_base_url,
                                  model=req.model or sess.get("model")):
            client = LLM_Client(model=req.model)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=redact_secrets(str(exc))) from None
    except Exception as exc:
        raise HTTPException(status_code=502, detail=format_llm_api_error(exc)) from None

    history = db_get_messages(req.session_id)
    context = [{"role": m["role"], "content": m["content"]} for m in history]
    # 纯对话模式：禁止声称已写文件 / 已跑分析（防幻觉）
    payload = chat_guard_messages() + context

    async def gen_llm():
        assistant_text_parts: list[str] = []
        try:
            async for delta in _thread_events(client.stream_think(payload, temperature=req.temperature)):
                assistant_text_parts.append(delta)
                yield _sse_pack({"delta": delta})
            assistant_text = "".join(assistant_text_parts)
            if not assistant_text.strip():
                raise ModelRequestError("模型没有返回有效正文。")
            assistant_time = db_append_message(req.session_id, "assistant", assistant_text)
            yield _sse_pack({"done": True, "time": assistant_time, "finished": True})
        except asyncio.CancelledError:
            partial = "".join(assistant_text_parts).strip()
            if partial:
                db_append_message(
                    req.session_id,
                    "assistant",
                    partial + "\n\n[已终止]",
                )
            raise
        except Exception as exc:
            err_msg = format_llm_api_error(exc)
            db_append_message(req.session_id, "assistant", err_msg)
            yield _sse_pack({"done": True, "error": err_msg, "finished": False})

    return StreamingResponse(gen_llm(), media_type="text/event-stream", headers=headers)


@app.post("/api/sessions/{session_id}/cancel")
async def cancel_session_agent(session_id: str):
    if not db_get_session(session_id):
        raise HTTPException(status_code=404, detail="session not found")
    return {"ok": True, **await abort_session_workflow(session_id)}


def _unlock_status_after_abort(session_id: str) -> str:
    from web_frontend.backend.workflow import CANCELLING, session_has_locked_plan

    sess = db_get_session(session_id) or {}
    status = sess.get("workflow_status") or "WAITING_INPUT"
    if status in {"PLANNING", "EXECUTING", "REPORTING", CANCELLING}:
        if has_active_job(session_id):
            db_set_workflow(session_id, CANCELLING)
            return CANCELLING
        slug = sess.get("storage_slug") or session_id
        status = "AWAITING_APPROVAL" if (
            sess.get("plan_locked_at") and session_has_locked_plan(PROJECT_ROOT, slug)
        ) else "FAILED"
        db_set_workflow(session_id, status)
    return status


async def _finalize_abort_after_job(session_id: str) -> None:
    while job_is_cancelling(session_id):
        await asyncio.sleep(0.05)
    if not has_active_job(session_id) and (db_get_session(session_id) or {}).get("workflow_status") == "CANCELLING":
        _unlock_status_after_abort(session_id)


async def _finish_stream_job(session_id: str, event: asyncio.Event) -> None:
    if not is_current_job(session_id, event):
        return
    try:
        # 连接中断时可能没有收到显式的停止请求。
        if event.is_set():
            _unlock_status_after_abort(session_id)
    finally:
        await clear_job(session_id, event)
        if event.is_set():
            asyncio.create_task(_finalize_abort_after_job(session_id))


async def abort_session_workflow(session_id: str) -> dict:
    """请求取消当前任务；会话保持锁定，直到旧任务完成清理。"""
    had_job = has_active_job(session_id)
    await cancel_job(session_id)
    status = _unlock_status_after_abort(session_id)
    pending = has_active_job(session_id)
    if status == "CANCELLING" and pending:
        asyncio.create_task(_finalize_abort_after_job(session_id))
    return {
        "had_job": had_job,
        "pending": pending,
        "cancelled": True,
        "workflow_status": status,
    }


async def _thread_events(iterator, *, cancel_event=None):
    """Wake the SSE consumer on cancellation even if the current next() is blocked."""
    sentinel = object()
    stop = asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None
    worker = None
    close = getattr(iterator, "close", None)

    async def finish_next(pending):
        try:
            await pending
        except Exception:
            # There is no consumer for a result or error after cancellation.
            pass
        finally:
            if close:
                await asyncio.to_thread(close)

    try:
        while not is_cancelled(cancel_event):
            worker = asyncio.create_task(asyncio.to_thread(next, iterator, sentinel))
            await asyncio.wait(
                (worker, stop) if stop else (worker,), return_when=asyncio.FIRST_COMPLETED
            )
            if is_cancelled(cancel_event):
                return
            completed, worker = worker, None
            event = completed.result()
            if event is sentinel:
                return
            yield event
    finally:
        if stop:
            stop.cancel()
        if worker is not None:
            # close() may only run after next() has returned on the worker.
            cleanup = asyncio.create_task(finish_next(worker))
            if isinstance(cancel_event, JobEvent):
                cancel_event.hold_until_done(cleanup)
        elif close:
            await asyncio.to_thread(close)


async def _stream_registered_visual(req, request, *, actions):
    try:
        cancel_event = await register_job(req.session_id)
    except RuntimeError as exc:
        yield _sse_pack({"done": True, "finished": False, "error": str(exc)})
        return
    from web_frontend.backend.web_llm import llm_override_context
    stream = _stream_visual_sse_async(req, request, actions=actions, cancel_event=cancel_event)
    try:
        model = req.model or (db_get_session(req.session_id) or {}).get("model")
        with llm_override_context(api_key=req.llm_api_key, base_url=req.llm_base_url, model=model):
            async for pack in stream:
                yield pack
    except ValueError as exc:
        yield _sse_pack({"done": True, "finished": False, "error": str(exc)})
    except (asyncio.CancelledError, GeneratorExit):
        await cancel_job(req.session_id, cancel_event)
        raise
    finally:
        try:
            await stream.aclose()
        finally:
            await _finish_stream_job(req.session_id, cancel_event)


async def _stream_plain_sse_async(req: ChatStreamRequest, text: str):
    yield _sse_pack({"delta": text})
    time_str = db_append_message(req.session_id, "assistant", text)
    sess = db_get_session(req.session_id) or {}
    yield _sse_pack(
        {
            "done": True,
            "time": time_str,
            "finished": True,
            "workflow_status": sess.get("workflow_status"),
        }
    )


async def _never_disconnected() -> bool:
    return False


def _publish_sse_pack(hub, pack: str) -> None:
    for line in str(pack).splitlines():
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except ValueError:
            continue
        if isinstance(payload, dict):
            hub.publish(payload)


async def _stream_orchestrated_sse_async(req: ChatStreamRequest, request: Request, *, action: str):
    from web_frontend.backend.workflow import (
        EXECUTING,
        PLANNING,
        REPORTING,
    )

    try:
        cancel_event = await register_job(req.session_id)
    except RuntimeError as exc:
        yield _sse_pack({"done": True, "finished": False, "error": str(exc)})
        return

    hub = attach_stream_hub(req.session_id, cancel_event, action=action)

    async def _run_orchestrated_background() -> None:
        try:
            try:
                metadata_state = None
                # Reports consume existing results and do not restart analysis.
                if action != "report":
                    metadata_goal = None
                    if action == "plan":
                        metadata_goal = req.goal or req.user_message
                        if req.data_description:
                            metadata_goal += "\n" + req.data_description
                    cancelled, metadata_state = await run_bound_executor(
                        lambda: _analysis_metadata_state(req.session_id, metadata_goal),
                        session_id=req.session_id, cancel_event=cancel_event, should_stop=_never_disconnected,
                    )
                    if cancelled or is_cancelled(cancel_event):
                        return
                    if action == "execute":
                        _check_plan_metadata(req.session_id, metadata_state)
            except MissingInputs as exc:
                db_append_message(req.session_id, "assistant", str(exc))
                hub.publish({"delta": str(exc), "done": True, "finished": False, "input_required": "data"})
                return
            except ValueError as exc:
                from web_frontend.backend.plan_lock import ReviewedPlanError
                if is_cancelled(cancel_event):
                    return
                db_set_workflow(req.session_id, "WAITING_INPUT")
                message_time = db_append_message(req.session_id, "assistant", str(exc))
                hub.publish({"delta": str(exc)})
                hub.publish({"done": True, "finished": False, "time": message_time,
                             "input_required": "plan" if isinstance(exc, ReviewedPlanError) else "metadata",
                             "workflow_status": "WAITING_INPUT"})
                return
            if action == "plan":
                from web_frontend.backend.workflow import AWAITING_APPROVAL, is_plan_revision
                previous = db_get_session(req.session_id) or {}
                is_plan_review = previous.get("workflow_status") == AWAITING_APPROVAL or (
                    bool(previous.get("plan_locked_at")) and is_plan_revision(req.user_message)
                )
                from web_frontend.backend.plan_lock import revoke_plan_confirmation
                revoke_plan_confirmation(_session_metadata_paths(req.session_id)["outputspace"])
                db_set_workflow(req.session_id, PLANNING, bump_plan=True)
                hub.publish({"workflow_status": PLANNING})
                async for pack in _stream_agent_sse_async(
                    req, request, mode="plan", cancel_event=cancel_event,
                    input_signature=metadata_state["signature"] if metadata_state else None,
                    is_plan_review=is_plan_review,
                    detach_disconnect=True,
                ):
                    _publish_sse_pack(hub, pack)
            elif action == "execute":
                from web_frontend.backend.plan_lock import confirm_plan, validate_plan_lock
                output_root = _session_metadata_paths(req.session_id)["outputspace"]
                try:
                    confirm_plan(output_root, session=db_get_session(req.session_id) or {}, expected=req.plan_review)
                    validate_plan_lock(output_root)
                except (ValueError, OSError) as exc:
                    hub.publish({"done": True, "finished": False, "error": str(exc),
                                 "input_required": "plan"})
                    return
                db_set_workflow(req.session_id, EXECUTING, lock_plan=True)
                hub.publish({"workflow_status": EXECUTING})
                async for pack in _stream_agent_sse_async(
                    req, request, mode="execute", chain_agent_c=True, cancel_event=cancel_event,
                    input_signature=metadata_state["signature"] if metadata_state else None,
                    detach_disconnect=True,
                ):
                    _publish_sse_pack(hub, pack)
            else:
                db_set_workflow(req.session_id, REPORTING)
                hub.publish({"workflow_status": REPORTING})
                async for pack in _stream_agent_c_sse_async(req, request, intent="c_report", cancel_event=cancel_event):
                    _publish_sse_pack(hub, pack)
        except Exception as exc:
            if not is_cancelled(cancel_event):
                error = f"任务未能完成：{exc}"
                db_set_workflow(req.session_id, "FAILED")
                message_time = db_append_message(req.session_id, "assistant", error)
                hub.publish({"delta": error})
                hub.publish({"done": True, "finished": False, "error": error,
                             "time": message_time, "workflow_status": "FAILED"})
        except asyncio.CancelledError:
            await cancel_job(req.session_id, cancel_event)
            raise
        finally:
            hub.finish()
            detach_stream_hub(req.session_id, hub)
            await _finish_stream_job(req.session_id, cancel_event)

    hub.task = asyncio.create_task(_run_orchestrated_background())
    # Disconnect only detaches this viewer; explicit POST /cancel terminates the job.
    async for payload in hub.subscribe(request, keepalive_seconds=15.0):
        yield ": keepalive\n\n" if payload is None else _sse_pack(payload)


def _report_outcome(report, error, *, partial=False):
    from web_frontend.backend.workflow import COMPLETED, PARTIAL, FAILED, report_status

    status = report_status(report)
    if error or status == FAILED or not report.get("report_rel"):
        return FAILED, error or "本次未生成有效报告，请核对当前会话的分析结果，上一版交付已保留。"
    return (PARTIAL if partial and status == COMPLETED else status), None


async def _stream_agent_c_sse_async(req: ChatStreamRequest, request: Request, *, intent: str, cancel_event):
    """前端 Agent C：出图/报告，或把分析计算交接给 B。不启动 MCP。"""
    from web_frontend.backend.agent_c.session_chat import stream_session_agent_c
    from web_frontend.backend.web_llm import reset_llm_override

    parts: list[str] = []
    final_error = None
    visual_results: list = []
    chat_images: list = []
    agent_c_report: dict | None = None
    llm_token = _apply_request_llm_override(req)

    try:
        storage_slug = resolve_storage_slug(req.session_id)
        parts.append("正在根据已有结果整理图表和报告…\n\n")
        yield _sse_pack({"delta": parts[-1]})
        async for event in _thread_events(
            stream_session_agent_c(
                project_root=PROJECT_ROOT,
                session_id=req.session_id,
                storage_slug=storage_slug,
                user_message=req.user_message,
                intent=intent,
                goal_text=req.user_message,
                cancelled=cancel_event.is_set,
            ),
            cancel_event=cancel_event,
        ):
            if is_cancelled(cancel_event):
                yield _sse_pack({"delta": "\n\n⚠️ **已终止**\n"})
                break
            if "delta" in event:
                parts.append(event["delta"])
                yield _sse_pack({"delta": event["delta"]})
            elif "error" in event:
                final_error = event["error"]
                parts.append(f"\n❌ {final_error}\n")
                yield _sse_pack({"delta": f"\n❌ {final_error}\n"})
            if event.get("chat_image"):
                img = event["chat_image"]
                chat_images.append(img)
                yield _sse_pack({"chat_image": img})
            if event.get("visual_results"):
                visual_results = event["visual_results"]
            if event.get("agent_c_report"):
                agent_c_report = event["agent_c_report"]

        if is_cancelled(cancel_event):
            parts.append("\n\n[已终止]")
        if not is_cancelled(cancel_event):
            status, error = _report_outcome(agent_c_report, final_error)
            db_set_workflow(req.session_id, status)
            if error and not final_error:
                parts.append(f"\n❌ {error}\n")
                yield _sse_pack({"delta": parts[-1]})
            final_error = error
        text = "".join(parts) or (final_error or "Agent C 未产生输出")
        chat_files = [
            str(item.get("file") or "").strip()
            for item in chat_images
            if isinstance(item, dict) and item.get("file")
        ]
        vr_files = [
            str(item.get("file") or "").strip()
            for item in visual_results
            if isinstance(item, dict) and str(item.get("file") or "").strip()
        ]
        chat_files = distinct_chat_files([*chat_files, *vr_files])
        text = _append_chat_images_marker(text, chat_files)
        time_str = db_append_message(req.session_id, "assistant", text)
        done_payload = {
            "done": True,
            "time": time_str,
            "error": final_error,
            "finished": not bool(final_error) and not is_cancelled(cancel_event),
            "cancelled": is_cancelled(cancel_event),
            "agent_role": "C",
        }
        if visual_results:
            done_payload["visual_results"] = visual_results
        if chat_files:
            done_payload["chat_images"] = chat_files
        if agent_c_report:
            done_payload["agent_c_report"] = agent_c_report
        sess_now = db_get_session(req.session_id) or {}
        done_payload["workflow_status"] = sess_now.get("workflow_status")
        yield _sse_pack(done_payload)
    except Exception as exc:
        if is_cancelled(cancel_event):
            return
        err_msg = f"Agent C 失败: {exc}"
        db_set_workflow(req.session_id, "FAILED")
        parts.append(f"\n❌ {err_msg}\n")
        yield _sse_pack({"delta": f"\n❌ {err_msg}\n"})
        if parts:
            db_append_message(req.session_id, "assistant", "".join(parts))
        yield _sse_pack({"done": True, "error": err_msg, "finished": False,
                         "workflow_status": "FAILED", "agent_role": "C"})
    finally:
        reset_llm_override(llm_token)


async def _stream_agent_sse_async(
    req: ChatStreamRequest,
    request: Request,
    *,
    mode: str = "full",
    chain_agent_c: bool = False,
    cancel_event,
    input_signature: str | None = None,
    is_plan_review: bool = False,
    detach_disconnect: bool = False,
):
    """Agent A 规划或 Agent B 执行。chain_agent_c 时 B 成功后自动调用独立的 Agent C。"""
    from web_frontend.backend.agent_c.session_chat import stream_session_agent_c
    from web_frontend.backend.agent_runner import stream_agent_pipeline
    from web_frontend.backend.web_llm import reset_llm_override
    from web_frontend.backend.workflow import AWAITING_APPROVAL, COMPLETED, FAILED, PARTIAL, REPORTING

    parts: list[str] = []
    final_error = None
    was_cancelled = False
    visual_results: list = []
    chat_images: list = []
    agent_c_report: dict | None = None
    storage_slug = resolve_storage_slug(req.session_id)
    llm_token = _apply_request_llm_override(req)

    async def _client_gone() -> bool:
        if detach_disconnect:
            return False
        try:
            return await request.is_disconnected()
        except Exception:
            return False

    try:
        yield _sse_pack({"delta": ""})
        async for event in stream_agent_pipeline(
            user_message=req.user_message, goal=req.goal, data_description=req.data_description,
            references=req.references, reference_ids=req.reference_ids,
            session_id=req.session_id,
            storage_slug=storage_slug,
            project_root=PROJECT_ROOT,
            model=req.model,
            temperature=req.temperature,
            llm_api_key=req.llm_api_key,
            llm_base_url=req.llm_base_url,
            cancel_event=cancel_event,
            is_disconnected=_client_gone,
            mode=mode,
            resume_attempt=req.resume_attempt,
            is_plan_review=is_plan_review,
        ):
            if is_cancelled(cancel_event):
                was_cancelled = True
                break
            if "delta" in event:
                parts.append(event["delta"])
                yield _sse_pack({"delta": event["delta"]})
            elif "error" in event:
                final_error = event["error"]
                parts.append(f"\n❌ {final_error}\n")
                yield _sse_pack({"delta": f"\n❌ {final_error}\n"})
            elif event.get("cancelled"):
                was_cancelled = True
            if event.get("chat_image"):
                img = event["chat_image"]
                chat_images.append(img)
                yield _sse_pack({"chat_image": img})
            if event.get("visual_results"):
                visual_results = event["visual_results"]
            if is_cancelled(cancel_event):
                was_cancelled = True
                break
            if event.get("plan_ready"):
                from web_frontend.backend.plan_lock import finish_plan_preview, validate_plan_lock
                validate_plan_lock(_session_metadata_paths(req.session_id)["outputspace"], require_confirmed=False)
                finish_plan_preview(
                    _session_metadata_paths(req.session_id)["outputspace"],
                    db_get_session(req.session_id)["plan_version"], input_signature,
                )
                db_set_workflow(req.session_id, AWAITING_APPROVAL)
                yield _sse_pack({"workflow_status": AWAITING_APPROVAL})
            if event.get("execute_done") and not is_cancelled(cancel_event):
                partial = event.get("agent_b_status") == "partial"
                if event.get("had_tool_failure") and not partial:
                    final_error = "Agent B 执行失败"
                    db_set_workflow(req.session_id, FAILED)
                elif chain_agent_c and not was_cancelled and not final_error:
                    db_set_workflow(req.session_id, REPORTING)
                    yield _sse_pack({"workflow_status": REPORTING})
                    yield _sse_pack({"delta": "\n\n---\n🎨 **Agent C**：按方案与结果出图并写报告…\n\n"})
                    parts.append("\n\n---\n🎨 **Agent C**：按方案与结果出图并写报告…\n\n")
                    async for cev in _thread_events(
                        stream_session_agent_c(
                            project_root=PROJECT_ROOT,
                            session_id=req.session_id,
                            storage_slug=storage_slug,
                            user_message="",
                            intent="c_report",
                            allow_report_reuse=False,
                            cancelled=cancel_event.is_set,
                            execution_run=event.get("run_dir"),
                        ),
                        cancel_event=cancel_event,
                    ):
                        if is_cancelled(cancel_event):
                            was_cancelled = True
                            break
                        if "delta" in cev:
                            parts.append(cev["delta"])
                            yield _sse_pack({"delta": cev["delta"]})
                        elif "error" in cev:
                            final_error = cev["error"]
                            parts.append(f"\n❌ {final_error}\n")
                            yield _sse_pack({"delta": f"\n❌ {final_error}\n"})
                        if cev.get("chat_image"):
                            img = cev["chat_image"]
                            chat_images.append(img)
                            yield _sse_pack({"chat_image": img})
                        if cev.get("visual_results"):
                            visual_results = cev["visual_results"]
                        if cev.get("agent_c_report"):
                            agent_c_report = cev["agent_c_report"]
                    if not was_cancelled and not is_cancelled(cancel_event):
                        status, error = _report_outcome(agent_c_report, final_error, partial=partial)
                        db_set_workflow(req.session_id, status)
                        if error and not final_error:
                            parts.append(f"\n❌ {error}\n")
                            yield _sse_pack({"delta": parts[-1]})
                        final_error = error
                elif not was_cancelled and not final_error:
                    db_set_workflow(req.session_id, PARTIAL if partial else COMPLETED)

        if is_cancelled(cancel_event) or was_cancelled:
            if not any("已终止" in p or "已执行完毕" in p for p in parts[-3:]):
                parts.append("\n\n⚠️ **已终止**\n")
                yield _sse_pack({"delta": "\n\n⚠️ **已终止**\n"})

        if is_cancelled(cancel_event) or was_cancelled:
            db_set_workflow(req.session_id, "CANCELLING")
        elif final_error:
            cur = (db_get_session(req.session_id) or {}).get("workflow_status")
            if cur in {"PLANNING", "EXECUTING", "REPORTING"}:
                db_set_workflow(req.session_id, FAILED)

        text = "".join(parts) or (final_error or "Agent 未产生输出")
        chat_files = [
            str(item.get("file") or "").strip()
            for item in chat_images
            if isinstance(item, dict) and item.get("file")
        ]
        # 任意分析产物：合并 visual_results → 聊天预览（仅合并相同路径）
        vr_files = [
            str(item.get("file") or "").strip()
            for item in visual_results
            if isinstance(item, dict) and str(item.get("file") or "").strip()
        ]
        chat_files = distinct_chat_files([*chat_files, *vr_files])
        text = _append_chat_images_marker(text, chat_files)
        time_str = db_append_message(req.session_id, "assistant", text)
        done_payload = {
            "done": True,
            "time": time_str,
            "error": final_error,
            "finished": not bool(final_error) and not was_cancelled and not is_cancelled(cancel_event),
            "cancelled": was_cancelled or is_cancelled(cancel_event),
            "operation": mode,
        }
        if visual_results:
            done_payload["visual_results"] = visual_results
        if chat_files:
            done_payload["chat_images"] = chat_files
        if agent_c_report:
            done_payload["agent_c_report"] = agent_c_report
        sess_now = db_get_session(req.session_id) or {}
        done_payload["workflow_status"] = sess_now.get("workflow_status")
        yield _sse_pack(done_payload)
    except asyncio.CancelledError:
        partial = "".join(parts).strip()
        if partial:
            db_append_message(req.session_id, "assistant", partial + "\n\n[已终止]")
        raise
    except Exception as exc:
        _logger.exception("Agent pipeline failed for session %s", req.session_id)
        err_msg = f"Agent 执行失败: {exc}"
        parts.append(f"\n❌ {err_msg}\n")
        yield _sse_pack({"delta": f"\n❌ {err_msg}\n"})
        if parts:
            db_append_message(req.session_id, "assistant", "".join(parts))
        if not is_cancelled(cancel_event):
            db_set_workflow(req.session_id, FAILED)
        yield _sse_pack({"done": True, "error": err_msg, "finished": False,
                         "workflow_status": (db_get_session(req.session_id) or {}).get("workflow_status")})
    finally:
        reset_llm_override(llm_token)


async def _stream_visual_sse_async(req, request, *, actions, cancel_event):
    """一个会话内依次处理改图、拼图，统一记录图件和结束状态。"""
    from web_frontend.backend.image_merge_chat import stream_chat_image_merge_deltas
    from web_frontend.backend.plot_edit_chat import stream_chat_plot_edit_deltas

    parts, images, flags = [], [], {}
    revisions, failures, drafts, errors = {}, set(), [], []
    last_grid = None
    grid_pending = False
    try:
        session = db_get_session(req.session_id) or {}
        options = dict(project_root=PROJECT_ROOT, session_id=req.session_id,
                       storage_slug=resolve_storage_slug(req.session_id), model=req.model or session.get("model"))
        yield _sse_pack({"delta": ""})
        for index, (kind, message) in enumerate(actions, 1):
            if is_cancelled(cancel_event):
                break
            if len(actions) > 1:
                operation = {"plot_edit": "改图", "image_merge": "拼图", "clarify": "待确认"}[kind]
                parts.append(f"\n第 {index} 项　{operation}\n")
                yield _sse_pack({"delta": parts[-1]})
            if kind == "clarify":
                warning = f"请说明「{message}」对应哪一项图件操作。"
                errors.append(warning)
                parts.append(warning)
                yield _sse_pack({"delta": warning})
                continue
            flags[kind] = True
            if kind == "plot_edit":
                events = stream_chat_plot_edit_deltas(**options, message=message, score_style=req.score_style)
            else:
                events = stream_chat_image_merge_deltas(
                    **options, message=message, revisions=revisions, failures=failures,
                    last_grid=last_grid, grid_pending=grid_pending,
                )
            completed = False
            failure = None
            try:
                async for event in _thread_events(events, cancel_event=cancel_event):
                    if is_cancelled(cancel_event):
                        break
                    if event.get("delta"):
                        parts.append(event["delta"])
                        yield _sse_pack({"delta": parts[-1]})
                    if event.get("chat_image"):
                        images.append(event["chat_image"])
                        yield _sse_pack({"chat_image": images[-1]})
                    if event.get("merge_draft"):
                        drafts.append(event["merge_draft"])
                        grid_pending = True
                        completed = True
                    if event.get("plot_edit_done"):
                        saved = event.get("revisions", {})
                        revisions.update(saved)
                        failures.difference_update(saved)
                        failures.update(event.get("failed_images") or [])
                    if event.get("image_merge_done") and event.get("result"):
                        last_grid = event["result"]["file"]["name"]
                        grid_pending = False
                    completed |= bool(event.get(kind + "_done"))
                    failure = event.get("error") or failure
            except Exception as exc:
                failure = f"图件处理失败：{exc}"
            if not completed and not is_cancelled(cancel_event):
                failure = failure or "未收到图件处理完成记录，请核对目标图片及本次要求。"
            if failure:
                if kind == "image_merge":
                    grid_pending = True
                elif not completed:
                    failures.add(message)
                errors.append(failure)
                parts.append(f"\n第 {index} 项未完成，{failure}\n")
                yield _sse_pack({"delta": parts[-1]})
    except Exception as exc:
        errors.append(f"图件处理失败：{exc}")
        parts.append(errors[-1])
        yield _sse_pack({"delta": parts[-1]})
    if drafts:
        flags["merge_draft"] = "\n".join(drafts)
    cancelled = is_cancelled(cancel_event)
    error = "；".join(errors) or None
    if cancelled:
        parts.append("\n\n[已终止]")
    files = _visual_chat_files(images)
    text = _append_chat_images_marker("".join(parts) or "图件处理已结束", files)
    time_str = db_append_message(req.session_id, "assistant", text)
    yield _sse_pack({"done": True, "time": time_str, "error": error, "finished": not error and not cancelled and not flags.get("merge_draft"),
                     "cancelled": cancelled, "chat_images": files, **flags})
