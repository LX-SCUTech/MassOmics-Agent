"""任务 B：skill ↔ 工具真相源一致性（P0）。

真相源有两处且必须互相闭合：
- MCP 注册表：``src/mcp_server/server.py`` 的 ``@mcp.tool(name=...)``，经
  ``src.tool_registry.get_tool_registry()`` 读取（运行时唯一权威）；
- 工具目录：``src/tool_catalog.json``（keyword / aliases / mcp_tools）。

本文件守住三条边界：
1. ``skills/**/SKILL.md`` 里被当作工具名使用的反引号标识符必须真实存在
   （修掉 ``mzmine_complete_workflow`` 这类死工具名）；
2. catalog 中 ``support_status == "supported"`` 的 ``mcp_tools`` 必须已注册；
3. 反向漂移（已注册但未进 catalog）必须显式登记在白名单里，任何**新增**漂移
   都会让测试失败。

白名单是“欠债清单”而不是免死金牌：新增条目必须同时写清原因/后续计划。
"""

import json
import re
from pathlib import Path

import pytest

from plan.validate_tools import validate_catalog_runtime
from src.tool_registry import get_tool_registry

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "src" / "tool_catalog.json"
SKILLS_DIR = ROOT / "skills"

# 反引号包裹的 snake_case 标识符（工具名/参数名/文件名都可能命中，后面再收紧）
_BACKTICKED_SNAKE_CASE = re.compile(r"`([a-z][a-z0-9]*(?:_[a-z0-9]+)*)`")

# ---------------------------------------------------------------------------
# 白名单 1：skill 里“形如工具名但不解析到任何真实工具”的标识符。
#
# 全部是**故意保留**的非工具标识符：``*_impl`` 是仓库里的实现函数名
# （如 src/tools/step12_molecular_networking.py 的 molecular_networking_fbmn_impl），
# ``molecular_networking`` 是主题词。它们不是 MCP 工具名，不该被改写。
# 若将来 skills 里出现新的此类名字，请先确认它真的不是工具名，再补进这里。
# ---------------------------------------------------------------------------
KNOWN_UNRESOLVED: dict[str, str] = {
    "enrichment_analysis_metaboanalyst_impl":
        "仓库实现函数名（src/tools/step13_enrichment_analysis.py），非 MCP 工具名",
    "library_match_msbert_impl":
        "仓库实现函数名（库匹配 MSBERT 实现），非 MCP 工具名",
    "metdna_annotation_impl":
        "仓库实现函数名（src/tools，MetDNA 注释实现），非 MCP 工具名",
    "molecular_networking":
        "主题词（“下游 molecular_networking / GNPS FBMN”），非工具名；真实工具是 molecular_networking_fbmn",
    "molecular_networking_fbmn_impl":
        "仓库实现函数名（src/tools/step12_molecular_networking.py），非 MCP 工具名",
    "molecular_networking_gnps_impl":
        "仓库实现函数名（GNPS 网络实现），非 MCP 工具名",
    "neims_annotation_impl":
        "仓库实现函数名（NEIMS 注释实现），非 MCP 工具名",
    "pathway_analysis_hmdb_impl":
        "仓库实现函数名（src/tools/step14_pathway_analysis.py），非 MCP 工具名",
    "redundant_feature_filtering_camera_impl":
        "仓库实现函数名（CAMERA 冗余过滤实现），非 MCP 工具名",
    "statistical_analysis_metax_impl":
        "仓库实现函数名（MetaboAnalystR/Metax 统计实现），非 MCP 工具名",
    "statistical_analysis_mixomics_impl":
        "仓库实现函数名（mixOmics 统计实现），非 MCP 工具名",
}

# ---------------------------------------------------------------------------
# 白名单 2：已注册但未出现在 tool_catalog.json 的工具。
#
# 这是**已知反向漂移**：注册表比 catalog 宽。任何新增漂移（新注册工具忘记登记
# catalog）都会让 test_registry_drift_is_registered_in_whitelist 失败——这是刻意
# 的：要么补 catalog，要么在此写清原因与后续计划。
#
# 计数变更记录：任务下达时为 11 个；2026-09-15 09:34 并行的 catalog 修复把
# ``data_preprocessing_mzmine`` 补进了 ``src/tool_catalog.json``，该条目已从本
# 白名单删除（属于“债务已还”方向，测试允许）。
# ---------------------------------------------------------------------------
REGISTERED_NOT_CATALOGUED: dict[str, str] = {
    "data_preprocessing_openms":
        "OpenMS 完整预处理流程；catalog 目前只有 FileConverter/FeatureFinderMetabo 子步骤",
    "data_transformation_proteowizard_batch":
        "ProteoWizard 批量转换变体；catalog 只收录单次转换 data_transformation_proteowizard",
    "e_sgmn_annotation":
        "注释类工具（e-SGMN）；待确认稳定后补 catalog 条目",
    "kegg_compound_enrichment":
        "KEGG 化合物富集；catalog 的 enrichment_analysis 目前只挂了 mummichog",
    "metdna_annotation":
        "MetDNA 注释；待确认稳定后补 catalog 条目",
    "neims_annotation":
        "NEIMS 注释；待确认稳定后补 catalog 条目",
    "peak_alignment_xcms_loess_peakgroups":
        "XCMS peakGroups 对齐变体；catalog 只收录 peak_alignment_xcms_loess",
    "redundant_feature_filtering_pipeline":
        "冗余过滤组合流程；catalog 只收录 CAMERA 实现",
    "spectral_annotation":
        "谱库注释入口；与 library_matching 阶段关系待梳理",
    "statistical_analysis_metaboanalyst":
        "MetaboAnalyst 统计入口；catalog 目前只收录 metax/mixomics/sklearn/dl/simca",
}


# ------------------------------------------------------------------ 真相源读取


def _catalog() -> dict:
    with open(CATALOG_PATH, encoding="utf-8") as handle:
        return json.load(handle)


def _catalogued_tool_names(catalog: dict | None = None) -> set[str]:
    catalog = catalog or _catalog()
    names: set[str] = set()
    for entry in catalog.get("tools", []):
        names.update(entry.get("mcp_tools") or [])
    return names


def _known_tool_names() -> set[str]:
    """registry ∪ catalog（mcp_tools + keyword + aliases）。"""
    catalog = _catalog()
    names = set(get_tool_registry()) | _catalogued_tool_names(catalog)
    for entry in catalog.get("tools", []):
        names.add(entry["keyword"])
        names.update(entry.get("aliases") or [])
    return names


def _registered_param_names() -> set[str]:
    params: set[str] = set()
    for info in get_tool_registry().values():
        params.update(info.get("params") or {})
    return params


def _tool_name_prefixes() -> set[str]:
    """工具名/软件名的首 token 集合，用来判断“形如 MCP 工具名”。"""
    catalog = _catalog()
    prefixes = {name.split("_")[0] for name in _catalogued_tool_names(catalog)}
    prefixes |= {name.split("_")[0] for name in get_tool_registry()}
    for entry in catalog.get("tools", []):
        for label in [entry["keyword"], *(entry.get("aliases") or [])]:
            prefixes.update(tok for tok in re.split(r"[^a-z0-9]+", label.lower()) if tok)
    return prefixes


def _skill_tool_name_tokens() -> dict[str, set[str]]:
    """扫描 ``skills/**/SKILL.md`` 中“形如 MCP 工具名”的反引号标识符。

    过滤规则（宁窄勿宽，避免把参数名/文件名误判成工具名）：
    - 必须被反引号包裹且含下划线；
    - 不能是任何已注册工具的参数名（如 ``input_dir`` / ``min_intensity``）；
    - 首 token 必须与真实工具名或 catalog keyword/alias 的首 token 相同
      （如 ``data_`` / ``peak_`` / ``mzmine_`` / ``statistical_`` / ``molecular_``）。

    返回 ``{token: {相对路径, ...}}``；token 既含已解析的也含未解析的，
    由调用方自行判定。
    """
    prefixes = _tool_name_prefixes()
    params = _registered_param_names()
    found: dict[str, set[str]] = {}
    for path in sorted(SKILLS_DIR.rglob("SKILL.md")):
        text = path.read_text(encoding="utf-8")
        for token in set(_BACKTICKED_SNAKE_CASE.findall(text)):
            if "_" not in token or token in params:
                continue
            if token.split("_")[0] not in prefixes:
                continue
            found.setdefault(token, set()).add(path.relative_to(ROOT).as_posix())
    return found


# ------------------------------------------------- (a) skill 工具名闭合


def test_skill_scanner_is_not_vacuous():
    """扫描器本身要能看到真实工具名，否则下面的闭合断言会空转。"""
    tokens = _skill_tool_name_tokens()

    for name in ("data_preprocessing_mzmine", "molecular_networking_fbmn"):
        assert name in tokens, f"扫描器漏掉了 skill 中真实使用的工具名 {name}"


def test_skill_tool_names_resolve_to_registry_or_catalog():
    """skill 里形如工具名的标识符必须存在于 registry ∪ catalog。"""
    known = _known_tool_names()
    tokens = _skill_tool_name_tokens()
    unresolved = {name: paths for name, paths in tokens.items() if name not in known}

    unknown = {name: sorted(paths) for name, paths in unresolved.items()
               if name not in KNOWN_UNRESOLVED}
    assert not unknown, f"skill 中出现未注册的工具名: {unknown}"

    stale = sorted(set(KNOWN_UNRESOLVED) - set(unresolved))
    assert not stale, f"KNOWN_UNRESOLVED 中这些名字已不再出现，应从白名单删除: {stale}"

    assert all(reason.strip() for reason in KNOWN_UNRESOLVED.values()), "白名单必须写清原因"


def test_duyun_skill_no_longer_references_dead_mzmine_tool():
    """回归：都匀毛尖 skill 曾把不存在的 mzmine_complete_workflow 当首选工具。"""
    skill = SKILLS_DIR / "lcms-untargeted" / "duyun-maojian-lcms-fochx-2026" / "SKILL.md"
    text = skill.read_text(encoding="utf-8")

    assert "mzmine_complete_workflow" not in text
    assert "`data_preprocessing_mzmine`" in text
    assert "data_preprocessing_mzmine" in get_tool_registry()
    # Validate the executable method contract, not a global tool-priority slogan.
    from plan.planner_extension import parse_skill_requirements
    requirements = parse_skill_requirements(text)
    assert any(r["tool"] == "data_preprocessing_mzmine" and r["parameter"] == "workflow"
               and r["requested_value"] == "official" for r in requirements)


# ------------------------------------------------- (b) catalog → registry


def test_catalog_supported_tools_exist_in_registry():
    """supported 条目的 mcp_tools 必须已注册（直接复用运行时校验，避免重复实现）。"""
    registry = validate_catalog_runtime()  # 不一致时抛 CatalogRuntimeError
    supported = [
        entry for entry in _catalog().get("tools", [])
        if entry.get("support_status") == "supported"
    ]

    assert supported, "catalog 里没有 supported 条目，测试会空转"
    missing = [
        f"{entry['stage']}/{entry['keyword']} -> {tool}"
        for entry in supported
        for tool in (entry.get("mcp_tools") or [])
        if tool not in registry
    ]
    assert not missing, f"catalog 指向了未注册的 MCP 工具: {missing}"


# ------------------------------------------------- (c) registry → catalog


def test_registry_drift_is_registered_in_whitelist():
    """已注册但未进 catalog 的工具必须与显式白名单一致。

    任何**新增**漂移（新注册工具没同步 catalog）都会让本用例失败：要么补 catalog，
    要么在 REGISTERED_NOT_CATALOGUED 里写清原因与后续计划。

    反向（白名单条目消失）只允许“债务已还”——该名字确实已被补进 catalog。
    这样并行的 catalog 补录不会把本用例变成假失败，而白名单条目凭空消失
    （既不在漂移集、又不在 catalog）仍会失败。
    """
    registered = set(get_tool_registry())
    catalogued = _catalogued_tool_names()
    drift = registered - catalogued

    undocumented = sorted(drift - set(REGISTERED_NOT_CATALOGUED))
    assert not undocumented, (
        "registry 里出现未登记的反向漂移，请补 catalog 或写进 REGISTERED_NOT_CATALOGUED: "
        f"{undocumented}"
    )

    resolved = sorted(set(REGISTERED_NOT_CATALOGUED) - drift)
    vanished = sorted(set(resolved) - catalogued)
    assert not vanished, (
        "REGISTERED_NOT_CATALOGUED 中这些名字既未漂移也未被 catalog 收录，"
        f"白名单已过期: {vanished}"
    )

    assert all(reason.strip() for reason in REGISTERED_NOT_CATALOGUED.values())


# ------------------------------------------------- (d) 记录性差异（不改代码）


def _template_mandatory_by_catalog_stage() -> dict[str, bool]:
    from src.pipeline_template import PIPELINE_TEMPLATE

    catalog = _catalog()
    category_to_stage = {
        spec["mcp_category"]: name for name, spec in catalog["stages"].items()
    }
    out: dict[str, bool] = {}
    for stage in PIPELINE_TEMPLATE["stages"]:
        key = category_to_stage.get(stage.get("output_category"))
        if key is not None:
            out.setdefault(key, bool(stage.get("mandatory")))
    return out


@pytest.mark.xfail(
    strict=False,
    reason=(
        "src/pipeline_template.py（12 步模板）全部 mandatory=True，而 "
        "src/tool_catalog.json 只把 data_conversion/feature_detection/peak_alignment/"
        "statistical_analysis 标为 mandatory=true。该文件不在本次修复的改动白名单内，"
        "故用记录性 xfail 固化差异，不在这条 PR 里强改。"
    ),
)
def test_pipeline_template_mandatory_matches_catalog():
    """记录性用例：模板 mandatory 与 catalog mandatory 目前**不一致**。

    差异明细（template 依据 ``output_category`` 映射到 catalog stage）：
    - catalog ``mandatory=true``：data_conversion、feature_detection、peak_alignment、
      statistical_analysis（4 个）；
    - template 中 mandatory=True 而 catalog 为 false 的 stage：redundant_filtering、
      missing_value_imputation、differential_feature_extraction、library_matching、
      network_analysis、enrichment_analysis、pathway_analysis（7 个）；
    - template 没有对应 stage 的 catalog 阶段：batch_correction、isotope_analysis、
      unknown_identification，以及 peak_alignment（template 第 2 步把
      peak_detection 与 peak_alignment 合并成一步）。

    结论：``PIPELINE_TEMPLATE`` 的 mandatory 是“默认全跑”的模板语义，catalog 的
    mandatory 是“流程必需”的语义，两者没有对齐。本用例不修代码，只做记录。
    """
    template_mandatory = _template_mandatory_by_catalog_stage()
    catalog_mandatory = {
        name: bool(spec.get("mandatory"))
        for name, spec in _catalog()["stages"].items()
    }

    mismatched = {
        stage: {"template": template_mandatory[stage], "catalog": catalog_mandatory[stage]}
        for stage in sorted(set(template_mandatory) & set(catalog_mandatory))
        if template_mandatory[stage] != catalog_mandatory[stage]
    }

    assert not mismatched, f"pipeline_template 与 catalog 的 mandatory 不一致: {mismatched}"
