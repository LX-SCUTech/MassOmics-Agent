"""Module-04 entry inventory.

Each entry is a *thin re-export* of one already-implemented function. Re-exports are
plain function objects from the producer modules (no wrapper), so the callable's
identity, name, module and signature are the real implementation and there is no
second algorithm to maintain.

The table is this package's own inventory. It does not modify or replace any global
tool registry/catalog: tool names are the current MCP-style names, and registration,
catalog schema and planner capability changes belong to the registration owners.

The ``entry`` value is documentation only ("已实现" / "已实现（外部依赖就绪后启用）" /
"受限未实现"). It is not re-verified here: restriction reasons come from the
producers (``src.tools.identification._de_novo._RESTRICTED_TOOLS``).

Platform scripts
----------------
Besides the producer-module inventory, each platform / algorithm family has its own
module in this package (compatibility adapters that delegate to the producer, no
second algorithm):

======================  ======================================  ==================
module                  entry points                            entry names
======================  ======================================  ==================
``gnps.py``             ``spectral_annotation``,               ``spectral_annotation``,
                        ``molecular_networking_gnps``          ``molecular_networking_gnps``
``sirius.py``           ``sirius_annotation``,                 ``sirius_annotation``
                        ``sirius_unknowns_annotation``
``cfmid.py``            ``cfm_id_annotation``                  ``cfm_id_annotation``
``library_matching.py`` ``cosine`` … ``msbert`` (7 algorithms)  ``library_match_*`` (7)
``additional_methods.py`` ``deepmass``, ``csu_ms2``, ``metdna``,  ``deepmass_annotation`` …
                        ``e_sgmn``, ``neims``, ``fbmn``,        (8)
                        ``ms2lda``, ``molnetenhancer``
``msdial.py``           ``run_msdial_console``,                (04 platform entry,
                        ``import_msdial_annotation``            not a consensus tool)
``msfinder_metfrag.py`` ``ms_finder``, ``metfrag``             (declared
                                                               non-executable)
======================  ======================================  ==================

``MS_FINDER_METFRAG`` lists the platforms that are deliberately **not executable**
(no implementation / no verified project format); they never produce candidates and
are excluded from ``SUPPORTED_CONSENSUS_TOOLS``.
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field

MODULE = "04_identification"

#: Platform entry module per ``MethodEntry.submodule`` (documentation + tests).
PLATFORM_MODULES: Mapping[str, str] = {
    "gnps": "src.tools.identification.gnps",
    "sirius": "src.tools.identification.sirius",
    "cfmid": "src.tools.identification.cfmid",
    "library_matching": "src.tools.identification.library_matching",
    "additional_methods": "src.tools.identification.additional_methods",
    "msdial": "src.tools.identification.msdial",
}

# Public attribute names in each platform module. Producer function names remain in
# ``MethodEntry.functions`` for resolve_entry(); these names identify the importable
# 04 entry point when a platform module uses its shorter method name.
PLATFORM_FUNCTIONS: Mapping[str, str] = {
    "library_match_cosine": "cosine",
    "library_match_jaccard": "jaccard",
    "library_match_spectral_entropy": "spectral_entropy",
    "library_match_spec2vec": "spec2vec",
    "library_match_ms2deepscore": "ms2deepscore",
    "library_match_blink": "blink",
    "library_match_msbert": "msbert",
    "deepmass_annotation": "deepmass",
    "csu_ms2_annotation": "csu_ms2",
    "metdna_annotation": "metdna",
    "e_sgmn_annotation": "e_sgmn",
    "neims_annotation": "neims",
    "molecular_networking_fbmn": "fbmn",
    "molecular_networking_ms2lda": "ms2lda",
    "molecular_networking_molnetenhancer": "molnetenhancer",
}

#: Platforms whose 04 entry is declared non-executable (no implementation here).
MS_FINDER_METFRAG: Mapping[str, str] = {
    "ms_finder": "src.tools.identification.msfinder_metfrag",
    "metfrag": "src.tools.identification.msfinder_metfrag",
}

#: Non-consensus platform entry (04 MS-DIAL: run console / import export).
MSDIAL_ENTRY_MODULE = "src.tools.identification.msdial"


@dataclass(frozen=True)
class MethodEntry:
    """One callable identification method and its real implementation identity."""

    name: str
    module: str
    functions: tuple[str, ...]
    source: str
    submodule: str
    entry: str
    identity: str
    outputs: tuple[str, ...] = field(default_factory=tuple)
    restricted_producer: str | None = None
    note: str = ""


ENTRY_EXPORTS: Mapping[str, MethodEntry] = {
    # ── GNPS 软件平台族（R 谱库匹配 + 经典分子网络，纯 Python networking） ──
    "spectral_annotation": MethodEntry(
        name="spectral_annotation",
        module="src.tools.identification._gnps",
        functions=("spectral_annotation_impl",),
        source="GNPS (R: Spectra / MetaboAnnotation / BiocParallel)",
        submodule="gnps",
        entry="已实现（外部依赖就绪后启用）",
        identity="R 包裹的 GNPS 谱库 cosine 匹配",
        outputs=(
            "differential_feature_table_library_match.csv",
            "differential_feature_table_library_match_clean&add.csv",
        ),
        note=(
            "需 Rscript 及 Spectra/MetaboAnnotation/MsBackendMgf/MsBackendMsp/"
            "dplyr/KEGGREST/readr/BiocParallel 与 database_file/GNPS、"
            "MoNA、spectraverse 资源；本仓库未提供可用性探测。"
        ),
    ),
    "molecular_networking_gnps": MethodEntry(
        name="molecular_networking_gnps",
        module="src.tools.identification._gnps",
        functions=("molecular_networking_gnps_impl",),
        source="GNPS networking (Python)",
        submodule="gnps",
        entry="已实现",
        identity="GNPS 经典分子网络（modified cosine + MUTUAL TopK）",
        outputs=("molecular_network.graphml", "network_edges.csv", "network_nodes.csv",
                 "network_clusters.csv", "network_summary.txt"),
    ),
    # ── 谱库匹配算法（step10，纯 Python / matchms 生态） ──
    "library_match_cosine": MethodEntry(
        name="library_match_cosine",
        module="src.tools.identification._library_matching",
        functions=("library_match_cosine_impl",),
        source="Python modified cosine",
        submodule="library_matching",
        entry="已实现",
        identity="library_match_cosine",
        outputs=("library_match_cosine_result.csv", "library_match_cosine_mode.txt"),
    ),
    "library_match_jaccard": MethodEntry(
        name="library_match_jaccard",
        module="src.tools.identification._library_matching",
        functions=("library_match_jaccard_impl",),
        source="Python (tolerance Jaccard)",
        submodule="library_matching",
        entry="已实现",
        identity="library_match_jaccard",
        outputs=("library_match_jaccard_result.csv", "library_match_jaccard_mode.txt"),
    ),
    "library_match_spectral_entropy": MethodEntry(
        name="library_match_spectral_entropy",
        module="src.tools.identification._library_matching",
        functions=("library_match_spectral_entropy_impl",),
        source="Python spectral entropy (ms_entropy semantics)",
        submodule="library_matching",
        entry="已实现",
        identity="library_match_spectral_entropy",
        outputs=("library_match_spectral_entropy_result.csv",
                 "library_match_spectral_entropy_mode.txt"),
    ),
    "library_match_spec2vec": MethodEntry(
        name="library_match_spec2vec",
        module="src.tools.identification._library_matching",
        functions=("library_match_spec2vec_impl",),
        source="Spec2Vec",
        submodule="library_matching",
        entry="已实现（外部依赖就绪后启用）",
        identity="library_match_spec2vec",
        outputs=("library_match_spec2vec_result.csv", "library_match_spec2vec_mode.txt"),
        note="需 Spec2Vec 模型文件；缺失时在匹配前明确失败。",
    ),
    "library_match_ms2deepscore": MethodEntry(
        name="library_match_ms2deepscore",
        module="src.tools.identification._library_matching",
        functions=("library_match_ms2deepscore_impl",),
        source="MS2DeepScore",
        submodule="library_matching",
        entry="已实现（外部依赖就绪后启用）",
        identity="library_match_ms2deepscore",
        outputs=("library_match_ms2deepscore_result.csv",
                 "library_match_ms2deepscore_mode.txt"),
        note="需 MS2DeepScore 权重；缺失时在匹配前明确失败。",
    ),
    "library_match_blink": MethodEntry(
        name="library_match_blink",
        module="src.tools.identification._library_matching",
        functions=("library_match_blink_impl",),
        source="REM-BLINK",
        submodule="library_matching",
        entry="已实现（外部依赖就绪后启用）",
        identity="library_match_blink",
        outputs=("library_match_blink_result.csv", "library_match_blink_mode.txt"),
        note="需 BLINK 权重；缺失时在匹配前明确失败。",
    ),
    "library_match_msbert": MethodEntry(
        name="library_match_msbert",
        module="src.tools.identification._library_matching",
        functions=("library_match_msbert_impl",),
        source="MSBERT",
        submodule="library_matching",
        entry="已实现（外部依赖就绪后启用）",
        identity="library_match_msbert",
        outputs=("library_match_msbert_result.csv", "library_match_msbert_mode.txt"),
        note="需 MSBERT checkpoint；缺失时在匹配前明确失败。",
    ),
    # ── 从头（de novo）鉴定（step11） ──
    "deepmass_annotation": MethodEntry(
        name="deepmass_annotation",
        module="src.tools.identification._de_novo",
        functions=("deepmass_annotation_impl",),
        source="DeepMASS2 (docker image)",
        submodule="additional_methods",
        entry="已实现（外部依赖就绪后启用）",
        identity="DeepMASS2",
        outputs=("deepmass_summary.csv", "<feature>_top candidates CSV"),
        note="需 docker 镜像 DEEPMASS_IMAGE 与 DEEPMASS_MODEL_DIR/DEEPMASS_DATA_DIR 资源。",
    ),
    "sirius_annotation": MethodEntry(
        name="sirius_annotation",
        module="src.tools.identification._de_novo",
        functions=("sirius_annotation_impl",),
        source="SIRIUS (Java)",
        submodule="sirius",
        entry="已实现（外部依赖就绪后启用）",
        identity="SIRIUS",
        outputs=("sirius_annotation_result.csv",),
        note=(
            "需 SIRIUS 可执行文件；CSI:FingerID 结构检索另需 SIRIUS 服务登录。"
            "平台入口 src.tools.identification.sirius 另提供 sirius_unknowns_annotation。"
        ),
    ),
    "cfm_id_annotation": MethodEntry(
        name="cfm_id_annotation",
        module="src.tools.identification._de_novo",
        functions=("cfm_id_annotation_impl",),
        source="CFM-ID (docker image)",
        submodule="cfmid",
        entry="已实现（外部依赖就绪后启用）",
        identity="CFM-ID",
        outputs=("cfm_id_annotation_result.csv",),
        note="需 docker 镜像 CFMID_IMAGE 与候选结构来源；缺 docker 时 producer 抛 FileNotFoundError。",
    ),
    "csu_ms2_annotation": MethodEntry(
        name="csu_ms2_annotation",
        module="src.tools.identification._de_novo",
        functions=("csu_ms2_annotation_impl",),
        source="CSU-MS2 (external repo)",
        submodule="additional_methods",
        entry="已实现（外部依赖就绪后启用）",
        identity="CSU-MS2",
        outputs=("csu_ms2_annotation_result.csv",),
        restricted_producer="csu_ms2",
        note="需 CSUMS2_HOME 仓库、权重与 HuggingFace 检索库；缺失时抛 ToolRestrictedError。",
    ),
    "metdna_annotation": MethodEntry(
        name="metdna_annotation",
        module="src.tools.identification._de_novo",
        functions=("metdna_annotation_impl",),
        source="MetDNA (R/Bioconductor)",
        submodule="additional_methods",
        entry="受限未实现",
        identity="MetDNA",
        restricted_producer="metdna",
    ),
    "e_sgmn_annotation": MethodEntry(
        name="e_sgmn_annotation",
        module="src.tools.identification._de_novo",
        functions=("e_sgmn_annotation_impl",),
        source="E-SGMN",
        submodule="additional_methods",
        entry="受限未实现",
        identity="E-SGMN",
        restricted_producer="e_sgmn",
    ),
    "neims_annotation": MethodEntry(
        name="neims_annotation",
        module="src.tools.identification._de_novo",
        functions=("neims_annotation_impl",),
        source="NEIMS",
        submodule="additional_methods",
        entry="受限未实现",
        identity="NEIMS",
        restricted_producer="neims",
    ),
    # ── MS² 分子网络 / 题目发现 / 网络增强（step12，纯 Python） ──
    "molecular_networking_fbmn": MethodEntry(
        name="molecular_networking_fbmn",
        module="src.tools.identification._molecular_networking",
        functions=("molecular_networking_fbmn_impl",),
        source="Python FBMN",
        submodule="additional_methods",
        entry="已实现",
        identity="FBMN",
        outputs=("fbmn_network.graphml", "fbmn_edges.csv", "fbmn_nodes.csv",
                 "fbmn_clusters.csv", "network_layout.csv", "fbmn_summary.txt"),
    ),
    "molecular_networking_ms2lda": MethodEntry(
        name="molecular_networking_ms2lda",
        module="src.tools.identification._molecular_networking",
        functions=("molecular_networking_ms2lda_impl",),
        source="MS2LDA (sklearn LDA)",
        submodule="additional_methods",
        entry="已实现（外部依赖就绪后启用）",
        identity="MS2LDA",
        outputs=("mass2motifs.csv", "spectra_motif_scores.csv",
                 "motif_fragment_distribution.csv", "ms2lda_summary.txt"),
        note="需 scikit-learn；本地中性丢失注释是近似，不是 MotifDB。",
    ),
    "molecular_networking_molnetenhancer": MethodEntry(
        name="molecular_networking_molnetenhancer",
        module="src.tools.identification._molecular_networking",
        functions=("molecular_networking_molnetenhancer_impl",),
        source="Python MolNetEnhancer (ClassyFire heuristics)",
        submodule="additional_methods",
        entry="已实现（外部依赖就绪后启用）",
        identity="MolNetEnhancer",
        outputs=("enhanced_network.graphml", "enhanced_nodes.csv",
                 "chemical_class_distribution.csv", "family_classification.csv",
                 "molnetenhancer_summary.txt"),
        note="SMARTS 骨架分类需 RDKit；缺失时退回字符串规则并降低确定性。",
    ),
}


SUPPORTED_CONSENSUS_TOOLS: tuple[str, ...] = tuple(ENTRY_EXPORTS)


def platform_entry(entry: MethodEntry) -> Callable[..., object]:
    """Return the callable exposed by the entry's own platform module.

    The platform module is a documented adapter over the same producer function; it
    is *not* required to be the producer object itself (thin delegation is allowed).
    A missing platform symbol raises ``AttributeError`` instead of degrading.
    """
    module_name = PLATFORM_MODULES[entry.submodule]
    attribute = PLATFORM_FUNCTIONS.get(entry.name, entry.name)
    module = __import__(module_name, fromlist=[attribute])
    return getattr(module, attribute)


def get_method_entry(name: str) -> MethodEntry:
    """Return the inventory entry; unknown names are rejected (no guessing/aliasing)."""
    try:
        return ENTRY_EXPORTS[name]
    except KeyError:
        raise KeyError(
            f"unknown identification entry {name!r}; known: {sorted(ENTRY_EXPORTS)}"
        ) from None


def iter_method_entries() -> Iterator[MethodEntry]:
    """Yield entries in declaration order (stable for reports)."""
    return iter(ENTRY_EXPORTS.values())


def available_entry_names() -> tuple[str, ...]:
    """Names that resolve to a callable right now, in inventory order.

    This is an import-level statement only: it does not prove external software,
    models or databases are installed.
    """
    return tuple(name for name in ENTRY_EXPORTS if resolve_entry(name) is not None)


def resolve_entry(name: str) -> Callable[..., object] | None:
    """Import the producer and return the real function, or ``None``.

    ``None`` means the module itself is not importable in this environment; a
    missing attribute on an importable module raises loudly instead of degrading.
    """
    entry = get_method_entry(name)
    try:
        module = __import__(entry.module, fromlist=list(entry.functions))
    except ImportError:
        return None
    return getattr(module, entry.functions[0])
