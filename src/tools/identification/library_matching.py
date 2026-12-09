"""Library-matching (algorithm) entries for module 04 (identification).

Thin compatibility adapters to the single existing implementation in
:mod:`src.tools.identification._library_matching`. Each scoring algorithm already has its own
``*_impl`` function and its own result/mode files there; this module gives every
algorithm an independent import path without copying the shared matching engine
(``_run_library_match``), the similarity kernels or the model loaders.

Algorithms (method identity is the producer function, never substituted here):

======================  ===================================================  ================
name                    scoring / backend                                    needs
======================  ===================================================  ================
``cosine``              modified cosine (sqrt + greedy tolerance pairing)     pure Python
``jaccard``             tolerance Jaccard (binary set semantics)              pure Python
``spectral_entropy``    Li 2021 spectral entropy                              pure Python
``spec2vec``            Spec2Vec (gensim Word2Vec model)                      model file
``ms2deepscore``        MS2DeepScore (torch weights)                          weights
``blink``               REM-BLINK (RandomForest weights)                      weights
``msbert``              MS-BERT (transformer checkpoint)                      checkpoint
======================  ===================================================  ================

Model-backed methods require their declared dependencies and local weights. Missing
resources raise an explicit error before matching; classic algorithms have separate
entries. The single authoritative engine is `_library_matching.py`.
"""

from __future__ import annotations

from src.tools.identification._library_matching import (
    library_match_blink_impl as _blink_impl,
)
from src.tools.identification._library_matching import (
    library_match_cosine_impl as _cosine_impl,
)
from src.tools.identification._library_matching import (
    library_match_jaccard_impl as _jaccard_impl,
)
from src.tools.identification._library_matching import (
    library_match_ms2deepscore_impl as _ms2deepscore_impl,
)
from src.tools.identification._library_matching import (
    library_match_msbert_impl as _msbert_impl,
)
from src.tools.identification._library_matching import (
    library_match_spec2vec_impl as _spec2vec_impl,
)
from src.tools.identification._library_matching import (
    library_match_spectral_entropy_impl as _spectral_entropy_impl,
)

#: Producer module that owns the shared engine and every similarity kernel.
implementation = "src.tools.identification._library_matching"

#: Method name -> producer function name (documentation; used by tests/registry docs).
produces = {
    "cosine": "library_match_cosine_impl",
    "jaccard": "library_match_jaccard_impl",
    "spectral_entropy": "library_match_spectral_entropy_impl",
    "spec2vec": "library_match_spec2vec_impl",
    "ms2deepscore": "library_match_ms2deepscore_impl",
    "blink": "library_match_blink_impl",
    "msbert": "library_match_msbert_impl",
}


def cosine(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,
    min_match_peaks: int = 3,
    min_score: float = 0.2,
    top_k: int = 3,
    mz_power: float = 0.0,
    intensity_power: float = 0.5,
    precursor_mz_tol_da: float | None = 0.02,
    use_precursor_shift: bool = False,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_cosine_impl``."""
    return _cosine_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        mz_tol_da=mz_tol_da,
        min_match_peaks=min_match_peaks,
        min_score=min_score,
        top_k=top_k,
        mz_power=mz_power,
        intensity_power=intensity_power,
        precursor_mz_tol_da=precursor_mz_tol_da,
        use_precursor_shift=use_precursor_shift,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def jaccard(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,
    min_match_peaks: int = 3,
    min_score: float = 0.2,
    top_k: int = 3,
    intensity_power: float = 1.0,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_jaccard_impl`` (``intensity_power`` is inert)."""
    return _jaccard_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        mz_tol_da=mz_tol_da,
        min_match_peaks=min_match_peaks,
        min_score=min_score,
        top_k=top_k,
        intensity_power=intensity_power,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def spectral_entropy(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    mz_tol_da: float = 0.02,
    min_score: float = 0.3,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    noise_threshold: float = 0.01,
    min_mz: float = -1.0,
    max_mz: float = -1.0,
    max_peak_num: int = -1,
    weighted: bool = True,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_spectral_entropy_impl``."""
    return _spectral_entropy_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        mz_tol_da=mz_tol_da,
        min_score=min_score,
        top_k=top_k,
        precursor_mz_tol_da=precursor_mz_tol_da,
        noise_threshold=noise_threshold,
        min_mz=min_mz,
        max_mz=max_mz,
        max_peak_num=max_peak_num,
        weighted=weighted,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def spec2vec(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    spec2vec_model_path: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.2,
    top_k: int = 3,
    intensity_weighting_power: float = 0.5,
    allowed_missing_percentage: float = 10.0,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_spec2vec_impl``."""
    return _spec2vec_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        spec2vec_model_path=spec2vec_model_path,
        mz_tol_da=mz_tol_da,
        min_score=min_score,
        top_k=top_k,
        intensity_weighting_power=intensity_weighting_power,
        allowed_missing_percentage=allowed_missing_percentage,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def ms2deepscore(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    ms2deepscore_model_path: str | None = None,
    mz_tol_da: float = 0.01,
    ion_mode: str = "positive",
    min_score: float = 0.5,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_ms2deepscore_impl``."""
    return _ms2deepscore_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        ms2deepscore_model_path=ms2deepscore_model_path,
        mz_tol_da=mz_tol_da,
        ion_mode=ion_mode,
        min_score=min_score,
        top_k=top_k,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def blink(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    blink_pos_model: str | None = None,
    blink_neg_model: str | None = None,
    ion_mode: str = "positive",
    min_predicted_score: float = 0.005,
    top_k: int = 3,
    mz_tol_da: float = 0.01,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_blink_impl``."""
    return _blink_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        blink_pos_model=blink_pos_model,
        blink_neg_model=blink_neg_model,
        ion_mode=ion_mode,
        min_predicted_score=min_predicted_score,
        top_k=top_k,
        mz_tol_da=mz_tol_da,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )


def msbert(
    input_dir: str,
    output_dir: str,
    reference_path: str | None = None,
    msbert_model_dir: str | None = None,
    mz_tol_da: float = 0.01,
    min_score: float = 0.5,
    top_k: int = 3,
    precursor_mz_tol_da: float | None = None,
    precursor_mass_policy: str = "legacy_da",
    precursor_ppm_tolerance: float | None = None,
    precursor_mass_parameter_source: str = "",
) -> None:
    """Delegate to ``step10.library_match_msbert_impl``."""
    return _msbert_impl(
        input_dir=input_dir,
        output_dir=output_dir,
        reference_path=reference_path,
        msbert_model_dir=msbert_model_dir,
        mz_tol_da=mz_tol_da,
        min_score=min_score,
        top_k=top_k,
        precursor_mz_tol_da=precursor_mz_tol_da,
        precursor_mass_policy=precursor_mass_policy,
        precursor_ppm_tolerance=precursor_ppm_tolerance,
        precursor_mass_parameter_source=precursor_mass_parameter_source,
    )
