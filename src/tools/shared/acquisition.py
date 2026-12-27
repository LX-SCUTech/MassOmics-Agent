"""采集时间、样本身份和实际进样顺序的共享处理。"""

import re
from pathlib import Path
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


def acquisition_column(columns, kind, requested=None):
    """Recognize declared order/batch labels. Bare 'order' needs explicit selection."""
    keys = {"order": {"injectionorder", "runorder", "sequence", "acquisitionorder", "injectionsequence", "进样序", "进样顺序"},
            "batch": {"batch", "batchid", "批次"}}[kind]
    if requested is not None:
        return [c for c in columns if str(c).strip().casefold() == requested.strip().casefold()]
    return [c for c in columns if re.sub(r"[-_\s]", "", str(c).casefold()) in keys]


def metadata_series(frame, samples, kind, requested=None, *, partial_batch=False):
    """Use only the participants, with sample identity as index. Never repair invalid values."""
    import math
    import pandas as pd

    columns = acquisition_column(frame.columns, kind, requested)
    if not columns:
        if requested is not None:
            raise ValueError(f"{kind} 列 {requested!r} 不存在于 metadata")
        return None, {}
    if requested is not None:
        columns = list(dict.fromkeys([*columns, *acquisition_column(frame.columns, kind)]))
    if not frame.index.is_unique or len(set(samples)) != len(samples):
        raise ValueError("样本身份重复")
    series = []
    for column in columns:
        values = {}
        for sample in samples:
            value = frame.at[sample, column] if sample in frame.index else None
            if pd.isna(value) or not str(value).strip():
                if kind == "batch" and partial_batch and sample in frame.index:
                    continue
                raise ValueError(f"{column} 缺失样本 {sample} 的进样序或批次标签")
            if kind == "order":
                try:
                    number = float(value)
                    if not math.isfinite(number):
                        raise ValueError
                except (TypeError, ValueError):
                    raise ValueError(f"进样序非有限或无效 {column} / {sample}") from None
                values[sample] = number
            else:
                values[sample] = str(value).strip()
        series.append(values)
    if any(item != series[0] for item in series[1:]):
        raise ValueError(f"候选列 {columns} 的值不一致")
    if kind == "order" and len(set(series[0].values())) != len(samples):
        raise ValueError("进样序存在重复值")
    return columns[0], series[0]


def observed_order(source, samples):
    """Recompute the full timestamp order including blanks before selecting participants."""
    import csv
    from src.measurement_provenance import ACQUISITION_FILE, PROVENANCE_DIR
    if not source:
        return {}
    root = Path(source)
    root = root if root.is_dir() else root.parent
    path = root / PROVENANCE_DIR / ACQUISITION_FILE
    if not path.is_file():
        return {}
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("采集记录超出当前输入目录")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    facts = acquisition_sample_facts((r.get("source", ""), r.get("timestamp_raw")) for r in rows)
    if facts["status"] != "observed":
        return {}
    positions = {}
    for row, verified in zip(rows, facts["samples"]):
        if any(row.get(key) != str(verified[key]) for key in
               ("sample_id", "timestamp_utc", "order_status", "acquisition_order")):
            raise ValueError("采集记录与时间戳或样本身份冲突")
        positions[row["sample_id"]] = verified["acquisition_order"]
    if not set(samples).issubset(positions):
        raise ValueError("采集记录未覆盖当前全部非空白样本")
    return {s: positions[s] for s in samples}


def resolve_order(frame, samples, *, source=None, requested=None, timestamps=None):
    """Preserve explicit spacing. Relative order concerns only the observed acquisition scope."""
    column, declared = metadata_series(frame, samples, "order", requested)
    observed = observed_order(source, samples) if timestamps is None else timestamps
    if observed:
        import math
        if not set(samples).issubset(observed):
            raise ValueError("采集记录未覆盖当前全部非空白样本")
        observed = {s: observed[s] for s in samples}
        if len(set(observed.values())) != len(samples) or not all(
                isinstance(v, (int, float)) and math.isfinite(v) for v in observed.values()):
            raise ValueError("采集记录存在重复或无效顺序")
    if declared and observed and sorted(declared, key=declared.get) != sorted(observed, key=observed.get):
        raise ValueError("metadata 进样序与采集时间顺序冲突")
    if declared:
        return column, declared, "metadata"
    if observed:
        return None, observed, "relative_order_from_timestamp"
    return None, {}, "unavailable"


METHOD_REQUIREMENTS = {
    "pre_statistics_qc_pipeline": "Single batch (complete labels or scoped user declaration), >=3 QC spanning nonblank samples. Order may become verifiable from acquisition timestamps after RAW conversion. Evaluate held-out QC.",
    "pre_statistics_general_pipeline": "No drift or batch correction. Use only when acceptable for the objective.",
    "pre_statistics_batch_pipeline": "Explicit batch labels and supported multiplicative effect with evidence.",
}


def qc_applicability(profile):
    """A pending observation is not evidence of impossibility."""
    roles = (profile.get("sample_roles") or {}).get("value") or {}
    if not isinstance(roles, dict) or not roles or any(v not in {"sample", "qc", "blank"} for v in roles.values()):
        return {"status": "pending", "note": "需核对样本角色"}
    scope = [k for k, v in roles.items() if v != "blank"]
    qc = [k for k in scope if roles[k] == "qc"]
    if len(qc) < 3:
        return {"status": "ineligible", "note": "已确认的 QC 不足 3 个"}
    batch = (profile.get("batches") or {}).get("value") or {}
    if len({batch[s] for s in scope if batch.get(s)}) > 1:
        return {"status": "ineligible", "note": "已确认多个批次，不能跨批拟合"}
    order = (profile.get("injection_order") or {}).get("value") or {}
    acquisition = profile.get("acquisition_samples") or {}
    for key in ("injection_order", "batches"):
        field = profile.get(key) or {}
        if field.get("status") == "conflict":
            return {"status": "pending", "note": field.get("reason") or "进样序或批次记录冲突"}
    if acquisition.get("status") == "observed":
        import pandas as pd
        rows = acquisition.get("samples", [])
        times = {row["sample_id"]: row["acquisition_order"] for row in rows}
        if not times or len(times) != len(rows):
            return {"status": "pending", "note": "采集样本身份缺失或重复"}
        try:
            frame = pd.DataFrame({"RunOrder": order}) if order else pd.DataFrame(index=scope)
            _, order, _ = resolve_order(frame, scope, timestamps=times)
        except ValueError as exc:
            return {"status": "pending", "note": str(exc)}
    if not all(s in order for s in scope):
        return {"status": "pending", "note": "转换后核对可靠进样序。目标允许不校正时可保留 choice 候选"}
    import math
    try:
        positions = [float(order[s]) for s in scope]
    except (TypeError, ValueError):
        positions = []
    if len(set(positions)) != len(scope) or not all(math.isfinite(v) for v in positions):
        return {"status": "pending", "note": "进样序重复或无效，需核查原始记录"}
    ordered = sorted(scope, key=lambda s: float(order[s]))
    if ordered[0] not in qc or ordered[-1] not in qc:
        return {"status": "ineligible", "note": "QC 未覆盖非空白样本首尾"}
    if not all(batch.get(s) for s in scope) and not valid_batch_proof(
            profile.get("single_batch_declaration"), profile["sample_roles"].get("source"),
            dataset=profile.get("dataset_path")):
        return {"status": "pending", "missing": "single_batch", "note": "缺少已核验的单批证据，不能从采集时间推断批次"}
    return {"status": "ready", "note": "仍需评价实际校正效果"}


_SINGLE_BATCH = re.compile(
    r"(?:(?:本次|当前|本)(?:数据集|实验|分析)(?:的)?(?:全部|所有)?(?:样本|文件|进样)?"
    r"|(?:所有|全部)样本)(?:均|都)?(?:属于|为|是|在|来自)(?:同一|一个|单一|单)(?:采集|分析|进样)?批次(?:采集|完成)?"
    r"|all samples (?:in this dataset )?(?:were (?:acquired|run) in|are from) (?:a single|one|the same) (?:acquisition )?batch",
    re.IGNORECASE,
)


def _batch_statement(text):
    # Reject ambiguous or qualified assertions, including multiple batch clauses.
    clauses = [part.strip() for part in re.split(r"[。.!！?？；;\n]", text)
               if re.search(r"批次|分批|多批|batch", part, re.IGNORECASE)]
    if len(clauses) == 1 and _SINGLE_BATCH.fullmatch(clauses[0]) and not re.search(r"[?？]", text):
        return clauses[0]
    return None


def valid_batch_proof(proof, metadata, *, dataset=None):
    """Match the exact sample sheet, including its sample identities and roles."""
    from src.table_contracts import table_sha256
    if not isinstance(proof, dict) or not metadata or not Path(metadata).is_file():
        return False
    return (proof.get("source") in ("user_input", "user_feedback")
            and bool(_SINGLE_BATCH.fullmatch(str(proof.get("statement") or "")))
            and proof.get("metadata_path") == str(Path(metadata).resolve())
            and (not dataset or proof.get("dataset_path") == str(Path(dataset).resolve()))
            and proof.get("metadata_sha256") == table_sha256(Path(metadata)))


def bind_batch_declaration(rows, profile, *, feedback_only=False):
    """Bind only new user input. Re-inspection must never rebind a prior instruction."""
    from src.table_contracts import table_sha256
    profile.pop("single_batch_declaration", None)
    source = (profile.get("sample_roles") or {}).get("source")
    if not source or not Path(source).is_file():
        return
    dataset = profile.get("dataset_path")
    for row in (rows[-1:] if feedback_only else rows):
        if row.get("source") != "user" or row.get("kind") not in ("user_input", "user_feedback"):
            continue
        statement = _batch_statement(row.get("text", ""))
        if statement and "batch_evidence" not in row:
            row["batch_evidence"] = {"statement": statement, "source": row["kind"],
                                     "dataset_path": str(Path(dataset).resolve()) if dataset else None,
                                     "metadata_path": str(Path(source).resolve()),
                                     "metadata_sha256": table_sha256(Path(source))}
    proof = verified_batch_declaration(rows, source, dataset=dataset)
    if proof:
        profile["single_batch_declaration"] = proof


def verified_batch_declaration(rows, metadata, *, dataset=None):
    """An amended batch instruction or different sample sheet invalidates the old binding."""
    for row in reversed(rows or []):
        if row.get("source") != "user" or row.get("kind") not in ("user_input", "user_feedback"):
            continue
        text = row.get("text", "")
        if not re.search(r"批次|分批|多批|batch", text, re.IGNORECASE):
            continue
        proof = row.get("batch_evidence")
        if (valid_batch_proof(proof, metadata, dataset=dataset)
                and proof["statement"] == _batch_statement(text) and proof["source"] == row["kind"]):
            return proof
        break
    return None
