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
