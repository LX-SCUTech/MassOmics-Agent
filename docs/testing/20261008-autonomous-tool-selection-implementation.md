# 自主工具选择与知识边界实施记录

日期：2026-10-08。核心实现已落地，定向合同验证通过；完整科学分析与论文复现未验证。

## 实施阶段

| 阶段 | 实际完成 | 限制 |
|---|---|---|
| P1 默认路由与决策记录 | 移除阶段默认工具、统计 mixOmics 回退和统计比较首项选中；类型修复保留 A 的可行选择，多可行替代 unresolved；新计划结构化决策、冲突拒绝、stale 保留；新计划执行器不自动补转换工具 | 科学理由仍由 A 提供，程序不声称证明自然语言论证为真 |
| P2 来源边界 | RAG/Skills/templates/direct retrieval 统一依赖独立 manifest 的来源路径及正文 SHA256；自声明标签/审核不能准入；legacy 兼容；新增通用决策 Skill；9 条核验知识及新索引发布 | MZmine 外部科学文档返回 404，只核验了本地适配器能力；ropls 在线页面 403，使用本地官方包说明；知识集是首批覆盖，并非完整方法综述 |
| P3 数据事实与候选比较 | mzML CV 的 MS 层级、profile/centroid、极性；metadata 显式角色、重复、批次、顺序；文件名不产生分组/平台事实；质量字段支持明确工具指标，否则 unavailable；保留已有缺失/QC RSD/blank 诊断；硬类型图筛选与 A 比较分工 | vendor/平台和部分色谱质量事实仍可能 unavailable；所有后端依赖和运行条件的全面预检没有新增统一探测器，仍依靠现有 registry、合同及实际工具依赖检查 |
| P4 有限试处理 | comparison/staged 适配；最多2候选各1次；默认1800秒、调整须事前记录；真实 metadata 子集、QC/blank/生物组及批次/顺序覆盖审计；隔离输出、禁用正式 manifest 发布；超时/取消/不确定状态、运行摘要和 replan 证据传递；新增 `collect_trial_quality` 观测模块及运行能力阻断 | 质量度量只消费已有实际指标，缺峰形/对齐等证据时不会产生假值；试处理工具在独立进程组运行，取消/超时会终止候选及后代；正式全量处理必须重新建立产物 |
| P5 商业软件替代 | SIMCA replacement 完整字段检查、commercial_software=false、真实 R/ropls 或显式 Python 近似后端、运行参数与方法差异；实际 backend 与计划不同时标 stale | 未重跑真实 R/ropls 拟合或商业 SIMCA；P5-T2 运行后论文查验按授权范围延后 |

## 实际修改文件

| 文件 | 作用 |
|---|---|
| `plan/schema.py` | 可选 tool_decisions、trial 和 tool_selection_version，旧计划默认版本0 |
| `plan/tool_decisions.py` | 补机械字段；空科学理由保持 unresolved；身份、MCP、backend、参数、引用及 fingerprint 检查；换工具 stale；SIMCA 声明核验 |
| `plan/validate_tools.py` | 去默认路由，统计工具不按偏好排序，比较不自动选首项；空工具/冲突受控失败，修复记录 stale |
| `plan/type_repair.py` | 硬输入/下游合同筛选，保留合法选择；多候选交 A，不按 preferences 首项决定 |
| `plan/planner.py` | A 比较和结构化记录提示；新计划版本及字段补全；直接 Skill 加载遵守知识策略；trial 诊断进入重规划与决策记录 |
| `plan/corpus.py` | 条目内容分类，应用/复现/混合/未知内容隔离 |
| `plan/source_review.py` | 独立核验 manifest 的 source_path+正文 SHA256 准入；缺失/损坏/重复/变化 fail closed |
| `plan/retrieval.py` | DOI 身份与准入分开，索引正文指纹复核，generic_only 核验门控；结果携带 content_hash |
| `plan/knowledge.py` | Skill、template、可替换检索器和 direct retrieval 二次过滤，审计实际来源 |
| `plan/skill_loader.py` | direct Skill 加载/工具声明增加可选 knowledge_policy，默认 legacy 保持兼容 |
| `plan/build_curated_rag.py` | 存核验状态/原始来源/审核信息、证据类别计数与指纹索引；不覆盖旧索引 |
| `plan/inspect_data.py` | CV 观测与 metadata 事实；去文件名分组、普通目录平台猜测和推荐软件路由 |
| `plan/diagnostic.py` | 补质量指标 unavailable/明确测量接口，trial_evidence 纳入诊断 |
| `plan/trial.py` | 预算/状态控制；真实 metadata 代表性子集和完整进样记录审计；trial 正式绑定永远false |
| `src/massomics_adapter.py` | 执行前决策一致性核验、trial 配置/候选/预算/未解问题约束及 Stage.extra 接线，阻止 trial 正式发布 |
| `src/executor.py` | 候选隔离、每候选一次、剩余预算 asyncio.wait_for、取消、trial 输出下游拒绝、RunResult.trials；新计划无自动转换路由；trial MCP 调用进入独立进程组 |
| `plan/trial_quality.py`、`tests/test_autonomous_trial_quality.py` | 从当前候选声明产物观察11类质量事实；缺列/角色/样本不足返回 unavailable；不以特征数排序；谱库可用性仅接受真实 library audit |
| `plan/runtime_capabilities.py`、`tests/test_autonomous_runtime_capabilities.py` | 观察二进制、R包说明、Python依赖和MZmine用户文件；缺失 unavailable、未知 unknown，不宣称执行成功 |
| `src/tool_catalog.py` | 兼容可选 backend/commercial_software/limitations 字段 |
| `src/tool_catalog.json` | SIMCA 的真实后端与非商业身份/限制 |
| `src/prompt.py` | 去 Skill 软件偏好指令和特征数胜出示例，按合同比较 |
| `src/mcp_server/server.py` | SIMCA 实际后端、参数、方法对应、验证和差异进入工具回执 |
| `src/tools/step8_statistical_analysis.py` | 二分类 SIMCA 适配器返回真实 R/ropls 或 Python 近似后端身份 |
| `agent_a.py` | CLI 规划前注入 metadata 显式事实 |
| `run_executor.py` | trials 落盘；实际 backend 不同使计划决策 stale |
| `act_agent.py` | 聚合有效阶段的 trials 摘要，保留重规划证据 |
| `tests/test_autonomous_tool_decisions.py` | 最终身份/理由冲突、stale 不被刷新掩盖、SIMCA 完整声明、旧计划回读 |
| `tests/test_autonomous_trial.py` | 预算停止、实际 await 超时、代表性抽样、trial 禁止正式下游、禁止隐式转换 |
| `tests/test_autonomous_knowledge_boundary.py` | 四入口可信核验、伪装标签、未知/混合来源、方法 DOI、内容变化及 legacy |
| `tests/test_autonomous_diagnostics.py` | 文件名不能造事实、mzML CV、metadata 角色/分组/顺序、编译器无默认软件 |
| `tests/test_autonomous_curated_index.py` | 新真实索引/Skill 准入及 prompt 检索来源指纹审计 |
| `skills/method-general/autonomous-lcms/SKILL.md` | 只定义数据检查/比较/有限试处理流程，引用单一权威知识正文，无固定论文链 |
| `data/autonomous_knowledge_20261008/sources/{msconvert,xcms,fbmn,library_matching,knn,pca,ropls,qc_diagnostics,mzmine_adapter}.txt` | 9 条首批核验正文；本地 adapter 能力与外部通用方法依据分开注明适用范围 |
| `data/autonomous_knowledge_20261008/source_reviews.json` | 原始来源、快照指纹、审核人/日期/范围及每条内容准入记录 |
| `data/autonomous_knowledge_20261008/chroma/index_manifest.json` 与索引数据 | 初版7条索引，保留 |
| `data/autonomous_knowledge_20261008/chroma_v2/index_manifest.json` 与索引数据 | 当前9条索引，active9/quarantined0；没有污染旧索引 |
| `temporary_script/autonomous_source_review_20261008/` | 本轮官方页面与本地原始源的核验快照 |
| `README.md`、`skills/README.md`、知识目录 `README.md`、`temporary_script/README.md`、`docs/README.md` | 新持久结构和使用索引 |
| 两份自主选择设计/计划文档及本报告 | 追加实际实施状态；未改写盲测复现方案历史验收结论 |

仓库起点整体是 untracked，不能用普通 `git diff` 冒充相对已有 commit 的逐文件证据。以上为本任务实际写入范围；保留其余文件，未 commit/push。

## 核验知识启用

仅设置进程环境，不修改 `.env`；以下是使用说明，本轮没有执行 main.py：

```bash
MOA_CURATED_CHROMA_PATH=/data3/luxiang/MOA_complete/data/autonomous_knowledge_20261008/chroma_v2 \
MOA_SOURCE_REVIEW_MANIFEST=/data3/luxiang/MOA_complete/data/autonomous_knowledge_20261008/source_reviews.json \
MOA_KNOWLEDGE_POLICY=generic_only \
/home/luxiang/anaconda/envs/MOA_test/bin/python main.py
```

未设置核验 manifest 的 generic_only 不会静默把旧污染索引当通用知识回退。`legacy` 仍保留应用知识兼容。

## 测试、退出码与日志

最终解释器：`/home/luxiang/anaconda/envs/MOA_test/bin/python3.10`；cwd：`/data3/luxiang/MOA_complete`。
环境：`PYTHONDONTWRITEBYTECODE=1`、`MPLBACKEND=Agg`、`TMPDIR={artifactDir}`，由固定外部 testProfile 注入；根 conftest 阻止 `.env` 读取。

```bash
/home/luxiang/anaconda/envs/MOA_test/bin/python3.10 -m pytest \
  tests/test_autonomous_tool_decisions.py tests/test_autonomous_trial.py \
  tests/test_autonomous_knowledge_boundary.py tests/test_autonomous_diagnostics.py \
  tests/test_autonomous_curated_index.py tests/test_massomics_adapter.py \
  tests/test_executor.py tests/test_scientific_diagnostic.py \
  tests/test_inprocess_act_agent.py tests/test_scientific_staged_execution.py \
  tests/test_ropls_plsda.py -q -o addopts= --import-mode=importlib \
  --tb=short -p no:cacheprovider -m 'not integration'
```

受影响合同最终：**411 passed、2 deselected，退出码0，约16秒**；数据边界定向：**64 passed、退出码0，约6秒**；运行能力与试处理：**72 passed、退出码0，约7秒**；迁移旧契约：**157 passed、2 deselected，退出码0，约12秒**。2个 integration 测试是预先选定验证范围未执行，不是因失败临时跳过。

唯一失败：`tests/test_ropls_plsda.py::test_public_signature_defaults_match_requested_contract` 期待 `pred_components=4`；现有实现默认1。
本轮开始前的外部 worker 源码快照同样为1，证明是基线合同/测试不一致；不为通过测试把论文式参数4硬编码为通用默认，也未改断言或加入 skip/xfail。

- [最终 stdout](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-08/20261008_175819_UTC8_deepseek_e38fba60-eb98-4169-995d-d0cc3baf9142/runs/f3b17b14-1927-449f-8495-25faae5b39b8/test-artifacts/stdout.log)
- [最终 stderr](/data3/luxiang/Codex_subAgent_Tool/codex-external-agents/temporary_script/runs/workers/2026-10-08/20261008_175819_UTC8_deepseek_e38fba60-eb98-4169-995d-d0cc3baf9142/runs/f3b17b14-1927-449f-8495-25faae5b39b8/test-artifacts/stderr.log)

本报告同目录的 `20261008-autonomous-tool-selection-test-runs.json` 保存此轮各固定测试的完整 argv、解释器、退出码和日志目录：

- 第一次：pytest basetemp 根被沙箱预先 bind mount，setup EROFS/FileExistsError，环境阻塞。改用 artifactDir 内新建 fixture 目录后解决；没有绕过权限。
- 第二次：Python3.10 `asyncio.TimeoutError` 捕获不正确，暴露代码缺陷；已改为捕获 asyncio.TimeoutError。
- 修复后聚焦集：77 项通过、退出码0。
- 扩展集依次116/118/119项通过，始终只有上述1个已确认基线失败；每次重测由实际新改动触发。
- 23个本轮源文件 AST 解析通过、退出码0。新索引 v1/v2 构建退出码0。前一轮主线程测试仅保留会话输出，没有单独保存日志，不能补称其日志已落盘。

## 尚未实现或未验证

- 尚未增加所有后端统一、完整的二进制/许可证/依赖预检；已有合同及 registry 检查继续生效，MZmine 运行条件不因“supported”标签被证明。
- 新增了候选产物观察模块：可从明确峰表列、QC/blank 角色、MS2 链接和实际库审计读取事实；原始色谱未提供这些列/产物时仍 unavailable。未编造试处理科学胜出分数。
- 合成子进程树取消回归已通过；真实第三方长任务的运行时行为仍需实际候选试处理验证。
- 未调用真实模型证明 A 能稳定产出充分理由；缺记录只补机械字段，科学理由空缺会被严格拒绝，不能用自动刷新伪造充分性。
- 旧 `test_generic_knowledge_policy.py` 和部分语义默认测试仍有“标签即准入/自动选默认工具”旧预期，未全面迁移。最终新边界回归使用可信 manifest 合成输入，未宣称全仓测试通过。
- 未运行完整 RAW→A→B→C、真实两候选 LC-MS 试处理、商业 SIMCA 或本轮论文查验；不声称完整业务流程、科学质量或论文复现成功。

## 子任务与验收

此前三个 DeepSeek 实施会话因 max-tokens 关闭且 changedFiles=[]，记资源阻塞、不计质量拒收。用户明确允许小任务子代理后，原生子任务 `/root/decision_autofill`、`/root/knowledge_boundary`、`/root/trial_execution` 分别拥有独立文件范围。
各任务初次交付均发现实质缺口（冲突被刷新掩盖、标签自声明准入、trial正式绑定与执行后才检查预算）；均在原会话一次修正后由主 Agent 复核，并通过最终相关回归。主 Agent 再补抽样、真实摘要/replan接线、新索引与来源审计。
外部测试任务每次均正确执行与真实汇报，验收 pass；程序测试失败单独保留，不记代理质量失败。未启动 Claude，未修改后端政策或受保护配置。
