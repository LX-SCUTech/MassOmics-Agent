"""网页账号。每个账号有自己的对话库，密码只存哈希。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import os
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from web_frontend.backend.session_repository import initialize_session_db

WEB_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = WEB_ROOT / "data"
ACCOUNTS_DB = DATA_DIR / "accounts.sqlite3"
USERDB_ROOT = DATA_DIR / "userdbs"
SECRET_PATH = Path.home() / ".config" / "moa" / "auth_secret"
COOKIE = "moa_user"
MAX_AGE = 14 * 24 * 3600
USERNAME_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff]{2,32}$")
PASSWORD_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d).{8,64}$")

current_username: ContextVar[str | None] = ContextVar("moa_username", default=None)
router = APIRouter()
_HITS: dict[str, list[float]] = {}


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 200_000)
    return f"pbkdf2_sha256$200000${salt.hex()}${digest.hex()}"


_DUMMY_HASH = hash_password("not-a-real-password")


def _restrict(path: Path, mode: int) -> None:
    if not path.exists():
        return
    os.chmod(path, mode)
    share = os.environ.get("MOA_SHARE_USER", "").strip()
    if not share:
        return
    subprocess.run(
        ["setfacl", "-m", f"u:{share}:rwX", os.fspath(path)],
        check=False,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _secret() -> bytes:
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SECRET_PATH.is_file():
        raw = SECRET_PATH.read_bytes().strip()
        if raw:
            return raw
    raw = secrets.token_hex(32).encode()
    SECRET_PATH.write_bytes(raw + b"\n")
    os.chmod(SECRET_PATH, 0o600)
    return raw


@contextmanager
def _accounts():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(ACCOUNTS_DB, timeout=15)) as conn, conn:
        conn.row_factory = sqlite3.Row
        yield conn


def _db_file_for(username: str) -> Path:
    digest = hashlib.sha256(username.encode("utf-8")).hexdigest()[:20]
    return USERDB_ROOT / digest / "sessions.sqlite3"


def ensure_conversation_schema(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _restrict(USERDB_ROOT, 0o700)
    _restrict(path.parent, 0o700)
    initialize_session_db(path)
    _restrict(path, 0o600)


def init_accounts() -> None:
    with _accounts() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
              username TEXT PRIMARY KEY,
              password_hash TEXT NOT NULL,
              created_at TEXT NOT NULL,
              db_file TEXT NOT NULL DEFAULT ''
            )
            """
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
        if "db_file" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN db_file TEXT NOT NULL DEFAULT ''")
        users = conn.execute("SELECT username, db_file FROM users WHERE db_file<>''").fetchall()
    _restrict(ACCOUNTS_DB, 0o600)
    # Only update explicitly bound, existing databases. Never assign historical files.
    for row in users:
        try:
            path = _bound_path(row["username"], row["db_file"])
            ensure_conversation_schema(path)
        except (LookupError, OSError, sqlite3.Error):
            logging.getLogger(__name__).exception("已登记的会话库暂时不可用，保留原绑定")


def _bound_path(username: str, registered: str) -> Path:
    path = Path(registered)
    base = _db_file_for(username)
    if (path.parent.parent != USERDB_ROOT or path.name != base.name
            or path.parent.name.split("-", 1)[0] != base.parent.name
            or USERDB_ROOT.is_symlink() or path.parent.is_symlink() or path.is_symlink()
            or not path.is_file() or path.stat().st_nlink != 1):
        raise LookupError("会话库位置需要核实")
    return path


@contextmanager
def _new_database(username: str):
    if USERDB_ROOT.is_symlink():
        raise OSError("账号目录指向其他位置")
    USERDB_ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    prefix = _db_file_for(username).parent.name + "-"
    folder = Path(tempfile.mkdtemp(dir=USERDB_ROOT, prefix=prefix))
    path = folder / "sessions.sqlite3"
    try:
        ensure_conversation_schema(path)
        yield path
    except BaseException:
        # This folder was allocated exclusively for the current registration.
        try:
            path.unlink(missing_ok=True)
            folder.rmdir()
        except OSError:
            logging.getLogger(__name__).exception("新会话库初始化失败，保留未绑定的目录供核查")
        raise


def create_user(username: str, password: str) -> None:
    encoded = hash_password(password)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with ExitStack() as storage, _accounts() as conn:
        conn.execute("BEGIN IMMEDIATE")
        # Reserve the name before allocating storage. No partial user is visible.
        conn.execute(
            "INSERT INTO users (username, password_hash, created_at) VALUES (?, ?, ?)",
            (username, encoded, now),
        )
        path = storage.enter_context(_new_database(username))
        conn.execute("UPDATE users SET db_file=? WHERE username=?", (str(path), username))


def _complete_registration(username: str) -> None:
    """Only an authenticated owner can finish a previously interrupted registration."""
    with ExitStack() as storage, _accounts() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT db_file FROM users WHERE username=?", (username,)).fetchone()
        if row is None:
            raise LookupError(username)
        if row["db_file"]:
            _bound_path(username, row["db_file"])
        else:
            path = storage.enter_context(_new_database(username))
            conn.execute("UPDATE users SET db_file=? WHERE username=?", (str(path), username))


def db_path_for(username: str) -> Path:
    with _accounts() as conn:
        row = conn.execute("SELECT db_file FROM users WHERE username=?", (username,)).fetchone()
    if row is None or not row["db_file"]:
        raise LookupError(username)
    return _bound_path(username, row["db_file"])


def other_account_uses_directory(database: Path, slug: str, *, cleanup: bool = False) -> bool:
    """Check registered owners without creating missing databases or changing their schema."""
    with _accounts() as conn:
        users = conn.execute("SELECT username, db_file FROM users WHERE db_file<>''").fetchall()
    for row in users:
        if Path(row["db_file"]) == database:
            continue
        try:
            path = _bound_path(row["username"], row["db_file"])
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as other:
                if other.execute("SELECT 1 FROM sessions WHERE id=? OR storage_slug=? LIMIT 1",
                                 (slug, slug)).fetchone():
                    return True
        except (OSError, sqlite3.Error, LookupError) as exc:
            # Ordinary access already requires this account's own saved binding.
            # Physical deletion additionally requires every owner to be verifiable.
            if cleanup:
                raise
            logging.getLogger(__name__).warning("其他会话库暂不可用，仅核对可用的绑定（%s）", type(exc).__name__)
    return False


def open_conversation_db() -> Path:
    username = current_username.get()
    if not username:
        raise LookupError("no account")
    return db_path_for(username)


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, rounds, salt_hex, digest_hex = stored.split("$", 3)
        if algo != "pbkdf2_sha256":
            return False
        salt = bytes.fromhex(salt_hex)
        digest = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, int(rounds)
        )
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def authenticate(username: str, password: str) -> bool:
    with _accounts() as conn:
        row = conn.execute(
            "SELECT password_hash FROM users WHERE username=?",
            (username,),
        ).fetchone()
    stored = row["password_hash"] if row else _DUMMY_HASH
    ok = verify_password(password, stored)
    return bool(row) and ok


def user_exists(username: str) -> bool:
    with _accounts() as conn:
        row = conn.execute(
            "SELECT 1 FROM users WHERE username=?",
            (username,),
        ).fetchone()
    return row is not None


def issue_token(username: str) -> str:
    exp = int(time.time()) + MAX_AGE
    payload = f"{username}|{exp}".encode()
    sig = hmac.new(_secret(), payload, hashlib.sha256).hexdigest()
    blob = base64.urlsafe_b64encode(payload).decode().rstrip("=")
    return f"{blob}.{sig}"


def read_token(token: str) -> str | None:
    try:
        blob, sig = token.rsplit(".", 1)
        payload = base64.urlsafe_b64decode(blob + "=" * (-len(blob) % 4))
        expected = hmac.new(_secret(), payload, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        username, exp = payload.decode().rsplit("|", 1)
        if int(exp) < int(time.time()):
            return None
        if not user_exists(username):
            return None
        return username
    except (ValueError, TypeError):
        return None


def _cookie_user(headers) -> str | None:
    raw = ""
    for key, value in headers:
        if key == b"cookie":
            raw = value.decode("latin1")
            break
    for part in raw.split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value:
            return read_token(value)
    return None


def _set_cookie(response, username: str) -> None:
    response.set_cookie(
        COOKIE,
        issue_token(username),
        max_age=MAX_AGE,
        httponly=True,
        samesite="lax",
        path="/",
    )


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("x-real-ip") or ""
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return "unknown"


def _limited(key: str, limit: int, window: int) -> bool:
    now = time.time()
    hits = [item for item in _HITS.get(key, []) if now - item < window]
    if len(hits) >= limit:
        _HITS[key] = hits
        return True
    hits.append(now)
    _HITS[key] = hits
    return False


def _check_new_account(username: str, password: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return "用户名需要 2–32 位，可使用字母、数字、下划线或中文"
    if not isinstance(password, str) or not PASSWORD_RE.match(password):
        return "密码需要 8–64 位，并且同时包含字母和数字"
    if password.lower() == username.lower():
        return "密码不能和用户名相同"
    return None


class AuthMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path") or "/"
        if path != "/" and path.endswith("/"):
            path = path.rstrip("/")
        public = (
            path in {"/login", "/register", "/favicon.ico"}
            or path.startswith("/static/")
            or path.startswith("/api/auth/")
        )
        user = _cookie_user(scope.get("headers") or [])
        if public:
            await self.app(scope, receive, send)
            return
        if user:
            token = current_username.set(user)
            scope.setdefault("state", {})["user"] = user
            try:
                await self.app(scope, receive, send)
            finally:
                current_username.reset(token)
            return
        if path.startswith("/api/"):
            body = '{"detail":"未登录"}'.encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        [b"content-type", b"application/json; charset=utf-8"],
                        [b"content-length", str(len(body)).encode()],
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await send(
            {
                "type": "http.response.start",
                "status": 303,
                "headers": [[b"location", b"/login"]],
            }
        )
        await send({"type": "http.response.body", "body": b""})


def install(app) -> None:
    init_accounts()
    app.add_middleware(AuthMiddleware)
    app.include_router(router)


def _request_user(request: Request) -> str | None:
    return read_token(request.cookies.get(COOKIE, ""))


@router.api_route("/login", methods=["GET", "HEAD"])
@router.api_route("/register", methods=["GET", "HEAD"])
def auth_page(request: Request):
    if _request_user(request):
        return RedirectResponse("/", status_code=303)
    return FileResponse(
        str(WEB_ROOT / "auth.html"),
        headers={"Cache-Control": "no-store, max-age=0"},
    )


@router.get("/api/auth/me")
def auth_me(request: Request):
    user = _request_user(request)
    if not user:
        return JSONResponse({"detail": "未登录"}, status_code=401)
    return {"username": user}


@router.post("/api/auth/register")
async def auth_register(request: Request):
    if _limited(f"reg:{_client_key(request)}", 8, 3600):
        return JSONResponse({"detail": "注册过于频繁，请稍后再试"}, status_code=429)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"detail": "请求格式不正确"}, status_code=400)
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    error = _check_new_account(username, password)
    if error:
        return JSONResponse({"detail": error}, status_code=400)
    try:
        response = JSONResponse({"username": username})
        _set_cookie(response, username)
        create_user(username, password)
    except (OSError, sqlite3.Error, RuntimeError) as exc:
        if getattr(exc, "sqlite_errorcode", None) in (
                sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY, sqlite3.SQLITE_CONSTRAINT_UNIQUE):
            return JSONResponse({"detail": "该用户名已被注册"}, status_code=409)
        logging.getLogger(__name__).exception("注册时无法准备账号与会话库")
        return JSONResponse({"detail": "会话存储暂时不可用，本次注册未完成，请稍后重试"}, status_code=503)
    return response


@router.post("/api/auth/login")
async def auth_login(request: Request):
    key = f"login:{_client_key(request)}"
    if _limited(key, 10, 600):
        return JSONResponse({"detail": "尝试次数过多，请稍后再试"}, status_code=429)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"detail": "请求格式不正确"}, status_code=400)
    username = str(body.get("username") or "").strip()
    password = str(body.get("password") or "")
    try:
        if not authenticate(username, password):
            return JSONResponse({"detail": "账号或密码不正确"}, status_code=401)
        _complete_registration(username)
        response = JSONResponse({"username": username})
        _set_cookie(response, username)
    except (OSError, LookupError, sqlite3.Error, RuntimeError):
        logging.getLogger(__name__).exception("会话库暂时不可用")
        return JSONResponse({"detail": "会话库暂时不可用，请稍后重试或请管理员核对原库"}, status_code=503)
    _HITS.pop(key, None)
    return response


@router.post("/api/auth/logout")
def auth_logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(COOKIE, path="/")
    return response
