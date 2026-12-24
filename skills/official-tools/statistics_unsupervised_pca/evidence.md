# `statistics_unsupervised_pca` — 查证附录（evidence）

> **2026-12-24 实现变更**　以下相对路径均从 `src/tools/statistics/` 起算。`unsupervised/pca.py` 包含 `run_pca` 和 `_fit_pca`。第八批补修显式设置 `svd_solver="full"`，保留请求成分数按样本数和特征数上限截断的约定。
> 下文保留迁移前的查证记录。历史路径、行号、参数行为及探针结果仅说明当时版本，当前契约见同目录 `SKILL.md`。

- 用途：`SKILL.md` 的完整来源题录、代码/文档定位、逐条未核实原因。**B 不读本文件**
  （`plan/knowledge_service.py::load_skill_for_tool` 只读 `SKILL.md`），B 必须知道的要点都已在 `SKILL.md` 正文。
- 建设日期：2026-12-18（北京时间）。
- 口径：`outputspace/20261218_111029_634698/建设口径卡.md`；调查报告：`reports/11_statistics_unsupervised_pca.md`（590 行，已复核）；
  复核结论：`复核记录.md`「11 · statistics_unsupervised_pca」一节（结论：通过）。
- 取证件目录：`outputspace/20261218_111029_634698/scripts/`（`sklearn_pca_api_1_9.html`、`sklearn_pca_user_guide_1_9.html`、
  `sklearn_preprocessing_1_9.html`、`sklearn_scale_api_1_9.html`、`sklearn_pca_legacy_1_4.html`、`jmlr_pedregosa11a.pdf`/`.txt`、
  `jolliffe_cadima_2016_pmc.html`、`crossref_jolliffe_cadima_2016.json`、`tool_snapshot.json`）。
- 本轮新增探针（只读内存/源码级，不写项目文件、不执行真实分析程序、不调模型 API）：
  `scripts/verify_pca_probe.py`、`scripts/verify_pca_probe2.py`（运行环境 Python 3.11.18 / scikit-learn **1.9.1** /
  numpy 2.4.6 / pandas 3.1.2 / SciPy 1.17.1）。
- 本轮只写 `skills/official-tools/statistics_unsupervised_pca/{SKILL.md,evidence.md}`；未改任何正式代码、配置、工具目录定义、
  现有测试、台账；未改工具描述/schema（`tests/test_b_mcp_exposure.py` 的 29 个名字与 19 个 schema 哈希不变）；未提交 Git。
- **验收整改轮（2026-12-18，整改项 3）**：见 §4.4「零方差判据的浮点下溢实测」。本轮只改本次两个 md + 只读探针脚本
  `outputspace/20261218_174950_962143/scripts/probe_pca_zero_variance_underflow.py`（及 `.out` 输出）；未改任何正式代码。

## 0. 本轮重新核实的代码事实（独立核对，未直接引用报告）

| 断言 | 本轮核对方式 | 结果 |
|---|---|---|
| 调用链 | `registrations/statistics.py` → `unsupervised/pca.py::run_pca` → 同文件 `_fit_pca` | 本批迁移 |
| `PCA(n_components=count, random_state=seed)`，沿用 sklearn 默认求解器 | `unsupervised/pca.py::_fit_pca` | 保留 `fit_transform` |
| 5 处文案写 `svd_solver='full'`：catalog `backend`、MCP description、`meta.implementation`、`pca.py:18/119/147` 三处注释 | `grep -n svd_solver` 命中 `pca.py:18,119,147,169`、`statistics.py:168`、`tool_catalog.json:656`，共 **6 行 / 5 处文案面** | 一致（具名 5 处 = catalog / description / meta.implementation / 2 组 `pca.py` 注释，其中 `pca.py` 有 3 行） |
| 历史探针环境 sklearn **1.9.1** | `sklearn.__version__` | 版本只对应探针记录 |
| 分量数按样本数与特征数截断 | `unsupervised/pca.py::_fit_pca`，探针 `verify_pca_probe.py` 的 `n=6,p=5,k=999 → meta.n_components=5` | 保留该约定 |
| `uv` 用 `ddof=1` 且 `sd<=0` 直接 `ValueError`（不伪造 sd=1）；`none` 不做零方差检查 | 实读 `pca.py:59-85`；探针：常数列 + `uv` → 报错文案；`none` → 保留（该列载荷 0.0）；**整改轮新增**：极小非零方差列（`1e-300` 量级）`sd` 下溢为 `0.0` 也会命中同一判据（见 §4.4） | 一致（`sd<=0` 为**绝对值判据**、无 epsilon） |
| `view="scaled"` 时 `scale` 必须 `'none'`，否则 `ValueError` | 实读 `pca.py:132-135`；探针复现原文案 | 一致 |
| 有限值门：`np.isfinite(matrix).all()` 为假即 `ValueError` | 实读 `pca.py:52-55`；探针 NaN 复现「输入矩阵含缺失或非有限值…」 | 一致 |
| `sample_ids` 缺省 → MCP 包装层 `_matrix` 造 `row0,row1,…` | 实读 `statistics.py:48`（`sample_ids or [f"row{i}" ...]`）；实调 `_matrix` 返回 `['row0','row1','row2']` | 一致 |
| ⚠️ 直接调 `run_pca` 且不给 `sample_ids` → index 退化为 `'0','1','2','3'` | 实读 `pca.py:142`（`range(len(values))`）；探针 A：`meta.sample_ids=['0','1','2','3']` | **本轮新增，报告未记**（报告只写 MCP 包装层行为） |
| `scores_csv`/`loadings_csv` 需 `output_dir`，且须已存在；撞名 `FileExistsError` | 实读 `statistics.py:200-210` + `_result.py:144-165` | 一致 |
| `_result.INLINE_TABLE_LIMIT=1000`：超限即 `ValueError` | 实读 `_result.py:22,59-62`；探针 F：`jsonable(1001 行)` 复现该报错 | 一致 |
| `view` 在编排层也是硬门 | 实读 `executor.py:532-536`（`_RecoverablePreparationError("missing scientific parameter view: choose linear or scaled")`） | 一致 |
| `meta` 字段集 | 实读 `pca.py:166-184`（19 键，含 `supervised_model_called`/`pls_called`/`log_transform_applied`） | 一致 |
| 02 侧 `model_view` 用 `ddof=0`（与本入口 `linear+uv` 的 `ddof=1` 不等价） | 实读 `_pipeline.py:139`（`SCALING_DDOF = 0`）、`:1197-1260` 的 `(log2(linear)-mean)/std`；探针 E | 一致 |
| `view → kind` 映射只含两 kind（`preprocessing_linear`/`preprocessing_model`） | 实读 `module_handoff.py:295-306` | 一致 |
| PCA 内置得分图按本次已登记模型选择得分表 | `agent_c/analysis_facts.py::_pca`、`agent_c/evidence_figures.py::render_score` | 单分量只画 PC1 |
| catalog 该条目 `required_parameters = ["table","feature_ids","view","feature_namespace"]`、12 个参数 | 实读 `tool_catalog.json:636-676`；与 `statistics.py:175-183` 形参逐一对应 | 一致 |

## 1. 归属划分（写手册时的身份基准）

| 层 | 归属 |
|---|---|
| SVD、中心化、`explained_variance_`（`n_samples-1`）、`n_components` 上限、`svd_flip` 符号规则 | **上游组件 scikit-learn 1.9.1**（`[官方]`）；最终走 SciPy/LAPACK `svd` 或 `eigh` |
| `run_pca` / `_as_matrix`（形状+有限值门）/ `_center_and_scale`（`ddof=1`、零方差报错、不伪造 sd=1）/ `VIEWS`/`SCALE_METHODS` | **MOA 自有**（本地方法学决定，非 sklearn 行为） |
| `_fit_pca`（转置、`max(1,min(...))` 截断）、`meta`、包装层 `_matrix`/`write_frame`/`resolve_run_dir`/`tool_payload`/`jsonable`/`INLINE_TABLE_LIMIT` | **MOA 自有编排** |
| sklearn `StandardScaler` 的「零方差列 `scale_` 置 1」 | **官方对照引用**（本入口**未调用**它；语义相反） |
| numpy 均值/标准差、pandas DataFrame | 底层数值库 |
| Jolliffe & Cadima 2016 / Pedregosa 2011 | **方法论文**（不是本入口的官方手册） |

## 2. `[官方]` 来源（全部本轮访问成功，访问日期 2026-12-18）

| # | 条目 | URL/版本 | 定位到的内容 |
|---|---|---|---|
| S1 | `sklearn.decomposition.PCA` API 页 | <https://scikit-learn.org/1.9/modules/generated/sklearn.decomposition.PCA.html>，`<title>` = **1.9.1** | `svd_solver` 段 `'auto'` 四条分派原文；`random_state`「**Used when the 'arpack' or 'randomized' solvers are used.**」；`explained_variance_`「**uses n_samples - 1 degrees of freedom**」；`explained_variance_ratio_`「If `n_components` is not set then all components are stored and the sum of the ratios is equal to 1.0」；开头「The input data is **centered but not scaled** for each feature before applying the SVD」；「**Changed in version 1.5: Added the 'covariance_eigh' solver**」；`covariance_eigh`「effectively **doubles the condition number** and is therefore **less numerical stable**」 |
| S2 | scikit-learn 用户指南 §2.5 Decomposing signals in components | <https://scikit-learn.org/1.9/modules/decomposition.html>（1.9.1） | 2.5.1 Exact PCA（「centers but does not scale」）；2.5.1.3 PCA using randomized SVD |
| S3 | `sklearn.preprocessing.StandardScaler` API 页 | <https://scikit-learn.org/1.9/modules/generated/sklearn.preprocessing.StandardScaler.html>（1.9.1） | `z=(x-u)/s`；`with_mean`/`with_std` 语义；对照用（本入口未调用） |
| S4 | scikit-learn 用户指南 §8.3 预处理 | <https://scikit-learn.org/1.9/modules/preprocessing.html>（1.9.1） | 「scale it by dividing **non-constant** features by their standard deviation」；大方差特征主导的说明 |
| S5 | `sklearn.decomposition.PCA` **1.4.2 旧版页** | <https://scikit-learn.org/1.4/modules/generated/sklearn.decomposition.PCA.html> | `'auto'` 原文只有两条规则（「larger than 500x500 且 n_components < 80% of smallest dimension → randomized，否则 full」），**无 `covariance_eigh`** ⇒ 与 1.9.1 的分派不同 |
| S6 | 本机 scikit-learn **1.9.1** 发行源码 | `$CONDA_PREFIX/lib/python3.11/site-packages/sklearn/...`（只读） | `_pca.py::PCA._fit` 的 `auto` 分派（实测读回：`X.shape[1] <= 1000 and X.shape[0] >= 10*X.shape[1] → covariance_eigh`；`max(X.shape) <= 500 → full`；`1 <= n_components < 0.8*min(X.shape) → randomized`；否则 `full`）；`_fit_full` 的 `explained_variance_`/ratio；`_fit_truncated` 才 `check_random_state(self.random_state)`；`_handle_zeros_in_scale` 把 `scale[constant_mask]=1.0` |

## 3. `[论文]` 来源

| # | 题名 | 作者/年 | DOI/URL | 定位 | 备注 |
|---|---|---|---|---|---|
| P1 | *Scikit-learn: Machine Learning in Python* | Pedregosa F, et al. **2011** | JMLR 12:2825–2830；<https://www.jmlr.org/papers/volume12/pedregosa11a/pedregosa11a.pdf>（本地 `jmlr_pedregosa11a.txt`） | 表 1「**Madelon**」= 4400 instances / 500 attributes；`PCA (9 components)` 行 0.18 s；§5 述「truncated PCA based on random projections」 | **基准测试设置，不是本入口默认**；本文不引用其计时数字作推荐 |
| P2 | *Principal component analysis: a review and recent developments* | Jolliffe IT, Cadima J **2016-04-13** | **DOI 10.1098/rsta.2015.0202**；Phil. Trans. R. Soc. A 374(2065):20150202；<https://pmc.ncbi.nlm.nih.gov/articles/PMC4792409/> | 「elements of the eigenvectors are commonly called the **PC loadings**, whereas … linear combinations `X a` are called the **PC scores**」；「the **signs of all loadings (and scores) are arbitrary**」；「a PCA on the standardized data is also known as a **correlation matrix PCA**」；「a few outlying observations may have a **disproportionate effect**」；「The main uses of PCA are **descriptive, rather than inferential**」；n<p 段落 | 本轮已取回全文 HTML |

**未取得（本轮明确失败或未尝试）**：Halko et al. 2011、Martinsson/Rokhlin/Tygert 2011、Tipping & Bishop 1999 原文（仅在 sklearn 官方页 References 段被转引）；
scikit-learn `covariance_eigh` 的**发布说明条目原文**；Jolliffe 2002 专著章节归属。

## 4. `[本地]` 逐条定位 + 本轮探针记录

### 4.1 定位表

| 事实 | 定位 |
|---|---|
| MCP 工具描述（含 5 处 `full` 文案之一） | `src/mcp_server/registrations/statistics.py:166-174` |
| 包装函数签名（12 参数）与落盘分支 | `statistics.py:175-222`（`require output_dir` 分支 `:200-201`） |
| `_matrix` 的形状/列序校验与 `sample_ids` 缺省占位 | `statistics.py:34-48` |
| `run_pca` 分支：view/scale/互斥/namespace/n_components 校验 | `pca.py:128-139` |
| `_as_matrix`（二维、长度、≥2 样本、≥1 特征、全有限） | `pca.py:36-56` |
| `_center_and_scale`（`ddof=1`、`sd<=0` 报错、uv/none 两条路径） | `pca.py:59-85` |
| 转置 + `_fit_pca` 调用 | `pca.py:148-150` |
| 独立 PCA 拟合与截断 | `src/tools/statistics/unsupervised/pca.py::_fit_pca` |
| `meta` 19 键（含 `supervised_model_called=false`） | `pca.py:166-184` |
| `svd_solver='full'` 文案另 4 处 | `pca.py:18,119,147,169`；`src/tool_catalog.json:656` |
| `INLINE_TABLE_LIMIT`、`jsonable`、`resolve_run_dir`、`write_frame` | `src/mcp_server/registrations/_result.py:22,48-100,144-165` |
| 执行器侧 view 硬门 | `src/executor.py:532-536` |
| `view → kind` 映射与视图一致性 | `src/module_handoff.py:295-365`；默认输出名 `:24` |
| 02 `model_view` 的 `ddof=0` | `src/tools/pre_statistics/_pipeline.py:139,1197-1260` |
| PCA 得分表选择和样本范围 | `agent_c/analysis_facts.py::score_model`、`src/plot_contract.py::check_pca_view` |
| catalog 条目（`backend`/`limitations`/`primary_input`/`primary_output`/`required_parameters`） | `src/tool_catalog.json:636-676` |

### 4.2 本轮探针输出（可复算，`scripts/verify_pca_probe*.py`）

- **`random_state` 作用域**：8×5 小规模 `full` 路径下 `random_state=123` vs `999` → `scores`/`loadings` **完全一致**；
  300×900（转置后 (900,300)）落到 `randomized` → 同 seed 可重复、**不同 seed `max|diff|`=11.89**。
  另有 seed 间 `explained_variance_ratio` 量级差 2.44e-4 的记录见调查报告 §1.4。
- **`'auto'` 分派（实际 `fit` 的 `_fit_svd_solver` 读回）**：MOA 形状 `(n_samples, n_features)` →
  40×2000 → `covariance_eigh`；600×60、300×900、900×600、1200×60、1200×1000、1200×1001 → `randomized`；
  200×50、400×400、500×500、45×60、60×45、100×300 → `full`；300×900 且 k=239 → `randomized`、k=240 → `full`
  （对应 `1 <= k < 0.8*min(shape)`）。确认「样本≥900 且 500<特征≤1000 且 n<10p」可达 `randomized`。
- **截断**：`n=6,p=5,k=999` → `meta.n_components=5`。
- **零方差**：常数列 + `uv` → `ValueError` 原文；`none` → 该列保留（`max|loadings|`=0.0）。
- **行内上限**：`jsonable(1001 行 DataFrame)` → `ValueError(... contains 1001 rows (> 1000) ...)`。
- **`explained_variance_ratio` 全量分母**：n=4,p=3 时 k=1/2/3 的 `cumulative_ratio` 末值 = 0.756125 / 0.999799 / 1.0。
- **`StandardScaler` 对照**：含常数列数据 `StandardScaler().fit` 的 `scale_ = [1.118…, 1.0]`（常数列置 1，不报错）→ 与本入口相反。
- **`ddof` 差异**：同数据 `ddof=1` 与 `ddof=0` 的列尺度比 = √((n−1)/n)（n=12 实测 0.957427）⇒ 两条路径不等价。
- **符号一致**：同数据 k=2 与 k=3 的 `loadings` 前两列一致（`svd_flip` 固定符号）。

### 4.4 验收整改项 3：零方差判据的浮点下溢实测（2026-12-18）

**改前（被验收指为过于绝对的表述）**：`SKILL.md` 旧第 64 行写「近零方差（如 `sd=1e-300`）本地**不会**被判为常数。」
—— 该句把「判据只有 `sd<=0`、无 epsilon」错写成了「近零方差的列必被保留」。实际 `sd` 是**计算出来的**
`np.std(ddof=1)`，极小量级下它自身会**下溢为 0.0**，于是被 `sd<=0` 命中。

**源码定位（本轮实读当前树，`git diff` 为空、行号与上轮一致）**：
- `src/tools/statistics/unsupervised/pca.py:59-68`：
  ```python
  def _center_and_scale(matrix: np.ndarray, scale: str) -> tuple[np.ndarray, dict]:
      """返回 (处理后的矩阵, 审计)。``uv`` 遇零方差特征直接报错，不伪造标准差。"""
      sd = matrix.std(axis=0, ddof=1)
      if scale == "uv":
          zero = int((sd <= 0).sum())          # ← 判据：绝对值 sd<=0，无 epsilon/无容差
          if zero:
              raise ValueError(
                  f"UV 标度遇到 {zero} 个零方差特征；不把标准差替换为 1 制造伪 z-score，"
                  "请先从模型视图排除常数特征或改用 scale='none'"
              )
  ```
- `pca.py:69-77`（`uv` 分支）：`means = matrix.mean(axis=0)`；`(matrix - means) / sd`；`audit.feature_sds=[float(v) for v in sd]`。
- `pca.py:78-85`（`none` 分支）：**不查 sd**，直接 `matrix - matrix.mean(axis=0)`；`audit.feature_sds` 仍记同一 `sd`。
- `pca.py:52-55`（`_as_matrix` 有限值门）：`np.isfinite(matrix).all()` —— 只拦 nan/inf，**不拦**「极小但有限」的列。
  ⇒ 上溢/下溢路径不是被有限值门挡下的，确实会走到 `_center_and_scale`。
- `unsupervised/pca.py::run_pca` → `_fit_pca`（矩阵转置和按输入维度截断）。

**探针（只读，不改项目文件）**：`outputspace/20261218_174950_962143/scripts/probe_pca_zero_variance_underflow.py`
（输出 `.out` 同目录；环境 Python 3.11.18 / numpy 2.4.6 / sklearn 1.9.1 / pandas 3.1.2）。
`np.finfo(float)`：`tiny=2.2250738585072014e-308`、`smallest_subnormal=5e-324`、`eps=2.220446049250313e-16`。

| 输入列（4 样本） | `np.std(ddof=1)` | `np.std(ddof=0)` | `(sd<=0)` | 走 `_center_and_scale(scale="uv")` | `scale="none"` |
|---|---|---|---|---|---|
| `[1.0,2.0,3.0,4.0]`（正常） | `1.2909944487358056` | `1.118033988749895` | False | OK | OK |
| `[1e-160,2e-160,3e-160,4e-160]` | `1.2909234769817011e-160` | `1.1180277652984981e-160` | False | **OK** | OK |
| `[1e-161,2e-161,3e-161,4e-161]` | `1.2960799342093984e-161` | — | False | OK | OK |
| `[1e-162,2e-162,3e-162,4e-162]` | **`0.0`**（下溢） | `0.0` | **True** | **`ValueError` 见下** | OK，但 `feature_sds=[0.0]` |
| `[1e-170,...,4e-170]` | `0.0` | `0.0` | **True** | `ValueError` | OK，`feature_sds=[0.0]` |
| `[1e-200,...,4e-200]` | `0.0` | `0.0` | **True** | `ValueError` | OK，`feature_sds=[0.0]` |
| `[1e-300,2e-300,3e-300,4e-300]`（**非零方差**） | **`0.0`** | `0.0` | **True** | **`ValueError`** | OK，`feature_sds=[0.0]` |
| `[1e-310,...,4e-310]`（次正规） | `0.0` | `0.0` | True | `ValueError` | OK，`feature_sds=[0.0]` |
| `[1e-320,...,4e-320]`（次正规） | `0.0` | `0.0` | True | `ValueError` | OK，`feature_sds=[0.0]` |
| `[0,5e-324,1e-323,1.5e-323]`（最小次正规） | `0.0` | `0.0` | True | `ValueError` | OK，`feature_sds=[0.0]` |
| `[1e-300]*4` / `[1.0]*4` / `[0.0]*4`（真常数） | `0.0` | `0.0` | True | `ValueError` | OK，`feature_sds=[0.0]` |

报错原文（逐字，来自 `pca.py:65-68`）：
> `UV 标度遇到 1 个零方差特征；不把标准差替换为 1 制造伪 z-score，请先从模型视图排除常数特征或改用 scale='none'`

**下溢机制（实测确认，非推理）**：`np.std` 先算 `mean`、再算偏差 `d = x-mean`、再平方求和。
`[1e-162,2e-162,3e-162,4e-162]` 实测：`mean=2.5e-162`，`dev=[-1.5000000000000002e-162, -5.0000000000000016e-163,
4.999999999999999e-163, 1.4999999999999997e-162]`，`dev**2=[0.0,0.0,0.0,0.0]`，`sum(dev**2)=0.0`。
本例的全部偏差平方都舍入为零。单个偏差的平方为零不足以判断整列标准差。例如 `np.std([-1., 1., 2e-163], ddof=1)` 得到 1.0。浮点舍入也不能用最小次正规数的平方根作精确分界，实测 `(2e-162)**2` 为 `5e-324`。

**等差列探针**。令 `x_i=(i+1)*s`，列跨度为 `(n-1)*s`。下表只列测试过的离散步长，不能用作通用阈值。

| n | 首个使 `np.std(ddof=1)==0.0` 的 s | 上一档（仍非零） |
|---|---|---|
| 4 | `1e-162` | `1e-161` → `1.2960799342093984e-161` |
| 10 | `1e-163` | `1e-162` → `3.1434555694052576e-162` |
| 50 | `1e-163` | `1e-162` → `1.4575603854102786e-161` |
| 100 | `1e-164` | `1e-163` → `3.1434555694052576e-162` |
| 1000 | `1e-165` | `1e-164` → `3.1434555694052576e-162` |


**端到端（真正 `run_pca`，4×3 矩阵，第 3 列是极小非零方差列）**：
- `view="linear", scale="uv"`, 第 3 列 `[1e-300,2e-300,3e-300,4e-300]` → `ValueError: UV 标度遇到 1 个零方差特征…`（3 列中 1 列）；
  `[1e-200,…]` 同样报错；`[1e-160,…]` 正常（`feature_sds` 第 3 列 = `1.2909234769817011e-160`）。
- `view="linear", scale="none"` 三组均返回。原始探针输出中，前两组的第三列 `feature_sds` 为 `0.0`，`1e-160` 组为 `1.2909234769817011e-160`。

**对照 sklearn 1.9.1 `_handle_zeros_in_scale`（只读实际发行源码，复核上轮引用）**：
`sklearn/preprocessing/_data.py:101-130` 实读：`constant_mask = scale < 10 * xp.finfo(scale.dtype).eps`（**相对**阈值，
默认 `eps` 的 10 倍 = 2.22e-15）→ `scale[constant_mask] = 1.0`。这与本入口「`sd<=0` 绝对判据 + 报错」相反；
两边在**极小量级**都能「把列当常数」，但判据与后果完全不同（sklearn 静默置 1、本入口 `ValueError`）。

**遗留/未核实**：
- 本轮只用构造数据验证了下溢，未统计实际代谢组矩阵中的发生率，也未量化极小方差下主成分解释率的精度损失。
- `sd<=0` 检查的是已算出的标准差。增加比较容差无法恢复此前下溢丢失的信息。审计值为零时需结合原始列解释。

**迁移说明**　独立 PCA 的入口和拟合都在 `unsupervised/pca.py`。监督模型附带的 PCA 单独检查有效秩，不改变本入口的截断规则。

### 4.3 探测到的代码/文档缺陷（只登记，未改）

1. **5 处文案与实现不符**（catalog `backend`、MCP description、`meta.implementation`、`pca.py` 注释 3 处）→
   实际是 sklearn 默认 `'auto'`；改 description 会打碎 `tests/test_b_mcp_exposure.py` 的 schema 哈希，只登记。
2. **本入口无法显式指定 `svd_solver`**（真实能力缺口）：`_fit_pca` 签名固定，`run_pca` 不转出该参数。
3. **`sample_ids` 缺省的两级占位不一致**：MCP 包装层造 `row0…`，直接调 `run_pca` 造 `'0','1',…`（`pca.py:142`）。
4. **`n_components` 静默截断**且 `meta.n_components` 记的是截断后值（非请求值），下游无法从 meta 看出被截断。
5. **行内上限未写进 catalog** 的 `primary_output.contract_note`（只说可省略）。
6. 历史探针使用 sklearn 1.9.1 / scipy 1.17.1。

## 5. 逐条未核实项与原因

1. **真实代谢组规模下的 solver 路径与性能**：未执行真实分析程序（授权边界），只用内存合成矩阵与形状分派复算。
2. **`randomized` 在真实数据上的误差幅度**：仅合成 300×900 上测 seed 间 `max|diff|`；未做真实数据对照，也未逐列对照 `explained_variance_ratio`。
3. **全零/完全退化矩阵的 `explained_variance_ratio`（是否 `nan`）**：只在秩亏例看到 0 比例，未构造全零输入。
4. **真实数据上 `ddof=1` vs `ddof=0` 的影响幅度**：只在小规模上确认不等价。
5. **scikit-learn 1.5 引入 `covariance_eigh` 的 changelog 原文**：证据为 1.4.2 与 1.9.1 官方页差异 + 源码分派，未取回发布说明条目。
6. **Halko 2011 / Martinsson 2011 / Tipping & Bishop 1999 原文**：只在 sklearn 官方页 References 段被转引，本轮未取回。
7. **仓内既有测试是否全部通过**：按授权边界未运行 `tests/`；只读 `tests/test_b_statistics_basic.py:293-390` 的 PCA 段断言，与本地契约一致。
8. **大样本/多成分设定对科学结论的影响**：超出「参数决策参考」范围，本文只给程序默认，不作推荐；`n_components` 的科学取值由 B 决定。

## 6. 与调查报告 / 复核记录的一致性

1. 调查报告核心结论（`svd_solver` 未传 ⇒ `'auto'`、5 处 `full` 文案、`random_state` 作用域、`n_components` 截断、
   `uv` 零方差报错且与 `StandardScaler` 相反、`scaled` 下 `scale` 必须 `none`、`explained_variance_ratio` 全量分母、
   `sample_ids` 缺省占位、`scores_csv`/`loadings_csv` 需 `output_dir`、`INLINE_TABLE_LIMIT=1000`、本机 sklearn 1.9.1）
   **本轮逐条复核一致**，无冲突。
2. **本轮新增报告未记的一条**：直接调 `run_pca` 且不给 `sample_ids` 时 index 为 `'0','1',…`（报告只写 MCP 包装层的 `row0…`）。
   已在 `SKILL.md` §2 `sample_ids` 行写明。
3. 报告 §1.4 的分派表述与 `SKILL.md` §3.1 的等价性：报告写「`(600,60)` → `covariance_eigh`」是在**先写成 `(60,600)` 再谈规则**的语境下；
   本轮以实跑 `PCA._fit_svd_solver` 读回为准：`600×60`（MOA 样本/特征）→ `randomized`，`40×2000` → `covariance_eigh`
   （与 sklearn 官方 `'auto'` 第一条「`X.shape[1] <= 1000` 且 `X.shape[0] >= 10*X.shape[1]`，其中 `X = processed.T`」一致）。
   `SKILL.md` 已按「`X.shape=(n_features, n_samples)`」的转置口径写清，避免照抄表面数字产生误读。
4. 报告 §6 的 G1–G11 与本文件 §5 一一对应；报告 G9（手册被读取的运行时行为）、G11（无「关闭某行为」机制）属系统层观察，
   本文未展开，计入 `SKILL.md` §4 的「未核实」范围之外（不影响 B 的参数决策）。
6. **验收整改轮（整改项 3）**：见 §4.4。改前口头表述「极小非零方差列**不会**被判为常数」与实测相反（`sd` 下溢为 `0.0` 时
   会被 `sd<=0` 命中），`SKILL.md` 已改为「**可能**被判为零方差」并给出判据/机制/实测；本轮**只**改 `SKILL.md` 与
   本 `evidence` 两个文件 + 新增只读探针脚本，未动任何代码、配置、注册、schema、提示词、测试、台账。
