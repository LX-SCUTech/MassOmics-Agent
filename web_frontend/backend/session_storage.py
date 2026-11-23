"""会话级目录：项目根下 inputspace / outputspace，按 storage_slug 分子目录。"""
from __future__ import annotations

import errno
import os
import re
import shutil
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.runtime_paths import resolve_runtime_paths
from src.run_directories import BEIJING, TIMESTAMP_FORMAT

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
LEGACY_WORKSPACE_DIR_NAME = "workspace"
LEGACY_UPLOADS_ROOT_NAME = "uploads"
LEGACY_SESSIONS_ROOT_NAME = "sessions"

_INVALID_SLUG_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_MULTI_DASH = re.compile(r"-+")


def default_session_title() -> str:
    now = datetime.now()
    return f"对话 {now.strftime('%m-%d %H:%M')}"


def slugify_title(title: str, max_len: int = 32) -> str:
    text = (title or "").strip()
    if not text:
        text = "session"
    text = _INVALID_SLUG_CHARS.sub("", text)
    text = text.replace(" ", "-").replace(".", "-")
    text = _MULTI_DASH.sub("-", text).strip("-._")
    if not text:
        text = "session"
    if len(text) > max_len:
        text = text[:max_len].rstrip("-._")
    return text or "session"


def make_storage_slug(session_id: str, title: str) -> str:
    """Format a candidate; SessionRepository reserves actual names atomically."""
    return datetime.now(BEIJING).strftime(TIMESTAMP_FORMAT)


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


def _session_directory(project_root: Path, storage_slug: str, *, upload: bool) -> Path:
    if not storage_slug or storage_slug in {".", ".."} or any(char in storage_slug for char in ("/", "\\", "\x00")):
        raise ValueError("storage_slug must be a single directory name")
    paths = resolve_runtime_paths(project_root)
    root = paths.inputspace if upload else paths.outputspace
    path = root / storage_slug
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("session directory escapes configured runtime root")
    if not path.exists():
        names = (INPUTSPACE_ROOT_NAME, LEGACY_UPLOADS_ROOT_NAME) if upload else (OUTPUTSPACE_ROOT_NAME, LEGACY_SESSIONS_ROOT_NAME)
        for name in names:
            legacy_root = paths.workspace / name
            legacy = legacy_root / storage_slug
            if legacy.is_dir() and legacy.resolve().is_relative_to(legacy_root.resolve()):
                return legacy
    path.mkdir(parents=True, exist_ok=True)
    return path


def session_upload_dir(project_root: Path, storage_slug: str) -> Path:
    return _session_directory(project_root, storage_slug, upload=True)


def upload_target_dir(upload_root: Path, filename: str) -> Path:
    """.raw 放入 raw/ 子目录；metadata.csv 等仍放在会话根目录。"""
    if Path(filename).suffix.lower() == ".raw":
        dest = upload_root / "raw"
        dest.mkdir(parents=True, exist_ok=True)
        return dest
    return upload_root


class ImportConflictError(ValueError):
    def __init__(self, names: list[str]):
        self.names = names
        super().__init__('同名文件冲突（未导入任何文件）：' + ', '.join(names))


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


def link_or_copy_file(src: Path, dest: Path) -> None:
    """Stage a real file at a new, private path; never follow a source symlink."""
    src = src.resolve(strict=True)
    try:
        os.link(src, dest)
    except OSError as exc:
        if exc.errno not in {errno.EXDEV, errno.EPERM, errno.EACCES, errno.ENOTSUP}:
            raise
        shutil.copy2(src, dest)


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
                # Metadata is rewritten by alignment; never share its inode
                # with the user's source table.
                if dest.name.lower() == 'metadata.csv':
                    shutil.copy2(src, stage)
                else:
                    link_or_copy_file(src, stage)
                after = src.stat()
                if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino
                ):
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


def _merge_tree_into(src: Path, dest: Path) -> None:
    if not src.is_dir():
        return
    dest.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dest / item.name
        if target.exists():
            continue
        if item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)
    shutil.rmtree(src, ignore_errors=True)


def migrate_session_storage_dirs(project_root: Path) -> None:
    """
    将 workspace 下的 inputspace/outputspace 及 uploads/sessions 迁到项目根目录。
    """
    workspace = project_root / LEGACY_WORKSPACE_DIR_NAME
    migrations = [
        (inputspace_root(project_root), [
            workspace / INPUTSPACE_ROOT_NAME,
            workspace / LEGACY_UPLOADS_ROOT_NAME,
        ]),
        (outputspace_root(project_root), [
            workspace / OUTPUTSPACE_ROOT_NAME,
            workspace / LEGACY_SESSIONS_ROOT_NAME,
        ]),
    ]
    for dest_root, sources in migrations:
        dest_root.mkdir(parents=True, exist_ok=True)
        for src in sources:
            _merge_tree_into(src, dest_root)


def _candidate_dir_names(session_id: str, storage_slug: Optional[str]) -> list[str]:
    names: list[str] = []
    if storage_slug:
        names.append(storage_slug)
    if session_id and session_id not in names:
        names.append(session_id)
    return names


def _iter_input_roots(project_root: Path):
    workspace = resolve_runtime_paths(project_root).workspace
    for p in (
        inputspace_root(project_root),
        workspace / INPUTSPACE_ROOT_NAME,
        workspace / LEGACY_UPLOADS_ROOT_NAME,
    ):
        if p.is_dir():
            yield p


def _iter_output_roots(project_root: Path):
    workspace = resolve_runtime_paths(project_root).workspace
    for p in (
        outputspace_root(project_root),
        workspace / OUTPUTSPACE_ROOT_NAME,
        workspace / LEGACY_SESSIONS_ROOT_NAME,
    ):
        if p.is_dir():
            yield p


def rename_workspace_dirs(
    project_root: Path,
    session_id: str,
    old_slug: str,
    new_slug: str,
) -> None:
    if not new_slug or old_slug == new_slug:
        return
    for roots in (_iter_input_roots(project_root), _iter_output_roots(project_root)):
        seen: set[Path] = set()
        for root in roots:
            if root in seen:
                continue
            seen.add(root)
            old_path = root / old_slug
            new_path = root / new_slug
            if not old_path.exists():
                legacy = root / session_id
                if legacy.exists() and legacy != old_path:
                    old_path = legacy
            if old_path.exists() and old_path != new_path:
                if new_path.exists():
                    for item in old_path.iterdir():
                        dest = new_path / item.name
                        if dest.exists():
                            continue
                        if item.is_dir():
                            shutil.copytree(item, dest)
                        else:
                            shutil.copy2(item, dest)
                    shutil.rmtree(old_path, ignore_errors=True)
                else:
                    old_path.rename(new_path)


def delete_workspace_dirs(
    project_root: Path,
    session_id: str,
    storage_slug: Optional[str],
) -> None:
    for roots in (_iter_input_roots(project_root), _iter_output_roots(project_root)):
        seen: set[Path] = set()
        for root in roots:
            if root in seen:
                continue
            seen.add(root)
            for name in _candidate_dir_names(session_id, storage_slug):
                target = root / name
                if target.is_dir():
                    shutil.rmtree(target, ignore_errors=True)


def migrate_legacy_dirs_to_slug(
    project_root: Path,
    session_id: str,
    storage_slug: str,
) -> None:
    """将旧版 uuid 目录迁移到 slug 目录。"""
    if session_id == storage_slug:
        return
    rename_workspace_dirs(project_root, session_id, session_id, storage_slug)
