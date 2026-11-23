# MOA 工具约束有向图与字段兼容性调研报告

**生成日期**: 2026-09-11  
**调研范围**: MOA_complete 全部已注册工具的输入输出契约与字段级兼容性  
**目的**: 识别工具间的字段映射问题，建立完整的兼容性约束有向图

---

## 一、约束有向图现状

### 1.1 核心组件

MOA 已经实现了**带类型约束的有向图**，核心组件包括：

#### **TypePlanner** (`src/type_planner.py`)
- 职责：确定性类型规划器，基于 artifact_type 进行工具链路可达性分析
- 核心方法：
  - `available(artifacts)`: 给定当前 artifacts，返回可执行的工具集
  - `reachable(artifacts)`: 计算可达的所有工具
  - `_strict_compatible(actual, expected)`: 类型兼容性检查

#### **工具目录** (`src/tool_catalog.json`)
- 100 行，定义 14 个阶段、99 个工具
- 每个工具声明：
  - `stage`: 所属阶段
  - `primary_input/primary_output`: 主要输入输出的 `artifact_type` 和 `parameter`
  - `additional_inputs`: 额外输入
  - `conditional_outputs`: 条件输出
  - `mcp_tools`: 对应的 MCP 工具名

#### **契约验证器** (`plan/validate_tools.py`)
- 验证工具目录与 MCP 注册表的一致性
- 编译语义计划 → MCP 计划
- 参数合法性检查

### 1.2 Artifact Type 类型链

从代码中提取的完整类型继承关系：

```
原始数据层
├─ raw_mass_spectrometry_directory (通用)
├─ thermo_raw_directory (Thermo 专用)
├─ bruker_tims_directory (Bruker 专用)
└─ openms_spectrometry_directory

格式转换层
├─ mzml_directory
├─ mzxml_directory
├─ centroided_mzml_directory (OpenMS Peak Picking)
└─ featurexml_directory (OpenMS 专用格式)

特征检测层
└─ feature_table_directory
    ├─ filtered_feature_table_directory (冗余过滤后)
    ├─ aligned_feature_table_directory (对齐后)
    ├─ imputed_feature_table_directory (缺失值填补后)
    └─ batch_corrected_feature_table_directory (批次校正后)

统计分析层
└─ statistical_result_directory
    ├─ differential_feature_directory
    └─ ranked_feature_directory

谱图与注释层
├─ mgf_file
├─ spectra_directory
├─ library_match_directory
├─ compound_annotation_directory
├─ annotated_feature_directory
└─ isotope_annotation_directory

网络分析层
├─ molecular_network_directory
├─ enhanced_molecular_network_directory
├─ network_edges_csv
└─ network_nodes_csv

生物学解释层
├─ enrichment_result_directory
├─ pathway_result_directory
└─ annotated_compound_directory
```

### 1.3 类型兼容性规则

TypePlanner 已实现的兼容性规则 (`_strict_compatible`)：

```python
# 继承关系（下游类型兼容上游类型）
feature_table_directory ← filtered/aligned/imputed/batch_corrected_feature_table_directory
mzml_directory ← centroided_mzml_directory
openms_spectrometry_directory ← mzml/mzxml/centroided_mzml_directory

# 宽松匹配
spectra_directory ← mgf_file
spectra_directory ← differential_feature_directory
mgf_file ← differential_feature_directory

# 目录到具体文件的兼容
differential_feature_table_csv ← statistical_result_directory
differential_feature_table_csv ← differential_feature_directory

# 注释结果的兼容
annotation_csv ← library_match_directory/compound_annotation_directory
annotated_feature_directory ← compound_annotation_directory/library_match_directory
```

---

## 二、字段级兼容性问题

### 2.1 问题根源

**类型系统粒度不足**：
- ✅ 检查了 artifact_type（目录级别）
- ❌ 未检查 schema（文件内部字段结构）
- ❌ 未检查 format version（工具版本差异）

### 2.2 发现的字段映射问题

#### **问题 1: MZmine → CAMERA (feature_id 不匹配)**

**MZmine ADAP 输出** (`peak_detection_mzmine_adap`):
```csv
area,rt,mz_range:min,mz_range:max,fragment_scans,rt_range:min,rt_range:max,mz,intensity_range:min,intensity_range:max,id,height,...
```
- 主键列名: `id`
- 位置: 第 11 列

**CAMERA 期望** (`redundant_feature_filtering_camera`):
```python
# step3_redundant_feature_filtering.py:315-316
elif col_lower in ["feature_id", "featureid", "id", "feature", "peak_id"]:
    col_map[col] = "feature_id"
```
- 期望列名: `feature_id` (首选) 或 `id` (兼容)
- **理论上应该兼容**，但实际失败原因：代码在 pandas 读取时直接访问 `df['feature_id']` 导致 KeyError

**解决方案**：
- CAMERA 已有字段映射函数 `_normalize_peak_table_columns()`
- 问题出在**调用时机**：某些代码路径跳过了标准化直接访问字段

#### **问题 2: XCMS → 下游工具 (feature_id 一致性)**

**XCMS 输出** (`data_preprocessing_xcms`):
```r
# XCMS.py:1018-1019
cbind(feature_id = rownames(feature_def), feature_def_export),
file.path(output_dir, "feature_definitions.csv")
```
- 主键列名: `feature_id` ✅
- 格式: 标准 XCMS feature table

**统计分析工具期望** (`statistical_analysis_mixomics`):
```python
# step8_statistical_analysis.py:862
_FEATURE_ID = "feature_id"
```
- 期望列名: `feature_id` ✅
- **完全兼容**

#### **问题 3: 不同工具的样本列命名差异**

**MZmine ADAP**:
```
datafile:DY-1-1.mzML:area, datafile:DY-1-1.mzML:rt, datafile:DY-1-1.mzML:height, ...
```
- 样本列前缀: `datafile:<sample>:<metric>`

**XCMS**:
```
DY-1-1.mzML, DY-1-2.mzML, ...
```
- 样本列名: 直接使用样本名

**统计分析工具**:
```python
# step8_statistical_analysis.py:918-923
df.columns = [_strip_ext(c) for c in df.columns]
sample_cols = [c for c in df.columns if c not in _META_COLS]
```
- 自动剥离文件扩展名 (`.mzML`, `.raw`)
- 排除元数据列 (`feature_id`, `mz`, `rt_med`)

---

## 三、工具链关键节点分析

### 3.1 数据转换阶段 (data_conversion)

| 工具 | 输入 | 输出 | 字段说明 |
|------|------|------|----------|
| msconvert | `raw_mass_spectrometry_directory` | `mzml_directory` | 无 CSV 输出，纯格式转换 |
| ThermoRawFileParser | `thermo_raw_directory` | `mzml_directory` | 同上 |
| OpenMS FileConverter | `openms_spectrometry_directory` | `mzml/mzxml_directory` | 同上 |

**兼容性**: ✅ 无字段问题

### 3.2 特征检测阶段 (feature_detection)

| 工具 | 输出主键列名 | 样本列命名 | 其他关键列 |
|------|-------------|-----------|-----------|
| **MZmine-ADAP** | `id` | `datafile:<sample>:<metric>` | `mz`, `rt`, `area`, `height` |
| **MZmine-GridMass** | `id` | `datafile:<sample>:<metric>` | 同上 |
| **XCMS-Centwave** | `feature_id` | `<sample>` | `mz`, `rt`, `into` (强度) |
| **KPIC** | `feature_id` | `<sample>` | `mz`, `rt`, `area` |
| **PITracer** | `feature_id` | `<sample>` | `mz`, `rt`, `intensity` |
| **OpenMS-FeatureFinderMetabo** | `id` | N/A (featureXML 格式) | 专用 XML 格式 |

**兼容性问题**:
- ❌ MZmine 使用 `id`，其他工具多使用 `feature_id`
- ❌ MZmine 样本列名带 `datafile:` 前缀
- ⚠️ OpenMS 输出 featureXML 格式，不是 CSV

### 3.3 冗余过滤阶段 (redundant_filtering)

| 工具 | 期望主键 | 字段标准化 | 处理逻辑 |
|------|---------|-----------|---------|
| **CAMERA** | `feature_id` (兼容 `id`) | ✅ `_normalize_peak_table_columns()` | 自动映射 `id` → `feature_id` |
| **RAMClust** | `feature_id` | ✅ 同上 | 同上 |
| **mzAnnotation** | `feature_id` | ✅ 同上 | 同上 |

**字段标准化映射** (`step3_redundant_feature_filtering.py:290-318`):
```python
col_map = {}
for col in df.columns:
    col_lower = col.strip().lower().replace("/", "").replace(" ", "_")
    if col_lower in ["mz", "mass", "precursor_mz", "mzmed", "mz_mean"]:
        col_map[col] = "mz"
    elif col_lower in ["rt", "retention_time", "rtmed", "rt_mean"]:
        col_map[col] = "rt"
    elif col_lower in ["feature_id", "featureid", "id", "feature", "peak_id"]:
        col_map[col] = "feature_id"  # ← 关键映射
    # ... 其他字段
df = df.rename(columns=col_map)
```

**兼容性**: ✅ 理论上兼容，但实际失败原因是**调用时机问题**

### 3.4 对齐阶段 (peak_alignment)

所有对齐工具都期望 `feature_id` 作为主键，兼容 `feature_table_directory` 的所有派生类型。

### 3.5 缺失值填补阶段 (missing_value_imputation)

| 工具 | 字段处理 | 特殊逻辑 |
|------|---------|---------|
| **kNN** | 自动处理 `compound` → `feature_id` | 剥离样本列前缀 `feature_table_` |
| **MissForest** | 同上 | 同上 |
| **Bayesian PCA** | 同上 | 同上 |

**字段适配** (`step6_missing_value_imputation.py:49-59`):
```python
if "compound" in df.columns:
    df = df.rename(columns={"compound": "feature_id"})

rename_map = {}
for c in df.columns:
    if c.startswith("feature_table_"):
        rename_map[c] = c[len("feature_table_"):]
df = df.rename(columns=rename_map)
```

**兼容性**: ✅ 主动适配多种格式

### 3.6 统计分析阶段 (statistical_analysis)

| 工具 | 期望格式 | 字段要求 |
|------|---------|---------|
| **mixOmics** | `feature_id,mz,rt_med,<samples>` | 严格要求 `feature_id` |
| **metaX** | 同上 | 同上 |
| **sklearn** | 同上 | 同上 |

**兼容性**: ⚠️ 严格要求 `feature_id`，不兼容 MZmine 的 `id`

---

## 四、实际失败案例分析

### 4.1 测试中的 CAMERA 失败

**执行链路**:
```
MZmine-ADAP → CAMERA → (失败)
```

**失败信息**:
```
Error executing tool redundant_feature_filtering_camera: 'feature_id'
```

**根本原因**:
1. MZmine 输出 `id` 列
2. CAMERA 的 `_normalize_peak_table_columns()` 可以映射 `id` → `feature_id`
3. **但是**：CAMERA 在某些代码路径（如 R 引擎调用）中直接读取 CSV 而跳过了 Python 的字段标准化
4. R 代码直接访问 `df$feature_id` 导致失败

**代码证据** (`step3_redundant_feature_filtering.py:771-777`):
```python
def _load_aligned_feature_table(input_dir: str) -> Tuple[pd.DataFrame, List[str]]:
    ft_path = os.path.join(input_dir, "feature_table.csv")
    if os.path.isfile(ft_path):
        ft = pd.read_csv(ft_path)  # ← 直接读取，未调用 _normalize_peak_table_columns
        if "feature_id" in ft.columns:
            ft["feature_id"] = ft["feature_id"].astype(str)
```

### 4.2 问题分层

| 层次 | 问题 | 影响 |
|------|------|------|
| **契约层** | `tool_catalog.json` 只声明 `artifact_type`，未声明 `schema` | 无法在规划阶段发现不兼容 |
| **验证层** | TypePlanner 只检查目录类型，不检查字段结构 | 运行时才发现错误 |
| **实现层** | 工具内部字段映射不一致，部分路径跳过标准化 | 间歇性失败 |

---

## 五、解决方案设计

### 5.1 短期修复 (治标)

#### 方案 A: 修复 CAMERA 字段映射调用

在所有读取 CSV 的路径插入标准化：
```python
def _load_aligned_feature_table(input_dir: str) -> Tuple[pd.DataFrame, List[str]]:
    ft_path = os.path.join(input_dir, "feature_table.csv")
    if os.path.isfile(ft_path):
        ft = _normalize_peak_table_columns(ft_path)  # ← 使用标准化函数
        # ...
```

**优点**: 最小改动，立即生效  
**缺点**: 治标不治本，其他工具可能有同样问题

#### 方案 B: MZmine 输出适配层

在 MZmine 工具包装器中统一重命名：
```python
def _post_process_mzmine_output(csv_path: str) -> None:
    """MZmine 输出后处理：id → feature_id"""
    df = pd.read_csv(csv_path)
    if "id" in df.columns and "feature_id" not in df.columns:
        df.rename(columns={"id": "feature_id"}, inplace=True)
        df.to_csv(csv_path, index=False)
```

**优点**: 从源头统一格式  
**缺点**: 增加 I/O 开销，可能破坏原始输出

### 5.2 中期改进 (治本)

#### 引入 Schema 契约

扩展 `tool_catalog.json`:
```json
{
  "keyword": "MZmine-ADAP",
  "primary_output": {
    "artifact_type": "feature_table_directory",
    "schema": {
      "format": "mzmine_v4_adap",
      "required_columns": ["id", "mz", "rt", "area", "height"],
      "id_column": "id",
      "sample_column_pattern": "datafile:{sample}:{metric}"
    }
  }
},
{
  "keyword": "CAMERA",
  "primary_input": {
    "artifact_type": "feature_table_directory",
    "schema": {
      "required_columns": ["feature_id", "mz", "rt"],
      "id_column": "feature_id",
      "field_mappings": {
        "mzmine_v4_adap": {"id": "feature_id"}
      }
    }
  }
}
```

#### 增强 TypePlanner

```python
def _strict_compatible(actual: dict, expected: dict) -> bool:
    # 类型检查
    if actual["artifact_type"] != expected["artifact_type"]:
        return False
    
    # Schema 检查
    if "schema" in expected:
        actual_schema = actual.get("schema", {})
        expected_schema = expected["schema"]
        
        # 检查主键列兼容性
        actual_id = actual_schema.get("id_column", "feature_id")
        expected_id = expected_schema.get("id_column", "feature_id")
        
        # 检查是否有映射规则
        if actual_id != expected_id:
            format_name = actual_schema.get("format", "")
            mappings = expected_schema.get("field_mappings", {})
            if format_name not in mappings:
                return False  # 不兼容且无映射
            if actual_id not in mappings[format_name]:
                return False  # 无对应映射
    
    return True
```

### 5.3 长期规划 (架构级)

#### 标准化中间格式

定义 **MOA Standard Feature Table Format v1.0**:
```csv
feature_id,mz,mzmin,mzmax,rt,rtmin,rtmax,area,height,<sample1>,<sample2>,...
```

所有工具输出后自动转换为标准格式：
- MZmine: `id` → `feature_id`, `datafile:S:area` → `S`
- XCMS: 已兼容
- OpenMS: featureXML → 标准 CSV

**优点**: 彻底解决兼容性问题  
**缺点**: 需要重构所有工具包装器

---

## 六、约束有向图完整结构

### 6.1 节点定义（工具）

每个工具节点包含：
```python
{
  "keyword": "工具名",
  "stage": "阶段名",
  "accepted_inputs": [
    {
      "artifact_type": "类型名",
      "schema": {
        "format": "格式标识",
        "required_columns": ["列1", "列2"],
        "id_column": "主键列名",
        "optional_columns": ["可选列"],
        "sample_column_pattern": "样本列命名规则"
      }
    }
  ],
  "outputs": [
    {
      "artifact_type": "输出类型",
      "schema": { /* 同上 */ }
    }
  ],
  "required_capabilities": ["外部依赖1", "外部依赖2"],
  "compatible_downstream_types": ["类型1", "类型2"],
  "runtime_requirements": {
    "min_memory_gb": 4,
    "requires_gpu": false,
    "external_tools": ["msconvert", "mzmine"]
  }
}
```

### 6.2 边的定义（兼容性）

边权重 = 兼容性等级：
- **1.0**: 完全兼容（字段完全匹配）
- **0.9**: 强兼容（有自动映射规则）
- **0.5**: 弱兼容（需要手动适配）
- **0.0**: 不兼容

### 6.3 完整有向图（精简版）

```
raw_mass_spectrometry_directory
  ├─[1.0]→ msconvert → mzml_directory
  │                      ├─[1.0]→ MZmine-ADAP → feature_table_directory[mzmine_v4]
  │                      │                         ├─[0.9]→ CAMERA[需映射] → filtered_*
  │                      │                         │                           ├─[1.0]→ kNN → imputed_*
  │                      │                         │                           └─[1.0]→ MetNormalizer → batch_corrected_*
  │                      │                         └─[0.5]→ mixOmics[需预处理] → statistical_result_directory
  │                      └─[1.0]→ XCMS-Centwave → feature_table_directory[xcms]
  │                                                  ├─[1.0]→ CAMERA → filtered_*
  │                                                  └─[1.0]→ mixOmics → statistical_result_directory
  └─[1.0]→ ThermoRawFileParser → mzml_directory (同上)

thermo_raw_directory
  └─[1.0]→ ThermoRawFileParser (厂商专用)
```

### 6.4 关键约束规则

1. **厂商约束**: `thermo_raw_directory` 只能用 ThermoRawFileParser 或 msconvert
2. **格式约束**: `featurexml_directory` 只能接 OpenMS 工具链
3. **字段约束**: `statistical_analysis_*` 严格要求 `feature_id` 主键
4. **样本列约束**: 统计工具期望 `<sample_name>` 格式，不接受 `datafile:` 前缀

---

## 七、建议优先级

### 高优先级（立即修复）
1. ✅ **修复 CAMERA 字段映射调用** - 所有 CSV 读取路径插入 `_normalize_peak_table_columns()`
2. ✅ **MZmine 输出后处理** - 在工具包装器中自动重命名 `id` → `feature_id`

### 中优先级（近期改进）
3. 📋 **引入 Schema 契约** - 扩展 `tool_catalog.json` 增加字段级声明
4. 📋 **增强 TypePlanner** - 实现字段级兼容性检查

### 低优先级（长期规划）
5. 🔮 **定义标准中间格式** - MOA Standard Feature Table Format v1.0
6. 🔮 **重构工具包装器** - 统一输出格式转换层

---

## 八、测试建议

### 单元测试
```python
def test_mzmine_camera_compatibility():
    """测试 MZmine → CAMERA 字段兼容性"""
    mzmine_output = create_mzmine_feature_table(id_column="id")
    camera_result = run_camera(mzmine_output)
    assert "feature_id" in camera_result.columns
    assert not camera_result.empty

def test_field_normalization():
    """测试字段标准化函数"""
    df = pd.DataFrame({"id": [1, 2], "mz": [100, 200]})
    normalized = _normalize_peak_table_columns(df)
    assert "feature_id" in normalized.columns
    assert "id" not in normalized.columns
```

### 集成测试
```python
def test_full_chain_mzmine_to_stats():
    """测试 MZmine → CAMERA → kNN → mixOmics 全链路"""
    # 模拟完整工作流
    chain = [
        ("msconvert", raw_dir),
        ("peak_detection_mzmine_adap", mzml_dir),
        ("redundant_feature_filtering_camera", feature_dir),
        ("feature_filtering_and_missing_value_imputation_knn", filtered_dir),
        ("statistical_analysis_mixomics", imputed_dir),
    ]
    for tool, input_dir in chain:
        result = run_tool(tool, input_dir)
        assert result.success
```

---

## 九、附录：工具字段映射矩阵

| 工具 | 主键列 | mz 列 | rt 列 | 强度列 | 样本列格式 |
|------|--------|-------|-------|--------|-----------|
| MZmine-ADAP | `id` | `mz` | `rt` | `height`, `area` | `datafile:{sample}:{metric}` |
| MZmine-GridMass | `id` | `mz` | `rt` | `height`, `area` | 同上 |
| XCMS-Centwave | `feature_id` | `mz` | `rt` | `into` | `{sample}` |
| KPIC | `feature_id` | `mz` | `rt` | `area` | `{sample}` |
| PITracer | `feature_id` | `mz` | `rt` | `intensity` | `{sample}` |
| CAMERA | `feature_id` ✅ | `mz` | `rt` | `intensity` | `{sample}` |
| RAMClust | `feature_id` ✅ | `mz` | `rt` | `intensity` | `{sample}` |
| kNN | `feature_id` ✅ | `mz` | `rt_med` | (矩阵) | `{sample}` |
| mixOmics | `feature_id` ✅ | `mz` | `rt_med` | (矩阵) | `{sample}` |

✅ = 期望此列名  
(矩阵) = 样本数据以宽表格式存储

---

**调研完成**  
**下一步**: 根据本报告实施短期修复方案
