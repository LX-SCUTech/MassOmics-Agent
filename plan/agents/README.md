# Independent planning roles

`base.py` adapts plain-text and extended completion callbacks, applies per-role
configuration and bounds JSON/truncation retries. Each role whitelists its context.
Knowledge queries are host-mediated and evidence identity remains in EvidenceLedger.
No role may invoke another role or run scientific tools directly.

- `knowledge_agent.py`: bounded JSON read_skill/search_rag/finalize loop and ledger.
- `core_planner_agent.py`: core plans, core figure hints and local revision patches.
- `scientific_reviewer_agent.py`: independent tool decisions and scientific concerns.
- `visualization_report_agent.py`: graph/report completion and gated plotting skills.
