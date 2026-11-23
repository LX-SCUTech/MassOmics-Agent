import json

import pandas as pd
import pytest
from PIL import Image

from src.artifact_manifest import ArtifactManifest
from src.plot_spec import render_plot_specs


def _manifest_with_csv(tmp_path, logical_name="differential_results"):
    source_dir = tmp_path / "analysis"
    source_dir.mkdir()
    csv_path = source_dir / "differential.csv"
    pd.DataFrame({
        "metabolite": ["M1", "M2", "M3", "M4"],
        "log2fc": [2.0, -1.5, 0.2, 1.2],
        "adjusted_p": [0.001, 0.02, 0.8, 0.04],
    }).to_csv(csv_path, index=False)
    manifest = ArtifactManifest()
    manifest.publish(
        [logical_name], producer_stage="statistics", tool_name="test-tool",
        output_dir=str(source_dir), structured={"files_created": [str(csv_path)]},
    )
    return manifest


def _volcano_spec(**overrides):
    spec = {
        "plot_id": "volcano-1",
        "chart_type": "volcano",
        "source_step": 2,
        "source_artifact": "differential_results",
        "field_mapping": {"x": "log2fc", "y": "adjusted_p", "label": "metabolite"},
        "transforms": ["y=-log10(y)"],
        "thresholds": {"adjusted_p": 0.05, "abs_log2_fc": 1.0},
        "statistical_method": "BH-adjusted t-test",
        "output_file": "volcano.png",
        "title": "Differential metabolites",
        "caption": "Points use adjusted p-values and log2 fold change.",
        "evidence_refs": [{"source_id": "DOI:10.1/example", "source_path": "figure.txt"}],
    }
    spec.update(overrides)
    return spec


def test_render_plot_spec_uses_manifest_data_and_writes_traceable_facts(tmp_path):
    manifest = _manifest_with_csv(tmp_path)

    result = render_plot_specs([_volcano_spec()], manifest=manifest, run_dir=str(tmp_path))

    plot_path = tmp_path / "visualizations" / "volcano.png"
    assert plot_path.is_file() and plot_path.stat().st_size > 1000
    with Image.open(plot_path) as image:
        assert image.width >= 600 and image.height >= 400
        assert image.convert("RGB").getbbox() is not None
    facts = json.loads((tmp_path / "visualizations" / "plot_facts.json").read_text(encoding="utf-8"))
    assert facts["plots"][0]["source_file"].endswith("differential.csv")
    assert facts["plots"][0]["source_row_count"] == 4
    assert facts["plots"][0]["derived_facts"]["significant_count"] == 3
    assert facts["plots"][0]["evidence_refs"][0]["source_id"] == "DOI:10.1/example"
    assert result["plot_facts_path"].endswith("plot_facts.json")
    assert "volcano-1" in {
        item["logical_name"] for item in manifest.to_dict()["artifacts"]
    }


def test_render_plot_spec_rejects_unknown_artifact_and_column(tmp_path):
    manifest = _manifest_with_csv(tmp_path)
    with pytest.raises(ValueError, match="未找到逻辑产物"):
        render_plot_specs(
            [_volcano_spec(source_artifact="missing")], manifest=manifest, run_dir=str(tmp_path)
        )
    with pytest.raises(ValueError, match="缺少字段"):
        render_plot_specs(
            [_volcano_spec(field_mapping={"x": "missing", "y": "adjusted_p"})],
            manifest=manifest, run_dir=str(tmp_path),
        )


def test_render_plot_spec_rejects_manifest_file_outside_run_dir(tmp_path):
    outside = tmp_path.parent / "outside-plot-source.csv"
    outside.write_text("name,value\na,1\n", encoding="utf-8")
    manifest = ArtifactManifest()
    manifest.publish(
        ["table"], producer_stage="statistics", tool_name="test-tool",
        output_dir=str(outside.parent), structured={"files_created": [str(outside)]},
    )
    spec = {
        "plot_id": "bar-1", "chart_type": "bar", "source_artifact": "table",
        "field_mapping": {"x": "name", "y": "value"}, "output_file": "bar.png",
    }

    with pytest.raises(ValueError, match="运行目录"):
        render_plot_specs([spec], manifest=manifest, run_dir=str(tmp_path))


def test_render_bar_accepts_categorical_x_field(tmp_path):
    manifest = _manifest_with_csv(tmp_path)
    spec = {
        "plot_id": "bar-1", "chart_type": "bar",
        "source_artifact": "differential_results",
        "field_mapping": {"x": "metabolite", "y": "log2fc"},
        "output_file": "bar.png",
    }

    result = render_plot_specs([spec], manifest=manifest, run_dir=str(tmp_path))

    assert result["plots"][0]["derived_facts"]["plotted_point_count"] == 4
    assert (tmp_path / "visualizations" / "bar.png").stat().st_size > 1000


def test_render_bar_uses_source_file_sort_and_limit(tmp_path):
    source_dir = tmp_path / "analysis"
    source_dir.mkdir()
    wanted = source_dir / "importance.csv"
    pd.DataFrame({
        "feature_id": ["F1", "F2", "F3"],
        "importance": [0.1, 0.9, 0.5],
    }).to_csv(wanted, index=False)
    other = source_dir / "other.csv"
    pd.DataFrame({
        "feature_id": ["wrong"], "importance": [100.0]
    }).to_csv(other, index=False)
    manifest = ArtifactManifest()
    manifest.publish(
        ["statistics"], producer_stage="statistics", tool_name="rf",
        output_dir=str(source_dir),
        structured={"files_created": [str(other), str(wanted)]},
    )
    spec = {
        "plot_id": "rf", "chart_type": "bar", "source_artifact": "statistics",
        "source_file": "importance.csv",
        "field_mapping": {"x": "feature_id", "y": "importance"},
        "sort_by": "importance", "sort_order": "desc", "limit": 2,
        "output_file": "rf.png",
    }

    result = render_plot_specs([spec], manifest=manifest, run_dir=str(tmp_path))

    facts = result["plots"][0]
    assert facts["source_file"].endswith("importance.csv")
    assert facts["derived_facts"]["plotted_point_count"] == 2
