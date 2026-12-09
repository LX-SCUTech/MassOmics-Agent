import importlib
import os
import pickle
import sys
import types
from pathlib import Path

import pytest

import src.tools._shared as shared
import src.tools.step10_library_matching as step10
import src.tools.step11_de_novo_identification as step11


TARGET_SOURCES = [
    "src/tools/_shared.py",
    "src/tools/step1_format_conversion.py",
    "src/tools/step3_redundant_feature_filtering.py",
    "src/tools/step6_missing_value_imputation.py",
    "src/tools/step7_batch_effect_correction.py",
    "src/tools/step8_statistical_analysis.py",
    "src/tools/step10_library_matching.py",
    "src/tools/step11_de_novo_identification.py",
    "src/tools/step13_enrichment_analysis.py",
    "src/tools/step14_pathway_analysis.py",
    "src/tools/XCMS.py",
]


def test_msconvert_uses_native_binary_without_calling_docker(monkeypatch, tmp_path):
    from src.tools import ProteoWizard

    native = tmp_path / "msconvert"
    native.write_text("#!/bin/sh\nexit 0\n")
    native.chmod(0o755)
    monkeypatch.delenv("MOA_MSCONVERT_PATH", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python"))
    monkeypatch.setattr(ProteoWizard.shutil, "which", lambda name: str(native) if name == "msconvert" else None)

    def unexpected_docker(*args, **kwargs):
        pytest.fail("An installed native msconvert must not require Docker")

    monkeypatch.setattr(ProteoWizard.subprocess, "run", unexpected_docker)
    assert ProteoWizard._resolve_msconvert_exec() == ("local", str(native))


def test_msconvert_missing_docker_reports_unavailable(monkeypatch):
    from src.tools import ProteoWizard

    monkeypatch.setattr(ProteoWizard, "_docker_image_verified", False)
    monkeypatch.setattr(ProteoWizard.shutil, "which", lambda name: None)
    assert ProteoWizard._verify_docker_image() is False


def test_msconvert_finds_selected_python_environment(monkeypatch, tmp_path):
    from src import platform_utils

    native = tmp_path / "bin" / "msconvert"
    native.parent.mkdir()
    native.write_text("#!/bin/sh\nexit 0\n")
    native.chmod(0o755)
    monkeypatch.delenv("MOA_MSCONVERT_PATH", raising=False)
    monkeypatch.setattr(platform_utils.sys, "executable", str(tmp_path / "bin" / "python"))
    monkeypatch.setattr(platform_utils.shutil, "which", lambda name: None)
    assert platform_utils.resolve_msconvert() == str(native)


def test_msconvert_keeps_docker_route_when_native_is_absent(monkeypatch):
    from src import platform_utils
    from src.tools import ProteoWizard

    monkeypatch.setattr(platform_utils, "resolve_msconvert", lambda: None)
    monkeypatch.setattr(ProteoWizard, "_verify_docker_image", lambda: True)
    assert ProteoWizard._resolve_msconvert_exec() == ("docker", ProteoWizard._MSCONVERT_DOCKER_IMAGE)


def test_native_conversion_uses_absolute_paths(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from src.tools import ProteoWizard

    monkeypatch.chdir(tmp_path)
    source = tmp_path / "input"
    source.mkdir()
    (source / "sample.raw").write_bytes(b"fixture")
    link = tmp_path / "input-link"
    link.mkdir()
    (link / "sample.raw").symlink_to(source / "sample.raw")
    monkeypatch.setattr(ProteoWizard, "_resolve_msconvert_exec", lambda: ("local", "/fixture/msconvert"))
    calls = []

    def convert(command, **kwargs):
        calls.append(command)
        assert command[1] == str(source / "sample.raw")
        assert command[command.index("-o") + 1] == str(tmp_path / "output")
        filename = command[command.index("--outfile") + 1]
        assert filename == "sample.mzML"
        (tmp_path / "output" / filename).write_text(
            '<mzML xmlns="http://psi.hupo.org/ms/mzml"><run><spectrumList count="1">'
            '<spectrum id="scan=1"/></spectrumList></run></mzML>')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(ProteoWizard.subprocess, "run", convert)
    ProteoWizard.convert_raw_to_mzml_msconvert_impl("input-link", "output")
    assert len(calls) == 1
    from src.tools.shared.conversion._mzml_validation import validate_mzml
    assert validate_mzml(tmp_path / "output" / "sample.mzML") == 1


def test_target_runtime_sources_have_no_account_specific_paths():
    root = Path(__file__).resolve().parents[1]
    forbidden = (str(Path("/data2/luxiang")), str(Path("/home/luxiang")), str(Path("/home/lizhengyan")))
    for relative_path in TARGET_SOURCES:
        module_name = relative_path.removesuffix(".py").replace("/", ".")
        source = Path(importlib.import_module(module_name).__file__)
        text = source.read_text(encoding="utf-8")
        assert not any(prefix in text for prefix in forbidden), relative_path


def test_find_rscript_uses_conda_prefix_before_path(monkeypatch, tmp_path):
    conda_prefix = tmp_path / "conda"
    rscript = conda_prefix / "bin" / "Rscript"
    rscript.parent.mkdir(parents=True)
    rscript.write_text("#!/bin/sh\n", encoding="utf-8")
    rscript.chmod(0o755)
    monkeypatch.delenv("R_B_SCRIPT", raising=False)
    monkeypatch.setenv("CONDA_PREFIX", str(conda_prefix))
    monkeypatch.setattr(shared.shutil, "which", lambda _name: "/usr/bin/Rscript")
    assert shared._find_rscript() == str(rscript)


def test_find_rscript_follows_symlinked_python_environment(monkeypatch, tmp_path):
    environment = tmp_path / "env"
    python = environment / "bin" / "python"
    rscript = environment / "bin" / "Rscript"
    python.parent.mkdir(parents=True)
    python.write_text("#!/bin/sh\n", encoding="utf-8")
    rscript.write_text("#!/bin/sh\n", encoding="utf-8")
    python.chmod(0o755)
    rscript.chmod(0o755)
    link = tmp_path / "venv" / "bin" / "python"
    link.parent.mkdir(parents=True)
    link.symlink_to(python)

    monkeypatch.delenv("R_B_SCRIPT", raising=False)
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setattr(shared.sys, "prefix", str(tmp_path / "venv"))
    monkeypatch.setattr(shared.sys, "executable", str(link))
    monkeypatch.setattr(shared.shutil, "which", lambda _name: None)

    assert shared._find_rscript() == str(rscript)


def test_r_library_resolution_honors_configured_order(monkeypatch, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    dedicated = tmp_path / "dedicated"
    user_lib = tmp_path / "user"
    for path in (first, second, dedicated, user_lib):
        path.mkdir()
    monkeypatch.setenv("MOA_R_LIBS", os.pathsep.join((str(first), str(second))))
    monkeypatch.setenv("MOA_RLIB_B", str(dedicated))
    monkeypatch.setenv("R_LIBS_USER", str(user_lib))

    resolved = shared._resolve_r_libs()

    assert resolved[:4] == [str(first), str(second), str(dedicated), str(user_lib)]
    assert all(Path(path).is_dir() for path in resolved)
    prefix = shared._r_libpaths_prefix()
    assert prefix.startswith('.libPaths(c("')
    assert all(path.replace(os.sep, "/") in prefix for path in resolved)


def test_blink_model_environment_is_used_before_repository_discovery(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, "blink", types.ModuleType("blink"))
    configured = tmp_path / "positive.pickle"
    configured.write_bytes(pickle.dumps({"model": "configured"}))
    monkeypatch.setenv("MOA_BLINK_POS_MODEL", str(configured))

    resource, mode, reason = step10._load_blink(None, None, "positive")

    assert mode == "blink_pretrained"
    assert resource is not None and resource[1] == {"model": "configured"}
    assert reason == str(configured)


def test_deepmass_uses_configured_host_mounts_and_stable_container_targets(
    monkeypatch, tmp_path
):
    input_dir = tmp_path / "input"
    output_dir = tmp_path / "output"
    model_dir = tmp_path / "model"
    data_dir = tmp_path / "data"
    input_dir.mkdir()
    model_dir.mkdir()
    data_dir.mkdir()
    (input_dir / "differential_spectra.mgf").write_text(
        "BEGIN IONS\nTITLE=f1\nPEPMASS=100\nCHARGE=1+\n50 10\nEND IONS\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DEEPMASS_MODEL_DIR", str(model_dir))
    monkeypatch.setenv("DEEPMASS_DATA_DIR", str(data_dir))
    monkeypatch.setenv("DEEPMASS_IMAGE", "configured/deepmass:1")
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(step11.subprocess, "run", fake_run)
    step11.deepmass_annotation_impl(str(input_dir), str(output_dir), timeout=30)

    cmd = calls[0]
    assert f"{model_dir}:/app/model:ro" in cmd
    assert f"{data_dir}:/app/data:ro" in cmd
    assert "configured/deepmass:1" in cmd


def test_deepmass_missing_configured_directory_fails_before_docker(monkeypatch, tmp_path):
    input_dir = tmp_path / "input"
    input_dir.mkdir()
    (input_dir / "differential_spectra.mgf").write_text(
        "BEGIN IONS\nTITLE=f1\nPEPMASS=100\n50 10\nEND IONS\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("DEEPMASS_MODEL_DIR", str(tmp_path / "missing-model"))
    monkeypatch.setenv("DEEPMASS_DATA_DIR", str(tmp_path / "missing-data"))
    monkeypatch.setattr(
        step11.subprocess,
        "run",
        lambda *_args, **_kwargs: pytest.fail("Docker must not run for invalid mounts"),
    )

    with pytest.raises(FileNotFoundError, match="DEEPMASS_MODEL_DIR"):
        step11.deepmass_annotation_impl(str(input_dir), str(tmp_path / "output"))
