"""M8 工具注册表导出正确性测试（T8.9，FR-T0.2）。

用真实 FastMCP 注册表 + `_TOOL_CATEGORY_MAP` 验证：
- 全部注册工具名可被 M3 解析/校验（含 14 类全映射）
- 主干 7 步工具存在且类别正确
- 无缺类别（category=unknown）工具
"""

from src.tool_registry import get_tool_registry, reset_cache


def _registry():
    reset_cache()
    return get_tool_registry()


class TestRegistryExport:
    def test_all_tools_have_categories(self):
        reg = _registry()
        assert len(reg) >= 60
        unknown = [n for n, i in reg.items() if i.get("category") == "unknown"]
        assert unknown == []

    def test_mainline_7step_tools_present(self):
        reg = _registry()
        expected = {
            "convert_raw_to_mzml_msconvert": "data_conversion",
            "data_preprocessing_xcms": "data_preprocessing",
            "redundant_feature_filtering_camera": "redundant_feature_filtering",
            "feature_filtering_and_missing_value_imputation_knn": "missing_value_imputation",
            "statistical_analysis_mixomics": "statistical_analysis",
            "extract_differential_features": "differential_feature_extraction",
            "spectral_annotation": "library_matching",
        }
        for tool, cat in expected.items():
            assert tool in reg, f"主干工具缺失: {tool}"
            assert reg[tool]["category"] == cat

    def test_fourteen_categories_present(self):
        reg = _registry()
        cats = {i["category"] for i in reg.values()}
        for cat in ("data_conversion", "data_preprocessing", "peak_alignment",
                    "isotope_identification", "redundant_feature_filtering",
                    "missing_value_imputation", "batch_effect_correction",
                    "statistical_analysis", "differential_feature_extraction",
                    "library_matching", "de_novo_identification", "networking",
                    "enrichment_analysis", "pathway_analysis"):
            assert cat in cats, f"缺失类别: {cat}"

    def test_denovo_tools_in_denovo_category(self):
        reg = _registry()
        for tool in ("deepmass_annotation", "sirius_annotation", "cfm_id_annotation"):
            assert tool in reg
            assert reg[tool]["category"] == "de_novo_identification"

    def test_tool_schema_fields(self):
        reg = _registry()
        info = reg["data_preprocessing_xcms"]
        for key in ("name", "description", "category", "params", "defaults"):
            assert key in info
        assert isinstance(info["params"], dict)
        assert isinstance(info["defaults"], dict)
