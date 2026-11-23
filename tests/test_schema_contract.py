"""测试 Schema 契约机制"""
import sys
sys.path.insert(0, '/data2/luxiang/MOA_complete')

from src.tool_schema import (
    MZMINE_V4_ADAP_SCHEMA,
    XCMS_V3_SCHEMA,
    MOA_STANDARD_SCHEMA,
    is_schema_compatible,
    get_field_mapping,
)


def test_schema_registry():
    """测试 Schema 注册表完整性"""
    print("=" * 80)
    print("测试 Schema 注册表")
    print("=" * 80)

    assert MZMINE_V4_ADAP_SCHEMA.id_column == "feature_id", "MZmine schema 应使用 feature_id"
    assert XCMS_V3_SCHEMA.id_column == "feature_id", "XCMS schema 应使用 feature_id"
    assert MOA_STANDARD_SCHEMA.id_column == "feature_id", "MOA standard schema 应使用 feature_id"

    print("✅ Schema 注册表测试通过")


def test_mzmine_to_moa_compatibility():
    """测试 MZmine → MOA 标准格式兼容性"""
    print("\n" + "=" * 80)
    print("测试 MZmine → MOA 兼容性")
    print("=" * 80)

    assert is_schema_compatible(MZMINE_V4_ADAP_SCHEMA, MOA_STANDARD_SCHEMA), \
        "MZmine 应与 MOA 标准格式兼容"

    # 应该有映射规则
    mapping = get_field_mapping("mzmine_v4_adap", "moa_standard_v1")
    assert mapping is not None, "应存在 MZmine → MOA 的映射规则"
    assert mapping.mappings["feature_id"] == "feature_id", "feature_id 应映射到 feature_id"

    print("✅ MZmine → MOA 兼容性测试通过")


def test_xcms_to_moa_compatibility():
    """测试 XCMS → MOA 标准格式兼容性"""
    print("\n" + "=" * 80)
    print("测试 XCMS → MOA 兼容性")
    print("=" * 80)

    assert is_schema_compatible(XCMS_V3_SCHEMA, MOA_STANDARD_SCHEMA), \
        "XCMS 应与 MOA 标准格式兼容"

    mapping = get_field_mapping("xcms_v3", "moa_standard_v1")
    assert mapping is not None, "应存在 XCMS → MOA 的映射规则"

    print("✅ XCMS → MOA 兼容性测试通过")


def test_field_alias_lookup():
    """测试字段别名查找"""
    print("\n" + "=" * 80)
    print("测试字段别名查找")
    print("=" * 80)

    # MZmine: feature_id 的别名包括 id
    field = MZMINE_V4_ADAP_SCHEMA.get_field_by_name_or_alias("id")
    assert field is not None, "应能通过别名 'id' 找到字段"
    assert field.name == "feature_id", "找到的字段应是 feature_id"

    # MOA: feature_id 的别名包括 id
    field = MOA_STANDARD_SCHEMA.get_field_by_name_or_alias("id")
    assert field is not None, "应能通过别名 'id' 找到字段"
    assert field.name == "feature_id", "找到的字段应是 feature_id"

    print("✅ 字段别名查找测试通过")


def test_matching_id_does_not_prove_required_measurements():
    from src.tool_schema import FieldSchema, TableSchema

    source = TableSchema("id_only", "feature_id", [FieldSchema("feature_id", [], True, "id")], [])
    assert not is_schema_compatible(source, MOA_STANDARD_SCHEMA)


def test_mapping_cannot_claim_missing_source_fields():
    from src.tool_schema import FieldSchema, TableSchema

    source = TableSchema("mzmine_v4_adap", "feature_id", [FieldSchema("feature_id", [], True, "id")], [])
    assert not is_schema_compatible(source, MOA_STANDARD_SCHEMA)


if __name__ == "__main__":
    try:
        test_schema_registry()
        test_mzmine_to_moa_compatibility()
        test_xcms_to_moa_compatibility()
        test_field_alias_lookup()

        print("\n" + "=" * 80)
        print("✅ 所有 Schema 契约测试通过！")
        print("=" * 80)
        sys.exit(0)
    except AssertionError as e:
        print(f"\n❌ 测试失败: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ 测试错误: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
