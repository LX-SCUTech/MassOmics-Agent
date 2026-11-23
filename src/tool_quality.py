"""Read measured tool summaries without choosing a method or a QC cutoff."""
from __future__ import annotations

import re
from pathlib import Path


def read_quality_summary(path: str | Path) -> dict:
    path = Path(path)
    text = path.read_text(encoding="utf-8", errors="replace")
    facts = {}

    def fact(name, value, unit, method):
        facts[name] = {"status": "observed", "value": value, "source": str(path),
                       "unit": unit, "method": method, "scope": "this tool execution"}

    number = r"([0-9]+(?:\.[0-9]+)?)"
    width = re.search(r"Peak width .*?quantiles:.*?50%=" + number, text)
    if width:
        fact("peak_width", float(width[1]), "seconds", "read median detected peak width")
    drift = re.search(r"RT correction: median abs shift = " + number + r"s, max = " + number, text)
    if drift:
        fact("rt_drift", {"median_abs_shift": float(drift[1]), "max_abs_shift": float(drift[2])},
             "seconds", "read applied RT correction, not residual alignment error")
    paired = re.search(r"Features with matched MS2: (\d+) / (\d+)", text)
    if paired:
        matched, total = map(int, paired.groups())
        fact("ms2_pairing_rate", {"matched_features": matched, "total_features": total,
                                  "fraction": matched / total if total else None},
             "fraction", "read feature/MS2 association numerator and denominator")
    filling = re.search(r"Gap-filling: (\d+)/(\d+) peaks filled", text)
    if filling:
        filled, total = map(int, filling.groups())
        fact("gap_filling", {"filled_peaks": filled, "total_peaks": total,
                             "fraction": filled / total if total else None},
             "fraction", "read filled chromatographic peaks; not imputed matrix cells")
    rows = []
    for match in re.finditer(r"^\s+(.+?): peaks=(\d+)(?: median_width=" + number + r"s)?", text, re.M):
        rows.append({"file": match[1], "detected_peaks": int(match[2]),
                     "median_width_seconds": float(match[3]) if match[3] else None})
    if rows:
        fact("per_file_peak_detection", rows, "peaks and seconds", "read per-file detected peak statistics")
    warnings = [line.strip() for line in text.splitlines() if line.strip().startswith("WARNING:")]
    if warnings:
        fact("tool_quality_warnings", warnings, "messages", "read explicit tool warnings")
    return facts
