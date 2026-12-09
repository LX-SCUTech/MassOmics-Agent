"""Artifact roles choose statistical populations and annotations deliberately."""
import pytest

from src.result_tables import resolve_result_table


def test_differential_prefers_selected_but_statistics_uses_full(tmp_path):
    full = tmp_path / "statistical_analysis_sklearn_result.csv"
    full.write_text("feature_id,mz,pvalue,log2fc,significant\nF1,100,.01,2,True\nF2,200,.8,.1,False\n")
    selected = tmp_path / "statistical_analysis_sklearn_differential.csv"
    selected.write_text("feature_id,mz,pvalue,log2fc,significant\nF1,100,.01,2,True\n")
    assert resolve_result_table(tmp_path, role="differential") == str(selected.resolve())
    assert resolve_result_table(tmp_path, role="statistics") == str(full.resolve())


def test_core_annotation_selected_from_multiple_deepmass_outputs(tmp_path):
    summary = tmp_path / "deepmass_summary.csv"
    summary.write_text("Feature_ID,CanonicalSMILES,Consensus Score\n001,CCO,.9\n")
    (tmp_path / "001.csv").write_text("Title,CanonicalSMILES,Consensus Score\nethanol,CCO,.9\n")
    assert resolve_result_table(tmp_path, role="annotation") == str(summary.resolve())


def test_full_statistics_rejects_importance_and_does_not_take_arbitrary_csv(tmp_path):
    (tmp_path / "statistical_analysis_dl_result.csv").write_text("rank,feature_id,importance\n1,F1,.9\n")
    with pytest.raises(ValueError, match="pvalue|统计"):
        resolve_result_table(tmp_path / "statistical_analysis_dl_result.csv", role="statistics")
    with pytest.raises(FileNotFoundError):
        resolve_result_table(tmp_path, role="statistics")


def test_two_statistical_producers_require_explicit_selection(tmp_path):
    for tool in ("metax", "sklearn"):
        (tmp_path / f"statistical_analysis_{tool}_result.csv").write_text("feature_id,pvalue\nF1,.01\n")
    with pytest.raises(ValueError, match="歧义"):
        resolve_result_table(tmp_path, role="statistics")


def test_native_full_statistics_precedes_legacy_generic_alias(tmp_path):
    native = tmp_path / "statistical_analysis_simca_result.csv"
    native.write_text("feature_id,pvalue\nF1,.01\nF2,.8\n")
    (tmp_path / "differential_feature_table.csv").write_text("feature_id,pvalue\nF2,.8\nF1,.01\n")
    assert resolve_result_table(tmp_path, role="statistics") == str(native.resolve())


def test_known_selected_subset_cannot_claim_full_background(tmp_path):
    selected = tmp_path / "statistical_analysis_sklearn_differential.csv"
    selected.write_text("feature_id,pvalue,log2fc\nF1,.01,2\n")
    with pytest.raises(ValueError, match="子集|背景"):
        resolve_result_table(selected, role="statistics")


def test_mixomics_multi_subset_is_a_differential_producer(tmp_path):
    full = tmp_path / "differential_feature_table.csv"
    full.write_text("feature_id,mz,pvalue,log2fc\nF1,100,.01,2\nF2,200,.8,.1\n")
    multi = tmp_path / "statistical_analysis_mixomics_differential.csv"
    multi.write_text("feature_id,mz,pvalue,log2fc\nF1,100,.01,2\n")
    assert resolve_result_table(tmp_path, role="differential") == str(multi.resolve())
    assert resolve_result_table(tmp_path, role="statistics") == str(full.resolve())


def test_mixomics_multi_subset_cannot_claim_full_background(tmp_path):
    multi = tmp_path / "statistical_analysis_mixomics_differential.csv"
    multi.write_text("feature_id,pvalue,log2fc\nF1,.01,2\n")
    with pytest.raises(ValueError, match="子集|背景"):
        resolve_result_table(multi, role="statistics")


def test_full_statistics_still_feeds_differential_fallback(tmp_path):
    # step9 filters significant rows itself, so a lone full statistics table must
    # remain a valid differential source (global full/DL -> differential fallback).
    full = tmp_path / "differential_feature_table.csv"
    full.write_text("feature_id,mz,pvalue,log2fc,significant\nF1,100,.01,2,True\n")
    assert resolve_result_table(tmp_path, role="differential") == str(full.resolve())


def test_dl_statistics_still_feeds_differential_fallback(tmp_path):
    dl = tmp_path / "statistical_analysis_dl_result.csv"
    dl.write_text("rank,feature_id,importance\n1,F1,.9\n")
    assert resolve_result_table(tmp_path, role="differential") == str(dl.resolve())


def test_ropls_joint_subset_keeps_vip_only_separate(tmp_path):
    joint = tmp_path/'statistical_analysis_simca_differential.csv'
    joint.write_text('feature_id,pvalue,vip\n')
    vip = tmp_path/'vip_selected_features.csv'
    vip.write_text('feature_id,vip\nF1,1.5\n')
    assert resolve_result_table(tmp_path, role='differential') == str(joint.resolve())
    assert resolve_result_table(vip, role='differential') == str(vip.resolve())
    with pytest.raises(ValueError, match='子集|背景'):
        resolve_result_table(vip, role='statistics')


def test_module_pathway_output_names_resolve_and_keep_empty_outcome_evidence(tmp_path):
    reactome = tmp_path / "pathway_analysis_reactome_result.csv"
    reactome.write_text(
        "ID,Description,GeneRatio,BgRatio,pvalue,p.adjust,qvalue,geneID,Count\n"
        "R-HSA-123,Test pathway,1/2,1/5,.01,.02,.02,C00001,1\n"
    )
    assert resolve_result_table(tmp_path, role="pathway_result") == str(reactome.resolve())

    empty = tmp_path / "pathway_analysis_hmdb_result.csv"
    empty.write_text("ID,Description,GeneRatio,BgRatio,pvalue,p.adjust,qvalue,geneID,Count\n")
    with pytest.raises(ValueError, match="摘要"):
        resolve_result_table(empty, role="pathway_result")
    empty.with_name("pathway_analysis_hmdb_summary.txt").write_text(
        "# 状态: 富集表为空\n# 原因: 未找到 HMDB 通路映射文件\n"
    )
    assert resolve_result_table(empty, role="pathway_result") == str(empty.resolve())


def test_metaboanalyst_pathway_result_uses_its_raw_p_and_fdr_columns(tmp_path):
    output = tmp_path / "enrichment_analysis_metaboanalyst_result.csv"
    output.write_text(
        "pathway,total,expected,hits,raw_p,holm_p,fdr\nmap00010,5,1.2,2,.01,.03,.02\n"
    )
    output.with_name("enrichment_analysis_metaboanalyst_summary.txt").write_text(
        "tool: enrichment_analysis_metaboanalyst\nresult_rows: 1\nnote: local ORA\n"
    )
    assert resolve_result_table(tmp_path, role="pathway_result") == str(output.resolve())


def test_joint_selection_directory_resolves_selected_not_directional_subsets(tmp_path):
    for name in ("selected", "up", "down", "statistics"):
        (tmp_path / f"differential_selection_{name}.csv").write_text("feature_id,pvalue\n001,.01\n")
    assert resolve_result_table(tmp_path, role="differential").endswith("differential_selection_selected.csv")
    assert resolve_result_table(tmp_path, role="enrichment_query").endswith("differential_selection_selected.csv")
    assert resolve_result_table(tmp_path, role="statistics").endswith("differential_selection_statistics.csv")


def test_joint_selection_does_not_hide_another_statistical_producer(tmp_path):
    for name in ("differential_selection_selected.csv", "statistical_analysis_simca_differential.csv"):
        (tmp_path/name).write_text("feature_id,pvalue\n001,.01\n")
    with pytest.raises(ValueError, match="歧义"):
        resolve_result_table(tmp_path, role="differential")
