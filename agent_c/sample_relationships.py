"""Sample relationships from bound observations. Never fit a replacement model."""
from itertools import combinations
import json
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, is_valid_linkage, leaves_list

from src.table_contracts import sample_name, table_sha256


def _table(item):
    path = Path(item['path'])
    if item.get('sha256') and table_sha256(path) != item['sha256']:
        raise ValueError('Published model table changed')
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def _hca(files, plan):
    receipt, = [f for f in files if f['name'] == 'python_callable_result.json']
    if receipt.get('sha256') and table_sha256(Path(receipt['path'])) != receipt['sha256']:
        raise ValueError('Changed HCA audit')
    payload = json.loads(Path(receipt['path']).read_text())
    if payload['tool'] != 'statistics_unsupervised_hca':
        raise ValueError('Wrong HCA producer')
    result = payload['result']
    meta = result['meta']
    if meta['observations'] != 'samples' or meta['method'] != 'hca':
        raise ValueError('Not a sample clustering')
    refs = []
    inline_refs = []

    def get(name):
        sources = [i for i in files if i['name'] == name + '.csv']
        if sources:
            item, = sources
            refs.append(item['id'])
            return _table(item)
        inline_refs.append(receipt['id'])
        inline = result[name]
        if inline['type'] != 'table':
            raise ValueError('Expected inline table')
        return pd.DataFrame(inline['rows'], columns=inline['columns'])

    labels = get('labels')
    ids = [sample_name(x) for x in labels.sample_id]
    tree = get('linkage')[['child1', 'child2', 'distance', 'count']].to_numpy(float)
    n = len(ids)
    if (n != meta['n_samples'] or n != len(set(ids)) or not all(ids) or tree.shape != (n-1, 4)
            or not np.isfinite(tree).all() or np.any(tree < 0) or not is_valid_linkage(tree)
            or not np.equal(tree[:, :2], np.floor(tree[:, :2])).all()):
        raise ValueError('Invalid sample linkage')
    sizes = [1] * n
    for left, right, _, count in tree:
        sizes.append(sizes[int(left)] + sizes[int(right)])
        if sizes[-1] != count:
            raise ValueError('Invalid node count')
    cut = meta['cutoff']
    clusters = fcluster(tree, t=cut.get('height', cut.get('n_clusters')), criterion=cut['criterion'])
    if (len(set(clusters)) != meta.get('n_clusters_formed', len(set(clusters)))
            or not np.array_equal(labels.linkage_order.to_numpy(float)[leaves_list(tree)], np.arange(n))
            or not np.array_equal(clusters, labels.cluster.to_numpy(float))):
        raise ValueError('Inconsistent HCA partition')
    groups = {s: plan['sample_groups'][s] for s in ids}
    return dict(inputs=list(dict.fromkeys(refs + inline_refs)), owner=receipt['owner'], source='executed_hca',
                sample_groups=groups, clusters=dict(zip(ids, clusters.tolist())),
                metric=meta['metric'], linkage_method=meta['linkage_method'], cutoff=cut,
                n_samples=n, n_features=meta['n_features'], contrast_id=meta['contrast_id']), tree, meta


def render(inputs, inventory, facts, path, job):
    from agent_c.scientific_plots import render_hca_dendrogram

    owner = inputs[0]['owner']
    files = [i for i in inventory['files'] if i['owner'] == owner]
    model, tree, _ = _hca(files, inventory['plan'])
    if model not in facts.get('clusterings', []) or model['inputs'] != [i['id'] for i in inputs]:
        raise ValueError('Choose the recorded HCA input pair from clusterings')
    directory = path.parent / (path.stem + '_tree')
    directory.mkdir(exist_ok=True)
    linkage = pd.DataFrame(tree, columns=['left','right','distance','count'])
    linkage.to_csv(directory / 'hca_linkage.csv', index=False)
    # Preserve both the merge indices and the leaf-to-sample mapping in the figure companion.
    labels = list(model['sample_groups'])
    for side in ('left', 'right'):
        linkage[side + '_sample'] = [labels[int(i)] if i < len(labels) else '' for i in linkage[side]]
    linkage.to_csv(path.with_suffix('.csv'), index=False)
    pd.DataFrame(model['sample_groups'].items(), columns=['Sample','Group']).to_csv(directory / 'hca_samples.csv', index=False)
    render_hca_dendrogram(directory, path, job)
    sources = [dict(id=i['id'], owner=i['owner'], sha256=table_sha256(Path(i['path']))) for i in inputs]
    return 'hca_dendrogram', dict(model, sources=sources)


def geometry(frame, groups):
    if (frame.empty or not frame.index.is_unique or set(frame.index) != set(groups)
            or not np.isfinite(frame.to_numpy()).all()):
        raise ValueError('Incomplete score data')
    centers, spread = {}, {}
    for label in sorted(set(groups.values())):
        x = frame.loc[[s for s in frame.index if groups[s] == label]].to_numpy()
        center = x.mean(axis=0)
        centers[label] = center.tolist()
        spread[label] = float(np.sqrt(np.mean(np.sum((x-center)**2, axis=1)))) if len(x) > 1 else None
    distances = [dict(groups=[a,b], distance=float(np.linalg.norm(np.subtract(centers[a],centers[b]))))
                 for a,b in combinations(centers,2)]
    return dict(axes=list(frame.columns), centers=centers, within_rms=spread,
                distances=sorted(distances,key=lambda r:r['distance']))


def relationships(inventory, facts, catalog):
    plan = inventory['plan']
    roles = plan.get('sample_roles') or {}
    scopes = {}
    for call in inventory['calls']:
        owner = call['id']
        files = [catalog[k] for k in call['files']]
        model = next((m for m in facts['models'] if m['owner'] == owner), None)
        try:
            if call['tool'] == 'statistics_unsupervised_hca':
                model, tree, meta = _hca(files, plan)
                selected = call.get('matrix_samples')
                if selected and list(model['sample_groups']) != [sample_name(s) for s in selected]:
                    raise ValueError('HCA samples disagree with the matrix receipt')
                facts.setdefault('clusterings', []).append(model)
                namespace = meta['feature_namespace']
                matrix, = [i for i in catalog.values() if i.get('view_id') == call.get('matrix_view') and call.get('matrix_view')]
                features = _table(matrix).feature_id
                if len(features) != meta['n_features']:
                    continue
            elif model and model.get('sample_groups'):
                score = _table(catalog[model['scores']])
                pca = 'PC1' in score
                axes = ['PC1','PC2'] if pca else ['comp1','comp2']
                score.index = score['sample_id' if pca else 'Sample'].map(sample_name)
                groups = {sample_name(k):v for k,v in model['sample_groups'].items()}
                if set(groups) != set(score.index) or any(k not in roles for k in groups):
                    continue
                groups = {k:v for k,v in groups.items() if roles[k]=='sample'}
                if len(set(groups.values())) < 2:
                    continue
                model['geometry'] = geometry(score.loc[list(groups),axes].astype(float), groups)
                matrix, = [i for i in catalog.values() if i.get('view_id') == call.get('matrix_view') and call.get('matrix_view')]
                namespace = matrix.get('namespace')
                if pca:
                    features = _table(catalog[model['loadings']]).feature_id
                else:
                    vip, = [i for i in files if i['name']=='vip_scores.csv']
                    features = _table(vip)['Feature']
            else:
                continue
            if not namespace or namespace != matrix.get('namespace') or not features.is_unique:
                continue
            samples = {sample_name(k):v for k,v in model['sample_groups'].items()}
            if set(samples) - roles.keys():
                continue
            design = tuple(sorted((s,g) for s,g in samples.items() if roles[s]=='sample'))
            key = (namespace, frozenset(features), design)
            scopes.setdefault(key, []).append(model)
        except (KeyError, ValueError, TypeError, AttributeError, OSError, IndexError):
            continue
    for (_, _, design), models in scopes.items():
        if len(models)<2 or len({m.get('method',m.get('source')) for m in models}) != len(models):
            continue
        for a,b in combinations(sorted({g for _,g in design}),2):
            evidence = []
            for m in models:
                if 'clusters' in m:
                    clusters = [sorted({m['clusters'][s] for s,g in design if g==label}) for label in (a,b)]
                    evidence.append(dict(owner=m['owner'], clusters=clusters, shared_cluster=len(set(sum(clusters, [])))==1))
                else:
                    rows = m['geometry']['distances']
                    value = next(r['distance'] for r in rows if r['groups']==[a,b])
                    evidence.append(dict(owner=m['owner'], distance_rank=1+sum(r['distance']<value for r in rows)))
            facts.setdefault('sample_relationships', []).append(dict(groups=[a,b], observations=evidence,
                scope='Descriptive within-model ranks on biological samples. Different transforms or QC inclusion may affect fit. No equivalence test.'))
