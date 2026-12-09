"""论文 Skill：当前公开配方、匹配及可执行工具契约。"""
from __future__ import annotations

import inspect
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from web_frontend.backend.agent_a.massomics_planner import run_massomics_planning
from web_frontend.backend.agent_a.massomics_tool_map import (
    NonEquivalentToolError,
    _vip_from_text,
    resolve_web_mcp_tool,
    step_to_executable_task,
)
from web_frontend.backend.agent_c.paper_reproduction import load_repro_recipe, recipe_to_canonical_plan
from web_frontend.backend.b_paper_contract import collect_skill_parameters
from web_frontend.backend.skill_match import match_skills

ROOT = Path(__file__).resolve().parents[2]


class DuyunPaperSkillTests(unittest.TestCase):
    def test_external_recipe_loads_and_preserves_figure_sources(self):
        recipe = {
            "recipe_id": "duyun_fixture",
            "paper": {"title": "都匀毛尖 fixture", "doi": "10.1016/j.fochx.2026.103843"},
            "workflow_b": [{"name": "LCMS", "software": ["MZmine"],
                            "parameters": {"vip_threshold": 1.2}}],
            "figures": [{"figure_id": "Fig 5A", "plot_type": "pca",
                         "source_files": ["pca_scores.csv"]}],
            "agent_boundaries": {"wetlab": "用户提供，Agent B 不执行湿法实验"},
        }
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "duyun_fixture.json").write_text(json.dumps(recipe), encoding="utf-8")
            with patch.dict(os.environ, {"MOA_REPRO_RECIPES_DIR": tmp}):
                loaded = load_repro_recipe("duyun_fixture")
        self.assertEqual(loaded, recipe)
        plan = recipe_to_canonical_plan(loaded)
        self.assertEqual(plan["required_visualization"][0]["source_files"], ["pca_scores.csv"])
        self.assertEqual(plan["agent_boundaries"], recipe["agent_boundaries"])
        self.assertIn(recipe["paper"]["doi"], plan["references"])
        self.assertEqual(collect_skill_parameters(recipe=loaded)["vip_threshold"], 1.2)

    def test_match_skills_on_duyun_query(self):
        hit = match_skills("请按都匀毛尖 Food Chemistry X 论文做非靶向分析", project_root=ROOT)
        text = " ".join(hit.get("matched") or []).lower() + (hit.get("text") or "").lower()
        self.assertTrue(any(token in text for token in ("duyun", "maojian", "都匀", "103843")), msg=hit)

    def test_simca_is_not_silently_replaced(self):
        with self.assertRaises(NonEquivalentToolError):
            resolve_web_mcp_tool("SIMCA 14.1", {"statistical_analysis_mixomics"})

    def test_active_tool_maps_without_substitution(self):
        tool = "statistics_supervised_pls_da"
        self.assertEqual(resolve_web_mcp_tool(tool, {tool}), tool)
        task = step_to_executable_task(
            {"tools": [tool], "description": "PLS-DA VIP > 1.2 exclude QC",
             "input_filename": "features", "output_filename": "stats"},
            paths={"upload": "/data", "outputspace": "/out"}, registered={tool},
        )
        self.assertIsNotNone(task)
        self.assertIn(tool, task or "")
        self.assertIn("1.2", task or "")

    def test_vip_parser(self):
        self.assertEqual(_vip_from_text("vip_threshold=1.5"), "1.5")
        self.assertEqual(_vip_from_text("筛选 VIP > 1.2"), "1.2")

    def test_planner_accepts_skill_context(self):
        self.assertIn("skill_context", inspect.signature(run_massomics_planning).parameters)


if __name__ == "__main__":
    unittest.main()
