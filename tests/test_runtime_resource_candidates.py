"""Resource-bound candidate gates observe real producer paths without running analysis."""
from subprocess import TimeoutExpired
from types import SimpleNamespace

import pytest

from plan import runtime_capabilities as runtime
from src.type_planner import TypePlanner, runtime_available


MODEL_PARAMETERS = {
    "Spec2Vec": "spec2vec_model_path",
    "MS2DeepScore": "ms2deepscore_model_path",
    "MS-BERT": "msbert_model_dir",
    "BLINK": "blink_pos_model",
}


def _entry(name):
    from src.tool_catalog import CATALOG_ENTRIES

    if name in MODEL_PARAMETERS:
        # These model implementations remain private backups. Exercise their
        # resource gates without presenting a fixture as a published entry.
        assert all(name not in [entry["keyword"], *entry.get("aliases", []),
                                *entry["mcp_tools"]] for entry in CATALOG_ENTRIES)
        return {"keyword": name, "support_status": "supported", "mcp_tools": [],
                "primary_input": {"parameter": "input_dir", "artifact_type": "spectra_directory"},
                "primary_output": {"parameter": "output_dir", "artifact_type": "annotated_compound_directory"}}
    public_name = {"SIRIUS": "identification_sirius", "CFM-ID": "identification_cfmid"}.get(name, name)
    return next(entry for entry in CATALOG_ENTRIES if public_name in entry["mcp_tools"])


@pytest.mark.parametrize("name", MODEL_PARAMETERS)
def test_missing_model_dependency_excludes_executable_candidate(monkeypatch, name):
    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda module: None)
    observed = runtime.inspect_tool(name)
    assert observed.status == "unavailable"
    assert "Missing Python dependencies" in observed.reasons[0]
    assert not runtime_available(_entry(name))
    assert name not in TypePlanner([_entry(name)]).available({"spectra_directory"})
    assert name not in TypePlanner([_entry(name)]).reachable({"spectra_directory"})


@pytest.fixture
def matching_resources(monkeypatch, tmp_path):
    from src.tools.identification import _library_matching as producer

    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda module: object())
    monkeypatch.setattr(producer, "_repo_root", lambda: str(tmp_path))
    monkeypatch.delenv("MOA_BLINK_POS_MODEL", raising=False)
    monkeypatch.delenv("MOA_BLINK_NEG_MODEL", raising=False)
    return producer


@pytest.mark.parametrize("name", MODEL_PARAMETERS)
def test_present_dependencies_with_absent_weights_still_exclude_candidate(matching_resources, name):
    observed = runtime.inspect_tool(name)
    assert observed.status == "unavailable"
    assert "model" in " ".join(observed.reasons).lower() or "checkpoint" in " ".join(observed.reasons).lower()
    assert not runtime_available(_entry(name))


def _checkpoint(path):
    path.mkdir()
    for filename in ("config.json", "model.safetensors", "tokenizer.json"):
        (path / filename).write_text("fixture")


@pytest.mark.parametrize("name", MODEL_PARAMETERS)
def test_explicit_resources_admit_conditionally_without_claiming_model_execution(
    matching_resources, tmp_path, name,
):
    model = tmp_path / "custom-model"
    if name == "MS-BERT":
        _checkpoint(model)
    else:
        model.write_bytes(b"not-loaded-by-preflight")
    parameters = {MODEL_PARAMETERS[name]: str(model)}
    observed = runtime.inspect_tool(name, parameters=parameters)
    assert observed.status == "unknown"
    assert "not tested" in " ".join(observed.reasons)
    assert str(model) in " ".join(observed.reasons)
    assert runtime_available(_entry(name), parameters)
    # The arbitrary fixture bytes cannot be accepted as a successfully loaded model.
    assert observed.status != "available"


@pytest.mark.parametrize("name,relative", [
    ("Spec2Vec", "models/spec2vec/spec2vec_AllPositive_ratio05_filtered_201101_iter_15.model"),
    ("MS2DeepScore", "models/ms2deepscore/ms2deepscore_model.pt"),
])
def test_default_model_search_matches_producer_fallback_order(matching_resources, tmp_path, name, relative):
    model = tmp_path / relative
    model.parent.mkdir(parents=True)
    model.write_bytes(b"fixture")
    observed = runtime.inspect_tool(name, parameters={MODEL_PARAMETERS[name]: str(tmp_path / "absent")})
    assert observed.status == "unknown"
    assert str(model) in observed.reasons[0]
    assert runtime_available(_entry(name))


def test_msbert_checkpoint_requires_configuration_weights_and_tokenizer(matching_resources, tmp_path):
    path = tmp_path / "models/msbert"
    path.mkdir(parents=True)
    (path / "config.json").write_text("{}")
    assert runtime.inspect_tool("MS-BERT").status == "unavailable"
    (path / "model.safetensors").write_bytes(b"fixture")
    assert runtime.inspect_tool("MS-BERT").status == "unavailable"
    (path / "tokenizer_config.json").write_text("{}")
    assert runtime.inspect_tool("MS-BERT").status == "unknown"


def test_blink_checks_requested_polarity_and_real_environment_override(matching_resources, monkeypatch, tmp_path):
    negative = tmp_path / "negative.pickle"
    negative.write_bytes(b"fixture")
    monkeypatch.setenv("MOA_BLINK_NEG_MODEL", str(negative))
    assert runtime.inspect_tool("BLINK").status == "unavailable"
    assert runtime.inspect_tool("BLINK", parameters={"ion_mode": "negative"}).status == "unknown"
    assert runtime.inspect_tool("BLINK", parameters={
        "ion_mode": "negative", "blink_neg_model": str(tmp_path / "invalid-explicit"),
    }).status == "unavailable"


@pytest.mark.parametrize("name", ["HMDB", "BioCyc"])
def test_pathway_resource_absence_and_explicit_override_use_producer_resolver(monkeypatch, tmp_path, name):
    from src.tools.pathway_enrichment import _database_ora as producer

    monkeypatch.setattr(producer, "_DB_FILE_DIR", str(tmp_path))
    monkeypatch.setattr(producer, "_get_rscript", lambda: "/fixture/Rscript")
    monkeypatch.setattr(runtime, "_run_resource_probe", lambda *args, **kwargs: SimpleNamespace(returncode=0))
    observed = runtime.inspect_tool(name)
    assert observed.status == "unavailable"
    assert str(tmp_path / (name.lower() + "_pathway.tsv")) in observed.reasons[0]
    entry = _entry("pathway_enrichment_ora")
    selection = {"backend": "clusterprofiler", "database": name.lower()}
    assert not runtime_available(entry, selection)
    mapping = tmp_path / "custom.tsv"
    mapping.write_text("C1\tpathway\n")
    parameters = {**selection, name.lower() + "_pathway_tsv": str(mapping)}
    assert runtime.inspect_tool(name, parameters=parameters).status == "unknown"
    assert runtime_available(entry, parameters)
    parameters[name.lower() + "_pathway_tsv"] = str(tmp_path / "missing.tsv")
    assert runtime.inspect_tool(name, parameters=parameters).status == "unavailable"


def test_sirius_observes_producer_launcher_resolution_and_explicit_parameter(monkeypatch):
    from src.tools.identification import _de_novo as producer

    calls = []

    def resolve(explicit):
        calls.append(explicit)
        return explicit if explicit == "/fixture/sirius" else None

    monkeypatch.setattr(producer, "_find_sirius", resolve)
    assert runtime.inspect_tool("SIRIUS").status == "unavailable"
    assert not runtime_available(_entry("SIRIUS"))
    parameters = {"sirius_bin": "/fixture/sirius"}
    observed = runtime.inspect_tool("identification_sirius", parameters=parameters)
    assert observed.status == "unknown"
    assert observed.executable == "/fixture/sirius"
    assert "annotation not tested" in observed.reasons[0]
    assert calls[-1] == "/fixture/sirius"
    assert runtime_available(_entry("SIRIUS"), parameters)


@pytest.mark.parametrize("image_exit,expected", [(1, "unavailable"), (0, "unknown")])
def test_cfmid_inspects_required_local_image_without_pulling_or_running(monkeypatch, image_exit, expected):
    from src.tools.identification._de_novo import CFMID_IMAGE

    monkeypatch.setenv("MOA_CFMID_BACKEND", "docker")
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/fixture/docker" if name == "docker" else None)
    calls = []

    def inspect(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=image_exit)

    monkeypatch.setattr(runtime, "_run_resource_probe", inspect)
    assert runtime.inspect_tool("CFM-ID").status == expected
    assert runtime.inspect_tool("identification_cfmid").status == expected
    assert runtime_available(_entry("CFM-ID")) is (expected != "unavailable")
    assert all(command == ["/fixture/docker", "image", "inspect", CFMID_IMAGE] for command, _ in calls)
    assert all(kwargs["timeout"] <= 5 for _, kwargs in calls)


def test_cfmid_missing_docker_is_unavailable_and_timeout_is_unknown(monkeypatch):
    monkeypatch.setenv("MOA_CFMID_BACKEND", "docker")
    monkeypatch.setattr(runtime.shutil, "which", lambda name: None)
    assert runtime.inspect_tool("CFM-ID").status == "unavailable"
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/fixture/docker")

    def timeout(command, **kwargs):
        raise TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr(runtime, "_run_resource_probe", timeout)
    assert runtime.inspect_tool("CFM-ID").status == "unknown"


def test_mummichog_optional_official_package_and_internal_resource_conditions(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime, "__file__", str(tmp_path / "plan/runtime_capabilities.py"))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: None)
    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda module: None if module == "mummichog" else object())
    assert runtime.inspect_tool("mummichog").status == "unavailable"
    mapping = tmp_path / "database_file/compound_pathway.tsv"
    mapping.parent.mkdir()
    mapping.write_text("C00001\tpathway\n")
    for name in ("mummichog", "pathway_enrichment_mummichog"):
        observed = runtime.inspect_tool(name)
        assert observed.status == "unknown"
        assert "input KEGG mapping and analysis not tested" in observed.reasons[0]
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/fixture/mummichog")
    observed = runtime.inspect_tool("mummichog")
    assert observed.status == "unknown"
    assert observed.backend == "official mummichog"


def test_unknown_unrelated_condition_retains_candidate_gate():
    entry = {"keyword": "unregistered-new-backend", "support_status": "supported", "mcp_tools": []}
    assert runtime.inspect_tool(entry["keyword"]).status == "unknown"
    assert runtime_available(entry)


def test_explicit_cfmid_missing_candidate_file_fails_before_image_inspection(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime.shutil, "which", lambda name: "/fixture/docker")

    def unexpected(*args, **kwargs):
        raise AssertionError("known missing candidate_csv should fail before Docker inspection")

    monkeypatch.setattr(runtime, "_run_resource_probe", unexpected)
    observed = runtime.inspect_tool("CFM-ID", parameters={"candidate_csv": str(tmp_path / "missing.csv")})
    assert observed.status == "unavailable"
    assert "candidate_csv" in observed.reasons[0]


@pytest.mark.parametrize("exit_code,expected", [(2, "unavailable"), (0, "unknown")])
def test_mapping_alone_does_not_establish_clusterprofiler_runtime(monkeypatch, tmp_path, exit_code, expected):
    from src.tools.pathway_enrichment import _database_ora as producer

    mapping = tmp_path / "hmdb_pathway.tsv"
    mapping.write_text("HMDB0000001\tP1\n")
    monkeypatch.setattr(producer, "_DB_FILE_DIR", str(tmp_path))
    monkeypatch.setattr(producer, "_get_rscript", lambda: "/fixture/Rscript")
    monkeypatch.setattr(producer, "_r_libpaths_prefix", lambda: '.libPaths("/fixture/rlib")')
    calls = []

    def load(command, **kwargs):
        calls.append((command, kwargs))
        return SimpleNamespace(returncode=exit_code)

    monkeypatch.setattr(runtime, "_run_resource_probe", load)
    assert runtime.inspect_tool("HMDB").status == expected
    assert calls[0][0][:2] == ["/fixture/Rscript", "-e"]
    assert '.libPaths("/fixture/rlib")' in calls[0][0][-1]
    assert 'requireNamespace("clusterProfiler"' in calls[0][0][-1]
    assert calls[0][1]["timeout"] <= 5


def test_pathway_mapping_with_missing_producer_rscript_is_unavailable(monkeypatch, tmp_path):
    from src.tools.pathway_enrichment import _database_ora as producer

    (tmp_path / "biocyc_pathway.tsv").write_text("C1\tP1\n")
    monkeypatch.setattr(producer, "_DB_FILE_DIR", str(tmp_path))

    def absent():
        raise FileNotFoundError("Rscript not observed")

    monkeypatch.setattr(producer, "_get_rscript", absent)
    observed = runtime.inspect_tool("BioCyc")
    assert observed.status == "unavailable"
    assert observed.reasons == ("Rscript not observed",)
