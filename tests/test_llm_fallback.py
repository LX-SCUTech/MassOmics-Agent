"""M11 LLM 兜底匹配模块单元测试（T11.1~T11.6，FR-3.3 / D3）。

用 fake LLM 客户端注入响应，验证：
- 触发条件唯一（工具名解析失败才触发）
- 兜底返回过 M3 程序化校验
- 工具确定后不再调 LLM；正常路径 0 次 LLM
- 兜底审计记录落盘（executor llm_fallback_records）
"""

import asyncio
import json

import pytest

from src.plan_parser import Stage

_DEFAULT_RESP = '{"tool_call": {"name": "data_preprocessing_xcms", "arguments": {}}}'


class FakeLLM:
    """fake LLM 客户端：记录调用次数，返回可编程 JSON 文本。"""

    def __init__(self, responses=None, default=None):
        self.calls = 0
        self.responses = list(responses or [])
        self.default = default if default is not None else _DEFAULT_RESP

    def think(self, messages, temperature=0):
        self.calls += 1
        if self.responses:
            return self.responses.pop(0)
        return self.default


# —— 与 test_executor 同款 fake call_tool（tests 非包，本地复制避免跨文件导入）——
class _Result:
    def __init__(self, text: str, is_error: bool = False):
        from types import SimpleNamespace

        self.content = [SimpleNamespace(type="text", text=text)]
        self.isError = is_error


def _make_fake_call():
    state = {"n": 0, "last_args": {}}

    async def fake_call(tool_name: str, args: dict):
        import os

        state["n"] += 1
        state["last_args"] = dict(args)
        out_dir = str(args.get("output_dir", ""))
        os.makedirs(out_dir, exist_ok=True)
        p = os.path.join(out_dir, "result.csv")
        with open(p, "w", encoding="utf-8") as f:
            f.write("a,b\nx0,1\n")
        files = [{"path": "result.csv", "size_bytes": os.path.getsize(p), "is_empty": False,
                  "directory": out_dir}]
        return _Result(json.dumps({
            "tool": tool_name, "success": True, "files_created": files,
            "total_files": 1, "total_size_bytes": os.path.getsize(p),
            "csv_summaries": {"result.csv": {"columns": ["a", "b"], "column_count": 2, "row_count": 1}},
            "summary_contents": {}, "metrics": {}, "warnings": [], "errors": [],
        }))

    return fake_call, state


class FakePromptGenerator:
    """fake PromptGenerator：避免测试加载真实 RAG 检索器。"""

    def __init__(self):
        self.calls = 0

    def tool_match_prompt(self, task, expected_output, tools_info, history_summary=None,
                          metadata_csv=None, previous_stage_output_dir=None,
                          run_output_dir=None, stage_output_dirs=None):
        self.calls += 1
        return {"task": task, "tools": [t.name for t in tools_info]}


def _stage(task="任意无法解析的任务文本"):
    return Stage.from_dict({
        "stage": "S1",
        "mode": "standard",
        "task": task,
        "parameters": {},
        "expected_output": "feature_table.csv",
        "quality_check": "",
    })


def _matcher(fake_llm, fake_pg=None):
    from src.llm_fallback import LLMFallbackMatcher

    return LLMFallbackMatcher(
        llm_client=fake_llm,
        prompt_generator=fake_pg or FakePromptGenerator(),
        outputspace="/tmp/run",
    )


@pytest.fixture
def _extract_json():
    from src.llm_fallback import _extract_json

    return _extract_json


class TestJsonExtract:
    def test_plain_json(self, _extract_json):
        assert _extract_json('{"tool_call": {"name": "a"}}')["tool_call"]["name"] == "a"

    def test_trailing_text(self, _extract_json):
        assert _extract_json('Here: {"tool_call": {"name": "a"}} done')["tool_call"]["name"] == "a"

    def test_escaped_single_quote_repaired(self, _extract_json):
        raw = '{"tool_call": {"name": "a", "arguments": {"x": "it\\\'s"}}}'
        assert _extract_json(raw)["tool_call"]["arguments"]["x"] == "it's"

    def test_no_json_returns_empty(self, _extract_json):
        assert _extract_json("no json here") == {}
        assert _extract_json("") == {}


class TestMatch:
    def test_match_returns_tool_and_params(self):
        llm = FakeLLM(default='{"tool_call": {"name": "data_preprocessing_xcms", '
                              '"arguments": {"polarity": "positive"}}}')
        matcher = _matcher(llm)
        res = matcher.match(_stage(), [])
        assert res["tool_name"] == "data_preprocessing_xcms"
        assert res["parameters"] == {"polarity": "positive"}
        assert llm.calls == 1

    def test_match_flat_format_compat(self):
        # 兼容旧格式：顶层 name/arguments 而非 tool_call 包裹
        llm = FakeLLM(default='{"name": "data_preprocessing_xcms", "arguments": {}}')
        matcher = _matcher(llm)
        res = matcher.match(_stage(), [])
        assert res["tool_name"] == "data_preprocessing_xcms"

    def test_match_no_tool_name_returns_none(self):
        llm = FakeLLM(default='{"tool_call": {"arguments": {}}}')
        matcher = _matcher(llm)
        assert matcher.match(_stage(), []) is None

    def test_match_empty_response_none(self):
        llm = FakeLLM(default="")
        matcher = _matcher(llm)
        assert matcher.match(_stage(), []) is None

    def test_amatch_wraps_sync(self):
        llm = FakeLLM()
        matcher = _matcher(llm)
        res = asyncio.run(matcher.amatch(_stage(), []))
        assert res["tool_name"] == "data_preprocessing_xcms"

    def test_prompt_gets_stage_output_dirs(self):
        llm = FakeLLM()
        pg = FakePromptGenerator()
        matcher = _matcher(llm, pg)
        matcher.match(_stage(), [{"stage": "S0", "tool": "t", "output_dir": "/out/0"}])
        # 兜底只在需要时构建一次 prompt
        assert pg.calls == 1


class TestFallbackFlow:
    def test_executor_normal_path_zero_llm(self, tmp_path):
        # 正常路径（工具名可解析）→ 0 次 LLM 兜底（T11.4）
        from src.executor import RunConfig, execute_plan

        fake, state = _make_fake_call()
        llm = FakeLLM()
        st = Stage.from_dict({
            "stage": "S1",
            "task": "Use data_preprocessing_xcms to preprocess",
            "parameters": {},
            "expected_output": "feature_table.csv",
            "quality_check": "",
        })
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake, llm_fallback=_matcher(llm).match,
        ))
        assert res.stats["llm_fallback_calls"] == 0
        assert llm.calls == 0
        assert res.llm_fallback_records == []
        assert res.results[0].status == "success"

    def test_executor_fallback_audit_recorded(self, tmp_path):
        # 工具名无法解析 → 触发一次 LLM 兜底并记录审计（T11.5）
        from src.executor import RunConfig, execute_plan

        fake, state = _make_fake_call()
        llm = FakeLLM(default='{"tool_call": {"name": "data_preprocessing_xcms", '
                              '"arguments": {"polarity": "negative"}}}')
        st = _stage(task="用某种任意方法做峰检测")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake, llm_fallback=_matcher(llm).match,
        ))
        assert res.stats["llm_fallback_calls"] == 1
        assert llm.calls == 1  # 兜底仅触发一次
        assert len(res.llm_fallback_records) == 1
        rec = res.llm_fallback_records[0]
        assert rec["tool_name"] == "data_preprocessing_xcms"
        assert rec["parameters"] == {"polarity": "negative"}
        assert res.results[0].status == "success"

    def test_executor_fallback_unregistered_rejected(self, tmp_path):
        # 兜底返回未注册工具 → 仍被 M3 拦截跳过（T11.3）
        from src.executor import RunConfig, execute_plan

        fake, state = _make_fake_call()
        llm = FakeLLM(default='{"tool_call": {"name": "ghost_tool", "arguments": {}}}')
        st = _stage(task="用某种任意方法做峰检测")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake, llm_fallback=_matcher(llm).match,
        ))
        assert res.stats["llm_fallback_calls"] == 1
        assert res.results[0].status == "skipped"
        assert "未注册" in (res.results[0].skip_reason or "")

    def test_make_llm_fallback_factory(self, tmp_path):
        from src.executor import RunConfig, execute_plan
        from src.llm_fallback import make_llm_fallback

        fake, state = _make_fake_call()
        llm = FakeLLM(default='{"tool_call": {"name": "data_preprocessing_xcms", "arguments": {}}}')
        fb = make_llm_fallback(llm_client=llm, prompt_generator=FakePromptGenerator())
        st = _stage(task="做某种无法解析的工具匹配")
        res = asyncio.run(execute_plan(
            [st], config=RunConfig(run_output_dir=str(tmp_path / "run")),
            call_tool=fake, llm_fallback=fb,
        ))
        assert res.results[0].status == "success"
        assert res.stats["llm_fallback_calls"] == 1
