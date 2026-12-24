"""执行器使用的单个步骤。正式计划由 massomics_adapter 转换。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Stage:
    """每个执行单元对应一个明确工具，候选、依赖和原始路线模式保存在 extra。"""

    stage: str = ""
    mode: str = "standard"
    task: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    expected_output: str = ""
    quality_check: str = ""
    tool: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out = {**self.extra, "stage": self.stage, "mode": self.mode,
               "task": self.task, "parameters": self.parameters}
        for key in ("expected_output", "quality_check", "tool"):
            value = getattr(self, key)
            if value:
                out[key] = value
        return out
