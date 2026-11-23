"""从 phase2_output/skill_registry.json 匹配场景 Skill，供 Web Agent 规划注入。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from web_frontend.backend.agent_backends import massomics_root


# 场景共识触发词：命中这些不足以压过「点名某篇论文」的 paper_recipe。
_GENERIC_SKILL_TRIGGERS = {
    "统计分析",
    "pca",
    "pls-da",
    "火山图",
    "vip",
    "差异代谢物",
    "mixomics",
    "volcano",
    "分子网络",
    "gnps",
    "fbmn",
    "ms2lda",
    "molecular networking",
    "motif",
    "余弦",
    "通路",
    "kegg",
    "富集",
    "pathway",
    "enrichment",
    "metaboanalyst",
    "峰检测",
    "xcms",
    "预处理",
    "peak picking",
    "alignment",
    "mzml",
    "代谢组",
    "metabolomics",
    "lc-ms",
    "完整流程",
}


def _project_root() -> Path:
    # web_frontend/backend/skill_match.py → repo root
    return Path(__file__).resolve().parents[2]


def _registry_path(project_root: Path | None = None) -> Path:
    from web_frontend.backend.literature_paths import resolve_phase2_registry

    return resolve_phase2_registry(project_root or _project_root())


def _massomics_skills_root(project_root: Path | None = None) -> Path:
    return massomics_root(project_root or _project_root()) / "skills"


def _paper_specific_hits(matched_kw: list[str]) -> bool:
    """中文专名、带空格品种名、DOI 尾号才算点名论文。"""
    for kw in matched_kw:
        t = str(kw).strip()
        tl = t.lower()
        if tl in _GENERIC_SKILL_TRIGGERS:
            continue
        if re.search(r"[\u4e00-\u9fff]", t):
            return True
        if " " in t:
            return True
        if t.isdigit() and len(t) >= 5:
            return True
        if tl in {"fochx", "maojian"}:
            return True
    return False


def _in_goal(token: str, goal_lower: str) -> bool:
    """短英文 id 用词界匹配，避免 kpic 命中 peakpicking、ms 命中 openms。

    中文/含空格 token 用整串包含：``都匀毛尖`` 能命中 ``五个等级都匀毛尖茶``。
    不要把长 token 拆成片段再判定——散文式触发词里往往含 ``LC-MS`` 这类通用片段，
    拆分会让它冒充命中，反而给描述啰嗦的 skill 加分。
    """
    t = (token or "").strip().lower()
    if len(t) < 2:
        return False
    if re.search(r"[\u4e00-\u9fff]", t) or " " in t:
        return t in goal_lower
    return re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", goal_lower) is not None


def _strip_yaml_list_marker(token: str) -> str:
    """去掉 YAML 列表项前缀（``- ``/``* ``/``• ``）与行首缩进。

    触发词常写成 ``keywords:`` 下的 ``    - 都匀毛尖``；不剥离前缀时 token 会
    变成 ``"- 都匀毛尖"``，与任何目标文本都不可能匹配。
    """
    return re.sub(r"^[\s\-*•·]+", "", token or "").strip()


def _trigger_keywords_from_description(desc: str) -> list[str]:
    """YAML description 触发词：整句切片 +「当提到 A、B 时触发」里的短名。

    注意：description 通常是散文，真正的触发词在 frontmatter 的
    ``metadata.keywords`` 列表里，见 :func:`_frontmatter_keyword_list`。
    """
    keywords = [
        cleaned
        for k in re.split(r"[，,。、；;\n]+", desc)
        if len(cleaned := _strip_yaml_list_marker(k)) >= 2
    ]
    m = re.search(r"当提到(.+?)时触发", desc, re.S)
    if m:
        keywords.extend(
            cleaned
            for k in re.split(r"[，,、/]+", m.group(1))
            if len(cleaned := _strip_yaml_list_marker(k)) >= 2
        )
    return list(dict.fromkeys(keywords))


def _frontmatter_keyword_list(content: str) -> list[str]:
    """取 frontmatter 里 ``keywords:`` 的 YAML 列表项作为触发词。

    这是 skill 作者显式声明的触发词表（如 ``- 都匀毛尖``、``- Duyun Maojian``、
    ``- GNPS FBMN``），比 description 里的散文片段可靠得多。此前只切 description，
    列表项又被 ``- `` 前缀污染，等于这份触发词表从未生效。
    """
    frontmatter = re.match(r"^---\s*\n(.*?)\n---", content, re.S)
    if not frontmatter:
        return []
    words: list[str] = []
    collecting = False
    for line in frontmatter.group(1).splitlines():
        stripped = line.strip()
        if re.match(r"^\s*keywords:\s*$", line):
            collecting = True
            continue
        if collecting:
            if not stripped:
                continue
            if not stripped.startswith("-"):
                collecting = False
                continue
            cleaned = _strip_yaml_list_marker(stripped)
            if len(cleaned) >= 2:
                words.append(cleaned)
    return list(dict.fromkeys(words))


# 同一 software-id 多篇时，按 MCP/模块名把分数加到对应 paper-slug
_SLUG_GOAL_HINTS: dict[str, tuple[str, ...]] = {
    "tautenhahn-2008-centwave": (
        "centwave",
        "xcms-centwave",
        "snthresh",
        "peakwidth",
        "prefilter",
    ),
    "mclean-2020-autotuner": ("autotuner",),
    "naser-2019-credentialing": (
        "credential",
        "credentialing",
        "obiwarp",
        "loess",
        "xcms-obiwarp",
        "xcms-loess",
    ),
    "pluskal-2010-mzmine2": (
        "gridmass",
        "girdmass",
        "mzmine-girdmass",
        "mzmine-gridmass",
    ),
    "heuckeroth-2024-reproducible-processing": (
        "adap",
        "mzmine-adap",
        "jointaligner",
        "joint aligner",
        "mzmine-jointaligner",
    ),
    "schmid-2023-mzmine3": ("mzmine 3", "mzmine3"),
    "kenar-2014-featurefindermetabo": (
        "featurefinder",
        "featurefindermetabo",
        "openms-featurefindermetabo",
    ),
    "sturm-2008-openms": (
        "fileconverter",
        "peakpicking",
        "peak picking",
        "openms-peakpicking",
        "openms fileconverter",
    ),
    "rost-2016-openms2": (
        "isotopetools",
        "peakgroup",
        "openms-isotopetools",
        "openms-peakgroup",
        "mapaligner",
    ),
}


def _software_param_needles(software_id: str) -> tuple[str, ...]:
    """software-id 与 catalog keyword 的小写别名（goal 用词界匹配）。"""
    extra = {
        "msbert": ("ms-bert", "ms_bert"),
        "csu-ms2": ("csums2", "csu_ms2"),
        "e-sgmn": ("esgmn", "e_sgmn"),
        "ms-dial": ("msdial", "ms_dial"),
        "kpic": ("kpic2",),
        "fft": ("fft-based",),
        "dtw": ("dtw-based",),
        "bpca": ("bayesian pca", "bayesian-pca"),
        "deeplearning": ("deeplearning-based", "deep learning", "deep learning-based"),
        "spectral-entropy": ("spectral entropy", "谱熵"),
        "missforest": ("miss-forest",),
        "knn": ("k-nn",),
        "cfm-id": ("cfmid", "cfm_id"),
        "ramclust": ("ramclustr",),
        "scikit-learn": ("sklearn",),
        "cosine": ("modified cosine",),
        "mzannotation": ("xmsannotator",),
        "peakonly": ("neatms",),
        "deepmass": ("deepmass2",),
        "mixomics": ("mixomics",),
        "metax": ("metax",),
    }
    compact = software_id.replace("-", "").replace("_", "")
    needles = [software_id, compact, software_id.replace("-", " ")]
    needles.extend(extra.get(software_id, ()))
    return tuple(dict.fromkeys(n.lower() for n in needles if n))


def _load_massomics_skill_hits(goal_lower: str, project_root: Path | None = None) -> list[tuple[dict, str, list[str], int]]:
    """从 MassOmics-Agent/skills 目录关键词匹配文献流程 Skill。"""
    skills_root = _massomics_skills_root(project_root)
    if not skills_root.is_dir():
        return []
    hits: list[tuple[dict, str, list[str], int]] = []
    for skill_md in sorted(skills_root.rglob("SKILL.md")):
        try:
            content = skill_md.read_text(encoding="utf-8")
        except Exception:
            continue
        if not content.strip():
            continue
        # 从 YAML description 提取触发词。
        # 折叠标量 `description: >` 只包含其后的缩进行；终止条件是"回到顶层键"
        # （如 `metadata:`）或 frontmatter 结束，不能用 `\n---`——那会把后面
        # 整个 metadata 块（doi/keywords/sample_types…）一并吞进来当触发词。
        desc = ""
        m = re.search(r"description:\s*>\s*\n((?:[ \t]+.*(?:\n|$))*)", content)
        if m:
            desc = m.group(1)
        else:
            m2 = re.search(r"description:\s*(?!>)(.+)$", content, re.M)
            if m2:
                desc = m2.group(1)
        # 触发词分两类来源，证据力不同：
        #   declared = frontmatter `metadata.keywords` —— 作者为"触发"而显式声明的词
        #   prose    = 从 description 散文里按标点切出的片段 —— 切分算法的副产物
        # 二者都参与命中，但排序时 declared 权重更高：散文片段（"关联"、"氨基酸"、
        # "等级判别"）几乎任何同类目标都会命中，无法区分"这篇就是本次任务"。
        declared_kw = [kw for kw in _frontmatter_keyword_list(content) if _in_goal(str(kw), goal_lower)]
        prose_kw = [
            kw for kw in _trigger_keywords_from_description(desc) if _in_goal(str(kw), goal_lower)
        ]
        matched_kw = list(dict.fromkeys([*declared_kw, *prose_kw]))
        name = skill_md.parent.name
        # blob 用于确认"该 skill 确实提到这个软件"，需要覆盖正文的工具链段落，
        # 只取前 400 字符会让正文中后段出现的软件名判不出来。上限 20k 控制开销。
        blob = f"{name} {desc} {content[:20000]}".lower()
        extra = [
            kw
            for kw in (
                "xcms",
                "gnps",
                "fbmn",
                "mzmine",
                "ms-dial",
                "msdial",
                "openms",
                "metaboanalyst",
                "pca",
                "volcano",
            )
            if _in_goal(kw, goal_lower) and _in_goal(kw, blob)
        ]
        try:
            rel_parts = skill_md.relative_to(skills_root).parts
        except ValueError:
            rel_parts = skill_md.parts
        # software-params/<software-id>/<paper-slug>/SKILL.md
        is_software_params = len(rel_parts) >= 4 and rel_parts[0] == "software-params"
        software_id = rel_parts[1] if is_software_params else ""
        parent_kind = rel_parts[0] if len(rel_parts) >= 2 else skill_md.parent.parent.name
        slug_boost = 0
        if is_software_params:
            needles = _software_param_needles(software_id)
            if not any(_in_goal(n, goal_lower) for n in needles):
                continue
            extra.extend(n for n in needles if _in_goal(n, goal_lower))
            if any(_in_goal(hint, goal_lower) for hint in _SLUG_GOAL_HINTS.get(name, ())):
                slug_boost = 25
        matched_kw = list(dict.fromkeys(matched_kw + extra))
        if not matched_kw:
            continue
        skill = {
            "skill_name": name,
            "functional_domain": software_id if is_software_params else parent_kind,
            "file": str(skill_md),
            "skill_type": "software_params" if is_software_params else "massomics_literature",
        }
        priority = min(len(matched_kw), 8) + 5  # 手工卡略加权
        if declared_kw:
            # 作者声明的触发词命中，是本 skill 与本次任务相关的强证据
            priority += 25 + 3 * min(len(declared_kw), 4)
        # 命中词的"具体程度"要参与排序：短通用词（MS / LC-MS / PCA）命中几乎任何
        # 脂质组学目标，不能与专名（都匀毛尖 / Duyun Maojian）同等权重。
        if _paper_specific_hits(matched_kw):
            priority += 10
        priority += min(max(len(str(kw)) for kw in matched_kw), 12)
        if is_software_params:
            # 点名软件时优先注入参数卡，避免被冗长共识挤出 3 卡名额
            priority += 110 + slug_boost
        hits.append((skill, content, matched_kw, priority))
    return hits


def match_skills(
    goal_text: str,
    *,
    project_root: Path | None = None,
    max_skills: int = 3,
    max_chars: int = 12000,
    max_chars_per_skill: int = 4000,
    prefer_consensus: bool = True,
) -> dict[str, Any]:
    """关键词触发匹配 Skill。

    Returns:
        {
          "text": str,           # 可注入 prompt 的 Markdown
          "matched": list[str],  # skill_name 列表
          "error": str | None,
        }
    """
    path = _registry_path(project_root)
    goal_lower = (goal_text or "").strip().lower()
    if not goal_lower.strip():
        return {"text": "", "matched": [], "error": None}

    hits: list[tuple[dict, str, list[str], int]] = []
    registry_error = None
    if path.is_file():
        try:
            registry = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            registry = {"skills": []}
            registry_error = str(exc)
        for skill in registry.get("skills", []) or []:
            keywords = skill.get("trigger_keywords") or []
            matched_kw = [kw for kw in keywords if _in_goal(str(kw), goal_lower)]
            if not matched_kw:
                continue
            rel = skill.get("file") or ""
            skill_file = path.parent / rel
            if not skill_file.is_file():
                continue
            try:
                content = skill_file.read_text(encoding="utf-8")
            except Exception:
                continue
            stype = skill.get("skill_type") or ""
            priority = 0
            if prefer_consensus and stype == "multi_paper_consensus":
                priority += 100
            if stype == "paper_recipe" and _paper_specific_hits(matched_kw):
                # 点名论文/品种时压过场景共识；MSConvert 等通用工具名不加分
                priority += 200
            priority += min(len(matched_kw), 8)
            priority += int(skill.get("reproducibility_score") or 0) // 20
            priority += min(int(skill.get("n_param_steps") or 0), 10)
            hits.append((skill, content, matched_kw, priority))
    else:
        registry_error = f"missing:{path}"

    hits.extend(_load_massomics_skill_hits(goal_lower, project_root))

    if not hits:
        return {"text": "", "matched": [], "error": registry_error}

    hits.sort(key=lambda x: x[3], reverse=True)
    # 去重键：软件参数卡/共识配方按 functional_domain（同一软件只留一张卡，保证
    # 预处理+统计的组合）；文献流程 Skill 按 Skill 名——它们的 functional_domain
    # 就是平台目录（如 lcms-untargeted），按 domain 去重会把整个平台压成 1 个名额，
    # 导致同平台的不同论文互相挤掉（都匀毛尖 vs 祁门红茶）。
    selected: list[tuple[dict, str, list[str], int]] = []
    seen_domains: set[str] = set()
    for item in hits:
        skill = item[0]
        kind = str(skill.get("skill_type") or "")
        domain = str(skill.get("functional_domain") or skill.get("skill_name") or "")
        key = f"{domain}/{skill.get('skill_name')}" if kind == "massomics_literature" else domain
        if key in seen_domains:
            continue
        seen_domains.add(key)
        selected.append(item)
        if len(selected) >= max(1, max_skills):
            break

    parts = [
        "## Scenario Skills (literature-parameter evidence)",
        "The following curated skills were matched by research-scenario keywords. "
        "Prefer their tool order and explicit software parameters when mapping onto available_tools. "
        "USER instruction still wins; do not invent unregistered tools.",
        "",
    ]
    names: list[str] = []
    budget = max_chars
    for skill, content, matched_kw, _ in selected:
        name = skill.get("skill_name") or skill.get("file") or "unknown"
        domain = skill.get("functional_domain") or ""
        header = (
            f"### Skill: {domain} (`{name}`)\n"
            f"*Triggered by: {', '.join(matched_kw[:6])}*\n\n"
        )
        body = content.strip()
        if len(body) > max_chars_per_skill:
            body = body[: max_chars_per_skill - 40] + "\n...(truncated)"
        chunk = header + body + "\n\n---\n"
        if len(chunk) > budget and names:
            break
        if len(chunk) > budget:
            chunk = chunk[: max(0, budget - 40)] + "\n...(truncated)\n---\n"
        parts.append(chunk)
        names.append(name)
        budget -= len(chunk)
        if budget <= 0:
            break

    return {"text": "\n".join(parts).strip(), "matched": names, "error": registry_error if not names else None}


def env_enabled() -> bool:
    """WEB_SKILL_MATCH=0/false/off 可关闭。"""
    v = (os.environ.get("WEB_SKILL_MATCH") or "1").strip().lower()
    return v not in {"0", "false", "off", "no"}
