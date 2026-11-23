import builtins
import runpy
from pathlib import Path


def test_legacy_helpers_import_without_embedding_providers(monkeypatch):
    original_import = builtins.__import__

    def no_legacy_dependency(name, *args, **kwargs):
        if name.startswith("llama_index"):
            raise AssertionError("Importing legacy helpers must not load optional RAG providers")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_legacy_dependency)
    namespace = runpy.run_path(str(Path(__file__).resolve().parents[1] / "src/build_RAG_private.py"))
    assert callable(namespace["preload_retriever"])
    assert callable(namespace["retrive"])
