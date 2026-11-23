# 测试发现与运行

2026-10-19：[A 阶段规划恢复实施与验收](20261019-stage-a-planning-recovery-acceptance.md)。
MOA_test 定向回归 314 通过、1 未选中；真实 A-only 执行中，两版 main.py 全流程尚未验收。
可控规划失败现在允许并要求保存诊断目录，仍禁止写成功 memory/计划或启动 B/C。

2026-10-12：[LC-MS 科学可靠性修复验收](20261012-scientific-lcms-reliability-acceptance.md)，实施与验收进行中。真实预处理器/R、测量状态和报告契约已取得定向证据；两次最终入口和专家场景验收尚未完成。

2026-10-10：[自主 LC-MS 修复与验收](20261010-autonomous-lcms-repair-acceptance.md)，最终版本三次无报错完整流程通过独立检查，其中两次主要科学结论接近论文；保留 XCMS 氨基酸差距及未确证的具体化合物限制。

2026-10-09：[都匀毛尖完整入口测试](20261009-duyun-full-workflow-test.md)。`MOA_test` 实际运行约 7 分 42 秒，退出码 2；A 工具选择契约校验失败，B/C 未执行。

2026-09-25 科学反馈规划：[双次完整软件流程验收与论文比较](20260925-scientific-feedback-acceptance.md)。两次 `MOA_test` 主流程退出码 0、C/图册 ok；论文关键差异物及跨运行相似组稳定性未复现，整体科学验收未通过。

## 最新收尾结果（2026-09-11）

- 独立 Python 3.10 环境，关闭所有旧补充包：**1467 通过、0 失败、5 跳过、19 未选中**，
  64 项警告，200.14 秒；MOA_test + 补充包也得到相同通过/跳过数（205.96 秒）。
- 独立环境 `pip check` 无冲突，editable 安装离开项目目录仍可导入；真实 HTTP 检查通过。
- 类型注解/SQL 格式清理后的最终定向回归：170 通过、1 跳过、10 项警告（14.75 秒）；
  10 个新增/本轮验证模块通过 Ruff 和 mypy。未声称全仓历史代码的静态检查通过。
- 原 4 项失败已处理：恢复有来源校验的 62 张参数卡；样式测试匹配源码既定字号而不改绘图实现。
- 独立环境暴露路径收集工具依赖 torch 的问题，现延迟到真正生成 CLIP 向量时导入；
  回归显式屏蔽 torch，证明路径收集不依赖深度学习环境。
- 固定 5 项合成 R 测试通过，另有 2 项 R 运行时检查通过；未使用历史数据或模型 API。
- 运行位置实际移动、inputspace 保持不变，归档完成；下方“复制受阻”“4 项失败”等是前序快照。

复现命令及固定版本见 [独立环境](../maintenance/verified-environment.md)，
实际状态和仍未覆盖的业务边界见 [收尾计划](../plans/20260911-complete-organization.md)。

## 正式范围

`pyproject.toml` 同时发现 `tests/`、`agent_c/tests/`、`web_frontend/backend/`，最后一项递归覆盖
`web_frontend/backend/agent_c/`。文件保留在原位。使用 `--import-mode=importlib` 和根目录
`pythonpath`，避免两个 `test_agent_c.py` 模块名冲突，而不是通过重命名或跳过测试绕开。
`test_py/` 当前没有测试源文件，不列入空的发现目录。`temporary_script/` 不属于自动回归范围。

```bash
python -m pytest --collect-only
python -m pytest -m "not integration"
python -m pytest -m integration
python -m pytest tests/test_web_entrypoints.py tests/test_test_discovery.py tests/test_plotting_boundaries.py
```

无参数 `python -m pytest` 保持运行全部正式测试，包括集成测试。
原有 R、外部软件等集成标记保留；使用真实文献库的
`web_frontend/backend/test_literature_corpus.py::LiteratureCorpusTest::test_real_library_pca_and_volcano_hits`
补上 `integration` 标记，其有效命中断言与既有资源存在性检查均保留。
不将整个 Web/C 目录标成集成测试，不为已失败的业务断言新增 skip/xfail。

## 隔离与专项任务

根 `conftest.py` 在导入被测模块前阻止 `.env` 文件读取及 dotenv 自动加载，结束后恢复补丁。
拦截覆盖 `builtins.open`、`io.open` 和 `Path.open`，以兼容 Python 3.10 的 pathlib 实现。
隔离回归仅对临时目录下不存在的 `.env` 路径尝试读取，不再用真实配置文件验证拦截。
所有配置通过测试内 `monkeypatch.setenv` 等显式注入；已有进程环境变量不会被整体清空。
这不是完整的网络沙箱：未标记的旧测试仍可能有环境依赖，新增测试必须使用合成数据和临时目录。

实际 Web 启动会初始化配置的数据库；导入不建库，启动和会话读取不再迁移旧目录。
仍应使用临时配置验证，不要启动真实服务来探测运行环境。
隔离 HTTP 检查见 `temporary_script/organization/verify_web_http.py`；它不是默认回归的一部分，
使用具备完整 Web 依赖的 Python 执行。基础 `run_web.py --check` 不代替该检查。

`temporary_script/experiments/duyun_pipeline/` 是依赖真实输入和模型服务的专项实验，参见
[专项说明](TEST_README.md)。本轮没有重跑这些脚本，也未执行迁移、修补或安装脚本。

## 前序验证记录：归档阶段（2026-09-11）

可重复的受限离线入口：

```bash
/home/luxiang/anaconda/envs/MOA_test/bin/python temporary_script/validation/run_offline.py \
  -m 'not integration' --tb=short
```

该脚本只追加已有验证补充包，不安装依赖；每次使用全新项目内 basetemp。
拦截网络、真实运行目录访问和外部进程，仅放行当前测试新生成的 SIRIUS `--version` 桩。
不等价于完整系统沙箱；真实 R/模型/完整分析仍需单独验收。

新增行为证明包括共享路径优先级、旧数据库兼容、无导入建库、会话标题不搬目录、旧布局只读定位、
默认预览/拒绝覆盖/保留源的 SQLite 复制，以及上游失败时实际 RF 图仍可生成但报告状态必须失败。
Web HTTP 验证使用真实启动事件创建临时 SQLite，不再靠替换数据库连接掩盖启动副作用。

测试边界调整保持原有结果断言：SIMCA 多组测试模拟 R 返回 22，真实验证 Python 回退产物；
MCP 测试兼容函数和 `.fn` 包装，仍要求网络检索默认关闭；B 根路径断言改为本仓库并检查执行器。
没有新增 skip/xfail，也没有改动科学算法。

最终重点回归 **136 项全部通过**，覆盖当前新增及受影响边界，包括后来补充的兼容 Web 配置测试。
5 个新职责模块通过 mypy，最终真实 HTTP 冒烟通过；未执行或宣称全仓 Ruff 检查通过。

归档前一轮完整非集成回归为 **1455 通过、4 失败、5 跳过、19 未选中**
（64 项警告，204.26 秒）。四项剩余失败为：

- `test_baseline_raises_font_and_keeps_publication_defaults`：现有样式基线标题 14，旧测试要求大于 16。
- `test_catalog_keywords_inject_param_card`、`test_kpic_and_kpic2_still_hit`、
  `test_kpic_does_not_steal_openms_peakpicking`：缺少测试要求的 software-params 参数卡资源。

当时未改变字体设计、伪造参数卡或跳过失败；后续通过有来源的资源恢复和契约核对处理，见本页最新结果。
11 个已确认旧文件现已归档，归档后完整离线回归为 **1456 通过、4 失败、5 跳过、19 未选中**，
仍仅有上述 4 项失败，无新增失败项。收集复核为 1484 项，其中非集成选中 1465 项；
比归档前多出的 1 项是此前补充的兼容 Web 配置测试，不是归档新增的业务测试。
`verify_archive.py` 核验 11 个文件的摘要、大小、权限和 6 个受保护活动资源/入口通过；
归档后实际 HTTP 冒烟通过（本机临时端口 59349，活动资源、旧 URL 404、隔离 SQLite）。
11 份当前导航/维护文档的相对链接核验通过。
当时真实复制因空间不足及 87 个绝对符号链接未执行；用户后续改为保留 inputspace 的直接移动并已完成。当前状态见
[六项收尾计划](../plans/20260911-complete-organization.md)。

## 环境补齐进展（2026-09-11）

没有修改原 `MOA_test` 环境。一次限时、零重试的安装将 `statsmodels==0.14.4` 和
`patsy==1.0.1` 放入项目 `temporary_script/validation/deps_py310_20260911/`；
安装使用 `--only-binary=:all: --no-deps --target`，不升级已有科学计算包。
这两包及已有 pytest/fpdf2 的当前生效依赖均通过版本约束检查，原先缺包的 3 项
MetaboGroups 合成数据回归已独立通过。

补齐后的 `.[web,test,legacy-rag]` 离线安装解析通过；随后使用
`--no-index --no-deps --no-build-isolation --target temporary_script/validation/editable_py310_20260911 -e .`
完成实际 editable 构建和安装。离开项目目录到 `/tmp`，移除项目根目录的直接搜索路径后，
通过 `site.addsitedir` 激活该安装，成功导入 `agent_c.plan_adapter`、C 检索模块及 `run_web`，
基础 `--check` 通过，验证过程拦截 `.env` 读取。

运行时把两处补充包目录追加到 `sys.path`，而不是前置到 `PYTHONPATH`，避免覆盖
MOA_test 自己的 pip 26.0.1 / setuptools 82.0.1。当前仅验证此组合，不是干净重装；
`pip check` 仍报告原有 8 项冲突，没有发现这次补充包引入的新冲突，也没有擅自调整旧包。

后续测试使用项目 `temporary_script/validation/pytest_<随机标识>/` 下全新的 `--basetemp`。
该目录运行前不存在，测试产物保留，不复用已有目录；这样不触发 pytest 默认目录的历史轮换清理。
首次 3 项定向运行尚使用默认临时目录，pytest 自动清理旧测试目录时给出警告，之后已切换。
这些目录不是生产运行结果，不纳入正式测试发现。

9 月 11 日补齐环境后重新执行整轮非集成回归，结果为 **1422 通过、15 失败、5 跳过、
19 未选中**（58 项警告，188.69 秒）。相比 9 月 10 日的同范围结果，3 项 statsmodels
缺包失败已消除，没有新增失败测试。审计钩子继续阻止联网、真实运行目录访问和外部子进程；
只新增放行本轮补充依赖、editable 安装目录以及新生成的 basetemp。

剩余 15 项仍为：3 项子进程隔离限制，1 项上游执行状态字段、3 项外部复现配方契约、
1 项资源脚本导入副作用、1 项工具包装接口、1 项 Web 改图语法、2 项旧目录名称/字体预期、
3 项 Skill 匹配预期。未通过 skip/xfail、修改算法或降低断言消除这些失败。
本轮没有执行真实 R/SIRIUS/SIMCA、模型 API 或历史数据分析，也没有重新宣称 Web 全链路通过。

## 第一批验证记录（2026-09-10）

使用 `MOA_test` 的 Python 3.10.12 与原有科学计算依赖，通过进程级 `PYTHONPATH` 借用
已有验证层中的 pytest 9.1.1 / fpdf2 2.8.8。没有升级原环境；这不是干净重装的独立环境。

```bash
export PYTHONPATH=/data2/luxiang/temporary_script/moa_complete_contract_overlay_20260910/lib/python3.10/site-packages
export PYTHONDONTWRITEBYTECODE=1 PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 MPLBACKEND=Agg
/home/luxiang/anaconda/envs/MOA_test/bin/python -m pytest -p no:cacheprovider \
  tests/test_agent_c_rag.py tests/test_agent_c_plot_specs.py \
  tests/test_optional_rag_imports.py tests/test_plotting_boundaries.py \
  tests/test_plot_spec.py tests/test_plot_contract.py agent_c/tests \
  web_frontend/backend/test_plot_data_contract.py web_frontend/backend/test_paper_plot_grammar.py \
  web_frontend/backend/agent_c/test_report_insights.py web_frontend/backend/agent_c/test_pdf_export.py \
  web_frontend/backend/agent_c/test_figure_report.py web_frontend/backend/agent_c/test_report_view.py \
  tests/test_web_entrypoints.py tests/test_test_discovery.py --tb=short
```

- 修复后定向回归：165 通过，4 项弃用警告；包括真实临时 Chroma 分用途检索、RF PNG 和 PDF。
- `.env` 隔离回归在 Python 3.10.12 和 3.13.5 下各 14 项通过。
- 本轮最后复跑定向回归仍为 165 项通过；同一 MOA_test 解释器的隔离 HTTP 验证通过：
  随机本机端口、页面、活动 JS/CSS、旧资源 404、临时 SQLite，未执行真实会话迁移。
- 修复前曾有 153 通过、1 失败：Python 3.10 的 pathlib 绕过拦截，隔离测试读取了真实
  `.env`，未输出内容；已改为不存在的临时路径，并补齐 Path.open 拦截。
- 原 `MOA_test` 的 `pip check` 有 8 项冲突，涉及 blink、httplib2、LlamaIndex 托管索引、
  ms2deepscore、pydot、sentence-transformers、TensorFlow 和 tf-keras；没有擅自升级或卸载。
- 新环境完整安装此前因大包下载过慢中止，尚无干净重装成功证据。

扩大非集成回归最终为 **1419 通过、18 失败、5 跳过、19 未选中**（62 项警告）。
这次使用额外的 Python 审计钩子，阻止联网、外部子进程以及真实运行目录访问；
只放行 `temporary_script/rag_build/` 中 4 个经核实的脚本源码，不读取其运行数据。
保护覆盖本项目 inputspace/outputspace/workspace/data/scientific_plots/Web 数据/临时目录，
以及相邻 MOA、MOA_old、MOA_test、MOA_cyh、MOA_resources 项目；它不等同于系统级沙箱。

18 项失败分类如下，不能全部算作本轮引入的业务缺陷：

| 类别 | 数量 | 观察与处理 |
|---|---:|---|
| 环境缺包 | 3 | QC-RLSC 缺少 `statsmodels`；已补入核心依赖声明，未在原环境安装 |
| 子进程隔离限制 | 3 | 2 个 SIRIUS 合成版本探针、1 个 SIMCA 路径；只放行测试生成的 SIRIUS 脚本后，前两项独立通过，未启动真实 R/SIMCA |
| 上游执行状态字段 | 1 | inventory 缺少 `upstream_execution` |
| 外部复现配方契约 | 3 | 未设置外部目录仍加载存量配方、外部目录未生效、专用图型仍注册 |
| 资源脚本导入副作用 | 1 | 导入先创建目录，随后测试重复 mkdir；不是继续放宽防护就能解决 |
| 工具包装接口 | 1 | Mummichog 测试访问 `.fn`，实际对象为函数 |
| Web 改图语法 | 1 | `plot_edit_service.py:8` 的 future import 不在文件开头；页面冒烟不能覆盖该路径 |
| 旧目录名称与字体预期 | 2 | B 仓库名称、基础标题字号与断言不一致 |
| Skill 匹配预期 | 3 | 参数卡数量、KPIC 和 OpenMS 匹配未达到断言 |

补齐 `statsmodels>=0.14` 声明后的离线安装解析明确提示缺少该包，尚未通过。
补齐前的解析曾成功，但不能作为当前全部依赖已满足的证据。原环境保持不变，没有联网补包。
SIRIUS 的独立通过不改写上述整轮统计；本批定向回归仍单独报告。

本批实施与未完成项见 [C 契约与环境计划](../plans/20260910-fix-c-contracts-and-environment.md)。

## 第一批修复前的验证记录

2026-09-10，当前 Python 3.13 环境可收集正式测试，但缺少 `pymzml`、`llama_index`、
`mcp.server.fastmcp`、`fpdf` 等运行依赖。MOA Python 3.10 环境具备本次 HTTP 所需依赖，
但没有 pytest 和 fpdf；不能把两个环境的结果视为一个完整可用环境。

扩大范围后的首次非集成回归（当时真实文献库测试尚未补标记）结果为：1316 通过、74 失败、
17 错误、5 跳过、18 未选中。后续新增边界测试和补标记后的完整回归未重跑。
缺失依赖及 Web 的字体基线、旧 B 仓库名称、Skill 映射等断言失败仍需独立处理；详见
[运行边界整理](../maintenance/runtime-organization.md)。发现成功不等于全部回归通过。

最终配置可收集 1440 项测试，新增入口/发现/绘图边界的 72 项通过。
扩展定向回归为 102 通过、9 失败；失败来自原有 `test_agent_c_rag.py`（7 项）和
`test_agent_c_plot_specs.py`（2 项），使用原 prepend 导入模式独立运行仍失败。
现有文献共享适配尚有 CLI 契约缺口；不能仅凭共享对象相同或基础 PNG 可生成就认定兼容。

2026-10-08 自主选择与来源边界：[实施及验证报告](20261008-autonomous-tool-selection-implementation.md)。最终定向119通过、1个已确认ropls基线失败、2个integration未选中；不代表完整RAW业务或论文复现。

2026-10-09 自主选择代码收尾：[完整验收报告](20261009-autonomous-tool-selection-completion.md)。受影响合同411通过，最后数据/依赖65通过，退出码0；完整RAW与论文查验未执行。
