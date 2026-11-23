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

from plan.corpus import (
    PARSER_VERSION,
    CorpusSource,
    build_chunks,
    deduplicate_chunks,
    normalize_source_path,
)
from plan.embedding import NGramEmbedding
from plan.source_review import reviewed_source


INDEX_VERSION = "rag-v2.4.0"
SCHEMA_VERSION = "rag-manifest-v2.4.0"
COLLECTIONS = {
    "workflow": "rag_v2_workflow",
    "method_param": "rag_v2_method_param",
    "figure_report": "rag_v2_figure_report",
    "quarantine": "rag_v2_quarantine",
}
BATCH_SIZE = 128


_EXCLUDED_NAMES = {"all.txt", "index.txt"}


def _read_sources(root: Path, prefix: str = ""):
    for path in sorted(root.iterdir()):
        if not path.is_file() or path.name.casefold() in _EXCLUDED_NAMES:
            continue
        if path.suffix.casefold() not in {".txt", ".md"}:
            continue
        relative = f"{prefix}{path.name}" if prefix else path.name
        yield CorpusSource(relative, path.read_text(encoding="utf-8", errors="replace"))


def iter_sources(source_root: Path, cleaned_root: Path):
    yield from _read_sources(source_root)
    for directory in ("paper_workflows", "repro_recipes"):
        nested = source_root / directory
        if nested.is_dir():
            yield from _read_sources(nested, f"{directory}/")
    if cleaned_root.is_dir():
        yield from _read_sources(cleaned_root, "cleaned_workflows/")


def _upsert(collection, chunks, index_version: str, *, source_review_manifest: str | Path | None = None):
    existing = set(collection.get(include=[])["ids"])
    missing = [chunk for chunk in chunks if chunk.chunk_id not in existing]
    for start in range(0, len(missing), BATCH_SIZE):
        batch = missing[start:start + BATCH_SIZE]
        metadatas = []
        for chunk in batch:
            metadata = chunk.metadata(index_version=index_version)
            review = reviewed_source(metadata, chunk.text, manifest_path=source_review_manifest)
            metadata["generic_review_status"] = "approved" if review else "unreviewed"
            if review:
                metadata["reviewed_source_type"] = review["source_type"]
                metadata["original_source"] = review["original_source"]
                metadata["reviewed_by"] = review["reviewer"]
                metadata["reviewed_at"] = review["reviewed_at"]
                metadata["review_scope"] = review["scope"]
            metadatas.append(metadata)
        collection.upsert(
            ids=[chunk.chunk_id for chunk in batch],
            documents=[chunk.text for chunk in batch],
            metadatas=metadatas,
        )


def build(source_root: Path, cleaned_root: Path, target: Path, *, index_version: str = INDEX_VERSION,
          resume: Path | None = None, source_review_manifest: str | Path | None = None) -> dict:
    try:
        import chromadb
    except ImportError as exc:
        raise RuntimeError("chromadb is required to build a curated RAG index") from exc
    if target.exists():
        raise FileExistsError(f"target already exists; refusing to overwrite: {target}")
    if not source_root.is_dir():
        raise FileNotFoundError(f"knowledge source directory does not exist: {source_root}")
    if not cleaned_root.is_dir():
        raise FileNotFoundError(f"cleaned workflow directory does not exist: {cleaned_root}")
    sources = list(iter_sources(source_root, cleaned_root))
    if not sources:
        raise ValueError("knowledge sources are empty; refusing to publish an empty RAG index")
    if resume is not None:
        temp_target = resume
        if not temp_target.is_dir():
            raise FileNotFoundError(f"resume directory does not exist: {temp_target}")
    else:
        temp_target = target.with_name(f"{target.name}.build-{uuid.uuid4().hex[:8]}")
        temp_target.mkdir(parents=True)

    source_paths = []
    source_hashes: dict[str, str] = {}
    all_chunks = []
    for source in sources:
        normalized = normalize_source_path(source.relative_path)
        source_paths.append(normalized)
        # iter_sources decodes with errors="replace", so raw bytes are unavailable
        # at this point; source_hashes cover the decoded text used for parsing.
        source_hashes[normalized] = hashlib.sha256(source.text.encode("utf-8")).hexdigest()
        all_chunks.extend(build_chunks(source))
    chunks = deduplicate_chunks(all_chunks)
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
        _upsert(collection, grouped[label], index_version, source_review_manifest=source_review_manifest)

    source_counts = Counter(chunk.source_type for chunk in chunks)
    evidence_counts = Counter(chunk.evidence_kind for chunk in chunks)
    # Keep a compact audit index in the manifest.  The full text stays in the
    # Chroma collection; these hashes let a policy review pin a decision to the
    # exact entry/paragraph that was indexed.
    content_fingerprints = {
        chunk.chunk_id: chunk.content_hash for chunk in chunks
        if chunk.content_hash
    }
    source_paths = sorted(set(source_paths))
    manifest = {
        "index_version": index_version,
        "built_at": datetime.now(timezone.utc).isoformat(),
        "embedding": {"name": embedding.name(), "dimension": 512},
        "source_root": source_root.name or "source_root",
        "cleaned_root": cleaned_root.name or "cleaned_workflows",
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
    if resource_root is None and any(
        value is None for value in (args.source_root, args.cleaned_root, args.target)
    ):
        parser.error(
            "MOA_RESOURCE_ROOT is required when --source-root, --cleaned-root, or --target is omitted"
        )
    source_root = args.source_root or resource_root / "softwares_database"
    cleaned_root = args.cleaned_root or resource_root / "phase1_output" / "cleaned_workflows"
    target = args.target or resource_root / "chroma_v2_2"
    manifest = build(
        source_root,
        cleaned_root,
        target,
        index_version=args.index_version,
        resume=args.resume,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
