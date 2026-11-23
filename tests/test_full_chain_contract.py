"""Regressions at the real planning/execution/reporting boundaries."""
import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from agent_c.figure_pipeline import match_figures
from agent_c.plan_parser import parse_plan
from agent_c.plotting.semantic_plot_renderer import build_vegalite_spec
from plan.schema import PlanDocument
from plan.validate_tools import to_mcp_plan
from src.plot_contract import compile_registered_plot_specs


def statistics_plan():
    return {'goal': 'Compare two groups', 'steps': [{
        'step_number': 1, 'stage': 'statistical_analysis', 'description': 'PCA and differences',
        'input_filename': 'features', 'output_filename': 'statistics',
        'tools': ['statistical_analysis_mixomics'],
        'tool_parameters': {'statistical_analysis_mixomics': {'use_fdr': True, 'log2fc_threshold': .58}},
    }], 'visualizations': [
        {'name': 'PCA', 'chart_type': 'PCA', 'source_step': 1},
        {'name': 'Volcano', 'chart_type': 'volcano', 'source_step': 1},
        {'name': 'Top VIP heatmap', 'chart_type': 'heatmap', 'source_step': 1},
    ]}


def test_compiler_schema_and_both_c_entrypoints_preserve_three_requests():
    from web_frontend.backend.agent_c.plan_parser import parse_plan as web_parse
    payload = PlanDocument(**compile_registered_plot_specs(statistics_plan())).model_dump()
    for parser in (parse_plan, web_parse):
        figures = parser(payload)['required_visualization']
        assert {f['plot_type'] for f in figures} == {'pca', 'volcano', 'heatmap_vip'}
        volcano = next(f for f in figures if f['plot_type'] == 'volcano')
        assert volcano['plot_config_hint']['thresholds'] == {'padj': .05, 'log2fc': .58}


def test_unknown_chart_type_is_rejected_instead_of_changing_meaning():
    payload = compile_registered_plot_specs(statistics_plan())
    payload['plot_specs'][0]['chart_type'] = 'unrecognized'
    with pytest.raises(ValidationError):
        PlanDocument(**payload)


def test_explicit_source_cannot_be_satisfied_by_other_producer(tmp_path):
    plan = {'required_visualization': [{'figure_id': 'B', 'plot_type': 'pca',
        'source_step': 2, 'source_files': ['pca_scores.csv'],
        'plot_config_hint': {'source_artifact': 'statistics#B'}}]}
    inventory = {'artifact_manifest': {'artifacts': [{'logical_name': 'statistics#A',
        'output_dir': str(tmp_path / 'A'), 'files': []}]},
        'plottable': [{'plot_type': 'pca', 'data_dir': str(tmp_path / 'A'),
                      'data_files': {'pca_scores.csv': str(tmp_path / 'A/pca_scores.csv')}}]}
    assert match_figures(plan, inventory)[0]['status'] != 'ready'


@pytest.mark.parametrize('module', ['agent_c.plotting.semantic_plot_renderer',
                                    'web_frontend.backend.semantic_plot_renderer'])
def test_fdr_column_and_transform_are_honored(tmp_path, module):
    import importlib
    pd.DataFrame({'Feature': ['F1', 'F2'], 'log2FC': [2., 2.], 'pvalue': [.01, .001],
                  'padj': [.2, .01], 'neglog10p': [2., 3.], 'Significant': [False, True],
                  }).to_csv(tmp_path / 'volcano_results.csv', index=False)
    config = {'field_mapping': {'x': 'log2FC', 'y': 'padj'}, 'transforms': ['y=-log10(y)'],
              'thresholds': {'padj': .05, 'log2fc': 1.}}
    spec = importlib.import_module(module).build_vegalite_spec(
        plot_type='volcano', data_dir=tmp_path, metadata_csv=None, plot_config=config)
    values = spec['data']['values']
    assert [v['status'] for v in values] == ['Not significant', 'Upregulated']
    assert [v['y'] for v in values] == pytest.approx([-np.log10(.2), 2.])


def test_unknown_method_parameter_is_not_silently_discarded():
    plan = statistics_plan()
    plan['steps'][0]['tool_parameters']['statistical_analysis_mixomics']['normalization'] = 'pareto'
    with pytest.raises(ValueError, match='normalization'):
        to_mcp_plan(plan)


def test_mixomics_fallback_effect_size_is_independent_of_scaling(tmp_path, monkeypatch):
    import src.tools.step8_statistical_analysis as s8
    rng = np.random.default_rng(123)
    values = rng.lognormal(7, .4, size=(30, 12))
    values[:8, 6:] *= 4
    samples = [f'S{i}' for i in range(12)]
    frame = pd.DataFrame(values, columns=samples)
    frame.insert(0, 'rt_med', np.arange(30)+1.)
    frame.insert(0, 'mz', np.arange(30)+100.)
    frame.insert(0, 'feature_id', [f'F{i}' for i in range(30)])
    frame.to_csv(tmp_path / 'feature_table.csv', index=False)
    meta = tmp_path / 'metadata.csv'
    pd.DataFrame({'Sample': samples, 'Group': ['A']*6+['B']*6}).to_csv(meta, index=False)
    # CV does not contribute to the effect size; skip its expensive permutation work.
    monkeypatch.setattr(s8, '_mixomics_cv_approx', lambda *a, **kw: None)
    expected = np.log2(values[:, 6:]+1).mean(axis=1)-np.log2(values[:, :6]+1).mean(axis=1)
    for scale in ('autoscale', 'none'):
        out = tmp_path / scale
        s8._mixomics_python_fallback(str(tmp_path), str(meta), str(out),
                                     2, 2, scale, 5, 1., .05, .05, .58, True, 123)
        actual = pd.read_csv(out/'volcano_results.csv').set_index('Feature')
        np.testing.assert_allclose(actual.loc[frame.feature_id, 'log2FC'], expected, atol=1e-10)


def test_required_pdf_failure_is_not_complete(tmp_path, monkeypatch):
    from agent_c import runner
    results = tmp_path / 'results'
    results.mkdir()
    (results/'statistical_analysis_dl_result.csv').write_text('feature_id,importance\nF1,.7\nF2,.3\n')
    def unavailable(*args, **kwargs):
        raise RuntimeError('PDF unavailable')
    monkeypatch.setattr(runner, 'markdown_file_to_pdf', unavailable)
    report = runner.run_agent_c(plan={'goal': 'RF', 'steps': [],
        'visualizations': [{'name': 'RF', 'chart_type': 'rf_importance'}],
        'report': {'required_formats': ['markdown', 'pdf']}},
        results_dir=results, use_literature=False)
    assert report['n_rendered'] == 1
    assert report['status'] != 'ok'
    assert 'pdf' in report['missing_required_formats']


@pytest.mark.parametrize('status', ['ok', 'partial'])
def test_cli_reports_c_outcome_and_paths(monkeypatch, capsys, tmp_path, status):
    import agent_a

    report = {'status': status, 'n_rendered': 2, 'n_incomplete': int(status != 'ok'),
              'report': {'markdown': str(tmp_path / 'final_report.md'),
                         'pdf': str(tmp_path / 'final_report.pdf')},
              'manifest': str(tmp_path / 'agent_c_manifest.json'),
              'incomplete_figures': [{'plan_figure_id': 'Figure 3',
                                      'missing_reason': 'missing biological assay'}]
              if status != 'ok' else []}
    monkeypatch.setattr(agent_a, 'run_agent_c', lambda **kwargs: report)
    outcome = {'status': 'completed', 'exit_code': 0, 'run_dir': str(tmp_path)}
    agent_a._finish_reporting(outcome, 'plan.json', 'metadata.csv')
    printed = capsys.readouterr().out
    assert '2' in printed and 'final_report.md' in printed and 'final_report.pdf' in printed
    assert 'agent_c_manifest.json' in printed
    assert outcome['exit_code'] == (0 if status == 'ok' else 3)
    if status == 'partial':
        assert 'partial' in printed and 'missing biological assay' in printed


def test_cli_reports_c_exception_and_keeps_failure(monkeypatch, capsys, tmp_path):
    import agent_a

    def failed(**kwargs):
        raise RuntimeError('renderer unavailable')
    monkeypatch.setattr(agent_a, 'run_agent_c', failed)
    outcome = {'status': 'completed', 'exit_code': 0, 'run_dir': str(tmp_path)}
    agent_a._finish_reporting(outcome, 'plan.json', '')
    assert outcome['exit_code'] == 3 and outcome['status'] == 'report_failed'
    assert 'renderer unavailable' in capsys.readouterr().out


def test_cli_does_not_hide_render_error_behind_existing_png(monkeypatch, capsys, tmp_path):
    import agent_a

    report = {'status': 'ok', 'n_rendered': 1, 'n_incomplete': 0,
              'figures': [{'figure_id': 'PCA', 'status': 'copied_existing',
                           'missing_reason': '语义渲染失败，沿用 B 已有 PNG: missing metadata'}]}
    monkeypatch.setattr(agent_a, 'run_agent_c', lambda **kwargs: report)
    outcome = {'status': 'completed', 'exit_code': 0, 'run_dir': str(tmp_path)}
    agent_a._finish_reporting(outcome, 'plan.json', '')
    printed = capsys.readouterr().out
    assert outcome['exit_code'] == 3
    assert 'missing metadata' in printed
    assert '规划、执行、图表与报告全流程完成。' not in printed


def test_report_marks_unperformed_activity_and_sensory_goals():
    from agent_c.report_builder import build_report_markdown

    report = build_report_markdown(
        plan={'objective': 'Pearson 相关分析抗氧化、抗炎活性；验证 TPC 与苦涩味、TFAA 与鲜味的关联'},
        inventory={'standard_files': {}}, figures=[])
    assert '分析范围与限制' in report
    assert '抗氧化' in report and '感官' in report
    assert '尚未完成' in report and '文献结果不能替代本次样本的实测值' in report


def test_pca_narrative_counts_only_plotted_samples(tmp_path):
    from agent_c.figure_data_narrative import build_figure_data_narrative

    pd.DataFrame({'Sample': ['A1', 'A2', 'QC1'], 'PC1': [1, 2, 0],
                  'PC2': [2, 1, 0]}).to_csv(tmp_path / 'pca_scores.csv', index=False)
    metadata = tmp_path / 'metadata.csv'
    pd.DataFrame({'Sample': ['A1', 'A2', 'QC1', 'BK1'],
                  'Group': ['A', 'A', 'QC', 'Blank'],
                  'SampleType': ['sample', 'sample', 'qc', 'blank']}).to_csv(metadata, index=False)
    narrative = build_figure_data_narrative(
        'pca', tmp_path, metadata_csv=metadata)
    assert narrative['stats']['groups'] == {'A': 2, 'QC': 1}
    assert 'Blank' not in '\n'.join(narrative['bullets'])
