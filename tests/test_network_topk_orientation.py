import pandas as pd

from src.tools.step12_molecular_networking import _apply_topk


def test_mutual_topk_counts_both_edge_orientations():
    edges = pd.DataFrame({"source": ["A", "H", "H"], "target": ["H", "B", "C"],
                          "cosine": [0.95, 0.9, 0.8]})
    result = _apply_topk(edges, 1)
    assert list(zip(result["source"], result["target"])) == [("A", "H")]
    reversed_edges = edges.rename(columns={"source": "target", "target": "source"})
    reversed_result = _apply_topk(reversed_edges, 1)
    assert len(reversed_result) == 1
    assert set(reversed_result.iloc[0][["source", "target"]]) == {"A", "H"}
