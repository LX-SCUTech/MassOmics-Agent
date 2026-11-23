# 维护脚本

独立 Python 3.10 安装的固定版本约束：`setup/constraints-py310-20260911.txt`。
它不替代 pyproject.toml 的依赖声明；使用和验证说明见
[独立环境](../docs/maintenance/verified-environment.md)。

从项目根目录执行。正式业务入口 `main.py`、`run_web.py` 和执行入口 `run_executor.py` 仍在根目录；辅助入口、兼容模块和诊断脚本按下列用途分类。

| 命令 | 用途 | 运行影响 |
|---|---|---|
| `python scripts/compat/run_agent.py` | 旧 CLI 入口，委托根目录 `main.py` | 与主入口一样进入交互式 A → B → C，会按用户输入执行实际分析。 |
| `python scripts/compat/run_web_port8001.py` | 旧 Web 包装，默认端口 8001 | 委托 `run_web.py`，支持 `--host`、`--port`、`--check`。 |
| `python scripts/compat/run_web_simple.py` | 旧 Web 包装，默认端口 8000，保留启动前检查 | 同上；常规启动可直接使用根目录 `run_web.py`。 |
| `scripts/compat/paper_method_extractor_V4.py` | 旧工具目录测试所需的 `KEYWORDS` / `PIPELINE_STAGES` 兼容导出 | 不运行爬虫，不参与业务启动；Python 导入路径为 `scripts.compat.paper_method_extractor_V4`。 |
| `python scripts/diagnostics/run_version_check.py --help` | 查看版本检查选项 | `--help` 不探测工具；`--probe` 等选项会启动外部版本探测并默认更新 `doc/02/version_matrix.md`，`--no-write` 只禁止矩阵写入。 |
| `bash scripts/setup/install_web_deps.sh` | 按 `pyproject.toml` 安装项目及 `web` 依赖，随后执行 `pip check` 和基础预检 | 联网并修改所选 Python 环境；检查失败即停止，不启动服务。 |
| `python -m src.runtime_migration --destination PATH` | 预览运行数据迁移 | 默认只检查路径；加 `--apply` 才复制，执行前需停止写入者并确认，不删除源文件。 |

默认使用 `python`；可通过 `PYTHON=/path/to/venv/bin/python` 指定专用环境。
脚本不再依赖 `bc`，不另行维护包列表；pip 使用一次重试和 30 秒请求超时。
测试/静态检查工具通过 `test`/`dev` extras 单独安装。不要在共享研究环境中直接执行安装。

不要用 `temporary_script/migration/` 中的集成/适配脚本作为安装后的常规步骤。
它们可能覆盖现有代码或创建/修改配置，必须在明确确认影响后单独运行。

- [正式入口和目录导航](../README.md)
- [临时脚本用途索引](../temporary_script/README.md)
- [本轮整理报告](../docs/maintenance/organization-report.md)

## 目录

```text
scripts/
├── __init__.py
├── README.md
├── compat/       # 可选兼容入口与兼容常量
├── diagnostics/  # 环境和工具诊断，不参与启动
└── setup/        # 安装与依赖约束
```

`compat/` 和 `diagnostics/` 是可安装的 Python 子包；脚本按自身位置解析项目根目录，支持从其他工作目录用绝对路径执行。旧根目录辅助脚本已移动，不保留同名占位入口。
