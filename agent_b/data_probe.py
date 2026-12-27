"""Read-only, bounded inspection of tabular, spectra, and text inputs for Agent B decisions."""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from itertools import islice
from pathlib import Path
from typing import Any
from urllib.parse import unquote

_MAX_POLARITY_BYTES = 262_144
_MAX_TEXT_BYTES = 262_144
_MAX_MZML_FILES = 3


def _resolve_probe_path(requested: str | Path) -> Path:
    text = str(requested or "").strip()
    raw = Path(text).expanduser()
    if not raw.exists() and "%" in text:
        decoded = Path(unquote(text)).expanduser()
        if decoded.exists():
            raw = decoded
    return raw.resolve()


def _probe_mzml_polarity(path: Path) -> set[str]:
    """Read a bounded prefix of an mzML file to detect scan polarity CV terms."""
    try:
        with path.open("rb") as handle:
            chunk = handle.read(_MAX_POLARITY_BYTES).decode("utf-8", errors="ignore")
    except OSError:
        return set()
    found: set[str] = set()
    if "MS:1000130" in chunk or re.search(r"positive\s+scan", chunk, re.IGNORECASE):
        found.add("positive")
    if "MS:1000129" in chunk or re.search(r"negative\s+scan", chunk, re.IGNORECASE):
        found.add("negative")
    return found


def _probe_mgf_headers(path: Path, *, max_spectra: int = 100) -> tuple[int, list[dict[str, str]], set[str]]:
    """Scan bounded MGF headers to report spectrum count, sample headers, and polarity clues."""
    count = 0
    samples: list[dict[str, str]] = []
    polarities: set[str] = set()
    current: dict[str, str] | None = None
    try:
        with path.open("r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if line == "BEGIN IONS":
                    count += 1
                    current = {} if len(samples) < 3 else None
                elif line == "END IONS":
                    if current is not None:
                        samples.append(current)
                        current = None
                elif "=" in line and count <= max_spectra:
                    key, _, value = line.partition("=")
                    key_u = key.strip().upper()
                    val = value.strip()
                    if current is not None and key_u in {"TITLE", "FEATURE_ID", "SCANS", "PEPMASS", "RTINSECONDS", "IONMODE", "CHARGE"}:
                        current[key_u] = val
                    if key_u == "IONMODE":
                        low = val.lower()
                        if low.startswith("pos") or low == "+":
                            polarities.add("positive")
                        elif low.startswith("neg") or low == "-":
                            polarities.add("negative")
                    elif key_u == "CHARGE" and val:
                        if val.endswith("+"):
                            polarities.add("positive")
                        elif val.endswith("-"):
                            polarities.add("negative")
    except OSError:
        return count, samples, polarities
    return count, samples, polarities


def _mzml_sources_from_provenance(directory: Path) -> list[Path]:
    """Read upstream mzML paths from _provenance/acquisition_samples.csv when present."""
    candidates = [
        directory / "_provenance" / "acquisition_samples.csv",
        directory.parent / "_provenance" / "acquisition_samples.csv",
    ]
    paths: list[Path] = []
    for prov in candidates:
        if not prov.is_file():
            continue
        try:
            with prov.open("r", encoding="utf-8-sig", newline="") as handle:
                reader = csv.DictReader(handle)
                for row in reader:
                    src = str(row.get("source") or "").strip()
                    if src and src.lower().endswith(".mzml"):
                        p = Path(src)
                        if p.is_file():
                            paths.append(p)
                            if len(paths) >= _MAX_MZML_FILES:
                                return paths
        except (OSError, csv.Error):
            continue
        if paths:
            return paths
    return paths


def _discover_polarities_for_path(path: Path) -> list[str]:
    """Infer observed scan polarities from mzML, MGF headers, or acquisition provenance."""
    found: set[str] = set()
    directory = path
    if path.is_file():
        suffix = path.suffix.lower()
        if suffix == ".mzml":
            return sorted(_probe_mzml_polarity(path))
        if suffix == ".mgf":
            _, _, found = _probe_mgf_headers(path)
            if not found:
                for mzml in _mzml_sources_from_provenance(path.parent):
                    found.update(_probe_mzml_polarity(mzml))
            return sorted(found)
        directory = path.parent
    if directory.is_dir():
        mzmls = sorted(p for p in directory.iterdir() if p.is_file() and p.suffix.lower() == ".mzml")[:_MAX_MZML_FILES]
        if mzmls:
            for mzml in mzmls:
                found.update(_probe_mzml_polarity(mzml))
            return sorted(found)
        for mgf_name in ("spectra.mgf", "differential_spectra.mgf"):
            mgf = directory / mgf_name
            if mgf.is_file():
                _, _, pol = _probe_mgf_headers(mgf)
                found.update(pol)
        if not found:
            for mzml in _mzml_sources_from_provenance(directory):
                found.update(_probe_mzml_polarity(mzml))
    return sorted(found)


def _attach_polarities(result: dict[str, Any], target: Path) -> dict[str, Any]:
    if "observed_polarities" not in result and target.exists():
        polarities = _discover_polarities_for_path(target)
        if polarities:
            result["observed_polarities"] = polarities
    return result


def discover_local_spectral_libraries() -> dict[str, Any]:
    """List verified local .msp spectral libraries under database_file/ by ion mode."""
    db_root = Path(__file__).resolve().parent.parent / "database_file"
    if not db_root.exists():
        return {}
    entries: list[dict[str, Any]] = []
    by_ion_mode: dict[str, list[str]] = {"positive": [], "negative": []}
    seen_paths: set[tuple[str, str]] = set()
    for mode in ("positive", "negative"):
        manifest_path = db_root / f"public_gnps_massbank_{mode}.json"
        if not manifest_path.is_file():
            continue
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        for item in data.get("libraries") or []:
            rel = str(item.get("path") or "").strip()
            if not rel:
                continue
            full = (db_root / rel).resolve()
            if not full.is_file() or full.suffix.lower() != ".msp":
                continue
            full_str = str(full)
            if (mode, full_str) in seen_paths:
                continue
            seen_paths.add((mode, full_str))
            by_ion_mode[mode].append(full_str)
            ion_counts = item.get("ion_modes") or {}
            entries.append({
                "id": item.get("id") or full.stem,
                "path": full_str,
                "ion_mode": mode, "manifest": manifest_path.name,
                **{key: item[key] for key in ("url", "release", "version", "ion_modes", "sha256", "license") if item.get(key)},
                "parsed_spectra": ion_counts.get(mode, item.get("parsed_spectra")),
            })
    if not by_ion_mode["positive"] and not by_ion_mode["negative"]:
        for folder in ("GNPS", "MassBank"):
            sub = db_root / folder
            if not sub.is_dir():
                continue
            for msp in sorted(sub.glob("*.msp")):
                if not msp.is_file():
                    continue
                low = msp.name.lower()
                modes = ["negative"] if "negative" in low else ["positive"] if "positive" in low else ["positive", "negative"]
                for mode in modes:
                    full_str = str(msp.resolve())
                    by_ion_mode[mode].append(full_str)
                    entries.append({"id": msp.stem, "path": full_str, "ion_mode": mode})
    by_ion_mode = {k: v for k, v in by_ion_mode.items() if v}
    if not by_ion_mode:
        return {}
    return {"database_root": str(db_root.resolve()), "by_ion_mode": by_ion_mode, "libraries": entries}


def probe_table(path: str | Path, *, sample_rows: int = 10_000, head_rows: int = 5,
                max_columns: int | None = None) -> dict[str, Any]:
    requested = str(path or "").strip()
    if not requested:
        return {"status": "missing_input", "reason": "inspect_data requires path, input_dir, or metadata_csv"}
    source = _resolve_probe_path(requested)
    target = source
    if source.is_dir():
        def tabular_files(pattern):
            return (item for item in source.glob(pattern)
                    if item.suffix.lower() in {".csv", ".tsv"} and item.is_file()
                    and item.resolve().is_relative_to(source))

        candidates = list(islice(tabular_files("*"), 20))
        if not candidates:
            candidates = list(islice(tabular_files("*/*"), 20))
            candidates.extend(islice(tabular_files("*/*/*"), 20 - len(candidates)))
        if not candidates:
            return _attach_polarities(
                {"status": "missing_input", "path": str(source), "reason": "no CSV or TSV within two subdirectory levels"},
                target,
            )
        if len(candidates) != 1:
            return _attach_polarities(
                {"status": "ambiguous_input", "path": str(source),
                 "candidates": sorted(item.relative_to(source).as_posix() for item in candidates)},
                target,
            )
        source = candidates[0]
    if not source.is_file():
        return {"status": "unsupported_input", "path": str(source)}
    suffix = source.suffix.lower()
    if suffix == ".mgf":
        count, headers, _ = _probe_mgf_headers(source)
        return {"status": "ok", "format": "mgf", "path": str(source),
                "observed_spectra": count, "sample_headers": headers,
                "observed_polarities": _discover_polarities_for_path(source)}
    if suffix == ".mzml":
        return {"status": "ok", "format": "mzml", "path": str(source),
                "observed_polarities": _discover_polarities_for_path(source)}
    if suffix == ".txt":
        try:
            size = source.stat().st_size
            if size <= _MAX_TEXT_BYTES:
                lines = source.read_text(encoding="utf-8", errors="replace").splitlines()[:40]
                return _attach_polarities(
                    {"status": "ok", "format": "text", "path": str(source), "head_lines": lines},
                    target,
                )
        except OSError as exc:
            return {"status": "read_error", "path": str(source), "reason": f"{type(exc).__name__}: {exc}"}
        return {"status": "unsupported_input", "path": str(source), "reason": "text file exceeds bounded preview size"}
    if suffix not in {".csv", ".tsv"}:
        return {"status": "unsupported_input", "path": str(source)}

    delimiter = "\t" if suffix == ".tsv" else ","
    head: list[dict[str, str]] = []
    category_counts: dict[str, Counter] = {}
    row_count = 0
    with source.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        columns = [str(name or "").strip() for name in (reader.fieldnames or [])]
        if not columns:
            return {"status": "invalid_input", "path": str(source), "reason": "missing header"}
        duplicates = [name for name, count in Counter(columns).items() if count > 1]
        if duplicates:
            return {"status": "invalid_input", "path": str(source),
                    "reason": f"duplicate column names after trimming: {duplicates}"}
        reader.fieldnames = columns
        total_columns = len(columns)
        columns = columns[:max_columns]
        missing = {name: 0 for name in columns}
        for row in islice(reader, max(1, sample_rows)):
            row_count += 1
            if len(head) < head_rows:
                head.append({key: str(row.get(key) or "") for key in columns})
            for column in columns:
                value = str(row.get(column) or "").strip()
                if not value or value.lower() in {"na", "nan", "null", "none"}:
                    missing[column] += 1
                elif max_columns is None or len(value) <= 80:
                    counts = category_counts.setdefault(column, Counter())
                    if value in counts or len(counts) < 100:
                        counts[value] += 1
    categories = {column: dict(counts.most_common(20)) for column, counts in category_counts.items()
                  if 1 < len(counts) <= 20}
    return _attach_polarities(
        {"status": "ok", "path": str(source), "columns": columns, "total_columns": total_columns,
         "observed_rows": row_count, "sample_limit": sample_rows,
         "missing_fraction": {name: round(count / row_count, 6) if row_count else 0.0
                              for name, count in missing.items()},
         "category_counts": categories, "head": head},
        target,
    )


def summarize_input(path: str) -> dict[str, Any]:
    """Describe data before B chooses parameters, keeping raw rows out of the prompt."""
    try:
        facts = probe_table(path, sample_rows=1000, head_rows=0, max_columns=24)
        target = _resolve_probe_path(path) if str(path or "").strip() else None
        if facts["status"] == "ambiguous_input" and target:
            facts["previews"] = [summarize_input(str(target / name))
                                 for name in facts["candidates"][:4]]
        elif path and facts["status"] == "missing_input" and target and target.is_dir():
            counts = Counter(p.suffix.lower() for p in target.iterdir() if p.is_file())
            if counts:
                summary: dict[str, Any] = {"status": "file_inventory", "path": path,
                                           "file_types": dict(counts.most_common(20)), "reason": facts["reason"]}
                if facts.get("observed_polarities"):
                    summary["observed_polarities"] = facts["observed_polarities"]
                return summary
        return facts
    except (OSError, ValueError, csv.Error) as exc:
        return {"status": "read_error", "path": path, "reason": f"{type(exc).__name__}: {exc}"}

def preprocessing_evidence(source, metadata, *, declaration=None):
    """Compact measured facts for the decision and any revision, never full matrix rows."""
    from src.table_contracts import matrix_numeric_facts
    from src.tools.shared.acquisition import resolve_order, qc_applicability
    from src.metadata_roles import matrix_metadata
    from src.table_contracts import sample_name
    from plan.sample_facts import metadata_facts
    from src.measurement_provenance import load_measurement_state
    import json
    evidence = {}
    if not source or not metadata:
        return evidence
    try:
        numbers = matrix_numeric_facts(source, metadata_path=metadata)
        if numbers.get("status") != "verified":
            return {"numeric_status": numbers.get("status")}
        path = Path(numbers["source_path"])
        evidence["matrix"] = numbers["all_measurements"]
        evidence["matrix_sha256"] = numbers["source_sha256"]
        facts = metadata_facts(metadata)
        sheet, ids, roles = matrix_metadata(metadata)
        sheet.index = ids
        samples = [sample_name(c) for c in numbers["sample_ids"]]
        scope = [k for k in samples if roles.get(k) != "blank"]
        facts["sample_roles"] = {"status": "observed", "source": str(metadata), "value": {s: roles.get(s) for s in samples}}
        evidence.update({k: facts[k] for k in ("sample_roles", "batches", "injection_order")})
        try:
            _, order, basis = resolve_order(sheet, scope, source=path)
        except ValueError as exc:
            evidence["injection_order"] = {"status": "conflict", "reason": str(exc)}
            evidence["verification_issue"] = str(exc)[:300]
        else:
            if order:
                evidence["injection_order"] = {"status": "observed", "value": order, "method": basis}
        if declaration:
            evidence["single_batch_declaration"] = declaration
        evidence["qc_applicability"] = qc_applicability(evidence)
        qc = [s for s in scope if roles.get(s) == "qc"]
        evidence["qc_count"] = len(qc)
        evidence["presence_filter_scope"] = {
            "all_samples": "biological samples only", "any_group": "within biological groups",
            "biological_count": sum(roles.get(s) == "sample" for s in scope),
            "excluded_blank_count": len(samples) - len(scope), "excluded_qc_count": len(qc)}
        evidence["metadata_columns"] = list(sheet.columns)
        if qc:
            states, state_meta = load_measurement_state(path, numbers["feature_ids"], qc)
            evidence["qc_state_counts"] = state_meta.get("state_counts")
            evidence["qc_all_detected_features"] = int(states.eq("detected").all(axis=1).sum())
            if len(qc)*0.67 < 4:
                evidence["smoothing_warning"] = "默认 LOWESS 局部窗口不足四点，可能逐点插值。优先检查未校正基准和留出误差。"
        audit = path.parent / "_provenance" / "processing_audit.json"
        if audit.is_file():
            operations = json.loads(audit.read_text(encoding="utf-8")).get("operations", [])
            evidence["upstream"] = [{k: op[k] for k in ("producer","blank_subtracted","background_filter_scope","intensity_scale","quantity") if k in op}
                                    for op in operations if isinstance(op, dict)]
    except (ValueError, KeyError, TypeError, OSError) as exc:
        evidence["verification_issue"] = str(exc)[:300]
    return evidence


def revision_profile(final, requests, *, metadata="", original=None):
    """Keep input facts separate from each failed step's actual producers."""
    from agent_b.plan_facts import current_calls
    from src.tools.shared.acquisition import verified_batch_declaration

    profile = dict(original or {})
    steps = {row["step_number"]: row for row in final["steps"]}
    calls = {}
    for number, _, call in current_calls(final):
        if call.get("status") == "success" and call.get("output_dir"):
            calls.setdefault(number, []).append(call)
    branches = {}
    for request in requests:
        target = request.get("step")
        if target not in steps:
            continue
        rows = []
        for number in steps[target].get("depends_on", []):
            source = steps.get(number, {})
            selected = source.get("selected_output_tool")
            for call in calls.get(number, []):
                tool = call["tool_name"]
                if selected and selected != tool:
                    continue
                row = {"producer_step": number, "tool": tool, "contrast_id": call.get("contrast_id")}
                if (tool.startswith("ms_preprocessing_") or any(
                        v.get("kind") in {"statistics_input", "ms1_full"} for v in call.get("feature_views", []))):
                    params = call.get("effective_parameters") or {}
                    sheet = params.get("metadata_csv") or (params.get("parameters") or {}).get("metadata_csv") or metadata
                    proof = verified_batch_declaration((final.get("method_trace") or {}).get("input_provenance"), sheet, dataset=profile.get("dataset_path"))
                    row.update(preprocessing_evidence(call["output_dir"], sheet, declaration=proof))
                else:
                    row["views"] = [v.get("kind") for v in call.get("feature_views", [])]
                    row["outputs"] = [Path(p).name for p in call.get("output_paths", [])[:20]]
                rows.append(row)
        if rows:
            branches[str(target)] = rows
    if branches:
        profile["execution_evidence"] = branches
    return profile

def qc_decision_issue(measured, parameters):
    """Known missing prerequisites concern the current method and bindings only."""
    check = measured.get("qc_applicability") or {}
    if check.get("missing") == "single_batch":
        if parameters.get("batch_column") and parameters["batch_column"] in measured.get("metadata_columns", []):
            return None
        return {"failure_kind": "method_prerequisite", "tool_invoked": False,
                "issues": [check["note"] + "。本次绑定不支持 QC-RLSC，需核对实际批次列或选择已获准的可行路线。"],
                "method_evidence": check}
    return None
