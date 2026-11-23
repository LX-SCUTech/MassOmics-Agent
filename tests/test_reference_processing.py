"""Observable local-reference boundaries; no remote model or real OCR needed."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from plan.reference_processing import prepare_references


def test_method_code_negation_and_supplement_after_bibliography_survive(tmp_path):
    source = tmp_path/'paper.md'
    source.write_text('# Independent paper\n\n## Methods\n\nDo not transform twice; intensity 1000, RT 0–12 min.\n\n```R\nReferences <- 1000\n```\n\n## References\n\nCited author 10.1234/unrelated\n\n## Supplementary methods\n\nmetNor(threads=4)\n\n## Data availability\n\nhttps://zenodo.org/record/1')
    original = source.read_bytes()
    context, audits = prepare_references(str(source), max_chars=5000)
    assert 'Cited author' not in context
    assert all(x in context for x in ['Do not transform twice', '1000', '0–12 min', 'References <-', 'metNor(threads=4)', 'https://zenodo.org/record/1'])
    assert source.read_bytes() == original
    assert any(b['action']=='omitted_bibliography' for b in audits[0]['blocks'])
    assert all('line_start' in b for b in audits[0]['blocks'])


def test_multiple_sources_fairness_order_budget_and_notes(tmp_path):
    a,b = tmp_path/'a.md', tmp_path/'b.txt'
    a.write_text('# A\n\n'+'long text\n\n'*300+'## Methods\n\nDO NOT replace 0.02 Da with ppm.')
    b.write_text('SUPPLEMENT metNor optimization=TRUE, multiple=5')
    for paths in [(a,b),(b,a)]:
        refs = f'{paths[0]}; {paths[1]}; 用户备注: 保留单位'
        context,audits = prepare_references(refs, max_chars=1800)
        assert '0.02 Da' in context and 'optimization=TRUE' in context
        assert '用户备注: 保留单位' in context
        assert sum(row['output_chars'] for row in audits)<=1800
        assert any(block['action']=='truncated_budget' for row in audits for block in row['blocks'])


def test_remote_missing_and_outside_images_are_observable(tmp_path):
    path = tmp_path/'paper.md'
    path.write_text('# T\n\n![](missing.png)\n\n![](https://example.org/a.png)\n\n![](../outside.png)')
    _,audit = prepare_references(str(path))
    assert len(audit[0]['images'])==3
    assert all(row['status']=='unreadable' for row in audit[0]['images'])


@pytest.mark.parametrize('budget', [0,-1,True,'100'])
def test_invalid_budget_rejected(budget):
    with pytest.raises(ValueError):
        prepare_references('query',max_chars=budget)


def test_plain_query_and_notes_preserve_original_semantics():
    text = '非靶向 LC-MS 方法；只作参考，请保留方法否定条件'
    assert prepare_references(text)==(text,[])


def test_ocr_text_reaches_reference_context_and_audit(monkeypatch,tmp_path):
    import plan.reference_processing as rp
    source=tmp_path/'paper.md'
    image=tmp_path/'fig.png'
    image.write_bytes(b'image')
    source.write_text('# T\n\n**Fig. 3.** PLS-DA validation\n\n![](fig.png)')
    monkeypatch.setattr(rp.shutil,'which',lambda _: '/usr/bin/tesseract')
    def run(cmd,**kwargs):
        return SimpleNamespace(stdout='tesseract test' if '--version' in cmd else '4 components 200 permutations',stderr='',returncode=0)
    monkeypatch.setattr(rp.subprocess,'run',run)
    context,audit=prepare_references(str(source),max_chars=5000)
    assert '4 components 200 permutations' in context
    assert audit[0]['images'][0]['status']=='success'
    assert audit[0]['images'][0]['image_hash']
