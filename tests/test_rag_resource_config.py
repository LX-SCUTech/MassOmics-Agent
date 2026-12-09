import importlib.util
from pathlib import Path

import pytest


CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.py"


def _load_config(name: str, config_path=CONFIG_PATH):
    spec = importlib.util.spec_from_file_location(name, config_path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


@pytest.fixture(params=[CONFIG_PATH, CONFIG_PATH.parent / "agent_c/compat/knowledge.py"],
                ids=["planner", "report"])
def knowledge_config_path(request):
    return request.param


def test_resource_root_supplies_default_curated_index(monkeypatch, tmp_path):
    monkeypatch.setenv("MOA_RESOURCE_ROOT", str(tmp_path))
    monkeypatch.delenv("MOA_CURATED_CHROMA_PATH", raising=False)

    cfg = _load_config("config_resource_root_test")

    assert Path(cfg.CURATED_CHROMA_PATH) == tmp_path / "chroma_v2_2"


def test_explicit_curated_index_overrides_resource_root(monkeypatch, tmp_path):
    explicit = tmp_path / "published" / "rag"
    monkeypatch.setenv("MOA_RESOURCE_ROOT", str(tmp_path / "resources"))
    monkeypatch.setenv("MOA_CURATED_CHROMA_PATH", str(explicit))

    cfg = _load_config("config_curated_override_test")

    assert Path(cfg.CURATED_CHROMA_PATH) == explicit


def test_default_discovers_adjacent_published_v22_index(monkeypatch, tmp_path):
    monkeypatch.delenv("MOA_RESOURCE_ROOT", raising=False)
    monkeypatch.delenv("MOA_CURATED_CHROMA_PATH", raising=False)

    project_root = CONFIG_PATH.parent
    adjacent_index = project_root.parent / "MassOmics-Agent" / "data" / "chroma_v2_2"
    if not adjacent_index.is_dir():
        pytest.skip("adjacent published index is not available in this checkout")

    cfg = _load_config("config_adjacent_v22_test")

    assert Path(cfg.CURATED_CHROMA_PATH) == adjacent_index


def test_policy_knowledge_profile_is_explicit_and_preserves_legacy(monkeypatch, tmp_path):
    import json
    profile = tmp_path / "profiles.json"
    profile.write_text(json.dumps({"policies": {"generic_only": {
        "curated_chroma_path": "data/reviewed", "source_review_manifest": "data/reviews.json"}}}))
    monkeypatch.setenv("MOA_KNOWLEDGE_CONFIG", str(profile))
    monkeypatch.delenv("MOA_CURATED_CHROMA_PATH", raising=False)
    monkeypatch.delenv("MOA_SOURCE_REVIEW_MANIFEST", raising=False)
    cfg = _load_config("config_policy_profile_test")
    assert cfg.knowledge_paths("generic_only") == {
        "curated_chroma_path": str(cfg.PROJECT_ROOT / "data/reviewed"),
        "source_review_manifest": str(cfg.PROJECT_ROOT / "data/reviews.json")}
    assert cfg.knowledge_paths("legacy") == {
        "curated_chroma_path": cfg.CURATED_CHROMA_PATH, "source_review_manifest": ""}
    monkeypatch.setenv("MOA_CURATED_CHROMA_PATH", str(tmp_path / "override"))
    monkeypatch.setenv("MOA_SOURCE_REVIEW_MANIFEST", str(tmp_path / "override.json"))
    assert cfg.knowledge_paths("generic_only")["source_review_manifest"] == str(tmp_path / "override.json")
    assert cfg.knowledge_paths("generic_only")["curated_chroma_path"] == str(tmp_path / "override")


def test_published_index_is_not_mutated_by_runtime_storage(monkeypatch, tmp_path, knowledge_config_path):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    cfg = _load_config("config_knowledge_copy_test", knowledge_config_path)
    published = tmp_path / "published"
    published.mkdir()
    (published / "index_manifest.json").write_text('{"index_version":"test"}')
    (published / "chroma.sqlite3").write_bytes(b"published-data")
    snapshot = Path(cfg.prepare_knowledge_index(str(published)))
    assert snapshot != published
    assert snapshot.is_relative_to(tmp_path / "runtime")
    assert (snapshot / "chroma.sqlite3").read_bytes() == b"published-data"
    (snapshot / "chroma.sqlite3").write_bytes(b"runtime-initialization")
    assert (published / "chroma.sqlite3").read_bytes() == b"published-data"
    assert cfg.prepare_knowledge_index(str(published)) == str(snapshot)


@pytest.mark.parametrize("empty", ["", "   ", "\t\n"], ids=["empty", "spaces", "whitespace"])
def test_empty_knowledge_source_is_returned_without_traversal(
    monkeypatch, tmp_path, empty, request, knowledge_config_path
):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    cfg = _load_config(f"config_empty_knowledge_source_{request.node.callspec.id}_test", knowledge_config_path)

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("empty knowledge source must not traverse or copy")

    monkeypatch.setattr(Path, "rglob", _forbidden)
    monkeypatch.setattr(cfg.shutil, "copytree", _forbidden)

    assert cfg.prepare_knowledge_index(empty) == empty
    assert not (tmp_path / "runtime").exists()


def test_knowledge_source_equal_to_runtime_copy_root_is_rejected(monkeypatch, tmp_path, knowledge_config_path):
    runtime = tmp_path / "runtime"
    (runtime / "knowledge_index").mkdir(parents=True)
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(runtime))
    cfg = _load_config("config_self_copy_root_test", knowledge_config_path)

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("self-referencing source must be rejected before traversal")

    monkeypatch.setattr(Path, "rglob", _forbidden)
    monkeypatch.setattr(cfg.shutil, "copytree", _forbidden)

    with pytest.raises(ValueError):
        cfg.prepare_knowledge_index(str(runtime / "knowledge_index"))
    assert list((runtime / "knowledge_index").iterdir()) == []


def test_knowledge_source_containing_runtime_copy_root_is_rejected(monkeypatch, tmp_path, knowledge_config_path):
    runtime = tmp_path / "runtime"
    (runtime / "knowledge_index").mkdir(parents=True)
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(runtime))
    cfg = _load_config("config_self_copy_ancestor_test", knowledge_config_path)

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("ancestor of the copy root must be rejected before traversal")

    monkeypatch.setattr(Path, "rglob", _forbidden)
    monkeypatch.setattr(cfg.shutil, "copytree", _forbidden)

    # tmp_path is the runtime root's parent, so the source contains the copy
    # root; Path("") used to resolve to the project directory the same way.
    with pytest.raises(ValueError):
        cfg.prepare_knowledge_index(str(tmp_path))
    # Empty configuration is still returned unchanged, never rejected.
    assert cfg.prepare_knowledge_index("") == ""
    assert list((runtime / "knowledge_index").iterdir()) == []


def test_knowledge_source_relative_to_runtime_copy_root_is_rejected(monkeypatch, tmp_path, knowledge_config_path):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    cfg = _load_config("config_self_copy_child_test", knowledge_config_path)
    nested = tmp_path / "runtime" / "knowledge_index" / "abc" / "nested"
    nested.mkdir(parents=True)
    (nested / "chroma.sqlite3").write_bytes(b"previous-copy")

    with pytest.raises(ValueError):
        cfg.prepare_knowledge_index(str(nested))
    # Only the pre-existing content-addressed copy remains; no new copy was made.
    assert [p.name for p in (tmp_path / "runtime" / "knowledge_index").iterdir()] == ["abc"]
    assert (nested / "chroma.sqlite3").read_bytes() == b"previous-copy"


def test_knowledge_source_symlink_to_runtime_copy_root_is_rejected(monkeypatch, tmp_path, knowledge_config_path):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    cfg = _load_config("config_self_copy_symlink_test", knowledge_config_path)
    copy_root = tmp_path / "runtime" / "knowledge_index"
    copy_root.mkdir(parents=True)
    external = tmp_path / "external"
    external.mkdir()

    def _forbidden(*_args, **_kwargs):
        raise AssertionError("symlink to overlapping source must be rejected before traversal")

    monkeypatch.setattr(Path, "rglob", _forbidden)
    monkeypatch.setattr(cfg.shutil, "copytree", _forbidden)

    link = external / "link_to_runtime"
    link.symlink_to(tmp_path / "runtime", target_is_directory=True)
    self_link = external / "link_to_copy_root"
    self_link.symlink_to(copy_root, target_is_directory=True)

    with pytest.raises(ValueError):
        cfg.prepare_knowledge_index(str(link))
    with pytest.raises(ValueError):
        cfg.prepare_knowledge_index(str(self_link))
    assert list(copy_root.iterdir()) == []


def test_missing_knowledge_source_returns_configured_value(monkeypatch, tmp_path, knowledge_config_path):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    cfg = _load_config("config_missing_knowledge_source_test", knowledge_config_path)
    missing = str(tmp_path / "absent")
    assert cfg.prepare_knowledge_index(missing) == missing
    assert not (tmp_path / "runtime").exists()
