"""SQLite persistence for Web sessions, independent of FastAPI routing."""

from __future__ import annotations

import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from src.run_directories import create_run_directory

from web_frontend.backend.session_storage import (
    default_session_title,
    delete_workspace_dirs,
    outputspace_root,
    session_work_dir,
)
from web_frontend.backend.session_storage import (
    session_upload_dir as storage_upload_dir,
)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class SessionRepository:
    def __init__(self, database: Path, project_root: Path):
        self.database = database
        self.project_root = project_root

    def init_db(self) -> None:
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.database) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                  id TEXT PRIMARY KEY,
                  title TEXT NOT NULL,
                  model TEXT,
                  temperature REAL,
                  created_at TEXT NOT NULL,
                  updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                  id INTEGER PRIMARY KEY AUTOINCREMENT,
                  session_id TEXT NOT NULL,
                  role TEXT NOT NULL,
                  content TEXT NOT NULL,
                  time TEXT NOT NULL,
                  created_at TEXT NOT NULL,
                  FOREIGN KEY(session_id) REFERENCES sessions(id) ON DELETE CASCADE
                )
                """
            )
            try:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN is_shared INTEGER NOT NULL DEFAULT 0"
                )
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute("ALTER TABLE sessions ADD COLUMN storage_slug TEXT")
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN workflow_status TEXT NOT NULL DEFAULT 'WAITING_INPUT'"
                )
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute(
                    "ALTER TABLE sessions ADD COLUMN plan_version INTEGER NOT NULL DEFAULT 0"
                )
            except sqlite3.OperationalError:
                pass
            try:
                conn.execute("ALTER TABLE sessions ADD COLUMN plan_locked_at TEXT")
            except sqlite3.OperationalError:
                pass


    def db_list_sessions(self) -> list[dict]:
        with sqlite3.connect(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT id, title, updated_at, is_shared, storage_slug, workflow_status "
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
        with sqlite3.connect(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT id, title, model, temperature, created_at, updated_at, is_shared, storage_slug, "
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


    def db_set_storage_slug(self, session_id: str, storage_slug: str) -> None:
        with sqlite3.connect(self.database) as conn:
            conn.execute(
                "UPDATE sessions SET storage_slug=? WHERE id=?",
                (storage_slug, session_id),
            )


    def db_set_workflow(self,
        session_id: str,
        status: str,
        *,
        bump_plan: bool = False,
        lock_plan: bool = False,
    ) -> None:
        now = utc_now_iso()
        with sqlite3.connect(self.database) as conn:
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
        storage_slug = create_run_directory(outputspace_root(self.project_root)).name
        now = utc_now_iso()
        with sqlite3.connect(self.database) as conn:
            conn.execute(
                """
                INSERT INTO sessions
                (id, title, model, temperature, created_at, updated_at, storage_slug, workflow_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'WAITING_INPUT')
                """,
                (session_id, title, model, temperature, now, now, storage_slug),
            )
        storage_upload_dir(self.project_root, storage_slug)
        session_work_dir(self.project_root, storage_slug)
        return session_id


    def db_rename_session(self, session_id: str, title: str) -> None:
        now = utc_now_iso()
        with sqlite3.connect(self.database) as conn:
            cur = conn.execute(
                "UPDATE sessions SET title=?, updated_at=? WHERE id=?",
                (title, now, session_id),
            )
            if cur.rowcount == 0:
                raise KeyError(session_id)


    def db_delete_session(self, session_id: str) -> None:
        sess = self.db_get_session(session_id)
        with sqlite3.connect(self.database) as conn:
            cur = conn.execute("DELETE FROM sessions WHERE id=?", (session_id,))
            if cur.rowcount == 0:
                raise KeyError(session_id)
        if sess:
            delete_workspace_dirs(
                self.project_root,
                session_id,
                sess.get("storage_slug"),
            )


    def db_clear_session_messages(self, session_id: str) -> None:
        """
        重置当前分析：清空消息与工作区，并恢复为 WAITING_INPUT。

        会话记录本身保留，避免侧栏引用失效；上传和输出目录会重新创建。
        """
        old_sess = self.db_get_session(session_id)
        if old_sess is None:
            raise KeyError(session_id)

        now = utc_now_iso()
        new_title = default_session_title()
        new_slug = create_run_directory(outputspace_root(self.project_root)).name
        delete_workspace_dirs(
            self.project_root,
            session_id,
            old_sess.get("storage_slug"),
        )

        with sqlite3.connect(self.database) as conn:
            conn.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
            conn.execute(
                """
                UPDATE sessions
                SET title=?, updated_at=?, storage_slug=?,
                    workflow_status='WAITING_INPUT',
                    plan_version=0,
                    plan_locked_at=NULL
                WHERE id=?
                """,
                (new_title, now, new_slug, session_id),
            )

        storage_upload_dir(self.project_root, new_slug)
        session_work_dir(self.project_root, new_slug)


    def db_set_session_shared(self, session_id: str, shared: bool) -> None:
        now = utc_now_iso()
        with sqlite3.connect(self.database) as conn:
            cur = conn.execute(
                "UPDATE sessions SET is_shared=?, updated_at=? WHERE id=?",
                (1 if shared else 0, now, session_id),
            )
            if cur.rowcount == 0:
                raise KeyError(session_id)


    def db_get_messages(self, session_id: str) -> list[dict]:
        with sqlite3.connect(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                """
                SELECT id, role, content, time, created_at
                FROM messages
                WHERE session_id=?
                ORDER BY id ASC
                """,
                (session_id,),
            )
            rows = cur.fetchall()
            return [
                {
                    "id": r["id"],
                    "role": r["role"],
                    "content": r["content"],
                    "time": r["time"],
                }
                for r in rows
            ]


    def db_get_shared_messages(self, session_id: str) -> dict | None:
        sess = self.db_get_session(session_id)
        if not sess or not sess.get("is_shared"):
            return None
        return {
            "session": {"id": sess["id"], "title": sess["title"], "is_shared": True},
            "messages": self.db_get_messages(session_id),
        }


    def db_append_message(self, session_id: str, role: str, content: str) -> str:
        now = utc_now_iso()
        with sqlite3.connect(self.database) as conn:
            conn.execute(
                """
                INSERT INTO messages (session_id, role, content, time, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (session_id, role, content, now, now),
            )
            conn.execute("UPDATE sessions SET updated_at=? WHERE id=?", (now, session_id))
        return now


    def db_update_message(self, message_id: int, content: str) -> None:
        now = utc_now_iso()
        with sqlite3.connect(self.database) as conn:
            cur = conn.execute(
                "UPDATE messages SET content=?, time=? WHERE id=?",
                (content, now, message_id),
            )
            if cur.rowcount == 0:
                raise KeyError(message_id)


    def db_get_message(self, message_id: int) -> dict | None:
        with sqlite3.connect(self.database) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.execute(
                "SELECT id, session_id, role, content, time FROM messages WHERE id=?",
                (message_id,),
            )
            r = cur.fetchone()
            return dict(r) if r else None


    def db_truncate_messages_after(self, session_id: str, message_id: int) -> None:
        with sqlite3.connect(self.database) as conn:
            conn.execute(
                "DELETE FROM messages WHERE session_id=? AND id>?",
                (session_id, message_id),
            )
