# statistics/validation

This package exposes the existing nested PLS-DA fold-validation implementation
through `run_plsda_fold_validation`. It does not implement fold assignment,
preprocessing, model fitting, VIP calculation, or permutation statistics.

`subject_column` is forwarded to the existing producer, which assigns each
subject's samples to one fold. `time_column` is recorded as design metadata;
this entry does not fit a time effect. The producer writes the fold and
permutation audits. The adapter adds `plsda_validation_module_audit.json` with
the declared subject, time, and group columns and the producer's result.

Subject-level permutation eligibility is exposed by
`assess_subject_permutation_eligibility` and
`require_permutation_eligibility`; both delegate the decision to the existing
producer helper. An undeclared or unsupported exchange design cannot be
reported as an applicable permutation.

The model implementation remains R/ropls. Unit tests with a fake backend
verify delegation and design behavior; they do not establish real R/ropls
execution. The producer's runtime audit must be checked for that evidence.

## Canonical validation source

`_fold_validation.py` holds the unique fold splitting, preprocessing and permutation
implementation. `src.tools.plsda_validation` aliases the same module object.
