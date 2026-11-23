# 外围目录整理与零散文件盘点

日期：2026-09-10。范围：文档导航、外围文件归类、直接引用更新及零散文件盘点。

## 本轮结论

- 迁移 15 个文件：11 个外围脚本、4 份指南；根目录普通文件从 33 个减少到 18 个。
- 不搬动核心包、正式或兼容入口、测试数据、运行数据、备份、数据库和 R 库。
- 不删除文件，不执行集成、安装、修补或专项分析脚本，不读取 `.env`、历史结果或日志正文。
- 更新了批量实验脚本的调用路径、Web 简化入口的提示路径，以及已迁移文档中的脚本路径。
- 一次性集成资料明确标记为参考，不作为当前安装手册；原方案中的危险操作仍需单独确认。

## 实际迁移

下表源路径均原位于项目根目录；详细文件摘要及权限见
[迁移清单](../../temporary_script/organization/relocation_manifest.json)。

| 原文件 | 新位置 | 判断 |
|---|---|---|
| `install_web_deps.sh` | `scripts/setup/install_web_deps.sh` | 可重复使用的依赖安装命令；未运行 |
| `setup_test_env.sh` | `temporary_script/migration/setup_test_env.sh` | 一次性环境初始化，会创建配置；非日常维护命令 |
| `integrate_files.sh` | `temporary_script/migration/integrate_files.sh` | 从相邻项目复制文件，会覆盖源码 |
| `adapt_config.py` | `temporary_script/migration/adapt_config.py` | 配置适配及写入操作，需单独确认 |
| `fix_imports.py` | `temporary_script/migration/fix_imports.py` | 一次性导入修补 |
| `batch_fix_imports.py` | `temporary_script/migration/batch_fix_imports.py` | 一次性批量导入修补 |
| `test_full_pipeline.sh` | `temporary_script/experiments/duyun_pipeline/test_full_pipeline.sh` | 指定数据及论文方法的真实实验，非通用回归测试 |
| `batch_test.sh` | `temporary_script/experiments/duyun_pipeline/batch_test.sh` | 重复调用上述专项实验；从项目根目录运行 |
| `generate_plots.py` | `temporary_script/experiments/plots/generate_plots.py` | 固定运行目录的作图脚本，不判断旧结果有效性 |
| `generate_plots_fixed.py` | `temporary_script/experiments/plots/generate_plots_fixed.py` | 另一版专项作图脚本，保留而不合并 |
| `create_skill_index.py` | `temporary_script/experiments/skill_index/create_skill_index.py` | 单个 Skill 的索引实验，从项目根目录运行 |
| `CONFIG_ADAPTATION_GUIDE.md` | `docs/maintenance/integration/CONFIG_ADAPTATION_GUIDE.md` | 集成参考，增加风险提示 |
| `INTEGRATION_GUIDE.md` | `docs/maintenance/integration/INTEGRATION_GUIDE.md` | 集成参考，增加风险提示 |
| `TEST_README.md` | `docs/testing/TEST_README.md` | 都匀毛尖专项实验说明 |
| `WEB_USAGE_GUIDE.md` | `docs/guides/WEB_USAGE_GUIDE.md` | Web 论文方法场景说明，不代表功能已验收 |

## 零散测试和数据

### 正式测试与包内测试

- `tests/`：74 个 `test_*.py` 文件，当前 pytest 默认发现目录。
- `agent_c/tests/test_agent_c.py`：1 个包内测试文件。
- `web_frontend/backend/`：24 个测试文件，其中 8 个位于内嵌的 `agent_c/` 下。
- 后两处合计 25 个文件不在当前 `testpaths = ["tests"]` 起始发现范围内；本轮只记录，不搬迁或扩大运行范围。

Web 顶层测试涉及 ABC 衔接、路由、工作流、运行平台、绘图契约、文献检索、图形蓝图等；
嵌套测试涉及 Agent C CLI、PDF、报告及论文复现。逐项路径见 [文件清单](loose-files.tsv)。

### `test_py/` 不是测试脚本目录

本次盘点发现其中只有 8 份 CSV 数据和 2 份 `SOURCE.txt`，没有 Python 测试脚本：

- `StatisticalAnalysis/in/synthetic/`：3 份统计分析合成数据。
- `EnrichmentAnalysis/in/synthetic/`：3 份富集分析合成数据。
- `EnrichmentAnalysis/in/real/run_20260723_165533/`：1 份 CSV 与来源说明。
- `EnrichmentAnalysis/in/real/run_20260803_150748/`：1 份 CSV 与来源说明。

当前测试源码引用了 `test_py/` 下的数据路径，因此不能按“旧测试目录”整体归档。
本轮不读取数据和来源说明正文，不判断历史数据是否有效。

### 已有临时源码：11 个，原位保留

| 位置 | 文件 | 处理意见 |
|---|---|---|
| `temporary_script/` | `plan_only_run.py`、`plan_save_run.py` | 指定数据的规划探针，后续可考虑归入专项实验；暂不搬动 |
| `temporary_script/` | `paper_method_extractor_V4.py`、`rag_evaluate.py` | 离线方法提取与检索评估；已有文档或兼容说明引用 |
| `temporary_script/rag_build/` | `build_database_from_V5.py`、`build_figure_catalog.py`、`build_image_vectors.py`、`rebuild_rag.py` | 离线知识构建，部分路径由现有测试引用 |
| `temporary_script/diagnose/` | `mixomics_script.R`、`mixomics_script3.R`、`mixomics_script_run.R` | 本地 R 诊断，依赖不同 R 库设置；不能直接按重复文件删除 |

额外发现：`plan_only_run.py` 按自身所在目录拼接 `skills`，实际指向不存在的
`temporary_script/skills/`；`plan_save_run.py` 则指向项目根目录的 `skills/`。
这是既有脚本的路径差异，本轮未修改，也不将其标记为可正常运行。

## 零散文本、备份和产物

### 文本清单

排除外部库、依赖、缓存和主要运行数据目录后，`temporary_script/` 内盘点出：

- 33 份 `.txt`：按名称包括输入检查、质量摘要、交接说明、运行日志等；不能都视为普通说明文档。
- 13 份 `.log`：包括根层的 `a_plan_run.log`、`a_plan_save.log`、`agent_c_run.log` 和 `e2e_trfp*.log`，以及专项实验日志。
- 3 份 `.md`：包含脚本导航和专项实验说明。

这些文件只记录路径与字节数，不阅读结果或日志正文，也不移动或删除。
`web_frontend/backend/agent_c/fixtures/` 下还有 1 份 `final_report.md`，属于测试夹具中的报告，保留原位。

### 9 个备份或旧源码候选

```text
plan/inspect_data.py.backup
plan/planner.py.backup
plan/planner.py.backup2
plan/planner.py.backup3
plan/planner.py.backup4
plan/planner_extension.py.backup3
plan/planner_extension_old.py
src/tool_catalog.json.backup4
skills/lcms-untargeted/duyun-maojian-lcms-fochx-2026/SKILL.md.backup
```

仅按名称标记候选，未读取备份内容，未认定可以删除。特别是 `_old.py` 仍属于源码文件，需要独立确认引用。

### 不应随外围整理移动的文件

- 根目录 `paper_method_extractor_V4.py`：当前是兼容常量模块，`tests/test_tool_catalog.py` 导入它，不是重复的网络爬取脚本。
- `run_version_check.py` 与 `doc/02/version_matrix.md`：前者直接指定后者的路径；只在文档导航中挂接，不移动生成文档。
- 根目录 `Rplots.pdf`、`scientific_plots/`：生成产物，本轮未打开。
- Web 根层和 `static/` 下的两套 JS/CSS：本轮不做去重。
- `web_frontend/backend/agent_c/` 还含一套 Agent C 实现；目录存在与测试分布已确认，是否可以与根层 `agent_c/` 合并尚未核验。

## 清单口径与验证

[零散文件清单](loose-files.tsv) 是本轮整理时的 218 条路径快照，不是整个项目文件总数。
它排除 `.env`、主要输入输出和资源目录、Python/R 依赖、缓存以及本轮核验工具；
盘点过程只读取文件名和元数据。新报告本身不在生成在先的快照中。

新增只读核验工具：`temporary_script/organization/verify_layout.py`。
检查 15 个迁移目标与源路径消失、文件摘要和权限、受保护入口及配置摘要、Python/Shell 语法、文档链接、调用路径和本地模块目标。
本地模块目标存在仅证明静态路径完整，不等于完整应用可运行。

运行方式：

```bash
python temporary_script/organization/verify_layout.py
```

不通过启动应用来验证搬迁，避免生成会话数据库、调用模型或读取旧结果。
本轮不扩大 pytest 默认发现范围，不安装依赖，不执行真实数据分析。

### 实际验证结果

- `python temporary_script/organization/verify_layout.py`：7 项检查全部通过。
- 额外运行 `PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider tests/test_tool_catalog.py tests/test_version_check.py -q`。
- 两项涉及真实工具注册表的兼容测试失败：`test_supported_mappings_match_live_registry_and_category` 和 `test_real_registry_matches_catalog`。
- 两项均在 `src/mcp_server/server.py:7` 导入时报 `ModuleNotFoundError: No module named 'mcp.server.fastmcp'`。本次使用 `/home/luxiang/anaconda/bin/python3`（Python 3.13.5）；该解释器不能提供所需模块。
- 本轮未修改上述注册表和 MCP 服务实现，也未安装依赖；因此只能报告静态目录核验通过，不能宣称完整业务回归或服务启动通过。

## 后续建议（尚未实施）

1. 优先确认包内 25 个测试的归属和依赖，再统一测试入口。
2. 备份、日志与历史实验目录由使用者确认保留策略，不能据文件名直接清理。
3. 单独处理多套 Web/Agent C 实现和静态资源，不与外围文件搬迁混在一起。

返回 [文档导航](../README.md) 或 [项目入口](../../README.md)。
