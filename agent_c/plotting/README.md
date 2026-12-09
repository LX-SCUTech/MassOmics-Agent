# Shared C plotting

This package renders and edits scientific figures from existing analysis results.
`journal_export.py` saves Matplotlib and native Vega-Lite figures as PNG/PDF/editable SVG with actual
resolution and font-audit records. The Web journal-export module is a compatibility
alias to this implementation. Plot data, statistics and layout are preserved.

`web_llm.py` delegates complete report responses to the deployment client's
non-streaming completion method, preserving the requested output budget and
recording applied budget, finish reason and elapsed time. Model availability and
full manuscript correctness require separate runtime evidence.

For DeepSeek C report requests, the transport uses the documented
`thinking: {type: disabled}` request body. This was verified against the configured
gateway; it preserves output-budget and scientific content checks. Other models
retain their existing request behavior. Finish reason belongs to the returned
nonempty response, including the fallback after an empty retry.
