"""Paper figure typography, raster fallback, session isolation and chat re-editing."""
import base64
import json
from xml.etree import ElementTree as ET

from PIL import Image
import pytest

from agent_c.paper_figure import SVG, XLINK, compose_paper_figure
from web_frontend.backend import image_merge_service, session_storage, webapp
from web_frontend.backend.image_merge_chat import stream_chat_image_merge_deltas
from web_frontend.backend.request_models import PaperFigureRequest
from web_frontend.backend.visual_message_router import split_compound_visual_message

NS = {"s": SVG}


def svg_file(path, width, height, word="PC1"):
    path.write_text(
        f'<svg xmlns="{SVG}" viewBox="0 0 {width} {height}">'
        f'<g transform="scale(2)"><text x="20" y="15" style="font:12px serif">{word}</text></g></svg>',
        encoding="utf-8",
    )


def test_label_style_keeps_five_panels_original(tmp_path):
    sources = [f"panel{i}.svg" for i in range(4)] + ["raster.png"]
    for i, name in enumerate(sources[:-1]):
        svg_file(tmp_path / name, (i+1)*100, 120)
    Image.new("RGB", (90, 110), "red").save(tmp_path / sources[-1])
    originals = [(tmp_path / rel).read_bytes() for rel in sources]
    data, coverage = compose_paper_figure(tmp_path, sources, {"cols": 3, "font_pt": 9, "font_family": "serif"})
    assert coverage == [False] * 5
    page = ET.fromstring(data)
    assert page.get("width") == "180mm"
    assert [node.text for node in page.findall("s:text", NS)] == list("ABCDE")
    panels = page.findall("s:image", NS)
    assert len(panels) == 5
    for i, panel in enumerate(panels[:-1]):
        inner = ET.fromstring(base64.b64decode(panel.get(f"{{{XLINK}}}href").split(",")[1]))
        assert inner.get("viewBox") == f"0 0 {(i+1)*100} 120"
        assert inner.find(".//s:text", NS).get("style") == "font:12px serif"
    assert all("Times New Roman" in n.get("font-family") for n in page.findall("s:text", NS))
    assert panels[-1].get(f"{{{XLINK}}}href").startswith("data:image/png;base64,")
    assert float(panels[3].get("x")) > float(panels[0].get("x"))
    assert [float(p.get("y")) for p in panels[:3]] == [float(panels[0].get("y"))] * 3
    assert [(tmp_path / rel).read_bytes() for rel in sources] == originals


@pytest.mark.parametrize("sidecar", ["linked", "edited", "outlined"])
def test_unusable_vector_keeps_original_lettering(tmp_path, sidecar):
    Image.new("RGB", (50, 50)).save(tmp_path / "one.png")
    svg_file(tmp_path / "two.svg", 50, 100)
    if sidecar == "linked":
        (tmp_path / "one.svg").symlink_to(tmp_path.parent / "outside.svg")
    elif sidecar == "edited":
        svg_file(tmp_path / "one.svg", 50, 50)
        (tmp_path / "one.editable.json").write_text("{}")
    else:
        (tmp_path / "one.svg").write_text(f'<svg xmlns="{SVG}" viewBox="0 0 10 10"><path d="M0 0L2 3"/></svg>')
    _, coverage = compose_paper_figure(tmp_path, ["one.png", "two.svg"], {})
    assert coverage == [False, False]


def test_root_boundary_and_external_resource(tmp_path):
    root = tmp_path / "session"
    root.mkdir()
    svg_file(tmp_path / "outside.svg", 50, 50)
    (root / "linked.svg").symlink_to(tmp_path / "outside.svg")
    svg_file(root / "valid.svg", 50, 50)
    (root / "remote.svg").write_text(f'<svg xmlns="{SVG}" viewBox="0 0 10 10"><image href="https://example.org/a.png"/></svg>')
    for invalid in ["../outside.svg", "linked.svg", "remote.svg"]:
        with pytest.raises(ValueError):
            compose_paper_figure(root, ["valid.svg", invalid], {})


def test_web_and_agent_c_pngs_keep_selected_raster(tmp_path):
    from agent_c.plotting.plot_renderer import render_degree_hist_png as render_agent_c
    from web_frontend.backend.plot_renderer import render_degree_hist_png as render_web

    data = tmp_path / "nodes.csv"
    data.write_text("degree\n1\n2\n2\n3\n")
    for render, name in [(render_web, "web.png"), (render_agent_c, "agent.png")]:
        render(data, {}, tmp_path / name)
    svg, coverage = compose_paper_figure(tmp_path, ["web.png", "agent.png"], {})
    assert coverage == [False, False]
    assert all(n.get(f"{{{XLINK}}}href").startswith("data:image/png;")
               for n in ET.fromstring(svg).findall("s:image", NS))


def test_web_preview_save_and_chat_revision_use_same_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(webapp, "db_get_session", lambda _: {"id": "s"})
    monkeypatch.setattr(webapp, "resolve_storage_slug", lambda _: "s")
    for module in (webapp, image_merge_service, session_storage):
        monkeypatch.setattr(module, "session_work_dir", lambda *_: tmp_path)
    sources = ["pca_plot.svg", "volcano_plot.png"]
    svg_file(tmp_path / sources[0], 400, 250)
    Image.new("RGB", (100, 90)).save(tmp_path / sources[1])
    req = PaperFigureRequest(sources=sources, font_pt=8)
    preview = webapp.paper_figure("s", req)
    assert not (tmp_path / "merged_figures").exists()
    assert preview.headers["X-Panel-Text"] == "0,0"
    with pytest.raises(webapp.HTTPException) as stale:
        webapp.paper_figure("s", req, save=True, preview_hash="old")
    assert stale.value.status_code == 409
    assert not (tmp_path / "merged_figures").exists()
    saved = webapp.paper_figure("s", req, save=True, preview_hash=preview.headers["X-Preview-Hash"])
    original = tmp_path / saved["file"]["name"]
    assert original.read_bytes() == preview.body
    instruction = "按火山图和 PCA 的顺序做论文组图，统一字号 9 pt"
    assert split_compound_visual_message(instruction) == (None, instruction)
    def chat(text):
        events = list(stream_chat_image_merge_deltas(
            project_root=tmp_path, session_id="s", storage_slug="s", message=text,
        ))
        assert events[-1].get("image_merge_done"), events
        return events[-1]["result"]
    created = chat(instruction)
    assert created["sources"] == sources[::-1]
    assert created["options"]["font_pt"] == 9
    edited = chat(f"修改 {created['file']['name']}，图内文字 10 pt，改成一列")
    assert edited["options"]["cols"] == 1
    assert edited["options"]["font_pt"] == 10
    assert edited["file"]["name"] != created["file"]["name"]
    assert json.loads((tmp_path / edited["meta"]["name"]).read_text())["sources"] == sources[::-1]
    assert original.read_bytes() == preview.body


def test_text_annotations_export_at_relative_positions_and_escape_content(tmp_path):
    for name in ["one.svg", "two.svg"]:
        svg_file(tmp_path / name, 100, 60)
    annotation = {"text": "Control <A> & B\n实验条件", "x": .2, "y": .3,
                  "font_family": "noto_sans", "font_pt": 12, "color": "#994422"}
    request = PaperFigureRequest(sources=["one.svg", "two.svg"], font_family="mono",
                                annotations=[annotation])
    options = request.model_dump(exclude={"sources"}, exclude_none=True)
    data, coverage = compose_paper_figure(tmp_path, request.sources, options)
    page = ET.fromstring(data)
    width, height = map(float, page.get("viewBox").split()[2:])
    node = page.find("s:text[@data-paper-annotation='true']", NS)
    assert float(node.get("x")) == pytest.approx(width * .2, abs=.0001)
    assert float(node.get("y")) == pytest.approx(height * .3, abs=.0001)
    assert "Noto Sans CJK SC" in node.get("font-family")
    assert node.get("font-size") == "12.0"
    assert node.get("fill") == "#994422"
    assert [span.text for span in node] == ["Control <A> & B", "实验条件"]
    from web_frontend.backend.paper_figure_service import save_paper_figure
    saved = save_paper_figure(tmp_path, request.sources, options, data, coverage)
    recipe = json.loads((tmp_path / saved["meta"]["name"]).read_text())
    restored, _ = compose_paper_figure(tmp_path, recipe["sources"], recipe["options"])
    assert restored == data


@pytest.mark.parametrize("patch", [{"x": float("nan")}, {"y": 2}, {"font_pt": 0},
                                   {"font_family": "unknown"}, {"color": "url(https://example.org)"}])
def test_text_annotations_reject_invalid_styles_and_positions(tmp_path, patch):
    from pydantic import ValidationError
    annotation = {"text": "Note", "x": .2, "y": .3, **patch}
    with pytest.raises(ValidationError):
        PaperFigureRequest(sources=["one.svg", "two.svg"], annotations=[annotation])
    for name in ["one.svg", "two.svg"]:
        svg_file(tmp_path / name, 100, 60)
    with pytest.raises(ValueError):
        compose_paper_figure(tmp_path, ["one.svg", "two.svg"], {"annotations": [annotation]})


@pytest.mark.parametrize("legacy_options", [{}, {"preserve_sources": []}, {"preserve_sources": ["other.svg"]}])
def test_preserved_png_does_not_switch_to_a_newer_svg_or_restyle_text(tmp_path, legacy_options):
    import os
    Image.new("RGB", (240, 180), "#4dbbd5").save(tmp_path / "precursor_mass_diff.png")
    svg_file(tmp_path / "precursor_mass_diff.svg", 240, 180, "Dense ticks")
    os.utime(tmp_path / "precursor_mass_diff.svg", (2_000_000_000, 2_000_000_000))
    svg_file(tmp_path / "other.svg", 240, 180)
    original = (tmp_path / "precursor_mass_diff.png").read_bytes()
    data, coverage = compose_paper_figure(tmp_path, ["precursor_mass_diff.png", "other.svg"], {
        "font_pt": 14, **legacy_options})
    page = ET.fromstring(data)
    panels = page.findall("s:image", NS)
    assert panels[0].get(f"{{{XLINK}}}href").startswith("data:image/png;base64,")
    assert coverage == [False, False]
    vector = ET.fromstring(base64.b64decode(panels[1].get(f"{{{XLINK}}}href").split(",")[1]))
    assert vector.find(".//s:text", NS).get("style") == "font:12px serif"
    assert (tmp_path / "precursor_mass_diff.png").read_bytes() == original


def test_saved_png_snapshot_and_editable_svg_match_preview(tmp_path, monkeypatch):
    import io
    import math
    from web_frontend.backend.paper_figure_service import save_paper_figure
    for name in ["one.svg", "two.svg"]:
        svg_file(tmp_path / name, 240, 180)
    sources = ["one.svg", "two.svg"]
    options = {"preserve_sources": sources, "font_pt": 14}
    svg, coverage = compose_paper_figure(tmp_path, sources, options)
    view = list(map(float, ET.fromstring(svg).get("viewBox").split()))
    width = math.floor(180 * 300 / 25.4 + .5)
    height = math.floor(width * view[3] / view[2] + .5)
    output = io.BytesIO()
    Image.new("RGB", (width, height), "#4dbbd5").save(output, format="PNG")
    png = output.getvalue()
    result = save_paper_figure(tmp_path, sources, options, svg, coverage, png=png)
    assert result["file"]["name"].endswith(".png")
    assert (tmp_path / result["file"]["name"]).read_bytes() == png
    assert (tmp_path / result["vector"]["name"]).read_bytes() == svg
    recipe = json.loads((tmp_path / result["meta"]["name"]).read_text())
    restored, _ = compose_paper_figure(tmp_path, recipe["sources"], recipe["options"])
    assert restored == svg
    with pytest.raises(ValueError, match="有效的 PNG"):
        save_paper_figure(tmp_path, sources, options, svg, coverage, png=b"invalid")
    before = set((tmp_path / "merged_figures").iterdir())
    replace = type(tmp_path).replace

    def fail_png_publish(path, target):
        if path.name.endswith(".png.tmp"):
            raise OSError("disk write failed")
        return replace(path, target)

    monkeypatch.setattr(type(tmp_path), "replace", fail_png_publish)
    with pytest.raises(OSError):
        save_paper_figure(tmp_path, sources, options, svg, coverage, png=png)
    assert set((tmp_path / "merged_figures").iterdir()) == before
