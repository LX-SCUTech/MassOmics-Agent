"""Observed scan, acquisition and sample identity facts. No planning decisions."""
import csv
import gzip
import os
import xml.etree.ElementTree as ET


def _scan_facts(path: str, *, strict: bool = False) -> dict:
    """Read spectrum CV terms; binary arrays are neither decoded nor inferred."""
    values = {"ms1_ms2": set(), "profile_centroid": set(), "polarity": set()}
    terms = {"MS:1000127": ("profile_centroid", "centroid"),
             "MS:1000128": ("profile_centroid", "profile"),
             "MS:1000130": ("polarity", "positive"),
             "MS:1000129": ("polarity", "negative")}
    spectrum_counts = {}
    acquisition_start = None
    try:
        opener = gzip.open if path.lower().endswith(".gz") else open
        with opener(path, "rb") as stream:
            root_seen = False
            for event, element in ET.iterparse(stream, events=("start", "end")):
                local = element.tag.rsplit("}", 1)[-1]
                if strict and not root_seen:
                    root_seen = True
                    if local.lower() not in {"mzml", "indexedmzml", "mzxml"}:
                        raise ET.ParseError(f"unexpected root {local}")
                if event == "start" and local == "run":
                    acquisition_start = element.get("startTimeStamp")
                if event == "end" and local == "cvParam":
                    accession = element.get("accession")
                    if accession in terms:
                        key, value = terms[accession]
                        values[key].add(value)
                    if accession == "MS:1000511":
                        level = element.get("value", "")
                        values["ms1_ms2"].add(level)
                        spectrum_counts[level] = spectrum_counts.get(level, 0) + 1
                if event == "end":
                    element.clear()
    except (OSError, EOFError, ET.ParseError) as exc:
        if strict:
            raise ValueError(f"无法解析扫描信息 {os.path.basename(path)}: {type(exc).__name__}: {exc}") from exc
        return {key: {"status": "unavailable", "value": None, "source": path,
                      "reason": f"scan metadata unreadable: {type(exc).__name__}"} for key in values}
    facts = {key: {"status": "observed" if value else "unavailable",
                  "value": sorted(value) if value else None, "source": path,
                  "method": "mzML CV terms", "reason": "" if value else "CV term absent"}
            for key, value in values.items()}
    for key, value, method in (("spectrum_counts", spectrum_counts or None, "mzML MS-level CV term counts"),
                               ("acquisition_start", acquisition_start, "mzML run.startTimeStamp")):
        facts[key] = {"status": "observed" if value else "unavailable", "value": value,
                      "source": path, "method": method,
                      "reason": "" if value else "explicit acquisition field absent"}
    for key, record in facts.items():
        record["unit"] = ("spectra per MS level" if key == "spectrum_counts" else
                          "ISO8601 timestamp" if key == "acquisition_start" else "CV categories")
        record["scope"] = "this converted acquisition file"
    return facts


def inspect_planning_metadata(path: str, *, strict: bool = False) -> tuple[dict, dict]:
    """Read one metadata snapshot for both the group summary and structured facts."""
    from src.metadata_roles import read_metadata, statistical_roles
    from src.table_contracts import sample_name

    keys = ("sample_roles", "replicates", "batches", "injection_order")
    facts = {key: {"status": "unavailable", "value": None, "source": path,
                   "reason": "explicit metadata field not observed"} for key in keys}
    if not path:
        return {"note": ""}, facts

    try:
        frame, roles, sample_col, header = read_metadata(path)
    except (OSError, ValueError, csv.Error) as exc:
        note = f"[metadata] 无法读取 {os.path.basename(path)}: {exc}"
        if strict:
            raise ValueError(note) from exc
        facts["sample_roles"]["reason"] = str(exc)
        return {"note": note}, facts

    def observed(key, value):
        facts[key] = {"status": "observed", "value": value, "source": path,
                      "method": "explicit metadata columns"}

    names = frame[sample_col].map(sample_name)
    resolved = names.map(lambda name: (roles or {}).get(name) or "unknown")
    groups = frame.get("group")
    counts, control_groups = {}, []
    if groups is not None:
        # Keep statistical eligibility separate from explicitly observed role facts.
        eligible = statistical_roles(frame, sample_col, "group")
        facts["statistical_groups"] = list(dict.fromkeys(
            group for group, role in zip(groups, eligible) if role == "sample" and group))
    if groups is not None and roles is not None:
        counts = groups[resolved.eq("sample")].value_counts().to_dict()
        control_groups = sorted(set(groups[resolved.isin({"qc", "blank"})]) - set(counts))
        observed("replicates", counts)
    if roles is not None:
        observed("sample_roles", {name: role if role != "unknown" else None
                                  for name, role in zip(names, resolved)})
    from src.tools.shared.acquisition import metadata_series
    indexed = frame.set_index(names)
    participants = names[resolved.ne("blank")].tolist()
    for key, kind in (("batches", "batch"), ("injection_order", "order")):
        try:
            field, values = metadata_series(indexed, participants, kind, partial_batch=True)
            if field:
                observed(key, values)
                if kind == "batch" and len(values) < len(participants):
                    facts[key].update(status="partial", reason="批次列未覆盖全部非空白样本")
        except ValueError as exc:
            facts[key].update(status="conflict", reason=str(exc))

    design = {"sample_ids": frame[sample_col].str.strip().tolist(), "filename": os.path.basename(path), "columns": header, "n_samples": len(frame),
              "biological_groups": counts, "roles": resolved.value_counts().to_dict(),
              "control_groups": control_groups}
    if groups is None:
        design["note"] = f"[metadata] {design['filename']} 列={header}（未提供 Group）"
    return design, facts


def metadata_facts(path: str) -> dict:
    return inspect_planning_metadata(path)[1]
