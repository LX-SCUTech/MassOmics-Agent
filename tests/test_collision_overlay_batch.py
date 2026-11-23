"""Focused regression for the batched collision-overlay writer.

The diagnostic overlay must keep every QA finding and leave the source PDF
untouched, while batching drawing per page (a single content commit per page).
The previous per-finding ``page.draw_rect`` loop wrote one content update per
box, so tens of thousands of findings made overlay generation dominate the QA
step. These checks read the actually rendered overlay PDF instead of mirroring
the implementation.
"""
from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from agent_c.quality_gates.collision_detection import write_overlay_pdf  # noqa: E402

try:  # PyMuPDF exposes either import name depending on release.
    import pymupdf  # type: ignore
except ImportError:  # pragma: no cover - older installs
    try:
        import fitz as pymupdf  # type: ignore
    except ImportError:  # pragma: no cover - dependency absence
        pymupdf = None


def _rect_matches(rect, target, tolerance: float = 0.51) -> bool:
    return all(abs(float(a) - float(b)) <= tolerance for a, b in zip(tuple(rect), tuple(target)))


def _stroke_color(drawing):
    color = drawing.get("color")
    if color is None:
        return None
    try:
        values = tuple(round(float(value), 3) for value in color)
    except TypeError:
        return None
    return values[:3]


def _color_close(color, target, tolerance: float = 0.02) -> bool:
    return (
        color is not None
        and len(color) == 3
        and all(abs(float(a) - float(b)) <= tolerance for a, b in zip(color, target))
    )


@unittest.skipIf(pymupdf is None, "PyMuPDF is required for the overlay regression")
class BatchedOverlayTests(unittest.TestCase):
    def _source_pdf(self, path: Path, pages: int = 2) -> None:
        document = pymupdf.open()
        for _ in range(pages):
            document.new_page(width=240, height=180)
        document.save(path)
        document.close()

    @staticmethod
    def _findings(count: int = 600) -> list[dict]:
        findings: list[dict] = []
        for index in range(count):
            findings.append(
                {
                    "severity": "FAIL" if index % 3 else "WARN",
                    "kind": "text-stroke",
                    "page": 1 + (index % 2),
                    "message": "synthetic finding",
                    "text": f"label-{index}",
                    "text_bbox": [
                        10.0 + (index % 20),
                        10.0 + (index % 30),
                        40.0 + (index % 20),
                        24.0 + (index % 30),
                    ],
                    "other_bbox": (
                        [
                            1.0 + (index % 15),
                            2.0 + (index % 10),
                            5.0 + (index % 15),
                            6.0 + (index % 10),
                        ]
                        if index % 2 == 0
                        else None
                    ),
                    "object_count": 1,
                    "object_indexes": (0,),
                }
            )
        return findings

    def test_overlay_preserves_all_findings_and_batches_per_page(self):
        findings = self._findings()
        expected_boxes = sum(1 + (1 if finding["other_bbox"] else 0) for finding in findings)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.pdf"
            self._source_pdf(source)
            before = hashlib.sha256(source.read_bytes()).hexdigest()

            destination = root / "overlay.pdf"
            write_overlay_pdf(source, destination, findings)

            self.assertEqual(
                hashlib.sha256(source.read_bytes()).hexdigest(),
                before,
                "overlay writing must not modify the source PDF",
            )
            self.assertTrue(destination.is_file())

            document = pymupdf.open(destination)
            try:
                self.assertEqual(document.page_count, 2)
                drawings_by_page: dict[int, list] = {}
                contents_by_page: dict[int, list] = {}
                for page_number, page in enumerate(document, start=1):
                    drawings_by_page[page_number] = page.get_drawings()
                    contents_by_page[page_number] = page.get_contents()
                # One Shape per page must commit at most one extra content stream;
                # a per-finding draw_rect loop would append one per box.
                for page_number in (1, 2):
                    self.assertLessEqual(
                        len(contents_by_page[page_number]),
                        2,
                        f"overlay page {page_number} must batch drawing into one commit",
                    )

                boxes = [d["rect"] for ds in drawings_by_page.values() for d in ds]
                self.assertGreaterEqual(len(boxes), expected_boxes, "every finding box must be rendered")

                for finding in findings:
                    page_boxes = [d["rect"] for d in drawings_by_page[finding["page"]]]
                    self.assertTrue(
                        any(_rect_matches(box, finding["text_bbox"]) for box in page_boxes),
                        f"missing text box for {finding['text']}",
                    )
                    if finding["other_bbox"]:
                        self.assertTrue(
                            any(_rect_matches(box, finding["other_bbox"]) for box in page_boxes),
                            f"missing secondary box for {finding['text']}",
                        )

                colors = {
                    _stroke_color(drawing)
                    for ds in drawings_by_page.values()
                    for drawing in ds
                    if _stroke_color(drawing) is not None
                }
                self.assertTrue(
                    any(_color_close(color, (0.9, 0.05, 0.05)) for color in colors),
                    "FAIL findings must stay red",
                )
                self.assertTrue(
                    any(_color_close(color, (1.0, 0.55, 0.0)) for color in colors),
                    "WARN findings must stay orange",
                )
            finally:
                document.close()

    def test_out_of_range_page_is_skipped_without_losing_valid_findings(self):
        valid = [
            {
                "severity": "FAIL",
                "kind": "text-stroke",
                "page": 1,
                "message": "valid finding",
                "text": f"valid-{index}",
                "text_bbox": [10.0, 10.0 + index * 5, 40.0, 24.0 + index * 5],
                "other_bbox": None,
                "object_count": 1,
                "object_indexes": (0,),
            }
            for index in range(4)
        ]
        findings = valid + [{**valid[0], "page": 99, "text_bbox": [1.0, 1.0, 2.0, 2.0]}]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.pdf"
            self._source_pdf(source, pages=1)
            destination = root / "overlay.pdf"
            write_overlay_pdf(source, destination, findings)
            document = pymupdf.open(destination)
            try:
                boxes = [d["rect"] for d in document[0].get_drawings()]
                for finding in valid:
                    self.assertTrue(
                        any(_rect_matches(box, finding["text_bbox"]) for box in boxes),
                        f"valid finding on page 1 lost: {finding['text']}",
                    )
            finally:
                document.close()

    def test_overlay_refuses_to_overwrite_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.pdf"
            self._source_pdf(source, pages=1)
            with self.assertRaises(ValueError):
                write_overlay_pdf(source, source, self._findings(count=1))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
