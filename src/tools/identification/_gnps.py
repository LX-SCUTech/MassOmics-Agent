# GNPS 本地谱库检索和经典分子网络。两种网络共用 shared.runtime_helpers。
# ruff: noqa: E501  # 内嵌 R 脚本 f-string 长行（legacy 限流，仅豁免行长度）

import json
import os
import subprocess
import tempfile
import time

import networkx as nx
import numpy as np
import pandas as pd

from src.tools.shared.runtime_helpers import (
    _apply_network_topk,
    _apply_precursor_window_filter,
    _edges_df_from_graph,
    _enforce_max_connected_size,
    _compute_all_vs_all_similarity,
    _get_rscript,
    _parse_mgf,
    generate_network_figures,
)


def spectral_annotation_impl(
    input_dir: str,
    output_dir: str,
    precursor_ppm: float = 5,
    fragment_tol: float = 0.05,
    min_cosine: float = 0.5,
    include_precursor: bool = True,
    use_mona: bool = True,
    use_spectraverse: bool = True,
    kegg_lookup: bool = True,
    n_cores: int | None = None,
    library_paths: list[str] | None = None,
    ion_mode: str | None = None,
    offline: bool = False,
):
    """
    Parameters
    ----------
    input_dir : str
        Path to the directory containing extracted differential features files.
    output_dir : str
        Path to the directory saving annotation results CSV file.
    precursor_ppm : float, default=5
        Precursor ion mass tolerance in ppm.
    fragment_tol : float, default=0.05
        Fragment ion mass tolerance in Da.
    min_cosine : float, default=0.5
        Minimum cosine similarity score required for annotation.
    include_precursor : bool, default=True
        If True, require precursor m/z match (requirePrecursor=TRUE).
        Enables fast path with precursor pre-filtering and parallel processing.
        Set to False only if precursor m/z data is unavailable.
    use_mona : bool, default=True
        If True, also search the MoNA spectral libraries (much larger coverage).
    use_spectraverse : bool, default=True
        If True, also search the spectraverse spectral library (1.3 GB, broad coverage).
    library_paths : list[str], optional
        Authoritative local MSP paths; suppresses all implicit libraries.
        Input MGF and feature table retain their established filenames, but may
        contain all features. Every query ID must occur in the canonical table.
    ion_mode : {"positive", "negative"}, optional
        Required with explicit libraries. Filter individual library spectra by
        polarity metadata; unknown polarity is excluded and reported in CSV.
    offline : bool, default=False
        Requires explicit local libraries and disables KEGG lookup regardless of
        the legacy kegg_lookup default. No downloads or online fallback.

    """

    # Explicit resources are authoritative; never fall back to implicit libraries.
    for name, value in (("precursor_ppm", precursor_ppm), ("fragment_tol", fragment_tol), ("min_cosine", min_cosine)):
        if type(value) not in (float, int) or not np.isfinite(value) or value < 0 or (name == "min_cosine" and value > 1):
            raise ValueError(f"{name} must be finite and nonnegative (min_cosine in [0,1])")
    if not isinstance(include_precursor, bool):
        raise ValueError("include_precursor must be boolean")
    if ion_mode not in (None, "positive", "negative"):
        raise ValueError("ion_mode must be positive or negative")
    if not isinstance(offline, bool):
        raise ValueError("offline must be a boolean")
    if offline and library_paths is None:
        raise ValueError("offline requires explicit local library_paths")
    if library_paths is not None:
        if not offline:
            raise ValueError("explicit library_paths require offline=True")
        if not isinstance(library_paths, list) or not library_paths:
            raise ValueError("library_paths must be a nonempty list of local MSP paths")
        if ion_mode is None:
            raise ValueError("explicit library_paths require ion_mode")
        for path in library_paths:
            if not isinstance(path, str) or "://" in path or not path.lower().endswith(".msp"):
                raise ValueError("library_paths must contain local MSP paths")
            if not os.path.isfile(path):
                raise FileNotFoundError(path)
        library_paths = [os.path.abspath(path) for path in library_paths]
    if offline:
        kegg_lookup = False

    if n_cores is not None and (isinstance(n_cores, bool) or not isinstance(n_cores, int) or n_cores < 1):
        raise ValueError("n_cores must be a positive integer or None")
    print("\nPerforming spectral library annotation...")

    # ============= 输入前置校验（V3.7）=============
    # 先确认输入文件存在再创建 output_dir，避免失败留下空壳幽灵目录。
    if not os.path.isfile(os.path.join(input_dir, "differential_spectra.mgf")):
        raise FileNotFoundError(
            f"differential_spectra.mgf not found in input_dir: {input_dir}"
        )
    if not os.path.isfile(os.path.join(input_dir, "differential_feature_table.csv")):
        raise FileNotFoundError(
            f"differential_feature_table.csv not found in input_dir: {input_dir}"
        )

    os.makedirs(output_dir, exist_ok=True)

    # Only an explicitly bound input directory can supply cluster identities.
    clusters_csv = os.path.join(input_dir, "ramclust_clusters.csv")
    if not os.path.isfile(clusters_csv):
        clusters_csv = ""

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    gnps_pos_path = os.path.join(base_dir, "../..", "database_file/GNPS/GNPS-NIH-NATURALPRODUCTSLIBRARY_ROUND2_POSITIVE.msp")  # noqa: E501
    gnps_neg_path = os.path.join(base_dir, "../..", "database_file/GNPS/GNPS-NIH-NATURALPRODUCTSLIBRARY_ROUND2_NEGATIVE.msp")  # noqa: E501
    mona_pos_path = os.path.join(base_dir, "../..", "database_file/MoNA/LC-MS-MS_Positive_Mode.msp")
    mona_neg_path = os.path.join(base_dir, "../..", "database_file/MoNA/LC-MS-MS_Negative_Mode.msp")
    spectraverse_path = os.path.join(base_dir, "../..", "database_file/spectraverse-1.0.1.mgf")

    req_precursor_str = "TRUE" if include_precursor else "FALSE"
    use_mona_str = "TRUE" if use_mona else "FALSE"
    use_spectraverse_str = "TRUE" if use_spectraverse else "FALSE"
    clusters_csv_r = clusters_csv.replace(os.sep, '/') if clusters_csv else ""
    gnps_pos_path_r = gnps_pos_path.replace(os.sep, '/')
    gnps_neg_path_r = gnps_neg_path.replace(os.sep, '/')
    mona_pos_path_r = mona_pos_path.replace(os.sep, '/')
    mona_neg_path_r = mona_neg_path.replace(os.sep, '/')
    spectraverse_path_r = spectraverse_path.replace(os.sep, '/')

    r_script = f"""
# ============================= packages =============================
library(Spectra)
library(MetaboAnnotation)
library(MsBackendMgf)
library(MsBackendMsp)
library(dplyr)
library(readr)
library(BiocParallel)


# ============================= parameters =============================
mgf_path <- "{os.path.join(input_dir, 'differential_spectra.mgf').replace(os.sep, '/')}"
feat_csv <- "{os.path.join(input_dir, 'differential_feature_table.csv').replace(os.sep, '/')}"

gnps_pos_path <- "{gnps_pos_path_r}"
gnps_neg_path <- "{gnps_neg_path_r}"
mona_pos_path <- "{mona_pos_path_r}"
mona_neg_path <- "{mona_neg_path_r}"
spectraverse_path <- "{spectraverse_path_r}"

out_csv <- "{os.path.join(output_dir, 'differential_feature_table_library_match.csv').replace(os.sep, '/')}"
out_csv_clean <- "{os.path.join(output_dir, 'differential_feature_table_library_match_clean&add.csv').replace(os.sep, '/')}"  # noqa: E501

prec_ppm <- {precursor_ppm}
frag_tol <- {fragment_tol}
min_cosine <- {min_cosine}
include_precursor <- {req_precursor_str}
use_mona <- {use_mona_str}
use_spectraverse <- {use_spectraverse_str}
kegg_lookup <- {"TRUE" if kegg_lookup else "FALSE"}
clusters_csv <- "{clusters_csv_r}"
explicit_libraries <- {"TRUE" if library_paths is not None else "FALSE"}
library_paths <- c({", ".join(json.dumps(path) for path in (library_paths or []))})
ion_mode <- {json.dumps(ion_mode or "")}
polarity_audit <- list()
precursor_audit <- list()
requested_paths <- if (explicit_libraries) library_paths else c(
    gnps_pos_path, gnps_neg_path, if (use_mona) c(mona_pos_path, mona_neg_path),
    if (use_spectraverse) spectraverse_path)
completed_paths <- character()


# ============================= parallel backend =============================
# Register multicore parallel backend for matchSpectra.
# When include_precursor=TRUE, matchSpectra uses bplapply to parallelize
# per-query-spectrum matching against precursor-filtered library candidates.
n_workers <- {n_cores if n_cores is not None else "min(16L, max(1L, parallel::detectCores() - 1L))"}
if (n_workers == 1L) {{
    register(SerialParam())
}} else {{
    register(MulticoreParam(workers = n_workers))
}}
bp <- bpparam()
cat("Parallel backend registered with", n_workers, "workers\\n")


# ============================= input validation =============================
if (!file.exists(mgf_path)) {{
    stop("MGF file not found")
}}

if (!file.exists(feat_csv)) {{
    stop("Feature table CSV not found")
}}

if (!file.exists(gnps_pos_path)) {{
    cat("WARNING: GNPS positive library not found, skipping\\n")
}}

if (!file.exists(gnps_neg_path)) {{
    cat("WARNING: GNPS negative library not found, skipping\\n")
}}


# ============================= read query spectra =============================
cat("Reading query spectra...\\n")

# Preserve character IDs, including leading zeros. Match the MGF parser used
# to build the feature table rather than the backend's integer acquisitionNum.
mgf_mapping <- spectraVariableMapping(MsBackendMgf())
mgf_mapping <- c(SCANS = "SCANS", FEATURE_ID = "FEATURE_ID", TITLE = "TITLE",
                 mgf_mapping[!mgf_mapping %in% c("SCANS", "FEATURE_ID", "TITLE")])
query_spectra <- Spectra(mgf_path, source = MsBackendMgf(), mapping = mgf_mapping)

if (length(query_spectra) == 0) {{
    stop("No spectra found in MGF file")
}}

cat("Query spectra loaded:", length(query_spectra), "\\n")


# Preserve canonical feature identifiers before title/display metadata.
query_meta <- spectraData(query_spectra)
query_titles <- rep(NA_character_, length(query_spectra))
for (field in c("FEATURE_ID", "TITLE", "SCANS")) {{
    if (field %in% colnames(query_meta)) {{
        values <- trimws(as.character(query_meta[[field]]))
        take <- (is.na(query_titles) | query_titles == "") & !is.na(values) & values != ""
        query_titles[take] <- values[take]
    }}
}}
if (anyNA(query_titles) || any(query_titles == "")) stop("Missing query feature identifiers")

# ============================= read feature table =============================
feat_table <- read.csv(
    feat_csv,
    stringsAsFactors = FALSE,
    colClasses = c(Feature = "character", feature_id = "character", featureID = "character"),
    check.names = FALSE
)

if (!"Feature" %in% colnames(feat_table)) {{
    if ("featureID" %in% colnames(feat_table)) {{
        feat_table$Feature <- as.character(feat_table$featureID)
    }} else if ("feature_id" %in% colnames(feat_table)) {{
        feat_table$Feature <- as.character(feat_table$feature_id)
    }} else {{
        stop("Feature or feature_id column not found in feature table")
    }}
}}

feat_table$Feature <- trimws(feat_table$Feature)
if (anyNA(feat_table$Feature) || any(feat_table$Feature == "") || anyDuplicated(feat_table$Feature))
    stop("Missing or duplicate feature identifiers")
for (field in intersect(c("feature_id", "featureID"), names(feat_table))) {{
    if (!identical(trimws(feat_table[[field]]), feat_table$Feature)) stop("Conflicting feature identifiers")
}}
feat_table$feature_id <- feat_table$featureID <- feat_table$Feature
query_features <- query_titles
if (!explicit_libraries && clusters_csv != "" && any(!query_titles %in% feat_table$Feature)) {{
    clusters_df <- read.csv(clusters_csv, stringsAsFactors=FALSE, colClasses=c(feature_id="character"))
    if (!all(c("feature_id", "cluster") %in% names(clusters_df)) || anyDuplicated(clusters_df$feature_id))
        stop("Invalid cluster feature mapping")
    mapping <- clusters_df$cluster[match(query_titles, clusters_df$feature_id)]
    convert <- !query_titles %in% feat_table$Feature & !is.na(mapping) & mapping >= 0
    query_features[convert] <- sprintf("C%04d", as.integer(mapping[convert]))
}}
missing_ids <- setdiff(query_features, feat_table$Feature)
if (length(missing_ids) > 0) {{
    stop(paste("Query feature identifiers absent from canonical feature table:",
               paste(head(missing_ids, 10), collapse=", ")))
}}
cat("Canonical feature ID intersection:", length(intersect(query_features, feat_table$Feature)),
    "of", length(query_features), "query spectra\\n")

# ============================= define matching parameters =============================
match_param <- CompareSpectraParam(
    # Native per-query precursor selection uses ppm only. Override the fragment join separately.
    ppm = prec_ppm, tolerance = 0, requirePrecursor = include_precursor,
    MAPFUN = function(x, y, ppm, tolerance, ...)
        Spectra::joinPeaks(x, y, ppm = 0, tolerance = frag_tol, ...),
    THRESHFUN = function(x) which(is.finite(x) & x >= min_cosine),
    FUN = MsCoreUtils::ndotproduct
)


# ============================= helper: extract metadata from a library =============================
extract_lib_metadata <- function(lib_spectra, target_idx, lib_name) {{
    meta <- spectraData(lib_spectra)
    colnames_avail <- colnames(meta)

    # --- compound name ---
    # Priority: COMPOUND_NAME (semantically correct field) first,
    # then TITLE (which is an internal ID for Spectraverse MGF files
    # but a real compound name in GNPS/MoNA MSP format).
    name <- rep(NA_character_, length(target_idx))
    if ("COMPOUND_NAME" %in% colnames_avail) {{
        name <- meta$COMPOUND_NAME[target_idx]
    }}
    if (all(is.na(name)) && "TITLE" %in% colnames_avail) {{
        name <- meta$TITLE[target_idx]
    }}
    if (all(is.na(name)) && "name" %in% colnames_avail) {{
        name <- meta$name[target_idx]
    }}
    if (all(is.na(name)) && "Name" %in% colnames_avail) {{
        name <- meta$Name[target_idx]
    }}

    # --- SMILES ---
    smiles <- rep(NA_character_, length(target_idx))
    if ("SMILES" %in% colnames_avail) {{
        smiles <- meta$SMILES[target_idx]
    }} else if ("smiles" %in% colnames_avail) {{
        smiles <- meta$smiles[target_idx]
    }}

    # MoNA: SMILES is embedded in Comments field like "SMILES=O=C(...)"
    if (all(is.na(smiles)) && "Comments" %in% colnames_avail) {{
        comments <- as.character(meta$Comments[target_idx])
        has_smiles <- grepl('SMILES=', comments, fixed = TRUE)
        if (any(has_smiles)) {{
            extracted <- rep(NA_character_, length(comments))
            extracted[has_smiles] <- sub('.*SMILES=([^"]+).*', '\\\\1', comments[has_smiles], perl = TRUE)
            extracted[extracted == "" | extracted == "NA"] <- NA_character_
            smiles <- extracted
        }}
    }}

    # --- precursor mz ---
    prec_mz <- rep(NA_real_, length(target_idx))
    tryCatch({{
        prec_mz <- precursorMz(lib_spectra)[target_idx]
    }}, error = function(e) {{
        # precursorMz() threw an error — fall back to column lookup
    }})
    # Second fallback: precursorMz() returned NA (no error), e.g. MoNA MSP
    # where MsBackendMsp does not map "PrecursorMZ:" to the precursorMz slot.
    if (all(is.na(prec_mz))) {{
        if ("PrecursorMZ" %in% colnames_avail) {{
            prec_mz <- as.numeric(meta$PrecursorMZ[target_idx])
        }} else if ("PRECURSOR_MZ" %in% colnames_avail) {{
            prec_mz <- as.numeric(meta$PRECURSOR_MZ[target_idx])
        }}
    }}

    # --- molecular formula ---
    formula <- rep(NA_character_, length(target_idx))
    if ("formula" %in% colnames_avail) {{
        formula <- meta$formula[target_idx]
    }} else if ("FORMULA" %in% colnames_avail) {{
        formula <- meta$FORMULA[target_idx]
    }} else if ("Formula" %in% colnames_avail) {{
        formula <- meta$Formula[target_idx]
    }}

    list(name = name, smiles = smiles, prec_mz = prec_mz, formula = formula)
}}


# ============================= search one library =============================
search_library <- function(lib_path, backend_type, lib_name) {{
    if (!file.exists(lib_path)) {{
        if (explicit_libraries) stop(paste("Requested library not available:", lib_path))
        cat("  Library not found, skipping:", lib_path, "\\n")
        return(data.frame())
    }}

    if (file.size(lib_path) == 0) {{
        if (explicit_libraries) stop(paste("Empty requested library:", lib_path))
        warning(paste("Empty default library:", lib_path))
        return(data.frame())
    }}
    cat("  Loading:", lib_name, "(", lib_path, ")\\n")

    backend <- if (backend_type == "msp") MsBackendMsp() else MsBackendMgf()
    lib_spectra <- tryCatch(Spectra(lib_path, source = backend, BPPARAM = SerialParam()), error=function(e) {{
        stop(paste("Cannot read spectral library:", lib_path, conditionMessage(e)))
    }})

    cat("    Spectra count:", length(lib_spectra), "\\n")

    if (length(lib_spectra) == 0) {{
        if (explicit_libraries) stop(paste("Empty requested library:", lib_path))
        cat("    WARNING: 0 spectra loaded, skipping\\n")
        return(data.frame())
    }}

    # Fix: MsBackendMsp may not map all PrecursorMZ field variants to the
    # precursorMz slot. GNPS uses "PRECURSORMZ:" (all-caps, mapped correctly)
    # but MoNA uses "PrecursorMZ:" (CamelCase, NOT mapped by MsBackendMsp).
    # Without this fix, requirePrecursor=TRUE blocks all MoNA matches because
    # precursorMz() returns NA for every library spectrum.
    if (backend_type == "msp") {{
        pmz <- precursorMz(lib_spectra)
        if (all(is.na(pmz))) {{
            meta_cols <- colnames(spectraData(lib_spectra))
            if ("PrecursorMZ" %in% meta_cols) {{
                precursorMz(lib_spectra) <- as.numeric(
                    spectraData(lib_spectra)$PrecursorMZ
                )
                n_fixed <- sum(!is.na(precursorMz(lib_spectra)))
                cat("    Fixed precursorMz from PrecursorMZ column:",
                    n_fixed, "of", length(lib_spectra), "values\\n")
            }}
        }}
    }}

    original_indices <- seq_along(lib_spectra)
    meta <- spectraData(lib_spectra)
    modes <- rep(NA_character_, length(lib_spectra))
    for (field in colnames(meta)[tolower(colnames(meta)) %in% c("polarity", "ionmode", "ion_mode")]) {{
        values <- tolower(trimws(as.character(meta[[field]])))
        normalized <- rep(NA_character_, length(values))
        normalized[values %in% c("1", "+", "pos", "positive")] <- "positive"
        normalized[values %in% c("0", "-1", "-", "neg", "negative")] <- "negative"
        take <- is.na(modes) & !is.na(normalized)
        modes[take] <- normalized[take]
    }}
    keep <- if (ion_mode == "") original_indices else which(!is.na(modes) & modes == ion_mode)
    polarity_audit[[length(polarity_audit) + 1]] <<- data.frame(
        library_path = lib_path, positive = sum(modes == "positive", na.rm=TRUE),
        negative = sum(modes == "negative", na.rm=TRUE), unknown = sum(is.na(modes)),
        selected = length(keep), requested_mode = ion_mode,
        missing_polarity_policy = if (ion_mode == "") "retained as UNKNOWN" else "excluded; polarity unavailable")
    if (ion_mode != "") {{
        cat("    Polarity unknown (excluded):", sum(is.na(modes)), "selected:", length(keep), "\\n")
        original_indices <- original_indices[keep]
        lib_spectra <- lib_spectra[keep]
        if (length(lib_spectra) == 0) return(data.frame())
    }}
    qm <- precursorMz(query_spectra)
    tm <- precursorMz(lib_spectra)
    valid <- is.finite(tm) & tm > 0
    if (include_precursor) {{
        if (any(!is.finite(qm) | qm <= 0)) stop("include_precursor requires positive query precursor m/z")
        if (!any(valid)) stop(paste("No usable precursor m/z in", lib_path))
        if (!all(valid)) {{
            lib_spectra <- lib_spectra[valid]
            original_indices <- original_indices[valid]
        }}
    }}
    res <- matchSpectra(query_spectra, lib_spectra, match_param, BPPARAM = bp)
    matches <- as.data.frame(MetaboAnnotation::matches(res))
    masses <- sort(tm[valid])
    window <- qm * prec_ppm / 1e6
    within <- if (include_precursor) findInterval(qm + window, masses) -
        findInterval(qm - window, masses, left.open=TRUE) else NA_integer_
    precursor_audit[[length(precursor_audit) + 1L]] <<- data.frame(
        query_feature_id=query_titles, query_precursor_mz=qm, library_source=lib_name,
        library_path=lib_path, precursor_ppm=prec_ppm, fragment_tolerance_da=frag_tol,
        include_precursor=include_precursor, min_cosine=min_cosine,
        library_spectra_before=length(tm), spectra_with_precursor=sum(valid),
        spectra_within_precursor_ppm=within, scored_hits=tabulate(matches$query_idx, length(qm)))
    completed_paths <<- c(completed_paths, lib_path)

    if (nrow(matches) == 0) {{
        cat("    No matches found\\n")
        return(data.frame())
    }}

    cat("    Matches found:", nrow(matches), "\\n")

    # Extract metadata
    meta_info <- extract_lib_metadata(lib_spectra, matches$target_idx, lib_name)

    matches$compound_name <- meta_info$name
    matches$smiles <- meta_info$smiles
    matches$library_precursor_mz <- meta_info$prec_mz
    matches$query_precursor_mz <- qm[matches$query_idx]
    matches$precursor_error_ppm <- (meta_info$prec_mz - matches$query_precursor_mz) /
        matches$query_precursor_mz * 1e6
    matches$precursor_error_ppm[!is.finite(matches$precursor_error_ppm)] <- NA_real_
    matches$formula <- meta_info$formula
    matches$library_source <- lib_name
    matches$library_path <- lib_path
    matches$library_spectrum_index <- original_indices[matches$target_idx]
    matches$target_idx_orig <- matches$library_spectrum_index
    matched_modes <- modes[matches$library_spectrum_index]
    matches$ion_mode <- ifelse(is.na(matched_modes), "UNKNOWN", ifelse(matched_modes == "positive", "POS", "NEG"))

    return(matches)
}}


# ============================= search all libraries =============================
# POS/NEG/UNKNOWN describe individual library spectra before subsetting.
all_matches <- list()

if (explicit_libraries) {{
    for (path in library_paths) {{
        found <- search_library(path, "msp", basename(path))
        if (nrow(found) > 0) {{
            all_matches[[length(all_matches) + 1]] <- found
        }}
    }}
}} else {{
# 1. GNPS
cat("\\n--- Searching GNPS libraries ---\\n")
if (file.exists(gnps_pos_path)) {{
    gnps_pos <- search_library(gnps_pos_path, "msp", "GNPS_POS")
    if (nrow(gnps_pos) > 0) {{
        all_matches[[length(all_matches) + 1]] <- gnps_pos
    }}
}}

if (file.exists(gnps_neg_path)) {{
    gnps_neg <- search_library(gnps_neg_path, "msp", "GNPS_NEG")
    if (nrow(gnps_neg) > 0) {{
        all_matches[[length(all_matches) + 1]] <- gnps_neg
    }}
}}

# 2. MoNA
if (use_mona) {{
    cat("\\n--- Searching MoNA libraries ---\\n")
    if (file.exists(mona_pos_path)) {{
        mona_pos <- search_library(mona_pos_path, "msp", "MoNA_POS")
        if (nrow(mona_pos) > 0) {{
            all_matches[[length(all_matches) + 1]] <- mona_pos
        }}
    }}
    if (file.exists(mona_neg_path)) {{
        mona_neg <- search_library(mona_neg_path, "msp", "MoNA_NEG")
        if (nrow(mona_neg) > 0) {{
            all_matches[[length(all_matches) + 1]] <- mona_neg
        }}
    }}
}}

# 3. Spectraverse (MGF format)
if (use_spectraverse) {{
    cat("\\n--- Searching Spectraverse library ---\\n")
    if (file.exists(spectraverse_path)) {{
        sv <- search_library(spectraverse_path, "mgf", "Spectraverse")
        if (nrow(sv) > 0) {{
            all_matches[[length(all_matches) + 1]] <- sv
        }}
    }}
}}


}}
if (length(polarity_audit) > 0) {{
    write.csv(bind_rows(polarity_audit), file.path(dirname(out_csv), "library_polarity_audit.csv"), row.names=FALSE)
}}
if (length(precursor_audit) > 0) {{
    write.csv(bind_rows(precursor_audit), file.path(dirname(out_csv),
              "precursor_tolerance_audit.csv"), row.names=FALSE)
}}

search_audit <- data.frame(library_path=requested_paths,
    available=file.exists(requested_paths), searched=requested_paths %in% completed_paths)
write.csv(search_audit, file.path(dirname(out_csv), "library_search_audit.csv"), row.names=FALSE)
if (!length(completed_paths)) stop("No usable spectra in requested libraries. No library search completed")
if (any(!search_audit$searched)) {{
    message <- paste("Library search incomplete:", paste(requested_paths[!search_audit$searched], collapse=", "))
    if (explicit_libraries) stop(message)
    warning(message)
}}

# ============================= merge all library results =============================
cat("\\n--- Merging results from all libraries ---\\n")

if (length(all_matches) == 0) {{
    anno_total <- data.frame()
    cat("WARNING: No matches found in any library!\\n")
}} else {{
    # Combine all matches
    anno_total <- bind_rows(all_matches)

    cat("Total raw matches (all libraries, min_cosine >=", min_cosine, "):", nrow(anno_total), "\\n")

    if (nrow(anno_total) > 0) {{
        # Retain all threshold-passing candidates before the legacy top-hit view.
        anno_total$query_feature_id <- query_titles[anno_total$query_idx]
        anno_total$feature_id <- query_features[anno_total$query_idx]
        anno_total$featureID <- anno_total$feature_id
        write.csv(anno_total, file.path(dirname(out_csv), "library_matches_all.csv"), row.names = FALSE)
        # Keep best match per query (highest cosine score)
        anno_total <- anno_total[
            order(anno_total$query_idx, -anno_total$score),
        ]
        anno_total <- anno_total[!duplicated(anno_total$query_idx), ]

        cat("Best matches per query (deduplicated):", nrow(anno_total), "\\n")
    }} else {{
        anno_total <- data.frame()
    }}
}}


if (nrow(anno_total) == 0) {{
    write.csv(data.frame(query_idx=integer(), target_idx=integer(), score=numeric(),
              compound_name=character(), smiles=character(), library_precursor_mz=numeric(),
              query_precursor_mz=numeric(), precursor_error_ppm=numeric(), formula=character(),
              library_source=character(), library_path=character(), library_spectrum_index=integer(),
              target_idx_orig=integer(), ion_mode=character(), query_feature_id=character(),
              feature_id=character(), featureID=character()),
              file.path(dirname(out_csv), "library_matches_all.csv"), row.names=FALSE)
}}

# Initialize annotation fields
feat_table$compound_name <- NA
feat_table$query_feature_id <- NA_character_
feat_table$cosine_score <- NA_real_
feat_table$ion_mode_match <- NA
feat_table$library_precursor_mz <- NA
feat_table$smiles <- NA
feat_table$formula <- NA
feat_table$library_source <- NA


# ============================= merge annotations into feature table =============================
# Query MGF contains XCMS feature IDs (e.g. FT00073) while feat_table
# contains RAMClust compound IDs (e.g. C0044). Build a mapping from
# XCMS feature_id → compound_id using ramclust_clusters.csv, then
# aggregate multiple features mapping to the same compound.
if (nrow(anno_total) > 0) {{

    for (i in seq_len(nrow(anno_total))) {{
        qidx <- anno_total$query_idx[i]
        cid <- query_features[qidx]
        feat_row <- which(feat_table$Feature == cid)
        if (length(feat_row) != 1) stop("Unresolved query feature in match table")

        # Keep best score if multiple features map to same compound
        existing_score <- feat_table$cosine_score[feat_row[1]]
        new_score <- anno_total$score[i]
        if (!is.na(existing_score) && existing_score >= new_score) next

        feat_table$query_feature_id[feat_row[1]] <- query_titles[qidx]
        feat_table$compound_name[feat_row[1]]    <- anno_total$compound_name[i]
        feat_table$cosine_score[feat_row[1]]     <- new_score
        feat_table$ion_mode_match[feat_row[1]]   <- anno_total$ion_mode[i]
        feat_table$library_precursor_mz[feat_row[1]] <- anno_total$library_precursor_mz[i]
        feat_table$smiles[feat_row[1]]           <- anno_total$smiles[i]
        feat_table$formula[feat_row[1]]          <- anno_total$formula[i]
        feat_table$library_source[feat_row[1]]   <- anno_total$library_source[i]
    }}
}}


# ============================= output raw match table =============================
write.csv(
    feat_table,
    out_csv,
    row.names = FALSE
)

n_annotated <- sum(!is.na(feat_table$compound_name))
n_smiles <- sum(!is.na(feat_table$smiles))
cat("\\nSpectral annotation completed!\\n")
cat("Annotated feature table written to:", out_csv, "\\n")
cat("Successfully annotated compounds:", n_annotated, "of", nrow(feat_table), "\\n")
cat("Compounds with SMILES:", n_smiles, "\\n")

if (n_annotated > 0) {{
    lib_counts <- table(feat_table$library_source[!is.na(feat_table$compound_name)])
    cat("Matches by library:\\n")
    for (lib_name in names(lib_counts)) {{
        cat("  ", lib_name, ":", lib_counts[lib_name], "\\n")
    }}
}}


# KEGG lookups supply candidates only. Keep existing identifiers unchanged.
for (field in c("cid", "inchikey", "iupac_name", "kegg_id")) {{
    if (!field %in% names(feat_table)) feat_table[[field]] <- NA_character_
}}
if (kegg_lookup) {{
    audit <- list()
    available <- requireNamespace("KEGGREST", quietly=TRUE)
    if (!available) warning("KEGGREST unavailable. KEGG lookup skipped")
    lookup <- function(fid, method, query, adduct="") {{
        failure <- if (!available) "KEGGREST unavailable" else ""
        hits <- if (available) tryCatch({{
            if (method == "name") KEGGREST::keggFind("compound", query)
            else KEGGREST::keggFind("compound", query, method)
        }}, error=function(e) {{
            failure <<- conditionMessage(e)
            warning(paste("KEGG lookup failed", fid, method, failure))
            NULL
        }}) else NULL
        ids <- unique(names(hits))
        status <- if (nzchar(failure)) "error" else if (!length(ids)) "no_hit" else
                  if (length(ids) > 1) "ambiguous" else "candidate"
        data.frame(feature_id=fid, method=method, query=query, adduct=adduct,
                   candidate_id=if (length(ids)) ids else NA_character_, status=status, error=failure)
    }}
    for (i in seq_len(nrow(feat_table))) {{
        if (!is.na(feat_table$kegg_id[i]) && nzchar(trimws(feat_table$kegg_id[i]))) next
        fid <- feat_table$Feature[i]
        formula <- feat_table$formula[i]
        name <- trimws(sub("[[][^]]*[]].*$", "", sub("^[^!]*!", "", feat_table$compound_name[i])))
        queries <- list()
        if (!is.na(formula) && nchar(formula) >= 2)
            queries$formula <- lookup(fid, "formula", formula)
        if (!is.na(name) && nzchar(name)) queries$name <- lookup(fid, "name", name)
        mz <- feat_table[["mz"]][i]
        if (!any(vapply(queries, function(x) any(!is.na(x$candidate_id)), logical(1))) &&
            is.numeric(mz) && is.finite(mz) && mz > 50) {{
            mode <- feat_table$ion_mode_match[i]
            if (is.na(mode) || mode != "NEG")
                queries$pos <- lookup(fid, "exact_mass", sprintf("%.4f", mz - 1.00727647), "[M+H]+")
            if (is.na(mode) || mode != "POS")
                queries$neg <- lookup(fid, "exact_mass", sprintf("%.4f", mz + 1.00727647), "[M-H]-")
        }}
        if (length(queries)) {{
            records <- bind_rows(queries)
            if (length(unique(na.omit(records$candidate_id))) > 1)
                records$status[!is.na(records$candidate_id)] <- "ambiguous"
            audit[[length(audit)+1]] <- records
        }}
    }}
    header <- data.frame(feature_id=character(), method=character(), query=character(),
                         adduct=character(), candidate_id=character(), status=character(), error=character())
    write.csv(bind_rows(header, audit), file.path(dirname(out_csv), "kegg_lookup_candidates.csv"), row.names=FALSE)
}}
write.csv(feat_table, out_csv_clean, row.names=FALSE)
"""

    with tempfile.NamedTemporaryFile(
        mode='w',
        suffix='.R',
        delete=False
    ) as f:
        f.write(r_script)
        r_file = f.name

    try:
        result = subprocess.run(
            [_get_rscript(), r_file],
            capture_output=True,
            encoding='utf-8'
        )
        if result.returncode != 0:
            print(f"\n[R ERROR] Spectral annotation failed (exit code {result.returncode}):")
            print(result.stderr)
            print(result.stdout)
            error = subprocess.CalledProcessError(result.returncode, result.args, result.stdout, result.stderr)
            lines = result.stderr.splitlines()
            start = next((i for i in reversed(range(len(lines))) if lines[i].startswith("Error")), None)
            reason = result.stderr.strip()[-500:] if start is None else "\n".join(lines[start:]).strip()[:500]
            raise RuntimeError(f"GNPS 谱库检索失败，R 返回 {result.returncode}，{reason}") from error
        if getattr(result, "stderr", ""):
            print(result.stderr)
        # Print R stdout for diagnostics
        if result.stdout:
            for line in result.stdout.strip().split('\n'):
                if line.strip():
                    print(f"  [R] {line.strip()}")

    finally:
        os.unlink(r_file)

    from src.tools.identification.consensus import publish_pathway_candidates
    publish_pathway_candidates(input_dir, output_dir,
        os.path.join(output_dir, "library_matches_all.csv"), tool="GNPS")


# ============================= GNPS 分子网络主实现 =============================

# GNPS
def molecular_networking_gnps_impl(
    input_mgf: str,
    output_dir: str,
    min_cosine: float = 0.7,                # 余弦相似度的最低阈值（GNPS 默认 0.7）
    min_matched_peaks: int = 6,             # 最少匹配碎片峰数（GNPS 默认 6）
    fragment_tol: float = 0.02,             # 碎片离子 m/z 匹配容差（Da）
    top_k: int = 10,                        # 每个节点最多保留 K 条最强边（GNPS 默认 10，MUTUAL）
    *,
    max_connected_size: int = 100,          # 最大连通分量（GNPS 官方默认 100），超限迭代移除最低余弦边
    filter_precursor_window: bool = True,   # 过滤前体 ±17 Da 窗口内碎片峰（GNPS 官方默认开启）
    min_fragment_intensity: float = 0.0,    # 最小碎片峰强度（GNPS 官方默认 0，即不过滤）
    allow_shifted_fragment_matching: bool = False,
    max_precursor_shift: float = 500.0,
):
    """
    基于 GNPS 经典分子网络方法，对所选 MS/MS 谱图进行网络分析。

    算法流程:
    1. 解析所选来源的 MGF 文件
       - 强度按 GNPS modified cosine 预处理：sqrt 变换 + 全谱 L2 归一化（runtime_helpers._parse_mgf）
       - min_fragment_intensity > 0 时剔除低强度碎片峰
       - filter_precursor_window 开启时剔除前体 ±17 Da 窗口内碎片峰（去噪后重新归一化）
    2. 全对全 greedy 余弦相似度计算
    3. 按 min_cosine / min_matched_peaks 过滤边，max_precursor_shift 限制候选质量差
    4. 每个节点保留 MUTUAL TopK 条最强边（边需同时落入两端的 TopK）
    5. max_connected_size 超限连通分量迭代移除最低余弦边（打破 hairball 网络）
    6. 用 NetworkX 构建分子网络，检测连通分量 → 分子家族（molecular families）
    7. 导出 GraphML、边表、节点表、网络统计、图表

    方法参考:
        Wang et al. "Sharing and community curation of mass spectrometry data
        with Global Natural Products Social Molecular Networking."
        Nature Biotechnology, 2016, 34(8), 828–837.
        https://doi.org/10.1038/nbt.3597
        GNPS 官方文档: https://ccms-ucsd.github.io/GNPSDocumentation/docs/networking/

    Parameters
    ----------
    input_mgf : str
        所选 MS/MS 谱图的 MGF 文件路径。
    output_dir : str
        输出目录，保存网络文件和统计表。
    min_cosine : float, default=0.7
        最小余弦相似度阈值。GNPS 默认 0.7，值越高网络越稀疏但置信度越高。
        典型范围：0.6（探索性）到 0.8（高置信度）。
    min_matched_peaks : int, default=6
        最小匹配碎片峰数。GNPS 默认 6，用于排除仅有少量共有碎片的偶然匹配。
        对小分子（< 200 Da）可降低到 4。
    fragment_tol : float, default=0.02
        碎片离子匹配容差（Da）。对于 Orbitrap 高分辨数据，0.02 Da 是合理默认值；
        GNPS 官方默认 0.5 Da 面向低分辨数据，高分辨推荐 0.02 Da。
    top_k : int, default=10
        每个节点保留的最强边数（MUTUAL TopK，GNPS 默认 10）。
        仅当一条边同时落入两端节点的 TopK 才保留，避免 hub 节点产生过多边。
    max_precursor_shift : float, default=500.0
        最大前体质量差（Da），<=0不限；500为此工具默认；方法来源见计划证据。
    max_connected_size : int, default=100
        最大连通分量大小（GNPS "Maximum Connected Component Size"）。
        超限连通分量会迭代移除余弦最低的边，直到所有分量 ≤ 该值，
        用于打破"毛球"（hairball）网络。设为 0 表示不限制。
    filter_precursor_window : bool, default=True
        是否过滤前体 ±17 Da 窗口内的碎片峰（GNPS 官方默认开启）。
        这些碎片峰与前体 m/z 过近、结构信息量低且易造成虚假匹配。
    min_fragment_intensity : float, default=0.0
        最小碎片峰强度。原始峰强度低于该值的碎片峰在 sqrt 变换前剔除。
        GNPS 默认 0（不过滤）。

    Outputs
    -------
    {output_dir}/
    ├── molecular_network.graphml    — 分子网络图（Cytoscape 可直接打开）
    ├── network_edges.csv            — 边表：source, target, cosine, matched_peaks, delta_ppm
    ├── network_nodes.csv            — 节点表：feature_id, precursor_mz, rt, degree, molecular_family
    ├── network_clusters.csv         — 分子家族汇总：family_id, size, avg_cosine
    ├── network_summary.txt          — 网络统计摘要
    └── network_topology.png / degree_distribution.png / cosine_distribution.png 等图表

    Notes
    -----
    - 全对全比较的计算量随谱图数量增加。输入范围由调用方明确选择，交接时保留全部所选谱图。
    - MS-Cluster 谱图预聚类（GNPS 默认开启、合并冗余谱图）当前未实现，属已知限制。
    """

    print("\n[GNPS Molecular Networking] 开始经典分子网络分析...")
    print(f"  输入 MGF: {input_mgf}")
    print(f"  参数: min_cosine={min_cosine}, min_matched_peaks={min_matched_peaks}, "
          f"fragment_tol={fragment_tol}, top_k={top_k}, "
          f"max_connected_size={max_connected_size}, "
          f"filter_precursor_window={filter_precursor_window}, "
          f"min_fragment_intensity={min_fragment_intensity}")

    t_start = time.time()

    # ========== 输入验证 ==========
    if not os.path.isfile(input_mgf):
        raise FileNotFoundError(
            f"输入 MGF 文件未找到: {input_mgf}\n"
            "请核对 input_mgf。使用差异特征时，请检查 materialize_identification_dir "
            "交接目录中的 differential_spectra.mgf。"
        )

    os.makedirs(output_dir, exist_ok=True)

    # ========== 1. 解析 MGF（GNPS modified cosine 预处理） ==========
    print("\n  [Step 1/6] 解析 MGF 谱图（sqrt + L2 归一化）...")
    spectra = _parse_mgf(input_mgf, min_intensity=min_fragment_intensity)

    if len(spectra) < 2:
        raise ValueError(
            f"MGF 文件中仅有 {len(spectra)} 个有效谱图，"
            f"至少需要 2 个谱图才能构建网络。"
        )

    # --- 前体窗口过滤：剔除前体 ±17 Da 内的碎片峰，随后重新归一化 ---
    if filter_precursor_window:
        filtered_n = _apply_precursor_window_filter(spectra)
        if filtered_n > 0:
            print(f"    前体窗口过滤: 剔除 {filtered_n} 个前体 ±17 Da 内碎片峰")

    print(f"    成功解析 {len(spectra)} 个有效谱图")

    # ========== 2. 全对全余弦相似度 ==========
    print("\n  [Step 2/6] 全对全余弦相似度计算...")
    all_edges = _compute_all_vs_all_similarity(
        spectra=spectra,
        fragment_tol=fragment_tol,
        allow_shifted_fragment_matching=allow_shifted_fragment_matching,
        max_precursor_shift=max_precursor_shift,
    )

    # ========== 3. 过滤边 ==========
    print("\n  [Step 3/6] 边过滤...")
    print(f"    min_cosine >= {min_cosine}")
    print(f"    min_matched_peaks >= {min_matched_peaks}")
    print(f"    max_precursor_shift <= {max_precursor_shift} Da (network mass-difference limit; provenance recorded in plan)")

    edges_df = pd.DataFrame(all_edges, columns=[
        "source", "target", "cosine", "matched_peaks",
        "precursor_delta_ppm",
    ])
    edges_df_filtered = edges_df[
        (edges_df["cosine"] >= min_cosine) &
        (edges_df["matched_peaks"] >= min_matched_peaks)
    ].copy()

    # 候选谱对的最大前体质量差已由 max_precursor_shift 在共享相似度函数中约束。
    print(f"    过滤前: {len(edges_df)} 条边")
    print(f"    过滤后: {len(edges_df_filtered)} 条边")

    # ========== 4. MUTUAL Top-K 过滤 ==========
    print("\n  [Step 4/6] MUTUAL Top-K 过滤...")
    # 每条边须同时落入 source 与 target 各自的 TopK（GNPS 官方 MUTUAL TopK）
    if top_k > 0 and len(edges_df_filtered) > 0:
        edges_df_filtered = _apply_network_topk(edges_df_filtered, top_k)

        print(f"    MUTUAL Top-{top_k} 过滤后: {len(edges_df_filtered)} 条边")

    # ========== 5. 构建网络图 + max_connected_size 打破大团 ==========
    print("\n  [Step 5/6] 构建 NetworkX 分子网络...")

    G = nx.Graph()

    # 添加节点：即使没有边的孤立节点也加入
    for sp in spectra:
        attrs = {"precursor_mz": round(sp["precursor_mz"], 4),
                 "num_peaks": len(sp["mz_array"])}
        if sp["rt"] is not None:
            attrs["rt"] = round(sp["rt"], 2)
        if sp.get("charge"):
            attrs["charge"] = sp["charge"]
        G.add_node(sp["feature_id"], **attrs)

    # 添加边
    for _, row in edges_df_filtered.iterrows():
        G.add_edge(
            str(row["source"]),
            str(row["target"]),
            cosine=row["cosine"],
            matched_peaks=int(row["matched_peaks"]),
            delta_ppm=row["precursor_delta_ppm"],
        )

    # --- max_connected_size：超限连通分量迭代移除最低余弦边（GNPS 官方策略） ---
    removed_edges = _enforce_max_connected_size(G, max_connected_size)
    if removed_edges:
        print(f"    max_connected_size={max_connected_size}: 移除 {removed_edges} 条最低余弦边打破大团")
        edges_df_filtered = _edges_df_from_graph(G, columns=list(edges_df.columns))

    # 计算连通分量 → 分子家族
    connected_components = list(nx.connected_components(G))
    family_map = {}
    for i, comp in enumerate(connected_components):
        family_id = f"MF_{i + 1:04d}"
        for node in comp:
            family_map[node] = family_id

    # 将分子家族信息写入图节点
    for node in G.nodes():
        G.nodes[node]["molecular_family"] = family_map.get(node, "singleton")
        G.nodes[node]["degree"] = G.degree(node)

    n_nodes = G.number_of_nodes()
    n_edges = G.number_of_edges()
    n_families = len(connected_components)
    n_singletons = sum(1 for comp in connected_components if len(comp) == 1)

    print(f"    节点数: {n_nodes}")
    print(f"    边数: {n_edges}")
    print(f"    分子家族数: {n_families}")
    print(f"    孤立节点数: {n_singletons}")

    # ========== 6. 导出结果 ==========
    print("\n  [Step 6/6] 导出网络文件...")

    # --- GraphML（Cytoscape 兼容）---
    graphml_path = os.path.join(output_dir, "molecular_network.graphml")
    nx.write_graphml(G, graphml_path)
    print(f"    ✅ GraphML: {graphml_path}")

    # --- 边表 CSV ---
    edges_out = os.path.join(output_dir, "network_edges.csv")
    edges_df_filtered.to_csv(edges_out, index=False)
    print(f"    ✅ 边表: {edges_out}")

    # --- 节点表 CSV ---
    nodes_data = []
    for node, attrs in G.nodes(data=True):
        nodes_data.append({
            "feature_id": node,
            "precursor_mz": attrs.get("precursor_mz"),
            "rt": attrs.get("rt"),
            "charge": attrs.get("charge"),
            "num_peaks": attrs.get("num_peaks"),
            "degree": attrs.get("degree", 0),
            "molecular_family": attrs.get("molecular_family", "singleton"),
        })
    nodes_df = pd.DataFrame(nodes_data)
    nodes_out = os.path.join(output_dir, "network_nodes.csv")
    nodes_df.to_csv(nodes_out, index=False)
    print(f"    ✅ 节点表: {nodes_out}")

    # --- 分子家族汇总 ---
    cluster_rows = []
    for i, comp in enumerate(connected_components):
        # 计算家族内平均余弦相似度
        subgraph = G.subgraph(comp)
        cosine_values = []
        for u, v, d in subgraph.edges(data=True):
            cosine_values.append(d.get("cosine", 0))
        avg_cosine = np.mean(cosine_values) if cosine_values else 0.0

        # 收集家族成员的 m/z 范围
        mz_values = [G.nodes[n].get("precursor_mz", 0) or 0 for n in comp]
        mz_values = [m for m in mz_values if m > 0]

        cluster_rows.append({
            "molecular_family": f"MF_{i + 1:04d}",
            "size": len(comp),
            "members": "|".join(sorted(comp)),
            "avg_cosine": round(avg_cosine, 4),
            "min_mz": round(min(mz_values), 4) if mz_values else None,
            "max_mz": round(max(mz_values), 4) if mz_values else None,
        })

    cluster_df = pd.DataFrame(cluster_rows)
    # 按家族大小降序排列
    if len(cluster_df) > 0:
        cluster_df = cluster_df.sort_values("size", ascending=False).reset_index(drop=True)
    clusters_out = os.path.join(output_dir, "network_clusters.csv")
    cluster_df.to_csv(clusters_out, index=False)
    print(f"    ✅ 分子家族: {clusters_out}")

    # --- 网络统计摘要 ---
    t_elapsed = time.time() - t_start
    summary_lines = [
        "=" * 60,
        "  GNPS Molecular Networking — 网络统计摘要",
        "=" * 60,
        f"  输入文件: {input_mgf}",
        f"  总谱图数: {len(spectra)}",
        f"  节点数: {n_nodes}",
        f"  边数: {n_edges}",
        f"  分子家族数: {n_families}",
        f"  孤立节点数 (singletons): {n_singletons}",
        f"  最大分子家族: {cluster_df.iloc[0]['size'] if len(cluster_df) > 0 else 0} 个节点",
        "",
        "  参数:",
        f"    min_cosine = {min_cosine}",
        f"    min_matched_peaks = {min_matched_peaks}",
        f"    fragment_tol = {fragment_tol} Da",
        f"    top_k = {top_k} (MUTUAL)",
        f"    max_precursor_shift = {max_precursor_shift} Da",
        f"    max_connected_size = {max_connected_size}",
        f"    filter_precursor_window = {filter_precursor_window}",
        f"    min_fragment_intensity = {min_fragment_intensity}",
        f"    allow_shifted_fragment_matching = {allow_shifted_fragment_matching}",
        "",
        "  连通性:",
    ]

    if n_edges > 0:
        degrees = [d for _, d in G.degree()]
        summary_lines.extend([
            f"    平均度: {np.mean(degrees):.2f}",
            f"    最大度: {np.max(degrees)}",
            f"    网络密度: {nx.density(G):.6f}",
            f"    平均聚类系数: {nx.average_clustering(G):.4f}",
        ])
    else:
        summary_lines.append("    (无有效边)")

    if removed_edges > 0:
        summary_lines.append(f"    max_connected_size 打破移除边数: {removed_edges}")

    summary_lines.extend([
        "",
        f"  运行时间: {t_elapsed:.1f} 秒",
        "",
        "  输出文件:",
        f"    {graphml_path}",
        f"    {edges_out}",
        f"    {nodes_out}",
        f"    {clusters_out}",
        "=" * 60,
    ])

    summary_out = os.path.join(output_dir, "network_summary.txt")
    with open(summary_out, "w", encoding="utf-8") as f:
        f.write("\n".join(summary_lines))

    # 同时打印到控制台
    for line in summary_lines:
        print(line)

    print("\n✅ [GNPS] 分子网络分析完成!")

    # 如果网络为空，给出提示
    if n_edges == 0:
        print("\n⚠️  警告: 当前参数下未生成任何边。建议:")
        print(f"    - 降低 min_cosine (当前 {min_cosine}) → 尝试 0.5-0.6")
        print(f"    - 降低 min_matched_peaks (当前 {min_matched_peaks}) → 尝试 3-4")
        print(f"    - 增大 fragment_tol (当前 {fragment_tol}) → 尝试 0.05 Da")
        print("    - 检查谱图质量、匹配证据及方法假设；不因边少自动放宽阈值")

    # --- 生成图表 ---
    generate_network_figures(
        method="gnps",
        output_dir=output_dir,
        G=G,
        edges_df=edges_df_filtered,
        title_prefix="GNPS",
    )
