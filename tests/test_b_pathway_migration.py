"""05 pathway_enrichment 迁移：独立方法入口是既有实现，且真实算法行为保持。

覆盖：

1. 包/方法模块可独立导入；方法函数与生产者是**同一对象**（无第二份算法）。
2. 旧根目录入口与新入口指向同一实现（兼容导出）。
3. ORA 的超几何数值与 ``scipy.stats.hypergeom`` 独立参考一致；MetaboAnalyst ORA
   默认使用筛选后的库背景，也可接受显式观测背景；KEGG、HMDB、Reactome 和 BioCyc ORA
   接受显式观测背景。
4. GSEA 使用全部特征的数值排序（不以显著子集替代），结果表带 GSEA 自己的列。
5. 缺资源显式失败：缺 ID/p 值列、缺 KEGG 映射、缺数据库映射文件。
6. topology/network 缺少显式资源时抛出异常，且不写任何产物。
7. 源码级：本包没有复制算法；GSEA 不以 ORA 表结构输出。

所有用例离线、无真实 R：R/网络边界用替身阻断，替身结果只用于调用/错误路径，
不作为 R 数值算法已通过的证据。
"""
import importlib

import pandas as pd
import pytest
import scipy.stats

import src.tools.step13_enrichment_analysis as step13
import src.tools.step14_pathway_analysis as step14

METHOD_MODULES = ("ora", "gsea", "mummichog", "chemrich", "topology", "network")


# ---------------------------------------------------------------------------
# 1. 模块边界与函数身份
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name", METHOD_MODULES)
def test_method_module_imports_independently(name):
    package = importlib.import_module("src.tools.pathway_enrichment")
    module = importlib.import_module(f"src.tools.pathway_enrichment.{name}")
    assert module.__name__ == f"src.tools.pathway_enrichment.{name}"
    # 包导入时不聚合方法符号；方法按需显式导入。
    assert hasattr(package, "METHOD_MODULES")
    assert module.METHOD


def test_ora_is_thin_export_of_producers():
    from src.tools.pathway_enrichment import ora

    assert ora.kegg_ora is step14.pathway_analysis_kegg_impl
    assert ora.hmdb_ora is step14.pathway_analysis_hmdb_impl
    assert ora.reactome_ora is step14.pathway_analysis_reactome_impl
    assert ora.biocyc_ora is step14.pathway_analysis_biocyc_impl
    assert ora.metaboanalyst_ora is step13.enrichment_analysis_metaboanalyst_impl
    assert ora.METHOD == "ORA"


def test_gsea_mummichog_chemrich_are_thin_exports():
    from src.tools.pathway_enrichment import chemrich, gsea, mummichog

    assert gsea.gsea is step13.enrichment_analysis_gsea_impl
    assert mummichog.mummichog is step13.enrichment_analysis_mummichog_impl
    assert chemrich.chemrich is step13.enrichment_analysis_chemrich_impl
    assert (gsea.METHOD, mummichog.METHOD, chemrich.METHOD) == ("GSEA", "mummichog", "ChemRICH")


def test_old_root_entries_still_resolve_to_same_implementation():
    """旧公共名称保留为同一实现；没有复制第二套算法。"""
    from src.tools.pathway_enrichment import gsea, ora

    step14_again = importlib.import_module("src.tools.step14_pathway_analysis")
    step13_again = importlib.import_module("src.tools.step13_enrichment_analysis")
    assert ora.kegg_ora is step14_again.pathway_analysis_kegg_impl
    assert gsea.gsea is step13_again.enrichment_analysis_gsea_impl
    # 旧脚本仍然导出了其它既有入口（非本迁移范围，不得被删改）。
    assert callable(step13.enrichment_analysis_metaboanalyst_impl)
    assert callable(step14._run_ora_enricher)  # noqa: SLF001


# ---------------------------------------------------------------------------
# 离线隔离：禁止网络与真实子进程（autouse：所有用例共享同一屏蔽范围）
# ---------------------------------------------------------------------------
@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    """阻断生产者自身的 R/CLI/网络出口（不替换全局 socket，避免干扰 pytest 插件）。"""
    def forbidden(*args, **kwargs):
        raise AssertionError("these tests must not use network or real subprocesses")

    monkeypatch.setattr(step13, "_run_r_script", lambda script: False)
    # 禁用 mummichog 官方 CLI 探测，避免依赖本机是否安装。
    monkeypatch.setattr(step13.shutil, "which", lambda name, *a, **k: None)
    monkeypatch.setattr(step13, "_kegg_api_request", forbidden)
    # step14：R 子进程与 KEGG 在线接口同样被阻断；库映射解析返回缺省（不读真实文件）。
    monkeypatch.setattr(step14, "_kegg_rest", forbidden)
    monkeypatch.setattr(step14, "_get_rscript", forbidden)
    return tmp_path


def _write_table(directory, name, df):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    df.to_csv(path, index=False)
    return directory



# ---------------------------------------------------------------------------
# 3. ORA：真实超几何统计与库背景
# ---------------------------------------------------------------------------
def test_metaboanalyst_ora_default_matches_independent_hypergeometric_reference(monkeypatch, tmp_path):
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (
        {f"C0000{i}": {f"PWY_{'A' if i <= 3 else 'B'}"} for i in range(1, 7)},
        {"PWY_A": {"C00001", "C00002", "C00003"}, "PWY_B": {"C00004", "C00005", "C00006"}},
    ))
    table = pd.DataFrame({
        "feature_id": [f"F{i}" for i in range(6)],
        "mz": [100.0 + i for i in range(6)],
        "pvalue": [0.001, 0.002, 0.9, 0.9, 0.9, 0.9],
        "kegg_id": ["C00001", "C00002", "C00003", "C00004", "C00005", "C00006"],
    })
    input_dir = _write_table(tmp_path / "stats", "statistical_analysis_metax_result.csv", table)
    out = tmp_path / "out"
    step13.enrichment_analysis_metaboanalyst_impl(str(input_dir), str(out),
                                                 pvalue_cutoff=0.05, min_gs=3, max_gs=500)
    result = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
    assert list(result["pathway"]) == ["PWY_A"]  # 官方 hits>0 过滤：PWY_B 无命中不入表
    row = result.iloc[0]
    # 库背景 = 6 个化合物（全部库成员），查询 = 显著特征 kegg_id 去重（2 个）。
    expected_p = float(scipy.stats.hypergeom.sf(2 - 1, 6, 3, 2))
    assert row["total"] == 3 and row["hits"] == 2
    assert row["expected"] == pytest.approx(2 * (3 / 6))
    assert row["raw_p"] == pytest.approx(expected_p, rel=1e-6)
    assert 0.0 <= row["holm_p"] <= 1.0 and 0.0 <= row["fdr"] <= 1.0
    summary = (out / "enrichment_analysis_metaboanalyst_summary.txt").read_text(encoding="utf-8")
    assert "hypergeometric ORA" in summary


def test_metaboanalyst_ora_observed_universe_controls_statistics_and_audit(monkeypatch, tmp_path):
    compounds = [f"C0000{i}" for i in range(1, 9)]
    path_a = set(compounds[:4])
    path_b = set(compounds[4:])
    cpd2path = {cid: ({"PWY_A"} if cid in path_a else {"PWY_B"}) for cid in compounds}
    path2cpd = {"PWY_A": path_a, "PWY_B": path_b}
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (cpd2path, path2cpd))
    table = pd.DataFrame({
        "feature_id": [f"F{i}" for i in range(1, 6)],
        "pvalue": [0.001] * 5,
        "kegg_id": [*compounds[:4], "C99999"],
    })
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "observed"
    step13.enrichment_analysis_metaboanalyst_impl(
        str(input_dir), str(out), min_gs=1, max_gs=500,
        observed_universe=[f"cpd:{cid}" for cid in compounds],
    )
    result = pd.read_csv(out / "enrichment_analysis_metaboanalyst_result.csv")
    assert result["pathway"].tolist() == ["PWY_A"]
    row = result.iloc[0]
    assert row["total"] == 4 and row["hits"] == 4
    assert row["expected"] == pytest.approx(2.0)
    assert row["raw_p"] == pytest.approx(1 / 70, abs=1e-6)
    summary = (out / "enrichment_analysis_metaboanalyst_summary.txt").read_text(encoding="utf-8")
    for item in (
        "background_mode=observed_universe", "background_requested=8", "background_mapped=8",
        "query_requested=5", "query_in_background=4", "query_outside_background=1",
        "not asserted to match the remote MetaboAnalyst library counts",
    ):
        assert item in summary


def test_metaboanalyst_ora_rejects_observed_universe_without_mapped_compounds(monkeypatch, tmp_path):
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (
        {"C00001": {"PWY_A"}, "C00002": {"PWY_A"}},
        {"PWY_A": {"C00001", "C00002"}},
    ))
    table = pd.DataFrame({"feature_id": ["F1"], "pvalue": [0.001], "kegg_id": ["C00001"]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    with pytest.raises(ValueError, match="observed_universe.*没有交集"):
        step13.enrichment_analysis_metaboanalyst_impl(
            str(input_dir), str(tmp_path / "out"), min_gs=1, observed_universe=["C99999"]
        )


def test_metaboanalyst_mcp_forwards_observed_universe(monkeypatch, tmp_path):
    import asyncio

    from src.mcp_server.registrations.pathway_enrichment import register_pathway_enrichment
    from src.tools.pathway_enrichment import ora

    class FakeMcp:
        def __init__(self):
            self.tools = {}

        def tool(self, name, description):
            def register(function):
                self.tools[name] = function
                return function
            return register

    mcp = FakeMcp()
    register_pathway_enrichment(mcp)
    received = {}
    monkeypatch.setattr(ora, "metaboanalyst_ora", lambda **kwargs: received.update(kwargs))
    output = tmp_path / "output"
    output.mkdir()
    universe = ["C00001", "C00002"]
    asyncio.run(mcp.tools["pathway_enrichment_metaboanalyst_ora"](
        input_dir="stats", output_dir=str(output), parameters={"observed_universe": universe}
    ))
    assert received["observed_universe"] == universe


# ---------------------------------------------------------------------------
# 4. GSEA：完整数值排序（不以显著子集替代）
# ---------------------------------------------------------------------------
def test_gsea_ranks_every_feature_by_numeric_score(offline, monkeypatch, tmp_path):
    # 通路只包含排名全集的一半，确保路径命中不是“所有排序特征都在通路中”造成的。
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (
        {f"C0000{i}": {"PATH"} for i in range(4, 7)},
        {"PATH": {f"C0000{i}" for i in range(4, 7)}},
    ))
    table = pd.DataFrame({
        "feature_id": [f"F{i}" for i in range(1, 7)],
        "mz": [100.0 + i for i in range(1, 7)],
        "log2fc": [-3.0, -2.0, -1.0, 1.0, 2.0, 3.0],
        "pvalue": [0.9, 0.9, 0.9, 0.001, 0.002, 0.003],
        "kegg_id": [f"C0000{i}" for i in range(1, 7)],
    })
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    # R 路径被替身阻断（offline fixture）；使用生产者自带的 Python 官方算法等价实现。
    out = tmp_path / "out"
    step13.enrichment_analysis_gsea_impl(str(input_dir), str(out), min_gs=3, max_gs=500,
                                        n_perm=50, use_network_kegg=False)
    ranks = pd.read_csv(out / "gsea_ranks.tsv", sep="\t", dtype={"feature": str})
    # 全部 6 个特征按 log2FC 数值降序，包括不显著的特征（背景不能被截掉）。
    assert ranks["feature"].tolist() == ["F6", "F5", "F4", "F3", "F2", "F1"]
    assert ranks["log2fc"].tolist() == [3.0, 2.0, 1.0, -1.0, -2.0, -3.0]
    result = pd.read_csv(out / "enrichment_analysis_gsea_result.csv")
    assert {"pathway", "ES", "NES", "pvalue", "padj"} <= set(result.columns)
    # GSEA 结果不是 ORA 表：不得出现 ORA 的表结构。
    assert not {"GeneRatio", "BgRatio", "Count"} & set(result.columns)
    summary_line = [line for line in
                    (out / "enrichment_analysis_gsea_summary.txt").read_text(
                        encoding="utf-8").splitlines() if line.startswith("implementation:")]
    assert len(summary_line) == 1 and "GSEA" in summary_line[0]
    # 背景不能被截掉：排序全集仍是全部 6 个特征；通路仅含 F4..F6。
    assert result["pathway"].tolist() == ["PATH"]
    assert result["size"].tolist() == [3]


def test_gsea_nonnumeric_score_fails_explicitly(offline, monkeypatch, tmp_path):
    """非数值分数显式失败，不被静默当作 0 分排序，也不留下“看似成功”的产物。"""
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: ({}, {}))
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [1.0, 2.0],
                          "log2fc": ["up", 1.0], "pvalue": [0.1, 0.2],
                          "kegg_id": ["C00001", "C00002"]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="非数值"):
        step13.enrichment_analysis_gsea_impl(str(input_dir), str(out),
                                            use_network_kegg=False)
    # 校验先于任何产物写出：不存在结果表、排序表或摘要。
    assert not (out / "enrichment_analysis_gsea_result.csv").exists()
    assert not (out / "gsea_ranks.tsv").exists()
    assert not (out / "enrichment_analysis_gsea_summary.txt").exists()


def test_gsea_nonnumeric_score_fails_even_without_usable_mapping(offline, monkeypatch,
                                                                 tmp_path):
    """排序分数校验独立于映射：无可用 KEGG 映射时也应先报排序输入错误。"""
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [1.0, 2.0],
                          "log2fc": ["bad", "worse"], "pvalue": [0.1, 0.2],
                          "kegg_id": ["C00001", "C00002"]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    with pytest.raises(ValueError, match="非数值"):
        step13.enrichment_analysis_gsea_impl(str(input_dir), str(tmp_path / "out"),
                                            use_network_kegg=False)


@pytest.mark.parametrize("bad_score", [float("inf"), float("-inf")])
def test_gsea_nonfinite_score_fails_explicitly(offline, monkeypatch, tmp_path, bad_score):
    """±Inf 属非有限数值（fgsea 硬性要求），显式失败而非静默丢弃。"""
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (
        {"C00001": {"PATH"}, "C00002": {"PATH"}}, {"PATH": {"C00001", "C00002"}},
    ))
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [1.0, 2.0],
                          "log2fc": [bad_score, 1.0], "pvalue": [0.1, 0.2],
                          "kegg_id": ["C00001", "C00002"]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="非有限"):
        step13.enrichment_analysis_gsea_impl(str(input_dir), str(out),
                                            use_network_kegg=False)
    assert not (out / "enrichment_analysis_gsea_result.csv").exists()


def test_gsea_no_hit_writes_readable_zero_row_result(offline, monkeypatch, tmp_path):
    """无命中（无可用通路集合/无结果）仍写出带表头的零行结果表，且摘要区分 no-hit。

    结果表必须可被 pd.read_csv 读取（不是零字节）；状态 no_hit 不等同于计算失败。
    """
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (
        {f"C0000{i}": {"PATH"} for i in range(2, 7)},
        {"PATH": {f"C0000{i}" for i in range(1, 7)}},
    ))
    table = pd.DataFrame({
        "feature_id": [f"F{i}" for i in range(1, 7)],
        "mz": [100.0 + i for i in range(1, 7)],
        "log2fc": [-3.0, -2.0, -1.0, 1.0, 2.0, 3.0],
        "pvalue": [0.9] * 6,
        "kegg_id": [f"C0000{i}" for i in range(1, 7)],
    })
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    # min_gs=7 > 通路成员数 6 -> 没有任何通路进入检验 -> 零行结果。
    step13.enrichment_analysis_gsea_impl(str(input_dir), str(out), min_gs=7, max_gs=500,
                                        n_perm=20, use_network_kegg=False)
    result_path = out / "enrichment_analysis_gsea_result.csv"
    assert result_path.stat().st_size > 0
    result = pd.read_csv(result_path)
    assert result.empty
    assert list(result.columns) == ["pathway", "size", "ES", "NES", "pvalue", "padj"]
    summary = (out / "enrichment_analysis_gsea_summary.txt").read_text(encoding="utf-8")
    assert "status: no_hit" in summary
    assert "failed" not in summary


def test_gsea_python_fallback_empty_has_schema_without_usable_pathways(offline, tmp_path):
    """_gsea_python_fallback 无可用通路时返回带 schema 的空表（不触发下游 EmptyDataError）。"""
    df = pd.DataFrame({"feature_id": ["F1", "F2"], "log2fc": [1.0, -1.0]})
    res = step13._gsea_python_fallback(  # noqa: SLF001
        df, "log2fc", None, {"F1": {"C00001"}, "F2": {"C00002"}}, {}, 3, 500, 10)
    assert res.empty
    assert list(res.columns) == ["pathway", "size", "ES", "NES", "pvalue", "padj"]


def test_gsea_full_finite_numeric_ranking_is_preserved(offline, monkeypatch, tmp_path):
    """有限数值（含 0 与负值）全部参与排序；缺失分数被排除，但不会被当成 0 分。"""
    # 通路只含 F4,F5,F6；排名全集另有 F1,F2,F7，不能让全部排序特征产生通路命中。
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: (
        {f"C0000{i}": {"PATH"} for i in range(4, 7)},
        {"PATH": {f"C0000{i}" for i in range(4, 7)}},
    ))
    table = pd.DataFrame({
        "feature_id": ["F1", "F2", "F3", "F4", "F5", "F6", "F7"],
        "mz": [100.0 + i for i in range(1, 8)],
        "log2fc": [-2.5, 0.0, None, 1.25, "3.5", -0.5, 2],
        "pvalue": [0.9] * 7,
        "kegg_id": [f"C0000{i}" for i in range(1, 8)],
    })
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    step13.enrichment_analysis_gsea_impl(str(input_dir), str(out), min_gs=3, max_gs=500,
                                        n_perm=20, use_network_kegg=False)
    ranks = pd.read_csv(out / "gsea_ranks.tsv", sep="\t", dtype={"feature": str})
    # 6 个有限数值全部按数值降序（字符串 "3.5" 按数值 3.5 排序）；缺失的 F3 被排除。
    assert len(ranks) == 6
    assert ranks["feature"].tolist() == ["F5", "F7", "F4", "F2", "F6", "F1"]
    assert ranks["log2fc"].tolist() == [3.5, 2.0, 1.25, 0.0, -0.5, -2.5]
    result = pd.read_csv(out / "enrichment_analysis_gsea_result.csv")
    # 排序全集 N=6（F1,F2,F4,F5,F6,F7，缺失分数的 F3 被排除）；通路只有 F4,F5,F6。
    assert result["pathway"].tolist() == ["PATH"]
    assert result["size"].tolist() == [3]
    summary = (out / "enrichment_analysis_gsea_summary.txt").read_text(encoding="utf-8")
    assert "status: ok" in summary


def test_gsea_requires_log2fc_and_does_not_fall_back_to_ora(offline, monkeypatch, tmp_path):
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: ({}, {}))
    table = pd.DataFrame({
        "feature_id": ["F1", "F2", "F3"],
        "mz": [1.0, 2.0, 3.0],
        "pvalue": [0.01, 0.02, 0.03],
        "kegg_id": ["C00001", "C00002", "C00003"],
    })
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    with pytest.raises(ValueError, match="log2FC"):
        step13.enrichment_analysis_gsea_impl(str(input_dir), str(out), use_network_kegg=False)
    assert not (out / "enrichment_analysis_gsea_result.csv").exists()


# ---------------------------------------------------------------------------
# 5. 缺资源/缺列的显式失败
# ---------------------------------------------------------------------------
def test_mummichog_missing_mapping_fails_explicitly(offline, monkeypatch, tmp_path):
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: ({}, {}))
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [1.0, 2.0],
                          "pvalue": [0.01, 0.02], "kegg_id": [None, None]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    with pytest.raises(ValueError, match="KEGG"):
        step13.enrichment_analysis_mummichog_impl(str(input_dir), str(tmp_path / "out"),
                                                 use_network_kegg=False)


def test_mummichog_missing_mz_column_fails_explicitly(offline, tmp_path):
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "pvalue": [0.01, 0.02]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    with pytest.raises(ValueError, match="m/z"):
        step13.enrichment_analysis_mummichog_impl(str(input_dir), str(tmp_path / "out"))


def test_chemrich_requires_category_or_mapping(offline, monkeypatch, tmp_path):
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: ({}, {}))
    table = pd.DataFrame({"feature_id": ["F1", "F2", "F3"], "mz": [1.0, 2.0, 3.0],
                          "pvalue": [0.01, 0.02, 0.03]})
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    with pytest.raises(ValueError, match="ChemRICH"):
        step13.enrichment_analysis_chemrich_impl(str(input_dir), str(tmp_path / "out"),
                                                use_network_kegg=False)


def test_chemrich_uses_category_sets_and_one_sample_ks(offline, monkeypatch, tmp_path):
    """有类别列时 ChemRICH 走真实 Python KS 实现（不调 R、不联网）。"""
    monkeypatch.setattr(step13, "_load_compound_pathway", lambda path=None: ({}, {}))
    table = pd.DataFrame({
        "feature_id": [f"F{i}" for i in range(1, 7)],
        "mz": [100.0 + i for i in range(1, 7)],
        "pvalue": [0.001, 0.002, 0.003, 0.5, 0.6, 0.7],
        "log2fc": [2.0, 1.5, 1.0, -0.5, -1.0, -1.5],
        "chemical_class": ["Lipids"] * 3 + ["Amines"] * 3,
    })
    input_dir = _write_table(tmp_path / "stats", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    step13.enrichment_analysis_chemrich_impl(str(input_dir), str(out), min_cluster_size=3,
                                            use_network_kegg=False)
    result = pd.read_csv(out / "enrichment_analysis_chemrich_result.csv")
    assert sorted(result["cluster"]) == ["class:Amines", "class:Lipids"]
    lipids = result.set_index("cluster").loc["class:Lipids"]
    # 3 个小 p 值的单样本 KS（vs U(0,1), greater）应显著；无显著成员的簇 p 固定为 1。
    assert lipids["cluster_size"] == 3 and lipids["altered_metabolites"] == 3
    assert lipids["pvalue"] < 0.05
    amines = result.set_index("cluster").loc["class:Amines"]
    assert amines["altered_metabolites"] == 0 and amines["pvalue"] == 1.0
    assert "KS" in (out / "enrichment_analysis_chemrich_summary.txt").read_text(encoding="utf-8")


def test_kegg_ora_missing_mapping_file_is_explicit(tmp_path, monkeypatch):
    """step14 KEGG ORA：显式映射路径不存在 -> FileNotFoundError（不静默空结果）。"""
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "mz": [1.0, 2.0],
                          "kegg_id": ["C00001", "C00002"]})
    input_dir = _write_table(tmp_path / "ann", "differential_feature_table.csv", table)
    with pytest.raises(FileNotFoundError):
        step14.pathway_analysis_kegg_impl(str(input_dir), str(tmp_path / "out"),
                                          compound_pathway_tsv=str(tmp_path / "missing.tsv"))


def test_hmdb_ora_default_database_absence_is_explicit(tmp_path, monkeypatch):
    """step14 db 入口：默认 database_file 缺映射时在 R 前失败，不发布成功空表。"""
    monkeypatch.setattr(step14, "_DB_FILE_DIR", str(tmp_path / "no_database"))
    monkeypatch.setattr(step14, "_HMDB_KEY_CACHE", {})
    monkeypatch.setattr(step14, "_HMDB_KEGG_CACHE", {})
    table = pd.DataFrame({"feature_id": ["F1"], "hmdb_id": ["HMDB0000001"]})
    input_dir = _write_table(tmp_path / "ann", "differential_feature_table.csv", table)
    out = tmp_path / "out"
    with pytest.raises(FileNotFoundError, match="hmdb_pathway.tsv"):
        step14.pathway_analysis_hmdb_impl(str(input_dir), str(out))
    assert not (out / "pathway_analysis_hmdb_result.csv").exists()
    assert not (out / "pathway_analysis_hmdb_summary.txt").exists()


def test_kegg_ora_does_not_reach_r_when_input_has_no_kegg_ids(offline, tmp_path):
    """R 边界替身：输入既无 KEGG ID 也无 m/z 时，Python 侧即失败，不产生 R 调用。"""
    table = pd.DataFrame({"feature_id": ["F1", "F2"], "smiles": ["CCO", "CC(=O)O"]})
    input_dir = _write_table(tmp_path / "ann", "differential_feature_table.csv", table)
    with pytest.raises(ValueError, match="KEGG"):
        step14.pathway_analysis_kegg_impl(str(input_dir), str(tmp_path / "out"))


def test_ora_observed_universe_support_matches_method_contracts():
    """全部 ORA 入口都可接收检测背景；MetaboAnalyst 保留默认库全集行为。"""
    import inspect

    from src.tools.pathway_enrichment import ora

    for entry in (ora.kegg_ora, ora.hmdb_ora, ora.reactome_ora, ora.biocyc_ora):
        assert "observed_universe" in inspect.signature(entry).parameters
    assert "observed_universe" in inspect.signature(ora.metaboanalyst_ora).parameters


# ---------------------------------------------------------------------------
# 6. topology / network：实现存在，缺少显式资源仍失败且不写产物
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("name,entry", [("topology", "topology_analysis"),
                                        ("network", "network_analysis")])
def test_graph_methods_require_explicit_resources_without_artifacts(tmp_path, name, entry):
    module = importlib.import_module(f"src.tools.pathway_enrichment.{name}")
    assert module.IMPLEMENTED is True
    assert module.is_available() is False
    assert module.REQUIRED_RESOURCES
    out = tmp_path / "out"
    out.mkdir()
    with pytest.raises(module.PathwayResourceUnavailable) as excinfo:
        getattr(module, entry)(str(tmp_path), str(out))
    assert isinstance(excinfo.value, NotImplementedError)
    assert "缺少显式反应资源参数" in str(excinfo.value)
    assert list(out.iterdir()) == []  # 不写任何产物（尤其不写伪造的 impact/网络）


def test_archive_alias_alone_does_not_supply_required_resource_identity(tmp_path):
    from src.tools.pathway_enrichment import topology

    with pytest.raises(topology.PathwayResourceUnavailable, match="缺少显式反应资源参数"):
        topology.topology_analysis(str(tmp_path), str(tmp_path / "out"),
                                   pathway_relations=str(tmp_path / "relations.tsv"))


# ---------------------------------------------------------------------------
# 7. 源码级：本包没有复制算法
# ---------------------------------------------------------------------------
def test_package_does_not_reimplement_algorithms():
    from pathlib import Path

    package_dir = Path(step13.__file__).parent
    for name in ("ora.py", "gsea.py", "mummichog.py", "chemrich.py"):
        source = (package_dir / name).read_text(encoding="utf-8")
        for forbidden in ("def _mummichog_algorithm_equivalent", "def _gsea_python_fallback",
                          "def _chemrich_ks_enrich", "hypergeom.sf(", "scipy.stats.fisher_exact"):
            assert forbidden not in source, (name, forbidden)
