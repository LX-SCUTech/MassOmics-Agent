"""Per-figure review state. Preflight risky slices before exporting a collection."""
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path

from src.table_contracts import table_sha256


def fingerprints(image):
    return {ext: table_sha256(image.with_suffix("." + ext)) for ext in ("png", "svg", "pdf")}


class DuplicateRender(ValueError):
    def __init__(self, previous):
        super().__init__(f"热图有效输入和显示配置与第 {previous} 次尝试相同，审核未通过，停止重复导出")
        self.previous = previous


def _digest(data):
    encoded = json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def representatives(pages):
    low = min(pages, key=lambda p: p["contrast"])
    dense = max(pages, key=lambda p: (p["max_label_len"], p["n_rows"]))
    annotated = max(pages, key=lambda p: sum(p["annotation_coverage"][k] for k in ("confirmed", "candidate", "conflict")))
    return list(dict.fromkeys(p["page"] for p in (low, dense, annotated, pages[0], pages[-1])))


def summaries(pages, candidates):
    available = [p for p in pages if p["page"] in candidates]
    # Bound the payload, preserving both extrema and the spread of the collection.
    priority = representatives(available)
    stride = max(1, (len(available) + 19) // 20)
    chosen = set(priority) | {p["page"] for p in available[::stride]}
    return [{k: v for k, v in p.items() if k not in ("feature_ids", "rel", "title")}
            for p in available if p["page"] in chosen]


def image_path(path, page):
    return path if page == 1 else path.parent / f"page_{page:03d}" / path.name


def export_page(draw, job, display, page, image):
    image.parent.mkdir(parents=True, exist_ok=True)
    draw(job, display.block(page), image, page, display.audit, page["layout"])


@dataclass
class ReviewState:
    seen: dict = field(default_factory=dict)
    reviewed: dict = field(default_factory=dict)
    layouts: dict = field(default_factory=dict)
    mandatory: set = field(default_factory=set)
    rejected: set = field(default_factory=set)
    global_key: str = ""
    current: int = 0
    image: Path | None = None

    def begin(self, job, display, attempt, folder):
        for page in display.pages:
            page["layout"] = self.layouts.get(page["page"], job.get("layout", "standard"))
        common = dict(inputs=job["inputs"], language=job["language"], title=job["title"],
                      audit={k: v for k, v in display.audit.items() if k != "page_facts"},
                      pages=[{k: v for k, v in page.items() if k != "layout"} for page in display.pages])
        global_key = _digest(common)
        signature = _digest([global_key, [page["layout"] for page in display.pages]])
        previous = self.seen.get(signature)
        (folder / "render_signature.json").write_text(json.dumps(dict(signature=signature, duplicate_of=previous)))
        if previous:
            raise DuplicateRender(previous)
        self.seen[signature] = attempt
        if global_key != self.global_key:
            self.reviewed.clear()
            self.mandatory.intersection_update(range(1, len(display.pages) + 1))
            self.rejected.intersection_update(self.mandatory)
        self.global_key = global_key
        for page in display.pages:
            n = page["page"]
            if n in self.reviewed and self.reviewed[n][1].get("layout") != page["layout"]:
                del self.reviewed[n]
        display.audit["render_signature"] = signature


def _geometry_only(image, geometry, policy, visual):
    image.with_name("geometry.json").write_text(json.dumps(geometry, ensure_ascii=False, default=str))
    mode = "geometry_only_importance_filtered"
    return dict(geometry=dict(geometry["summary"], auditable=True, verdict=geometry.get("verdict"),
                              limited_pages=geometry.get("limited_pages", []), warnings=0, repaired=False),
                visual=dict(skipped=True, review_mode=mode, selected_visual_pages=sorted(visual),
                            reason=policy["summary"]), review_mode=mode)


def review_pages(state, job, pages, context, path, client, vision, *, display, draw, check, inspect, select, cancel):
    """Share the local and visual gates with the separate complete VIP renderer."""
    reviewed = state.reviewed
    local = {}
    folder = path.parent
    previews = list(dict.fromkeys([*sorted(state.rejected), *representatives(pages)])) if display else []
    if display:
        constants = set(display.audit["constant_features"])
        (folder / "page_facts.json").write_text(json.dumps(
            dict(display=display.audit, pages=pages, preflight=previews), ensure_ascii=False))

    def measure(page):
        cancel()
        n = page["page"]
        image = image_path(path, n) if display else folder / page["rel"]
        state.current, state.image = n, image
        if display:
            export_page(draw, job, display, page, image)
        cancel()
        svg = image.with_suffix(".svg")
        if not svg.is_file() or not svg.stat().st_size:
            raise ValueError(f"热图第 {n} 页未生成 SVG，不能复用本页")
        local[n] = (image, *check(image))

    def verify(page):
        cancel()
        n = page["page"]
        image, *checks = local[n]
        state.current, state.image = n, image
        transform = dict(context["transform"], features=page["n_rows"])
        details = dict(context, page=n, feature_ids=page["feature_ids"], transform=transform)
        if display:
            transform.pop("page_facts", None)
            transform["constant_features"] = [fid for fid in page["feature_ids"] if fid in constants]
            details.update(title=page["title"], page_facts=display.facts(page))
            state.rejected.add(n)
            state.mandatory.add(n)
        quality = inspect(vision, image, details, prechecked=checks)
        if display:
            state.rejected.discard(n)
            quality.update(layout=page["layout"], reviewed_sha256=fingerprints(image))
        reviewed[n] = (image, quality, page["feature_ids"])

    for n in previews:
        if n not in reviewed:
            measure(pages[n-1])
            verify(pages[n-1])
    for page in pages:
        if page["page"] not in reviewed:
            measure(page)
    cancel()
    state.current, state.image = 0, None
    visual, policy = select(client, job, pages, local, reviewed=reviewed, folder=folder,
                            prior=state.mandatory)
    if display:
        policy["preflight_pages"] = previews
        state.mandatory.update(visual)
    for page in pages:
        cancel()
        n = page["page"]
        if n in reviewed:
            continue
        image, geometry, errors, warnings = local[n]
        if (n in visual or errors or warnings or geometry.get("auditable") is not True
                or geometry.get("summary", {}).get("fail") != 0):
            verify(page)
    for n, (image, geometry, _, _) in local.items():
        cancel()
        if n not in reviewed:
            page = pages[n-1]
            quality = _geometry_only(image, geometry, policy, visual)
            reviewed[n] = (image, quality, page["feature_ids"])
    if display:
        for image, quality, _ in reviewed.values():
            cancel()
            if "reviewed_sha256" in quality and quality["reviewed_sha256"] != fingerprints(image):
                raise ValueError("已审核热图文件变更，不能复用")
    if len(pages) > 1:
        context["transform"]["visual_review_policy"] = policy
        (folder / "visual_review_selection.json").write_text(json.dumps(policy, ensure_ascii=False, indent=2))
    return reviewed[1][1]
