"""Build a new versioned Chroma RAG without mutating the legacy store."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import uuid
import warnings

from plan.corpus import (
    PARSER_VERSION,
    CorpusSource,
    build_chunks,
    deduplicate_chunks,
    normalize_source_path,
)
from plan.embedding import DIM, NGramEmbedding
from plan.rag_index import COLLECTIONS, INDEX_DIRECTORY, INDEX_VERSION, SCHEMA_VERSION
from plan.source_review import review_template

BATCH_SIZE = 128


_EXCLUDED_NAMES = {"all.txt", "index.txt"}


def _read_sources(root: Path, prefix: str = ""):
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.name.casefold() in _EXCLUDED_NAMES:
            continue
        if path.suffix.casefold() not in {".txt", ".md"}:
            continue
        relative = f"{prefix}{path.name}" if prefix else path.name
        yield CorpusSource(relative, path.read_bytes().decode("utf-8"))


def iter_sources(source_root: Path, cleaned_root: Path | None = None):
    yield from _read_sources(source_root)
    for directory in ("paper_workflows", "repro_recipes"):
        nested = source_root / directory
        if nested.is_dir():
            yield from _read_sources(nested, f"{directory}/")
    if cleaned_root is not None:
        yield from _read_sources(cleaned_root, "cleaned_workflows/")


def _work_directory(target, resume, snapshot):
    if resume is not None:
        if not resume.is_dir():
            raise FileNotFoundError(f"resume directory does not exist: {resume}")
        if (resume.is_symlink() or resume.resolve().parent != target.resolve().parent
                or not resume.name.startswith(target.name + ".build-")
                or (resume / "index_manifest.json").exists()):
            raise ValueError("resume must be an unpublished build directory for this target")
        state = resume / "build_snapshot.json"
        if state.is_file() and state.read_text(encoding="utf-8") == snapshot:
            return resume
        warnings.warn("Build snapshot missing or changed. Starting a fresh index and keeping the old work directory.")
    work = target.with_name(f"{target.name}.build-{uuid.uuid4().hex[:8]}")
    work.mkdir(parents=True)
    (work / "build_snapshot.json").write_text(snapshot, encoding="utf-8")
    return work


def _upsert(collection, chunks, index_version):
    expected = {chunk.chunk_id: chunk for chunk in chunks}
    raw = collection.get(include=["documents", "metadatas"])
    for key, text, metadata in zip(raw["ids"], raw["documents"], raw["metadatas"], strict=True):
        chunk = expected.pop(key, None)
        if not chunk or chunk.text != text or chunk.metadata(index_version=index_version) != metadata:
            raise ValueError("Inconsistent partial index. Rebuild without --resume.")
    missing = list(expected.values())
    for start in range(0, len(missing), BATCH_SIZE):
        batch = missing[start:start + BATCH_SIZE]
        collection.upsert(
            ids=[chunk.chunk_id for chunk in batch],
            documents=[chunk.text for chunk in batch],
            metadatas=[chunk.metadata(index_version=index_version) for chunk in batch],
        )
    if collection.count() != len(chunks):
        raise ValueError("Incomplete collection. Refusing to publish.")


def build(source_root: Path, cleaned_root: Path | None = None, target: Path | None = None, *,
          index_version: str = INDEX_VERSION, resume: Path | None = None) -> dict:
    if target is None or not index_version.strip():
        raise ValueError("A target and a nonempty index version are required")
    try:
        import chromadb
    except ImportError as exc:
        raise RuntimeError("chromadb is required to build a curated RAG index") from exc
    if target.exists():
        raise FileExistsError(f"target already exists; refusing to overwrite: {target}")
    if not source_root.is_dir():
        raise FileNotFoundError(f"knowledge source directory does not exist: {source_root}")
    if cleaned_root is not None and not cleaned_root.is_dir():
        raise FileNotFoundError(f"cleaned workflow directory does not exist: {cleaned_root}")
    sources = list(iter_sources(source_root, cleaned_root))
    if not sources:
        raise ValueError("knowledge sources are empty; refusing to publish an empty RAG index")
    source_hashes = {normalize_source_path(item.relative_path): hashlib.sha256(item.text.encode()).hexdigest()
                     for item in sources}
    if len(source_hashes) != len(sources):
        raise ValueError("Duplicate normalized source path")
    source_paths = sorted(source_hashes)
    chunks = deduplicate_chunks(chunk for source in sources for chunk in build_chunks(source))
    if not chunks:
        raise ValueError("No indexable text. Refusing to publish an empty index.")
    snapshot = json.dumps({"index_version": index_version, "parser_version": PARSER_VERSION,
                           "schema_version": SCHEMA_VERSION, "source_hashes": source_hashes,
                           "embedding": NGramEmbedding.name(), "dimension": DIM}, sort_keys=True)
    temp_target = _work_directory(target, resume, snapshot)
    client = chromadb.PersistentClient(path=str(temp_target))
    embedding = NGramEmbedding()
    grouped = {name: [] for name in COLLECTIONS}
    for chunk in chunks:
        label = "quarantine" if chunk.quarantined else chunk.domain
        grouped[label].append(chunk)

    for label, collection_name in COLLECTIONS.items():
        collection = client.get_or_create_collection(
            collection_name,
            embedding_function=embedding,
            metadata={"index_version": index_version, "domain": label},
        )
        _upsert(collection, grouped[label], index_version)

    source_counts = Counter(chunk.source_type for chunk in chunks)
    evidence_counts = Counter(chunk.evidence_kind for chunk in chunks)
    # Keep a compact audit index in the manifest.  The full text stays in the
    # Chroma collection; these hashes let a policy review pin a decision to the
    # exact entry/paragraph that was indexed.
    content_fingerprints = {
        chunk.chunk_id: chunk.content_hash for chunk in chunks
        if chunk.content_hash
    }
    (temp_target / "review_template.json").write_text(
        json.dumps(review_template(source_hashes, chunks), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    manifest = {
        "index_version": index_version,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "embedding": {"name": embedding.name(), "dimension": DIM},
        "source_root": source_root.name or "source_root",
        "cleaned_root": cleaned_root.name if cleaned_root else "",
        "source_count": len(source_paths),
        "sources": source_paths,
        "collections": {label: {"name": name, "count": len(grouped[label])}
                        for label, name in COLLECTIONS.items()},
        "total_chunks": len(chunks),
        "active_chunks": sum(len(grouped[label]) for label in COLLECTIONS if label != "quarantine"),
        "quarantined_chunks": len(grouped["quarantine"]),
        "source_type_counts": dict(sorted(source_counts.items())),
        "evidence_kind_counts": dict(sorted(evidence_counts.items())),
        "content_fingerprint_algorithm": "sha256",
        "content_fingerprints": dict(sorted(content_fingerprints.items())),
        "parser_version": PARSER_VERSION,
        "schema_version": SCHEMA_VERSION,
        "source_hashes": dict(sorted(source_hashes.items())),
        "source_hash_algorithm": "sha256",
        "source_hash_basis": "decoded_source_text",
    }
    (temp_target / "index_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    os.replace(temp_target, target)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--cleaned-root", type=Path)
    parser.add_argument("--target", type=Path)
    parser.add_argument("--index-version", default=INDEX_VERSION)
    parser.add_argument("--resume", type=Path, help="resume an unpublished .build-* directory")
    args = parser.parse_args()

    resource_root_value = os.environ.get("MOA_RESOURCE_ROOT", "").strip()
    resource_root = Path(resource_root_value).expanduser() if resource_root_value else None
    if resource_root is None and (args.source_root is None or args.target is None):
        parser.error("MOA_RESOURCE_ROOT is required when --source-root or --target is omitted")
    source_root = args.source_root or resource_root / "softwares_database"
    target = args.target or resource_root / INDEX_DIRECTORY
    manifest = build(
        source_root,
        args.cleaned_root,
        target,
        index_version=args.index_version,
        resume=args.resume,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
