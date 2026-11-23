import importlib.util
from pathlib import Path

import pytest


CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.py"


def _load_config(name: str):
    spec = importlib.util.spec_from_file_location(name, CONFIG_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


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


def test_published_index_is_not_mutated_by_runtime_storage(monkeypatch, tmp_path):
    monkeypatch.setenv("MOA_RUNTIME_ROOT", str(tmp_path / "runtime"))
    cfg = _load_config("config_knowledge_copy_test")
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
