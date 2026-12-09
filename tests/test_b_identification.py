"""Module 04 identification: re-exported methods and candidate consensus evidence.

Behaviour checks only; no external software (R/Java/docker/models) is executed.
"""

import importlib
import inspect
import sys

import pandas as pd
import pytest

import src.annotation_contracts as annotation_contracts
from src.tools.identification import (
    CONSENSUS_SOURCE,
    ENTRY_EXPORTS,
    SUPPORTED_CONSENSUS_TOOLS,
    build_candidate_consensus_evidence,
    get_method_entry,
    iter_method_entries,
    resolve_entry,
)
from src.tools.identification import consensus as identification_consensus

# --- Exact InChIKey pairs ---------------------------------------------------
PROLINE = "ONIBWKKTOPOVIA-BYPYZUCNSA-N"
PROLINE_ISO = "ONIBWKKTOPOVIA-UHFFFAOYSA-N"   # same 14-char block, different full key
CAFFEINE = "RYYVLZVUVIJVGH-UHFFFAOYSA-N"


def candidate_frame(rows):
    frame = pd.DataFrame(rows)
    if "feature_namespace" not in frame.columns:
        frame.insert(0, "feature_namespace", "test:feature")
    return frame


def base_rows():
    rows = [
        # feature C1: two tools agree exactly on proline
        {"feature_id": "C1", "tool": "library_match_cosine", "match": "L-proline",
         "inchikey": PROLINE, "score": 0.91, "msi_level": "2"},
        {"feature_id": "C1", "tool": "sirius_annotation", "match": "proline",
         "inchikey": PROLINE, "SiriusScore": 87.0, "msi_level": "2"},
        # feature C2: cosine proline vs Sirius caffeine -> conflict
        {"feature_id": "C2", "tool": "library_match_cosine", "match": "L-proline",
         "inchikey": PROLINE, "score": 0.88, "msi_level": "2"},
        {"feature_id": "C2", "tool": "sirius_annotation", "match": "caffeine",
         "inchikey": CAFFEINE, "SiriusScore": 95.5, "msi_level": "1"},
    ]
    return [{"feature_namespace": "test:feature", **row} for row in rows]


# ---- entry inventory ------------------------------------------------------


def test_entry_names_are_unique_and_identity_field_matches_module():
    from collections.abc import Mapping

    assert len(ENTRY_EXPORTS) == 19
    assert isinstance(ENTRY_EXPORTS, Mapping)
    for name, entry in ENTRY_EXPORTS.items():
        assert entry.name == name
        assert len(entry.functions) == 1
        assert entry.module.startswith("src.tools.identification._")
    assert SUPPORTED_CONSENSUS_TOOLS == tuple(ENTRY_EXPORTS)
    assert [entry.name for entry in iter_method_entries()] == list(ENTRY_EXPORTS)


def test_exports_are_the_existing_functions_not_copies():
    for name, entry in ENTRY_EXPORTS.items():
        producer = importlib.import_module(entry.module)
        real = getattr(producer, entry.functions[0])
        resolved = resolve_entry(name)
        assert resolved is real, name
        assert inspect.signature(resolved) == inspect.signature(real)
        assert resolved.__name__ == entry.functions[0]


def test_platform_entry_signatures_match_producers():
    csu = inspect.signature(resolve_entry("csu_ms2_annotation"))
    assert isinstance(csu.parameters["repo_home"].default, type(None))
    assert csu.parameters["timeout"].default == 7200
    sirius = inspect.signature(resolve_entry("sirius_annotation"))
    assert sirius.parameters["profile"].default == "orbitrap"
    assert sirius.parameters["sirius_bin"].default is None
    gnps = inspect.signature(resolve_entry("molecular_networking_gnps"))
    assert gnps.parameters["max_connected_size"].default == 100
    metdna = inspect.signature(resolve_entry("metdna_annotation"))
    assert tuple(metdna.parameters) == ("input_dir", "output_dir")


@pytest.mark.parametrize("name", ["metdna_annotation", "e_sgmn_annotation", "neims_annotation"])
def test_restricted_entries_delegate_to_producer_reasons(name):
    entry = get_method_entry(name)
    assert entry.entry == "受限未实现"
    assert entry.restricted_producer is not None
    step11 = importlib.import_module(entry.module)
    reasons = {item["tool"]: item["reason"] for item in step11.get_restricted_tool_reasons()}
    with pytest.raises(step11.ToolRestrictedError) as excinfo:
        resolve_entry(name)("/tmp/does-not-need-to-exist", "/tmp/out")
    assert excinfo.value.reason == reasons[entry.restricted_producer]
    assert excinfo.value.tool_name == entry.restricted_producer


def test_unknown_entry_is_rejected_without_alias_guessing():
    with pytest.raises(KeyError, match="unknown identification entry"):
        get_method_entry("ms_finder")
    with pytest.raises(KeyError):
        get_method_entry("sirius")


def test_package_does_not_shadow_entry_names_and_exposes_consensus():
    package = importlib.import_module("src.tools.identification")
    # entry names are not module attributes: only resolve_entry() gives the callable
    for name in ENTRY_EXPORTS:
        assert not hasattr(package, name), name
    assert package.MODULE == "04_identification"
    assert package.CONSENSUS_SOURCE == CONSENSUS_SOURCE
    assert package.build_candidate_consensus_evidence is identification_consensus.build_candidate_consensus_evidence
    assert "build_candidate_consensus_evidence" in dir(package)


# ---- consensus: identity, scores, MSI -------------------------------------


def test_consensus_boundary_delegates_and_drops_no_keys(monkeypatch):
    captured = {}
    real = annotation_contracts.build_annotation_consensus

    def spy(candidates, *, tools):
        captured["tools"] = list(tools)
        captured["frame"] = candidates
        return real(candidates, tools=tools)

    monkeypatch.setattr(annotation_contracts, "build_annotation_consensus", spy)
    monkeypatch.setattr(identification_consensus, "_build_annotation_consensus", spy)
    frame = candidate_frame(base_rows())
    result = identification_consensus.build_candidate_consensus_evidence(
        frame, tools=["library_match_cosine", "sirius_annotation"])
    assert captured["tools"] == ["library_match_cosine", "sirius_annotation"]
    assert captured["frame"] is frame
    for key in ("candidates_long", "agreements", "conflicts", "evidence"):
        assert key in result


def test_consensus_source_constant_matches_implementation_module():
    module = sys.modules[annotation_contracts.build_annotation_consensus.__module__]
    assert CONSENSUS_SOURCE == f"{module.__name__}.build_annotation_consensus"


def test_expanded_consensus_keeps_delegated_keys_unchanged():
    candidates = pd.DataFrame(base_rows())
    tools = ["library_match_cosine", "sirius_annotation"]
    theirs = annotation_contracts.build_annotation_consensus(candidates, tools=tools)
    ours = build_candidate_consensus_evidence(pd.DataFrame(base_rows()), tools=tools)
    pd.testing.assert_frame_equal(ours["candidates_long"], theirs["candidates_long"])
    pd.testing.assert_frame_equal(ours["agreements"], theirs["agreements"])
    pd.testing.assert_frame_equal(ours["conflicts"], theirs["conflicts"])
    pd.testing.assert_frame_equal(ours["evidence"], theirs["evidence"])


def test_consensus_function_has_single_algorithm_implementation():
    source = inspect.getsource(identification_consensus.build_candidate_consensus_evidence)
    # Candidate publishing is a separate lossless export path; the evidence builder
    # must still delegate consensus identity decisions to annotation_contracts.
    assert "normalize_inchikey" not in source
    assert "_build_annotation_consensus" in source
    assert "_skeleton_diagnostics" in source  # additive diagnostics only
    agreements = inspect.getsource(identification_consensus.build_candidate_consensus_evidence)
    assert "consensus_status" not in agreements  # status is not recomputed here


def test_multi_candidates_scores_and_msi_are_preserved():
    result = build_candidate_consensus_evidence(
        candidate_frame(base_rows()), tools=["library_match_cosine", "sirius_annotation"])
    long = result["candidates_long"]
    assert len(long) == 4
    cosine = long.loc[long["tool"] == "library_match_cosine"].set_index("feature_id")
    sirius = long.loc[long["tool"] == "sirius_annotation"].set_index("feature_id")
    assert cosine.loc["C1", "score"] == 0.91 and cosine.loc["C2", "score"] == 0.88
    assert sirius.loc["C1", "SiriusScore"] == 87.0 and sirius.loc["C2", "SiriusScore"] == 95.5
    assert sirius["score"].isna().all()  # shared long-table schema, no cross-tool score fill
    assert result["msi_level"] == ["2", "2", "2", "1"]
    assert long["tool"].tolist().count("library_match_cosine") == 2
    evidence = result["evidence"]
    conflict_identities = set(evidence.loc[evidence["feature_id"] == "C2",
                                           "structure_identity_key"])
    assert conflict_identities == {PROLINE, CAFFEINE}


def test_agreement_and_conflict_status_without_msi_changes():
    result = build_candidate_consensus_evidence(
        candidate_frame(base_rows()), tools=["library_match_cosine", "sirius_annotation"])
    agreements = result["agreements"].set_index("feature_id")
    conflicts = result["conflicts"].set_index("feature_id")
    assert list(agreements.index) == ["C1"]
    assert agreements.loc["C1", "consensus_status"] == "agreement"
    assert list(conflicts.index) == ["C2"]
    assert conflicts.loc["C2", "identity_count"] == 2
    agreement = result["tool_agreement"]
    assert set(agreement["tool_agreement"]) == {"agreement", "conflict"}
    assert not agreement["msi_changed_by_agreement"].any()


def test_same_name_isomers_are_not_merged():
    rows = [
        {"feature_id": "F1", "tool": "library_match_cosine", "match": "proline",
         "inchikey": PROLINE, "ref_id": "M001", "score": 0.8, "msi_level": "2"},
        {"feature_id": "F1", "tool": "sirius_annotation", "match": "proline",
         "inchikey": PROLINE_ISO, "ref_id": "M002", "SiriusScore": 70.0, "msi_level": "2"},
    ]
    result = build_candidate_consensus_evidence(
        candidate_frame(rows), tools=["library_match_cosine", "sirius_annotation"])
    long = result["candidates_long"]
    assert len(long) == 2
    assert long["structure_identity_key"].tolist() == [PROLINE, PROLINE_ISO]
    assert result["skeleton_conflicts"] == []
    diagnostics = result["identity_diagnostics"].set_index("feature_id")
    assert diagnostics.loc["F1", "skeleton"] == PROLINE[:14]
    assert bool(diagnostics.loc["F1", "distinct_isomers"]) is True
    assert result["conflicts"].set_index("feature_id").loc["F1", "consensus_status"] == "conflict"


def test_identical_identity_is_not_duplicated():
    rows = [
        {"feature_id": "F1", "tool": "library_match_cosine", "match": "proline",
         "inchikey": PROLINE, "ref_id": "M001", "score": 0.8, "msi_level": "2"},
        {"feature_id": "F1", "tool": "sirius_annotation", "match": "L-proline",
         "inchikey": PROLINE, "ref_id": "M001", "SiriusScore": 70.0, "msi_level": "2"},
    ]
    result = build_candidate_consensus_evidence(
        candidate_frame(rows), tools=["library_match_cosine", "sirius_annotation"])
    diagnostics = result["identity_diagnostics"].set_index("feature_id")
    assert diagnostics.loc["F1", "identity_count"] == 1
    assert bool(diagnostics.loc["F1", "distinct_isomers"]) is False
    assert result["skeleton_conflicts"] == []


def test_same_skeleton_without_distinct_identifier_is_reported():
    rows = [
        {"feature_id": "F1", "tool": "library_match_cosine", "match": "proline",
         "inchikey": PROLINE, "score": 0.8, "msi_level": "2"},
        {"feature_id": "F1", "tool": "sirius_annotation", "match": "proline",
         "inchikey": PROLINE_ISO, "SiriusScore": 70.0, "msi_level": "2"},
    ]
    result = build_candidate_consensus_evidence(
        candidate_frame(rows), tools=["library_match_cosine", "sirius_annotation"])
    conflicts = result["skeleton_conflicts"]
    assert len(conflicts) == 1
    conflict = conflicts[0]
    assert conflict["feature_id"] == "F1"
    assert conflict["skeleton"] == PROLINE[:14]
    assert conflict["identities"] == sorted([PROLINE, PROLINE_ISO])
    assert conflict["reason"] == "pre14_skeleton_shared_without_distinct_candidate_identifier"
    assert len(result["candidates_long"]) == 2  # still no merge


def test_candidate_rank_distinguishes_isomers():
    rows = [
        {"feature_id": "F1", "tool": "sirius_annotation", "match": "proline",
         "inchikey": PROLINE, "candidate_rank": 1, "SiriusScore": 70.0},
        {"feature_id": "F1", "tool": "sirius_annotation", "match": "proline",
         "inchikey": PROLINE_ISO, "candidate_rank": 2, "SiriusScore": 60.0},
    ]
    result = build_candidate_consensus_evidence(candidate_frame(rows), tools=["sirius_annotation"])
    assert result["skeleton_conflicts"] == []
    status = result["candidates_long"].set_index("candidate_rank")["structure_identity_key"]
    assert status.loc[1] == PROLINE and status.loc[2] == PROLINE_ISO


def test_missing_identity_is_unresolved_and_kept():
    rows = [
        {"feature_id": "F1", "tool": "library_match_cosine", "match": "unknown A",
         "inchikey": None, "score": 0.6},
        {"feature_id": "F1", "tool": "sirius_annotation", "match": "unknown B",
         "inchikey": "", "SiriusScore": 40.0},
    ]
    result = build_candidate_consensus_evidence(
        candidate_frame(rows), tools=["library_match_cosine", "sirius_annotation"])
    long = result["candidates_long"]
    assert len(long) == 2
    assert long["structure_identity_key"].isna().all()
    assert result["agreements"].empty and result["conflicts"].empty
    assert result["msi_level"] is None
    candidates_by_id = long.set_index("feature_id")
    assert candidates_by_id.loc["F1", "tool"].tolist() == ["library_match_cosine",
                                                           "sirius_annotation"]


def test_conflicting_and_missing_identity_mix_remains_unresolved():
    rows = [
        {"feature_id": "F1", "tool": "library_match_cosine", "inchikey": PROLINE, "score": 0.7},
        {"feature_id": "F1", "tool": "sirius_annotation", "inchikey": None, "SiriusScore": 50.0},
    ]
    result = build_candidate_consensus_evidence(
        candidate_frame(rows), tools=["library_match_cosine", "sirius_annotation"])
    assert result["conflicts"].empty
    assert result["agreements"].empty
    assert len(result["candidates_long"]) == 2


def test_single_tool_candidates_are_not_promoted():
    rows = [{"feature_id": "F1", "tool": "sirius_annotation", "inchikey": CAFFEINE,
             "SiriusScore": 95.0, "msi_level": "2"}]
    result = build_candidate_consensus_evidence(candidate_frame(rows), tools=["sirius_annotation"])
    assert result["agreements"].empty
    assert result["msi_level"] == ["2"]
    assert result["tool_agreement"].empty


def test_duplicate_columns_rejected():
    duplicate_columns = pd.DataFrame(
        [["F1", "library_match_cosine", PROLINE, 0.9, 0.4]],
        columns=["feature_id", "tool", "inchikey", "score", "score"],
    )
    assert list(duplicate_columns.columns).count("score") == 2
    with pytest.raises(ValueError, match="duplicate columns"):
        build_candidate_consensus_evidence(duplicate_columns, tools=["library_match_cosine"])


@pytest.mark.parametrize("rows,tools", [
    ([{"feature_id": "F1", "tool": "library_match_cosine", "inchikey": PROLINE}], []),
    ([{"feature_id": "F1", "inchikey": PROLINE}], ["library_match_cosine"]),
    ([{"feature_id": "F1", "tool": "sirius_annotation", "inchikey": CAFFEINE}],
     ["library_match_cosine"]),
])
def test_invalid_consensus_inputs_keep_existing_errors(rows, tools):
    with pytest.raises(ValueError):
        build_candidate_consensus_evidence(candidate_frame(rows), tools=tools)


@pytest.mark.parametrize('column', ['MSI_Level', 'MSI', 'Msi Status', 'Candidate_ID', 'Ref_Accession'])
def test_consensus_aliases_preserve_actual_original_column_names(column):
    from src.tools.identification.consensus import build_candidate_consensus_evidence

    is_msi = column.casefold().startswith('msi')
    frame = pd.DataFrame({'feature_namespace': ['ns'], 'feature_id': ['f1'], 'tool': ['tool1'],
                          'inchikey': [PROLINE], column: ['2' if is_msi else 'candidate-1']})
    result = build_candidate_consensus_evidence(frame, tools=['tool1'])
    assert result['candidates_long'][column].tolist() == ['2' if is_msi else 'candidate-1']
    if is_msi:
        assert result['msi_level'] == ['2']
    assert not result['tool_agreement']['msi_changed_by_agreement'].any()


@pytest.mark.parametrize('first,second', [('msi_level', 'MSI_Level'), ('candidate_id', 'Candidate_ID')])
def test_consensus_rejects_contradictory_normalized_evidence_aliases(first, second):
    from src.tools.identification.consensus import build_candidate_consensus_evidence

    frame = pd.DataFrame({'feature_namespace': ['ns'], 'feature_id': ['f1'], 'tool': ['tool1'],
                          'inchikey': [PROLINE], first: ['1'], second: ['2']})
    with pytest.raises(ValueError, match='alias|别名|冲突'):
        build_candidate_consensus_evidence(frame, tools=['tool1'])
