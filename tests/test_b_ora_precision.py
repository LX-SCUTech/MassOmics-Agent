"""Machine-readable ORA evidence retains significant probabilities below 1e-6."""
import pandas as pd
import pytest
from scipy.stats import hypergeom

from src.tools.pathway_enrichment import _enrichment as producer


def test_ora_csv_preserves_small_nonzero_probability_and_adjustments(tmp_path, monkeypatch):
    compounds = [f'C{i:05d}' for i in range(1, 49)]
    pathways = {'signal': set(compounds[:12]), 'background': set(compounds[12:])}
    monkeypatch.setattr(producer, '_load_compound_pathway', lambda path=None: (
        {c: {name} for name, members in pathways.items() for c in members}, pathways))
    frame = pd.DataFrame({'feature_id': [f'f{i}' for i in range(48)], 'kegg_id': compounds,
                          'pvalue': [0.001] * 12 + [0.8] * 36})
    source = tmp_path / 'statistical_analysis_metax_result.csv'
    frame.to_csv(source, index=False)
    output = tmp_path / 'out'
    producer.enrichment_analysis_metaboanalyst_impl(str(source), str(output),
        observed_universe=compounds, min_gs=1, max_gs=500)
    result = pd.read_csv(output / 'enrichment_analysis_metaboanalyst_result.csv')
    row = result.loc[result.pathway.eq('signal')].iloc[0]
    expected = hypergeom.sf(11, 48, 12, 12)
    assert 0 < row.raw_p < 1e-6
    assert row.raw_p == pytest.approx(expected, rel=1e-12, abs=0)
    assert row.holm_p > 0 and row.fdr > 0
