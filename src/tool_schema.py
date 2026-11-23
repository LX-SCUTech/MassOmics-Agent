"""工具 Schema 契约定义与验证。

Schema 定义了工具输入输出的字段级结构，用于在规划阶段
检查工具链的字段兼容性。
"""
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass
class FieldSchema:
    """字段 Schema 定义"""
    name: str  # 标准字段名
    aliases: List[str]  # 别名列表
    required: bool  # 是否必需
    description: str  # 字段描述


@dataclass
class TableSchema:
    """表格 Schema 定义"""
    format_id: str  # 格式标识，如 "mzmine_v4", "xcms_v3"
    id_column: str  # 主键列名
    required_fields: List[FieldSchema]  # 必需字段
    optional_fields: List[FieldSchema]  # 可选字段
    sample_column_pattern: Optional[str] = None  # 样本列命名模式

    def get_field_by_name_or_alias(self, name: str) -> Optional[FieldSchema]:
        """根据字段名或别名查找字段"""
        name_lower = name.lower().strip()
        for field in self.required_fields + self.optional_fields:
            if field.name.lower() == name_lower:
                return field
            if any(alias.lower() == name_lower for alias in field.aliases):
                return field
        return None


@dataclass
class FieldMapping:
    """字段映射规则：从源格式到目标格式的字段名映射"""
    source_format: str
    target_format: str
    mappings: Dict[str, str]  # {source_field: target_field}


# ==================== 预定义 Schema ====================

# MZmine 4.x ADAP 输出格式
MZMINE_V4_ADAP_SCHEMA = TableSchema(
    format_id="mzmine_v4_adap",
    id_column="feature_id",  # 修复后使用 feature_id
    required_fields=[
        FieldSchema("feature_id", ["id", "peak_id"], True, "特征唯一标识"),
        FieldSchema("mz", ["mass"], True, "质荷比"),
        FieldSchema("rt", ["retention_time", "rtmed", "rt_med"], True, "保留时间（MZmine 分钟）"),
    ],
    optional_fields=[
        FieldSchema("area", ["peak_area"], False, "峰面积"),
        FieldSchema("height", ["intensity", "peak_height"], False, "峰高"),
        FieldSchema("mz_range:min", ["mzmin"], False, "m/z 最小值"),
        FieldSchema("mz_range:max", ["mzmax"], False, "m/z 最大值"),
    ],
    sample_column_pattern="datafile:{sample}:{metric}"
)

# XCMS 输出格式
XCMS_V3_SCHEMA = TableSchema(
    format_id="xcms_v3",
    id_column="feature_id",
    required_fields=[
        FieldSchema("feature_id", ["id", "peak_id"], True, "特征唯一标识"),
        FieldSchema("mz", ["mass", "mzmed"], True, "质荷比"),
        FieldSchema("rt_med", ["rt", "retention_time", "rtmed"], True, "保留时间（秒）"),
    ],
    optional_fields=[
        FieldSchema("into", ["intensity", "area"], False, "积分强度"),
        FieldSchema("maxo", ["height"], False, "最大强度"),
        FieldSchema("mzmin", [], False, "m/z 最小值"),
        FieldSchema("mzmax", [], False, "m/z 最大值"),
    ],
    sample_column_pattern="{sample}"
)

# MOA 标准格式（目标格式）
MOA_STANDARD_SCHEMA = TableSchema(
    format_id="moa_standard_v1",
    id_column="feature_id",
    required_fields=[
        FieldSchema("feature_id", ["id"], True, "特征唯一标识"),
        FieldSchema("mz", ["mass"], True, "质荷比"),
        FieldSchema("rt_med", ["rt", "retention_time", "rtmed"], True, "保留时间（秒）"),
    ],
    optional_fields=[
        FieldSchema("area", ["peak_area"], False, "峰面积"),
        FieldSchema("height", ["intensity", "peak_height"], False, "峰高"),
        FieldSchema("mzmin", [], False, "m/z 最小值"),
        FieldSchema("mzmax", [], False, "m/z 最大值"),
        FieldSchema("rtmin", [], False, "RT 最小值"),
        FieldSchema("rtmax", [], False, "RT 最大值"),
    ],
    sample_column_pattern="{sample}"
)

# ==================== 字段映射规则 ====================

FIELD_MAPPINGS = [
    FieldMapping(
        source_format="mzmine_v4_adap",
        target_format="moa_standard_v1",
        mappings={
            "feature_id": "feature_id",  # 修复后已标准化
            "mz": "mz",
            "rt": "rt_med",
            "area": "area",
            "height": "height",
        }
    ),
    FieldMapping(
        source_format="xcms_v3",
        target_format="moa_standard_v1",
        mappings={
            "feature_id": "feature_id",
            "mz": "mz",
            "rt": "rt_med",
            "into": "area",
            "maxo": "height",
        }
    ),
]

# ==================== Schema 注册表 ====================

SCHEMA_REGISTRY: Dict[str, TableSchema] = {
    "mzmine_v4_adap": MZMINE_V4_ADAP_SCHEMA,
    "mzmine_v4_gridmass": MZMINE_V4_ADAP_SCHEMA,  # GridMass 使用相同格式
    "xcms_v3": XCMS_V3_SCHEMA,
    "moa_standard_v1": MOA_STANDARD_SCHEMA,
}


def get_field_mapping(source_format: str, target_format: str) -> Optional[FieldMapping]:
    """获取两个格式间的字段映射规则"""
    for mapping in FIELD_MAPPINGS:
        if mapping.source_format == source_format and mapping.target_format == target_format:
            return mapping
    return None


def is_schema_compatible(source: TableSchema, target: TableSchema) -> bool:
    """Every required target field must be guaranteed by the source or a mapping.

    This describes conversion feasibility; runtime readers still validate values,
    measurement units and the actual sample matrix.
    """
    mapping = get_field_mapping(source.format_id, target.format_id)
    available = set()
    for field in source.required_fields:
        if not field.required:
            continue
        names = {field.name.lower().strip(), *(a.lower().strip() for a in field.aliases)}
        available.update(names)
        if mapping:
            available.update(value.lower().strip() for key, value in mapping.mappings.items()
                             if key.lower().strip() in names)
    targets = [field for field in target.required_fields if field.required]
    if not any(field.name == target.id_column for field in targets):
        if target.id_column.lower() not in available:
            return False
    return all(available & {field.name.lower().strip(), *(a.lower().strip() for a in field.aliases)}
               for field in targets)
