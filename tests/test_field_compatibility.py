"""测试工具间字段兼容性。

确保特征表在工具链中传递时字段名保持一致或正确映射。
"""
import os
import tempfile
import pandas as pd
import pytest


def test_mzmine_output_standardization():
    """测试 MZmine 输出标准化：id → feature_id"""
    from src.tools.MZmine import _standardize_mzmine_feature_table

    # 创建模拟 MZmine 输出
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        f.write("id,mz,rt,area,height\n")
        f.write("1,100.5,1.2,1000,500\n")
        f.write("2,200.3,2.5,2000,800\n")
        temp_path = f.name

    try:
        # 标准化
        _standardize_mzmine_feature_table(temp_path)

        # 验证
        df = pd.read_csv(temp_path)
        assert "feature_id" in df.columns, "应包含 feature_id 列"
        assert "id" not in df.columns, "不应包含 id 列"
        assert len(df) == 2

    finally:
        os.unlink(temp_path)


def test_camera_field_normalization():
    """测试 CAMERA 字段标准化函数"""
    from src.tools.step3_redundant_feature_filtering import _parse_peak_table_csv

    # 创建包含 'id' 列的测试数据
    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        f.write("id,mz,rt,intensity\n")
        f.write("1,100.5,1.2,1000\n")
        f.write("2,200.3,2.5,2000\n")
        temp_path = f.name

    try:
        # 标准化
        df = _parse_peak_table_csv(temp_path)

        # 验证
        assert "feature_id" in df.columns, "应包含 feature_id 列"
        assert "mz" in df.columns
        assert "rt" in df.columns
        assert "intensity" in df.columns

    finally:
        os.unlink(temp_path)


def test_mzmine_camera_integration():
    """测试 MZmine → CAMERA 集成兼容性"""
    import shutil
    from src.tools.MZmine import _standardize_mzmine_feature_table
    from src.tools.step3_redundant_feature_filtering import _parse_peak_table_csv

    # 创建模拟 MZmine 输出目录
    temp_dir = tempfile.mkdtemp()

    try:
        # 创建带 'id' 列的特征表（模拟 MZmine 输出）
        csv_path = os.path.join(temp_dir, "feature_table_adap_sample1.csv")
        df = pd.DataFrame({
            "id": [1, 2, 3],
            "mz": [100.5, 200.3, 300.1],
            "rt": [1.2, 2.5, 3.8],
            "area": [1000, 2000, 3000],
            "height": [500, 800, 1200],
        })
        df.to_csv(csv_path, index=False)

        # 标准化（模拟 MZmine 后处理）
        _standardize_mzmine_feature_table(csv_path)

        # 加载并验证（模拟 CAMERA 读取）
        result = _parse_peak_table_csv(csv_path)

        assert "feature_id" in result.columns
        assert len(result) == 3

    finally:
        shutil.rmtree(temp_dir)


def test_field_mapping_completeness():
    """测试字段映射覆盖所有常见变体"""
    from src.tools.step3_redundant_feature_filtering import _parse_peak_table_csv

    # 测试各种列名变体
    test_cases = [
        # (输入列名, 期望输出列名)
        ("id", "feature_id"),
        ("feature_id", "feature_id"),
        ("featureId", "feature_id"),
        ("peak_id", "feature_id"),
        ("mz", "mz"),
        ("mass", "mz"),
        ("precursor_mz", "mz"),
        ("rt", "rt"),
        ("retention_time", "rt"),
        ("rtmed", "rt"),
        ("intensity", "intensity"),
        ("height", "intensity"),
    ]

    for input_col, expected_col in test_cases:
        with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
            # 创建包含其他必需列的完整表
            if input_col in ["id", "feature_id", "featureId", "peak_id"]:
                f.write(f"{input_col},mz,rt,intensity\n")
                f.write("1,100,1.0,1000\n")
            elif input_col in ["mz", "mass", "precursor_mz"]:
                f.write(f"id,{input_col},rt,intensity\n")
                f.write("1,100,1.0,1000\n")
            elif input_col in ["rt", "retention_time", "rtmed"]:
                f.write(f"id,mz,{input_col},intensity\n")
                f.write("1,100,1.0,1000\n")
            elif input_col in ["intensity", "height"]:
                f.write(f"id,mz,rt,{input_col}\n")
                f.write("1,100,1.0,1000\n")
            temp_path = f.name

        try:
            df = _parse_peak_table_csv(temp_path)
            assert expected_col in df.columns, \
                f"'{input_col}' 应映射到 '{expected_col}'，实际列: {list(df.columns)}"
        finally:
            os.unlink(temp_path)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
