"""按原文顺序保留每次改图、拼图及其补充要求。"""
from __future__ import annotations

import re

from .analysis_intent import mask_visual_text
from .image_merge_registry import looks_like_image_merge_request, looks_like_merged_figure_edit_request
from .plot_edit_registry import looks_like_plot_edit_request, _PLOT_REFERENCE_RE

_LABEL = re.compile(r"(?:(?P<plot>改图|编辑图|plot\s*edit)|拼图|合并图|image\s*merge)\s*[:：]", re.I)
_QUOTES = {"「": "」", "『": "』", '"': '"', "'": "'", "“": "”"}
_BREAK = re.compile(
    r"[\n；;。]+|[，,]\s*(?=(?:再|然后|接着|随后|最后|另|并|合并|拼图|把|将|then\b))|"
    r"(?:(?:然后|接着|随后|最后)再?|再|并且|\bthen\b)\s*(?=(?:把|将|合并|拼|修改|调整|改图|编辑|重绘|merge|edit))",
    re.I,
)


def _unwrap(text):
    text = text.strip()
    while len(text) > 1 and _QUOTES.get(text[0]) == text[-1] and text[-1] not in text[1:-1]:
        text = text[1:-1].strip()
    return text


def _parts(text):
    masked = mask_visual_text(text)
    # 引号内的图名、图注和完整文件名不参与切分。按遮罩位置截取原文。
    masked = re.sub(r"""「[^」]*」|『[^』]*』|“[^”]*”|"[^"]*"|'[^']*'|[a-zA-Z0-9_./-]+\.(?:png|svg|jpg|jpeg|webp|gif)""",
                    lambda m: "\ufffc" * len(m[0]), masked, flags=re.I)
    cuts = {0, len(text)}
    cuts.update(m.start() for m in _LABEL.finditer(masked) if not m.start() or masked[m.start()-1] in " ，,；;。\t\n")
    separators = set()
    for m in _BREAK.finditer(masked):
        separators.add(m.span())
        cuts.add(m.start())
        cuts.add(m.end())
    positions = sorted(cuts)
    for start, end in zip(positions, positions[1:]):
        if (start, end) in separators:
            continue
        block = text[start:end].strip(" \t\r\n，,")
        if block:
            yield block


def split_compound_visual_message(message: str) -> list[tuple[str, str]]:
    actions = []
    for block in _parts(_unwrap(message or "")):
        label = _LABEL.match(block)
        if label:
            kind = "plot_edit" if label["plot"] else "image_merge"
            body = _unwrap(block[label.end():])
            if kind == "image_merge" and looks_like_merged_figure_edit_request(block):
                body = block
        else:
            body = block
            action = mask_visual_text(body)
            if looks_like_image_merge_request(action):
                kind = "image_merge"
            elif looks_like_plot_edit_request(action) and (
                _PLOT_REFERENCE_RE.search(action) or re.search(r"改图|这张图|所有图|全部图|当前图", action)
            ):
                kind = "plot_edit"
            else:
                kind = None
        if actions and not actions[-1][1]:
            prior, _ = actions[-1]
            actions[-1] = prior, body
        elif kind:
            actions.append((kind, body))
        elif len(actions) > 1 and re.search(r"^(?:其中|有一|某一|某个|那一|任选一|其中一)", body):
            actions.append(("clarify", body))
        elif actions and actions[-1][0] != "clarify":
            prior, description = actions[-1]
            actions[-1] = prior, "；".join(filter(None, [description, body]))
        elif looks_like_plot_edit_request(body):
            actions.append(("plot_edit", body))
        else:
            actions.append(("clarify", body))
    return [(kind, text) if text else ("clarify", "改图" if kind == "plot_edit" else "拼图")
            for kind, text in actions]
