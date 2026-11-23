import asyncio
import json
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from web_frontend.backend import agent_jobs, webapp, workflow
from web_frontend.backend.agent_c import session_chat


async def wait_for_slot(session_id):
    while agent_jobs.has_active_job(session_id):
        await asyncio.sleep(0.01)


@pytest.mark.parametrize("action", ["execute", "report"])
def test_stop_during_report_releases_ui_before_blocked_next(monkeypatch, action):
    session_id = "cancel-report"
    session = {"workflow_status": "EXECUTING", "plan_locked_at": "locked"}
    monkeypatch.setattr(webapp, "db_get_session", lambda _: session)
    monkeypatch.setattr(webapp, "db_set_workflow", lambda _, status, **kw: session.update(workflow_status=status))
    monkeypatch.setattr(workflow, "session_has_locked_plan", lambda *_: True)
    monkeypatch.setattr(webapp, "db_append_message", lambda *_: "now")
    monkeypatch.setattr(webapp, "db_get_messages", lambda _: [])
    monkeypatch.setattr(webapp, "resolve_storage_slug", lambda _: session_id)
    monkeypatch.setattr(webapp, "_session_plot_goal", lambda _: "")
    monkeypatch.setattr(webapp, "_session_report_goal", lambda _: "")
    monkeypatch.setattr(webapp, "_analysis_metadata_state", lambda *_: None)
    monkeypatch.setattr(webapp, "_check_plan_metadata", lambda *_: None)

    if action == "execute":
        from web_frontend.backend import agent_runner

        async def successful_analysis(**kwargs):
            yield {"execute_done": True}

        monkeypatch.setattr(agent_runner, "stream_agent_pipeline", successful_analysis)

    async def scenario():
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        release = threading.Event()
        closed = threading.Event()

        def blocked_report(**kwargs):
            try:
                loop.call_soon_threadsafe(entered.set)
                release.wait(5)
                yield {"delta": "late result"}
            finally:
                closed.set()

        monkeypatch.setattr(session_chat, "stream_session_agent_c", blocked_report)
        request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False))
        req = webapp.ChatStreamRequest(session_id=session_id, user_message="写报告")
        stream = webapp._stream_orchestrated_sse_async(req, request, action=action)

        async def collect():
            return [json.loads(packet.removeprefix("data: ")) async for packet in stream]

        reader = asyncio.create_task(collect())
        try:
            await asyncio.wait_for(entered.wait(), 3)
            assert session["workflow_status"] == "REPORTING"
            response = await asyncio.wait_for(webapp.cancel_session_agent(session_id), 1)
            assert response["pending"]
            assert response["workflow_status"] == "AWAITING_APPROVAL"
            packets = await asyncio.wait_for(reader, 1)
            assert packets[-1]["cancelled"] and not packets[-1]["finished"]
            assert all(p.get("delta") != "late result" for p in packets)
            assert session["workflow_status"] == "AWAITING_APPROVAL"
            assert workflow.maybe_advance_workflow_for_outputs(session["workflow_status"], has_result_figures=True) is None
            assert not closed.is_set()
            with pytest.raises(agent_jobs.JobAlreadyActive):
                await agent_jobs.register_job(session_id)
        finally:
            release.set()

        await asyncio.wait_for(wait_for_slot(session_id), 1)
        assert closed.is_set()
        new_job = await agent_jobs.register_job(session_id)
        assert not new_job.is_set()
        await agent_jobs.clear_job(session_id, new_job)

    asyncio.run(scenario())


@pytest.mark.parametrize("disconnect", [False, True])
def test_cancel_registered_worker_while_it_is_still_running(disconnect):
    async def scenario():
        session = "cancel-worker"
        event = await agent_jobs.register_job(session)
        loop = asyncio.get_running_loop()
        entered, release = asyncio.Event(), threading.Event()

        def work():
            loop.call_soon_threadsafe(entered.set)
            release.wait(5)
            raise RuntimeError("late error")

        task = asyncio.create_task(agent_jobs.run_bound_executor(
            work, session_id=session, cancel_event=event,
            should_stop=AsyncMock(return_value=False), poll_interval=30,
        ))
        try:
            await asyncio.wait_for(entered.wait(), 1)
            if disconnect:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(task, 1)
            else:
                await agent_jobs.cancel_job(session)
                assert await asyncio.wait_for(task, 1) == (True, None)
            assert event.is_set()
            await agent_jobs.clear_job(session, event)
            assert agent_jobs.has_active_job(session)
        finally:
            release.set()
        await asyncio.wait_for(wait_for_slot(session), 1)

    asyncio.run(scenario())


def test_process_registered_after_cancel_is_signalled(monkeypatch):
    killed = []
    monkeypatch.setattr(agent_jobs, "kill_process_group", killed.append)

    async def scenario():
        session = "late-child"
        event = await agent_jobs.register_job(session)
        try:
            await agent_jobs.cancel_job(session, event)
            agent_jobs.register_process(session, 12345)
            assert killed == [12345]
        finally:
            await agent_jobs.clear_job(session, event)

    asyncio.run(scenario())
