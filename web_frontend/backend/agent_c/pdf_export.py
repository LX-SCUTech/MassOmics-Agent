"""Web PDF 导出适配层：实现已迁至通用 ``agent_c.pdf_export``。"""
from __future__ import annotations

from agent_c.pdf_export import (
    FONT_NAME as FONT_NAME,
    PdfExportError as PdfExportError,
    PdfTableError as PdfTableError,
    ReportPDF as ReportPDF,
    _cjk_fonts as _cjk_fonts,
    _ecb_lines as _ecb_lines,
    _filter_current_cards as _filter_current_cards,
    _first_heading as _first_heading,
    _load_sidecars as _load_sidecars,
    _parse_table_rows as _parse_table_rows,
    _split_caption as _split_caption,
    _strip_inline_md as _strip_inline_md,
    markdown_file_to_pdf as markdown_file_to_pdf,
    markdown_to_pdf as markdown_to_pdf,
    report_model_to_pdf as report_model_to_pdf,
    resolve_report_image_path as resolve_report_image_path,
)

__all__ = [
    "FONT_NAME",
    "PdfExportError",
    "PdfTableError",
    "ReportPDF",
    "markdown_file_to_pdf",
    "markdown_to_pdf",
    "report_model_to_pdf",
    "resolve_report_image_path",
]
