from agent_c.report_manuscript import evidence_blocks, statistical_blocks
from agent_c import pdf_export


def test_finding_keeps_comparison_and_negative_result_with_figure():
    fig = {"plot_type": "pca", "image": "pca.png", "figure_id": "Figure 1", "facts": [
        {"text": "坐标轴使用 PC1 与 PC2。"},
        {"text": "A 与 B 在得分图中重叠；不能据此确定未知样本的分组。来源：scores.csv。"},
    ]}
    block, = evidence_blocks([fig], zh=True)
    assert block["text"] == "A 与 B 在得分图中重叠；不能据此确定未知样本的分组。"
    assert block["figure_ids"] == ["Figure 1"]
    assert not statistical_blocks({"statistics": [{"id": "model_validation", "items": []}]}, zh=True)


def test_reexport_uses_edited_manuscript_without_old_audit_cards(tmp_path, monkeypatch):
    md = tmp_path / "final_report.md"
    md.write_text("# A specific study title\n\nEdited text")
    (tmp_path / "report_model.json").write_text('{"schema_version":"c-manuscript-report/3.2","language":"en"}')
    monkeypatch.setattr(pdf_export, "markdown_to_pdf", lambda text, dest, **options: (text, options))
    text, options = pdf_export.markdown_file_to_pdf(md)
    assert "Edited text" in text
    assert options["use_sidecars"] is False and options["manuscript_style"] is True


def test_web_goal_and_diagnostic_dump():
    from agent_c.report_manuscript import research_context, validate_sections

    goal = research_context("比较茶样组成。\n【数据描述】\n正离子数据\n【参考文献/资料】\n一篇论文")
    assert goal["objective"] == "比较茶样组成。"
    sections = {key: "Text." for key in ["abstract", "introduction", "methods", "discussion", "conclusion"]}
    sections["results"] = [{"title": "Comparison", "text": "No difference was observed.",
                            "figure_ids": [], "evidence_refs": ["comparison"]}]
    sections["abstract"] = "R2Y=0.49794, Q²=0.485, BER=0.2067."
    assert any("diagnostic list" in e for e in validate_sections(sections, [], {"comparison": {}}))
    sections["abstract"] = "No features met the selection criteria."
    assert not validate_sections(sections, [], {"comparison": {}})


def test_joint_count_keeps_observed_zero_and_excludes_unverified_counts(tmp_path):
    from agent_c.report_model import build_report_model, render_report_markdown

    selections = [
        {"selection_statuses": {"n_selected": "observed"}, "n_selected": 0,
         "differential_statistics": {"group1": "DY-1", "group2": "DY-2"}, "source": "pair-a"},
        {"selection_statuses": {"n_selected": "unverified"}, "n_selected": 469,
         "differential_statistics": {"group1": "BK", "group2": "DY"}, "source": "pair-b"},
    ]
    model = build_report_model(plan={"objective": "描述茶样组成。"},
                               inventory={"results_dir": str(tmp_path), "files": []},
                               figures=[], incomplete_figures=[], language="zh",
                               method_assessment={"statistical_selections": selections})
    md = render_report_markdown(model)
    assert "DY-1 与 DY-2 的比较中，0 个特征" in md
    assert "469" not in md
    assert "联合筛选未得到符合条件的候选特征" in md
