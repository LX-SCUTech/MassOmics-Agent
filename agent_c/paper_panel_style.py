"""Apply consistent print typography to editable SVG panels."""
from __future__ import annotations

import math
import re

_NUMBER = r"[-+]?(?:\d*\.\d+|\d+\.?\d*)(?:[Ee][-+]?\d+)?"
_TRANSFORM = re.compile(r"([a-zA-Z]+)\s*\(([^)]*)\)")
_TITLE_PREFIX = "paper-panel-title-"
_TITLE_CLASSES = {"role-title", "role-title-text", "role-title-subtitle", "g-gtitle", "gtitle", "plot-title", "plot-subtitle"}


def _tag(node):
    return node.tag.rsplit("}", 1)[-1]


def _panel_titles(root):
    """Find explicitly tagged titles and renderer-declared title classes only."""
    pending = [root]
    while pending:
        parent = pending.pop()
        for node in list(parent):
            marked = node.get("id", "").startswith(_TITLE_PREFIX)
            declared = bool(_TITLE_CLASSES.intersection(node.get("class", "").split()))
            if marked or declared:
                yield parent, node
            else:
                pending.append(node)


def style_panel_text(root, scale, body_pt, title_pt, hide_titles):
    """Normalize panel text and report whether each semantic class was covered."""
    titles = {node: parent for parent, node in _panel_titles(root)}
    if hide_titles:
        for node, parent in titles.items():
            parent.remove(node)
    edits = {"size": False, "body_size": False, "title_size": False,
             "titles": len(titles) if hide_titles else 0,
             "body_text_count": 0, "title_text_count": 0,
             "body_consistency": "not_requested" if body_pt is None else "unrecognized",
             "overall_body_consistency": "unverified",
             "body_size_spread_pt": None}
    if body_pt is None and (hide_titles or title_pt is None):
        return edits
    stack = [(root, abs(scale), False)]
    while stack:
        node, local_scale, in_title = stack.pop()
        in_title = in_title or node in titles
        points = title_pt if in_title else body_pt
        for name, args in _TRANSFORM.findall(node.get("transform", "")):
            values = [float(value) for value in re.findall(_NUMBER, args)]
            if name == "scale" and 1 <= len(values) <= 2:
                local_scale *= math.sqrt(abs(values[0] * values[-1]))
            elif name == "matrix" and len(values) == 6:
                a, b, c, d, _, _ = values
                local_scale *= math.sqrt(abs(a * d - b * c))
        if points is not None and _tag(node) in {"text", "tspan"} and math.isfinite(local_scale) and local_scale > 0:
            if in_title:
                edits["title_text_count"] += 1
            else:
                edits["body_text_count"] += 1
            style = node.get("style", "").rstrip("; ")
            node.set("style", f"{style};font-size:{points / local_scale:.5f}px !important".lstrip(";"))
            edits["title_size" if in_title else "body_size"] = True
            edits["size"] = True
        stack.extend((child, local_scale, in_title) for child in node)
    if body_pt is not None and edits["body_text_count"]:
        edits["body_consistency"] = "editable_text_exact"
        edits["editable_body_size_spread_pt"] = 0.0
    return edits


__all__ = ["style_panel_text"]
