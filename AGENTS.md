# outputspace 命名约定

继承上级 AGENTS.md 的沟通、授权、测试和安全规则。

- 编写、补充或修复测试时，不得改动项目正式代码。测试数据、替身和自测逻辑放在独立测试文件中。发现业务缺陷时单独记录，按业务修复授权处理。

- 新建 `outputspace/` 一级运行/测试/归档目录一律使用北京时间时间戳
  `YYYYMMDD_HHMMSS_ffffff`（最后六位为微秒），不添加类型、模型、任务名或 UUID。
- Python 代码调用 `src.run_directories.create_run_directory(output_root)`。
  外部 Agent 从项目根执行 `python -m src.run_directories` 获取新目录；如需指定输出根，
  使用 `--root PATH`。不得自行拼接名称或用 `exist_ok=True` 复用一次新运行。
- 每次运行的计划、回执、日志、摘要和工具结果放在分配的运行目录中。
  禁止为新任务在输出根另建 `plans/`、`receipts/`、`test_*`、`fixed*` 等目录。
- 内层工具目录和报告/数据文件保留各自格式，不要求改为时间戳。
- 外部子 Agent 执行正式程序时沿用程序自身分配的目录；只有独立实验或归档才手动调用分配器。
- 旧目录只读兼容，不在启动、检索或测试时自动改名。迁移旧目录需要核对引用和软链接。
