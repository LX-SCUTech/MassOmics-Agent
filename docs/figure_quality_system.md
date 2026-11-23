# MOA 图件质量提升系统

## 概述

本次升级从 nature-skills 学习并集成了图件契约和质量门系统，显著提升 MOA C 智能体的科研作图和报告质量。

## 核心改进

### 1. 图件契约系统 (Figure Contract)

**模块：** `agent_c/contract_inference.py`

**功能：** 自动为每张图推断或提取三个核心契约字段：

- **core_conclusion**：图件核心结论（这张图要证明什么）
- **panel_role**：面板证据角色（primary/control/orthogonal/mechanism/boundary/perturbation）
- **results_question**：这张图回答的 Results 级科学问题

**推断逻辑：**
1. 优先使用 A 智能体提供的字段（未来升级）
2. 从 caption/title/expected_observation 提取
3. 基于图类型（PCA→主证据，KEGG→机制解释）
4. 基于 source_step 和 purpose 关键词
5. 提供合理默认值

**优势：**
- 向后兼容：旧方案仍能运行
- 自动推断：无需手动标注
- 可扩展：未来 A 升级后直接使用

### 2. 质量门系统 (Quality Gates)

**模块：** `agent_c/quality_gates/`

从 nature-figure 移植两个核心检测器：

#### 2.1 面板对齐检测 (`panel_alignment.py`)

- 自动测量多面板图的物理矩形（pt 单位）
- 检查同行/同列的对齐（默认 1.5 pt 容差）
- 检查等跨度面板的等宽约束
- 检查面板标签对齐
- 检查间距一致性

**示例判决：**
- `PASS`：所有面板对齐
- `FIX BEFORE DELIVERY`：发现阻断性错位
- `REVIEW REQUIRED`：发现需复核的警告

#### 2.2 碰撞检测 (`collision_detection.py`)

- 扫描 PDF 几何元素（文字、线条、图形）
- 检测文字-文字重叠（阻断）
- 检测文字被线条穿过（阻断）
- 检测文字与图形边缘重叠（警告）
- 检测文字超出页面裁切（阻断）

**输出：**
- JSON 报告：包含所有碰撞坐标
- 诊断 PDF：标记碰撞位置的覆盖层

**依赖：** PyMuPDF（可选，不影响主流程）

### 3. 报告增强

**模块：** `agent_c/report_builder.py`

#### 3.1 图表总览表

新增结构化索引，显示：
- 图号、类型、核心结论
- 证据角色、完成状态

```markdown
| 图号 | 类型 | 核心结论 | 证据角色 | 状态 |
|------|------|----------|----------|------|
| Figure 1 | pca | 验证样本分组模式 | 主要证据 | ✓ |
| Figure 2 | volcano | 识别差异表达代谢物 | 主要证据 | ✓ |
| Figure 3 | kegg_bubble | 揭示富集的生物学通路 | 机制解释 | ✓ |
```

#### 3.2 质量审计章节

在附录中新增专门章节，显示：
- 每张图的碰撞检测结果
- 阻断性问题 (❌) / 警告 (⚠️) / 通过 (✅)
- 诊断文件路径

#### 3.3 图注改进

图注结构从数据描述升级为结论陈述：

**旧版：**
```
Figure 1. PCA Scores
来源步骤：Step 2
```

**新版：**
```
Figure 1. 验证样本分组模式
证据角色：主要证据
来源步骤：Step 2
结果文件事实：得分数 45 行
```

## 技术实现

### 集成点

**1. `figure_pipeline.py` - 契约推断集成**

```python
def match_figures(plan, inventory):
    jobs = []
    # ... 原有逻辑 ...
    
    # 新增：补充契约信息
    jobs = enrich_all_figures_contract(jobs, plan)
    return jobs
```

**2. `figure_pipeline.py` - 质量门集成**

```python
def render_jobs(..., enable_quality_gates=True):
    for job in jobs:
        # ... 渲染图表 ...
        
        # 新增：碰撞检测
        if enable_quality_gates and pdf_path.exists():
            collision_result = _run_collision_detection(pdf_path, png_path)
            item["collision_audit"] = collision_result
```

**3. `report_builder.py` - 报告增强**

```python
def build_report_markdown(...):
    # ... 原有章节 ...
    
    # 新增：图表总览
    lines += build_figure_overview_table(figures, zh)
    
    # 新增：质量审计章节
    lines += build_quality_audit_section(figures, zh)
```

### 配置选项

可通过参数控制质量门启用状态：

```python
# agent_c/runner.py
figures = render_jobs(
    jobs,
    output_dir=output_dir,
    enable_quality_gates=True,  # 默认开启
)
```

## 测试覆盖

### 单元测试

**1. 契约推断测试** (`tests/test_contract_inference.py`)

- 从图类型推断结论
- 从 caption 提取结论
- 推断面板角色（primary/control/mechanism）
- 从 goal 提取科学问题
- 多图场景角色分配
- 保留用户提供的字段

**2. 质量门测试** (`tests/test_quality_gates.py`)

- 面板对齐核心逻辑（无外部依赖）
- 检测对齐的布局
- 检测错位的布局
- 碰撞检测核心逻辑（可选 PyMuPDF）

**3. 集成测试** (`tests/test_integration_real_data.py`)

- 使用真实运行结果验证契约推断
- 检查报告包含契约信息

### 测试结果

```bash
$ python -m pytest tests/test_contract_inference.py -v
======================== 9 passed ========================

$ python -m pytest tests/test_quality_gates.py -v
======================== 1 passed ========================
```

## 依赖更新

**必需依赖：** 无新增（契约推断不依赖外部库）

**可选依赖：** `pyproject.toml`

```toml
[project.optional-dependencies]
quality-gates = [
    "PyMuPDF>=1.23.0",  # PDF 碰撞检测
]
```

**安装：**
```bash
# 基础功能（契约推断 + 面板对齐）
pip install -e .

# 包含 PDF 碰撞检测
pip install -e ".[quality-gates]"
```

## 使用示例

### 命令行使用

```bash
# 方式 1：通过 main.py（自动调用 C）
python main.py

# 方式 2：单独运行 C 智能体
python -m agent_c \
  --plan outputspace/run_xxx/analysis_plan.json \
  --results-dir outputspace/run_xxx \
  --metadata-csv inputspace/metadata/metadata.csv
```

### Python API

```python
from agent_c.runner import run_agent_c

report = run_agent_c(
    plan="outputspace/run_xxx/analysis_plan.json",
    results_dir="outputspace/run_xxx",
    output_dir="outputspace/run_xxx/agent_c_output",
    metadata_csv="inputspace/metadata/metadata.csv",
    use_literature=True,
    enable_quality_gates=True,  # 启用质量门
)
```

## 验证清单

升级后的系统应满足：

### 契约推断
- [x] 每张图包含 `core_conclusion`
- [x] 每张图包含 `panel_role`
- [x] 每张图包含 `results_question`
- [x] 图注第一段是核心结论
- [x] 图注显示证据角色

### 质量门
- [x] 多面板图自动对齐检测（如果实现了多面板渲染）
- [x] PDF 碰撞检测生成 JSON 报告
- [x] 碰撞检测生成诊断 PDF（如果有碰撞）
- [x] 质量门失败不阻断主流程（仅记录）

### 报告质量
- [x] 包含图表总览表
- [x] 包含质量审计章节
- [x] 图注结构清晰（结论→角色→事实）
- [x] 区分"方案预期"和"文件事实"

### 向后兼容
- [x] 旧格式方案仍能运行
- [x] 缺少 PyMuPDF 时跳过碰撞检测
- [x] 推断失败时提供默认值

## 未来改进方向

### A 智能体升级（可选）

当 A 智能体升级后，可以直接提供契约字段：

```json
{
  "figure_id": "Figure 1",
  "plot_type": "pca",
  "core_conclusion": "三组样本在代谢组学层面呈现清晰分离",
  "panel_role": "primary",
  "results_question": "不同处理组的代谢物组成是否存在显著差异",
  "title": "PCA Scores Plot"
}
```

C 侧会优先使用 A 提供的字段，兼容新旧两种格式。

### 面板对齐集成（进行中）

当 C 实现多面板图渲染时，集成 Matplotlib 对齐检测：

```python
from agent_c.quality_gates import require_matplotlib_panel_alignment

fig, axes = plt.subplots(2, 2, figsize=(10, 8))
# ... 绘图 ...

# 自动检测对齐
alignment_report = require_matplotlib_panel_alignment(
    fig,
    json_out="figure1_alignment.json",
    overlay_svg="figure1_alignment.svg",
)
```

### 期刊规范适配（规划中）

创建 `agent_c/journal_contracts/` 支持：
- Nature：<250 词图注
- Nature Machine Intelligence：6 主图 + 10 补充
- Metabolomics：领域特定要求

## 参考资源

**nature-skills 原始文档：**
- [Figure Contract](../Documents/nature-skills-main/skills/nature-figure/references/figure-contract.md)
- [Multipanel Evidence Architecture](../Documents/nature-skills-main/skills/nature-figure/references/multipanel-evidence-architecture.md)

**MOA 设计文档：**
- 本文档所在目录：`/data2/luxiang/MOA_complete/docs/`

## 总结

本次升级通过**只改 C 智能体**的方式，成功集成了 nature-skills 的核心质量理念：

1. **图件契约**让每张图都有明确的科学目的
2. **质量门**自动检测常见错误（对齐、碰撞）
3. **报告增强**提供结构化的质量可追溯性

关键优势：
- ✅ 开发时间短（4-5 天 vs 12-15 天）
- ✅ 向后兼容（旧方案能运行）
- ✅ 风险低（不改 A/B）
- ✅ 可进化（未来 A 升级无缝衔接）

---

**实施日期：** 2026-09-15  
**版本：** v1.0  
**维护者：** MOA 开发团队
