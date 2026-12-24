"""会话级目录：项目根下 inputspace / outputspace，按 storage_slug 分子目录。"""
from __future__ import annotations

import errno
import os
import re
import shutil
import tempfile
import threading
import time
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from src.runtime_paths import resolve_runtime_paths
from src.run_directories import create_run_directory, existing_run_directory

readonly_workspace = ContextVar("readonly_workspace", default=False)

IMPORTABLE_SUFFIXES = {
    ".raw",
    ".mzml",
    ".mzxml",
    ".mgf",
    ".csv",
    ".tsv",
    ".txt",
    ".xlsx",
    ".xls",
    ".pdf",
}
MAX_IMPORT_FILES = 500
MAX_IMPORT_DEPTH = 5

INPUTSPACE_ROOT_NAME = "inputspace"
OUTPUTSPACE_ROOT_NAME = "outputspace"
# workspace 内旧版目录名
LEGACY_UPLOADS_ROOT_NAME = "uploads"
LEGACY_SESSIONS_ROOT_NAME = "sessions"


def default_session_title() -> str:
    now = datetime.now()
    return f"对话 {now.strftime('%m-%d %H:%M')}"


_PLACEHOLDER_TITLE_MARKERS = (
    "请根据已上传",
    "请根据文件类型",
    "选择合适的工具",
)


def is_placeholder_session_title(title: str) -> bool:
    t = (title or "").strip()
    if not t or t in {"新会话", "默认会话"}:
        return True
    if t.startswith("对话 "):
        return True
    return any(m in t for m in _PLACEHOLDER_TITLE_MARKERS)


def derive_title_from_upload(filename: str, max_len: int = 24) -> str:
    stem = Path(filename).stem if filename else ""
    if not stem:
        return ""
    title = f"{stem} 质谱分析"
    if len(title) > max_len:
        return title[:max_len].rstrip() + "…"
    return title


def derive_title_from_message(text: str, max_len: int = 24) -> str:
    raw = (text or "").strip()
    for marker in ("[已上传附件]", "[Attachments uploaded]"):
        if marker in raw:
            raw = raw.split(marker)[0].strip()
    line = raw.split("\n")[0].strip()
    line = re.sub(r"\s+", " ", line)
    if not line:
        return ""
    if any(line.startswith(m) or m in line for m in _PLACEHOLDER_TITLE_MARKERS):
        return ""
    if len(line) > max_len:
        return line[:max_len].rstrip() + "…"
    return line


def inputspace_root(project_root: Path) -> Path:
    return resolve_runtime_paths(project_root).inputspace


def outputspace_root(project_root: Path) -> Path:
    return resolve_runtime_paths(project_root).outputspace


def existing_storage_slug(project_root: Path, session_id: str, storage_slug: str) -> str:
    paths = resolve_runtime_paths(project_root)
    roots = [paths.inputspace, paths.outputspace] + [
        paths.workspace / name for name in (
            INPUTSPACE_ROOT_NAME, OUTPUTSPACE_ROOT_NAME, LEGACY_UPLOADS_ROOT_NAME, LEGACY_SESSIONS_ROOT_NAME,
        )
    ]
    for name in (storage_slug, session_id):
        if not name or name in {".", ".."} or "/" in name or "\\" in name:
            continue
        if any((root / name).is_dir() and (root / name).resolve().is_relative_to(root.resolve()) for root in roots):
            return name
    return storage_slug or session_id


def _release_empty(path: Path, identity: os.stat_result) -> None:
    try:
        if os.path.samestat(identity, path.lstat()):
            path.rmdir()
    except FileNotFoundError:
        return
    except OSError as exc:
        import logging
        logging.getLogger(__name__).warning("无法撤回新建空目录 %s，已保留现场：%s", path, exc)


@contextmanager
def reserve_workspace(project_root: Path):
    """Only retain the new pair once the enclosing database transaction succeeds."""
    paths = resolve_runtime_paths(project_root)
    for _ in range(3):
        output = create_run_directory(paths.outputspace)
        output_id = output.lstat()
        inputs = paths.inputspace / output.name
        committed = False
        try:
            for retry in range(3):
                try:
                    inputs.mkdir(parents=True)
                except FileExistsError:
                    break
                except OSError:
                    if retry == 2:
                        raise
                    time.sleep(0.1)
                else:
                    input_id = inputs.lstat()
                    try:
                        yield output.name
                        committed = True
                        return
                    finally:
                        if not committed:
                            _release_empty(inputs, input_id)
        finally:
            if not committed:
                _release_empty(output, output_id)
    raise FileExistsError("无法分配独立的会话目录，请重试")


# Bind the two configured paths for this request, including worker threads.
_bound_workspace = ContextVar("bound_workspace", default=None)


@contextmanager
def bind_workspace(output: Path):
    pair = current_workspace_dirs(Path(__file__).resolve().parents[2], output.name)
    if pair[1] != output:
        raise ValueError("会话目录已变化")
    token = _bound_workspace.set(pair)
    try:
        yield
    finally:
        _bound_workspace.reset(token)


def analysis_workspace(project_root: Path, slug: str) -> tuple[Path, Path]:
    pair = _bound_workspace.get()
    if pair is None:
        pair = current_workspace_dirs(project_root, slug)
    inputs, output = pair
    if output.name != slug or output.is_symlink() or not output.is_dir():
        raise ValueError("会话目录已变化，请刷新当前会话")
    for retry in range(3):
        if inputs.is_dir() and not inputs.is_symlink():
            return pair
        if retry < 2:
            time.sleep(0.1)
    raise MissingInputs("当前会话的输入目录暂不可用，分析进度已保留。请恢复目录或在本会话补传原始数据。")


class MissingInputs(ValueError):
    pass


def _session_directory(project_root: Path, storage_slug: str, *, upload: bool) -> Path:
    if not storage_slug or storage_slug in {".", ".."} or any(char in storage_slug for char in ("/", "\\", "\x00")):
        raise ValueError("storage_slug must be a single directory name")
    pair = _bound_workspace.get()
    if pair and pair[1].name == storage_slug:
        path = pair[0 if upload else 1]
        if path.is_symlink():
            raise ValueError("会话目录指向其他位置")
        return path
    paths = resolve_runtime_paths(project_root)
    root = paths.inputspace if upload else paths.outputspace
    path = root / storage_slug
    if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("session directory escapes configured runtime root")
    if not path.exists():
        names = (INPUTSPACE_ROOT_NAME, LEGACY_UPLOADS_ROOT_NAME) if upload else (OUTPUTSPACE_ROOT_NAME, LEGACY_SESSIONS_ROOT_NAME)
        for name in names:
            legacy_root = paths.workspace / name
            legacy = legacy_root / storage_slug
            if not legacy.is_symlink() and legacy.is_dir() and legacy.resolve().is_relative_to(legacy_root.resolve()):
                return legacy
    return path


def session_upload_dir(project_root: Path, storage_slug: str) -> Path:
    return _session_directory(project_root, storage_slug, upload=True)


class ImportConflictError(ValueError):
    def __init__(self, names: list[str]):
        self.names = names
        super().__init__('同名文件冲突（未导入任何文件）：' + ', '.join(names))


REQUESTED_PLOT_LOCK = ".requested_plot.lock"
_PLOT_GUARD = threading.Lock()
_RUNNING_PLOTS: set[Path] = set()


class RequestedPlotBusy(Exception):
    """同一会话已有按需作图任务。"""


class RequestedPlotLockError(Exception):
    """不能可靠确认作图锁状态。"""


def _try_plot_lock(handle, *, probe: bool) -> bool:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                return False
            raise
    else:
        import fcntl

        # 多个状态查询可同时读锁，只有实际作图需要排他。
        mode = fcntl.LOCK_SH if probe else fcntl.LOCK_EX
        try:
            fcntl.flock(handle.fileno(), mode | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


def _open_plot_lock(path, flags):
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0), 0o600)


@contextmanager
def _plot_file_lock(root: Path, *, probe: bool):
    # 文件常驻，关闭句柄即释放。查询不得在历史目录创建文件。
    path = root / REQUESTED_PLOT_LOCK
    with ExitStack() as resources:
        try:
            if path.is_symlink():
                raise RequestedPlotLockError("作图锁路径异常")
            try:
                handle = resources.enter_context(open(path, "rb" if probe else "a+b", opener=_open_plot_lock))
            except FileNotFoundError:
                if not probe:
                    raise
                handle = None
            acquired = handle is None or _try_plot_lock(handle, probe=probe)
            if not probe and not acquired:
                # 另一进程可能正在短暂探锁，给它一次释放机会。
                time.sleep(0.015)
                acquired = _try_plot_lock(handle, probe=False)
            if acquired and not probe and os.name == "nt" and not os.fstat(handle.fileno()).st_size:
                handle.write(b"0")
                handle.flush()
        except OSError as exc:
            raise RequestedPlotLockError("无法访问按需作图锁") from exc
        yield acquired


def requested_plot_running(output: Path) -> bool:
    root = output.resolve()
    with _PLOT_GUARD:
        if root in _RUNNING_PLOTS:
            return True
    with _plot_file_lock(root, probe=True) as available:
        return not available


@contextmanager
def requested_plot_lock(output: Path):
    root = output.resolve()
    with _PLOT_GUARD:
        if root in _RUNNING_PLOTS:
            raise RequestedPlotBusy
        _RUNNING_PLOTS.add(root)
    try:
        with _plot_file_lock(root, probe=False) as acquired:
            if not acquired:
                raise RequestedPlotBusy
            yield
    finally:
        with _PLOT_GUARD:
            _RUNNING_PLOTS.discard(root)


_INPUT_LOCKS: dict[str, threading.RLock] = {}
_INPUT_LOCKS_GUARD = threading.Lock()
_INPUT_LOCK_STATE = threading.local()


@contextmanager
def session_input_lock(upload_root: Path):
    """Serialize input/metadata writes across threads and Web worker processes."""
    root = upload_root.resolve()
    key = str(root)
    with _INPUT_LOCKS_GUARD:
        lock = _INPUT_LOCKS.setdefault(key, threading.RLock())
    with lock:
        held = getattr(_INPUT_LOCK_STATE, 'held', set())
        if key in held:
            yield
            return
        if not root.is_dir() and _bound_workspace.get() is not None:
            raise MissingInputs("输入目录暂不可用，请在本会话补传原始数据")
        root.mkdir(parents=True, exist_ok=True)
        with (root / '.inputs.lock').open('a+b') as handle:
            if os.name == 'nt':
                import msvcrt
                handle.seek(0, os.SEEK_END)
                if handle.tell() == 0:
                    handle.write(b'0')
                    handle.flush()
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            _INPUT_LOCK_STATE.held = held | {key}
            try:
                yield
            finally:
                _INPUT_LOCK_STATE.held = held
                if os.name == 'nt':
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def collect_importable_files(source: Path) -> list[Path]:
    """Keep selected names; reject unreadable/broken inputs instead of skipping them."""
    source = source.expanduser().absolute()
    source.resolve(strict=True)
    if source.is_file():
        if source.suffix.lower() not in IMPORTABLE_SUFFIXES:
            raise ValueError(f'不支持的文件类型：{source.suffix or source.name}')
        return [source]
    if not source.is_dir():
        raise ValueError('路径必须是文件或目录')
    files: list[Path] = []

    def walk(directory: Path, depth: int) -> None:
        for item in sorted(directory.iterdir(), key=lambda p: p.name.lower()):
            if item.name.startswith('.'):
                continue
            if item.is_symlink():
                try:
                    item.resolve(strict=True)
                except OSError as exc:
                    raise OSError(f'无法解析导入文件 {item}: {exc}') from exc
            if item.is_dir() and not item.is_symlink():
                if depth >= MAX_IMPORT_DEPTH:
                    raise ValueError(f'导入目录层级超过 {MAX_IMPORT_DEPTH}：{item}')
                walk(item, depth + 1)
            elif item.is_file() and item.suffix.lower() in IMPORTABLE_SUFFIXES:
                files.append(item)
                if len(files) > MAX_IMPORT_FILES:
                    raise ValueError(f'一次最多导入 {MAX_IMPORT_FILES} 个文件')

    walk(source, 0)
    if not files:
        raise FileNotFoundError('该路径下没有可导入的数据文件（raw / mzML / csv 等）')
    return files


def _same_contents(left: Path, right: Path) -> bool:
    if left.samefile(right):
        return True
    if left.stat().st_size != right.stat().st_size:
        return False
    with left.open('rb') as a, right.open('rb') as b:
        while True:
            chunk = a.read(1024 * 1024)
            if chunk != b.read(1024 * 1024):
                return False
            if not chunk:
                return True


def _copy_input(src: Path, dest: Path) -> None:
    """Create an independent file even on systems without copy-on-write support."""
    import sys

    with src.open("rb") as source, dest.open("xb") as target:
        if sys.platform.startswith("linux"):
            import fcntl
            try:
                # Linux FICLONE copies the contents into a separate inode.
                fcntl.ioctl(target.fileno(), getattr(fcntl, "FICLONE", 0x40049409), source.fileno())
                return
            except OSError as exc:
                if exc.errno not in {errno.EXDEV, errno.EINVAL, errno.ENOTTY, errno.ENOSYS,
                                     errno.EPERM, errno.EACCES, errno.ENOTSUP}:
                    raise
        shutil.copyfileobj(source, target, length=1024 * 1024)


def import_files_into_upload_dir(
    upload_root: Path, source: Path, *, files: list[Path] | None = None,
) -> list[dict]:
    """Preflight the whole batch, stage completely, then publish without overwrites."""
    upload_root = upload_root.resolve()
    with session_input_lock(upload_root):
        planned: dict[Path, Path] = {}
        conflicts: list[str] = []
        saved: list[dict] = []
        for selected in (collect_importable_files(source) if files is None else files):
            filename = selected.name.replace('/', '_').replace('\\', '_')
            src = selected.resolve(strict=True)
            # Check readability before publishing any member of the batch.
            with src.open('rb') as handle:
                handle.read(1)
            dest_dir = upload_root / 'raw' if Path(filename).suffix.lower() == '.raw' else upload_root
            if dest_dir.is_symlink() or not dest_dir.resolve().is_relative_to(upload_root):
                raise ValueError(f'会话输入目录不是安全的独立目录：{dest_dir}')
            dest = dest_dir / filename
            previous = planned.get(dest)
            if previous is not None:
                if not _same_contents(previous, src):
                    conflicts.append(filename)
                continue
            planned[dest] = src
            exists = dest.exists() or dest.is_symlink()
            if exists and (dest.is_symlink() or not dest.is_file() or not _same_contents(dest, src)):
                conflicts.append(filename)
            saved.append({'name': filename, 'path': str(dest), 'size': src.stat().st_size,
                          'status': 'existing' if exists else 'added'})
        if conflicts:
            raise ImportConflictError(sorted(set(conflicts)))

        # All copying happens out of view. A failed copy leaves no published RAW.
        with tempfile.TemporaryDirectory(prefix='.import-', dir=upload_root) as temp:
            staged: list[tuple[Path, Path]] = []
            for entry in saved:
                if entry['status'] == 'existing':
                    continue
                dest = Path(entry['path'])
                src = planned[dest]
                before = src.stat()
                stage = Path(temp) / str(len(staged))
                _copy_input(src, stage)
                after = src.stat()
                if (not os.path.samestat(before, after) or stage.stat().st_size != before.st_size
                        or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
                    raise OSError(f'导入时源文件发生变化，请完成写入后重试：{src}')
                staged.append((stage, dest))
            published: list[tuple[Path, tuple[int, int]]] = []
            try:
                for stage, dest in staged:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    # Same filesystem; atomic publication without overwriting.
                    try:
                        os.link(stage, dest)
                    except OSError as exc:
                        if exc.errno not in {errno.EXDEV, errno.EPERM, errno.EACCES, errno.ENOTSUP}:
                            raise
                        # Filesystems without hard links still support atomic
                        # rename; the session lock excludes cooperating writers.
                        if dest.exists() or dest.is_symlink():
                            raise FileExistsError(str(dest)) from exc
                        os.rename(stage, dest)
                    stat = dest.stat()
                    published.append((dest, (stat.st_dev, stat.st_ino)))
            except OSError:
                # Roll back only files created by this request, never old inputs.
                for dest, identity in reversed(published):
                    if dest.is_file():
                        stat = dest.stat()
                        if (stat.st_dev, stat.st_ino) == identity:
                            dest.unlink()
                raise
        return saved


def session_work_dir(project_root: Path, storage_slug: str) -> Path:
    return _session_directory(project_root, storage_slug, upload=False)


EDITED_PLOTS_SUBDIR = "edited_plots"
MERGED_FIGURES_SUBDIR = "merged_figures"


def edited_plots_dir(session_output_root: Path) -> Path:
    """会话内 Agent / 手动改图输出目录，与原始分析产物区分。"""
    path = session_output_root / EDITED_PLOTS_SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def merged_figures_dir(session_output_root: Path) -> Path:
    """会话内 Agent / 手动拼图输出目录。"""
    path = session_output_root / MERGED_FIGURES_SUBDIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def current_workspace_dirs(project_root: Path, storage_slug: str) -> tuple[Path, Path]:
    """只允许当前运行的两个直接子目录，禁止回查或删除历史目录。"""
    paths = resolve_runtime_paths(project_root)
    output = existing_run_directory(paths.outputspace, paths.outputspace / storage_slug)
    inputs = paths.inputspace / storage_slug
    if (storage_slug != output.name or inputs.is_symlink()
            or (inputs.exists() and not inputs.is_dir())):
        raise ValueError("invalid session workspace")
    return inputs, output
