"""03 validation entry points backed by the existing PLS-DA implementation."""

from .permutation_design import (
    assess_subject_permutation_eligibility,
    require_permutation_eligibility,
)
from .plsda_fold import run_plsda_fold_validation

__all__ = [
    "assess_subject_permutation_eligibility",
    "require_permutation_eligibility",
    "run_plsda_fold_validation",
]
