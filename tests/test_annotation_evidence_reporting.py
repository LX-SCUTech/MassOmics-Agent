"""Input labels and absent annotation assets cannot become new identification claims."""
import copy
import hashlib
import json

import pandas as pd
import pytest

from agent_c.figure_data_narrative import build_figure_data_narrative
from agent_c.report_execution_facts import bind_figure_execution_facts, apply_execution_fact_fallback


def figure(root, *, evidence="missing", kind="annotated_heatmap", fid="H"):
    root.mkdir(parents=True, exist_ok=True)
    producer = root / "producer"
    producer.mkdir()
    (producer / "method_audit.json").write_text(json.dumps({"differential_statistics": {
        "effect_size_method": "legacy", "effect_label": "difference of transformed means",
        "use_fc_threshold": False}}))
    pd.DataFrame({"feature_id": ["f1", "f2"], "VIP": [2., 3.]}).to_csv(
        producer / "vip_selected_features.csv", index=False)
    provenance = producer / "_provenance"
    provenance.mkdir()
    (provenance / "feature_views.json").write_text(json.dumps({"schema_version": 1, "views": [{
        "kind": "statistics_input", "feature_namespace": "same-input-space", "feature_ids": ["f1", "f2"],
        "feature_entity": {"type": "small_molecule", "source": "declared",
                           "evidence_ref": "author matrix labels; identification not re-established"}}]}))
    audit = {"selection": "vip_only", "selected_ids": 2,
             "selection_file": str(producer / "vip_selected_features.csv"),
             "annotation_scope": "all_selected", "annotation_file": "",
             "annotation_file_status": "annotation_file_missing", "annotated_selected_ids": 0}
    matched = 0
    if evidence != "missing":
        source = root / "library_match_result.csv"
        pd.DataFrame({"feature_id": [] if evidence == "zero" else ["f1"],
                      "Match": [] if evidence == "zero" else ["candidate A"],
                      "Score": [] if evidence == "zero" else [.9]}).to_csv(source, index=False)
        audit.update(annotation_file=str(source), annotation_file_status="zero_hits" if evidence == "zero" else "loaded",
                     annotation_evidence_status="observed", annotation_source_sha256=hashlib.sha256(source.read_bytes()).hexdigest())
        matched = 0 if evidence == "zero" else 1
        audit["annotated_selected_ids"] = matched
    pd.DataFrame({"feature_id": ["f1", "f2"], "compound_name": ["candidate A" if matched else "", ""],
                  "candidate_count": [matched, 0], "annotation_status": ["annotated" if matched else "unannotated", "unannotated"]}).to_csv(
        root / "feature_annotations.csv", index=False)
    (root / "data_audit.json").write_text(json.dumps(audit))
    return {"figure_id": fid, "plot_type": kind, "data_dir": str(root), "status": "rendered",
            "caption": "input features", "semantic_audit": {"data_audit": audit,
                "counts": {"n_samples": 4, "n_selected_features": 2}}}


@pytest.mark.parametrize("kind", ["annotated_heatmap", "heatmap_vip"])
def test_missing_asset_is_unknown_for_both_view_types(tmp_path, kind):
    f = figure(tmp_path, kind=kind)
    narrative = build_figure_data_narrative(kind, tmp_path)
    assert narrative["stats"]["candidate_rows"] is None
    assert "n_annotated" not in narrative["stats"]
    assert "0** 个有注释候选" not in str(narrative)
    bind_figure_execution_facts([f])
    assert f["execution_facts"]["annotation_evidence"]["status"] == "unavailable"
    assert f["execution_facts"]["annotation_evidence"]["candidate_rows"] is None
    assert "输入标签" in f["caption"]


@pytest.mark.parametrize("claim", ["热图展示了12个注释代谢物特征。", "本轮成功鉴定了这些特征。",
                                   "The chemically identified metabolites separate the groups."])
def test_unsupported_identification_observations_are_source_bound(tmp_path, claim):
    f = figure(tmp_path)
    f["vision_observation"] = {"visible_patterns": [claim]}
    bind_figure_execution_facts([f])
    assert claim not in f["vision_observation"]["visible_patterns"]
    assert "author matrix labels" in str(f["execution_facts"]["input_label_provenance"])
    assert f["execution_fact_corrections"]


@pytest.mark.parametrize("evidence,count", [("zero", 0), ("loaded", 1)])
def test_real_annotation_assets_preserve_actual_candidate_counts(tmp_path, evidence, count):
    f = figure(tmp_path, evidence=evidence)
    bind_figure_execution_facts([f])
    annotation = f["execution_facts"]["annotation_evidence"]
    assert annotation["status"] == "observed"
    assert annotation["candidate_rows"] == count
    assert annotation["candidate_features"] == count
    assert annotation["evidence_level"] == "candidate"
    p = {"figure_interpretations": [{"figure_id": "H", "what_it_shows": "本图全部特征已经标准品确证。"}]}
    assert apply_execution_fact_fallback(p, [f])
    assert "已经标准品确证" not in p["figure_interpretations"][0]["what_it_shows"]


def test_one_producer_candidates_do_not_validate_another_missing_source(tmp_path):
    a = figure(tmp_path / "A", evidence="loaded", fid="A")
    b = figure(tmp_path / "B", fid="B")
    bind_figure_execution_facts([a, b])
    p = {"figure_interpretations": [{"figure_id": "A", "what_it_shows": "本图有1个谱库匹配候选。"},
                                    {"figure_id": "B", "what_it_shows": "本图有1个谱库匹配候选。"}]}
    apply_execution_fact_fallback(p, [a, b])
    assert p["figure_interpretations"][0]["what_it_shows"] == "本图有1个谱库匹配候选。"
    assert "候选数量 unknown" in p["figure_interpretations"][1]["what_it_shows"]


def test_changed_annotation_source_cannot_reuse_old_observed_counts(tmp_path):
    f = figure(tmp_path, evidence="loaded")
    (tmp_path / "library_match_result.csv").write_text("feature_id,Match,Score\nf2,changed,0.8\n")
    bind_figure_execution_facts([f])
    assert f["execution_facts"]["annotation_evidence"]["status"] != "observed"
    assert f["execution_facts"]["annotation_evidence"]["candidate_rows"] is None


def test_attributed_labels_and_future_validation_are_not_rewritten(tmp_path):
    f = figure(tmp_path)
    bind_figure_execution_facts([f])
    p = {"summary": "名称沿用作者输入标签，并非本次鉴定结果。", "next_steps": ["建议使用标准品进行确证。"],
         "claims": [{"type": "reference", "text": "原论文报告鉴定了候选物。"}]}
    before = copy.deepcopy(p)
    assert not apply_execution_fact_fallback(p, [f])
    assert p == before


@pytest.mark.parametrize("content", ["feature_id,compound_name\nf1,author label\n",
                                    "feature_id,Match,Score\nf1,candidate,NaN\n"])
def test_explicit_path_and_observed_claim_do_not_promote_labels_or_invalid_scores(tmp_path, content):
    f = figure(tmp_path, evidence="loaded")
    source = tmp_path / "library_match_result.csv"
    source.write_text(content)
    audit_path = tmp_path / "data_audit.json"
    audit = json.loads(audit_path.read_text())
    audit["annotation_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    audit_path.write_text(json.dumps(audit))
    bind_figure_execution_facts([f])
    assert f["execution_facts"]["annotation_evidence"]["status"] != "observed"
    assert f["execution_facts"]["annotation_evidence"]["candidate_rows"] is None


def test_explicit_independent_library_source_is_valid_but_different_namespace_is_not(tmp_path):
    root = tmp_path / "view"
    f = figure(root, evidence="loaded")
    library = tmp_path / "library_producer"
    library.mkdir()
    source = root / "library_match_result.csv"
    target = library / source.name
    source.rename(target)
    audit_path = root / "data_audit.json"
    audit = json.loads(audit_path.read_text())
    audit["annotation_file"] = str(target)
    audit_path.write_text(json.dumps(audit))
    bind_figure_execution_facts([f])
    assert f["execution_facts"]["annotation_evidence"]["candidate_rows"] == 1
    target.write_text("feature_id,Match,Score,feature_namespace\nf1,candidate A,0.9,other-input\n")
    audit["annotation_source_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    audit_path.write_text(json.dumps(audit))
    bind_figure_execution_facts([f])
    assert f["execution_facts"]["annotation_evidence"]["status"] == "conflict"


def test_missing_annotation_does_not_block_rendering_or_become_zero_ambiguity(tmp_path):
    from agent_c.scientific_plots import render_scientific_plot

    f = figure(tmp_path)
    annotations = pd.read_csv(tmp_path / "feature_annotations.csv")
    annotations["VIP"] = [2., 3.]
    annotations["annotation_source"] = ""
    annotations.to_csv(tmp_path / "feature_annotations.csv", index=False)
    pd.DataFrame({"feature_id": ["f1", "f2"], "s1": [1., 2.], "s2": [2., 3.]}).to_csv(
        tmp_path / "annotated_abundance.csv", index=False)
    pd.DataFrame({"Sample": ["s1", "s2"], "Group": ["A", "B"]}).to_csv(
        tmp_path / "sample_annotations.csv", index=False)
    result = render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "render.png",
                                    {"row_label": "feature_id", "cluster_rows": False})
    audit = result["semantic_audit"]
    assert audit["counts"]["n_selected_features"] == 2
    assert audit["counts"]["n_ambiguous_features"] is None
    assert audit["annotation_status"]["n_annotated"] is None
    assert audit["annotations"]["candidate_rows"] is None
    assert "0 feature(s) retain multi-candidate ambiguity" not in str(result["facts"])


def test_candidate_ids_cannot_override_conflicting_producer_identity_scope(tmp_path):
    f = figure(tmp_path, evidence="loaded")
    views_path = tmp_path / "producer/_provenance/feature_views.json"
    views = json.loads(views_path.read_text())
    views["views"][0]["feature_ids"] = ["other1", "other2"]
    views_path.write_text(json.dumps(views))
    bind_figure_execution_facts([f])
    assert f["execution_facts"]["annotation_evidence"]["status"] == "conflict"
    assert f["execution_facts"]["annotation_evidence"]["candidate_rows"] is None
