import importlib

import numpy as np
import pytest
from PIL import Image


@pytest.mark.parametrize(
    "module_name, symbol",
    [
        ("literature_corpus", "retrieve_corpus"),
        ("literature_evidence", "collect_evidence_cards"),
        ("literature_figure_style", "build_initial_plot_config"),
        ("literature_paths", "resolve_literature_dirs"),
        ("literature_plot_knowledge", "match_plot_literature"),
    ],
)
def test_literature_adapters_share_the_same_implementation(module_name, symbol):
    standalone = importlib.import_module(f"agent_c.plotting.{module_name}")
    backend = importlib.import_module(f"web_frontend.backend.{module_name}")
    assert getattr(standalone, symbol) is getattr(backend, symbol)


@pytest.mark.parametrize("namespace", ["agent_c.plotting", "web_frontend.backend"])
def test_score_plot_writes_to_explicit_output(namespace, tmp_path):
    renderer = importlib.import_module(f"{namespace}.plot_renderer")
    theme = importlib.import_module(f"{namespace}.plot_theme")
    output = tmp_path / namespace / "figures" / "pca.png"
    config = theme.normalize_plot_config(
        {"title": "PCA", "figure_size": [4, 3]}, plot_type="pca", color_keys=["A", "B"]
    )
    result = renderer.render_score_plot_png(
        scores=np.array([[0.1, -0.3], [-0.2, 0.15], [0.05, 0.4], [-0.11, -0.2]]),
        groups=["A", "A", "B", "B"],
        sample_names=["S1", "S2", "S3", "S4"],
        axis_names=["PC1", "PC2"],
        plot_config=config,
        output_path=output,
    )
    assert result.resolve() == output.resolve()
    with Image.open(output) as image:
        assert image.format == "PNG"
        assert image.width > 100 and image.height > 100
        image.verify()


def test_web_score_renderer_preserves_explicit_method_and_metadata(tmp_path, monkeypatch):
    from agent_c.plotting import plot_renderer as shared
    from web_frontend.backend import plot_renderer as backend

    captured = {}
    output = tmp_path / "plsda.png"
    metadata = tmp_path / "metadata.csv"

    def render(**kwargs):
        captured.update(kwargs)
        return kwargs["output_path"]

    monkeypatch.setattr(shared, "render_score_plot_png", render)
    result = backend.render_score_plot_png(
        scores=np.array([[0.1, -0.3], [-0.2, 0.15]]),
        groups=["A", "B"], sample_names=["S1", "S2"],
        axis_names=["PC1", "PC2"], plot_config={"plot_type": "pca"},
        output_path=output, plot_type="plsda", metadata_csv=metadata,
    )
    assert result == output
    assert captured["plot_type"] == "plsda"
    assert captured["metadata_csv"] == metadata


def test_cli_environment_and_web_session_paths_use_same_roots(tmp_path, monkeypatch):
    import config
    from web_frontend.backend import session_storage

    monkeypatch.setenv("MOA_INPUTSPACE", str(tmp_path / "custom-input"))
    monkeypatch.setenv("MOA_OUTPUTSPACE", str(tmp_path / "custom-output"))
    try:
        importlib.reload(config)
        assert config.MOA_INPUTSPACE == str(tmp_path / "custom-input")
        assert config.MOA_OUTPUTSPACE == str(tmp_path / "custom-output")
        assert session_storage.session_upload_dir(tmp_path, "demo") == tmp_path / "custom-input" / "demo"
        assert session_storage.session_work_dir(tmp_path, "demo") == tmp_path / "custom-output" / "demo"
    finally:
        monkeypatch.undo()
        importlib.reload(config)


def test_cli_edited_plot_path_does_not_create_a_web_session(tmp_path):
    from agent_c.plotting.session_storage import edited_plots_dir

    assert edited_plots_dir(tmp_path) == tmp_path / "edited_plots"
    assert not (tmp_path / "edited_plots").exists()


# ──────────────────────────────────────────────
# 共享语义配色与真实解释率（AC-V）
# ──────────────────────────────────────────────

def test_semantic_colors_stable_across_figures_and_row_order():
    from agent_c.plotting.plot_theme import QC_NEUTRAL_COLOR, semantic_color_map

    first = semantic_color_map(["Group2", "Group1", "Group3"])
    subset = semantic_color_map(["Group3", "Group1"])
    assert first["Group1"] == subset["Group1"]
    assert first["Group3"] == subset["Group3"]
    # 行序变化不改变同一语义组的颜色
    assert semantic_color_map(["Group1", "Group2"])["Group2"] == semantic_color_map(["Group2", "Group1"])["Group2"]
    # QC 角色固定中性色，与生物等级区分
    assert semantic_color_map(["DY-QC-1", "Group1"])["DY-QC-1"] == QC_NEUTRAL_COLOR


def test_user_palette_overrides_semantic_defaults():
    from agent_c.plotting.plot_theme import semantic_color_map

    resolved = semantic_color_map(["A", "B"], palette={"A": "#123456"})
    assert resolved["A"] == "#123456"
    assert resolved["B"].startswith("#") and resolved["B"] != "#123456"


def test_explained_variance_small_percent_not_guessed(tmp_path):
    from agent_c.plotting.plot_renderer import (
        annotate_axis_names_with_explained_variance,
        load_explained_variance,
    )

    scores = tmp_path / "pca_scores.csv"
    scores.write_text("PC1,PC2\n0.0,0.1\n", encoding="utf-8")
    (tmp_path / "pca_explained_variance.csv").write_text(
        "component,explained_variance_percent\nPC1,0.5\nPC2,0.4\n", encoding="utf-8"
    )
    variance = load_explained_variance(scores)
    assert variance["values"] == {"PC1": 0.5, "PC2": 0.4}  # 0.5% 不因数值小被当成比例
    labels = annotate_axis_names_with_explained_variance(["PC1", "PC2"], variance)
    assert labels == ["PC1 (0.50%)", "PC2 (0.40%)"]


def test_explained_variance_rejects_cumulative_and_r2y(tmp_path):
    from agent_c.plotting.plot_renderer import load_explained_variance

    scores = tmp_path / "plsda_scores.csv"
    scores.write_text("Comp1,Comp2\n0.0,0.1\n", encoding="utf-8")
    (tmp_path / "plsda_explained_variance.csv").write_text(
        "component,cumulative_percent,r2y\nComp1,34.9,0.92\n", encoding="utf-8"
    )
    variance = load_explained_variance(scores)
    assert variance["values"] == {}  # cumulative / R2Y 不得冒充单成分解释率
    assert set(variance["rejected_columns"]) >= {"cumulative_percent", "r2y"}


def test_plsda_explained_variance_label_states_x_not_r2y(tmp_path):
    from agent_c.plotting.plot_renderer import (
        annotate_axis_names_with_explained_variance,
        load_explained_variance,
    )

    scores = tmp_path / "plsda_scores.csv"
    scores.write_text("Comp1,Comp2\n0.0,0.1\n", encoding="utf-8")
    (tmp_path / "plsda_explained_variance.csv").write_text(
        "component,explained_variance_percent\nComp1,34.91\nComp2,10.20\n", encoding="utf-8"
    )
    labels = annotate_axis_names_with_explained_variance(
        ["Comp1", "Comp2"], load_explained_variance(scores)
    )
    assert labels[0] == "Comp1 (X 34.91%)"
    assert "R2Y" not in labels[0]

