"""
测试 MZmine 输出字段兼容性修复

验证点：
1. MZmine 'id' 列自动重命名为 'feature_id'
2. MZmine 'datafile:样本名:指标' 样本列前缀自动清理
3. CAMERA 字段标准化函数的防御性兜底处理
"""
import os
import tempfile

import pandas as pd
import pytest


def test_mzmine_standardize_id_to_feature_id():
    """测试 MZmine id → feature_id 重命名"""
    from src.tools.MZmine import _standardize_mzmine_feature_table

    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        # 模拟 MZmine 原始输出（仅 id 列，无 datafile 前缀）
        df = pd.DataFrame({
            "id": ["F1", "F2", "F3"],
            "mz": [100.5, 200.3, 300.1],
            "rt": [60.2, 120.5, 180.3],
            "area": [1000, 2000, 3000],
        })
        df.to_csv(f.name, index=False)
        csv_path = f.name

    try:
        # 执行标准化
        _standardize_mzmine_feature_table(csv_path)

        # 验证结果
        result = pd.read_csv(csv_path)
        assert "feature_id" in result.columns, "应存在 feature_id 列"
        assert "id" not in result.columns, "不应存在 id 列"
        assert list(result["feature_id"]) == ["F1", "F2", "F3"]
    finally:
        os.unlink(csv_path)


def test_mzmine_standardize_datafile_prefix_cleanup():
    """测试 MZmine datafile: 前缀清理和指标列筛选"""
    from src.tools.MZmine import _standardize_mzmine_feature_table

    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        # 模拟 MZmine 完整输出（id + datafile 前缀 + 多指标列）
        df = pd.DataFrame({
            "id": ["10", "11"],
            "mz": [246.185, 247.188],
            "rt": [0.0145, 0.0145],
            "height": [8.521e7, 1.512e7],
            "datafile:S1.mzML:area": [5.473e6, 9.097e5],
            "datafile:S1.mzML:height": [8.521e7, 1.512e7],
            "datafile:S1.mzML:rt": [0.0145, 0.0145],
            "datafile:S2.mzML:area": [3.2e6, 7.1e5],
            "datafile:S2.mzML:height": [6.3e7, 1.1e7],
            "datafile:S2.mzML:rt": [0.015, 0.016],
        })
        df.to_csv(f.name, index=False)
        csv_path = f.name

    try:
        # 执行标准化
        _standardize_mzmine_feature_table(csv_path)

        # 验证结果
        result = pd.read_csv(csv_path)

        # 1. 主键列重命名
        assert "feature_id" in result.columns
        assert "id" not in result.columns

        # 2. 样本列应只保留 area，清理前缀
        assert "S1.mzML" in result.columns, "应保留 S1 的 area 列，清理前缀"
        assert "S2.mzML" in result.columns, "应保留 S2 的 area 列，清理前缀"

        # 3. 其他指标列应被移除
        assert "datafile:S1.mzML:area" not in result.columns
        assert "datafile:S1.mzML:height" not in result.columns
        assert "datafile:S1.mzML:rt" not in result.columns
        assert "datafile:S2.mzML:area" not in result.columns

        # 4. 元数据列保留
        assert "mz" in result.columns
        assert "rt" in result.columns
        assert "height" in result.columns

        # 5. 数值正确性
        assert result.loc[0, "S1.mzML"] == pytest.approx(5.473e6)
        assert result.loc[1, "S2.mzML"] == pytest.approx(7.1e5)

    finally:
        os.unlink(csv_path)


def test_mzmine_standardize_already_standardized():
    """测试已标准化的文件跳过处理"""
    from src.tools.MZmine import _standardize_mzmine_feature_table

    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        # 已标准化的格式（feature_id + 无 datafile 前缀）
        df = pd.DataFrame({
            "feature_id": ["F1", "F2"],
            "mz": [100.5, 200.3],
            "rt": [60.2, 120.5],
            "S1.mzML": [1000, 2000],
            "S2.mzML": [1500, 2500],
        })
        df.to_csv(f.name, index=False)
        csv_path = f.name
        original_mtime = os.path.getmtime(csv_path)

    try:
        # 执行标准化（应跳过）
        _standardize_mzmine_feature_table(csv_path)

        # 验证：文件内容不变
        result = pd.read_csv(csv_path)
        assert "feature_id" in result.columns
        assert "id" not in result.columns
        assert "S1.mzML" in result.columns
        assert list(result["feature_id"]) == ["F1", "F2"]

    finally:
        os.unlink(csv_path)


def test_camera_parse_peak_table_fallback_datafile_cleanup():
    """测试 CAMERA _parse_peak_table_csv 的防御性 datafile 前缀清理"""
    from src.tools.step3_redundant_feature_filtering import _parse_peak_table_csv

    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        # 模拟未被 MZmine 标准化函数处理的残留格式
        df = pd.DataFrame({
            "id": ["F1", "F2"],
            "mz": [100.5, 200.3],
            "rt": [60.2, 120.5],
            "datafile:S1.mzML:area": [1000, 2000],
            "datafile:S1.mzML:height": [5000, 8000],
            "datafile:S2.mzML:area": [1500, 2500],
        })
        df.to_csv(f.name, index=False)
        csv_path = f.name

    try:
        # 执行 CAMERA 字段标准化
        result = _parse_peak_table_csv(csv_path)

        # 验证兜底处理生效
        assert "feature_id" in result.columns, "id 应映射为 feature_id"
        assert "id" not in result.columns
        assert "S1" in result.columns, "datafile 前缀应被清理"
        assert "S2" in result.columns
        assert "datafile:S1.mzML:area" not in result.columns
        assert "datafile:S1.mzML:height" not in result.columns, "规范视图避免保留重复定量列"

        # 验证必要列存在
        assert "mz" in result.columns
        assert "rt" in result.columns
        assert "intensity" in result.columns

    finally:
        os.unlink(csv_path)


def test_camera_parse_peak_table_xcms_format():
    """测试 CAMERA 解析 XCMS 标准格式（无需兜底处理）"""
    from src.tools.step3_redundant_feature_filtering import _parse_peak_table_csv

    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        # XCMS 标准输出格式
        df = pd.DataFrame({
            "feature_id": ["F001", "F002"],
            "mz": [150.5, 250.3],
            "rt": [90.2, 150.5],
            "into": [2000, 3000],  # XCMS 强度列名
        })
        df.to_csv(f.name, index=False)
        csv_path = f.name

    try:
        result = _parse_peak_table_csv(csv_path)

        # 验证标准格式正确解析
        assert "feature_id" in result.columns
        assert "mz" in result.columns
        assert "rt" in result.columns
        assert "intensity" in result.columns  # into → intensity 映射
        assert list(result["feature_id"]) == ["F001", "F002"]

    finally:
        os.unlink(csv_path)


def test_full_chain_mzmine_to_camera():
    """集成测试：MZmine → 标准化 → CAMERA 解析完整链路"""
    from src.tools.MZmine import _standardize_mzmine_feature_table
    from src.tools.step3_redundant_feature_filtering import _parse_peak_table_csv

    with tempfile.NamedTemporaryFile(mode='w', suffix='.csv', delete=False) as f:
        # MZmine 原始输出
        df = pd.DataFrame({
            "id": ["10", "11", "12"],
            "mz": [246.185, 247.188, 300.123],
            "rt": [0.0145, 0.0145, 0.02],
            "height": [8.521e7, 1.512e7, 2.1e6],
            "datafile:BK-2.mzML:area": [5.473e6, 9.097e5, 1.2e6],
            "datafile:BK-2.mzML:height": [8.521e7, 1.512e7, 2.1e6],
            "datafile:DY-1-1.mzML:area": [3.2e6, 7.1e5, 9.5e5],
            "datafile:DY-1-1.mzML:rt": [0.015, 0.016, 0.021],
        })
        df.to_csv(f.name, index=False)
        csv_path = f.name

    try:
        # Step 1: MZmine 标准化
        _standardize_mzmine_feature_table(csv_path)
        intermediate = pd.read_csv(csv_path)
        assert "feature_id" in intermediate.columns
        assert "BK-2.mzML" in intermediate.columns
        assert "DY-1-1.mzML" in intermediate.columns

        # Step 2: CAMERA 解析（应无需兜底处理）
        result = _parse_peak_table_csv(csv_path)
        assert "feature_id" in result.columns
        assert "mz" in result.columns
        assert "rt" in result.columns
        assert "intensity" in result.columns
        assert len(result) == 3

    finally:
        os.unlink(csv_path)


# ------------------------------------------------- 输入文件匹配（20260917 回归）


class TestGlobCaseInsensitiveFallback:
    """file_pattern 大小写不匹配不应中断流程。

    run_20260917_113745 实测：规划模型给 MZmine 写了 file_pattern="*.mzml"（小写），
    而 msconvert 产物扩展名是 .mzML；Linux 上 glob 大小写敏感 → 匹配为空 →
    工具抛"未找到匹配 *.mzml 的 .mzML 文件"，第 2 步失败、下游 6 步全部跳过。
    文件扩展名大小写不是科学语义，同一次运行里 .mzML 与 .mzml 指同一类文件。
    """

    def test_exact_match_takes_priority(self, tmp_path):
        from src.tools._shared import glob_ci

        (tmp_path / "A.mzML").write_text("x")
        (tmp_path / "B.mzml").write_text("x")
        result = glob_ci(str(tmp_path), "*.mzML")
        assert [os.path.basename(p) for p in result] == ["A.mzML"]

    def test_lowercase_pattern_falls_back(self, tmp_path):
        from src.tools._shared import glob_ci

        (tmp_path / "DY-1-1.mzML").write_text("x")
        (tmp_path / "BK-1.mzML").write_text("x")
        result = glob_ci(str(tmp_path), "*.mzml")
        assert [os.path.basename(p) for p in result] == ["BK-1.mzML", "DY-1-1.mzML"]

    def test_uppercase_pattern_falls_back(self, tmp_path):
        from src.tools._shared import glob_ci

        (tmp_path / "a.mzml").write_text("x")
        assert len(glob_ci(str(tmp_path), "*.MZML")) == 1

    def test_no_match_returns_empty_not_error(self, tmp_path):
        """真正缺文件时仍返回空，由调用方照常抛错——不掩盖真实失败。"""
        from src.tools._shared import glob_ci

        (tmp_path / "a.mzML").write_text("x")
        assert glob_ci(str(tmp_path), "*.raw") == []

    def test_missing_directory_returns_empty(self):
        from src.tools._shared import glob_ci

        assert glob_ci("/no/such/directory/xyz", "*.mzML") == []

    def test_directories_are_not_returned(self, tmp_path):
        """同名目录不应被当成输入文件。"""
        from src.tools._shared import glob_ci

        (tmp_path / "weird.mzml").mkdir()
        assert glob_ci(str(tmp_path), "*.mzML") == []


def test_mzmine_impl_uses_case_insensitive_matching():
    """MZmine 各入口必须走 glob_ci（而非裸 glob.glob），否则小写 pattern 会漏文件。"""
    import inspect

    from src.tools import MZmine

    for name in (
        "data_preprocessing_mzmine_impl",
        "peak_detection_mzmine_adap_impl",
        "peak_detection_mzmine_gridmass_impl",
        "align_features_mzmine_joint_aligner_impl",
    ):
        func = getattr(MZmine, name, None)
        if func is None:
            continue
        source = inspect.getsource(func)
        assert "glob_ci(input_abs, file_pattern)" in source, f"{name} 未使用 glob_ci"
        assert "glob.glob(os.path.join(input_abs, file_pattern))" not in source, \
            f"{name} 仍在使用大小写敏感的 glob.glob"


def test_openms_impl_uses_case_insensitive_matching():
    """OpenMS 侧的同类调用点也必须走 glob_ci（同一次修复，避免留同类缺口）。"""
    import inspect

    from src.tools import OpenMS

    offenders = []
    for name, func in vars(OpenMS).items():
        if not name.endswith("_impl") or not callable(func):
            continue
        try:
            source = inspect.getsource(func)
        except (OSError, TypeError):
            continue
        if "glob.glob(os.path.join(input_abs, file_pattern))" in source:
            offenders.append(name)
    assert not offenders, f"这些 OpenMS 入口仍使用大小写敏感的 glob.glob: {offenders}"
