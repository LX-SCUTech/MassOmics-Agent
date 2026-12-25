"""跟踪进行中的 Agent 任务，支持按会话取消，并杀掉已登记的子进程（如 Rscript）。

每次 :func:`register_job` 返回一个独立的 ``asyncio.Event``，它同时代表该次任务的
身份。清理和取消都必须带上这个事件，避免旧任务在退出时误删新任务的取消标志或
清理掉新任务的子进程。
"""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, asynccontextmanager, contextmanager
import os
import signal
import threading
from typing import Any, Awaitable, Callable, Dict, Optional, Set

_lock: asyncio.Lock | None = None
_cancel_events: Dict[str, asyncio.Event] = {}
_thread_flags: Dict[str, threading.Event] = {}
_session_pids: Dict[str, Set[int]] = {}
_pid_lock = threading.Lock()
_session_requests: dict[str, int] = {}
_clearing: set[str] = set()


class JobEvent(asyncio.Event):
    """Keep the session reserved while cancelled thread work is finishing."""

    def __init__(self) -> None:
        super().__init__()
        self.workers: set[asyncio.Future] = set()
        self.workspace_lock: ExitStack | None = None

    def hold_until_done(self, worker: asyncio.Future) -> None:
        self.workers.add(worker)

        def finished(done):
            self.workers.discard(done)
            if not done.cancelled():
                done.exception()  # A cancelled consumer cannot receive a late error.

        worker.add_done_callback(finished)


class JobAlreadyActive(RuntimeError):
    """同会话已有登记任务（即使已请求取消、但旧任务尚未退出）。"""

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        super().__init__(
            f"session {session_id!r} already has an active job; "
            "wait for it to exit before registering a new one"
        )


@contextmanager
def session_write_access(directory, *, session_id=None, command=False):
    """Web requests share access. A separate abc_run process requires exclusive access."""
    import fcntl

    with ExitStack() as resources:
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        resources.callback(os.close, fd)
        try:
            fcntl.flock(fd, (fcntl.LOCK_EX if command else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise JobAlreadyActive(session_id or directory.name) from exc
        try:
            yield
        finally:
            # A disconnected stream may still have a running child or worker.
            event = _cancel_events.get(session_id)
            if isinstance(event, JobEvent) and event.workspace_lock is None:
                event.workspace_lock = resources.pop_all()


def _job_lock() -> asyncio.Lock:
    global _lock
    if _lock is None:
        _lock = asyncio.Lock()
    return _lock


def _has_active_job_locked(session_id: str) -> bool:
    return session_id in _cancel_events or session_id in _thread_flags


def has_active_job(session_id: str) -> bool:
    """该会话是否仍有已登记任务（取消请求后、旧任务退出前仍为 True）。"""
    return _has_active_job_locked(session_id)


def job_is_cancelling(session_id: str) -> bool:
    event = _cancel_events.get(session_id)
    return event is not None and event.is_set()


@asynccontextmanager
async def session_request(session_id: str, *, exclusive: bool = False):
    """保护请求到任务登记之间的空隙。删除和重置独占会话，不阻塞其他会话。"""
    async with _job_lock():
        if session_id in _clearing or (
            exclusive and (has_active_job(session_id) or _session_requests.get(session_id))
        ):
            raise JobAlreadyActive(session_id)
        if exclusive:
            _clearing.add(session_id)
        else:
            _session_requests[session_id] = _session_requests.get(session_id, 0) + 1
    try:
        yield
    finally:
        if exclusive:
            _clearing.remove(session_id)
        elif _session_requests[session_id] == 1:
            del _session_requests[session_id]
        else:
            _session_requests[session_id] -= 1


def is_current_job(session_id: str, cancel_event: asyncio.Event | None) -> bool:
    """给定事件是否仍是该会话当前登记的任务。"""
    return cancel_event is not None and _cancel_events.get(session_id) is cancel_event


async def register_job(session_id: str) -> asyncio.Event:
    """登记新任务并返回其取消事件。

    同会话已有任务时抛出 :class:`JobAlreadyActive`，不再“先取消旧任务再登记
    新任务”：旧任务的同步计算可能仍在写同一输出目录，必须等它真正退出并由
    所属事件调用 :func:`clear_job` 后，才能登记下一次任务。
    """
    async with _job_lock():
        if session_id in _clearing or _has_active_job_locked(session_id):
            raise JobAlreadyActive(session_id)
        ev = JobEvent()
        flag = threading.Event()
        _cancel_events[session_id] = ev
        _thread_flags[session_id] = flag
        return ev


def get_thread_cancel_flag(
    session_id: str,
    cancel_event: asyncio.Event | None = None,
) -> threading.Event | None:
    """供线程池内的长任务轮询（与 asyncio.Event 同步）。

    传入 ``cancel_event`` 时只返回该次任务绑定的标志；旧任务不会读到新任务的
    标志，新任务也不会因为旧任务退出而失去自己的标志。
    """
    if cancel_event is not None and not is_current_job(session_id, cancel_event):
        return None
    return _thread_flags.get(session_id)


async def cancel_job(
    session_id: str,
    cancel_event: asyncio.Event | None = None,
) -> bool:
    """请求取消当前任务；带事件时只取消仍属于该事件的任务。"""
    async with _job_lock():
        if cancel_event is not None and not is_current_job(session_id, cancel_event):
            return False
        ev = _cancel_events.get(session_id)
        flag = _thread_flags.get(session_id)
        if ev is None and flag is None:
            return False
        if ev is not None:
            ev.set()
        if flag is not None:
            flag.set()
        kill_session_processes(session_id)
        return True


async def clear_job(session_id: str, cancel_event: asyncio.Event) -> bool:
    """只清理仍属于 ``cancel_event`` 的任务；过期清理返回 False。

    旧任务的延迟 ``finally`` 因此不会删除新任务的取消事件、线程标志或子进程
    登记。返回是否真的完成了清理。
    """
    async with _job_lock():
        if not is_current_job(session_id, cancel_event):
            return False

        def release(_=None):
            if is_current_job(session_id, cancel_event):
                if isinstance(cancel_event, JobEvent) and cancel_event.workspace_lock is not None:
                    cancel_event.workspace_lock.close()
                _cancel_events.pop(session_id, None)
                _thread_flags.pop(session_id, None)
                with _pid_lock:
                    _session_pids.pop(session_id, None)

        if isinstance(cancel_event, JobEvent) and cancel_event.workers:
            asyncio.gather(*cancel_event.workers, return_exceptions=True).add_done_callback(release)
            return False
        release()
        return True


def is_cancelled(cancel_event: Optional[asyncio.Event]) -> bool:
    return cancel_event is not None and cancel_event.is_set()


async def run_bound_executor(
    fn: Callable[[], Any],
    *,
    session_id: str | None,
    cancel_event: asyncio.Event | None,
    should_stop: Callable[[], Awaitable[bool]],
    poll_interval: float = 0.4,
) -> tuple[bool, Any]:
    """Run blocking work off-loop. Registered jobs retain their slot while a
    cancelled worker drains in the background. Unregistered callers wait for it.
    """
    flag = get_thread_cancel_flag(session_id, cancel_event) if session_id else None
    signalled = False

    def _signal_cancel() -> None:
        nonlocal signalled
        if signalled:
            return
        signalled = True
        if cancel_event is not None:
            cancel_event.set()
        if flag is not None:
            flag.set()
        if not isinstance(cancel_event, JobEvent) or is_current_job(session_id, cancel_event):
            kill_session_processes(session_id)

    if is_cancelled(cancel_event) or await should_stop():
        _signal_cancel()
        return True, None
    task = asyncio.create_task(asyncio.to_thread(fn))
    stop = asyncio.create_task(cancel_event.wait()) if cancel_event is not None else None

    async def _drain() -> BaseException | None:
        _signal_cancel()
        if isinstance(cancel_event, JobEvent):
            cancel_event.hold_until_done(task)
            return None
        while True:
            try:
                await asyncio.shield(task)
            except (asyncio.CancelledError, GeneratorExit):
                # 调用方被取消/关闭时仍要继续等底层线程真正退出；
                # 只有底层 future 自己已结束才读取其结果并收尾。
                if not task.done():
                    continue
                try:
                    task.result()
                except BaseException as exc:  # noqa: BLE001
                    return exc
                return None
            except BaseException as exc:  # noqa: BLE001 - 原样交回调用方判断
                return exc
            return None

    try:
        while True:
            if is_cancelled(cancel_event) or await should_stop():
                return True, await _drain()
            done, _ = await asyncio.wait(
                (task, stop) if stop else (task,), timeout=poll_interval,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if stop in done:
                return True, await _drain()
            if task in done:
                try:
                    result = task.result()
                except BaseException as exc:  # noqa: BLE001
                    if is_cancelled(cancel_event) or await should_stop():
                        return True, exc
                    raise
                if await should_stop():
                    # 计算刚结束但取消已到达：按取消处理，不把本次结果当成功。
                    _signal_cancel()
                    return True, None
                return False, result
    except (asyncio.CancelledError, GeneratorExit):
        await _drain()
        raise
    finally:
        if stop:
            stop.cancel()


def register_process(session_id: str | None, pid: int | None) -> None:
    if not session_id or not pid or pid <= 0:
        return
    with _pid_lock:
        flag = _thread_flags.get(session_id)
        if flag is None or not flag.is_set():
            _session_pids.setdefault(session_id, set()).add(int(pid))
            return
    # Cancellation may have arrived between spawning and registering this child.
    kill_process_group(pid)


def unregister_process(session_id: str | None, pid: int | None) -> None:
    if not session_id or not pid:
        return
    with _pid_lock:
        pids = _session_pids.get(session_id)
        if not pids:
            return
        pids.discard(int(pid))
        if not pids:
            _session_pids.pop(session_id, None)


def _kill_pid(pid: int, sig: signal.Signals) -> bool:
    """对单个 pid 发信号（优先进程组）。成功发出返回 True。"""
    try:
        os.killpg(pid, sig)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        try:
            os.kill(pid, sig)
            return True
        except Exception:
            return False
    except Exception:
        try:
            os.kill(pid, sig)
            return True
        except Exception:
            return False


def kill_process_group(pid: int, *, force: bool = False) -> bool:
    term_ok = _kill_pid(pid, signal.SIGKILL if force else signal.SIGTERM)
    # 由持有进程句柄的执行器等待退出，并在超时后升级为强制停止。
    return term_ok


def kill_session_processes(session_id: str | None) -> int:
    """尽力杀掉该会话登记的子进程（含进程组）。返回尝试 kill 的数量。

    发出退出请求，子进程仍由启动它的执行器等待和回收。
    """
    if not session_id:
        return 0
    with _pid_lock:
        pids = list(_session_pids.get(session_id) or ())
        _session_pids.pop(session_id, None)
    killed = 0
    for pid in pids:
        if kill_process_group(pid):
            killed += 1
    return killed


class SessionStreamHub:
    """In-memory event replay hub so long jobs keep running across client disconnects."""

    def __init__(self, session_id: str, cancel_event: asyncio.Event, *, action: str) -> None:
        self.session_id = session_id
        self.cancel_event = cancel_event
        self.action = action
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.task: asyncio.Task | None = None
        self._subscribers: set[asyncio.Event] = set()

    def _notify(self) -> None:
        for waiter in list(self._subscribers):
            waiter.set()

    def publish(self, payload: dict[str, Any]) -> None:
        self.events.append(dict(payload))
        self._notify()

    def finish(self) -> None:
        self.done = True
        self._notify()

    async def subscribe(self, request=None, *, keepalive_seconds: float | None = None):
        waiter = asyncio.Event()
        self._subscribers.add(waiter)
        cursor = 0
        loop = asyncio.get_running_loop()
        last_emit = loop.time()
        try:
            while True:
                while cursor < len(self.events):
                    payload = self.events[cursor]
                    cursor += 1
                    last_emit = loop.time()
                    yield payload
                if self.done:
                    return
                if request is not None:
                    try:
                        if await request.is_disconnected():
                            return
                    except Exception:
                        pass
                waiter.clear()
                if cursor < len(self.events) or self.done:
                    continue
                try:
                    await asyncio.wait_for(waiter.wait(), timeout=1.0)
                except asyncio.TimeoutError:
                    if (
                        keepalive_seconds is not None
                        and keepalive_seconds > 0
                        and (loop.time() - last_emit) >= keepalive_seconds
                    ):
                        last_emit = loop.time()
                        yield None
                    continue
        finally:
            self._subscribers.discard(waiter)


_live_streams: Dict[str, SessionStreamHub] = {}


def attach_stream_hub(
    session_id: str, cancel_event: asyncio.Event, *, action: str
) -> SessionStreamHub:
    hub = SessionStreamHub(session_id, cancel_event, action=action)
    _live_streams[session_id] = hub
    return hub


def get_live_stream(session_id: str) -> SessionStreamHub | None:
    return _live_streams.get(session_id)


def has_live_stream(session_id: str) -> bool:
    hub = _live_streams.get(session_id)
    return hub is not None and not hub.done


def detach_stream_hub(session_id: str, hub: SessionStreamHub) -> None:
    if _live_streams.get(session_id) is hub:
        _live_streams.pop(session_id, None)
