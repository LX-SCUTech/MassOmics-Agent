"""按 skill 名载入 SKILL.md 与其声明的 MCP 工具/参数。

本模块不含任何具体论文或品种知识：给定 skill 名，找到对应的 ``SKILL.md``，
解析出它声明的「MCP 工具名 -> 参数」表，并回答"这个工具属于哪个 stage"。

用途：规划后处理需要知道"本次选中的方法 Skill 要求用哪些工具、参数是什么"，
据此做类型图校验过的确定性修正。此前这一步靠硬编码的 skill id 白名单实现，
只能对一个 skill 生效。
"""

from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path

import config as cfg


def _skills_root() -> Path:
    """技能库根目录；可用 ``MOA_SKILLS_DIR`` 覆盖，缺省为项目内 ``skills/``。"""
    override = os.environ.get("MOA_SKILLS_DIR", "").strip()
    if override:
        return Path(override).expanduser().resolve()
    return Path(__file__).resolve().parents[1] / "skills"


def _skill_provenance(text: str, path: Path, skill_name: str) -> dict:
    """Read only provenance declarations needed by the generic-only gate."""
    metadata: dict[str, str] = {
        "source_path": str(path),
        "name": skill_name,
    }
    frontmatter = re.match(r"^\ufeff?---\s*\n(.*?)\n---", text, re.S)
    if frontmatter:
        in_metadata = False
        for line in frontmatter.group(1).splitlines():
            if re.match(r"^metadata:\s*$", line):
                in_metadata = True
                continue
            if in_metadata:
                nested = re.match(r"^\s{2,}([A-Za-z_][A-Za-z0-9_-]*):\s*(.+?)\s*$", line)
                if nested:
                    metadata[nested.group(1).casefold()] = nested.group(2).strip().strip("'\"")
                    continue
                if line.strip() and not line.startswith((" ", "\t")):
                    in_metadata = False
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.+?)\s*$", line)
            if match and not in_metadata:
                metadata[match.group(1).casefold()] = match.group(2).strip().strip("'\"")
    # The matched file is the actual source; its own frontmatter cannot claim
    # another already-reviewed path.
    metadata["source_path"] = str(path)
    return metadata


def load_skill_text(skill_name: str, *, knowledge_policy: str = "legacy",
                    source_review_manifest: str | Path | None = None) -> str:
    """按目录名（= skill 名）找 ``SKILL.md`` 并返回正文；找不到返回空串。"""
    name = (skill_name or "").strip()
    if not name or name in {".", ".."} or any(ch in name for ch in ("/", "\\", "\x00")):
        return ""
    root = _skills_root()
    if not root.is_dir():
        return ""
    for path in sorted(root.rglob("SKILL.md")):
        if path.parent.name == name:
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                return ""
            if str(knowledge_policy).strip().casefold() == "generic_only":
                from .source_review import is_reviewed_generic_source
                metadata = _skill_provenance(text, path, name)
                if not is_reviewed_generic_source(metadata, text, manifest_path=source_review_manifest):
                    return ""
            return text
    return ""


def skill_kind(skill_name: str) -> str:
    """Return the explicit Skill kind; legacy unclassified entries are workflow references."""
    from plan.knowledge_service import _skill_metadata

    name = (skill_name or '').strip()
    root = _skills_root()
    if not name or not root.is_dir():
        return ''
    for path in sorted(root.rglob('SKILL.md')):
        if path.parent.name == name:
            try:
                metadata = _skill_metadata(path.read_text(encoding='utf-8'))
            except (OSError, UnicodeError):
                return ''
            value = str(metadata.get('kind') or metadata.get('category') or '').strip().lower()
            return value if value in {'workflow_reference', 'tool_documentation'} else 'workflow_reference'
    return ''


def workflow_reference_skills(skills_dir: str | Path | None = None, *, knowledge_policy='legacy',
                              source_review_manifest=None) -> list[str]:
    """List admitted process-reference Skills, excluding explicit tool manuals."""
    root = Path(skills_dir) if skills_dir else _skills_root()
    if not root.is_dir():
        return []
    from plan.knowledge_service import _skill_metadata
    names = []
    for path in sorted(root.rglob('SKILL.md')):
        try:
            metadata = _skill_metadata(path.read_text(encoding='utf-8'))
        except (OSError, UnicodeError):
            continue
        kind = str(metadata.get('kind') or metadata.get('category') or '').strip().lower()
        if kind != 'tool_documentation':
            names.append(path.parent.name)
    names = list(dict.fromkeys(names))
    if str(knowledge_policy).strip().casefold() == 'generic_only':
        admitted = []
        for name in names:
            if load_skill_text(name, knowledge_policy=knowledge_policy,
                               source_review_manifest=source_review_manifest):
                admitted.append(name)
        return admitted
    return names


@lru_cache(maxsize=1)
def _tool_stage_index() -> dict[str, str]:
    """MCP 工具名 -> catalog stage。"""
    import json

    try:
        with open(cfg.MOA_TOOL_CATALOG_PATH, encoding="utf-8") as handle:
            catalog = json.load(handle)
    except (OSError, json.JSONDecodeError):
        return {}
    index: dict[str, str] = {}
    for entry in catalog.get("tools") or []:
        if not isinstance(entry, dict):
            continue
        stage = str(entry.get("stage") or "")
        for mcp_name in entry.get("mcp_tools") or []:
            if stage and mcp_name:
                index[str(mcp_name)] = stage
    return index


def tool_stage(tool: str) -> str:
    """该 MCP 工具所属的 catalog stage；未知返回空串。"""
    return _tool_stage_index().get(str(tool or ""), "")


def declared_tools(skill_name: str, *, knowledge_policy: str = "legacy",
                   source_review_manifest: str | Path | None = None) -> dict[str, dict]:
    """该 skill 在 SKILL.md 里声明的 ``{MCP 工具名: {参数: 值}}``（保持文件顺序）。

    只包含注册表里真实存在的工具与参数名；没有声明任何参数的 skill 返回 ``{}``，
    调用方应据此把它当作"仅提供方法理由"的顾问型 skill，而不是强行套用参数。
    """
    from .planner_extension import extract_skill_parameters

    text = load_skill_text(skill_name, knowledge_policy=knowledge_policy,
                           source_review_manifest=source_review_manifest)
    if not text:
        return {}
    try:
        return extract_skill_parameters(text, skill_name) or {}
    except Exception:  # noqa: BLE001 - skill 解析失败不应阻断规划
        return {}
