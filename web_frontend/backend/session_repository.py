"""SQLite persistence for Web sessions, independent of FastAPI routing."""

from __future__ import annotations

import json
import logging
import sqlite3
import shutil
import uuid
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from src.runtime_paths import resolve_runtime_paths
from src.run_directories import TIMESTAMP_PATTERN

from web_frontend.backend.session_storage import (
    default_session_title,
    current_workspace_dirs,
    reserve_workspace,
)


@contextmanager
def _connection(path: Path, *, mode: str = "rw"):
    # 只有初始化允许创建文件。业务查询时缺库应明确报错。
    uri = path.absolute().as_uri() + "?mode=" + mode
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        if conn.execute("PRAGMA foreign_keys").fetchone() != (1,):
            raise RuntimeError("无法启用会话数据库的外键约束")
        with conn:
            yield conn


def initialize_session_db(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _connection(path, mode="rwc") as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                model TEXT,
                temperature REAL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                time TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
        for name, definition in (
            ("storage_slug", "TEXT"),
            ("workflow_status", "TEXT NOT NULL DEFAULT 'WAITING_INPUT'"),
            ("plan_version", "INTEGER NOT NULL DEFAULT 0"),
            ("plan_locked_at", "TEXT"),
        ):
            if name not in columns:
                conn.execute(f"ALTER TABLE sessions ADD COLUMN {name} {definition}")
        if "planning_input" not in {row[1] for row in conn.execute("PRAGMA table_info(messages)")}:
            conn.execute("ALTER TABLE messages ADD COLUMN planning_input TEXT")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS pending_cleanup (
                path TEXT PRIMARY KEY, session_id TEXT NOT NULL, slug TEXT NOT NULL,
                identity TEXT NOT NULL, requested_at TEXT NOT NULL
            )
        """)
        # 授权保存在分享者的会话库中，旧 is_shared 标志本身不授予任何访问权。
        conn.execute("""
            CREATE TABLE IF NOT EXISTS session_shares (
                session_id TEXT NOT NULL,
                storage_slug TEXT NOT NULL,
                recipient TEXT NOT NULL,
                share_id TEXT NOT NULL UNIQUE,
                PRIMARY KEY (session_id, storage_slug, recipient)
            )
        """)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def message_planning_input(raw: str | None, content: str) -> dict | None:
    try:
        data = json.loads(raw or "{}")
    except (ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    goal = data.get("goal")
    ids = data.get("reference_ids")
    if (not isinstance(goal, str) or not goal.strip() or not content.startswith(goal)
            or not isinstance(data.get("run"), str) or not data["run"]
            or not isinstance(data.get("data_description"), str)
            or not isinstance(data.get("references"), str)
            or not isinstance(ids, list) or not all(isinstance(i, str) for i in ids)
            or data.get("score_style") not in (None, "original", "simca", "ggplot", "ggplot2")):
        return None
    return data


def _directory_identity(path: Path) -> str:
    info = path.lstat()
    return f"{info.st_dev}:{info.st_ino}:{info.st_ctime_ns}"


class SessionRepository:
    def __init__(self, database: Path, project_root: Path, *, other_owner=None):
        self.database = database
        self.project_root = project_root
        self.other_owner = other_owner

    def _used_elsewhere(self, slug: str, *, cleanup: bool = False) -> bool:
        if self.other_owner is None:
            return False
        try:
            return self.other_owner(self.database, slug, cleanup=cleanup)
        except (sqlite3.Error, LookupError, OSError) as exc:
            raise ValueError("暂时无法核对会话目录归属，请稍后重试") from exc

    def db_list_sessions(self) -> list[dict]:
        with _connection(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT id, title, updated_at, "
                "EXISTS(SELECT 1 FROM session_shares g WHERE g.session_id=sessions.id "
                "AND g.storage_slug=sessions.storage_slug) AS is_shared, storage_slug, workflow_status "
                "FROM sessions ORDER BY updated_at DESC, created_at DESC"
            )
            rows = cur.fetchall()
            return [
                {
                    "id": r["id"],
                    "title": r["title"],
                    "updated_at": r["updated_at"],
                    "is_shared": bool(r["is_shared"]),
                    "storage_slug": r["storage_slug"] or r["id"],
                    "workflow_status": r["workflow_status"] if "workflow_status" in r.keys() else "WAITING_INPUT",
                }
                for r in rows
            ]


    def db_get_session(self, session_id: str) -> dict | None:
        with _connection(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT id, title, model, temperature, created_at, updated_at, "
                "EXISTS(SELECT 1 FROM session_shares g WHERE g.session_id=sessions.id "
                "AND g.storage_slug=sessions.storage_slug) AS is_shared, storage_slug, "
                "workflow_status, plan_version, plan_locked_at FROM sessions WHERE id=?",
                (session_id,),
            )
            r = cur.fetchone()
            if not r:
                return None
            data = dict(r)
            data["is_shared"] = bool(data.get("is_shared"))
            if not data.get("storage_slug"):
                data["storage_slug"] = session_id
            data["workflow_status"] = data.get("workflow_status") or "WAITING_INPUT"
            data["plan_version"] = int(data.get("plan_version") or 0)
            return data


    def has_other_session_for_directory(self, session_id: str, slug: str) -> bool:
        if self._used_elsewhere(slug):
            return True
        with _connection(self.database) as conn:
            return conn.execute(
                "SELECT 1 FROM sessions WHERE id<>? AND (id=? OR storage_slug=?) LIMIT 1",
                (session_id, slug, slug),
            ).fetchone() is not None

    def db_set_workflow(self,
        session_id: str,
        status: str,
        *,
        bump_plan: bool = False,
        lock_plan: bool = False,
    ) -> None:
        now = utc_now_iso()
        with _connection(self.database) as conn:
            if bump_plan:
                conn.execute(
                    "UPDATE sessions SET workflow_status=?, plan_version=COALESCE(plan_version,0)+1, "
                    "plan_locked_at=NULL, updated_at=? WHERE id=?",
                    (status, now, session_id),
                )
            elif lock_plan:
                conn.execute(
                    "UPDATE sessions SET workflow_status=?, plan_locked_at=?, updated_at=? WHERE id=?",
                    (status, now, now, session_id),
                )
            else:
                conn.execute(
                    "UPDATE sessions SET workflow_status=?, updated_at=? WHERE id=?",
                    (status, now, session_id),
                )


    def db_create_session(self, title: str, model: str | None, temperature: float) -> str:
        session_id = uuid.uuid4().hex
        now = utc_now_iso()
        with reserve_workspace(self.project_root) as storage_slug, _connection(self.database) as conn:
            conn.execute(
                """
                INSERT INTO sessions
                (id, title, model, temperature, created_at, updated_at, storage_slug, workflow_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'WAITING_INPUT')
                """,
                (session_id, title, model, temperature, now, now, storage_slug),
            )
        return session_id


    def db_rename_session(self, session_id: str, title: str) -> None:
        now = utc_now_iso()
        with _connection(self.database) as conn:
            cur = conn.execute(
                "UPDATE sessions SET title=?, updated_at=? WHERE id=?",
                (title, now, session_id),
            )
            if cur.rowcount == 0:
                raise KeyError(session_id)


    def clear_or_delete(self, session_id: str, expected_slug: str, *, delete: bool) -> int:
        with ExitStack() as reservations, _connection(self.database) as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT storage_slug, workflow_status FROM sessions WHERE id=?", (session_id,)
            ).fetchone()
            if not row:
                raise KeyError(session_id)
            slug, status = row
            if not slug or slug != expected_slug:
                raise ValueError("分析目录已变化，请刷新会话后重试")
            if status in {"PLANNING", "EXECUTING", "REPORTING", "CANCELLING"}:
                raise ValueError("任务仍在运行或清理中，请稍后重试")
            if self._used_elsewhere(slug) or conn.execute(
                "SELECT 1 FROM sessions WHERE (storage_slug=? OR id=?) AND id<>?", (slug, slug, session_id)
            ).fetchone():
                raise ValueError("多个会话关联同一分析目录，已阻止清理")
            try:
                dirs = current_workspace_dirs(self.project_root, slug)
            except ValueError as exc:
                raise ValueError("历史目录或无效目录不能重置或删除") from exc
            for path in dict.fromkeys(dirs):
                if path.exists():
                    conn.execute("INSERT INTO pending_cleanup VALUES (?, ?, ?, ?, ?)",
                                 (str(path), session_id, slug, _directory_identity(path), utc_now_iso()))
            if delete:
                conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            else:
                new_slug = reservations.enter_context(reserve_workspace(self.project_root))
                conn.execute("""
                    UPDATE sessions SET title=?, updated_at=?, storage_slug=?,
                        workflow_status='WAITING_INPUT', plan_version=0, plan_locked_at=NULL
                    WHERE id=?
                """, (default_session_title(), utc_now_iso(), new_slug, session_id))
            conn.execute("DELETE FROM session_shares WHERE session_id=?", (session_id,))
            conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
        # Old entries have already been authorized by a previous clear/delete.
        try:
            return self.retry_pending_cleanup()
        except (sqlite3.Error, OSError, ValueError):
            logging.getLogger(__name__).exception("会话已更新，暂时无法核对剩余清理记录")
            return -1

    def retry_pending_cleanup(self) -> int:
        paths = resolve_runtime_paths(self.project_root)
        with _connection(self.database) as conn:
            rows = conn.execute("SELECT path, slug, identity FROM pending_cleanup").fetchall()
        remaining = 0
        for raw, slug, identity in rows:
            path = Path(raw)
            try:
                if (not TIMESTAMP_PATTERN.fullmatch(slug) or path.name != slug
                        or path.parent not in (paths.inputspace, paths.outputspace)
                        or path.is_symlink() or self._used_elsewhere(slug, cleanup=True)):
                    raise ValueError("待清理目录位置或归属不符")
                with _connection(self.database) as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    if not conn.execute("SELECT 1 FROM pending_cleanup WHERE path=? AND identity=?",
                                        (raw, identity)).fetchone():
                        continue
                    if conn.execute("SELECT 1 FROM sessions WHERE storage_slug=? OR id=?", (slug, slug)).fetchone():
                        raise ValueError("目录已被会话引用")
                    if path.exists():
                        if _directory_identity(path) != identity:
                            raise ValueError("待清理目录已经发生变化，保留供核对")
                        try:
                            shutil.rmtree(path)
                        except OSError:
                            # A partial removal can change directory ctime, but not its device/inode.
                            if path.is_dir() and not path.is_symlink():
                                updated = _directory_identity(path)
                                if updated.rsplit(":", 1)[0] == identity.rsplit(":", 1)[0]:
                                    conn.execute("UPDATE pending_cleanup SET identity=? WHERE path=?", (updated, raw))
                            remaining += 1
                            logging.getLogger(__name__).exception("旧目录待重试：%s", path)
                            continue
                    conn.execute("DELETE FROM pending_cleanup WHERE path=?", (raw,))
            except (OSError, ValueError, sqlite3.Error):
                remaining += 1
                logging.getLogger(__name__).exception("旧目录暂未清理：%s", path)
        return remaining


    def session_shares(self, session_id: str, *, recipient: str | None = None,
                       expected_slug: str | None = None, shared: bool = False) -> list[dict]:
        with _connection(self.database) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute("BEGIN IMMEDIATE" if recipient else "BEGIN")
            row = conn.execute("SELECT storage_slug FROM sessions WHERE id=?", (session_id,)).fetchone()
            if not row:
                raise KeyError(session_id)
            slug = row["storage_slug"]
            if recipient:
                if not slug or slug != expected_slug:
                    raise ValueError("分析目录已变化，请刷新会话后重试")
                key = (session_id, slug, recipient)
                if shared:
                    conn.execute("""
                        INSERT INTO session_shares (session_id,storage_slug,recipient,share_id)
                        VALUES (?,?,?,?) ON CONFLICT(session_id,storage_slug,recipient) DO NOTHING
                    """, (*key, uuid.uuid4().hex))
                else:
                    conn.execute("""
                        DELETE FROM session_shares WHERE session_id=? AND storage_slug=? AND recipient=?
                    """, key)
            return [dict(r) for r in conn.execute(
                "SELECT recipient, share_id FROM session_shares "
                "WHERE session_id=? AND storage_slug=? ORDER BY recipient", (session_id, slug)
            )]


    def db_get_messages(self, session_id: str) -> list[dict]:
        with _connection(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                """
                SELECT id, role, content, time, planning_input,
                       (SELECT storage_slug FROM sessions WHERE id=messages.session_id) AS slug
                FROM messages
                WHERE session_id=?
                ORDER BY id ASC
                """,
                (session_id,),
            )
            messages = []
            for row in cur:
                msg = {key: row[key] for key in ("id", "role", "content", "time")}
                if row["role"] == "user" and row["planning_input"] is not None:
                    original = message_planning_input(row["planning_input"], row["content"])
                    if original and original["run"] == row["slug"]:
                        msg["editable_goal"] = original["goal"]
                    else:
                        msg["edit_unavailable"] = True
                messages.append(msg)
            return messages


    def shared_messages(self, share_id: str, recipient: str) -> dict | None:
        # 一次只读查询同时核对授权和运行版本，不向接收者开放工作区。
        with _connection(self.database, mode="ro") as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT s.title, m.role, m.content, m.time
                FROM session_shares g JOIN sessions s
                  ON g.session_id=s.id AND g.storage_slug=s.storage_slug
                LEFT JOIN messages m ON m.session_id=s.id
                WHERE g.share_id=? AND g.recipient=? ORDER BY m.id
            """, (share_id, recipient)).fetchall()
        if not rows:
            return None
        return {"title": rows[0]["title"], "messages": [
            {k: r[k] for k in ("role", "content", "time")} for r in rows if r["role"]
        ]}

    def replace_and_truncate(self, msg: dict, content: str, planning: str) -> bool:
        with _connection(self.database) as conn:
            updated = conn.execute("""
                UPDATE messages SET content=?, time=?, planning_input=?
                WHERE id=? AND session_id=? AND role='user' AND content=? AND planning_input=?
            """, (content, utc_now_iso(), planning, msg["id"], msg["session_id"],
                  msg["content"], msg["planning_input"]))
            if not updated.rowcount:
                return False
            conn.execute("DELETE FROM messages WHERE session_id=? AND id>?", (msg["session_id"], msg["id"]))
            return True

    def db_append_message(self, session_id: str, role: str, content: str, planning: str | None = None) -> str:
        now = utc_now_iso()
        with _connection(self.database) as conn:
            conn.execute(
                """
                INSERT INTO messages (session_id, role, content, time, created_at, planning_input)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (session_id, role, content, now, now, planning),
            )
            conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))
        return now


    def db_get_message(self, message_id: int) -> dict | None:
        with _connection(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT id, session_id, role, content, time, planning_input FROM messages WHERE id=?",
                (message_id,),
            )
            r = cur.fetchone()
            return dict(r) if r else None


    def db_truncate_messages_after(self, session_id: str, message_id: int) -> None:
        with _connection(self.database) as conn:
            conn.execute(
                "DELETE FROM messages WHERE session_id=? AND id>?",
                (session_id, message_id),
            )
