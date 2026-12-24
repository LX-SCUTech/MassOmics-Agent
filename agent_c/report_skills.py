"""Load the small, curated skill set used only by Agent C."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path

_PURPOSE_SKILLS = {
    "figure_planning": ("figure-planning",),
    "manuscript_writing": ("manuscript-writing",),
}


def load_report_skills(
    purpose: str,
    *,
    project_root: str | Path | None = None,
    warnings: list[str] | None = None,
) -> list[dict[str, str]]:
    """Return fixed-purpose skill text plus stable source digests."""
    names = _PURPOSE_SKILLS.get(str(purpose))
    if names is None:
        raise ValueError(f"Unsupported Agent C skill purpose: {purpose}")
    root = Path(project_root).resolve() if project_root else Path(__file__).resolve().parent
    skills_root = root / "agent_c" / "skills" if (root / "agent_c").is_dir() else root / "skills"
    loaded: list[dict[str, str]] = []
    for name in names:
        path = skills_root / name / "SKILL.md"
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            problem = type(exc).__name__
        else:
            body = text.lstrip("\ufeff \t\n")
            if body.startswith("---\n"):
                body = body.partition("\n---\n")[2]
            problem = "" if body.strip() else "缺少正文"
        if problem:
            warning = f"Agent C 可选技能 {name} 不可用（{problem}）"
            if warnings is None:
                logging.getLogger(__name__).warning(warning)
            elif warning not in warnings:
                warnings.append(warning)
            continue
        loaded.append({
            "id": f"c-{name}",
            "text": text,
            "source": str(path),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
    return loaded


def optional_guidance(purpose: str, warnings: list[str] | None = None,
                      skill_log: list[dict[str, str]] | None = None) -> str:
    """Keep file paths and provenance metadata out of model prompts."""
    loaded = load_report_skills(purpose, warnings=warnings)
    if skill_log is not None:
        for item in loaded:
            version = {"id": item["id"], "sha256": item["sha256"]}
            if version not in skill_log:
                skill_log.append(version)
    return "\n\n".join(item["text"] for item in loaded)
