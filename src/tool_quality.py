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

    def ratio(name, numerator, total, values, method):
        valid = 0 <= numerator <= total
        values["fraction"] = numerator / total if valid and total else None
        fact(name, values, "fraction", method)
        if not valid:
            facts[name].update(status="invalid", reason=f"计数不一致 {numerator}/{total}")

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
        ratio("ms2_pairing_rate", matched, total,
              {"matched_features": matched, "total_features": total},
              "read feature/MS2 association numerator and denominator")
    filling = re.search(r"Gap-filling: (\d+)/(\d+) peaks filled", text)
    if filling:
        filled, total = map(int, filling.groups())
        ratio("gap_filling", filled, total,
              {"filled_peaks": filled, "total_peaks": total},
              "read filled chromatographic peaks; not imputed matrix cells")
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


def collect_quality_summary(path, metrics, warnings):
    """单来源保持原结构，同一指标有多个来源时逐份保存。"""
    for name, fact in read_quality_summary(path).items():
        if fact["status"] == "invalid":
            warnings.append(f"{path} {name}: {fact['reason']}")
        if name not in metrics:
            metrics[name] = fact
            continue
        previous = metrics[name]
        if not isinstance(previous, dict) or previous.get("status") != "multiple_sources":
            previous = {"status": "multiple_sources", "observations": [previous]}
            metrics[name] = previous
        previous["observations"].append(fact)
