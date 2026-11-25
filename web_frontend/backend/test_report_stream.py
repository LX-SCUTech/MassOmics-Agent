"""Report regeneration must finish visibly and retain failures in chat history."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from web_frontend.backend import agent_jobs, webapp, workflow
from web_frontend.backend.agent_c import session_chat
from web_frontend.backend.web_llm import get_llm_override


@pytest.fixture
def session(monkeypatch):
    state = {"id": "report-stream", "workflow_status": "COMPLETED"}
    messages = []
    monkeypatch.setattr(webapp, "db_get_session", lambda _: state)
    monkeypatch.setattr(webapp, "db_set_workflow", lambda _, status, **kw: state.update(workflow_status=status))
    monkeypatch.setattr(webapp, "db_append_message", lambda _, role, text: messages.append((role, text)) or "now")
    monkeypatch.setattr(webapp, "resolve_storage_slug", lambda _: state["id"])
    monkeypatch.setattr(webapp, "_session_plot_goal", lambda _: "比较实验组与对照组")
    monkeypatch.setattr(webapp, "_session_report_goal", lambda _: "比较实验组与对照组")
    return state, messages


def collect_report(state, action="report"):
    async def collect():
        req = webapp.ChatStreamRequest(session_id=state["id"], user_message="重新生成报告", model="report-model")
        request = SimpleNamespace(is_disconnected=AsyncMock(return_value=False))
        return [json.loads(p.removeprefix("data: ")) async for p in
                webapp._stream_orchestrated_sse_async(req, request, action=action)]
    return asyncio.run(collect())


def test_regenerate_report_uses_results_without_analysis_metadata_gate(monkeypatch, session):
    state, messages = session
    assert workflow.route_chat_action("COMPLETED", "重新生成报告", has_result_figures=True) == "report"
    metadata_check = Mock(side_effect=ValueError("样本分组尚未确认"))
    monkeypatch.setattr(webapp, "_analysis_metadata_state", metadata_check)

    def report(**kwargs):
        assert kwargs["user_message"] == "重新生成报告"
        assert get_llm_override()["model"] == "report-model"
        yield {"delta": "报告已重新生成"}
        yield {"agent_c_report": {"report_rel": "agent_c_output/final_report.md",
                                  "view_url": "/api/sessions/report-stream/agent-c/report"}}

    monkeypatch.setattr(session_chat, "stream_session_agent_c", report)
    packets = collect_report(state)
    assert any(p.get("delta") for p in packets[:-1])
    assert packets[-1]["finished"] and packets[-1]["workflow_status"] == "COMPLETED"
    assert packets[-1]["agent_c_report"]["report_rel"].endswith("final_report.md")
    assert "报告已重新生成" in messages[-1][1]
    metadata_check.assert_not_called()
    assert not agent_jobs.has_active_job(state["id"])
    assert not get_llm_override()


@pytest.mark.parametrize("action", ["plan", "execute"])
def test_metadata_validation_message_is_persisted_and_has_terminal_event(monkeypatch, session, action):
    state, messages = session

    def unconfirmed(*args):
        raise ValueError("样本分组尚未确认")

    monkeypatch.setattr(webapp, "_analysis_metadata_state", unconfirmed)
    packets = collect_report(state, action)
    assert packets[0]["delta"] == "样本分组尚未确认"
    assert packets[-1]["done"] and packets[-1]["input_required"] == "metadata"
    assert not packets[-1]["finished"]
    assert messages == [("assistant", "样本分组尚未确认")]
    assert not agent_jobs.has_active_job(state["id"])


@pytest.mark.parametrize("failure", ["error_event", "exception", "empty"])
def test_report_failures_are_visible_persisted_and_never_marked_completed(monkeypatch, session, failure):
    state, messages = session

    def report(**kwargs):
        if failure == "exception":
            raise RuntimeError("结果目录不可读")
        if failure == "error_event":
            yield {"error": "报告生成失败"}

    monkeypatch.setattr(session_chat, "stream_session_agent_c", report)
    packets = collect_report(state)
    assert packets[-1]["done"] and packets[-1]["error"]
    assert not packets[-1]["finished"]
    assert state["workflow_status"] == packets[-1]["workflow_status"] == "FAILED"
    assert packets[-1]["error"] in messages[-1][1]
    assert not agent_jobs.has_active_job(state["id"])


def test_unexpected_setup_error_is_persisted_with_terminal_event(monkeypatch, session):
    state, messages = session

    def broken(*args):
        raise OSError("元数据文件无法读取")

    monkeypatch.setattr(webapp, "_analysis_metadata_state", broken)
    packets = collect_report(state, "plan")
    assert packets[-1]["done"] and not packets[-1]["finished"]
    assert packets[-1]["workflow_status"] == "FAILED"
    assert "元数据文件无法读取" in messages[-1][1]
    assert not agent_jobs.has_active_job(state["id"])


def test_report_without_result_data_explains_what_is_missing(tmp_path):
    events = list(session_chat.stream_session_agent_c(
        project_root=tmp_path, session_id="empty-report", storage_slug="empty-report",
        user_message="重新生成报告", intent="c_report",
    ))
    assert "未找到可用于生成报告的分析结果" in events[-1]["error"]
    assert not any("这条消息属于" in event.get("delta", "") for event in events)


def test_frontend_consumes_text_and_completion_from_the_same_sse_event():
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the browser SSE parser")
    app_js = Path(__file__).resolve().parents[1] / "static" / "app.js"
    script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert').strict;
const {TextDecoder, TextEncoder} = require('util');
const source = fs.readFileSync(process.argv[1], 'utf8');
const start = source.indexOf('async function consumeSseStream(');
const end = source.indexOf('\nasync function streamChat(', start);
const context = {TextDecoder, t: key => key};
vm.createContext(context);
vm.runInContext(source.slice(start, end), context);
async function parse(body, complete = true) {
    const bytes = new TextEncoder().encode(body), events = [];
    let index = 0;
    const reader = {
        async read() {
            if (index >= bytes.length) return {done: true};
            const value = bytes.slice(index, index + 3);
            index += 3;
            return {value, done: false};
        },
        releaseLock() {},
    };
    const promise = context.consumeSseStream({body: {getReader: () => reader}},
        delta => events.push(['delta', delta]), payload => events.push(['done', payload]),
        error => events.push(['error', error]));
    if (complete) await promise;
    else await assert.rejects(promise, /err.streamInterrupted/);
    return events;
}
(async () => {
    let events = await parse('data: {"delta":"分组尚未确认","done":true,"input_required":"metadata"}\r\n\r\n');
    assert.equal(events[0][1], '分组尚未确认');
    assert.equal(events[1][1].input_required, 'metadata');
    events = await parse('data: {"delta":"报告生成中"}\n\ndata: {"done":true}');
    assert.equal(events.length, 2);
    assert.equal(events[1][0], 'done');
    await parse('', false);
    await parse('data: {"delta":"部分内容"}\n\n', false);
})().catch(error => { console.error(error); process.exitCode = 1; });
'''
    subprocess.run([node, "-e", script, str(app_js)], check=True, timeout=15)
