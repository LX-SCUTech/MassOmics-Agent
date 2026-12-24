"""Shared identifiers for the published Chroma index. No optional imports."""

VERSION = "2.5.0"
INDEX_VERSION = f"rag-v{VERSION}"
SCHEMA_VERSION = f"rag-manifest-v{VERSION}"
PARSER_VERSION = f"rag-corpus-v{VERSION}"
INDEX_DIRECTORY = "chroma_v" + VERSION.replace(".", "_")
REQUIRED_DOMAINS = ("workflow", "method_param", "figure_report")
COLLECTIONS = {domain: f"rag_v2_{domain}" for domain in (*REQUIRED_DOMAINS, "quarantine")}
