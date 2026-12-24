# pre_statistics_qc_pipeline 查证附录

## 2026-12-23 本地接口与实现

核对 `src/tools/pre_statistics/qc_pipeline.py`、`src/tools/pre_statistics/_pipeline.py`、`src/tools/shared/preprocessing/`、`src/mcp_server/registrations/pre_statistics.py` 和 `src/tool_catalog.json`。公开入口与注册层均接收 `background_ratio_filter=True` 和 `blank_ratio_threshold=2.0`。实际是否启用及原因见第 1 步审计。真实空白只用于背景比较。`imputation.py` 负责训练与变换，`feature_matrix.py` 负责总面积归一化与累计事件交接。

非空白样本须有有限、唯一的原始进样序。至少 3 个 QC，覆盖首尾。候选列值冲突时显式指定。发现多批、已有批次列中有缺失、显式列不存在或 QC 覆盖不足时，第 3 步阻断。

对归一化的正值取自然对数，逐特征仅用 QC 做 LOWESS，按真实进样序插值。以 QC 位置趋势的中位数为参考，减趋势、加参考再取指数还原。内部自然对数往返独立于第 4 步的 log2。该实现与 qcrlscR 的选参和中心化方式有别。

[本地实测] 2026-12-18 的 statsmodels 0.15.0 记录显示，邻域点数为 `int(frac * n_qc + 1e-10)`，再限制到 2 至 QC 总数之间。QC 较少时，调整跨度可能仍得到相同邻域。满足最少 QC 条件不能证明漂移已消除。

`_pipeline.py` 负责已声明尺度检查、六步状态、模型表 UV 记录、有效秩及 PCA 距离检查。原始测量状态保留给折内输入。`test_pre_statistics_batch6.py` 覆盖实际 MCP 调用、背景过滤、折内输入、尺度与秩等边界。合成输入的契约验证不能证明真实数据上的校正效果。

[未核实] 未复核其他 statsmodels 版本的邻域实现。Dunn 等论文仅核实摘要和免费图题。

## 历史组件与文献记录

以下材料来自 2026-12-18 的调查，脚本与资料路径相对于 `outputspace/20261218_111029_634698/`。本次只更新本地契约，未重新下载或跨版本复验。历史探针结果仅对应当时的版本及条件。

## 一、来源题录（四类标签逐条）

### 1.1 `[官方]` 底层数值组件的官方文档

| # | 题名 | 版本/身份 | URL 或本地定位 | 访问日期 | 手册引用点 |
|---|---|---|---|---|---|
| O1 | `statsmodels.nonparametric.smoothers_lowess.lowess` 文档页 | 页面标题即 **statsmodels 0.15.0**；本机 `import statsmodels` → `0.15.0`（`$CONDA_PREFIX=<conda_env>/moa`）；本机 `inspect.signature(lowess)`：`(endog, exog, frac=0.6666666666666666, it=3, delta=0.0, xvals=None, is_sorted=False, missing='drop', return_sorted=True)` | <https://www.statsmodels.org/stable/generated/statsmodels.nonparametric.smoothers_lowess.lowess.html>；本地副本 `scripts/statsmodels_lowess.html` | 2026-12-18 | `frac`=「Between 0 and 1. The fraction of the data used when estimating each y-value.」；`it`=「The number of residual-based reweightings to perform.」；`missing` 默认 `'drop'`；`return_sorted=True` 时返回按 exog 排序的两列数组；Notes：local linear、`frac*N closest points`、tricube 权重、`it>1` 追加残差 bisquare、残差 > **6×** 中位绝对残差者权重 0、`delta` 可省算力、References 为 Cleveland 1979 |
| O2 | Cleveland WS (1979) *Robust Locally Weighted Regression and Smoothing Scatterplots*, JASA 74(368):829-836 | O1 的 References 段原文给出 | — | 2026-12-18 | 仅作为 O1 算法出处；本文**未**取得该文全文 |

**派生含义（模型推断，不是官方文字）**：① ~~`k = ceil(frac·N)` 这一分档来自官方 `frac*N closest points`~~
  ——**2026-12-18 整改（验收项 1）已更正**：`k = ceil(frac·N)` 来自 `frac*N closest points` 这句文档措辞的转述，**与源码不符**；
  源码是 `k = int(frac * n + 1e-10)` 再钳到 `[2, n]`（见本文 §五，本机 0.15.0 `_smoothers_lowess.pyx:162-169`）。官方文档页**只**写 `frac*N closest points`，分档细节以源码为准；
  ② 本入口把 `y`/`exog` 限制为 **QC 行**⇒ 有效 N = n_qc；
③ 官方 `missing='drop'` 在本入口不会触发（共享函数先强制 `log_values` 全有限）；④ 官方提醒「Some experimentation is likely required to find a good choice of frac and it」
⇒ 本地 `frac=0.67` 只能算工程默认，且本地**不**基于数据选择。

### 1.2 `[官方]` 上游**参考实现**的官方包资料（用于界定「不声称等价」的对象，**不是**本流水线的官方手册）

| # | 项 | 核实结果 | 定位 |
|---|---|---|---|
| O3 | CRAN 包页 | **qcrlscR 0.1.3**，Published **2025-04-22**，GPL (≥2)，Author: Wanchang Lin [aut, cre] + **Warwick Dunn [aut]**（论文第一作者），URL https://github.com/wanchanglin/qcrlscR | `scripts/qcrlscR_cran.html` |
| O4 | `qc.rlsc` 官方 Rd | `qc.rlsc(x, y, method = c("subtract","divide"), opti = TRUE, ...)`；「It does **not require batch information**」；「If data matrix has missing values, user should filter … **No missing values imputation is needed.**」；「optimise LOESS's `span` in a range between **0.05 to 0.95**」 | `scripts/qcrlscR_manual.txt`（qc.rlsc 页，手册 p.7-8） |
| O5 | `qc.rlsc.wrap` 官方 Rd | 参数 `method`、`intra=FALSE`（"intra-batch"/"inter-batch"）、`opti=TRUE`、`log10=TRUE`（"the reverse procedure will be performed"）、`outl=TRUE`（"QC outlier will be assigned as the median of QC"）、`shift=TRUE`（"batch shift is applied after signal correction"） | 同上（手册 p.8-10） |
| O6 | 源码 `R/qcrlscR.R` | `ind <- grep("qc", y, ignore.case=TRUE, perl=TRUE)`（**行号**当 x）；`loess_gcv(ind, x[ind,i], span.range=c(.05,.95))` 或 `loess(x[ind,i] ~ ind, control=loess.control(surface="direct"))`（注释写 "default span: 0.75"）；`mn <- colMeans(x[ind,], na.rm=TRUE)`；`"subtract"=(x-smo)+mn` / `"divide"=(x/smo)*mn`；`if (T) yf <- predict(loe, ord)` | `scripts/qcrlscR_src/qcrlscR/R/qcrlscR.R`（`qc.rlsc` 段） |

**本地与该参考实现的差异（逐条成立）**：本地是 statsmodels **local linear（degree 1）**、`frac=0.67` 固定、**无** span 优化、中心化用 `median(trend[QC])`（不是 `colMeans(x[QC])`）、
x 轴用**真实进样序**（不是行号）、用 `np.interp` 端点钳制（不是 `predict(loe, ord)`）、无 `divide`、无离群替换、无 `batch.shift`、无 `intra` 开关、
缺失值在步骤 1 由 KNN 填（参考实现要求用户自行按缺失率过滤）。本地**不依赖**该包（`environment.yml` 未列 `qcrlscR`）。

### 1.3 `[论文]` 方法论文（**仅摘要与免费图题已核实**）

| # | 题录 | 定位 | 已核实范围 | 未取得 |
|---|---|---|---|---|
| P1 | Dunn WB, Broadhurst D, Begley P, Zelena E, Francis-McIntyre S, Anderson N, Brown M, Knowles JD, Halsall A, Haselden JN, Nicholls AW, Wilson ID, Kell DB, Goodacre R. *Procedures for large-scale metabolic profiling of serum and plasma using gas chromatography and liquid chromatography coupled to mass spectrometry.* **Nature Protocols** 2011;**6**(7):**1060-1083**. DOI **10.1038/nprot.2011.335**；PMID **21720319** | `scripts/crossref_csl_DOI.json`、`scripts/pubmed_21720319.xml`、`scripts/codNN_1.html` | 摘要：「Methods for quality control-based robust LOESS signal correction to provide signal correction **and integration of data from multiple analytical batches** are also described.」；Nature 页面 Author contributions 写 D. Broadhurst「developed the QC-RSLC algorithm」（页面原文拼写 QC-RSLC）；免费图题 Figure 2/Figure 6 | **正文全文**（订阅墙："This is a preview of subscription content"；`elink` 只回引用关系，无 PMC 全文）⇒ **QC 插入间隔/数量建议、span/degree 设定、算式、跨批整合步骤全部未核实** |

**可引用的一条边界**：摘要与图题都把 QC-RLSC 定位为「signal correction **and integration of data from multiple analytical batches**」——
即**原论文语境是跨批整合**，而 MOA 本入口明确**拒绝跨批**，这是**本地契约的有意收窄**，不是论文口径。

## 五、2026-12-18 整改：LOWESS 邻域点数（验收项 1）

**背景**：验收指出 `SKILL.md` 把 LOWESS 邻域点数写成 `ceil(frac×n_qc)`。本节给出**源码逐字证据** + **只读数值探针**，
并列出对 `SKILL.md` 的具体改动。本轮运行目录：`outputspace/20261218_174950_962143/`；
探针脚本：`outputspace/20261218_174950_962143/scripts/probe_lowess_neighbors.py`，
输出：`outputspace/20261218_174950_962143/scripts/probe_lowess_neighbors.out`
（只读：只 import statsmodels、只做小数组 `lowess` 调用，**不写正式产物、不跑任何真实预处理/分析**）。

### 5.1 源码定位（本机 statsmodels **0.15.0**，`$CONDA_PREFIX=<conda_env>/moa`）

`import statsmodels` → `0.15.0`；`statsmodels.nonparametric.smoothers_lowess` 是对 Cython 实现
`statsmodels/nonparametric/_smoothers_lowess.cpython-311-x86_64-linux-gnu.so` 的包装（编译自同目录 `_smoothers_lowess.pyx`）。

**权威文件**：`<conda_env>/moa/lib/python3.11/site-packages/statsmodels/nonparametric/_smoothers_lowess.pyx`

| 行 | 原文（逐字） | 含义 |
|---|---|---|
| `:154-155` | `if not 0 <= frac <= 1:` / `raise ValueError("Lowess `frac` must be in the range [0,1]!")` | statsmodels 自身接受 **`frac=0`**（闭区间）；比共享函数的 `(0,1]`（`__init__.py:89-93`）更宽 |
| `:160-162` | `# The number of neighbors in each regression.` / `# round up if close to integer` / `k =  int(frac * n + 1e-10)` | **真实公式是截断**：`int(frac*n + 1e-10)`。源码注释措辞是 "round up if close to integer"（只在对整数极近时补 1e-10），**不是 `ceil`** |
| `:164-169` | `# frac should be set, so that 2 <= k <= n.` / `# Conform them instead of throwing error.` / `if k < 2:` / `    k = 2` / `if k > n:` / `    k = n` | **上下界**：下界 **2**、上界 **n**，钳制而非报错 |
| `:157` | `n = np.PyArray_DIMS(x)[0]` | `n` 是被拟合数据点数 = 本入口的 **n_qc**（`lowess(y, t_fit)`，`y` 只有 QC 行） |
| `:179` | `right_end = k` | 初始窗口右端 = k（半开区间 `[left_end, right_end)`） |
| `:176-177` | `i = 0` / `last_fit_i = -1`、`:179` | **无 `n < 2` 专门分支**：`n=1, frac=1.0` 时 `k=1`（`k<2→2` 后仍为 2 > n=1，**上界把 k 拉回 1**），实测该组合下 `k=1`（表2） |
| `:174` | `it += 1 # Add one to it for initial run.` | `it` 是**追加**的稳健重加权次数，总拟合遍数 = `it+1` |

包装层 `statsmodels/nonparametric/smoothers_lowess.py`：`:38-39` 文档「frac : Between 0 and 1. The fraction of the data used when estimating each y-value.」；
`:85`「estimating the `smooth` y_i by taking the **frac\*N closest points**」——**官方文档页没有写 `ceil`，也没有写 k 的任何分档规则**；
`:237-239` 实际调用 `_lowess(y, x, x, np.ones_like(x), frac=frac, it=it, delta=delta, given_xvals=False)`（本入口 `frac=0.67`、`it=3`、`delta=0`、`missing='drop'`）。

**结论（真实公式）**：
`k = int(frac × n_qc + 1e-10)`，随后 `k = 2 if k < 2 else (n_qc if k > n_qc else k)`。
`1e-10` 是**浮点容差**（如 `frac=2/3, n=3` 得 `2.0000000000…` 时不掉档），**不是向上取整**。

### 5.2 探针实测（`probe_lowess_neighbors.out`）

复刻公式 `k_formula`，并用编译产物导出的 `update_neighborhood(x, xval, n, 0, k)` 观测**每个拟合点实际窗口长度** `right_end-left_end`
（`calculate_weights` 是 `cdef`、`.so` 未导出，故以窗口长度观测；等间距 `x` 下窗口内各点 tricube 权重为正）。

**表1 `k = clip(int(frac·n+1e-10), 2, n)` vs `ceil(frac·n)`**（观测窗口长度与公式**逐格一致**，断言通过）

| n_qc | frac | frac·n | int(…+1e-10) | **实际 k** | `ceil` 会给 | ceil 偏差 | 观测窗口长度 |
|---|---|---|---|---|---|---|---|
| 3 | 0.10 | 0.30 | 0 | **2** | 1 | −1 | {2} |
| 3 | 0.50 | 1.50 | 1 | **2** | 2 | 0 | {2} |
| 3 | 0.67 | 2.01 | 2 | **2** | 3 | **+1** | {2} |
| 3 | 0.90 | 2.70 | 2 | **2** | 3 | **+1** | {2} |
| 3 | 1.00 | 3.00 | 3 | **3** | 3 | 0 | {3} |
| 5 | 0.10 | 0.50 | 0 | **2** | 1 | −1 | {2} |
| 5 | 0.50 | 2.50 | 2 | **2** | 3 | **+1** | {2} |
| 5 | 0.67 | 3.35 | 3 | **3** | 4 | **+1** | {3} |
| 5 | 0.90 | 4.50 | 4 | **4** | 5 | **+1** | {4} |
| 5 | 1.00 | 5.00 | 5 | **5** | 5 | 0 | {5} |
| 8 | 0.10 | 0.80 | 0 | **2** | 1 | −1 | {2} |
| 8 | 0.50 | 4.00 | 4 | **4** | 4 | 0 | {4} |
| 8 | 0.67 | 5.36 | 5 | **5** | 6 | **+1** | {5} |
| 8 | 0.90 | 7.20 | 7 | **7** | 8 | **+1** | {7} |
| 8 | 1.00 | 8.00 | 8 | **8** | 8 | 0 | {8} |
| 10 | 0.10 | 1.00 | 1 | **2** | 1 | −1 | {2} |
| 10 | 0.50 | 5.00 | 5 | **5** | 5 | 0 | {5} |
| 10 | 0.67 | 6.70 | 6 | **6** | 7 | **+1** | {6} |
| 10 | 0.90 | 9.00 | 9 | **9** | 9 | 0 | {9} |
| 10 | 1.00 | 10.00 | 10 | **10** | 10 | 0 | {10} |

- 表中 20 组有 12 组与 `ceil` 不同。向上取整在 8 组多算 1 点，在 4 组少算 1 点（最小邻域为 2 点）。
- 上一轮记录「n_qc=8 时 0.90 与 1.00 等价」**被推翻**：k 分别 7 与 8；`lowess` 实测两者拟合值最大差
  1.19e-02 / 6.50e-03 / 1.22e-02（3 次随机试，带噪声数据，`it=3`）。

**表2 下界/上界与极小 n**（`int(...)` → 钳制后）

| n | frac | int(frac·n+1e-10) | 钳制后 k | 说明 |
|---|---|---|---|---|
| 2 | 0.1 | 0 | **2** | 下界生效（`k<2→2`）；此时 k=n，窗口恒覆盖全数据 |
| 3 | 0.1 / 0.3 | 0 | **2** | 下界生效 |
| 4 | 0.1/0.4 | 0 / 1 | **2** | 下界生效 |
| 5 | 0.1/0.2 | 0 / 1 | **2** | 下界生效 |
| 8 | 0.1/0.12 | 0 | **2** | 下界生效 |
| 10 | 0.05 | 0 | **2** | 下界生效 |
| 1 | 1.0 | 1 | **1** | `k<2→2` 后仍 2>n，**上界拉回 k=1**；本入口因 QC<3 拦掉，取不到 |
| 1 | 0.67 | 0 | **1** | 同上（下界先抬到 2、上界再压回 1） |
| 3 | 1.0 | 3 | **3** | 正常 |

- 上界 `k>n→n` 在 `0 < frac ≤ 1` 时**不可达**（`frac=1` 恰得 `k=n`）；它只对 `frac>1` 或极小 `n<2` 生效。
  本入口 `frac>1` 被共享函数先拒；`n<2` 被 `_MIN_QC=3` 先拒 ⇒ **本次改动不依赖上界在本入口的可见效果**。

**表2b 端点窗口（`update_neighborhood` 会夹住右端）**：n=8,k=5 时 8 个拟合点的窗口依次 `[0,5) [0,5) [0,5) [1,6) [2,7) [3,8) [3,8) [3,8)`，
长度恒 5、`radius` 4→4；n=3,k=2 为 `[0,2) [0,2) [1,3)`；n=10,k=2 为 `[0,2) [0,2) [1,3) … [8,10)`。⇒ **窗口长度恒为 k，但窗口位置在端点处被钳住**（不越界、不补点）。

**表3 n_qc=8、frac=0.90 vs 1.00**：`k(0.90)=7`、`k(1.00)=8`，拟合值最大差 6.5e-03–1.2e-02（**不等价**，推翻旧文案）。

**表4 n_qc=3 时不同 frac**：`k` 为 2（frac 0.1/0.34/0.50/0.67/0.90）或 3（frac=1.0）；
拟合值 6 组**两两全同**（相对 frac=0.67 的最大差 **0.0e+00**，`it=3`）；线性 `y` 与弯曲 `y=[1,3,1.2]` 下输出都等于原始 `y`（差 0.0e+00 / 2.2e-16）
这组结果只说明所测数据未出现明显平滑，不能据此推断所有三点序列的拟合效果。

**表5 frac 边界**：`frac=0.0` 与 `1e-9` 被 statsmodels **接受**（落到下界 k=2）；`frac=1.0000001` 与 `-0.1` → `ValueError: Lowess `frac` must be in the range [0,1]!`。
本入口因共享函数 `(0,1]` 校验（`__init__.py:89-93`）**先拒 `frac=0`**，statsmodels 的闭区间取不到。

**表6 邻域点数**。目标 `2 ≤ k ≤ n_qc` 时，`frac ≥ k/n_qc` 足以得到至少 k 点。精确点数按表 1 的公式计算。例如 8 个 QC 时，0.625 与 0.67 对应 5 点，0.75 对应 6 点。

**拟合差补充探针**（带噪声 `y`，`it=3`，相对 `frac=0.1` 的最大差）：n=5 时 frac 0.1/0.5/0.67 全同（k 均 2 或 3）、0.9→0.38、1.0→0.44；
n=8 时 0.1/0.5 不同（k 2 vs 4，差 0.79）；n=10 时 0.1→1.06（k 2 vs 10）。⇒ `frac` 的差异**只在跨档**时可见。

### 5.3 手册修订依据

用本机版本的源码及表 1–6 替代原来的向上取整推断。邻域大小与实际平滑效果分开说明。

### 5.4 未核实 / 已知限制（本项）

| # | 项 | 原因 | 现状 |
|---|---|---|---|
| W1 | `_smoothers_lowess.pyx` 与已编译 `.so` 的**逐字节一致性** | `.so` 无嵌入源码路径校验；本机未重新编译比对 | 以**探针观测**交叉验证（观测窗口长度与 pyx 公式 20/20 一致）⇒ 行为层面一致，源码层面只读 pyx |
| W2 | `calculate_weights` / `calculate_y_fit` 的权重细节（tricube、`reg_ok` 阈值 1e-12、`weighted_sqdev_x` 钳 1e-12） | 这两个函数是 `cdef`，`.so` 未导出，无法从 Python 直接调 | 本轮**不引用**其数值细节；`SKILL.md` 未新增相关断言 |
| W3 | 真实六步里 `trend`/`np.interp` 与相邻 `frac` 差异的**实际幅度** | 纪律禁止运行真实预处理/分析；只用 `lowess` 小数组探针（噪声 `N(0,0.3)`、`it=3`） | 仅作**定性**说明（「跨档才可见」），不写具体阈值；幅度随数据变化 |
| W4 | statsmodels 其它版本（0.14/0.13）的同一行是否相同 | 本机只装 0.15.0；未联网核旧版 | 明确标注「本机 statsmodels 0.15.0」；未外推 |
| W5 | `frac` 在 `n_qc` 很大（如数千）时 `1e-10` 是否仍能兜住浮点误差（相对量级） | 未做大 n 探针（限制在本轮只读小数组） | 未核实；`SKILL.md` 不写该情形 |
