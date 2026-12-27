"""Bind a differential display to one selection and an independently sourced request."""
from agent_c.analysis_facts import only, rows
from agent_c.plotting import plot_language as pl
from agent_c.results_inventory import has_kind

PAGE_ROWS = 60
REQUEST_SCHEMA = """For each active differential heatmap add an entry to heatmaps:
{request_index,source_index,quote,selection_id,scope:overview|top|all|appendix,top_n?,mode?,transform?,row_scale?,language?,title?}.
Use zero-based indices into requests and messages, an exact source quote and a supplied selection ID.
Use all/appendix only for explicit full coverage. Include only explicit options (mode abundance/relative, transform none/log1p/log2p1/log10,
row_scale none/zscore; title verbatim). Return only the latest effective requests, [] for no heatmaps."""


def limit(job):
    value = job.get("display_top_n", 25)
    if value != "all" and (type(value) is not int or value < 1):
        raise ValueError("Heatmap display_top_n must be a positive integer or 'all'")
    return value


def selections(inventory):
    return [{k: item.get(k) for k in ("id", "owner", "contrast_id", "feature_count")}
            for item in inventory["files"] if has_kind(item, "statistics_significant")]


def extract(result, messages, choices):
    intents = {}
    entries = result.get("heatmaps")
    if not isinstance(entries, list):
        raise ValueError("heatmaps must be an array")
    for item in entries:
        if not isinstance(item, dict):
            raise ValueError("Invalid heatmap intent")
        index, src = item.get("request_index"), item.get("source_index")
        quote = item.get("quote")
        if (type(index) is not int or not 0 <= index < len(result["requests"]) or index in intents
                or type(src) is not int or not 0 <= src < len(messages)
                or not isinstance(quote, str) or not quote.strip() or quote not in messages[src]["text"]):
            raise ValueError("Bind each heatmap to a distinct request and its exact source quote")
        choice = only([c for c in choices if c["id"] == item.get("selection_id")], "heatmap selection")
        scope = item.get("scope")
        if scope not in ("overview", "top", "all", "appendix"):
            raise ValueError("Invalid heatmap scope")
        if scope == "top":
            if type(item.get("top_n")) is not int or item["top_n"] <= 0:
                raise ValueError("Expected explicit positive top_n")
        elif item.get("top_n") is not None:
            raise ValueError("Only top accepts top_n")
        mode = item.get("mode")
        if mode not in (None, "abundance", "relative"):
            raise ValueError("Invalid display mode")
        scale = item.get("row_scale", "none" if mode == "abundance" else "zscore")
        if mode and (mode == "relative") != (scale == "zscore"):
            raise ValueError("Conflicting heatmap mode and row scale")
        if (item.get("transform", "log1p") not in ("none", "log1p", "log2p1", "log10")
                or scale not in ("none", "zscore")
                or item.get("language", "en") not in ("en", "zh")):
            raise ValueError("Invalid heatmap display options")
        title = item.get("title")
        if title is not None and (not isinstance(title, str) or not title.strip() or title not in messages[src]["text"]):
            raise ValueError("Requested title must be verbatim")
        intents[index] = dict(request_index=index, request=result["requests"][index], source_index=src,
                              source=messages[src]["source"], quote=quote, selection_id=choice["id"],
                              contrast_id=choice["contrast_id"], scope=scope, row_scale=scale)
        for key in ("title", "transform", "top_n", "language", "mode"):
            if item.get(key) is not None:
                intents[index][key] = item[key]
    return intents


def binding(inputs, facts):
    if (len(inputs) != 2 or not has_kind(inputs[0], "statistics_significant")
            or not has_kind(inputs[1], "preprocessing_linear")):
        raise ValueError("Requires statistics_significant and preprocessing_linear")
    selected, abundance = inputs
    if not selected.get("namespace") or selected["namespace"] != abundance.get("namespace"):
        raise ValueError("Feature namespaces do not match")
    return only([s for s in facts["statistics"] if s["owner"] == selected["owner"]
                 and ("sources" not in s or selected.get("id") in s["sources"])
                 and (not s.get("contrast_id") or s["contrast_id"] == selected.get("contrast_id"))],
                "statistics for heatmap comparison")


def counts(total, value, page_rows):
    shown = total if value == "all" else min(total, value)
    return dict(selected=total, displayed=shown, pages=(shown + page_rows - 1) // page_rows)


class Scope:
    """Only extraction can grant full coverage. Planner fields are untrusted."""
    def __init__(self, inventory, facts, intents, page_rows):
        self.catalog = {t["id"]: t for t in inventory["files"]}
        self.facts = facts
        self.intents = intents
        self.page_rows = page_rows
        self.totals = {}
        self.pairs = None

    def discover(self):
        from agent_c.differential_heatmap import _matrix, NoFigureData

        if self.pairs is not None:
            return self.pairs
        self.pairs = []
        for selected in self.catalog.values():
            if not has_kind(selected, "statistics_significant"):
                continue
            for matrix in self.catalog.values():
                if not has_kind(matrix, "preprocessing_linear"):
                    continue
                try:
                    pair = [selected, matrix]
                    stats = binding(pair, self.facts)
                    data, _ = _matrix(pair, stats, "all")
                    if data.isna().any().any():
                        continue
                except (ValueError, KeyError, OSError, NoFigureData):
                    continue
                self.pairs.append([selected["id"], matrix["id"]])
        return self.pairs

    def validate(self, job):
        if job.get("renderer") != "heatmap":
            if "heatmap_request" in job:
                raise ValueError("heatmap_request requires the differential heatmap renderer")
            return
        refs = job.get("inputs")
        if self.discover() and refs not in self.pairs:
            if len(self.pairs) != 1 or any(self.catalog.get(ref, {}).get("contrast_id") not in
                    (None, self.catalog[self.pairs[0][0]].get("contrast_id")) for ref in (refs or []) if isinstance(ref, str)):
                raise ValueError(f"Choose a compatible selection and linear matrix: {self.pairs}")
            job["inputs"] = refs = self.pairs[0]
        if not isinstance(refs, list) or any(type(r) is not str or r not in self.catalog for r in refs):
            raise ValueError("Bind heatmap to registered selection and linear abundance tables")
        inputs = [self.catalog[r] for r in refs]
        stats = binding(inputs, self.facts)
        selected = inputs[0]
        if refs[0] not in self.totals:
            self.totals[refs[0]] = sum(1 for _ in rows(selected))
        total = self.totals[refs[0]]
        if stats.get("n_selected", total) != total:
            raise ValueError("Selection count disagrees with statistics")
        index = job.get("heatmap_request")
        intent = {}
        if index is not None:
            if type(index) is not int or index not in self.intents:
                raise ValueError("Unknown heatmap_request")
            intent = self.intents[index]
            if intent["selection_id"] != refs[0] or intent["contrast_id"] != selected.get("contrast_id"):
                raise ValueError("Heatmap request and selected comparison disagree")
        scope = intent.get("scope", "overview")
        value = limit(job)
        size = counts(total, value, self.page_rows)
        if scope == "overview" and size["pages"] > 1:
            raise ValueError(f"{total} selected, {size['displayed']} displayed on {size['pages']} pages. "
                             f"Overview must fit one page ({self.page_rows} rows); prefer 25–50.")
        if scope != "overview" and ("display_top_n" not in job or value != intent.get("top_n", "all")):
            raise ValueError("Preserve the exact requested display_top_n")
        if job.get("layout", "standard") not in ("standard", "roomy"):
            raise ValueError("Heatmap layout must be standard or roomy")
        lang = intent.get("language", pl.language_of(job))
        job.update(display_top_n=value, display_scope=dict(size, intent=intent, scope=scope),
                   language=lang, title=intent.get("title") or pl.title_for("heatmap_differential", "", lang),
                   transform=intent.get("transform", "log1p"), row_scale=intent.get("row_scale", "zscore"))

    def check_coverage(self, figures, omitted):
        bound = [item["heatmap_request"] for item in figures + omitted if item.get("heatmap_request") is not None]
        if any(type(i) is not int for i in bound) or sorted(bound) != sorted(self.intents):
            raise ValueError("Bind every active differential heatmap index exactly once in figures or omitted")


def revise(job, revised, revision, inventory, facts, page_rows):
    original = job.get("display_scope", {}).get("intent") if job["renderer"] == "heatmap" else None
    intents = {job["heatmap_request"]: original} if original else {}
    scope = Scope(inventory, facts, intents, page_rows)
    if "display_top_n" in revision:
        revised["display_top_n"] = revision["display_top_n"]
    if "layout" in revision:
        revised["layout"] = revision["layout"]
    scope.validate(revised)
    if job["renderer"] == "heatmap":
        if job["inputs"][0] != revised["inputs"][0] or limit(job) != limit(revised):
            raise ValueError("Preserve heatmap selection, comparison and display scope")
