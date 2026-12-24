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
implementation. The retired top-level `src.tools.plsda_validation` import path is not
available. Callers use the validation package adapter or the canonical producer module.

Fold CSV readers preserve literal `NA` labels in both Python and R. Public numeric
options are validated before any integer or boolean conversion. Subject-exchange
declarations require actual booleans, and infeasible nested subject splits are saved
as explicit `inner_split` failures. The reference one-shot R backend has a bounded
`MOA_FOLD_ROPLS_TIMEOUT_SECONDS` timeout and kills its owned process group on expiry.
The MCP fold-validation entry runs the long operation in a worker thread.
