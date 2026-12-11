"""把 final_report.md / report model 转成 PDF（需求 FR-5.5）。不改 A/B 计算。

排版：网页报告同款页眉、图卡片、E/C/B 模块；表格使用 fpdf2 原生 table。
"""
from __future__ import annotations

import inspect
import json
import re
from pathlib import Path
from typing import Any

_IMG_RE = re.compile(r"!\[([^\]]*)\]\(([^)]+)\)")
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+)$")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_TABLE_SEP_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")
_LIST_RE = re.compile(r"^[-*]\s+")
_OL_RE = re.compile(r"^\d+[.)]\s+")

# 网页 :root 色
_NAVY = (15, 23, 42)
_ACCENT = (37, 99, 235)
_TEXT = (15, 23, 42)
_MUTED = (100, 116, 139)
_BORDER = (226, 232, 240)
_WHITE = (255, 255, 255)
_PAGE_BG = (244, 246, 251)
_SOFT = (248, 250, 252)
_SUMMARY_BG = (219, 234, 254)

_ECB_STYLE = {
    "e": {"bar": (46, 125, 50), "fill": (236, 253, 245)},
    "c": {"bar": (106, 90, 205), "fill": (245, 243, 255)},
    "b": {"bar": (199, 119, 0), "fill": (255, 247, 237)},
}

_FONT_REGULAR = (
    Path("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
    Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
)
_FONT_BOLD = (
    Path("/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.otf"),
)

FONT_NAME = "ReportFont"


def _font_face_options(path: Path, pdf) -> dict:
    """Choose simplified Chinese in Noto collections, never the default JP face."""
    if path.suffix.lower() not in {".ttc", ".otc"} or "NotoSansCJK" not in path.name:
        return {}
    from fontTools.ttLib import TTCollection

    collection = TTCollection(path, lazy=True)
    try:
        index = next((i for i, font in enumerate(collection.fonts)
                      if font["name"].getDebugName(1) == "Noto Sans CJK SC"), None)
    finally:
        collection.close()
    if index is None or "collection_font_number" not in inspect.signature(pdf.add_font).parameters:
        raise PdfExportError("PDF requires a supported simplified Chinese font face")
    return {"collection_font_number": index}

_TABLE_LINE_H = 5.2


class PdfExportError(RuntimeError):
    """PDF 导出失败（显式错误，不静默降级）。"""


class PdfTableError(PdfExportError):
    """Markdown 表格无法用原生 fpdf2 table 渲染。"""


def _first_existing(paths: tuple[Path, ...]) -> Path | None:
    for path in paths:
        if path.is_file():
            return path
    return None


def _cjk_font() -> Path | None:
    return _first_existing(_FONT_REGULAR)


def _cjk_fonts() -> tuple[Path, Path | None]:
    regular = _first_existing(_FONT_REGULAR)
    if regular is None:
        raise RuntimeError(
            "未找到 CJK 字体（NotoSansCJK / wqy-microhei / DroidSansFallback），无法导出含中文的 PDF"
        )
    bold = _first_existing(_FONT_BOLD)
    return regular, bold


def _infer_results_dir(md_path: Path) -> Path:
    if md_path.parent.name == "agent_c_output":
        return md_path.parent.parent
    return md_path.parent


def resolve_report_image_path(
    rel: str,
    *,
    md_dir: Path,
    results_dir: Path | None,
) -> Path | None:
    """解析 Markdown 图片路径（相对 outputspace 或 agent_c_output）。"""
    raw = (rel or "").strip()
    if not raw or raw.startswith(("http://", "https://", "/api/", "data:")):
        return None
    if "?" in raw:
        raw = raw.split("?", 1)[0].strip()
    path = Path(raw)
    if path.is_absolute() and path.is_file():
        return path.resolve()

    bases: list[Path] = [md_dir.resolve()]
    if results_dir:
        root = results_dir.resolve()
        bases.extend([root, root / "agent_c_output"])

    rel_posix = raw.replace("\\", "/").lstrip("/")
    candidates: list[Path] = []
    for base in bases:
        candidates.append(base / rel_posix)
        if not rel_posix.startswith("agent_c_output/"):
            candidates.append(base / "agent_c_output" / rel_posix)
        if rel_posix.startswith("agent_c_output/"):
            candidates.append(base / rel_posix[len("agent_c_output/") :])
    if rel_posix.startswith("figures/"):
        candidates.append(md_dir / rel_posix)

    seen: set[str] = set()
    for cand in candidates:
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        try:
            resolved = cand.resolve()
        except OSError:
            continue
        if resolved.is_file():
            return resolved
    return None


def _strip_inline_md(text: str) -> str:
    out = _BOLD_RE.sub(r"\1", text or "")
    return out.replace("`", "").strip()


def _norm_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", (text or "").lower(), flags=re.UNICODE)


def _split_caption(caption: str) -> tuple[str, list[tuple[str, str]], list[str]]:
    """把图注拆成：标题、字段模块、补充说明。"""
    title_parts: list[str] = []
    fields: list[tuple[str, str]] = []
    notes: list[str] = []
    field_re = re.compile(
        r"^(?:\*\*(.+?)\*\*|([\w\u4e00-\u9fff（）()]{2,16}))[：:]\s*(.*)$"
    )
    for raw in (caption or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        hit = field_re.match(line)
        if hit:
            key = (hit.group(1) or hit.group(2) or "").strip()
            val = (hit.group(3) or "").strip()
            if key and not key.lower().startswith("http"):
                fields.append((key, val))
                continue
        text = _strip_inline_md(line)
        if fields:
            notes.append(text)
        else:
            title_parts.append(text)
    return "\n".join(title_parts).strip(), fields, notes


def _first_heading(markdown: str) -> str:
    for raw in (markdown or "").splitlines():
        hit = _HEADING_RE.match(raw.strip())
        if hit:
            return _strip_inline_md(hit.group(2))
    return "分析报告"


_READER_REPORT_TITLES = {"科研阅读报告", "scientific reader report", "科学报告", "scientific report"}


def _is_reader_report_title(title: str) -> bool:
    key = (title or "").strip().casefold()
    if not key:
        return False
    return any(key == known or key.startswith(known) for known in _READER_REPORT_TITLES)


def _image_refs(markdown: str) -> set[str]:
    refs: set[str] = set()
    for match in _IMG_RE.finditer(markdown or ""):
        raw = (match.group(2) or "").strip()
        if not raw:
            continue
        refs.add(raw)
        refs.add(raw.replace("\\", "/").lstrip("/"))
        refs.add(Path(raw.split("?", 1)[0]).name)
    return refs


def _filter_current_cards(cards: list[dict[str, Any]], markdown: str) -> list[dict[str, Any]]:
    """只保留与当前正文图片对应的卡片，防止旧 sidecar 覆盖当前 markdown。"""
    refs = _image_refs(markdown)
    text = markdown or ""
    text_key = _norm_key(text)
    kept: list[dict[str, Any]] = []
    for card in cards:
        rel = str(card.get("rel") or "").strip()
        fid = str(card.get("figure_id") or "").strip()
        rel_norm = rel.replace("\\", "/").lstrip("/")
        name = Path(rel.split("?", 1)[0]).name if rel else ""
        if rel and (rel in refs or rel_norm in refs or (name and name in refs)):
            kept.append(card)
            continue
        fid_key = _norm_key(fid)
        if fid_key and fid_key in text_key:
            kept.append(card)
    return kept


def _load_sidecars(
    md_dir: Path,
    markdown: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cards: list[dict[str, Any]] = []
    insights: dict[str, Any] = {}
    cards_path = md_dir / "figure_cards.json"
    if cards_path.is_file():
        try:
            raw = json.loads(cards_path.read_text(encoding="utf-8"))
            cards = list(raw.get("figure_cards") or [])
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            cards = []
    insights_path = md_dir / "report_insights.json"
    if insights_path.is_file():
        try:
            insights = json.loads(insights_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            insights = {}
    if markdown is not None:
        cards = _filter_current_cards(cards, markdown)
        if not cards:
            insights = {}
    return cards, insights


def _ecb_lines(key: str, block: dict[str, Any]) -> list[str]:
    if not block:
        return []
    if block.get("status") == "placeholder" and block.get("placeholder_reason"):
        return [str(block["placeholder_reason"]).strip()]
    if key == "e":
        return [str(x).strip() for x in (block.get("bullets") or []) if str(x).strip()]
    if key == "c":
        lines = [str(x).strip() for x in (block.get("patterns") or []) if str(x).strip()]
        sep = str(block.get("group_separation") or "").strip()
        if sep and sep.upper() != "N/A":
            lines.append(sep)
        notable = str(block.get("notable_features") or "").strip()
        if notable:
            lines.append(notable)
        if not lines and block.get("placeholder_reason"):
            lines = [str(block["placeholder_reason"]).strip()]
        return lines
    if key == "b":
        parts = [
            str(block.get("what_it_shows") or "").strip(),
            str(block.get("link_to_objective") or "").strip(),
            str(block.get("caveats") or "").strip(),
        ]
        return [p for p in parts if p]
    md = str(block.get("markdown") or "").strip()
    if md:
        cleaned = re.sub(r"^#+\s*", "", md, flags=re.MULTILINE).strip()
        return [cleaned[:800]] if cleaned else []
    return []


def _parse_table_rows(rows: list[str]) -> tuple[list[list[str]], bool]:
    """把 Markdown 表格行解析为二维文本，并判断是否存在表头。"""
    parsed: list[list[str]] = []
    sep_index: int | None = None
    for raw in rows:
        if _TABLE_SEP_RE.match(raw):
            if sep_index is None and parsed:
                sep_index = len(parsed)
            continue
        cells = [_strip_inline_md(c) for c in raw.strip().strip("|").split("|")]
        if any(cells):
            parsed.append(cells)
    if not parsed:
        return [], False
    ncols = max(len(r) for r in parsed)
    for row in parsed:
        while len(row) < ncols:
            row.append("")
    has_header = sep_index is not None and sep_index > 0
    return parsed, has_header


class ReportPDF:
    """fpdf2 封装：网页报告同款页眉、图卡片、E/C/B 色块。"""

    def __init__(self, *, title: str, summary: str = "", language: str | None = None,
                 manuscript_style: bool | None = None):
        from fpdf import FPDF

        regular, bold = _cjk_fonts()
        self.pdf = FPDF(format="A4", unit="mm")
        self.pdf.set_auto_page_break(auto=True, margin=16)
        self.pdf.set_margins(16, 16, 16)
        self.pdf.add_font(FONT_NAME, fname=str(regular), **_font_face_options(regular, self.pdf))
        if bold:
            self.pdf.add_font(FONT_NAME, style="B", fname=str(bold), **_font_face_options(bold, self.pdf))
        else:
            self.pdf.add_font(FONT_NAME, style="B", fname=str(regular), **_font_face_options(regular, self.pdf))
        from agent_c.report_language import resolve_report_language

        self.language, self.language_source = resolve_report_language(original_goal=title, language=language)
        if language is not None:
            from agent_c.report_language import normalize_language

            self.language = normalize_language(language) or self.language
        self.title = title or ("分析报告" if self.language == "zh" else "Analysis report")
        self.manuscript_style = (_is_reader_report_title(self.title) if manuscript_style is None else manuscript_style)
        self.summary = (summary or "").strip()
        self.warnings: list[str] = []
        self.pdf.header = self._header  # type: ignore[method-assign]
        self.pdf.footer = self._footer  # type: ignore[method-assign]
        self.pdf.add_page()
        self.pdf.set_font(FONT_NAME, size=10.5)
        self.pdf.set_text_color(*_TEXT)

    @property
    def usable(self) -> float:
        return self.pdf.w - self.pdf.l_margin - self.pdf.r_margin

    @property
    def page_cap(self) -> float:
        return self.pdf.h - self.pdf.t_margin - self.pdf.b_margin

    def _header(self) -> None:
        pdf = self.pdf
        first = pdf.page_no() == 1
        bar_h = 24 if first else 11
        pdf.set_fill_color(*(_WHITE if self.manuscript_style else _NAVY))
        pdf.rect(0, 0, pdf.w, bar_h, "F")
        pdf.set_fill_color(*(_BORDER if self.manuscript_style else _ACCENT))
        pdf.rect(0, bar_h - 1.1, pdf.w, 1.1, "F")
        pdf.set_fill_color(*(_WHITE if self.manuscript_style else _PAGE_BG))
        pdf.rect(0, bar_h, pdf.w, pdf.h - bar_h, "F")
        pdf.set_text_color(*(_TEXT if self.manuscript_style else (248, 250, 252)))
        if first:
            pdf.set_font(FONT_NAME, "B", 12 if self.manuscript_style else 13)
            pdf.set_xy(16, 5)
            brand = (("科学报告" if self.language == "zh" else "Scientific report") if self.manuscript_style else
                     ("MassAgent 分析报告" if self.language == "zh" else "MassAgent Analysis report"))
            pdf.cell(self.usable, 7, brand)
            subtitle = "" if self.manuscript_style else self.title if self.title and self.title not in {"分析报告", "Analysis report"} else ""
            if subtitle:
                pdf.set_font(FONT_NAME, "", 9.5)
                pdf.set_text_color(*_MUTED)
                pdf.set_xy(16, 13)
                pdf.cell(self.usable, 6, subtitle)
        else:
            pdf.set_font(FONT_NAME, "B", 9)
            pdf.set_xy(16, 2.5)
            title = self.title[:45] + ("…" if len(self.title) > 45 else "")
            pdf.cell(self.usable, 6, title if self.manuscript_style else f"MassAgent  ·  {self.title}")
        pdf.set_text_color(*_TEXT)
        pdf.set_y(bar_h + 8)

    def _footer(self) -> None:
        pdf = self.pdf
        pdf.set_y(-14)
        pdf.set_x(pdf.l_margin)
        pdf.set_draw_color(*_BORDER)
        pdf.set_line_width(0.2)
        pdf.line(16, pdf.h - 14, pdf.w - 16, pdf.h - 14)
        pdf.set_font(FONT_NAME, "", 8)
        pdf.set_text_color(*_MUTED)
        pdf.cell(0, 8, (f"MassAgent  ·  第 {pdf.page_no()} 页" if self.language == "zh"
                        else f"MassAgent  ·  Page {pdf.page_no()}"), align="C")
        pdf.set_text_color(*_TEXT)

    def _ensure(self, height: float) -> None:
        if height > self.page_cap:
            if self.pdf.will_page_break(6):
                self.pdf.add_page()
            return
        if self.pdf.will_page_break(height):
            self.pdf.add_page()

    def _font(self, *, bold: bool = False, size: float = 10.5) -> None:
        self.pdf.set_font(FONT_NAME, "B" if bold else "", size)

    def _remaining(self) -> float:
        return self.pdf.h - self.pdf.b_margin - self.pdf.get_y()

    def _text_height(
        self,
        text: str,
        width: float,
        line_h: float,
        *,
        bold: bool = False,
        size: float = 10.5,
    ) -> float:
        body = text or " "
        self._font(bold=bold, size=size)
        body = self._wrap_long_tokens(body, width, bold=bold, size=size)
        lines = self.pdf.multi_cell(width, line_h, body, dry_run=True, output="LINES")
        return max(line_h, line_h * len(lines))

    def _wrap_long_tokens(
        self,
        text: str,
        width: float,
        *,
        bold: bool = False,
        size: float = 10.5,
    ) -> str:
        """为超长 CJK 串或路径插入换行，避免横向溢出。"""
        if not text:
            return " "
        # multi_cell reserves its left/right cell margins inside the width.
        width = max(1.0, width - 2 * self.pdf.c_margin)
        self._font(bold=bold, size=size)
        out: list[str] = []
        for para in str(text).split("\n"):
            if not para:
                out.append("")
                continue
            cur = ""
            for token in re.findall(r"\s+|[A-Za-z0-9_./:=+\-]+|.", para):
                if not token:
                    continue
                if token.isspace():
                    if self.pdf.get_string_width(cur + token) <= width:
                        cur += token
                    else:
                        out.append(cur.rstrip())
                        cur = ""
                    continue
                if self.pdf.get_string_width(cur + token) <= width:
                    cur += token
                    continue
                if self.pdf.get_string_width(token) <= width:
                    if cur.strip():
                        out.append(cur.rstrip())
                    cur = token
                    continue
                # A long identifier can fill the remaining line; CJK characters
                # are separate tokens, so bullets and short Chinese fragments
                # are never pushed onto otherwise empty lines.
                buf = cur
                cur = ""
                for ch in token:
                    if buf and self.pdf.get_string_width(buf + ch) > width:
                        out.append(buf)
                        buf = ch
                    else:
                        buf += ch
                cur = buf
            if cur or not out:
                out.append(cur.rstrip())
        return "\n".join(out)

    def write_text(
        self,
        text: str,
        *,
        size: float = 10.5,
        bold: bool = False,
        line_h: float = 5.6,
        indent: float = 0,
        color: tuple[int, int, int] = _TEXT,
        after: float = 1.2,
    ) -> None:
        body = text or " "
        width = max(20.0, self.usable - indent)
        body = self._wrap_long_tokens(body, width, bold=bold, size=size)
        h = self._text_height(body, width, line_h, bold=bold, size=size)
        self._ensure(h + 1)
        self.pdf.set_text_color(*color)
        self._font(bold=bold, size=size)
        self.pdf.set_x(self.pdf.l_margin + indent)
        self.pdf.multi_cell(width, line_h, body, new_x="LMARGIN", new_y="NEXT")
        self.pdf.set_text_color(*_TEXT)
        if after:
            self.pdf.ln(after)

    def section_title(self, text: str, *, keep_next: float = 0) -> None:
        line_h = 7
        head_h = self._text_height(text, self.usable, line_h, bold=True, size=13)
        reserve = head_h + (keep_next if keep_next else 5.7)
        self._ensure(reserve + 3)
        self.pdf.ln(2)
        self.write_text(text, size=13, bold=True, line_h=line_h, after=0.6)
        y = self.pdf.get_y()
        self.pdf.set_draw_color(*_ACCENT)
        self.pdf.set_line_width(0.7)
        self.pdf.line(self.pdf.l_margin, y, self.pdf.l_margin + 22, y)
        self.pdf.ln(3)

    def heading(self, level: int, text: str, *, keep_next: float = 0) -> None:
        if level <= 1:
            size, line_h = 16, 8
        elif level == 2:
            self.section_title(text, keep_next=keep_next)
            return
        elif level == 3:
            size, line_h = 11.5, 6.4
        else:
            size, line_h = 10.5, 5.8
        head_h = self._text_height(text, self.usable, line_h, bold=True, size=size)
        reserve = head_h + (keep_next if keep_next else 5.7)
        self._ensure(reserve + 2)
        if level <= 1:
            self.write_text(text, size=size, bold=True, line_h=line_h, after=2)
        elif level == 3:
            self.write_text(text, size=size, bold=True, line_h=line_h, after=1.2)
        else:
            self.write_text(text, size=size, bold=True, line_h=line_h, color=_MUTED, after=1)

    def image_size(self, img_path: Path, *, max_w: float | None = None,
                   keep_with: float = 0.0) -> tuple[float, float]:
        """One geometry calculation for heading reservation and actual embedding."""
        from PIL import Image

        width = min(max_w or self.usable, self.usable, 178)
        with Image.open(img_path) as im:
            aspect = im.height / im.width
        # Header leaves y=19 on subsequent pages; reserve the entire caption.
        max_height = self.pdf.h - self.pdf.b_margin - 19 - keep_with - 8
        if max_height < 20:
            raise PdfExportError("Figure caption exceeds the available page; split the figure/caption")
        height = width * aspect
        if height > max_height:
            height = max(10, max_height)
            width = height / aspect
        return width, height

    def embed_image(
        self,
        img_path: Path,
        *,
        max_w: float | None = None,
        keep_with: float = 0.0,
    ) -> float:
        w_mm, h_mm = self.image_size(img_path, max_w=max_w, keep_with=keep_with)
        required = h_mm + keep_with + 8
        if required <= self.page_cap:
            self._ensure(required)
        else:
            self._ensure(h_mm + 8)

        x = self.pdf.l_margin + max(0, (self.usable - w_mm) / 2)
        y = self.pdf.get_y()
        self.pdf.set_draw_color(*_BORDER)
        self.pdf.set_line_width(0.25)
        self.pdf.set_fill_color(*_WHITE)
        self.pdf.rect(x - 1.2, y - 1.2, w_mm + 2.4, h_mm + 2.4, style="DF")
        try:
            self.pdf.image(str(img_path), x=x, y=y, w=w_mm, h=h_mm)
        except Exception as exc:
            message = f"图无法嵌入: {img_path.name} ({exc})"
            self._warn(message)
            self.write_text(f"[{message}]", size=9, color=_MUTED)
            return self.pdf.get_y()
        self.pdf.set_y(y + h_mm + 4)
        return h_mm

    def _warn(self, message: str) -> None:
        self.warnings.append(message)

    def summary_banner(self) -> None:
        if not self.summary:
            return
        self._module_block(
            "",
            [self.summary],
            bar=_ACCENT,
            fill=_SUMMARY_BG,
            bullets=False,
            size=9.5,
            line_h=5.2,
        )

    def _module_block(
        self,
        title: str,
        lines: list[str],
        *,
        bar: tuple[int, int, int],
        fill: tuple[int, int, int],
        bullets: bool = True,
        size: float = 9.0,
        line_h: float = 5.1,
        pad: float = 6.0,
    ) -> None:
        """绘制色块；超出一页时按页切块，避免超大矩形或空白页。"""
        if not lines:
            return
        width = self.usable
        inner_w = width - pad * 2
        prepared: list[str] = []
        for line in lines:
            body = ("• " if bullets else "") + (line or "")
            wrapped = self._wrap_long_tokens(body, inner_w, size=size)
            prepared.extend(wrapped.split("\n"))
        first = True
        while prepared:
            has_title = bool(title) and first
            start_off = 7.0 if has_title else 3.2
            if self._remaining() < start_off + line_h + 2:
                self.pdf.add_page()
            available = self._remaining() - 2.4
            max_lines = int(max(1.0, (available - start_off) // line_h))
            chunk = prepared[:max_lines]
            prepared = prepared[max_lines:]
            used = start_off + line_h * len(chunk) + 1.2
            x, y = self.pdf.l_margin, self.pdf.get_y()
            if used > self.page_cap:
                used = self.page_cap
            self.pdf.set_fill_color(*fill)
            self.pdf.set_draw_color(*_BORDER)
            self.pdf.set_line_width(0.2)
            self.pdf.rect(x, y, width, used, style="DF")
            self.pdf.set_fill_color(*bar)
            self.pdf.rect(x, y, 1.8, used, style="F")
            if has_title:
                self.pdf.set_xy(x + pad, y + 1.8)
                self._font(bold=True, size=8)
                self.pdf.set_text_color(*_MUTED)
                self.pdf.cell(inner_w, 5, title)
                self.pdf.set_text_color(*_TEXT)
            self.pdf.set_xy(x + pad, y + start_off)
            self._font(size=size)
            for body in chunk:
                self.pdf.set_x(x + pad)
                self.pdf.multi_cell(inner_w, line_h, body or " ", new_x="LMARGIN", new_y="NEXT")
            self.pdf.set_y(y + used + 2.4)
            first = False
        self.pdf.set_text_color(*_TEXT)

    def figure_card(
        self,
        card: dict[str, Any],
        *,
        md_dir: Path,
        results_dir: Path,
        caption_override: str | None = None,
        image_rel: str | None = None,
    ) -> bool:
        fid = str(card.get("figure_id") or "Figure").strip() or "Figure"
        plot_type = str(card.get("plot_type") or "").strip()
        caption = _strip_inline_md(caption_override or str(card.get("caption") or ""))
        rel = str(image_rel or card.get("rel") or "").strip()
        lead, fields, notes = _split_caption(caption)
        lead_h = self._text_height(lead, self.usable, 5.2, size=9.5) if lead else 0.0

        self._ensure(14)
        self.pdf.ln(1)
        self.write_text(fid, size=12, bold=True, line_h=6.2, after=0.2)
        if plot_type:
            self.write_text(plot_type, size=8.5, color=_MUTED, line_h=4.6, after=2)

        img_path = resolve_report_image_path(rel, md_dir=md_dir, results_dir=results_dir) if rel else None
        if img_path:
            self.embed_image(img_path, max_w=self.usable - 2, keep_with=lead_h + 2)
        else:
            label = rel or fid
            self._warn(f"缺图: {label}")
            self.write_text(f"[缺图: {label}]", size=9, color=_MUTED)
        if lead:
            self.write_text(lead, size=9.5, line_h=5.2, after=1.2)
        if fields:
            field_lines = [f"{key}：{val}" for key, val in fields if val]
            if field_lines:
                self._module_block("图注", field_lines, bar=_MUTED, fill=_WHITE, bullets=False)
        if notes:
            self.write_text(" ".join(notes), size=8.5, color=_MUTED, line_h=5.0, after=2)
        elif caption and not lead and not fields:
            self.write_text(caption, size=9.5, line_h=5.2, after=2)

        blocks = card.get("blocks") or {}
        for key in ("e", "c", "b"):
            block = blocks.get(key) or {}
            lines = _ecb_lines(key, block)
            if not lines:
                continue
            style = _ECB_STYLE[key]
            title = str(block.get("title") or key)
            use_bullets = key != "b"
            self._module_block(title, lines, bar=style["bar"], fill=style["fill"], bullets=use_bullets)
        self.pdf.ln(2)
        return True

    def _next_caption_line(self, lines: list[str], start: int) -> tuple[int, str] | None:
        j = start
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j >= len(lines):
            return None
        nxt = lines[j].strip()
        if nxt.startswith(("#", "|", "-", "*", ">", "!", "`", "```")):
            return None
        h = self._text_height(nxt, self.usable, 5.2, size=10.5)
        if h <= 3 * 5.2 + 0.2:
            return j, nxt
        return None

    def _next_caption_height(self, lines: list[str], start: int) -> float:
        hit = self._next_caption_line(lines, start)
        if hit is None:
            return 0.0
        _index, text = hit
        return self._text_height(text, self.usable, 5.2, size=10.5) + 2

    def _heading_keep_height(self, lines: list[str], start: int) -> float:
        j = start
        while j < len(lines) and not lines[j].strip():
            j += 1
        if j >= len(lines):
            return 0.0
        nxt = lines[j].strip()
        if nxt.startswith(("#", "|", "!", "`", "```")) or nxt in {"---", "***", "___"}:
            return 0.0
        h = self._text_height(nxt, self.usable, 5.7, size=10.5)
        return min(h, 2 * 5.7 + 0.5)

    def _match_card(
        self,
        cards: list[dict[str, Any]],
        rel: str,
        alt: str,
    ) -> dict[str, Any] | None:
        rel_norm = rel.replace("\\", "/").lstrip("/")
        name = Path(rel.split("?", 1)[0]).name
        name_key = _norm_key(name)
        alt_key = _norm_key(alt)
        for card in cards:
            card_rel = str(card.get("rel") or "").strip()
            card_norm = card_rel.replace("\\", "/").lstrip("/")
            card_name = Path(card_rel.split("?", 1)[0]).name if card_rel else ""
            if card_rel and (card_rel == rel or card_norm == rel_norm or (card_name and card_name == name)):
                return card
            fid = str(card.get("figure_id") or "").strip()
            fid_key = _norm_key(fid)
            if not fid_key:
                continue
            if fid_key in alt_key or fid_key in name_key:
                return card
        return None

    def _draw_table(self, header: list[list[str]], rows: list[list[str]]) -> None:
        params: dict[str, Any] = {}
        try:
            signature = inspect.signature(self.pdf.table)
            names = signature.parameters
        except (TypeError, ValueError):
            names = {}
        if "width" in names:
            params["width"] = self.usable
        if "line_height" in names:
            params["line_height"] = _TABLE_LINE_H
        if "text_align" in names:
            params["text_align"] = "LEFT"
        if "num_heading_rows" in names:
            params["num_heading_rows"] = 1 if header else 0
        elif "first_row_as_headings" in names:
            params["first_row_as_headings"] = bool(header)
        if header and "repeat_headings" in names:
            params["repeat_headings"] = 1
        try:
            # fpdf tables inherit drawing state. Section accent bars must not
            # become table-body fills when a new table follows a heading.
            self.pdf.set_fill_color(255, 255, 255)
            self.pdf.set_draw_color(*_BORDER)
            self.pdf.set_text_color(*_TEXT)
            self._font(size=8.5)
            with self.pdf.table(**params) as table:
                for row in header + rows:
                    trow = table.row()
                    for cell in row:
                        trow.cell(cell or " ")
            self.pdf.ln(2)
        except Exception as exc:
            raise PdfTableError(f"表格渲染失败（{len(header) + len(rows)} 行）: {exc}") from exc

    def _render_table(self, raw_rows: list[str]) -> None:
        parsed, has_header = _parse_table_rows(raw_rows)
        if not parsed:
            return
        ncols = max(len(row) for row in parsed)
        col_w = self.usable / max(1, ncols)
        self._font(size=8.5)
        wrapped: list[list[str]] = []
        for row in parsed:
            wrapped.append(
                [self._wrap_long_tokens(cell or " ", max(4.0, col_w - 2), size=8.5) for cell in row]
            )
        header = wrapped[:1] if has_header else []
        body = wrapped[1:] if has_header else wrapped
        if not body:
            self._draw_table(header, [])
            return

        def row_height(row: list[str]) -> float:
            lines = 1
            for cell in row:
                measured = self.pdf.multi_cell(
                    max(4.0, col_w - 2),
                    _TABLE_LINE_H,
                    cell or " ",
                    dry_run=True,
                    output="LINES",
                )
                lines = max(lines, len(measured))
            return _TABLE_LINE_H * lines + 1.6

        header_h = sum(row_height(row) for row in header)
        while body:
            available = self._remaining() - 2
            take: list[list[str]] = []
            used = header_h
            for row in body:
                h = row_height(row)
                if used + h > available:
                    break
                take.append(row)
                used += h
            if not take:
                self.pdf.add_page()
                available = self._remaining() - 2
                used = header_h
                for row in body:
                    h = row_height(row)
                    if used + h > available:
                        break
                    take.append(row)
                    used += h
                if not take:
                    take = [body[0]]
            self._draw_table(header, take)
            body = body[len(take):]

    def markdown(
        self,
        markdown: str,
        *,
        md_dir: Path,
        results_dir: Path,
        figure_cards: list[dict[str, Any]] | None = None,
        image_layouts: dict[str, dict] | None = None,
    ) -> None:
        lines = (markdown or "").splitlines()
        cards = list(figure_cards or [])
        image_layouts = image_layouts or {}
        table_buf: list[str] = []
        i = 0

        def flush_table() -> None:
            rows = list(table_buf)
            table_buf.clear()
            if rows:
                self._render_table(rows)

        while i < len(lines):
            line = lines[i].rstrip()
            if line.strip().startswith("|"):
                table_buf.append(line)
                i += 1
                continue
            if table_buf:
                flush_table()

            if not line.strip():
                self.pdf.ln(1.6)
                i += 1
                continue

            img = _IMG_RE.search(line)
            if img:
                alt = img.group(1).strip()
                rel = img.group(2).strip()
                card = self._match_card(cards, rel, alt)
                if card is not None:
                    cards.remove(card)
                    caption_hit = self._next_caption_line(lines, i + 1)
                    override = _strip_inline_md(caption_hit[1]) if caption_hit else None
                    self.figure_card(
                        card,
                        md_dir=md_dir,
                        results_dir=results_dir,
                        caption_override=override,
                        image_rel=rel,
                    )
                    i = (caption_hit[0] + 1) if caption_hit else i + 1
                    continue
                img_path = resolve_report_image_path(rel, md_dir=md_dir, results_dir=results_dir)
                if img_path:
                    keep = self._next_caption_height(lines, i + 1)
                    spec = image_layouts.get(rel) or {}
                    self.embed_image(img_path, max_w=spec.get("width_mm"), keep_with=keep)
                else:
                    self._warn(f"缺图: {rel}")
                    self.write_text(f"[缺图: {rel}]", size=9, color=_MUTED)
                i += 1
                continue

            heading = _HEADING_RE.match(line.strip())
            if heading:
                keep = self._heading_keep_height(lines, i + 1)
                next_index = i + 1
                while next_index < len(lines) and not lines[next_index].strip():
                    next_index += 1
                next_image = _IMG_RE.search(lines[next_index]) if next_index < len(lines) else None
                if next_image:
                    path = resolve_report_image_path(next_image.group(2), md_dir=md_dir, results_dir=results_dir)
                    if path:
                        spec = image_layouts.get(next_image.group(2).strip()) or {}
                        _, image_h = self.image_size(
                            path, max_w=spec.get("width_mm"),
                            keep_with=self._next_caption_height(lines, next_index + 1))
                        # Move an image-section heading with its image, rather
                        # than stranding it after the last row of a long table.
                        heading_h = self._text_height(_strip_inline_md(heading.group(2)), self.usable, 7,
                                                      bold=True, size=13)
                        reserve = heading_h + image_h + self._next_caption_height(lines, next_index + 1) + 16
                        if reserve <= self.page_cap:
                            self._ensure(reserve)
                self.heading(len(heading.group(1)), _strip_inline_md(heading.group(2)), keep_next=keep)
                i += 1
                continue

            stripped = line.strip()
            if stripped in {"---", "***", "___"}:
                self._ensure(6)
                y = self.pdf.get_y() + 2
                self.pdf.set_draw_color(*_BORDER)
                self.pdf.line(self.pdf.l_margin, y, self.pdf.l_margin + self.usable, y)
                self.pdf.ln(5)
                i += 1
                continue
            if stripped.startswith(">"):
                quote = _strip_inline_md(stripped.lstrip(">").strip())
                self._module_block("", [quote], bar=_ACCENT, fill=_SOFT, bullets=False)
                i += 1
                continue
            if _LIST_RE.match(stripped):
                body = _LIST_RE.sub("", stripped)
                self.write_text("•  " + _strip_inline_md(body), size=10.5, line_h=5.5, indent=3)
                i += 1
                continue
            if _OL_RE.match(stripped):
                self.write_text(_strip_inline_md(stripped), size=10.5, line_h=5.5, indent=3)
                i += 1
                continue
            self.write_text(_strip_inline_md(stripped), size=10.5, line_h=5.7)
            i += 1

        if table_buf:
            flush_table()
        from web_frontend.backend.agent_c.lx_preserved_features import should_draw_separate_figure_cards

        if cards and should_draw_separate_figure_cards(markdown):
            self.section_title("图表解读")
            for card in cards:
                self.figure_card(card, md_dir=md_dir, results_dir=results_dir)

    def output(self, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        self.pdf.output(str(dest))
        return dest


def markdown_file_to_pdf(
    md_path: str | Path,
    pdf_path: str | Path | None = None,
    *,
    results_dir: str | Path | None = None,
    language: str | None = None,
) -> Path:
    src = Path(md_path)
    dest = Path(pdf_path) if pdf_path else src.with_suffix(".pdf")
    text = src.read_text(encoding="utf-8")
    root = Path(results_dir).resolve() if results_dir else _infer_results_dir(src)
    if src.name == "final_report.md":
        try:
            model = json.loads((src.parent / "report_model.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            model = None
        if isinstance(model, dict) and str(model.get("schema_version", "")).startswith("c-manuscript-report/"):
            layouts = {u["image"]: u for u in (model.get("figure_layout") or {}).get("units", [])
                       if isinstance(u, dict) and u.get("image")}
            return markdown_to_pdf(text, dest, resource_dir=src.parent, results_dir=root,
                                   language=language or model.get("language"), use_sidecars=False,
                                   manuscript_style=True, image_layouts=layouts)
    return markdown_to_pdf(text, dest, resource_dir=src.parent, results_dir=root, language=language)


def markdown_to_pdf(
    markdown: str,
    pdf_path: str | Path,
    *,
    resource_dir: str | Path,
    results_dir: str | Path | None = None,
    use_sidecars: bool = True,
    language: str | None = None,
    manuscript_style: bool | None = None,
    image_layouts: dict[str, dict] | None = None,
) -> Path:
    dest = Path(pdf_path)
    md_dir = Path(resource_dir).resolve()
    root = Path(results_dir).resolve() if results_dir else _infer_results_dir(md_dir / "final_report.md")
    title = _first_heading(markdown)
    cards: list[dict[str, Any]] = []
    insights: dict[str, Any] = {}
    if use_sidecars and not _is_reader_report_title(title):
        cards, insights = _load_sidecars(md_dir, markdown)
    summary = str(insights.get("summary") or "").strip()

    options = {} if manuscript_style is None else {"manuscript_style": manuscript_style}
    report = ReportPDF(title=title, summary=summary, language=language, **options)
    if summary:
        report.summary_banner()
    layout_options = {"image_layouts": image_layouts} if image_layouts else {}
    report.markdown(markdown, md_dir=md_dir, results_dir=root, figure_cards=cards, **layout_options)
    if report.warnings:
        raise PdfExportError("PDF 导出存在未完成项：" + "；".join(report.warnings))
    return report.output(dest)


def report_model_to_pdf(
    model: Any,
    pdf_path: str | Path | None = None,
    *,
    resource_dir: str | Path | None = None,
    results_dir: str | Path | None = None,
    markdown: str | None = None,
) -> Path:
    """由报告模型或已定稿的 Markdown 渲染 PDF，不读取磁盘 sidecar。"""
    from agent_c.report_model import render_report_markdown

    markdown = markdown if markdown is not None else render_report_markdown(model)
    if pdf_path is None:
        candidate = getattr(model, "pdf_path", None)
        if candidate is None and isinstance(model, dict):
            candidate = model.get("pdf_path")
        if not candidate:
            raise ValueError("report_model_to_pdf 需要 pdf_path 或 model.pdf_path")
        pdf_path = candidate
    root = Path(results_dir).resolve() if results_dir else Path.cwd()
    md_dir = Path(resource_dir).resolve() if resource_dir else root / "agent_c_output"
    return markdown_to_pdf(
        markdown,
        pdf_path,
        resource_dir=md_dir,
        results_dir=root,
        use_sidecars=False,
        image_layouts={u["image"]: u for u in (model.get("figure_layout") or {}).get("units", [])}
        if isinstance(model, dict) else None,
        language=model.get("language") if isinstance(model, dict) else getattr(model, "language", None),
        manuscript_style=True if isinstance(model, dict)
        and str(model.get("schema_version") or "").startswith("c-manuscript-report/") else None,
    )


__all__ = [
    "PdfExportError",
    "PdfTableError",
    "ReportPDF",
    "markdown_file_to_pdf",
    "markdown_to_pdf",
    "report_model_to_pdf",
    "resolve_report_image_path",
]
