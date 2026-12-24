"""优先使用技能明确列出的关键词，再补充描述中的词。"""
import re


def _strip_yaml_list_marker(token: str) -> str:
    """去掉 YAML 列表项前缀（``- ``/``* ``/``• ``）与行首缩进。

    触发词常写成 ``keywords:`` 下的 ``    - 都匀毛尖``；不剥离前缀时 token 会
    变成 ``"- 都匀毛尖"``，与任何目标文本都不可能匹配。
    """
    return re.sub(r"^[\s\-*•·]+", "", token or "").strip()


def skill_keywords(desc: str, explicit: list[str] | str | None = None) -> list[str]:
    """显式关键词优先，保留首次出现的拼写。"""
    if isinstance(explicit, str):
        explicit = re.split(r"[，,、；;\n]+", explicit)
    if explicit is not None and (not isinstance(explicit, list)
                                 or any(not isinstance(k, str) for k in explicit)):
        raise ValueError("Invalid skill keywords")
    keywords = [_strip_yaml_list_marker(k) for k in explicit or []]
    keywords += [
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
    unique = {}
    for word in keywords:
        if word:
            unique.setdefault(word.casefold(), word)
    return list(unique.values())
