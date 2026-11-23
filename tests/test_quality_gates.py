"""测试质量门集成。"""
import json
from pathlib import Path
import pytest


def test_collision_detection_import():
    """测试碰撞检测模块可导入。"""
    try:
        from agent_c.quality_gates.collision_detection import audit_pdf
        assert callable(audit_pdf)
    except ImportError as exc:
        pytest.skip(f"PyMuPDF not installed: {exc}")


def test_panel_alignment_import():
    """测试面板对齐模块可导入。"""
    from agent_c.quality_gates.panel_alignment import audit_layout_manifest
    assert callable(audit_layout_manifest)


def test_panel_alignment_self_test():
    """测试面板对齐核心逻辑（不依赖外部库）。"""
    from agent_c.quality_gates.panel_alignment import audit_layout_manifest

    # 对齐的布局
    aligned = {
        "schema_version": 1,
        "backend": "test",
        "figure": {"width_pt": 300, "height_pt": 200},
        "panels": [
            {"id": "a", "bbox_pt": [20, 110, 130, 180], "grid_id": "g", "row_start": 0, "row_stop": 1, "col_start": 0, "col_stop": 1},
            {"id": "b", "bbox_pt": [170, 110, 280, 180], "grid_id": "g", "row_start": 0, "row_stop": 1, "col_start": 1, "col_stop": 2},
        ],
    }

    result = audit_layout_manifest(aligned)
    assert result["verdict"] == "PASS"
    assert result["summary"]["fail"] == 0


def test_panel_alignment_misaligned():
    """测试检测到不对齐的布局。"""
    from agent_c.quality_gates.panel_alignment import audit_layout_manifest

    # 不对齐的布局（第二个面板向下偏移）
    misaligned = {
        "schema_version": 1,
        "backend": "test",
        "figure": {"width_pt": 300, "height_pt": 200},
        "panels": [
            {"id": "a", "bbox_pt": [20, 110, 130, 180], "grid_id": "g", "row_start": 0, "row_stop": 1, "col_start": 0, "col_stop": 1},
            {"id": "b", "bbox_pt": [170, 105, 280, 175], "grid_id": "g", "row_start": 0, "row_stop": 1, "col_start": 1, "col_stop": 2},
        ],
    }

    result = audit_layout_manifest(misaligned)
    assert result["verdict"] == "FIX BEFORE DELIVERY"
    assert result["summary"]["fail"] > 0


def test_collision_detection_self_test():
    """测试碰撞检测核心逻辑（不依赖 PDF）。"""
    try:
        from agent_c.quality_gates.collision_detection import audit_geometries, PageGeometry, TextBox, TraceBox
    except ImportError:
        pytest.skip("PyMuPDF not installed")

    # 干净的页面（无碰撞）
    clean = PageGeometry(
        page=1,
        bbox=(0, 0, 200, 120),
        texts=[TextBox(0, "Clear", (50, 20, 90, 32))],
        traces=[TraceBox(0, "Clear", (50, 20, 90, 32))],
    )

    result = audit_geometries([clean])
    assert result["verdict"] == "PASS"
    assert result["summary"]["fail"] == 0


# ──────────────────────────────────────────────
# AC-Q：真实渲染 → 质量门；故意遮挡；缺 PDF 记 unverified
# ──────────────────────────────────────────────

def _write_minimal_heatmap(root: Path) -> None:
    import pandas as pd

    pd.DataFrame(
        [["F1", 1.0, 1.1], ["F2", 5.0, 0.2]],
        columns=["feature_id", "S1", "S2"],
    ).to_csv(root / "annotated_abundance.csv", index=False)
    pd.DataFrame(
        [
            ["F1", "Compound A", 2.1, "ms2_match", 1],
            ["F2", "Compound B", 1.5, "ms2_match", 2],
        ],
        columns=["feature_id", "compound_name", "VIP", "annotation_source", "candidate_count"],
    ).to_csv(root / "feature_annotations.csv", index=False)
    pd.DataFrame(
        [["S1", "batch_A"], ["S2", "ctrl"]], columns=["Sample", "Group"]
    ).to_csv(root / "sample_annotations.csv", index=False)


def test_real_render_feeds_quality_gate_not_import_only(tmp_path):
    """真实渲染科学图 → 产出 PDF → 运行质量门；证明不是只 import。"""
    from agent_c.scientific_plots import render_scientific_plot

    _write_minimal_heatmap(tmp_path)
    result = render_scientific_plot("annotated_heatmap", tmp_path, tmp_path / "fig.png", {})
    assert Path(result["outputs"]["pdf"]).is_file()
    quality = result["quality"]
    assert quality["status"] in {"checked", "unverified"}
    if quality["status"] == "checked":
        assert quality["verdict"] in {
            "PASS", "REVIEW REQUIRED", "FIX BEFORE DELIVERY", "NOT AUDITABLE"
        }
    assert result["semantic_audit"]["layout_manifest"]["panels"]


def test_deliberate_text_overlap_is_a_fail():
    """故意遮挡（文字互相覆盖）必须被判 FAIL，而不是只 import 后 PASS。"""
    from agent_c.quality_gates.collision_detection import (
        PageGeometry,
        TextBox,
        audit_geometries,
    )

    page = PageGeometry(
        page=1,
        bbox=(0, 0, 200, 120),
        texts=[TextBox(0, "Alpha", (10, 10, 90, 30)), TextBox(1, "Beta", (20, 14, 100, 34))],
    )
    result = audit_geometries([page])
    assert result["verdict"] == "FIX BEFORE DELIVERY"
    assert result["summary"]["fail"] > 0


def test_missing_pdf_is_reported_unverified(tmp_path):
    """缺 PDF 时质量状态必须是 unverified，且图注不得写成 PASS。"""
    from agent_c.figure_pipeline import _quality_note

    item = {
        "quality": {
            "pdf": None,
            "collision": {
                "status": "unverified",
                "verdict": "NOT AUDITABLE",
                "reason": "final PDF not available for collision audit",
            },
        }
    }
    note = _quality_note(item, zh=True)
    assert "unverified" in note
    assert "PASS" not in note.upper()


def test_figure_pipeline_marks_collision_gate_without_pdf(tmp_path, monkeypatch):
    """即使 enable_quality_gates，缺 PDF 的图卡也记 unverified 而不是省略字段。"""
    import pandas as pd
    from PIL import Image

    from agent_c.figure_pipeline import render_jobs

    import sys

    monkeypatch.setitem(sys.modules, "vl_convert", None)
    pd.DataFrame(
        {"Sample": ["A1", "A2", "B1", "B2"], "PC1": [1.0, 2.0, -1.0, -2.0], "PC2": [2.0, 1.0, -2.0, -1.0]}
    ).to_csv(tmp_path / "pca_scores.csv", index=False)
    metadata = tmp_path / "metadata.csv"
    pd.DataFrame({"Sample": ["A1", "A2", "B1", "B2"], "Group": ["A", "A", "B", "B"]}).to_csv(
        metadata, index=False
    )
    result = render_jobs(
        [{"figure_id": "Figure 1", "plot_type": "pca", "status": "ready", "data_dir": str(tmp_path)}],
        output_dir=tmp_path / "out",
        metadata_csv=metadata,
        use_literature=False,
        enable_quality_gates=True,
    )[0]
    assert result["status"] == "rendered"
    with Image.open(result["png"]):
        pass
    collision = result.get("collision_audit")
    assert collision is not None
    if not Path(result["png"]).with_suffix(".pdf").is_file():
        assert collision["status"] == "unverified"



def test_collision_spatial_index_preserves_exact_findings(monkeypatch):
    import random
    from agent_c.quality_gates import collision_detection as collision
    rng = random.Random(7)
    page = collision.PageGeometry(page=1, bbox=(0, 0, 600, 600))
    page.texts = [collision.TextBox(i, str(i), (x, y, x+15, y+8))
                  for i, (x, y) in enumerate((rng.uniform(0, 570), rng.uniform(0, 570)) for _ in range(25))]
    page.fills = [collision.FilledRegion(i, (x, y, x+20, y+20), 'fixture')
                  for i, (x, y) in enumerate((rng.uniform(0, 570), rng.uniform(0, 570)) for _ in range(300))]
    page.strokes = [collision.StrokePath(i, (x, y, x+30, y), 3, (((x, y), (x+30, y)),))
                    for i, (x, y) in enumerate((rng.uniform(0, 570), rng.uniform(0, 570)) for _ in range(100))]
    indexed = collision.audit_page_geometry(page)
    class FullScan:
        def __init__(self, objects, *args): self.objects = objects
        def query(self, rect): return self.objects
    monkeypatch.setattr(collision, '_GeometryIndex', FullScan)
    assert indexed == collision.audit_page_geometry(page)
