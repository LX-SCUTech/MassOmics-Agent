# 存量文件处理清单

2026-09-11：仅按文件名、元数据和源码引用核验，不读取历史运行日志或产物正文。
用户确认后，已将下列 9 个备份/旧实现及 2 份非活动静态资源归档；未删除文件内容或覆盖文件。
归档根为 `temporary_script/archive/20260911-legacy/`，下表路径为原相对路径；归档内保持相同层级。

| 路径 | 处理结论 |
|---|---|
| `plan/planner.py.backup` | 已归档 |
| `plan/planner.py.backup2` | 已归档 |
| `plan/planner.py.backup3` | 已归档 |
| `plan/planner.py.backup4` | 已归档 |
| `plan/inspect_data.py.backup` | 已归档 |
| `plan/planner_extension.py.backup3` | 已归档 |
| `plan/planner_extension_old.py` | 已归档；静态搜索未发现正式引用，保留文件以便恢复 |
| `src/tool_catalog.json.backup4` | 已归档 |
| `skills/lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md.backup` | 已归档 |
| `web_frontend/app.js`、`web_frontend/styles.css` | 已归档；活动 static/ 文件不变 |
| `web_frontend/static/app.js`、`web_frontend/static/styles.css` | 当前页面资源，保留，不能按重复文件清理 |
| `run_agent.py`、`run_web_port8001.py`、`run_web_simple.py` | 兼容入口，明确保留，不当作死代码删除 |
| `temporary_script/migration/` | 一次性覆盖/修补脚本，保留警示，不作为常规安装步骤执行 |

对候选备份名、`planner_extension_old` 和旧静态路径，在 plan/src/agent_c/Web backend/scripts/
tests/tools 的 Python、Shell 源码中未找到直接引用。动态构造路径、仓外脚本或手工使用不在
此证明范围，不能据此自动删除。

移动前后逐项验证 SHA-256、字节数和权限；6 个受保护活动资源/启动入口的摘要不变。
清单见 [归档说明](../../temporary_script/archive/20260911-legacy/README.md)。可重复只读核验：
`python temporary_script/organization/verify_archive.py`。摘要是本轮归档快照，不是长期源码锁。

备份后缀、Web SQLite、运行输出和验证补充包已补忽略规则；这不代表 Git 曾经跟踪或取消跟踪。
本目录没有可用 Git 元数据，未进行 commit/push。

建议确认后归档到项目 `temporary_script/archive/`，同时保留原路径清单；本轮尚未建立或执行
真实归档。论文配方源文件同样保留，但独立 C/Web 配方加载现在要求显式 `MOA_REPRO_RECIPES_DIR`；
测试用例主动指定其配方目录，不再把打包的论文目标当作默认分析目标。
