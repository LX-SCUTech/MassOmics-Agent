"""On-demand plots must render the selected data and be usable in a paper figure."""
import hashlib
import json
from xml.etree import ElementTree as ET

import pytest

from agent_c.paper_figure import compose_paper_figure
from agent_c.requested_plot import generate_requested_plot, read_plot_table
from web_frontend.backend import webapp
from web_frontend.backend.request_models import RequestedPlotRequest


def density_with_medians():
    return {"layer": [
        {"transform": [{"density": "area", "groupby": ["group"], "as": ["area", "density"]}],
         "mark": "line", "encoding": {"x": {"field": "area", "type": "quantitative"},
                                      "y": {"field": "density", "type": "quantitative"}}},
        {"mark": {"type": "rule", "strokeDash": [4, 2]},
         "encoding": {"x": {"field": "area", "aggregate": "median", "type": "quantitative"}}},
    ], "encoding": {"color": {"field": "group", "type": "nominal"}}}


class Model:
    model = "test-model"

    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def think_complete(self, messages, **kwargs):
        self.calls.append([m.copy() for m in messages])
        return json.dumps(next(self.responses))


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "uploads"
    folder.mkdir()
    path = folder / "areas.tsv"
    path.write_text("group\tarea\nlot-one\t11\nlot-one\t12\nlot-one\t13\nlot-two\t18\nlot-two\t19\nlot-two\t20\n")
    return path


def test_web_generates_real_svg_repairs_code_and_round_trips_data(source, tmp_path, monkeypatch):
    output = tmp_path / "results"
    # Same relative name in uploads and results, with deliberately different data.
    output.mkdir()
    (output / source.name).write_text("other\n12\n")
    model = Model({"mark": "point", "encoding": {"x": {"field": "unknown"}}}, density_with_medians())
    monkeypatch.setattr(webapp, "LLM_Client", lambda **_: model)
    monkeypatch.setattr(webapp, "db_get_session", lambda _: {"id": "s"})
    monkeypatch.setattr(webapp, "resolve_storage_slug", lambda _: "s")
    monkeypatch.setattr(webapp, "storage_upload_dir", lambda *_: source.parent)
    monkeypatch.setattr(webapp, "session_work_dir", lambda *_: output)
    response = webapp.requested_plot("s", RequestedPlotRequest(source_kind="input", source_rel=source.name,
                                                             instruction="各组峰面积密度曲线及中位线"))
    assert len(model.calls) == 2 and "unknown" in model.calls[1][-1]["content"]
    prompt = json.loads(model.calls[0][1]["content"])
    assert set(prompt["columns"]) == {"group", "area"}
    assert prompt["columns"]["area"] == "int64"
    assert "lot-one" not in str(model.calls)
    spec = json.loads((output / response["code"]).read_text())
    assert response["rows"] == len(spec["data"]["values"]) == 6
    assert spec["data"]["values"][0] == {"group": "lot-one", "area": 11}
    assert len(spec["layer"]) == 2 and "data" not in response["program"]
    svg_path = output / response["figure"]
    svg = ET.parse(svg_path)
    assert any("mark-line role-mark" in g.get("class", "") for g in svg.iter())
    assert any("mark-rule role-mark" in g.get("class", "") for g in svg.iter())
    assert json.loads((svg_path.parent / "source.json").read_text())["sha256"] == hashlib.sha256(source.read_bytes()).hexdigest()
    (output / "second.svg").write_bytes(svg_path.read_bytes())
    _, coverage = compose_paper_figure(output, [response["figure"], "second.svg"], {})
    assert coverage == [False, False]


@pytest.mark.parametrize("invalid", [
    {"data": {"url": "https://example.org/data.csv"}},
    {"data": {"values": [{"area": 3}]}},
    {"layer": [{"data": {"url": "other.csv"}, "mark": "circle"}]},
    {"datasets": {"table": [{"area": 3}]}},
    {"encoding": {"x": {"datum": {"expr": "2"}}}},
    {"transform": [{"filter": {"and": ["datum.area === 2"]}}]},
    {"transform": [{"filter": {"field": "area", "gt": 1000}}]},
    {"transform": [{"density": "area", "steps": 100000000, "as": ["x", "y"]}]},
    {"transform": [{"aggregate": [{"op": "sum", "field": "area", "as": "total"}]}]},
])
def test_invalid_program_never_publishes_partial_output(invalid, source, tmp_path):
    output = tmp_path / "out"
    spec = {"mark": "point", "encoding": {"x": {"field": "area", "type": "quantitative"}}, **invalid}
    with pytest.raises(ValueError):
        generate_requested_plot(table_root=source.parent, source_rel=source.name, source_kind="input",
                                output_root=output, instruction="plot", client=Model(spec, spec))
    assert not list(output.rglob("*.svg")) and not list(output.rglob("*.json"))


def test_unsupported_request_returns_model_reason_without_retry(source, tmp_path):
    model = Model({"error": "缺少时间列"})
    with pytest.raises(ValueError, match="缺少时间列"):
        generate_requested_plot(table_root=source.parent, source_rel=source.name, source_kind="input",
                                output_root=tmp_path / "out", instruction="时间序列", client=model)
    assert len(model.calls) == 1


def test_source_must_belong_to_session_and_have_unambiguous_header(source, tmp_path):
    with pytest.raises(ValueError):
        read_plot_table(tmp_path / "other", str(source))
    linked = source.parent / "other.csv"
    linked.symlink_to(tmp_path / "outside.csv")
    (tmp_path / "outside.csv").write_text("x\n2\n")
    with pytest.raises(ValueError):
        read_plot_table(source.parent, linked.name)
    source.write_text("x\tx\n1\t2\n")
    with pytest.raises(ValueError, match="重名"):
        read_plot_table(source.parent, source.name)


def test_table_guide_uses_selected_root_and_same_headers_as_render(source, tmp_path, monkeypatch):
    output = tmp_path / "results"
    output.mkdir()
    (output / source.name).write_text("\tPC1\tPC2\nDY-1a\t1.5\t2\n", encoding="utf-8")
    monkeypatch.setattr(webapp, "db_get_session", lambda _: {"id": "s"})
    monkeypatch.setattr(webapp, "resolve_storage_slug", lambda _: "s")
    monkeypatch.setattr(webapp, "storage_upload_dir", lambda *_: source.parent)
    monkeypatch.setattr(webapp, "session_work_dir", lambda *_: output)
    assert webapp.requested_plot_table("s", "output", source.name) == {
        "rows": 1, "columns": [{"name": "row_id", "numeric": False}, {"name": "PC1", "numeric": True},
                               {"name": "PC2", "numeric": True}]}
    info = webapp.requested_plot_table("s", "input", source.name)
    assert info["rows"] == 6
    assert info["columns"] == [{"name": "group", "numeric": False}, {"name": "area", "numeric": True}]
    assert read_plot_table(output, source.name)[0].iloc[0]["row_id"] == "DY-1a"
    with pytest.raises(webapp.HTTPException) as err:
        webapp.requested_plot_table("s", "input", "../results/" + source.name)
    assert err.value.status_code == 400


def test_vip_lollipop_rebinds_table_and_renders_only_top_15(tmp_path):
    from random import Random

    folder = tmp_path / "mixOmics" / "结果"
    folder.mkdir(parents=True)
    table = folder / "vip_scores.csv"
    indices = list(range(993))
    Random(42).shuffle(indices)
    table.write_text("Feature,VIP\n" + "".join(f"FT{i:04d},{i / 300:.6f}\n" for i in indices))
    model = Model({
        "data": {"url": table.name, "format": {"type": "csv"}},
        "transform": [
            {"window": [{"op": "row_number", "as": "rank"}], "sort": [{"field": "VIP", "order": "descending"}]},
            {"filter": "datum.rank <= 15"},
        ],
        "encoding": {"y": {"field": "Feature", "type": "nominal", "sort": "-x"},
                     "x": {"field": "VIP", "type": "quantitative"}},
        "layer": [
            {"data": {"name": "table"}, "mark": "rule", "encoding": {"x2": {"datum": 0}}},
            {"data": {"values": []}, "mark": "circle"},
        ],
    })
    result = generate_requested_plot(table_root=tmp_path, source_rel=table.relative_to(tmp_path).as_posix(),
                                     source_kind="output", output_root=tmp_path, instruction="前15个VIP的水平棒棒糖图",
                                     client=model)
    assert len(model.calls) == 1
    saved = json.loads((tmp_path / result["code"]).read_text())
    assert len(saved["data"]["values"]) == 993
    assert all("data" not in layer for layer in saved["layer"])
    assert saved["transform"][1] == {"filter": {"field": "rank", "lte": 15}}
    svg = ET.parse(tmp_path / result["figure"])
    marks = next(g for g in svg.iter() if "mark-symbol role-mark" in g.get("class", ""))
    expected = [f"FT{i:04d}" for i in range(992, 977, -1)]
    assert len(marks) == len(expected)
    # Check the rendered dots in screen order, independent of CSV row order.
    dots = sorted(marks, key=lambda dot: float(dot.attrib["transform"].split(",")[1].split(")")[0]))
    for dot, feature in zip(dots, expected):
        assert feature in dot.attrib["aria-label"]


@pytest.mark.parametrize("declaration", [None, {}, {"name": "source"}, {"values": []},
                                          {"url": "mixOmics/结果/vip_scores.csv"}])
def test_normalizes_standard_single_table_placeholders(declaration):
    import pandas as pd
    from agent_c.requested_plot import _program

    raw = {"data": declaration, "mark": "circle", "encoding": {"x": {"field": "VIP", "type": "quantitative"}}}
    spec = _program(json.dumps(raw), pd.DataFrame({"VIP": [1.5]}), "mixOmics/结果/vip_scores.csv")
    assert spec["data"] == {"values": []}
