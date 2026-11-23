# 图件契约编写指南

## 什么是图件契约

图件契约是在绘图前定义的三个核心字段，确保每张图都有明确的科学目的：

```python
{
    "core_conclusion": "这张图要证明什么",
    "panel_role": "这张图在证据链中的角色",
    "results_question": "这张图回答的 Results 级科学问题"
}
```

## 为什么需要契约

**问题：** 没有契约时，图表容易：
- 重复陈述同一结果（换个指标重画）
- 缺少科学逻辑（只是数据展示）
- 角色不清（不知道是主证据还是补充）

**解决：** 契约强制思考：
- 这张图的**唯一推理价值**是什么？
- 遮住这张图，**结论会变弱**吗？
- 这张图和其他图的**证据角色不同**吗？

## 三个字段的含义

### 1. core_conclusion（核心结论）

**定义：** 一句话说明这张图证明了什么。

**要求：**
- 包含动词（"验证"、"揭示"、"识别"）
- 具体而非笼统（不要只说"PCA 结果"）
- 10-50 字

**代谢组学示例：**

| 图类型 | 不好的结论 | 好的结论 |
|--------|-----------|---------|
| PCA | PCA 结果 | 三组样本在代谢组学层面呈现清晰分离 |
| Volcano | 差异代谢物 | 识别出 45 个显著差异表达代谢物 |
| KEGG Bubble | 通路富集 | 揭示脂质代谢和氨基酸代谢通路显著富集 |
| Heatmap | 热图 | 展示差异代谢物在样本间的表达模式 |

**推断逻辑（C 智能体自动）：**
1. 从 caption 提取第一句
2. 从 expected_observation 提取
3. 从图类型查表（见 `contract_inference.py`）

### 2. panel_role（面板角色）

**定义：** 这张图在证据链中的推理角色。

**可选值：**

| 角色 | 英文 | 含义 | 典型图类型 |
|------|------|------|-----------|
| 主要证据 | primary | 证明核心效应存在 | PCA, PLS-DA, Volcano |
| 对照/控制 | control | 排除混杂因素 | 空白对照, 阴性对照 |
| 正交验证 | orthogonal | 用另一种方法验证 | VIP, Heatmap, ROC |
| 机制解释 | mechanism | 解释为什么会这样 | KEGG, Network, Pathway |
| 适用边界 | boundary | 说明效应的适用范围 | 亚组分析, 浓度曲线 |
| 扰动实验 | perturbation | 攻击假设的压力测试 | 敲除实验, 剂量响应 |

**代谢组学典型搭配：**

**单一主证据图：**
```
Figure 1 (PCA) → primary
```

**完整证据链：**
```
Figure 1 (PCA) → primary       # 建立分组存在
Figure 2 (Volcano) → primary   # 识别差异代谢物
Figure 3 (VIP) → orthogonal    # 用另一种方法筛选
Figure 4 (KEGG) → mechanism    # 解释生物学意义
```

**推断逻辑（C 智能体自动）：**
1. 从图类型查表（PCA→primary, KEGG→mechanism）
2. 从 source_step（早期步骤→primary）
3. 从 purpose 关键词（"对照"→control, "验证"→orthogonal）

### 3. results_question（Results 级科学问题）

**定义：** 这张图回答的科学问题（通常来自 Results 段落）。

**要求：**
- 是问句（"是否"、"如何"、"有无"）
- 来自研究目标，不是数据描述
- 一张图通常回答一个问题

**示例：**

| 不好的问题 | 好的问题 |
|-----------|---------|
| PCA 结果如何？ | 不同品种的代谢物组成是否存在显著差异？ |
| 有多少差异代谢物？ | 哪些代谢物在处理组间显著差异表达？ |
| 通路富集分析 | 差异代谢物富集在哪些生物学通路？ |

**推断逻辑（C 智能体自动）：**
1. 从 plan.goal 提取问句
2. 从 fig.theme 提取
3. 兜底使用 goal 原文

## 使用方式

### 方式 1：A 智能体提供（未来）

在 `PlotSpec` 中直接提供：

```json
{
  "figure_id": "Figure 1",
  "plot_type": "pca",
  "core_conclusion": "三组样本在代谢组学层面呈现清晰分离",
  "panel_role": "primary",
  "results_question": "不同品种的代谢物组成是否存在显著差异"
}
```

### 方式 2：C 智能体推断（当前）

C 会自动推断缺失的字段：

```python
from agent_c.contract_inference import enrich_figure_contract

fig = {
    "plot_type": "volcano",
    "title": "Volcano Plot",
    "source_step": 2,
}
plan = {"goal": "识别差异代谢物"}

enriched = enrich_figure_contract(fig, plan)
# enriched["core_conclusion"] = "识别差异表达代谢物"
# enriched["panel_role"] = "primary"
# enriched["results_question"] = "识别差异代谢物"
```

### 方式 3：手动标注（高级用户）

在方案 JSON 中直接写入：

```json
{
  "required_visualization": [
    {
      "figure_id": "Figure 1",
      "plot_type": "pca",
      "core_conclusion": "用户指定的精确结论",
      "panel_role": "primary",
      "results_question": "用户指定的研究问题"
    }
  ]
}
```

## 契约审查清单

在生成图件后，检查：

- [ ] **唯一性**：遮住这张图，结论会变弱吗？
- [ ] **角色明确**：不同图的 panel_role 不同吗？
- [ ] **结论具体**：core_conclusion 包含动词和具体发现吗？
- [ ] **问题清晰**：results_question 是真正的科学问题吗？
- [ ] **证据链完整**：主证据→验证→机制的逻辑通顺吗？

## 常见错误

### ❌ 错误 1：重复的主证据

```
Figure 1 (PCA) → primary: "验证分组"
Figure 2 (PLS-DA) → primary: "验证分组"  ← 重复
```

**修正：**
```
Figure 1 (PCA) → primary: "验证分组"
Figure 2 (PLS-DA) → orthogonal: "用判别模型验证分组的可靠性"
```

### ❌ 错误 2：空洞的结论

```
core_conclusion: "PCA 结果"  ← 没说证明了什么
```

**修正：**
```
core_conclusion: "三组样本在 PC1-PC2 空间清晰分离"
```

### ❌ 错误 3：数据描述当问题

```
results_question: "火山图是什么样的？"  ← 不是科学问题
```

**修正：**
```
results_question: "哪些代谢物在处理组间显著差异表达？"
```

## 参考

- [nature-figure: Figure Contract](../../Documents/nature-skills-main/skills/nature-figure/references/figure-contract.md)
- [nature-figure: Multipanel Evidence Architecture](../../Documents/nature-skills-main/skills/nature-figure/references/multipanel-evidence-architecture.md)
- MOA 实现：`agent_c/contract_inference.py`
