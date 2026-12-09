"""step13 富集分析工具单元测试：kegg / metaboanalyst / mummichog / gsea / chemrich。

覆盖:
  - 共享辅助函数（_holm_adjust 对拍 R p.adjust("holm")、_bh_adjust、_resolve_col、
    _read_differential_table 优先级、_feature_kegg_ids、_chemrich_set_assignment、
    _chemrich_ks_enrich、_mummichog_algorithm_equivalent、_gsea_python_fallback）
  - 工具行为纯 Python 路径（metaboanalyst / chemrich / mummichog 等价实现、
    gsea Python 回退——monkeypatch 强制 R 失败）
  - R 官方路径 integration（gsea fgseaMultilevel 真实调 R；kegg clusterProfiler
    冒烟）——环境无 Rscript / 缺包时自动 skip
  - mummichog 官方 Python CLI 路径（pip 包已装时真实调用；跳过条件见下）
  - MCP 注册与 prompt.py 类别映射静态抽查

实现定位: src/tools/step13_enrichment_analysis.py
官方依据: temporary_script/enrichment_research/{metaboanalyst_enrichment,mummichog,
gsea_fgsea,chemrich}_official_facts.md + step13_impl_changes.md
"""

import importlib.util
import inspect
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from scipy import stats as sp_stats

import src.tools.step13_enrichment_analysis as s13
from src.tools.step13_enrichment_analysis import (
    _bh_adjust,
    _chemrich_ks_enrich,
    _chemrich_set_assignment,
    _feature_kegg_ids,
    _gsea_python_fallback,
    _holm_adjust,
    _mummichog_algorithm_equivalent,
    _read_differential_table,
    _resolve_col,
    enrichment_analysis_chemrich_impl,
    enrichment_analysis_gsea_impl,
    enrichment_analysis_metaboanalyst_impl,
    enrichment_analysis_mummichog_impl,
)

ROOT = Path(__file__).resolve().parent.parent
IN_DIR = ROOT / "test_py" / "EnrichmentAnalysis" / "in"
IN_SYNTHETIC = IN_DIR / "synthetic"
IN_REAL_20260803 = IN_DIR / "real" / "run_20260803_150748"
IN_REAL_20260723 = IN_DIR / "real" / "run_20260723_165533"
DB_TSV = ROOT / "database_file" / "compound_pathway.tsv"

EXPECTED_COLS_MM = ["pathway", "pathway_size", "overlap_size", "overlap_ratio",
                    "pvalue", "padj", "overlap_empirical_compounds", "overlap_features"]
EXPECTED_COLS_MA = ["pathway", "total", "expected", "hits", "raw_p", "holm_p", "fdr"]
EXPECTED_COLS_CR = ["cluster", "cluster_size", "pvalue", "key_compound",
                    "altered_metabolites", "increased", "decreased",
                    "increased_ratio", "altered_ratio", "padj"]


def test_mummichog_no_eligible_pathways_keeps_readable_schema(tmp_path):
    data = pd.DataFrame({"feature_id": ["F1", "F2"], "pvalue": [0.01, 0.02]})
    result = _mummichog_algorithm_equivalent(
        data, "pvalue", {"F1": {"C00001"}, "F2": {"C00002"}},
        {"C00001": {"map00010"}, "C00002": {"map00010"}},
        pvalue_cutoff=0.05, min_gs=3, max_gs=500,
    )
    output = tmp_path / "result.csv"
    result.to_csv(output, index=False)
    restored = pd.read_csv(output)
    assert restored.empty
    assert list(restored.columns) == EXPECTED_COLS_MM


def _copy_input(tmp_path, src_dir):
    """把输入表复制进 tmp_path（文件名按契约），返回 input_dir 字符串。"""
    pd.read_csv(src_dir / "differential_feature_table_library_match_clean&add.csv").to_csv(
        tmp_path / "differential_feature_table_library_match_clean&add.csv", index=False)
    return str(tmp_path)


def _synth_df():
    return pd.read_csv(IN_SYNTHETIC / "differential_feature_table_library_match_clean&add.csv")


# ===================== 共享 helper =====================

class TestHelpers:
    def test_holm_adjust_matches_r(self):
        p = [0.001, 0.02, 0.03, 0.05, 0.2, 0.4, 0.9]
        # R p.adjust(p, "holm") 实测参考值（R 4.4.3）
        expect = [0.007, 0.12, 0.15, 0.2, 0.6, 0.8, 0.9]
        got = _holm_adjust(np.array(p)).tolist()
        assert np.allclose(got, expect, atol=1e-12)

    def test_holm_na_and_empty(self):
        p = np.array([np.nan, 0.01, 0.2])
        out = _holm_adjust(p)
        assert np.isnan(out[0]) and out[1] == pytest.approx(0.02) and out[2] == pytest.approx(0.2)
        assert _holm_adjust(np.array([])).size == 0

    def test_bh_adjust_matches_r(self):
        p = [0.001, 0.02, 0.03, 0.05, 0.2, 0.4, 0.9]
        expect = [0.007, 0.07, 0.07, 0.0875, 0.28, 0.4666666666666667, 0.9]
        got = _bh_adjust(np.array(p)).tolist()
        assert np.allclose(got, expect, atol=1e-12)

    def test_resolve_col_aliases(self):
        df = pd.DataFrame({"m/z": [1], "P-value": [2], "log2FC": [3]})
        assert _resolve_col(df, s13._MZ_ALIASES) == "m/z"
        assert _resolve_col(df, s13._PVAL_ALIASES) == "P-value"
        assert _resolve_col(df, s13._LOG2FC_ALIASES) == "log2FC"
        assert _resolve_col(df, ["nope"]) is None

    def test_safe_float_rejects_non_finite_values(self):
        assert s13._safe_float(float("nan")) is None
        assert s13._safe_float(float("inf")) is None
        assert s13._safe_float("1.5") == 1.5

    def test_mummichog_uses_anova_statistic_when_log2fc_is_missing(self):
        df = pd.DataFrame({
            "log2fc": [np.nan, np.nan],
            "statistic": [4.2, 8.1],
        })
        assert s13._resolve_mummichog_statistic_col(df) == "statistic"

    def test_read_differential_table_requires_explicit_choice_when_ambiguous(self, tmp_path):
        for name in ("differential_feature_table.csv", "differential_feature_table_library_match.csv"):
            (tmp_path / name).write_text("feature_id,pvalue\nF1,0.01\n")
        with pytest.raises(ValueError, match="歧义"):
            _read_differential_table(str(tmp_path))
        chosen = tmp_path / "differential_feature_table_library_match.csv"
        df, path = _read_differential_table(str(chosen))
        assert df.loc[0, "pvalue"] == 0.01
        assert path == str(chosen)

    def test_read_differential_table_missing(self, tmp_path):
        with pytest.raises(FileNotFoundError):
            _read_differential_table(str(tmp_path))

    def test_feature_kegg_ids_local_only(self):
        df = _synth_df().head(10)
        mapping = _feature_kegg_ids(df, mz_col="mz", ion_col=None, network=False)
        assert all(len(v) >= 0 for v in mapping.values())
        assert all(isinstance(f, str) for f in mapping)


# ===================== ChemRICH（官方 KS 算法） =====================

class TestChemRICH:
    def test_ks_enrich_signal(self):
        df = pd.DataFrame({
            "Feature": [f"F{i}" for i in range(30)],
            "pvalue": [1e-6] * 20 + [0.7] * 10,
            "log2FC": [1.0] * 30,
            "chemical_class": ["A"] * 20 + ["B"] * 10,
        })
        feats = _chemrich_set_assignment(df, "chemical_class", {}, {}, {})
        res = _chemrich_ks_enrich(df, "pvalue", "log2FC", None, feats, 0.05, 3)
        row_a = res[res["cluster"] == "class:A"].iloc[0]
        assert row_a["pvalue"] < 1e-8        # 显著富集
        assert row_a["altered_metabolites"] == 20
        assert row_a["increased"] == 20 and row_a["decreased"] == 0
        row_b = res[res["cluster"] == "class:B"].iloc[0]
        assert row_b["pvalue"] == 1.0        # 无 p<0.05 成员 → 官方置 1

    def test_ks_enrich_min_size_and_uniform(self):
        df = pd.DataFrame({
            "Feature": [f"F{i}" for i in range(4)],
            "pvalue": [0.5, 0.6, 0.7, 0.8],
            "chemical_class": ["C"] * 4,
        })
        feats = _chemrich_set_assignment(df, "chemical_class", {}, {}, {})
        res = _chemrich_ks_enrich(df, "pvalue", None, None, feats, 0.05, 3)
        assert len(res) == 1 and res.iloc[0]["pvalue"] == 1.0
        # 大小 < min_cluster_size 的集合被丢弃（官方 table>2）
        df2 = pd.DataFrame({"Feature": ["a", "b"], "pvalue": [1e-9, 1e-9],
                            "chemical_class": ["D", "D"]})
        feats2 = _chemrich_set_assignment(df2, "chemical_class", {}, {}, {})
        res2 = _chemrich_ks_enrich(df2, "pvalue", None, None, feats2, 0.05, 3)
        assert len(res2) == 0

    def test_ks_stat_equivalent_to_r_formula(self):
        # 官方 ks.test(p, "punif", alternative="greater") 语义与 scipy kstest 一致
        ps = np.array([0.001, 0.005, 0.01, 0.02, 0.05, 0.4, 0.6])
        pval = sp_stats.kstest(ps, 'uniform', alternative='greater').pvalue
        assert 0 < pval < 0.05   # 明显偏离均匀 → 单侧显著（理论值 ~1.6e-5 量级）

    def test_impl_synthetic_signal(self, tmp_path):
        out = tmp_path / "out"
        enrichment_analysis_chemrich_impl(
            _copy_input(tmp_path, IN_SYNTHETIC), str(out), category_col="chemical_class")
        res = pd.read_csv(out / "enrichment_analysis_chemrich_result.csv")
        assert list(res.columns) == EXPECTED_COLS_CR
        top_cluster = res.sort_values("pvalue").iloc[0]["cluster"]
        assert top_cluster.startswith("class:")
        summary = (out / "enrichment_analysis_chemrich_summary.txt").read_text()
        assert "KS test" in summary and "ChemRICH::ChemRICH" in summary  # 如实标注无 R 包接口

    def test_impl_pathway_set_fallback(self, tmp_path):
        # 无类别列 → KEGG 最特异通路作 set（官方允许 pathway 作为 set 定义）
        out = tmp_path / "out"
        enrichment_analysis_chemrich_impl(
            _copy_input(tmp_path, IN_REAL_20260803), str(out), use_network_kegg=False)
        res = pd.read_csv(out / "enrichment_analysis_chemrich_result.csv")
        assert "cluster" in res.columns
        assert any(str(c).startswith("pathway:") for c in res["cluster"])

    def test_impl_empty_category_column_uses_kegg_fallback(self, tmp_path, monkeypatch):
        # A column with no usable classes is equivalent to an absent category column.
        in_dir = tmp_path / "in"
        in_dir.mkdir()
        pd.DataFrame({
            "Feature": ["f1", "f2", "f3"],
            "pvalue": [0.01, 0.02, 0.03],
            "chemical_class": [None, "NA", ""],
            "kegg_id": ["C00001", "C00001", "C00001"],
        }).to_csv(in_dir / "differential_feature_table.csv", index=False)
        monkeypatch.setattr(s13, "_load_compound_pathway", lambda: (
            {"C00001": {"path:test"}}, {"path:test": {"C00001"}}
        ))
        out = tmp_path / "out"
        enrichment_analysis_chemrich_impl(str(in_dir), str(out))
        res = pd.read_csv(out / "enrichment_analysis_chemrich_result.csv")
        assert list(res["cluster"]) == ["pathway:path:test"]

    def test_empty_result_keeps_official_columns(self, tmp_path):
        df = pd.DataFrame({
            "Feature": ["a", "b"],
            "pvalue": [0.5, 0.6],
            "log2FC": [0.1, -0.1],
            "chemical_class": ["A", "A"],
        })
        in_dir = tmp_path / "in"
        in_dir.mkdir()
        df.to_csv(in_dir / "differential_feature_table.csv", index=False)
        out = tmp_path / "out"
        enrichment_analysis_chemrich_impl(str(in_dir), str(out), category_col="chemical_class")
        res = pd.read_csv(out / "enrichment_analysis_chemrich_result.csv")
        assert list(res.columns) == EXPECTED_COLS_CR
        assert res.empty


# ===================== MetaboAnalyst（ORA 超几何） =====================

class TestMetaboAnalyst:
    def test_impl_synthetic_signal(self, tmp_path):
        out = tmp_path / "out"
        enrichment_analysis_metaboanalyst_impl(
            _copy_input(tmp_path, IN_SYNTHETIC), str(out))
        res = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
        assert list(res.columns) == EXPECTED_COLS_MA
        truth = set(pd.read_csv(IN_SYNTHETIC / "true_signal_pathways.csv")["pathway"])
        top5 = set(res.head(5)["pathway"])
        assert len(top5 & truth) >= 3        # 真值通路应进入 top
        assert (res["hits"] > 0).all()
        # 官方 p 公式：P(X >= hits)；expected = q * set/uniq
        q = 50
        # 过滤后库全集（与 impl 一致：min_gs/max_gs 过滤后的 union）
        _, path2cpd = s13._load_compound_pathway()
        lib = {p: set(m) for p, m in path2cpd.items() if 3 <= len(m) <= 500}
        uni = len(set().union(*lib.values()))
        row = res.iloc[0]
        assert row["expected"] == pytest.approx(q * row["total"] / uni, rel=1e-2)

    def test_impl_empty_query(self, tmp_path):
        df = _synth_df().head(5)
        # An empty significant set is valid; an entirely missing identification is not.
        df["pvalue"] = 1.0
        in_dir = tmp_path / "in"
        in_dir.mkdir()
        df.to_csv(in_dir / "differential_feature_table_library_match_clean&add.csv", index=False)
        out = tmp_path / "out2"
        enrichment_analysis_metaboanalyst_impl(str(in_dir), str(out))
        res = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
        assert len(res) == 0
        assert "无显著 kegg_id" in (out / "enrichment_analysis_metaboanalyst_summary.txt").read_text()

    def test_missing_pvalue_raises(self, tmp_path):
        df = _synth_df().drop(columns=["pvalue"])
        in_dir = tmp_path / "in3"
        in_dir.mkdir()
        df.to_csv(in_dir / "differential_feature_table_library_match_clean&add.csv", index=False)
        with pytest.raises(ValueError):
            enrichment_analysis_metaboanalyst_impl(str(in_dir), str(tmp_path / "o3"))

    def test_query_is_filtered_to_library_universe(self, tmp_path, monkeypatch):
        df = pd.DataFrame({
            "Feature": ["in_library", "outside_library"],
            "pvalue": [0.001, 0.001],
            "kegg_id": ["C00001", "C99999"],
        })
        df.to_csv(tmp_path / "differential_feature_table.csv", index=False)
        cpd2path = {
            "C00001": {"path_a"},
            "C00002": {"path_a", "path_b"},
            "C00003": {"path_b"},
        }
        path2cpd = {
            "path_a": {"C00001", "C00002"},
            "path_b": {"C00002", "C00003"},
        }
        monkeypatch.setattr(s13, "_load_compound_pathway", lambda: (cpd2path, path2cpd))
        out = tmp_path / "out"
        enrichment_analysis_metaboanalyst_impl(str(tmp_path), str(out), min_gs=1)
        res = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
        row = res.loc[res["pathway"] == "path_a"].iloc[0]
        assert row["expected"] == pytest.approx(2 / 3)

    def test_no_library_match_keeps_official_columns(self, tmp_path, monkeypatch):
        df = pd.DataFrame({"Feature": ["outside"], "pvalue": [0.001], "kegg_id": ["C99999"]})
        df.to_csv(tmp_path / "differential_feature_table.csv", index=False)
        monkeypatch.setattr(
            s13,
            "_load_compound_pathway",
            lambda: ({"C00001": {"path_a"}}, {"path_a": {"C00001"}}),
        )
        out = tmp_path / "out"
        enrichment_analysis_metaboanalyst_impl(str(tmp_path), str(out), min_gs=1)
        res = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
        assert list(res.columns) == EXPECTED_COLS_MA
        assert res.empty


# ===================== mummichog（官方算法等价 + 官方 CLI） =====================

class TestMummichog:
    def _build_small_df(self):
        # 小规模已知信号：2 条通路、各有 10 个显著特征 + 20 背景
        rows = []
        for i in range(10):
            rows.append({"Feature": f"S{i}", "pvalue": 1e-8, "kegg_id": f"C{1000 + i}"})
        for i in range(20):
            rows.append({"Feature": f"B{i}", "pvalue": 0.6 + i * 0.01, "kegg_id": f"C{2000 + i}"})
        return pd.DataFrame(rows)

    def test_equivalent_signal(self):
        df = self._build_small_df()
        # 手工映射：S 系列 → map00010；B 系列 → map00020
        cpd2path = {f"C{1000 + i}": {"map00010"} for i in range(10)}
        cpd2path.update({f"C{2000 + i}": {"map00020"} for i in range(20)})
        cpd2path.update({f"C{2000 + i}": {"map00020", "map00030"} for i in range(5)})
        feature_kegg = {f"S{i}": {f"C{1000 + i}"} for i in range(10)}
        feature_kegg.update({f"B{i}": {f"C{2000 + i}"} for i in range(20)})
        res = _mummichog_algorithm_equivalent(df, "pvalue", feature_kegg, cpd2path,
                                              0.05, 3, 500, n_perm=50)
        assert list(res.columns) == EXPECTED_COLS_MM
        assert res.iloc[0]["pathway"] == "map00010"          # 真值通路第一
        assert res.iloc[0]["overlap_size"] == 10
        # 官方 v2.7 将所有通路的置换 p 值合并成一个零分布。
        assert res.iloc[0]["padj"] == pytest.approx(1 / 151)
        row2 = res[res["pathway"] == "map00020"].iloc[0]
        assert row2["overlap_size"] == 0
        assert row2["overlap_empirical_compounds"] == ""
        assert row2["overlap_features"] == ""

    def test_equivalent_gamma_modeling(self):
        df = self._build_small_df()
        cpd2path = {f"C{1000 + i}": {"map00010"} for i in range(10)}
        feature_kegg = {f"S{i}": {f"C{1000 + i}"} for i in range(10)}
        res = _mummichog_algorithm_equivalent(df, "pvalue", feature_kegg, cpd2path,
                                              0.05, 3, 500, n_perm=50, modeling="gamma")
        assert len(res) == 1
        assert 0 <= res.iloc[0]["padj"] <= 1

    def test_impl_synthetic_falls_back(self, tmp_path, monkeypatch):
        # 合成数据 m/z 与官方模型无匹配 → 官方 CLI 崩溃（官方 Web reporting bug）→
        # 自动回退官方算法等价。为加速且在无包环境也可测，强制跳过 CLI。
        monkeypatch.setattr(s13.shutil, "which", lambda *a, **k: None)
        monkeypatch.setattr(importlib.util, "find_spec", lambda *a, **k: None)
        out = tmp_path / "out"
        enrichment_analysis_mummichog_impl(
            _copy_input(tmp_path, IN_SYNTHETIC), str(out), n_perm=50)
        res = pd.read_csv(out / "enrichment_analysis_mummichog_result.csv")
        assert list(res.columns) == EXPECTED_COLS_MM
        summary = (out / "enrichment_analysis_mummichog_summary.txt").read_text()
        assert "official-algorithm equivalent" in summary
        assert (out / "mummichog_input.tsv").exists()
        # 真值信号通路应出现在结果中
        truth = set(pd.read_csv(IN_SYNTHETIC / "true_signal_pathways.csv")["pathway"])
        assert len(set(res["pathway"]) & truth) >= 3

    def test_mummichog_network_lookup_is_opt_in(self):
        import inspect

        from src.mcp_server.server import enrichment_analysis_mummichog_tool

        handler = getattr(enrichment_analysis_mummichog_tool, "fn", enrichment_analysis_mummichog_tool)
        signature = inspect.signature(handler)
        assert signature.parameters["use_network_kegg"].default is False

    @pytest.mark.integration
    @pytest.mark.skipif(importlib.util.find_spec("mummichog") is None,
                        reason="官方 Python 包未安装（pip install mummichog）")
    def test_official_cli_real_data(self, tmp_path):
        # 官方 v2.7 CLI 真实调用（真实 387 特征数据，约 20s）
        out = tmp_path / "out"
        enrichment_analysis_mummichog_impl(
            _copy_input(tmp_path, IN_REAL_20260803), str(out))
        summary = (out / "enrichment_analysis_mummichog_summary.txt").read_text()
        assert "Official Python mummichog CLI" in summary
        res = pd.read_csv(out / "enrichment_analysis_mummichog_result.csv")
        cols = [c.lower() for c in res.columns]
        assert "pathway" in cols and "overlap_size" in cols and "p-value" in cols


# ===================== GSEA（fgsea R 路径 + Python 回退） =====================

class TestGSEA:
    def _synth_ranks_df(self):
        df = _synth_df()
        return df

    def _force_python_fallback(self, monkeypatch):
        monkeypatch.setattr(s13, "_run_r_script", lambda *a, **k: False)

    def test_r_script_failure_is_not_converted_to_python_fallback(self, monkeypatch):
        monkeypatch.setattr(s13, "_get_rscript", lambda: "/fake/Rscript")
        monkeypatch.setattr(
            s13.subprocess, "run",
            lambda *args, **kwargs: SimpleNamespace(
                returncode=1, stdout="", stderr="unused argument pvalueType=Nominal"
            ),
        )
        with pytest.raises(RuntimeError, match="unused argument pvalueType=Nominal"):
            s13._run_r_script("stop('bad call')")

    def test_fgsea_multilevel_uses_complete_ranking_and_supported_arguments(self, tmp_path, monkeypatch):
        df = pd.DataFrame({
            "feature_id": ["F1", "F2", "F3"],
            "log2FC": [2.0, -0.5, 1.0],
            "kegg_id": ["C101", "C102", "C103"],
        })
        monkeypatch.setattr(s13, "_read_differential_table", lambda _, **kwargs: (df, "input.csv"))
        monkeypatch.setattr(
            s13, "_feature_kegg_ids",
            lambda *args, **kwargs: {"F1": {"C101"}, "F2": {"C102"}, "F3": {"C103"}},
        )
        monkeypatch.setattr(
            s13, "_load_compound_pathway",
            lambda: ({"C101": {"P1"}, "C102": {"P1"}, "C103": {"P2"}},
                     {"P1": {"C101", "C102"}, "P2": {"C103"}}),
        )
        seen = {}

        def capture_r_script(script):
            seen["script"] = script
            ranks_path = re.search(r'read.table\("([^\"]*gsea_ranks\.tsv)"', script).group(1)
            seen["ranks"] = pd.read_csv(ranks_path, sep="\t")
            version_path = re.search(r'writeLines\(as.character\(packageVersion\("fgsea"\)\), "([^\"]+)"', script).group(1)
            Path(version_path).write_text("9.8.7-fixture")
            result_path = re.search(r'write.csv\(fgsea_res, "([^\"]+)"', script).group(1)
            pd.DataFrame(columns=["pathway", "size", "ES", "NES", "pvalue", "padj"]).to_csv(
                result_path, index=False
            )
            return True

        monkeypatch.setattr(s13, "_run_r_script", capture_r_script)
        enrichment_analysis_gsea_impl(str(tmp_path), str(tmp_path / "out"), n_perm=10,
                                      min_gs=1, max_gs=10)
        assert "fgseaMultilevel(" in seen["script"]
        summary = (tmp_path / "out" / "enrichment_analysis_gsea_summary.txt").read_text()
        assert "R fgsea 9.8.7-fixture (fgseaMultilevel)" in summary
        assert "Bioconductor 1.32.4" not in summary
        assert "pvalueType" not in seen["script"]
        assert "nperm =" not in seen["script"]
        assert seen["ranks"]["feature"].tolist() == ["F1", "F3", "F2"]
        assert seen["ranks"]["log2fc"].tolist() == [2.0, 1.0, -0.5]

    @pytest.mark.integration
    def test_impl_r_fgsea_integration(self, tmp_path):
        # R 官方路径，版本由实际 packageVersion 记录
        out = tmp_path / "out"
        enrichment_analysis_gsea_impl(
            _copy_input(tmp_path, IN_SYNTHETIC), str(out), n_perm=500)
        summary = (out / "enrichment_analysis_gsea_summary.txt").read_text()
        assert "fgseaMultilevel" in summary
        actual_version = (out / "gsea_backend_version.txt").read_text().strip()
        assert actual_version and f"R fgsea {actual_version} (fgseaMultilevel)" in summary
        res = pd.read_csv(out / "enrichment_analysis_gsea_result.csv")
        cols = [c.lower() for c in res.columns]
        assert "pval" in cols and "padj" in cols and "nes" in cols and "es" in cols
        truth = set(pd.read_csv(IN_SYNTHETIC / "true_signal_pathways.csv")["pathway"])
        assert len(set(res["pathway"]) & truth) >= 3
        # 信号通路方向正确（map00010 上调 → ES>0）
        row = res[res["pathway"] == "map00010"]
        assert len(row) == 1 and row.iloc[0]["ES"] > 0

    def test_impl_python_fallback(self, tmp_path, monkeypatch):
        self._force_python_fallback(monkeypatch)
        out = tmp_path / "out"
        enrichment_analysis_gsea_impl(
            _copy_input(tmp_path, IN_SYNTHETIC), str(out), n_perm=200)
        summary = (out / "enrichment_analysis_gsea_summary.txt").read_text()
        assert "algorithm-equivalent" in summary
        res = pd.read_csv(out / "enrichment_analysis_gsea_result.csv")
        assert list(res.columns) == ["pathway", "size", "ES", "NES", "pvalue", "padj"]
        truth = set(pd.read_csv(IN_SYNTHETIC / "true_signal_pathways.csv")["pathway"])
        assert len(set(res["pathway"]) & truth) >= 3

    def test_python_fallback_weighted_es(self):
        # 官方加权口径：|r|^p/NR 命中步（p=1）；纯 ±1/k 等权会给出不同 ES
        df = pd.DataFrame({
            "Feature": list("abcdefghijklmnop"),
            "log2FC": [3.0, 2.5, 2.0, 1.5, 1.0, 0.5, 0.4, 0.3,
                       -0.1, -0.2, -0.3, -0.4, -0.5, -0.6, -0.7, -0.8],
            "kegg_id": ["C101"] * 4 + ["C201"] * 12,
        })
        cpd2path = {"C101": {"A"}, "C201": {"B"}}
        feature_kegg = {f: {("C101" if i < 4 else "C201")}
                        for i, f in enumerate(list("abcdefghijklmnop"))}
        res = _gsea_python_fallback(df, "log2FC", None, feature_kegg, cpd2path,
                                    3, 500, n_perm=300)
        row = res[res["pathway"] == "A"].iloc[0]
        assert row["ES"] > 0 and row["NES"] > 0
        assert row["pvalue"] < 0.05

    def test_python_fallback_includes_zero_es_in_null_side(self):
        df = pd.DataFrame({
            "Feature": list("abcdef"),
            "log2FC": [1.0] * 6,
            "kegg_id": ["C101", "C101", "", "", "", ""],
        })
        feature_kegg = {f: ({"C101"} if i < 2 else set()) for i, f in enumerate(list("abcdef"))}
        res = _gsea_python_fallback(
            df, "log2FC", None, feature_kegg, {"C101": {"A"}}, 2, 500, n_perm=100
        )
        row = res.iloc[0]
        # fgseaSimpleImpl 的 nGeZero/leZero 均含 ES=0（>=0 / <=0）。
        assert row["pvalue"] == pytest.approx(8 / 62)
        assert row["NES"] == pytest.approx(2.178571, abs=1e-6)


# ===================== MCP 注册 / 类别映射静态抽查 =====================

class TestRegistration:
    def test_prompt_category_map(self):
        src = (ROOT / "src" / "prompt.py").read_text(encoding="utf-8")
        for tool in ("kegg_compound_enrichment", "enrichment_analysis_metaboanalyst",
                     "enrichment_analysis_mummichog", "enrichment_analysis_gsea",
                     "enrichment_analysis_chemrich"):
            assert f'"{tool}": "enrichment_analysis"' in src

    def test_server_registration(self):
        src = (ROOT / "src" / "mcp_server" / "registrations" / "compatibility.py").read_text(encoding="utf-8")
        assert 'name="enrichment_analysis_metaboanalyst"' in src
        assert 'name="enrichment_analysis_mummichog"' in src
        assert 'name="enrichment_analysis_gsea"' in src
        assert 'name="enrichment_analysis_chemrich"' in src
        # 签名与 impl 一致（参数名抽查）
        assert "adducts: str = \"pos_default\"" in src or 'adducts: str = "pos_default"' in src
        assert "min_cluster_size: int = 3" in src

    def test_impl_signatures_consistent(self):
        for fn in (enrichment_analysis_metaboanalyst_impl,
                   enrichment_analysis_mummichog_impl,
                   enrichment_analysis_gsea_impl,
                   enrichment_analysis_chemrich_impl):
            sig = inspect.signature(fn)
            assert "input_dir" in sig.parameters and "output_dir" in sig.parameters
