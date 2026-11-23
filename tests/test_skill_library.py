from pathlib import Path

from plan.knowledge import SkillLibrary


def test_paper_skill_is_discoverable_by_doi_without_matching_unrelated_goal():
    skills_root = Path(__file__).resolve().parents[1] / "skills"
    library = SkillLibrary(str(skills_root))

    hits = library.search("10.1016/j.fochx.2026.103843 LC-MS")

    assert hits[0]["name"] == "duyun-maojian-lcms-fochx-2026"
    assert all(item["name"] != "duyun-maojian-lcms-fochx-2026"
               for item in library.search("human plasma lipidomics Orbitrap"))
