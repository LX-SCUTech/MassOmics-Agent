"""Planning prompt advertises the real mixOmics/mummichog output names and roles (AC04).

The prompt snapshot asserts only the necessary facts: the two production tools and
their real result filenames/roles. It must not require exact wording.
"""
from plan.planner import Planner
from src.result_tables import (
    MIXOMICS_BINARY_SUBSET_NAME,
    MIXOMICS_FULL_STATISTICS_NAME,
    MIXOMICS_MULTI_SUBSET_NAME,
    MUMMICHOG_RESULT_NAME,
    STATISTICAL_OUTPUT_ROLES_PROMPT,
)

SYSTEM_PROMPT = Planner.SYSTEM_PROMPT


def test_prompt_names_real_statistical_outputs():
    for name in (
        MIXOMICS_FULL_STATISTICS_NAME,
        MIXOMICS_BINARY_SUBSET_NAME,
        MIXOMICS_MULTI_SUBSET_NAME,
        MUMMICHOG_RESULT_NAME,
    ):
        assert name in SYSTEM_PROMPT, name


def test_prompt_names_both_production_tools_and_roles():
    for token in ("statistical_analysis_mixomics", "enrichment_analysis_mummichog"):
        assert token in SYSTEM_PROMPT, token
    for role in ("全量统计表", "筛选子集", "通路富集结果"):
        assert role in SYSTEM_PROMPT, role


def test_shared_roles_fragment_is_in_the_planner_prompt():
    # The same fragment is reused by the QC engine's role definitions.
    assert STATISTICAL_OUTPUT_ROLES_PROMPT.strip() in SYSTEM_PROMPT
