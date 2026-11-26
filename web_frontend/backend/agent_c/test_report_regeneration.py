"""Updating a manuscript preserves its figures and does not create export copies."""
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from agent_c.report_regeneration import load_report_snapshot
from agent_c.runner import run_agent_c
from web_frontend.backend import webapp
from web_frontend.backend.agent_c.lx_preserved_features import reuse_existing_png_on_failure
from web_frontend.backend.plot_versioning import write_current_pointer


def test_report_regeneration_preserves_files_and_uses_selected_edit(tmp_path, monkeypatch):
    plan = {"objective": "比较实验组与对照组", "required_visualization": [
        {"figure_id": "Figure 1", "plot_type": "volcano", "title": "Differential features"}]}
    data = tmp_path / "volcano_results.csv"
    data.write_text("feature,log2FC,p_value,Significant\na,1.2,0.01,True\nb,-0.5,0.2,False\nc,2.0,0.001,True\n")
    first = run_agent_c(plan=plan, results_dir=tmp_path, use_literature=False)
    assert first["figures"][0]["status"] == "rendered"
    source = Path(first["figures"][0]["png"])
    edit = tmp_path / "edited_plots" / (source.stem + "_intent.png")
    edit.parent.mkdir()
    Image.new("RGB", (320, 200), "#4dbbd5").save(edit)
    write_current_pointer(tmp_path, source.stem, edit.relative_to(tmp_path).as_posix())
    protected = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in tmp_path.rglob("*")
                 if p.is_file() and (p.suffix in {".png", ".svg", ".pdf"} or p.name.endswith(".plot_config.json"))}
    # A report update must not reinterpret or re-render a changed/malformed table.
    data.write_text("feature,log2FC,p_value,Significant\na,,0.01,True\n")

    def forbidden(*args, **kwargs):
        raise AssertionError("report update must reuse existing images")

    monkeypatch.setattr("agent_c.runner.render_jobs", forbidden)
    monkeypatch.setattr("agent_c.custom_figures.plan_and_render_custom_figures", forbidden)
    monkeypatch.setattr("agent_c.runtime_publication.export_publication", forbidden)
    for _ in range(2):
        updated = run_agent_c(plan=plan, results_dir=tmp_path, use_literature=False, report_only=True)
        assert updated["report_only"]
        assert Path(updated["figures"][0]["png"]) == edit
        report = Path(updated["report"]["markdown"]).read_text()
        assert edit.relative_to(tmp_path).as_posix() in report
        # Report PDFs are regenerated, while figure files remain byte-identical.
        for path, digest in protected.items():
            if path.name != "final_report.pdf":
                assert hashlib.sha256(path.read_bytes()).hexdigest() == digest
    assert set(p for p in tmp_path.rglob("*.png")) == {p for p in protected if p.suffix == ".png"}


def test_missing_recorded_image_does_not_trigger_a_replacement(tmp_path):
    output = tmp_path / "agent_c_output"
    output.mkdir()
    (output / "agent_c_manifest.json").write_text(json.dumps({"figures": [
        {"figure_id": "Figure 1", "plot_type": "volcano", "status": "rendered",
         "png": str(output / "figures" / "missing.png")}]}))
    figures = load_report_snapshot(tmp_path, output)["figures"]
    assert figures[0]["status"] == "missing_data" and "png" not in figures[0]
    (output / "agent_c_manifest.json").write_text("{broken")
    with pytest.raises(ValueError, match="清单无法读取"):
        load_report_snapshot(tmp_path, output)


def test_invalid_volcano_never_copies_an_unverified_upstream_png(tmp_path):
    upstream = tmp_path / "old.png"
    Image.new("RGB", (100, 100), "white").save(upstream)
    target = tmp_path / "volcano.png"
    item = {"existing_png": str(upstream)}
    assert not reuse_existing_png_on_failure(item, target, "volcano", ValueError("无可绘制数据点"))
    assert not target.exists()


@pytest.mark.parametrize("legacy", [False, True])
def test_publication_copies_are_linked_to_the_original_image(tmp_path, legacy):
    pub = tmp_path / "agent_c_output" / "publication"
    pub.mkdir(parents=True)
    original = tmp_path / "agent_c_output" / "figures" / "Figure_9__volcano_plot.png"
    original.parent.mkdir()
    original.write_bytes(b"same-image")
    copy = pub / "figures" / "004_Figure_9.png"
    copy.parent.mkdir()
    copy.write_bytes(original.read_bytes())
    composite = pub / "figures" / "overview.png"
    composite.write_bytes(b"unique-composite")
    record = {"zip_entries": [
        {"source": str(original), "dest": "figures/004_Figure_9.png"},
        {"source": None, "dest": "figures/overview.png"}]}
    if legacy:
        record = {"figures": [{"source": {"png": str(original)},
                               "dest": {"png": "figures/004_Figure_9.png"}}]}
    (pub / "publication_manifest.json").write_text(json.dumps(record))
    files = webapp._mark_publication_copies(tmp_path, webapp._collect_tree_files(tmp_path))
    by_name = {item["name"]: item for item in files}
    assert by_name[copy.relative_to(tmp_path).as_posix()]["gallery_source"] == original.relative_to(tmp_path).as_posix()
    assert "gallery_source" not in by_name[composite.relative_to(tmp_path).as_posix()]


def test_upstream_edit_recovers_the_same_bound_volcano_source(tmp_path):
    output = tmp_path / "agent_c_output"
    (output / "figures").mkdir(parents=True)
    producer = tmp_path / "statistical_results"
    producer.mkdir()
    generated = output / "figures" / "Figure_9__volcano_plot.png"
    generated.write_bytes(b"bad-upstream-fallback")
    edit = tmp_path / "edited_plots" / "volcano_plot_intent.png"
    edit.parent.mkdir()
    edit.write_bytes(b"previous-user-plot")
    edit.with_suffix(".plot_config.json").write_text(json.dumps({
        "plot_type": "volcano", "source_rel": "statistical_results/volcano_plot.png"}))
    write_current_pointer(tmp_path, "volcano_plot", edit.relative_to(tmp_path).as_posix())
    record = {"figure_id": "Figure 9", "plot_type": "volcano", "status": "copied_existing",
              "missing_reason": "语义渲染失败，沿用 B 已有 PNG: 无可绘制数据点",
              "png": str(generated), "data_dir": str(producer)}
    manifest = output / "agent_c_manifest.json"
    manifest.write_text(json.dumps({"figures": [record]}))
    restored = load_report_snapshot(tmp_path, output)["figures"]
    assert restored[0]["png"] == str(edit)
    assert restored[0]["status"] == "rendered"
    # An edit from another analysis producer must never rescue this figure.
    record["data_dir"] = str(tmp_path / "other_producer")
    manifest.write_text(json.dumps({"figures": [record]}))
    missing = load_report_snapshot(tmp_path, output)["figures"]
    assert missing[0]["status"] == "missing_data" and "png" not in missing[0]


def test_edited_image_must_remain_within_the_current_session(tmp_path):
    output = tmp_path / "agent_c_output"
    output.mkdir()
    original = tmp_path / "volcano_plot.png"
    original.write_bytes(b"plot")
    outside = tmp_path.with_name(tmp_path.name + "-outside.png")
    outside.write_bytes(b"other session")
    edited = tmp_path / "edited_plots"
    edited.mkdir()
    (edited / "volcano_plot_intent.png").symlink_to(outside)
    (output / "agent_c_manifest.json").write_text(json.dumps({"figures": [
        {"png": str(original), "status": "rendered", "plot_type": "volcano"}]}))
    with pytest.raises(ValueError, match="会话以外"):
        load_report_snapshot(tmp_path, output)


@pytest.mark.parametrize("message,report_only", [
    ("重新生成报告", True), ("重新生成报告，并重新出图", False), ("按方案出图", False),
])
def test_report_requests_reuse_figures_unless_redrawing_is_explicit(tmp_path, monkeypatch, message, report_only):
    from web_frontend.backend.agent_c import session_chat

    monkeypatch.setattr(session_chat, "inventory_results", lambda *a: {
        "files": [], "plottable": [{"plot_type": "volcano"}]})
    monkeypatch.setattr(session_chat, "find_session_plan", lambda *a: {
        "objective": "比较实验组与对照组", "required_visualization": []})
    calls = []

    def run(**kwargs):
        calls.append(kwargs)
        return {"status": "ok", "report": {}, "figures": []}

    monkeypatch.setattr(session_chat, "run_agent_c", run)
    list(session_chat.stream_session_agent_c(
        project_root=tmp_path, session_id="report-mode", storage_slug="report-mode",
        user_message=message, intent="c_report"))
    assert calls[0]["report_only"] is report_only
    assert calls[0]["export_publication"] is False
