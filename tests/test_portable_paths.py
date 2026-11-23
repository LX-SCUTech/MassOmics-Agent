import importlib.util
import json
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str, relative_path: str):
    path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def test_figure_index_persists_project_relative_posix_path(tmp_path, monkeypatch):
    monkeypatch.setenv("MOA_PROJECT_ROOT", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.syspath_prepend(str(ROOT / "src"))
    module = _load_script("build_database_from_v5_paths", "temporary_script/rag_build/build_database_from_V5.py")
    image = tmp_path / "database_other" / "v7_papers" / "figures" / "paper" / "fig_1.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"png")
    monkeypatch.setattr(module, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(module, "SOFTWARES_DB_DIR", tmp_path / "softwares_database")
    module.SOFTWARES_DB_DIR.mkdir()

    papers = [("doi", {"paper": {"title": "T", "doi": "10/x"}, "figures": [
        {"id": "fig_1", "caption": "caption", "local_path": str(image), "image_url": "https://example.test/a.png"}
    ]}, "paper.json", "V7")]

    assert module.save_figure_index(papers) == 1
    text = (tmp_path / "softwares_database" / "figure_index.txt").read_text()
    assert "figure_local_path: database_other/v7_papers/figures/paper/fig_1.png" in text
    assert str(tmp_path) not in text


def test_rag_reader_metadata_uses_relative_file_path(tmp_path):
    from llama_index.core.schema import MetadataMode

    module = _load_script("build_rag_private_paths", "src/build_RAG_private.py")
    source = tmp_path / "softwares_database"
    source.mkdir()
    doc_path = source / "tool.txt"
    doc_path.write_text("content", encoding="utf-8")

    docs = module.load_documents_with_relative_metadata(source, project_root=tmp_path)

    assert len(docs) == 1
    assert docs[0].metadata["file_path"] == "softwares_database/tool.txt"
    assert str(tmp_path) not in docs[0].get_content(metadata_mode=MetadataMode.EMBED)


def test_image_retrieval_resolves_relative_paths_from_project_root(tmp_path, monkeypatch):
    module = _load_script("image_retrieval_paths", "src/image_retrieval.py")
    image = tmp_path / "database_other" / "fig.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"png")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    relative = "database_other/fig.png"
    assert module.resolve_image_path(relative) == image.resolve()
    assert module.resolve_image_path(str(image)) == image.resolve()


def test_figure_catalog_collects_relative_paths_from_legacy_locations(tmp_path, monkeypatch):
    module = _load_script(
        "build_figure_catalog_paths",
        "temporary_script/rag_build/build_figure_catalog.py",
    )
    papers_root = tmp_path / "database_other" / "v7_papers"
    image = papers_root / "figures" / "paper" / "fig_1.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"png")
    (papers_root / "paper.json").write_text(json.dumps({
        "paper": {"title": "T"},
        "figures": [{"id": "fig_1", "local_path": "/old/root/v7_papers/figures/paper/fig_1.png"}],
    }), encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "PAPERS_ROOT", papers_root)
    monkeypatch.setattr(module, "FIGURES_ROOT", papers_root / "figures")

    items = module.collect_figures()

    assert items[0]["figure_local_path"] == "database_other/v7_papers/figures/paper/fig_1.png"


def test_clip_path_collection_resolves_at_access_and_returns_relative(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "torch", None)
    module = _load_script(
        "build_image_vectors_paths",
        "temporary_script/rag_build/build_image_vectors.py",
    )
    image = tmp_path / "database_other" / "fig.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"png")
    catalog = tmp_path / "figure_catalog.json"
    catalog.write_text(json.dumps([{"figure_local_path": "database_other/fig.png"}]))
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(module, "CATALOG_JSON", catalog)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)

    assert module.collect_image_paths() == ["database_other/fig.png"]


def test_rebuild_rag_refuses_existing_index_without_loading(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "src"))
    module = _load_script("rebuild_rag_paths", "temporary_script/rag_build/rebuild_rag.py")
    persist = tmp_path / "softwares_database_RAG"
    persist.mkdir()
    marker = persist / "marker"
    marker.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(module, "PERSIST_DIR", str(persist))
    monkeypatch.setattr(module, "preload_retriever", lambda **_: pytest.fail("must not load existing index"))
    monkeypatch.setattr(sys, "argv", ["rebuild_rag.py"])

    with pytest.raises(SystemExit, match="already exists"):
        module.main()

    assert marker.read_text(encoding="utf-8") == "keep"
