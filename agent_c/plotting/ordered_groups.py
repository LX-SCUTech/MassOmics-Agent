from .paper_plot_helpers import NPG_COLORS

GRADE_ORDER = ["Supreme", "Premium", "Special", "Grade I", "Grade II"]
GRADE_COLORS = {grade: NPG_COLORS[i] for i, grade in enumerate(GRADE_ORDER)}

def grade_sort_key(label: str) -> int:
    try:
        return GRADE_ORDER.index(str(label))
    except ValueError:
        return len(GRADE_ORDER)


def group_color(label: str, palette: dict[str, str] | None = None, index: int = 0) -> str:
    if palette and str(label) in palette:
        return str(palette[str(label)])
    if str(label) in GRADE_COLORS:
        return GRADE_COLORS[str(label)]
    return NPG_COLORS[index % len(NPG_COLORS)]
