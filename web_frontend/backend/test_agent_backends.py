"""Agent A/B 后端路由、B 计划规范化与定位单测。"""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from web_frontend.backend.abc_contract import CONTRACT_ID, contract_document
from web_frontend.backend.agent_a.massomics_planner import coerce_plan_document
from web_frontend.backend.agent_a.massomics_tool_map import (
    plan_document_to_tasks,
    resolve_web_mcp_tool,
)
from web_frontend.backend.agent_b.plan_locate import find_massomics_plan_json
from web_frontend.backend.agent_b.plan_normalize import (
    normalize_plan_for_b,
    resolve_catalog_entry,
)
from web_frontend.backend.agent_backends import (
    agent_a_backend,
    agent_b_backend,
    backend_status,
    massomics_b_available,
    massomics_b_root,
    massomics_root,
)

MINI_CATALOG = {
    "schema_version": 1,
    "stages": {
        "statistical_analysis": {},
        "feature_detection": {},
        "enrichment_analysis": {},
    },
    "tools": [
        {
            "keyword": "mixOmics",
            "stage": "statistical_analysis",
            "aliases": [],
            "support_status": "supported",
            "mcp_tools": ["statistical_analysis_mixomics"],
        },
        {
            "keyword": "XCMS-Centwave",
            "stage": "feature_detection",
            "aliases": ["XCMS-CentWave"],
            "support_status": "supported",
            "mcp_tools": ["data_preprocessing_xcms"],
        },
        {
            "keyword": "KEGG",
            "stage": "pathway_analysis",
            "aliases": [],
            "support_status": "supported",
            "mcp_tools": ["pathway_analysis_kegg"],
        },
    ],
}


class AgentBackendsTest(unittest.TestCase):
    def test_default_backends(self) -> None:
        for key in ("WEB_AGENT_A_BACKEND", "WEB_AGENT_B_BACKEND"):
            os.environ.pop(key, None)
        self.assertEqual(agent_a_backend(), "massomics")
        self.assertEqual(agent_b_backend(), "massomics")

    def test_massomics_root_exists(self) -> None:
        root = massomics_root()
        self.assertTrue((root / "plan" / "schema.py").is_file())

    def test_massomics_b_worktree(self) -> None:
        root = massomics_b_root()
        self.assertEqual(root, Path(__file__).resolve().parents[2])
        self.assertTrue((root / "src" / "executor.py").is_file())
        self.assertTrue((root / "src" / "mcp_server" / "server.py").is_file())
        if massomics_b_available():
            self.assertTrue((root / "src" / "executor.py").is_file())
            self.assertTrue((root / "src" / "massomics_adapter.py").is_file())

    def test_backend_status_shape(self) -> None:
        st = backend_status()
        self.assertIn("agent_b_backend", st)
        self.assertIn("massomics_root", st)
        self.assertIn("massomics_b_root", st)
        self.assertIn("massomics_b_available", st)
        self.assertTrue(st["massomics_available"] or not st["massomics_available"])

    def test_abc_contract_keeps_three_agents(self) -> None:
        doc = contract_document()
        self.assertEqual(doc["contract_id"], CONTRACT_ID)
        self.assertIn("A", doc["agents"])
        self.assertIn("B", doc["agents"])
        self.assertIn("C", doc["agents"])
        self.assertIn("不把三者合成一个 Agent", doc["principle"])

    def test_resolve_web_mcp_tool(self) -> None:
        registered = {"statistical_analysis_mixomics", "data_preprocessing_xcms"}
        self.assertEqual(
            resolve_web_mcp_tool("mixomics", registered),
            "statistical_analysis_mixomics",
        )
        self.assertEqual(
            resolve_web_mcp_tool("xcms", registered),
            "data_preprocessing_xcms",
        )

    def test_coerce_list_filenames(self) -> None:
        raw = {
            "goal": "g",
            "steps": [
                {
                    "step_number": 1,
                    "description": "x",
                    "input_filename": ["a.raw", "b.raw"],
                    "output_filename": ["out/"],
                    "tools": "xcms",
                }
            ],
        }
        out = coerce_plan_document(raw)
        self.assertEqual(out["steps"][0]["input_filename"], "a.raw, b.raw")
        self.assertEqual(out["steps"][0]["output_filename"], "out/")
        self.assertEqual(out["steps"][0]["tools"], ["xcms"])

    def test_plan_document_to_tasks(self) -> None:
        plan = {
            "goal": "test",
            "steps": [
                {
                    "step_number": 1,
                    "description": "PCA and diff",
                    "input_filename": "feature_table.csv",
                    "output_filename": "statistical_results",
                    "tools": ["mixomics"],
                }
            ],
        }
        paths = {"upload": "/data/in", "outputspace": "/data/out"}
        registered = {"statistical_analysis_mixomics"}
        tasks = plan_document_to_tasks(plan, paths=paths, registered=registered)
        self.assertEqual(len(tasks), 1)
        self.assertIn("statistical_analysis_mixomics", tasks[0])


class AgentBPlanNormalizeTest(unittest.TestCase):
    def test_alias_and_stage_fill(self) -> None:
        plan = {
            "goal": "demo",
            "steps": [
                {
                    "step_number": 1,
                    "description": "peak picking",
                    "tools": ["xcms"],
                    "input_filename": "mzml",
                    "output_filename": "peaks",
                },
                {
                    "step_number": 2,
                    "description": "stats",
                    "tools": ["mixomics"],
                },
            ],
        }
        out, warnings = normalize_plan_for_b(plan, MINI_CATALOG)
        self.assertEqual(out["steps"][0]["tools"], ["XCMS-Centwave"])
        self.assertEqual(out["steps"][0]["stage"], "feature_detection")
        self.assertEqual(out["steps"][1]["tools"], ["mixOmics"])
        self.assertEqual(out["steps"][1]["stage"], "statistical_analysis")
        self.assertEqual(out["steps"][0]["mode"], "sequential")
        self.assertFalse(warnings)

    def test_registered_mcp_without_catalog_stops(self) -> None:
        plan = {
            "goal": "demo",
            "steps": [
                {
                    "step_number": 6,
                    "description": "annotate",
                    "tools": ["missing_catalog_tool"],
                }
            ],
        }
        with self.assertRaises(ValueError) as caught:
            normalize_plan_for_b(plan, MINI_CATALOG, mcp_registry={"missing_catalog_tool"})
        self.assertIn("tool_catalog 没有对应条目", str(caught.exception))

    def test_annotation_tools_resolve_from_catalog(self) -> None:
        from web_frontend.backend.agent_b.plan_normalize import load_tool_catalog
        from pathlib import Path

        catalog = load_tool_catalog(Path(__file__).resolve().parents[2] / "src" / "tool_catalog.json")
        spectral = resolve_catalog_entry("identification_gnps", catalog)
        kegg = resolve_catalog_entry("pathway_enrichment_ora", catalog)
        self.assertIsNotNone(spectral)
        self.assertIsNotNone(kegg)
        assert spectral is not None and kegg is not None
        self.assertEqual(spectral["stage"], "library_matching")
        self.assertEqual(spectral["primary_input"]["artifact_type"], "spectra_directory")
        self.assertEqual(kegg["stage"], "enrichment_analysis")
        self.assertIn("annotation_candidates_dir", kegg["primary_input"]["contract_note"])

    def test_ms2_export_turns_on_for_downstream_annotation(self) -> None:
        catalog = {
            "tools": [
                {
                    "keyword": "XCMS-Centwave",
                    "stage": "feature_detection",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["data_preprocessing_xcms"],
                    "primary_input": {"parameter": "input_dir", "artifact_type": "mzml_directory"},
                },
                {
                    "keyword": "spectral_annotation",
                    "stage": "library_matching",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["spectral_annotation"],
                    "primary_input": {"parameter": "input_dir", "artifact_type": "differential_feature_directory"},
                },
            ]
        }
        plan = {
            "goal": "annotate",
            "steps": [
                {"step_number": 1, "description": "peaks", "tools": ["XCMS-Centwave"], "output_filename": "peaks"},
                {"step_number": 2, "description": "annotate", "tools": ["spectral_annotation"], "output_filename": "ann"},
            ],
        }
        out, warnings = normalize_plan_for_b(plan, catalog, mcp_registry=set())
        params = out["steps"][0]["tool_parameters"]["XCMS-Centwave"]
        self.assertTrue(params["extract_ms2"])
        self.assertTrue(any("extract_ms2" in item for item in warnings))

    def test_msconvert_is_not_rewritten_to_thermo(self) -> None:
        catalog = {
            "tools": [
                {
                    "keyword": "ThermoRawFileParser",
                    "stage": "data_conversion",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["convert_raw_to_mzml_ThermoRawFileParser"],
                },
                {
                    "keyword": "msconvert",
                    "stage": "data_conversion",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["convert_raw_to_mzml_msconvert"],
                },
            ]
        }
        entry = resolve_catalog_entry("convert_raw_to_mzml_msconvert", catalog)
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry["keyword"], "msconvert")

    def test_differential_step_keeps_upstream_mgf(self) -> None:
        catalog = {
            "tools": [
                {
                    "keyword": "XCMS-Centwave",
                    "stage": "feature_detection",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["data_preprocessing_xcms"],
                    "primary_input": {"parameter": "input_dir"},
                },
                {
                    "keyword": "mixOmics",
                    "stage": "statistical_analysis",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["statistical_analysis_mixomics"],
                    "primary_input": {"parameter": "input_dir"},
                },
                {
                    "keyword": "extract_differential_features",
                    "stage": "differential_feature_extraction",
                    "aliases": [],
                    "support_status": "supported",
                    "mcp_tools": ["extract_differential_features"],
                    "primary_input": {"parameter": "differential_csv"},
                    "additional_inputs": [{"parameter": "input_mgf"}],
                },
            ]
        }
        plan = {
            "goal": "demo",
            "steps": [
                {"step_number": 1, "description": "peaks", "tools": ["XCMS-Centwave"], "output_filename": "peaks"},
                {"step_number": 2, "description": "stats", "tools": ["mixOmics"], "output_filename": "stats"},
                {"step_number": 3, "description": "diff", "tools": ["extract_differential_features"], "output_filename": "diff"},
            ],
        }
        out, _warnings = normalize_plan_for_b(plan, catalog)
        self.assertEqual(out["steps"][2]["input_filename"], ["stats", "peaks"])

    def test_mcp_name_reverse_map(self) -> None:
        entry = resolve_catalog_entry("statistical_analysis_mixomics", MINI_CATALOG)
        self.assertIsNotNone(entry)
        assert entry is not None
        self.assertEqual(entry["keyword"], "mixOmics")

    def test_find_latest_plan_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "agent_b_adapted_plan.json").write_text(
                json.dumps({"goal": "no", "steps": []}), encoding="utf-8"
            )
            older = folder / "plan_20260101_000000.json"
            newer = folder / "plan_20260102_000000.json"
            older.write_text(json.dumps({"goal": "a", "steps": [{"step_number": 1}]}), encoding="utf-8")
            newer.write_text(json.dumps({"goal": "b", "steps": [{"step_number": 1}]}), encoding="utf-8")
            found = find_massomics_plan_json(folder)
            self.assertEqual(found, newer)


if __name__ == "__main__":
    unittest.main()
