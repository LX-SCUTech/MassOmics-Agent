"""Focused offline tests for CFM-ID Docker/native runtime resolution (new file).

Covers the shared private resolver
``src.tools.identification._cfmid_runtime.resolve_runtime`` used by both the
producer (``cfm_id_annotation_impl``) and the planner
(``plan.runtime_capabilities.inspect_resources("CFM-ID")``):

A. backend mode: invalid mode fails; a forced backend never falls back
B. native discovery: ``sys.prefix/bin/cfm-id`` first, then PATH; matching
   ``share/cfm-id-*/cfmid4``; positive and negative ion models
C. model acceptance: missing/empty files, wrong ion, npsms family rejected
D. explicit overrides: ``MOA_CFMID_BIN`` / ``MOA_CFMID_MODEL_DIR`` exact
E. Docker compatibility: image layout, inspect result, absent docker
F. native invocation: argv order (IDs, top_k, tolerances, real model paths),
   ``cwd=cfmid_work``, no shell, output parsing and CSV schema
G. public signature preservation and planner observation (unknown, not proof)
H. Docker invocation still uses the image layout

Everything here is offline: no docker, no cfm-id, no network; every subprocess
and ``shutil.which`` call is monkeypatched.
"""

import csv
import inspect
import re
import shlex
import subprocess
import types
from pathlib import Path

import pytest

from plan import runtime_capabilities as runtime
from src.tools.identification import _cfmid_runtime as cfmrt
from src.tools.identification import _de_novo as producer
from src.tools.identification import cfmid as adapter

CFM_HEADER = ["Feature_ID", "Candidate_Rank", "Score", "Candidate_ID", "SMILES", "CFM_ID_raw"]
POS, NEG = "[M+H]+", "[M-H]-"
DOCKER_LAYOUT = "/trained_models_cfmid4.0"


def _touch_executable(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def _touch_model(root: Path, ionization: str, *, empty=False) -> Path:
    directory = root / ionization
    directory.mkdir(parents=True, exist_ok=True)
    for name in ("param_output.log", "param_config.txt"):
        (directory / name).write_text("" if empty else "fixture-model\n", encoding="utf-8")
    return directory


def _prefix(tmp_path: Path, name: str = "moa", version: str = "4.4.10", ions=(POS, NEG)) -> Path:
    prefix = tmp_path / name
    _touch_executable(prefix / "bin" / "cfm-id")
    for ion in ions:
        _touch_model(prefix / "share" / f"cfm-id-{version}" / cfmrt.CFMID_MODEL_SUBDIR, ion)
    return prefix


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    """No docker, no PATH cfm-id, no CFM-ID env vars, no usable sys.prefix."""
    monkeypatch.setattr(cfmrt.shutil, "which", lambda name: None)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(tmp_path / "no-such-prefix"))
    for key in ("MOA_CFMID_BACKEND", "MOA_CFMID_BIN", "MOA_CFMID_MODEL_DIR"):
        monkeypatch.delenv(key, raising=False)
    return cfmrt


def _fake_docker(monkeypatch, returncode: int = 0):
    """Make docker resolvable and image inspect return ``returncode``."""
    monkeypatch.setattr(cfmrt.shutil, "which",
                        lambda name: "/fixture/bin/docker" if name == "docker" else None)
    probe = lambda command, **kwargs: types.SimpleNamespace(
        returncode=returncode, stdout="", stderr="")
    monkeypatch.setattr(cfmrt.subprocess, "run", probe)
    monkeypatch.setattr(runtime, "_run_resource_probe", probe)


# ============================= A. backend mode =============================


def test_defaults_and_contract(isolated):
    assert cfmrt.CFMID_BACKENDS == ("auto", "docker", "native")
    assert cfmrt.CFMID_IMAGE == "wishartlab/cfmid:latest"
    assert cfmrt.CFMID_MODEL_FILES == ("param_output.log", "param_config.txt")
    with pytest.raises(cfmrt.CFMIDResolveError):
        cfmrt.resolve_runtime(POS)


def test_invalid_backend_mode_fails_clearly(isolated, monkeypatch):
    monkeypatch.setenv("MOA_CFMID_BACKEND", "podman")
    with pytest.raises(cfmrt.CFMIDResolveError, match="MOA_CFMID_BACKEND"):
        cfmrt.resolve_runtime(NEG)


def test_forced_docker_never_falls_back_to_native(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    monkeypatch.setenv("MOA_CFMID_BACKEND", "docker")
    with pytest.raises(cfmrt.CFMIDResolveError, match="docker"):
        cfmrt.resolve_runtime(POS)


def test_forced_native_never_falls_back_to_docker(isolated, monkeypatch):
    _fake_docker(monkeypatch)
    monkeypatch.setenv("MOA_CFMID_BACKEND", "native")
    with pytest.raises(cfmrt.CFMIDResolveError, match="native"):
        cfmrt.resolve_runtime(POS)


def test_auto_prefers_usable_docker_then_native(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    assert cfmrt.resolve_runtime(POS).backend == "native"
    _fake_docker(monkeypatch)
    assert cfmrt.resolve_runtime(POS).backend == "docker"


# ============================= B. native discovery =============================


@pytest.mark.parametrize("ionization", [POS, NEG])
def test_native_positive_and_negative_models(isolated, monkeypatch, tmp_path, ionization):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    observed = cfmrt.resolve_runtime(ionization)
    share = prefix / "share" / "cfm-id-4.4.10" / "cfmid4" / ionization
    assert observed.backend == "native"
    assert observed.executable == str(prefix / "bin" / "cfm-id")
    assert observed.param_output == str(share / "param_output.log")
    assert observed.param_config == str(share / "param_config.txt")
    assert DOCKER_LAYOUT not in observed.param_output
    assert observed.version == "4.4.10"
    assert observed.model_dir == str(share)


def test_native_prefix_binary_precedes_path(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    path_bin = _touch_executable(tmp_path / "other" / "bin" / "cfm-id")
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    monkeypatch.setattr(cfmrt.shutil, "which",
                        lambda name: str(path_bin) if name == "cfm-id" else None)
    assert cfmrt.resolve_runtime(POS).executable == str(prefix / "bin" / "cfm-id")


def test_native_path_binary_uses_its_own_prefix_models(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path, name="path-env")
    monkeypatch.setattr(cfmrt.sys, "prefix", str(tmp_path / "unrelated"))
    monkeypatch.setattr(cfmrt.shutil, "which",
                        lambda name: str(prefix / "bin" / "cfm-id") if name == "cfm-id" else None)
    observed = cfmrt.resolve_runtime(POS)
    assert observed.backend == "native"
    assert observed.model_dir.endswith(POS)
    assert observed.prefix == str(prefix.resolve())


def test_conda_docker_layout_is_not_native_models(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    docker_layout = prefix / "share" / "trained_models_cfmid4.0" / POS
    docker_layout.mkdir(parents=True)
    (docker_layout / "param_output.log").write_text("x")
    (docker_layout / "param_config.txt").write_text("x")
    (prefix / "share" / "cfm-id-4.4.10").rename(tmp_path / "moved")
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    with pytest.raises(cfmrt.CFMIDResolveError, match="native"):
        cfmrt.resolve_runtime(POS)


# ============================= C. model acceptance =============================


def test_missing_native_executable_fails(isolated):
    with pytest.raises(cfmrt.CFMIDResolveError, match="executable not found"):
        cfmrt.resolve_runtime(POS)


def test_native_prefix_without_models_fails(isolated, monkeypatch, tmp_path):
    prefix = tmp_path / "moa"
    _touch_executable(prefix / "bin" / "cfm-id")
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    with pytest.raises(cfmrt.CFMIDResolveError, match="models not observed"):
        cfmrt.resolve_runtime(POS)


@pytest.mark.parametrize("mutation", ["missing", "empty"])
def test_incomplete_model_files_rejected(isolated, monkeypatch, tmp_path, mutation):
    prefix = _prefix(tmp_path, ions=(POS,))
    model = prefix / "share" / "cfm-id-4.4.10" / "cfmid4" / POS
    if mutation == "missing":
        (model / "param_config.txt").unlink()
    else:
        (model / "param_output.log").write_text("")
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    with pytest.raises(cfmrt.CFMIDResolveError):
        cfmrt.resolve_runtime(POS)


def test_requested_ionization_model_must_exist(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path, ions=(POS,))
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    with pytest.raises(cfmrt.CFMIDResolveError, match=re.escape(NEG)):
        cfmrt.resolve_runtime(NEG)


def test_npsms_model_family_rejected(isolated, monkeypatch, tmp_path):
    prefix = tmp_path / "moa"
    _touch_executable(prefix / "bin" / "cfm-id")
    _touch_model(prefix / "share" / "cfm-id-4.4.10" / cfmrt.CFMID_MODEL_SUBDIR, "npsms[positive]")
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    with pytest.raises(cfmrt.CFMIDResolveError):
        cfmrt.resolve_runtime(POS)
    with pytest.raises(cfmrt.CFMIDResolveError):
        cfmrt.resolve_runtime("npsms[positive]")


def test_unsupported_ionization_rejected(isolated):
    with pytest.raises(cfmrt.CFMIDResolveError, match="ionization"):
        cfmrt.resolve_runtime("[M+Na]+")


# ============================= D. explicit overrides =============================


def test_explicit_binary_must_be_usable_executable(isolated, monkeypatch, tmp_path):
    invalid = tmp_path / "not-executable-cfm-id"
    invalid.write_text("x", encoding="utf-8")
    monkeypatch.setenv("MOA_CFMID_BIN", str(invalid))
    _fake_docker(monkeypatch)  # even a usable Docker image must not replace the forced path
    with pytest.raises(cfmrt.CFMIDResolveError, match="MOA_CFMID_BIN"):
        cfmrt.resolve_runtime(POS)


def test_explicit_model_dir_must_contain_requested_ion(isolated, monkeypatch, tmp_path):
    binary = _touch_executable(tmp_path / "bin" / "cfm-id")
    models = tmp_path / "models"
    _touch_model(models, POS)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(tmp_path / "no-such-prefix"))
    monkeypatch.setenv("MOA_CFMID_BIN", str(binary))
    monkeypatch.setenv("MOA_CFMID_MODEL_DIR", str(models))
    assert cfmrt.resolve_runtime(POS).model_dir == str(models / POS)
    with pytest.raises(cfmrt.CFMIDResolveError, match="MOA_CFMID_MODEL_DIR"):
        cfmrt.resolve_runtime(NEG)


def test_explicit_model_dir_missing_is_error_not_discovery(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    monkeypatch.setenv("MOA_CFMID_MODEL_DIR", str(tmp_path / "absent"))
    with pytest.raises(cfmrt.CFMIDResolveError, match="not a directory"):
        cfmrt.resolve_runtime(POS)


# ============================= E. Docker compatibility =============================


def test_docker_image_layout_and_inspect(isolated, monkeypatch):
    calls = []
    monkeypatch.setattr(cfmrt.shutil, "which",
                        lambda name: "/fixture/bin/docker" if name == "docker" else None)
    monkeypatch.setattr(cfmrt.subprocess, "run",
                        lambda command, **kwargs: (calls.append((command, kwargs)),
                                                   types.SimpleNamespace(returncode=0,
                                                                         stdout="", stderr=""))[1])
    observed = cfmrt.resolve_runtime(NEG)
    assert observed.backend == "docker"
    assert observed.image == cfmrt.CFMID_IMAGE
    assert observed.param_output == f"{DOCKER_LAYOUT}/[M-H]-/param_output.log"
    assert observed.param_config == f"{DOCKER_LAYOUT}/[M-H]-/param_config.txt"
    assert observed.model_dir is None and observed.version is None
    assert calls[0][0] == ["/fixture/bin/docker", "image", "inspect", cfmrt.CFMID_IMAGE]
    assert "shell" not in calls[0][1]


def test_missing_docker_image_is_unavailable(isolated, monkeypatch):
    _fake_docker(monkeypatch, 1)
    with pytest.raises(cfmrt.CFMIDResolveError, match="not accessible"):
        cfmrt.resolve_runtime(POS)


def test_docker_inspect_timeout_is_not_treated_as_usable(isolated, monkeypatch):
    monkeypatch.setattr(cfmrt.shutil, "which", lambda name: "/fixture/bin/docker")

    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(cfmrt.subprocess, "run", timeout)
    monkeypatch.setattr(runtime, "_run_resource_probe", timeout)
    # The producer refuses to run (unconfirmed runtime) ...
    with pytest.raises(cfmrt.CFMIDRuntimeUnconfirmed, match="inspection not completed"):
        cfmrt.resolve_runtime(POS)
    # ... while the planner reports the unconfirmed state as unknown, not available.
    observed = runtime.inspect_tool("CFM-ID")
    assert observed.status == "unknown"
    assert "not confirmed" in observed.reasons[0]


# ============================= F. native invocation =============================


def _cfmid_inputs(tmp_path: Path, *, title: str = "feature_1", ce: str = "20") -> tuple[Path, Path]:
    in_dir = tmp_path / "in"
    out_dir = tmp_path / "out"
    in_dir.mkdir()
    (in_dir / "differential_spectra.mgf").write_text(
        f"BEGIN IONS\nTITLE={title}\nPEPMASS=195.087\nCHARGE=1+\nCE={ce}\n"
        "100.0 500\n50.0 100\nEND IONS\n",
        encoding="utf-8",
    )
    (in_dir / "differential_feature_table.csv").write_text(
        f"Feature_ID,mz\n{title},195.087\n", encoding="utf-8"
    )
    (in_dir / "cfmid_candidates.csv").write_text(
        "Feature_ID,SMILES,Candidate_ID\n"
        f"{title},CC(C(=O)O)N,C00041\n"
        f"{title},C1CC(=O)NC1,C00031\n",
        encoding="utf-8",
    )
    return in_dir, out_dir


def test_native_producer_argv_cwd_and_output_schema(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    in_dir, out_dir = _cfmid_inputs(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append((list(command), dict(kwargs)))
        (Path(kwargs["cwd"]) / "out_0.txt").write_text(
            "1 0.75 C00031 C1CC(=O)NC1\n2 0.25 C00041 CC(C(=O)O)N\n", encoding="utf-8")
        return types.SimpleNamespace(returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(producer.subprocess, "run", fake_run)
    producer.cfm_id_annotation_impl(str(in_dir), str(out_dir), ionization=NEG, top_k=3)

    command, kwargs = calls[0]
    share = prefix / "share" / "cfm-id-4.4.10" / "cfmid4" / NEG
    assert command == [
        str(prefix / "bin" / "cfm-id"),
        "spec_0.txt", "NO_ID", "cand_0.txt", "3",
        "10", "0.01", "0.001",
        str(share / "param_output.log"), str(share / "param_config.txt"),
        "Dice", "1", "out_0.txt",
    ]
    workdir = out_dir / "cfmid_work"
    assert kwargs["cwd"] == str(workdir)
    assert kwargs["timeout"] == 3600
    assert "shell" not in kwargs and "env" not in kwargs
    assert (workdir / "spec_0.txt").read_text(encoding="utf-8").splitlines()[0].endswith(" med")
    assert (workdir / "cand_0.txt").read_text(encoding="utf-8").splitlines() == [
        "C00041 CC(C(=O)O)N", "C00031 C1CC(=O)NC1",
    ]
    with open(out_dir / "cfm_id_annotation_result.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == CFM_HEADER
    assert rows[1] == ["feature_1", "1", "0.75", "C00031", "C1CC(=O)NC1",
                       "1 0.75 C00031 C1CC(=O)NC1\n2 0.25 C00041 CC(C(=O)O)N"]
    assert rows[2][:5] == ["feature_1", "2", "0.25", "C00041", "CC(C(=O)O)N"]
    assert (workdir / "spec_0.txt").is_file()  # inputs preserved, not deleted


def test_native_producer_positive_models(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    in_dir, out_dir = _cfmid_inputs(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(list(command))
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(producer.subprocess, "run", fake_run)
    producer.cfm_id_annotation_impl(str(in_dir), str(out_dir))
    share = str(prefix / "share" / "cfm-id-4.4.10" / "cfmid4" / POS)
    assert calls[0][-5:-3] == [share + "/param_output.log", share + "/param_config.txt"]


def test_native_nonzero_exit_is_recorded_not_fabricated(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    in_dir, out_dir = _cfmid_inputs(tmp_path)
    monkeypatch.setattr(producer.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(returncode=2, stdout="", stderr="boom"))
    producer.cfm_id_annotation_impl(str(in_dir), str(out_dir))
    with open(out_dir / "cfm_id_annotation_result.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == CFM_HEADER
    assert rows[1][:5] == ["feature_1", "", "", "", ""]
    assert rows[1][5].startswith("ERROR:")


def test_native_empty_ranking_is_recorded_as_silent_failure(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    in_dir, out_dir = _cfmid_inputs(tmp_path)
    monkeypatch.setattr(producer.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="no output", stderr=""))
    producer.cfm_id_annotation_impl(str(in_dir), str(out_dir), ionization=POS)
    with open(out_dir / "cfm_id_annotation_result.csv", encoding="utf-8", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[1][5].startswith("NO_RANKED_OUTPUT")


def test_producer_reports_unresolved_runtime_before_analysis(isolated, monkeypatch, tmp_path):
    in_dir, out_dir = _cfmid_inputs(tmp_path)

    def unexpected(*args, **kwargs):
        raise AssertionError("cfm-id must not run without a resolved runtime")

    monkeypatch.setattr(producer.subprocess, "run", unexpected)
    with pytest.raises(FileNotFoundError, match="CFM-ID runtime unavailable"):
        producer.cfm_id_annotation_impl(str(in_dir), str(out_dir))
    assert not (out_dir / "cfm_id_annotation_result.csv").exists()


def test_producer_rejects_invalid_explicit_candidate_before_runtime(monkeypatch, tmp_path):
    in_dir, out_dir = _cfmid_inputs(tmp_path)

    def unexpected(*args, **kwargs):
        raise AssertionError("explicit missing candidate_csv must fail first")

    monkeypatch.setattr(producer, "_resolve_cfmid_runtime", unexpected)
    with pytest.raises(FileNotFoundError, match="候选文件不存在"):
        producer.cfm_id_annotation_impl(
            str(in_dir), str(out_dir), candidate_csv=str(tmp_path / "absent.csv"))


def test_docker_producer_command_still_uses_image_layout(isolated, monkeypatch, tmp_path):
    in_dir, out_dir = _cfmid_inputs(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append((list(command), dict(kwargs)))
        if command[1:3] == ["image", "inspect"]:  # resolver image check
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        (out_dir / "cfmid_work" / "out_0.txt").write_text("1 0.9 C00041 CC(C(=O)O)N\n")
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(cfmrt.shutil, "which",
                        lambda name: "/fixture/bin/docker" if name == "docker" else None)
    monkeypatch.setattr(producer.subprocess, "run", fake_run)
    producer.cfm_id_annotation_impl(str(in_dir), str(out_dir), ionization=POS)

    docker_runs = [c for c, _ in calls if c[1:2] == ["run"]]
    assert len(docker_runs) == 1
    command = docker_runs[0]
    workdir = out_dir / "cfmid_work"
    assert command[:5] == ["/fixture/bin/docker", "run", "--rm", "-v", f"{workdir}:/cfmid/public/"]
    assert command[5] == cfmrt.CFMID_IMAGE
    assert command[6:8] == ["sh", "-c"]
    inner = command[8]
    inner_args = shlex.split(inner.split("; ", 1)[1])
    assert inner_args[:5] == ["cfm-id", "spec_0.txt", "NO_ID", "cand_0.txt", "5"]
    assert f"'{DOCKER_LAYOUT}/{POS}/param_output.log'" in inner
    assert inner_args[-4:] == [f"{DOCKER_LAYOUT}/{POS}/param_config.txt", "Dice", "1", "out_0.txt"]
    assert all("cwd" not in kwargs for c, kwargs in calls if c[1:2] == ["run"])


# ============================= G. signature + planner =============================


def test_public_signature_preserved():
    params = inspect.signature(producer.cfm_id_annotation_impl).parameters
    assert list(params) == ["input_dir", "output_dir", "ionization", "top_k", "candidate_csv",
                            "timeout", "ppm_tol", "abs_tol", "prune_thresh"]
    assert params["ionization"].default == "[M+H]+"
    assert params["top_k"].default == 5
    assert params["candidate_csv"].default is None
    assert params["timeout"].default == 3600
    assert params["ppm_tol"].default == 10.0
    assert params["abs_tol"].default == 0.01
    assert params["prune_thresh"].default == 0.001
    assert adapter.cfm_id_annotation is producer.cfm_id_annotation_impl
    assert producer.CFMID_IMAGE == cfmrt.CFMID_IMAGE


def test_planner_reports_native_prerequisites_as_unknown(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    for name in ("CFM-ID", "identification_cfmid"):
        observed = runtime.inspect_tool(name, parameters={"ionization": NEG})
        assert observed.status == "unknown"
        assert observed.executable == str(prefix / "bin" / "cfm-id")
        assert observed.backend == "Docker/native CFM-ID"
        assert "not tested" in observed.reasons[0]


def test_planner_reports_positive_model_by_default(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path, ions=(POS,))
    monkeypatch.setattr(cfmrt.sys, "prefix", str(prefix))
    assert runtime.inspect_tool("CFM-ID").status == "unknown"
    assert runtime.inspect_tool("CFM-ID", parameters={"ionization": NEG}).status == "unavailable"


def test_planner_reports_docker_image_as_unknown(isolated, monkeypatch):
    _fake_docker(monkeypatch, 0)
    observed = runtime.inspect_tool("CFM-ID")
    assert observed.status == "unknown"
    assert observed.executable == "/fixture/bin/docker"
    assert cfmrt.CFMID_IMAGE in observed.reasons[0]


def test_planner_reports_missing_docker_and_native_as_unavailable(isolated):
    observed = runtime.inspect_tool("CFM-ID")
    assert observed.status == "unavailable"
    assert observed.executable is None
    assert "docker not found on PATH" in " ".join(observed.reasons)
    assert "native" in " ".join(observed.reasons)


def test_planner_surfaces_invalid_explicit_override(isolated, monkeypatch):
    monkeypatch.setenv("MOA_CFMID_BIN", "/fixture/absent-cfm-id")
    observed = runtime.inspect_tool("CFM-ID")
    assert observed.status == "unavailable"
    assert "MOA_CFMID_BIN" in " ".join(observed.reasons)


def test_planner_rejects_missing_candidate_csv_before_resolution(isolated, monkeypatch, tmp_path):
    def unexpected(*args, **kwargs):
        raise AssertionError("known missing candidate_csv should fail before runtime probing")

    monkeypatch.setattr(cfmrt, "resolve_runtime", unexpected)
    observed = runtime.inspect_tool("CFM-ID", parameters={"candidate_csv": str(tmp_path / "missing.csv")})
    assert observed.status == "unavailable"
    assert "candidate_csv" in observed.reasons[0]


def test_auto_can_use_native_after_docker_probe_timeout(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    monkeypatch.setattr(cfmrt.sys, 'prefix', str(prefix))
    monkeypatch.setattr(cfmrt.shutil, 'which', lambda name: '/fixture/docker' if name == 'docker' else None)
    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, 5)
    assert cfmrt.resolve_runtime(POS, run=timeout).backend == 'native'


def test_valid_explicit_binary_selects_native_even_with_docker(isolated, monkeypatch, tmp_path):
    prefix = _prefix(tmp_path)
    _fake_docker(monkeypatch)
    monkeypatch.setenv('MOA_CFMID_BIN', str(prefix / 'bin/cfm-id'))
    assert cfmrt.resolve_runtime(POS).backend == 'native'


def test_explicit_docker_models_are_mounted_readonly(isolated, monkeypatch, tmp_path):
    _fake_docker(monkeypatch)
    models = tmp_path / 'models with spaces'
    _touch_model(models, POS)
    monkeypatch.setenv('MOA_CFMID_MODEL_DIR', str(models))
    observed = cfmrt.resolve_runtime(POS)
    command = producer._docker_cfmid_command(observed, '/work', ['spec_0.txt'])
    mount = str(models / POS)
    assert f'{mount}:{mount}:ro' in command
    assert command[0] == '/fixture/bin/docker'
