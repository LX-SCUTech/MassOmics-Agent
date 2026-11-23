"""Load the small, curated skill set used only by Agent C."""
from __future__ import annotations

import hashlib
from pathlib import Path

_PURPOSE_SKILLS = {
    "figure_planning": ("figure-planning",),
    "figure_review": ("figure-planning",),
    "manuscript_writing": ("manuscript-writing",),
    "report_review": ("manuscript-writing", "figure-planning"),
}


def load_report_skills(
    purpose: str,
    *,
    project_root: str | Path | None = None,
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
        text = path.read_text(encoding="utf-8")
        loaded.append({
            "id": f"c-{name}",
            "text": text,
            "source": str(path),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
    return loaded
