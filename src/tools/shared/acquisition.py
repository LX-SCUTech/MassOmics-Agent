"""采集时间、样本身份和实际进样顺序的共享处理。"""

import re
from datetime import datetime, timedelta

from src.measurement_provenance import normalize_sample_id

_ISO_TIMESTAMP = re.compile(
    r"^(?P<y>\d{4})-(?P<mo>\d{2})-(?P<d>\d{2})[T ]"
    r"(?P<h>\d{2}):(?P<mi>\d{2}):(?P<s>\d{2})(?P<frac>\.\d+)?"
    r"(?P<tz>Z|[+-]\d{2}:?\d{2})?$"
)


def parse_acquisition_timestamp(value):
    """解析 mzML run.startTimeStamp，时区缺失或无效时不推断顺序。"""
    text = "" if value is None else str(value).strip()
    result = {"timestamp_utc": None, "utc_offset_minutes": None,
              "timezone_status": "unparsed", "timestamp_raw": text or None,
              "_sort_key": None}
    if not text:
        return {**result, "timezone_status": "missing"}
    match = _ISO_TIMESTAMP.fullmatch(text)
    if not match:
        return result
    fraction = match.group("frac")
    microsecond = int(fraction[1:][:6].ljust(6, "0")) if fraction else 0
    try:
        base = datetime(int(match.group("y")), int(match.group("mo")), int(match.group("d")),
                        int(match.group("h")), int(match.group("mi")), int(match.group("s")),
                        microsecond)
    except ValueError:
        return result
    zone = match.group("tz")
    if zone is None:
        return {**result, "timezone_status": "timezone_unknown", "timestamp_raw": text}
    if zone.upper() == "Z":
        offset = 0
    else:
        digits = zone[1:].replace(":", "")
        hours, minutes = int(digits[:2]), int(digits[2:])
        if minutes >= 60 or hours > 14 or (hours == 14 and minutes):
            return result
        offset = (1 if zone[0] == "+" else -1) * (hours * 60 + minutes)
    try:
        utc = base - timedelta(minutes=offset)
    except OverflowError:
        return result
    return {"timestamp_utc": utc.isoformat(timespec="microseconds") + "Z",
            "utc_offset_minutes": offset, "timezone_status": "explicit",
            "timestamp_raw": text, "_sort_key": (utc, text)}


def acquisition_sample_facts(entries):
    """保留范围内全部样本，只有每个样本时间明确时才确认全序。"""
    records = []
    for source, raw in entries or []:
        info = parse_acquisition_timestamp(raw)
        records.append({"sample_id": normalize_sample_id(source), "source": str(source),
                        "timestamp_raw": info["timestamp_raw"],
                        "timestamp_utc": info["timestamp_utc"],
                        "utc_offset_minutes": info["utc_offset_minutes"],
                        "timezone_status": info["timezone_status"],
                        "_sort_key": info["_sort_key"]})
    if not records:
        return {"status": "unavailable", "method": "mzML run.startTimeStamp + file-name sample binding",
                "samples": [], "order_source": None, "order_conflicts": [],
                "reason": "no acquisition files in declared scope",
                "note": "acquisition order is never inferred from file names; batch/group untouched"}
    conflicts = []
    counts = {}
    for record in records:
        counts[record["sample_id"]] = counts.get(record["sample_id"], 0) + 1
    for sample, count in counts.items():
        if count > 1:
            conflicts.append({"type": "duplicate_sample_binding", "sample_id": sample, "count": count})
    timestamps = {}
    for record in records:
        if record["timestamp_utc"]:
            timestamps.setdefault(record["timestamp_utc"], []).append(record["sample_id"])
    for timestamp, samples in timestamps.items():
        if len(samples) > 1:
            conflicts.append({"type": "duplicate_timestamp", "timestamp_utc": timestamp,
                              "sample_ids": sorted(samples)})
    for record in records:
        if record["timezone_status"] != "explicit":
            conflicts.append({"type": "timestamp_status", "sample_id": record["sample_id"],
                              "status": record["timezone_status"]})
    ordered = not conflicts and all(record["_sort_key"] is not None for record in records)
    if ordered:
        for index, record in enumerate(sorted(records, key=lambda item: item["_sort_key"]), 1):
            record["acquisition_order"] = index
            record["order_status"] = "observed_from_timestamp"
            record["reason"] = ""
    else:
        for record in records:
            record["acquisition_order"] = None
            record["order_status"] = record["timezone_status"] if record["timezone_status"] != "explicit" else "unavailable_conflicting_evidence"
            reason = {"missing": "acquisition timestamp absent",
                      "unparsed": "invalid acquisition timestamp",
                      "timezone_unknown": "explicit timezone required for acquisition order"}
            record["reason"] = reason.get(record["timezone_status"],
                                          "duplicate sample or timestamp prevents a unique order")
    for record in records:
        record.pop("_sort_key")
    return {"status": "observed" if ordered else "partial",
            "method": "mzML run.startTimeStamp + file-name sample binding", "samples": records,
            "order_source": "explicit acquisition timestamp" if ordered else None,
            "order_conflicts": conflicts,
            "reason": "" if ordered else "order not uniquely derivable; see order_conflicts",
            "note": "batch/subject/replicate types are not inferred from timestamps or file names"}
