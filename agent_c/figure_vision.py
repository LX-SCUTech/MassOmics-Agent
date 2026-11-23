"""多模态读图：Vision LLM 描述 PNG 可见模式（Package C）。"""
from __future__ import annotations

import base64
import hashlib
import io
import json
import math
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from agent_c.plotting.json_parse import extract_first_json_object

_VISION_SYSTEM = """你是代谢组学/质谱科研图表解读助手。用户会提供一张已生成的统计图 PNG 及辅助文字。
请**只描述图中可见的视觉模式**，不要编造图中没有的文字、数值或显著性结论。
观察字段只用“明显、接近、重叠”等视觉表述，不用“显著/不显著”判定统计差异。
唯一例外是有渲染证据且有明确图例语境的带引号逐字引用，例如“灰点位于虚线下方，图例文字为‘Not significant’”。
引用可以与颜色、位置等可见描述并列，但不能改写、翻译或附加统计推断。图例名称不等于你的统计结论。
若无提供的可核验图例文字，不能使用此例外。标题、数据表中的文字不构成图例证据。
若标题含 Significance 等词，观察字段省略该标题转录，直接描述点、颜色、坐标和线条。
优先用颜色与位置描述图例；确需引用统计词时，每个引号前都明确写“图例文字为”，分号后的新引用也重复该语境。
颜色接近行均值、簇分离或轮廓重叠均不能推出统计显著或不显著；可逐字描述图中标注的p值，
但统计检验结论留给实际数值审计。仅在interpretation_boundary说明不能从图像推断显著性。

输出 JSON（不要 markdown）：
{
  "visible_patterns": ["要点1", "要点2"],
  "group_separation": "若适用：组间是否在得分轴/颜色上可区分；不适用则写 N/A",
  "notable_features": "轴标签、图例、阈值线、标注点等可见元素",
  "interpretation_boundary": "哪些结论不能仅从本图断定（1 句）",
  "confidence": 0.0
}
confidence 0~1：图像清晰且模式明确则高；模糊或无法判断则低。
"""

_MAX_BYTES = 4 * 1024 * 1024
_SIGNIFICANCE = re.compile(r"显著|\b(?:in)?significan(?:t|tly|ce)\b", re.IGNORECASE)
_QUOTED_TEXT = re.compile(r'''"([^"\n]+)"|'([^'\n]+)'|“([^”\n]+)”|‘([^’\n]+)’|「([^」\n]+)」|『([^』\n]+)』''')
_INFERENCE = re.compile(
    r"表明|证明|意味着|因此|所以|说明(?:了)?(?:两组|组间|差异|统计)|"
    r"(?:两组|组间|灰点|灰色点)[^。；;.!?]{0,16}(?:无差异|没有差异|相同)|"
    r"\b(?:indicates?|implies?|proves?|demonstrates?|therefore|thus|hence|so)\b|"
    r"\bmeans?\s+(?:that\b|no\s+difference\b|(?:the\s+)?groups?\b)|"
    r"\b(?:no\s+(?:statistical\s+)?difference|do\s+not\s+differ|the\s+same)\b",
    re.IGNORECASE,
)


def _rendered_legend_labels(png_path: Path) -> tuple[set[str], dict[str, Any]]:
    """Read only actual legend-label text nodes from this PNG's rendered SVG.

    The same-stem Vega spec must also exist, so arbitrary adjacent SVGs are not
    treated as our rendered semantic output. Spec titles, domains or data rows
    alone never authorize a quotation. Missing/unsupported evidence fails closed.
    """
    svg_path, spec_path = png_path.with_suffix('.svg'), png_path.with_suffix('.vl.json')
    unavailable = {'status': 'unavailable', 'reason': 'No verified same-stem rendered SVG legend labels'}
    try:
        # _MAX_BYTES is the PNG upload limit, not a local evidence limit.
        # Dense real feature plots legitimately have larger SVG/spec files.
        # Read the complete local documents without duplicating their bytes.
        with spec_path.open(encoding='utf-8') as handle:
            spec = json.load(handle)
        if not isinstance(spec, dict) or not str(spec.get('$schema', '')).startswith(
                'https://vega.github.io/schema/vega-lite/'):
            return set(), unavailable
        root = ET.parse(svg_path).getroot()
        if root.tag != '{http://www.w3.org/2000/svg}svg':
            return set(), unavailable
        labels: set[str] = set()

        def collect(node, hidden=False, legend=False, inherited_fill='black'):
            tag = node.tag.rsplit('}', 1)[-1]
            if tag in {'defs', 'clipPath', 'mask', 'symbol', 'title', 'desc'}:
                return
            style = dict(part.split(':', 1) for part in node.get('style', '').split(';') if ':' in part)
            attributes = {**node.attrib, **{key.strip(): val.strip() for key, val in style.items()}}
            hidden = hidden or attributes.get('display') == 'none' or attributes.get('visibility') in {'hidden', 'collapse'}
            fill = attributes.get('fill', inherited_fill)
            for key in ('opacity', 'fill-opacity', 'font-size'):
                value = attributes.get(key)
                if value is not None:
                    try:
                        hidden = hidden or float(str(value).removesuffix('px').removesuffix('pt')) <= 0
                    except ValueError:
                        hidden = True
            if hidden:
                return
            legend = legend or 'role-legend-label' in node.get('class', '').split()
            if tag == 'text' and legend:
                # Vega's actual legend labels are plain text nodes. Complex
                # tspans/CSS could hide part of a string; do not guess it visible.
                if list(node) or fill in {'none', 'transparent'}:
                    return
                text = (node.text or '').strip()
                if text:
                    labels.add(text)
                return
            for child in node:
                collect(child, hidden, legend, fill)

        collect(root)
        if not labels:
            return set(), unavailable
        def digest(path):
            value = hashlib.sha256()
            with path.open('rb') as handle:
                for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                    value.update(chunk)
            return value.hexdigest()
        return labels, {'status': 'verified', 'kind': 'rendered_svg_legend_label',
            'svg_path': str(svg_path), 'svg_sha256': digest(svg_path),
            'spec_path': str(spec_path), 'spec_sha256': digest(spec_path)}
    except (OSError, ValueError, ET.ParseError):
        return set(), unavailable


def _verified_legend_observation(text: str, labels: set[str]) -> tuple[bool, bool, str]:
    """Exempt only evidenced quoted spans; evaluate the surrounding prose."""
    spans = []
    for quote in _QUOTED_TEXT.finditer(text):
        token = next(group for group in quote.groups() if group is not None)
        if token not in labels:
            continue
        # A previous sentence's legend mention cannot authorize this quote.
        prefix = re.split(r'[。；;.!?\n]', text[:quote.start()])[-1]
        if not re.search(r'图例|\blegend\b', prefix, re.IGNORECASE):
            continue
        spans.append(quote.span())
    remainder = text
    for start, end in reversed(spans):
        remainder = remainder[:start] + ' ' + remainder[end:]
    if _SIGNIFICANCE.search(remainder):
        return False, bool(spans), 'unverified significance outside rendered legend quotation'
    if _INFERENCE.search(remainder):
        return False, bool(spans), 'inference remains outside rendered legend quotation'
    if not spans:
        return False, False, 'no explicit evidenced legend quotation'
    return True, True, 'only visual description remains outside rendered legend quotation'


def vision_enabled() -> bool:
    v = os.getenv("MASSAGENT_FIGURE_VISION", "1").strip().lower()
    return v not in {"0", "false", "off", "no"}


def _vision_model() -> str | None:
    m = os.getenv("MASSAGENT_VISION_MODEL", "").strip()
    return m or None


def _encode_png(path: Path) -> str | None:
    try:
        encoded, _ = _prepare_png(path)
        return encoded
    except Exception:
        return None


def _prepare_png(path: Path) -> tuple[str, dict[str, Any]]:
    from PIL import Image

    data = path.read_bytes()
    if len(data) > _MAX_BYTES:
        raise ValueError("PNG exceeds the existing 4 MB vision input limit")
    with Image.open(io.BytesIO(data)) as image:
        if image.format != "PNG":
            raise ValueError("Vision input payload is not PNG")
        width, height = image.size
        image.verify()
    return base64.standard_b64encode(data).decode("ascii"), {
        "path": str(path), "mime": "image/png", "width": width, "height": height,
        "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(),
    }


def _observation_error(value: dict[str, Any], *, legend_labels: set[str] | None = None,
                       observation_checks: list[dict[str, str]] | None = None) -> str | None:
    fields = {"visible_patterns", "group_separation", "notable_features", "interpretation_boundary", "confidence"}
    if set(value) != fields:
        return "Vision JSON must contain exactly the five observation fields"
    patterns = value["visible_patterns"]
    if not isinstance(patterns, list) or any(not isinstance(item, str) for item in patterns):
        return "visible_patterns must be an array of strings"
    if any(not isinstance(value[key], str) for key in ("group_separation", "interpretation_boundary")):
        return "Observation descriptions must be strings"
    notable = value["notable_features"]
    if not isinstance(notable, str) and not (
            isinstance(notable, list) and all(isinstance(item, str) for item in notable)):
        return "notable_features must be a string or an array of strings"
    confidence = value["confidence"]
    if (isinstance(confidence, bool) or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence) or not 0 <= confidence <= 1):
        return "confidence must be a finite number in [0,1]"
    notable_present = notable.strip() if isinstance(notable, str) else any(item.strip() for item in notable)
    if not any(item.strip() for item in patterns) and not notable_present:
        return "Vision response contains no visible observation"
    descriptions = [(f'visible_patterns[{index}]', text) for index, text in enumerate(patterns)]
    descriptions.append(('group_separation', value['group_separation']))
    if isinstance(notable, list):
        descriptions.extend((f'notable_features[{index}]', text) for index, text in enumerate(notable))
    else:
        descriptions.append(('notable_features', notable))
    rejected = False
    for field, text in descriptions:
        tokens = [match.group() for match in _SIGNIFICANCE.finditer(text)]
        if not tokens:
            continue
        literal, quote_verified, residual_reason = _verified_legend_observation(text, legend_labels or set())
        if observation_checks is not None:
            observation_checks.extend({'field': field, 'token': token,
                'reason': 'verified literal rendered legend quotation' if literal else 'unverified significance or nonsignificance statement',
                'quote_verified': quote_verified, 'residual_reason': residual_reason}
                for token in tokens)
        rejected = rejected or not literal
    if rejected:
        return ("Visual observation cannot infer statistical significance or nonsignificance; "
                "describe visible colour/score patterns without significance language, "
                "and put inference limitations only in interpretation_boundary. "
                "Only explicitly quoted legend text verified against this image's rendered SVG may accompany visual descriptions; residual statistical inference remains forbidden")
    return None


def describe_figure_image(
    png_path: str | Path,
    *,
    plot_type: str = "",
    objective: str = "",
    data_narrative: dict[str, Any] | None = None,
    caption_excerpt: str = "",
    llm_client: Any | None = None,
) -> dict[str, Any]:
    """调用 Vision-capable LLM 读图；失败时返回 error 字段。"""
    path = Path(png_path)
    if not vision_enabled():
        return {"skipped": True, "reason": "MASSAGENT_FIGURE_VISION=0"}
    try:
        b64, image_metadata = _prepare_png(path)
    except Exception as exc:
        from agent_c.compat.llm_errors import safe_llm_error_summary

        return {"error": safe_llm_error_summary(exc), "failure_kind": "image_input", "source": "vision_llm"}

    legend_labels, legend_source = _rendered_legend_labels(path)
    bullets = (data_narrative or {}).get("bullets") or []
    user_text = (
        f"plot_type={plot_type}\n"
        f"分析目标摘录：{(objective or '')[:400]}\n"
        f"图注摘录：{(caption_excerpt or '')[:400]}\n"
        f"CSV 数据支撑：{'；'.join(str(b) for b in bullets[:5]) or '无'}\n"
        f"本PNG同源渲染SVG中可核验的图例文字（仅可单独逐字引用，不推断）：{json.dumps(sorted(legend_labels), ensure_ascii=False)}\n"
        "请根据图像内容输出 JSON。"
    )
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": _VISION_SYSTEM},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": user_text},
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/png;base64,{b64}"},
                },
            ],
        },
    ]
    audit = {"image": image_metadata, "attempts": []}
    audit = {"image": image_metadata, "rendered_legend_source": legend_source, "attempts": []}
    try:
        if llm_client is None:
            from agent_c.plotting.web_llm import WebLLMClient

            llm_client = WebLLMClient(model=_vision_model())
        for attempt in range(2):
            # Hash the application request in memory; never persist image data,
            # credentials, the raw public answer or a reasoning channel.
            fingerprint = hashlib.sha256(json.dumps({"model": getattr(llm_client, "model", None),
                "messages": messages, "temperature": 0}, sort_keys=True).encode()).hexdigest()
            record: dict[str, Any] = {"attempt": attempt + 1, "request_fingerprint": fingerprint}
            audit.setdefault("request_fingerprint", fingerprint)
            audit["attempts"].append(record)
            try:
                raw = llm_client.think_complete(messages, temperature=0, max_tokens=2048)
            except Exception as exc:
                from agent_c.compat.llm_errors import safe_llm_error, safe_llm_error_summary

                error = safe_llm_error(exc)
                kind = ("provider_refused" if error["body"].get("code") == "provider_refused"
                        else "request" if error["status_code"] is not None else "transport"
                        if any(token in error["type"].casefold() for token in ("timeout", "connection", "protocol"))
                        else "client")
                record.update(status="failed", failure_kind=kind,
                              error=error, response=getattr(llm_client, "last_response_metadata", {}))
                return {"error": safe_llm_error_summary(exc), "source": "vision_llm",
                        "failure_kind": record["failure_kind"], "audit": audit}
            record["response"] = getattr(llm_client, "last_response_metadata", {})
            if not isinstance(raw, str) or not raw.strip():
                record.update(status="failed", failure_kind="empty_content")
                return {"error": "Vision LLM returned no public content", "source": "vision_llm",
                        "failure_kind": "empty_content", "audit": audit}
            record.update(content_chars=len(raw), content_sha256=hashlib.sha256(raw.encode()).hexdigest())
            parsed = extract_first_json_object(raw)
            checks: list[dict[str, str]] = []
            validation_error = _observation_error(parsed, legend_labels=legend_labels,
                observation_checks=checks) if parsed else "Vision LLM 未返回有效 JSON"
            if checks:
                record['observation_checks'] = checks
            if validation_error is None:
                record["status"] = "completed"
                return {**parsed, "source": "vision_llm", "audit": audit}
            record.update(status="failed", failure_kind="schema" if parsed else "json_format",
                          error=validation_error)
            if attempt == 0:
                repair = ("上一响应未通过JSON/字段校验：" + validation_error + "。请只返回完整JSON对象，严格包含visible_patterns字符串数组、"
                    "group_separation、notable_features、interpretation_boundary字符串与0到1的confidence数值。"
                    "仍只描述同一张图中可见内容，不得补造观察；不要输出其他字段或JSON外文字。")
                repair += ("含显著/significant的文字只能作为带图例语境和引号的已核验原文，例如“灰点位于虚线下方，图例文字为‘Not significant’”。"
                           "可并列颜色/位置描述，不得翻译、改写或在引用后添加推断；没有同源渲染证据的引用也不能使用。")
                repair += ("此次修订优先省略所有含significant/significance/显著的标题或图例转录，仅描述点的颜色、位置与线条；"
                           "这不改变图中数据，统计结论仍只留给数值审计。")
                messages = [messages[0], {"role": "user", "content": [
                    *messages[1]["content"], {"type": "text", "text": repair}]}]
        return {"error": validation_error, "source": "vision_llm", "failure_kind": record["failure_kind"], "audit": audit}
    except Exception as exc:
        from agent_c.compat.llm_errors import safe_llm_error_summary

        return {"error": safe_llm_error_summary(exc), "source": "vision_llm", "failure_kind": "client_setup", "audit": audit}


def format_vision_markdown(obs: dict[str, Any] | None, *, zh: bool = True) -> str:
    if not obs or obs.get("skipped") or obs.get("error"):
        return ""
    patterns = obs.get("visible_patterns") or []
    if not patterns and not obs.get("group_separation"):
        return ""
    head = "#### 读图观察（AI，供参考）\n\n" if zh else "#### Visual observation (AI)\n\n"
    lines = [head]
    for p in patterns:
        if str(p).strip():
            lines.append(f"- {p}")
    gs = str(obs.get("group_separation") or "").strip()
    if gs and gs.upper() != "N/A":
        lines.append(f"- **组间/分组模式**：{gs}")
    nf = str(obs.get("notable_features") or "").strip()
    if nf:
        lines.append(f"- **可见要素**：{nf}")
    boundary = str(obs.get("interpretation_boundary") or "").strip()
    if boundary:
        lines.append(f"- *解读边界*：{boundary}")
    return "\n".join(lines) + "\n"


def attach_vision_to_figures(
    figures: list[dict[str, Any]],
    *,
    objective: str = "",
    llm_client: Any | None = None,
    max_figures: int = 6,
) -> None:
    """就地写入 figure['vision_observation']（仅 rendered/copied_existing）。"""
    if not vision_enabled():
        return
    n = 0
    for fig in figures:
        if n >= max_figures:
            break
        if fig.get("status") not in {"rendered", "copied_existing"}:
            continue
        png = fig.get("png")
        if not png:
            continue
        fig["vision_observation"] = describe_figure_image(
            png,
            plot_type=str(fig.get("plot_type") or ""),
            objective=objective,
            data_narrative=fig.get("data_narrative"),
            caption_excerpt=str(fig.get("caption") or "")[:400],
            llm_client=llm_client,
        )
        n += 1


__all__ = [
    "attach_vision_to_figures",
    "describe_figure_image",
    "format_vision_markdown",
    "vision_enabled",
]
