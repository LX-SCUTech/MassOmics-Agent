"""从 workflows.json 的 tool_units 生成 tools/<tool>/SKILL.md。
用法: python -m plan.gen_skills
"""
import json
import os

KB = os.path.join(os.path.dirname(__file__), "..", "data", "kb", "workflows.json")
TOOLS_DIR = os.path.join(os.path.dirname(__file__), "..", "tools")


def esc(s):
    return str(s)


def param_to_md(p):
    name = p.get("name", "")
    d = p.get("default", "")
    desc = p.get("desc", "")
    return f"| {name} | {d} | {desc} |"


def gen_skill(tool_name, unit):
    role = unit.get("role", tool_name)
    ins = ", ".join(i.get("name", "") for i in unit.get("inputs", [])) or "-"
    outs = ", ".join(o.get("name", "") for o in unit.get("outputs", [])) or "-"
    params = "\n".join(param_to_md(p) for p in unit.get("params", [])) or "（无）"
    executor = unit.get("executor", f"python tools/{tool_name}.py")

    desc = (f"{role}。当工作流步骤需要使用 {tool_name} ({role}) 时使用本技能，"
            f"规划时用来把对应步骤绑定到该执行单元；Act 阶段调用本技能生成 "
            f"`{executor}` 并运行。")
    md = f"""---
name: {tool_name}
description: >
  {role}。规划阶段把对应工作流步骤绑定到“{tool_name}”执行单元；Act 阶段
  参考本技能生成可运行脚本（`{executor}`）。当计划/步骤中需要的工具是
  {tool_name}，或用它完成 {role} 这一步时激活本技能。
---

# {tool_name}

## 作用

{role}

## 输入 / 输出

- 输入：{ins}
- 输出：{outs}

## 关键参数

| 参数 | 默认 | 说明 |
|------|------|------|
{params}

## 执行模板

```python
# {executor}
# 1) 读取输入（见上方 inputs）
# 2) 按参数默认值执行
# 3) 写出 outputs
```

## 备注

- 环境检查：首次运行前确认依赖已安装。
- 具体参数应在 Act 阶段按数据特点与知识库检索结果覆盖默认值。
"""
    return md


def main():
    with open(KB, "r", encoding="utf-8") as f:
        workflows = json.load(f)
    count = 0
    for w in workflows:
        for tname, unit in w.get("tool_units", {}).items():
            d = os.path.join(TOOLS_DIR, tname)
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, "SKILL.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write(gen_skill(tname, unit))
            count += 1
    print(f"generated {count} SKILL.md under {TOOLS_DIR}")


if __name__ == "__main__":
    main()