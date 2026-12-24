"""Agent A 对外说明。"""


def contract_document():
    return {
        "role": "规划分析路线并保留用户原话",
        "module": "plan",
        "input": ["用户分析目标、原始作图要求、数据描述及可用数据概况"],
        "output": ["待确认的轻量计划，包含步骤、依赖、候选工具、比较范围和用户要求"],
        "must_not": ["代替 B 执行分析或指定具体工具参数和文件路径", "编排报告"],
        "python": "from plan.planner import Planner",
    }
