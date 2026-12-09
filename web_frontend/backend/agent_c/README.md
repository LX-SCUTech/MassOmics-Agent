# C-stage report backend

`bio_targets.py` reads current B artifacts and constructs citable result facts.
Enrichment significance and reaction-graph topology/network results retain separate roles.
Graph result rows require consistent audit evidence; model direction does not establish sample flux.
Consensus candidate rows retain tool-specific scores, original MSI and conflict evidence.
`bio_interpretation.py` carries these facts into the interpretation evidence pack.
`bio_literature.py` persists the graph/candidate/conflict records and analysis states;
its evidence fingerprint includes these fields. Candidate conflicts remain scoped
to their namespace, comparison, attempt and producer directory.
`report_audit.py` records analysis boundaries and renders factual report sections.
