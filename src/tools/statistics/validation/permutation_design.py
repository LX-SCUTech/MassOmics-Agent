"""Subject-level permutation checks delegated to the validation producer."""

from __future__ import annotations

from typing import Any, Sequence


def assess_subject_permutation_eligibility(
    labels: Sequence[Any],
    samples: Sequence[str],
    subject_of_sample: dict[str, str],
    *,
    declared_exchangeable: bool,
) -> dict[str, str]:
    """Return the producer's subject exchangeability decision.

    This function validates the supplied mapping and delegates the statistical
    decision to ``src.tools.statistics.validation._fold_validation``; it does not define a new
    permutation rule.
    """
    if not isinstance(declared_exchangeable, bool):
        raise TypeError("declared_exchangeable must be a bool")
    if len(labels) != len(samples):
        raise ValueError("labels and samples must have the same length")
    normalized_samples = [str(sample) for sample in samples]
    if len(set(normalized_samples)) != len(normalized_samples):
        raise ValueError("samples must be unique")
    normalized_subjects = {
        str(sample): ("" if subject is None else str(subject).strip())
        for sample, subject in subject_of_sample.items()
    }
    missing = [sample for sample in normalized_samples
               if not normalized_subjects.get(sample)]
    if missing:
        raise ValueError(f"subject mapping is missing sample IDs: {missing[:20]}")

    from src.tools.statistics.validation._fold_validation import _subject_permutation_eligibility

    return _subject_permutation_eligibility(
        labels,
        normalized_samples,
        normalized_subjects,
        declared_exchangeable,
    )


def require_permutation_eligibility(
    labels: Sequence[Any],
    samples: Sequence[str],
    subject_of_sample: dict[str, str],
    *,
    declared_exchangeable: bool,
) -> dict[str, str]:
    """Return an applicable design or raise with the producer's reason."""
    result = assess_subject_permutation_eligibility(
        labels,
        samples,
        subject_of_sample,
        declared_exchangeable=declared_exchangeable,
    )
    if result["status"] != "applicable":
        raise ValueError(result["reason"])
    return result


__all__ = [
    "assess_subject_permutation_eligibility",
    "require_permutation_eligibility",
]
