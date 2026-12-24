# 维护脚本

独立 Python 3.10 安装的固定版本约束：`setup/constraints-py310-20260911.txt`。
它不替代 pyproject.toml 的依赖声明；使用和验证说明见
[独立环境](../docs/maintenance/verified-environment.md)。

正式入口为项目根目录的 `main.py`、`run_web.py` 和 `run_executor.py`。网页通过后端的 `mcp_inventory.py` 和 `mcp_capabilities.py` 查询工具与依赖。

| 命令 | 用途 | 运行影响 |
|---|---|---|
| `python scripts/compat/run_web_port8001.py` | 旧 Web 包装，默认端口 8001 | 委托 `run_web.py`，支持 `--host`、`--port`、`--check`。 |
| `python scripts/compat/run_web_simple.py` | 旧 Web 包装，默认端口 8000，保留启动前检查 | 同上；常规启动可直接使用根目录 `run_web.py`。 |
| `bash scripts/setup/install_web_deps.sh` | 安装项目、网页依赖 `web` 和图片审核依赖 `quality-gates`，随后执行 `pip check` 和基础预检 | 联网并修改所选 Python 环境。检查失败即停止，不启动服务。 |

默认使用 `python`；可通过 `PYTHON=/path/to/venv/bin/python` 指定专用环境。
脚本不再依赖 `bc`，不另行维护包列表；pip 使用一次重试和 30 秒请求超时。
测试/静态检查工具通过 `test`/`dev` extras 单独安装。不要在共享研究环境中直接执行安装。

- [正式入口和目录导航](../README.md)
- [本轮整理报告](../docs/maintenance/organization-report.md)

## 目录

```text
scripts/
├── __init__.py
├── README.md
├── compat/       # 可选网页启动入口
└── setup/        # 安装与依赖约束
```

`compat/` 是可安装的 Python 子包。网页兼容入口按自身位置解析项目根目录。
