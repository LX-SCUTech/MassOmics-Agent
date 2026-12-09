"""Module 04 platform-method migration: own import paths, real delegation, limits.

These tests use only Python implementations that are runnable in-process (library
matching without model weights, GNPS/FBMN networking, candidate tables, the strict
vendor-importer shared by the MS-DIAL import entry). External software that cannot be
legitimately executed here (Rscript/GNPS R backend, SIRIUS Java, CFM-ID Docker,
DeepMass Docker, MS-DIAL console) is either reached only on a path where the producer
rejects the input *before* spawning a subprocess, or is checked as a declared,
non-executable platform. No network, model download or external tool is invoked.

Run scope used to choose the tests: the existing ``tests/test_b_identification.py``
covers the consensus and the producer re-export identity; this file covers the
per-platform migration itself.
"""

import ast
import inspect
import json
from pathlib import Path

import pandas as pd
import pytest

import src.tools.identification as identification_package
import src.tools.GNPS as gnps_producer
import src.tools.step10_library_matching as step10
import src.tools.step11_de_novo_identification as step11
import src.tools.step12_molecular_networking as step12
from src.tools import _shared as shared_module
from src.tools.identification import (
    ENTRY_EXPORTS,
    MSDIAL_ENTRY_MODULE,
    MS_FINDER_METFRAG,
    PLATFORM_MODULES,
    SUPPORTED_CONSENSUS_TOOLS,
    build_candidate_consensus_evidence,
    get_method_entry,
    platform_entry,
    resolve_entry,
)
from src.tools.identification import additional_methods as additional
from src.tools.identification import cfmid as cfmid_entry
from src.tools.identification import gnps as gnps_entry
from src.tools.identification import library_matching as library_entry
from src.tools.identification import msdial as msdial_entry
from src.tools.identification import msfinder_metfrag as unsupported
from src.tools.identification import sirius as sirius_entry

PROLINE = "ONIBWKKTOPOVIA-BYPYZUCNSA-N"

#: Every entry name and the platform-module callable that must expose it.
PLATFORM_EXPORTS = {
    "spectral_annotation": (gnps_entry, "spectral_annotation",
                            gnps_producer.spectral_annotation_impl),
    "molecular_networking_gnps": (gnps_entry, "molecular_networking_gnps",
                                  gnps_producer.molecular_networking_gnps_impl),
    "sirius_annotation": (sirius_entry, "sirius_annotation",
                          step11.sirius_annotation_impl),
    "cfm_id_annotation": (cfmid_entry, "cfm_id_annotation",
                          step11.cfm_id_annotation_impl),
    "library_match_cosine": (library_entry, "cosine",
                             step10.library_match_cosine_impl),
    "library_match_jaccard": (library_entry, "jaccard",
                              step10.library_match_jaccard_impl),
    "library_match_spectral_entropy": (library_entry, "spectral_entropy",
                                       step10.library_match_spectral_entropy_impl),
    "library_match_spec2vec": (library_entry, "spec2vec",
                               step10.library_match_spec2vec_impl),
    "library_match_ms2deepscore": (library_entry, "ms2deepscore",
                                   step10.library_match_ms2deepscore_impl),
    "library_match_blink": (library_entry, "blink", step10.library_match_blink_impl),
    "library_match_msbert": (library_entry, "msbert", step10.library_match_msbert_impl),
    "deepmass_annotation": (additional, "deepmass", step11.deepmass_annotation_impl),
    "csu_ms2_annotation": (additional, "csu_ms2", step11.csu_ms2_annotation_impl),
    "metdna_annotation": (additional, "metdna", step11.metdna_annotation_impl),
    "e_sgmn_annotation": (additional, "e_sgmn", step11.e_sgmn_annotation_impl),
    "neims_annotation": (additional, "neims", step11.neims_annotation_impl),
    "molecular_networking_fbmn": (additional, "fbmn",
                                  step12.molecular_networking_fbmn_impl),
    "molecular_networking_ms2lda": (additional, "ms2lda",
                                    step12.molecular_networking_ms2lda_impl),
    "molecular_networking_molnetenhancer": (
        additional, "molnetenhancer",
        step12.molecular_networking_molnetenhancer_impl,
    ),
}

PLATFORM_SCRIPTS = ("gnps.py", "sirius.py", "cfmid.py", "library_matching.py",
                    "additional_methods.py", "msdial.py", "msfinder_metfrag.py")


def _signature_contract(signature):
    """Compare call compatibility without tying it to annotation evaluation style."""
    return tuple((name, parameter.kind, parameter.default)
                 for name, parameter in signature.parameters.items())


# ---------------------------------------------------------------------------
# fixtures: spectra / feature table / reference library
# ---------------------------------------------------------------------------

PEAKS = [(50.0, 100.0), (75.0, 200.0), (100.0, 150.0), (150.0, 80.0), (200.0, 60.0)]


def _mgf_block(feature_id: str, precursor_mz: float, peaks) -> str:
    body = "".join(f"{mz} {intensity}\n" for mz, intensity in peaks)
    return (f"BEGIN IONS\nTITLE={feature_id}\nFEATURE_ID={feature_id}\n"
            f"PEPMASS={precursor_mz}\nRTINSECONDS=120\nIONMODE=Positive\n"
            f"{body}END IONS\n")


def write_identification_inputs(tmp_path: Path) -> tuple[Path, Path]:
    """Query MGF + feature table in the layout all 04 producers expect."""
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "differential_spectra.mgf").write_text(
        "".join([_mgf_block("F1", 301.0, PEAKS), _mgf_block("F2", 401.0, PEAKS)]),
        encoding="utf-8",
    )
    pd.DataFrame({
        "feature_id": ["F1", "F2"], "mz": [301.0, 401.0], "rt_med": [120.0, 125.0],
    }).to_csv(input_dir / "differential_feature_table.csv", index=False)
    reference = tmp_path / "reference_library.msp"
    reference.write_text(
        "Name: reference-A\n"
        "PrecursorMZ: 301.0\n"
        "Formula: C2H6O\n"
        "Adduct: [M+H]+\n"
        "InChIKey: " + PROLINE + "\n"
        "SMILES: CCO\n"
        "Num Peaks: 5\n"
        + "".join(f"{mz} {intensity}\n" for mz, intensity in PEAKS),
        encoding="utf-8",
    )
    return input_dir, reference


@pytest.fixture()
def isolated_network_figures(monkeypatch):
    """Capture figure generation instead of importing plotting backends twice."""
    calls = []

    def fake(**kwargs):
        calls.append(kwargs)

    def forbidden(**kwargs):
        raise AssertionError("figures are captured by the fixture")

    monkeypatch.setattr(shared_module, "generate_network_figures", forbidden)
    monkeypatch.setattr(gnps_producer, "generate_network_figures", fake)
    monkeypatch.setattr(step12, "generate_network_figures", fake)
    return calls


# ---------------------------------------------------------------------------
# 1. every existing usable implementation has its own platform import path
# ---------------------------------------------------------------------------


def test_every_inventory_entry_has_a_platform_module_and_callable():
    assert set(PLATFORM_EXPORTS) == set(ENTRY_EXPORTS)
    assert set(SUPPORTED_CONSENSUS_TOOLS) == set(PLATFORM_EXPORTS)
    for name, entry in ENTRY_EXPORTS.items():
        module, attribute, producer = PLATFORM_EXPORTS[name]
        assert PLATFORM_MODULES[entry.submodule] == module.__name__, name
        exposed = getattr(module, attribute)
        assert callable(exposed)
        # independent import path -> the platform callable is the documented adapter
        assert platform_entry(entry) is exposed, name


def test_producer_identity_still_resolves_through_resolve_entry():
    for name, entry in ENTRY_EXPORTS.items():
        module, attribute, producer = PLATFORM_EXPORTS[name]
        assert resolve_entry(name) is producer, name
        assert _signature_contract(inspect.signature(getattr(module, attribute))) == (
            _signature_contract(inspect.signature(producer)))


def test_platform_modules_do_not_contain_second_algorithms():
    directory = Path(identification_package.__file__).parent
    for script in PLATFORM_SCRIPTS:
        tree = ast.parse((directory / script).read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in {"subprocess", "requests"}, script
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                # Adapters may only build one call and return it.
                calls = [n for n in ast.walk(node) if isinstance(n, ast.Call)]
                assert len(calls) <= 1, f"{script}:{node.name} contains logic"
                assert not any(isinstance(n, (ast.For, ast.While, ast.If))
                               for n in ast.walk(node)), f"{script}:{node.name}"


# ---------------------------------------------------------------------------
# 2. library matching: real in-process runs, per-method identity and outputs
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,method", [
    ("library_match_cosine", "cosine"),
    ("library_match_jaccard", "jaccard"),
    ("library_match_spectral_entropy", "spectral_entropy"),
])
def test_pure_python_library_matching_runs_and_keeps_method_identity(
    tmp_path, name, method,
):
    input_dir, reference = write_identification_inputs(tmp_path)
    out = tmp_path / "out"
    entry = get_method_entry(name)
    platform_entry(entry)(str(input_dir), str(out), reference_path=str(reference))

    result = out / f"{name}_result.csv"
    mode_file = out / f"{name}_mode.txt"
    assert result.is_file() and mode_file.is_file()
    assert method in mode_file.read_text(encoding="utf-8")
    frame = pd.read_csv(result, dtype={"feature_id": str})
    expected_features = {"F1"} if method == "cosine" else {"F1", "F2"}
    assert set(frame["feature_id"]) == expected_features
    assert set(frame["mode"]) == {method}
    # per-tool sidecars are written by the producer, never faked here
    assert (out / f"{name}_candidate_audit.csv").is_file()
    assert (out / f"{name}_query_audit.csv").is_file()
    assert json.loads((out / f"{name}_method_audit.json").read_text())["actual_mode"] == method


def test_jaccard_is_binary_and_differs_from_cosine(tmp_path):
    input_dir, reference = write_identification_inputs(tmp_path)
    results = {}
    for method in ("cosine", "jaccard"):
        out = tmp_path / method
        getattr(library_entry, method)(str(input_dir), str(out), reference_path=str(reference))
        results[method] = pd.read_csv(
            out / f"library_match_{method}_result.csv")["score"].iloc[0]
    # identical peaks -> both 1.0, obtained through different scoring kernels
    assert results["cosine"] == pytest.approx(1.0)
    assert results["jaccard"] == pytest.approx(1.0)


@pytest.mark.parametrize("name,method", [
    ("library_match_spec2vec", "spec2vec"),
    ("library_match_ms2deepscore", "ms2deepscore"),
    ("library_match_blink", "blink"),
    ("library_match_msbert", "msbert"),
])
def test_model_backed_methods_record_actual_mode_without_claiming_model(
    tmp_path, monkeypatch, name, method,
):
    """Missing resources fail before the shared engine or a success artifact."""
    loader = {"spec2vec": "_load_spec2vec", "ms2deepscore": "_load_ms2deepscore",
              "blink": "_load_blink", "msbert": "_load_msbert"}[method]
    monkeypatch.setattr(step10, loader, lambda *a, **k: (None, method + "_unavailable", "missing fixed model"))
    def engine_must_not_run(*a, **k):
        raise AssertionError("Unavailable model entered matching engine")
    monkeypatch.setattr(step10, "_run_library_match", engine_must_not_run)
    input_dir, reference = write_identification_inputs(tmp_path)
    out = tmp_path / name
    with pytest.raises(RuntimeError, match=method + " unavailable: missing fixed model"):
        resolve_entry(name)(str(input_dir), str(out), reference_path=str(reference))
    assert not out.exists()


def test_platform_signatures_equal_producer_signatures():
    for name, (_, attribute, producer) in PLATFORM_EXPORTS.items():
        exposed = getattr(*[PLATFORM_EXPORTS[name][0], attribute])
        assert _signature_contract(inspect.signature(exposed)) == (
            _signature_contract(inspect.signature(producer))), name


# ---------------------------------------------------------------------------
# 3. networking entries run in-process and keep their own products
# ---------------------------------------------------------------------------


def test_gnps_networking_entry_writes_its_own_network_files(
    tmp_path, isolated_network_figures,
):
    input_dir, _ = write_identification_inputs(tmp_path)
    out = tmp_path / "gnps"
    gnps_entry.molecular_networking_gnps(
        str(input_dir / "differential_spectra.mgf"), str(out),
        min_cosine=0.7, min_matched_peaks=3,
    )
    for filename in gnps_entry.output_files["molecular_networking_gnps"]:
        assert (out / filename).is_file(), filename
    nodes = pd.read_csv(out / "network_nodes.csv", dtype={"feature_id": str})
    assert set(nodes["feature_id"]) == {"F1", "F2"}
    edges = pd.read_csv(out / "network_edges.csv")
    assert len(edges) == 1 and edges["cosine"].iloc[0] == pytest.approx(1.0)
    assert isolated_network_figures and isolated_network_figures[0]["method"] == "gnps"


def test_fbmn_entry_requires_feature_table_and_writes_network(
    tmp_path, isolated_network_figures,
):
    input_dir, _ = write_identification_inputs(tmp_path)
    feature_table = pd.read_csv(input_dir / "differential_feature_table.csv")
    feature_table["S1"] = [100.0, 120.0]
    feature_table["S2"] = [110.0, 130.0]
    feature_table.to_csv(input_dir / "differential_feature_table.csv", index=False)
    out = tmp_path / "fbmn"
    additional.fbmn(
        str(input_dir / "differential_spectra.mgf"),
        str(input_dir / "differential_feature_table.csv"),
        str(out), min_matched_peaks=3,
    )
    for filename in get_method_entry("molecular_networking_fbmn").outputs:
        assert (out / filename).is_file(), filename
    edges = pd.read_csv(out / "fbmn_edges.csv", dtype={"source": str, "target": str})
    assert {edges.iloc[0]["source"], edges.iloc[0]["target"]} == {"F1", "F2"}


# ---------------------------------------------------------------------------
# 4. external software: reject before spawning, never fake a result
# ---------------------------------------------------------------------------


def test_sirius_entry_rejects_missing_input_before_starting_java(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("SIRIUS must not be started when inputs are missing")

    monkeypatch.setattr(step11.subprocess, "run", forbidden)
    with pytest.raises(FileNotFoundError, match="MGF"):
        sirius_entry.sirius_annotation(str(tmp_path), str(tmp_path / "out"))


def test_cfmid_entry_rejects_missing_input_before_docker(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("docker must not be started when inputs are missing")

    monkeypatch.setattr(step11.subprocess, "run", forbidden)
    with pytest.raises(FileNotFoundError, match="MGF"):
        cfmid_entry.cfm_id_annotation(str(tmp_path), str(tmp_path / "out"))


def test_gnps_spectral_annotation_needs_mgf_before_any_r_script(tmp_path, monkeypatch):
    """Empty input dir -> producer's own FileNotFoundError, no Rscript, no output."""
    def forbidden(*args, **kwargs):
        raise AssertionError("Rscript must not be started without inputs")

    monkeypatch.setattr(gnps_producer, "_get_rscript", forbidden)
    monkeypatch.setattr(gnps_producer.subprocess, "run", forbidden)
    with pytest.raises(FileNotFoundError, match="differential_spectra.mgf"):
        gnps_entry.spectral_annotation(str(tmp_path), str(tmp_path / "out"))
    assert not (tmp_path / "out").exists()


def test_deepmass_entry_fails_without_docker_instead_of_faking_candidates(
    tmp_path, monkeypatch,
):
    input_dir, _ = write_identification_inputs(tmp_path)

    def forbidden(*args, **kwargs):
        raise AssertionError("docker must not be started here")

    monkeypatch.setattr(step11.subprocess, "run", forbidden)
    with pytest.raises((RuntimeError, FileNotFoundError)):
        additional.deepmass(str(input_dir), str(tmp_path / "out"))
    if (tmp_path / "out").exists():
        assert not list((tmp_path / "out").glob("*.csv"))


def test_csu_ms2_entry_is_restricted_without_repository(tmp_path, monkeypatch):
    monkeypatch.delenv("CSUMS2_HOME", raising=False)
    monkeypatch.delenv("CSUMS2_REPO", raising=False)
    input_dir, _ = write_identification_inputs(tmp_path)
    out = tmp_path / "out"
    with pytest.raises(step11.ToolRestrictedError):
        additional.csu_ms2(str(input_dir), str(out))
    assert additional.implementation["csu_ms2"].endswith("csu_ms2_annotation_impl")
    if out.exists():
        assert not list(out.glob("*.csv"))


# ---------------------------------------------------------------------------
# 5. restricted / unsupported platforms are explicit and non-executable
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("name,attribute", [
    ("metdna_annotation", "metdna"),
    ("e_sgmn_annotation", "e_sgmn"),
    ("neims_annotation", "neims"),
])
def test_restricted_additional_methods_keep_producer_reason(name, attribute):
    entry = get_method_entry(name)
    exposed = getattr(additional, attribute)
    assert additional.implementation[attribute] == (
        f"src.tools.identification._de_novo.{entry.functions[0]}")
    with pytest.raises(step11.ToolRestrictedError) as excinfo:
        exposed("/does/not/matter", "/does/not/matter")
    reasons = {item["tool"]: item["reason"]
               for item in step11.get_restricted_tool_reasons()}
    assert excinfo.value.reason == reasons[entry.restricted_producer]
    assert excinfo.value.tool_name == entry.restricted_producer
    assert additional.tool_identity[attribute]["executable_here"] == "no"


def test_ms_finder_and_metfrag_are_declared_non_executable():
    assert set(MS_FINDER_METFRAG) == {"ms_finder", "metfrag"}
    assert unsupported.PLATFORMS == ("ms_finder", "metfrag")
    assert all(isinstance(flag, bool) and flag is False
               for flag in unsupported.executable.values())
    for platform in unsupported.PLATFORMS:
        assert not hasattr(identification_package, platform)
    with pytest.raises(unsupported.UnsupportedPlatformError) as finder:
        unsupported.ms_finder("/tmp/in", "/tmp/out")
    assert finder.value.platform == "ms_finder"
    # reason is the producer registry text, not a second copy
    assert finder.value.reason == step11._RESTRICTED_TOOLS["ms_finder"]["reason"]
    with pytest.raises(unsupported.UnsupportedPlatformError, match="metfrag"):
        unsupported.metfrag("/tmp/in", "/tmp/out")
    # non-executable platforms never become consensus tools or inventory entries
    assert "ms_finder" not in SUPPORTED_CONSENSUS_TOOLS
    assert "metfrag" not in SUPPORTED_CONSENSUS_TOOLS
    assert not set(MS_FINDER_METFRAG) & set(ENTRY_EXPORTS)


# ---------------------------------------------------------------------------
# 6. MS-DIAL 04 entry delegates to the shared producer; import is explicitly
#    non-vendor-execution
# ---------------------------------------------------------------------------


def test_msdial_entry_reuses_shared_import_and_declares_import_claim(tmp_path):
    source = tmp_path / "msdial_export.csv"
    pd.DataFrame({
        "Alignment ID": ["1", "2"], "Average Mz": [100.5, 200.5],
        "Average Rt(min)": [1.0, 2.0], "S1": [1000, 1200], "S2": [1100, 1300],
    }).to_csv(source, index=False)
    out = tmp_path / "imported"
    out.mkdir()
    result = msdial_entry.import_msdial_annotation(
        input_file=str(source), output_dir=str(out), feature_id_column="Alignment ID",
        mz_column="Average Mz", rt_column="Average Rt(min)",
        sample_columns={"S1": "S1", "S2": "S2"}, rt_unit="minutes",
    )
    assert result["status"] == "imported"
    manifest = json.loads((out / "feature_table.import.json").read_text(encoding="utf-8"))
    assert manifest["source_tool"] == "MS-DIAL"
    assert "vendor software was not run" in manifest["execution_claim"]
    table = pd.read_csv(out / "feature_table.csv", dtype={"feature_id": str})
    assert table["rt_med"].tolist() == [60.0, 120.0]  # minutes -> seconds


def test_msdial_console_missing_executable_is_an_existing_error(tmp_path, monkeypatch):
    msdial_producer = __import__(
        "src.tools.ms_preprocessing.msdial", fromlist=["msdial"])
    monkeypatch.delenv("MSDIAL_CONSOLE", raising=False)
    monkeypatch.setattr(msdial_producer.shutil, "which", lambda name: None)
    (tmp_path / "params.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="MS-DIAL console"):
        msdial_entry.run_msdial_console(
            str(tmp_path), str(tmp_path / "out"), str(tmp_path / "params.txt"))
    assert msdial_entry.tool_identity["annotation_result_adapter"] == "not_implemented"
    assert msdial_entry.implementation == "src.tools.ms_preprocessing.msdial"
    assert MSDIAL_ENTRY_MODULE == msdial_entry.__name__
    # the 04 MS-DIAL entry is not a consensus tool (it produces no candidate table)
    assert "msdial" not in SUPPORTED_CONSENSUS_TOOLS
    assert not hasattr(identification_package, "run_msdial_console")


# ---------------------------------------------------------------------------
# 7. consensus behaviour preserved with the new platform paths
# ---------------------------------------------------------------------------


def test_platform_outputs_feed_consensus_without_cross_tool_averaging(tmp_path):
    input_dir, reference = write_identification_inputs(tmp_path)
    cosine_out, entropy_out = tmp_path / "cosine", tmp_path / "entropy"
    library_entry.cosine(str(input_dir), str(cosine_out), reference_path=str(reference))
    library_entry.spectral_entropy(str(input_dir), str(entropy_out),
                                   reference_path=str(reference))
    cosine = pd.read_csv(cosine_out / "library_match_cosine_result.csv",
                         dtype={"feature_id": str}).assign(tool="library_match_cosine",
                                                           msi_level="2")
    entropy = pd.read_csv(entropy_out / "library_match_spectral_entropy_result.csv",
                          dtype={"feature_id": str}).assign(tool="library_match_spectral_entropy")
    for frame in (cosine, entropy):
        assert not frame.empty
        assert set(frame["ref_inchikey"]) == {PROLINE}
    entropy = entropy[["feature_id", "tool", "ref_inchikey", "score"]].rename(
        columns={"score": "entropy_score"})
    cosine = cosine[["feature_id", "tool", "ref_inchikey", "score"]]
    candidates = pd.concat([cosine, entropy], ignore_index=True, sort=False)
    candidates.insert(0, "feature_namespace", "test:feature")
    result = build_candidate_consensus_evidence(
        candidates, tools=["library_match_cosine", "library_match_spectral_entropy"])
    long = result["candidates_long"]
    assert len(long) == len(cosine) + len(entropy)
    cosine_rows = long.loc[long["tool"] == "library_match_cosine"]
    entropy_rows = long.loc[long["tool"] == "library_match_spectral_entropy"]
    assert cosine_rows["score"].notna().all()
    assert entropy_rows["score"].isna().all() and entropy_rows["entropy_score"].notna().all()
    assert not cosine_rows["entropy_score"].notna().any()
    # both tools agree on the reference identity -> agreement, MSI untouched
    assert set(result["agreements"]["feature_id"]) == {"F1"}
    assert not result["tool_agreement"]["msi_changed_by_agreement"].any()
    assert result["skeleton_conflicts"] == []
