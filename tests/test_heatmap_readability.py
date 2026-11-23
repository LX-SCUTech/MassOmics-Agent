"""Focused regression for readable default pagination of large heatmaps.

A default ``annotated_heatmap`` (no explicit ``display_top_n``/``page_size``)
must not squeeze a large selection into one figure with unreadable labels. The
renderer pages the complete selection at a documented rows-per-page default so
every selected row still renders, in the shared global row order and color
limits. These checks read the actually rendered pages and their audit rather
than only asserting on internal method calls.
"""
from __future__ import annotations

import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from agent_c.scientific_plots import (  # noqa: E402
    _DEFAULT_HEATMAP_PAGE_ROWS,
    _audit_pdf_quality,
    render_scientific_plot,
)


def _write_dataset(root: Path, n_features: int, n_samples: int = 4) -> list[str]:
    feature_ids = [f"F{index:03d}" for index in range(n_features)]
    samples = [f"S{index + 1}" for index in range(n_samples)]

    abundance_lines = ["feature_id," + ",".join(samples)]
    for row, fid in enumerate(feature_ids):
        values = [f"{1.0 + ((row * 7 + col * 3) % 11) * 0.5:.3f}" for col in range(n_samples)]
        abundance_lines.append(fid + "," + ",".join(values))
    (root / "annotated_abundance.csv").write_text(
        "\n".join(abundance_lines) + "\n", encoding="utf-8"
    )

    annotation_lines = ["feature_id,compound_name,VIP,annotation_source,candidate_count"]
    for row, fid in enumerate(feature_ids):
        annotation_lines.append(f"{fid},Compound {row},{3.0 - row * 0.01:.4f},library,{1 + (row % 2)}")
    (root / "feature_annotations.csv").write_text(
        "\n".join(annotation_lines) + "\n", encoding="utf-8"
    )

    sample_lines = ["Sample,Group"]
    for index, sample in enumerate(samples):
        sample_lines.append(f"{sample},G{index % 2 + 1}")
    (root / "sample_annotations.csv").write_text(
        "\n".join(sample_lines) + "\n", encoding="utf-8"
    )
    (root / "data_audit.json").write_text(
        json.dumps({"selection": "heatmap readability regression fixture"}), encoding="utf-8"
    )
    return feature_ids


class HeatmapReadabilityTests(unittest.TestCase):
    def test_many_samples_and_wrapped_ids_pass_final_pdf_collision_gate(self):
        """Keep every ID readable; fixed-width columns and tight line spacing regressed."""
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "data"
            root.mkdir()
            ids = _write_dataset(root, 3, n_samples=74)
            long_ids = ["RP_POS_source_row_947", "RP_POS_source_row_980", "RP_POS_source_row_3074"]
            for name in ("annotated_abundance.csv", "feature_annotations.csv"):
                path = root / name
                content = path.read_text()
                for old, new in zip(ids, long_ids):
                    content = content.replace(old, new)
                path.write_text(content)
            result = render_scientific_plot(
                "annotated_heatmap", root, base / "heatmap.png", {"row_label": "feature_id"}
            )
            audit = result["semantic_audit"]
            quality = _audit_pdf_quality(result["outputs"]["pdf"])
            self.assertEqual(quality["status"], "checked")
            self.assertEqual(quality["fail_count"], 0, quality.get("detail"))
            self.assertEqual(audit["counts"]["n_samples"], 74)
            self.assertEqual(set(audit["row_order"]), set(long_ids))
            self.assertEqual(audit["sizing"]["sample_ids"],
                             [f"S{i}" for i in range(1, 75, 2)] + [f"S{i}" for i in range(2, 75, 2)])
            self.assertGreaterEqual(audit["sizing"]["sample_label_pitch_pt"], 10.0)
            self.assertEqual({"".join(lines) for lines in audit["sizing"]["wrapped_row_labels"]},
                             set(long_ids))

    def test_default_page_rows_is_a_readability_cap(self):
        self.assertGreaterEqual(_DEFAULT_HEATMAP_PAGE_ROWS, 10)
        self.assertLessEqual(
            _DEFAULT_HEATMAP_PAGE_ROWS,
            200,
            "the default must keep large selections out of a single unreadable figure",
        )

    def test_default_large_selection_pages_without_dropping_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "data"
            root.mkdir()
            page_rows = _DEFAULT_HEATMAP_PAGE_ROWS
            n_features = page_rows * 2 + 7  # spans three pages
            feature_ids = _write_dataset(root, n_features)
            expected_pages = math.ceil(n_features / page_rows)

            result = render_scientific_plot(
                "annotated_heatmap", root, base / "heatmap.png", {"row_label": "feature_id"}
            )
            pagination = result["semantic_audit"]["pagination"]

            self.assertTrue(pagination["auto_page_applied"])
            self.assertEqual(pagination["page_size"], page_rows)
            self.assertEqual(pagination["page_size_source"], "auto_default")
            self.assertEqual(pagination["default_page_rows"], page_rows)
            self.assertEqual(pagination["total_selected_rows"], n_features)
            self.assertEqual(pagination["main_page_rows"], page_rows)
            self.assertEqual(pagination["n_pages"], expected_pages)
            self.assertIn(f"page 1/{expected_pages}", pagination["main_page_title"])
            self.assertIn(str(n_features), pagination["main_page_title"])

            pages = pagination["pages"]
            rendered_ids = [fid for page in pages for fid in page["feature_ids"]]
            # Every selected row is kept exactly once across the page set: the
            # readability default must not silently drop or reselect features.
            self.assertEqual(len(rendered_ids), n_features)
            self.assertEqual(len(set(rendered_ids)), n_features)
            self.assertEqual(set(rendered_ids), set(feature_ids))
            self.assertEqual(set(rendered_ids), set(pagination["global_row_order"]))
            for page in pages:
                self.assertLessEqual(page["n_rows"], page_rows)
                for key in ("png", "svg", "pdf"):
                    self.assertTrue(Path(page["outputs"][key]).is_file(), page["outputs"])
            for key in ("png", "svg", "pdf"):
                self.assertTrue(Path(result["outputs"][key]).is_file())
            self.assertEqual(result["outputs"]["pages"], pages)

    def test_explicit_display_options_still_win(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "data"
            root.mkdir()
            feature_ids = _write_dataset(root, 70)

            result = render_scientific_plot(
                "annotated_heatmap",
                root,
                base / "heatmap.png",
                {"row_label": "feature_id", "display_top_n": 5, "page_size": 25},
            )
            pagination = result["semantic_audit"]["pagination"]

            self.assertFalse(pagination["auto_page_applied"])
            self.assertEqual(pagination["page_size"], 25)
            self.assertEqual(pagination["page_size_source"], "explicit")
            self.assertEqual(pagination["display_top_n"], 5)
            self.assertEqual(pagination["main_page_rows"], 5)
            self.assertEqual(pagination["n_pages"], math.ceil(70 / 25))
            self.assertIn("Top 5 of 70", pagination["main_page_title"])
            rendered_ids = [fid for page in pagination["pages"] for fid in page["feature_ids"]]
            self.assertEqual(set(rendered_ids), set(feature_ids))

    def test_display_top_n_only_keeps_full_selection_downloadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "data"
            root.mkdir()
            feature_ids = _write_dataset(root, 70)

            result = render_scientific_plot(
                "annotated_heatmap",
                root,
                base / "heatmap.png",
                {"row_label": "feature_id", "display_top_n": 5},
            )
            pagination = result["semantic_audit"]["pagination"]

            self.assertEqual(pagination["page_size"], _DEFAULT_HEATMAP_PAGE_ROWS)
            self.assertEqual(pagination["page_size_source"], "auto_default")
            self.assertEqual(pagination["display_top_n"], 5)
            self.assertEqual(pagination["main_page_rows"], 5)
            self.assertIn("Top 5 of 70", pagination["main_page_title"])
            self.assertNotIn("page 1/", pagination["main_page_title"])
            rendered_ids = [fid for page in pagination["pages"] for fid in page["feature_ids"]]
            self.assertEqual(set(rendered_ids), set(feature_ids))

    def test_auto_page_false_keeps_legacy_single_figure(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "data"
            root.mkdir()
            feature_ids = _write_dataset(root, 70)

            result = render_scientific_plot(
                "annotated_heatmap",
                root,
                base / "heatmap.png",
                {"row_label": "feature_id", "auto_page": False},
            )
            pagination = result["semantic_audit"]["pagination"]

            self.assertFalse(pagination["auto_page_applied"])
            self.assertIsNone(pagination["page_size"])
            self.assertEqual(pagination["page_size_source"], "none")
            self.assertEqual(pagination["n_pages"], 0)
            self.assertEqual(pagination["main_page_rows"], 70)
            self.assertEqual(set(result["semantic_audit"]["row_order"]), set(feature_ids))

    def test_legacy_default_labels_preserved_for_small_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "data"
            root.mkdir()
            _write_dataset(root, 6)

            result = render_scientific_plot("annotated_heatmap", root, base / "heatmap.png", {})
            audit = result["semantic_audit"]
            pagination = audit["pagination"]

            self.assertEqual(audit["row_label_mode"], "annotated")
            self.assertFalse(pagination["auto_page_applied"])
            self.assertEqual(pagination["n_pages"], 0)
            self.assertEqual(pagination["main_page_rows"], 6)
            self.assertTrue(all("VIP=" in label for label in audit["row_labels"]))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
