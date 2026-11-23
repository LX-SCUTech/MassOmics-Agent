"""M11 LLM 兜底匹配模块（FR-3.3 / D3）。

**唯一的 LLM 触发点**：当 M3（plan_validation）无法从方案确定工具名时，
用 RAG + `tool_match_prompt` 匹配工具与参数。兜底结果仍须过 M3 程序化校验
（由 executor 在 `execute_plan` 内完成）；QC、重试、失败处理均不调用 LLM（D4/D9）。

用法（agent / run_executor 集成）：
    from src.llm_fallback import LLMFallbackMatcher
    matcher = LLMFallbackMatcher(goal_description=..., outputspace=...,
                                 PERSIST_DIR=..., SOURCE_DIR=...,
                                 prompt_generator=existing_prompt_generator)
    # 传入 execute_plan 的 llm_fallback 参数：
    fb = matcher.match  # (stage, stage_output_dirs) -> {"tool_name","parameters"} | None
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

from src.llm_client import LLM_Client
from src.prompt import PromptGenerator
from src.tool_registry import get_tool_registry

logger = logging.getLogger(__name__)


def _build_tools_info(registry: dict[str, Any]) -> list[SimpleNamespace]:
    """注册表 dict → prompt 期望的工具对象列表（name/description/parameters）。"""
    return [
        SimpleNamespace(
            name=name,
            description=info.get("description", ""),
            parameters=info.get("params", {}),
        )
        for name, info in registry.items()
    ]


def _extract_json(response: str) -> dict[str, Any]:
    """提取响应中的 JSON 内容，自动修复 LLM 常见的格式错误。"""
    if not response:
        return {}
    start = response.find("{")
    end = response.rfind("}") + 1
    if start < 0 or end <= start:
        return {}
    json_str = response[start:end]
    try:
        return json.loads(json_str)
    except json.JSONDecodeError:
        try:
            return json.loads(json_str.replace("\\'", "'"))
        except json.JSONDecodeError:
            logger.warning("LLM 兜底 JSON 解析失败: %s", json_str[:200])
            return {}


class LLMFallbackMatcher:
    """LLM 兜底匹配器：用 tool_match_prompt + LLM 选工具与参数。

    线程/异步：`match` 为同步阻塞（LLM API 调用），executor 可接受同步返回；
    `amatch` 提供 asyncio 包装以便在事件循环中调用。
    """

    def __init__(
        self,
        llm_client: LLM_Client | None = None,
        goal_description: str = "",
        outputspace: str = "",
        PERSIST_DIR: str | None = None,
        SOURCE_DIR: str | None = None,
        similarity_top_k: int = 5,
        prompt_generator: PromptGenerator | None = None,
    ) -> None:
        self.llm_client = llm_client or LLM_Client()
        self._prompt_generator = prompt_generator
        self._pg_kwargs = {
            "goal_description": goal_description,
            "outputspace": outputspace,
            "PERSIST_DIR": PERSIST_DIR,
            "SOURCE_DIR": SOURCE_DIR,
            "similarity_top_k": similarity_top_k,
        }

    @property
    def prompt_generator(self) -> PromptGenerator:
        """懒加载 PromptGenerator（RAG 检索器较重，首次命中才初始化）。"""
        if self._prompt_generator is None:
            self._prompt_generator = PromptGenerator(**self._pg_kwargs)
        return self._prompt_generator

    def _build_prompt(self, stage: Any, stage_output_dirs: list[dict[str, Any]]) -> str:
        reg = get_tool_registry()
        previous_stage_output_dir = None
        for entry in stage_output_dirs:
            previous_stage_output_dir = entry.get("output_dir")
        metadata_csv = (getattr(stage, "parameters", None) or {}).get("metadata_csv")
        prompt = self.prompt_generator.tool_match_prompt(
            task=getattr(stage, "task", ""),
            expected_output=getattr(stage, "expected_output", ""),
            tools_info=_build_tools_info(reg),
            history_summary=None,
            metadata_csv=metadata_csv,
            previous_stage_output_dir=previous_stage_output_dir,
            run_output_dir=self._pg_kwargs["outputspace"],
            stage_output_dirs=stage_output_dirs,
        )
        return str(prompt)

    def match(self, stage: Any, stage_output_dirs: list[dict[str, Any]]) -> dict[str, Any] | None:
        """LLM 工具匹配：返回 {"tool_name", "parameters"}；失败返回 None。

        Args:
            stage: M2 阶段对象（含 task / expected_output / parameters）；
            stage_output_dirs: 已成功阶段的结构化输出路径表（跨阶段路径锚定）。

        Returns:
            {"tool_name": str, "parameters": dict} 或 None（解析失败/无工具名）。
        """
        prompt_text = self._build_prompt(stage, stage_output_dirs)
        resp = self.llm_client.think([{"role": "user", "content": prompt_text}])
        if not resp:
            logger.warning("LLM 兜底无响应")
            return None
        data = _extract_json(resp)
        if "tool_call" not in data and "name" in data:
            data = {"tool_call": data}
        tc = data.get("tool_call") or {}
        if not isinstance(tc, dict):
            return None
        name = tc.get("name")
        if not name:
            logger.warning("LLM 兜底未返回工具名")
            return None
        return {
            "tool_name": str(name),
            "parameters": dict(tc.get("arguments") or {}),
        }

    async def amatch(self, stage: Any, stage_output_dirs: list[dict[str, Any]]) -> dict[str, Any] | None:
        """asyncio 包装：在事件循环中执行 match（经线程池避免阻塞）。"""
        import asyncio

        return await asyncio.to_thread(self.match, stage, stage_output_dirs)


def make_llm_fallback(
    llm_client: LLM_Client | None = None,
    goal_description: str = "",
    outputspace: str = "",
    PERSIST_DIR: str | None = None,
    SOURCE_DIR: str | None = None,
    similarity_top_k: int = 5,
    prompt_generator: PromptGenerator | None = None,
) -> Callable[..., Any]:
    """便捷工厂：返回可直接传入 `execute_plan(llm_fallback=...)` 的闭包。

    闭包签名 (stage, stage_output_dirs) -> dict | None，同步执行。
    """
    matcher = LLMFallbackMatcher(
        llm_client=llm_client,
        goal_description=goal_description,
        outputspace=outputspace,
        PERSIST_DIR=PERSIST_DIR,
        SOURCE_DIR=SOURCE_DIR,
        similarity_top_k=similarity_top_k,
        prompt_generator=prompt_generator,
    )
    return matcher.match
