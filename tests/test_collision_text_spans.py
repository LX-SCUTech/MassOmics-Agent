"""Audit real PDF annotation spans without treating their empty gap as text."""
from pathlib import Path

import pytest

from agent_c.quality_gates.collision_detection import audit_pdf, extract_pdf_geometry


def _annotation_pdf(path: Path, stroke_x: float, overlap: bool = False) -> None:
    fitz = pytest.importorskip("pymupdf")
    doc = fitz.open()
    page = doc.new_page(width=200, height=160)
    page.insert_text((40, 70), "DY-2-1", fontsize=8)
    page.insert_text((61 if overlap else 73, 73), "DY-2-2", fontsize=8)
    page.draw_line((stroke_x, 56), (stroke_x, 80), width=0.5)
    doc.save(path)
    doc.close()


def test_leader_in_gap_between_nearby_annotations_is_not_a_collision(tmp_path):
    path = tmp_path / "separate_labels.pdf"
    _annotation_pdf(path, 70)
    geometry = extract_pdf_geometry(path)[0]
    labels = [text for text in geometry.texts if "DY-2-" in text.text]
    assert [text.text for text in labels] == ["DY-2-1", "DY-2-2"]
    assert audit_pdf(path)["verdict"] == "PASS"


def test_leader_crossing_actual_annotation_still_blocks_delivery(tmp_path):
    path = tmp_path / "crossed_label.pdf"
    _annotation_pdf(path, 48)
    result = audit_pdf(path)
    assert any(f["kind"] == "text-stroke" and f["severity"] == "FAIL"
               for f in result["findings"])


def test_overlapping_independent_annotations_still_block_delivery(tmp_path):
    path = tmp_path / "overlapping_labels.pdf"
    # Same origin makes the two independent glyph runs truly overlap; merely
    # placing adjacent labels on one extracted PDF line is not a collision.
    fitz = pytest.importorskip("pymupdf")
    doc = fitz.open()
    page = doc.new_page(width=200, height=160)
    page.insert_text((40, 70), "DY-2-1", fontsize=8)
    page.insert_text((40, 70), "DY-2-2", fontsize=8)
    page.draw_line((110, 56), (110, 80), width=0.5)
    doc.save(path)
    doc.close()
    result = audit_pdf(path)
    assert any(f["kind"] == "text-text" and f["severity"] == "FAIL"
               for f in result["findings"])


def test_separately_encoded_glyphs_are_not_duplicate_text_runs(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "glyphs.pdf"
    doc = fitz.open()
    page = doc.new_page(width=200, height=160)
    xpos = 40
    for char in "Feature":
        page.insert_text((xpos, 70), char, fontsize=8)
        xpos += fitz.get_text_length(char, fontsize=8)
    doc.save(path)
    doc.close()
    assert audit_pdf(path)["verdict"] == "PASS"
