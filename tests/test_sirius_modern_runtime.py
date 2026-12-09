"""Regression checks for behavior observed with the actual SIRIUS 6.6 CLI."""
from pathlib import Path
from types import SimpleNamespace

import pytest

from src.tools.identification import _de_novo as producer


def test_sirius_66_structure_command_uses_supported_subcommand():
    commands = producer._build_sirius_commands(
        '/sirius', (6, 6, 4), '/workspace', '/input.mgf', '/project',
        '/summaries', 'orbitrap', 'pubchem',
    )
    assert len(commands) == 3
    assert '-i' not in commands[1]
    assert commands[1][-5:] == ['fingerprints', 'classes', 'structures', '--database', 'pubchem']
    assert '--recompute' in commands[1]
    assert 'write-summaries' in commands[2]


def _prepare(monkeypatch, tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('MOA_SIRIUS_WORKSPACE', raising=False)
    source = tmp_path / 'input'
    source.mkdir()
    (source / 'differential_spectra.mgf').write_text(
        'BEGIN IONS\nTITLE=F1\nPEPMASS=179.034\nCHARGE=1+\n100 10\nEND IONS\n'
    )
    (source / 'differential_feature_table.csv').write_text('Feature_ID,mz,rt\nF1,179.034,1\n')
    monkeypatch.setattr(producer, '_find_sirius', lambda *a, **k: '/fake/sirius')
    monkeypatch.setattr(producer, '_sirius_version', lambda *a, **k: (6, 6, 4))
    monkeypatch.setattr(producer, '_sirius_conda_prefix', lambda *a, **k: None)
    monkeypatch.setattr(producer, '_parse_sirius_summaries', lambda *a, **k: 'unused.csv')
    return source, home


def test_sirius_66_reuses_default_cli_login_workspace(monkeypatch, tmp_path):
    source, home = _prepare(monkeypatch, tmp_path)
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(producer.subprocess, 'run', run)
    producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))
    expected = '--workspace=' + str(home / '.sirius-6.6')
    assert len(calls) == 3
    assert all(expected in command for command in calls)


def test_sirius_honors_explicit_shared_workspace(monkeypatch, tmp_path):
    source, _ = _prepare(monkeypatch, tmp_path)
    workspace = tmp_path / 'shared workspace'
    monkeypatch.setenv('MOA_SIRIUS_WORKSPACE', str(workspace))
    calls = []
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(producer.subprocess, 'run', run)
    producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))
    assert all('--workspace=' + str(workspace) in command for command in calls)


def test_sirius_zero_exit_argument_error_is_not_success(monkeypatch, tmp_path):
    source, _ = _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(producer.subprocess, 'run', lambda *a, **k: SimpleNamespace(
        returncode=0, stdout="Unmatched arguments from index 7: 'structures'", stderr='',
    ))
    with pytest.raises(RuntimeError, match='Unmatched arguments'):
        producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))


def test_modern_formula_ignores_background_version_timeout_after_workflow_finishes(
    monkeypatch, tmp_path,
):
    source, _ = _prepare(monkeypatch, tmp_path)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        if 'formulas' in command:
            return SimpleNamespace(
                returncode=0,
                stdout=(
                    'SEVERE 18:47:11 - Error getting version\n'
                    'java.net.SocketTimeoutException: Connect timed out\n'
                    'INFO 18:47:28 - Workflow has been finished in 00:00:13.911.\n'
                ),
                stderr='',
            )
        return SimpleNamespace(returncode=0, stdout='', stderr='')

    monkeypatch.setattr(producer.subprocess, 'run', run)
    producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))
    assert len(calls) == 3


def test_modern_formula_still_fails_on_local_severe(monkeypatch, tmp_path):
    source, _ = _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(producer.subprocess, 'run', lambda *a, **k: SimpleNamespace(
        returncode=0, stdout='SEVERE 18:47:11 - Formula computation failed', stderr='',
    ))
    with pytest.raises(RuntimeError, match='阶段 1.*失败'):
        producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))


def test_sirius_66_login_error_gives_matching_login_command(monkeypatch, tmp_path):
    source, _ = _prepare(monkeypatch, tmp_path)
    monkeypatch.setattr(producer.subprocess, 'run', lambda *a, **k: SimpleNamespace(
        returncode=0, stdout='Login ERROR: Please Login to use the SIRIUS command line tool!', stderr='',
    ))
    with pytest.raises(RuntimeError) as error:
        producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))
    assert ' login ' in str(error.value)
    assert '--password' in str(error.value)
    assert '无需登录' not in str(error.value)


def test_modern_summary_prefers_nonempty_database_results_and_maps_feature(tmp_path):
    import csv
    summary = tmp_path / 'summaries'
    summary.mkdir()
    feature = tmp_path / 'features.csv'
    feature.write_text('Feature_ID,mz\nGNPS_REFERENCE_1,179.034\n')
    (summary / 'denovo_structure_identifications.tsv').write_text('mappingFeatureId\tSMILES\n')
    (summary / 'structure_identifications.tsv').write_text('mappingFeatureId\tSMILES\n')
    (summary / 'formula_identifications.tsv').write_text(
        'formulaRank\tmolecularFormula\tSiriusScore\tmappingFeatureId\n'
        '1\tC9H6O4\t64.029\t917618441351160768_UNKNOWN_GNPS_REFERENCE_1\n'
    )
    result = producer._parse_sirius_summaries(str(summary), str(feature), str(tmp_path))
    rows = list(csv.DictReader(open(result)))
    assert len(rows) == 1
    assert rows[0]['Feature_ID'] == 'GNPS_REFERENCE_1'
    assert rows[0]['Rank'] == '1'
    assert rows[0]['Score'] == '64.029'
    assert rows[0]['MolecularFormula'] == 'C9H6O4'


def test_modern_summary_structure_uses_exported_rank_and_inchikey(tmp_path):
    import csv
    summary = tmp_path / 'summaries'
    summary.mkdir()
    feature = tmp_path / 'features.csv'
    feature.write_text('Feature_ID,mz\nF1,179.034\n')
    (summary / 'denovo_structure_identifications.tsv').write_text(
        'mappingFeatureId\tstructurePerIdRank\tSMILES\n999_UNKNOWN_F1\t1\tWRONG_SOURCE\n')
    (summary / 'structure_identifications.tsv').write_text(
        'mappingFeatureId\tstructurePerIdRank\tInChIkey2D\tSMILES\n'
        '999_UNKNOWN_F1\t1\tREFERENCE_KEY\tCCO\n')
    result = producer._parse_sirius_summaries(str(summary), str(feature), str(tmp_path))
    row = list(csv.DictReader(open(result)))[0]
    assert (row['Feature_ID'], row['Rank'], row['InChIKey'], row['SMILES']) == ('F1', '1', 'REFERENCE_KEY', 'CCO')


def _isolated_home_with_hidden_conda(monkeypatch, tmp_path):
    """造一个仅含 ``~/.conda/envs/moa/bin/sirius`` 的假 home，并清空自动探测干扰。

    隔离真实系统：清空 ``_SIRIUS_COMMON_PATHS``；``_SIRIUS_CONDA_PATTERNS``
    仅保留生产代码中确实存在且以 ``{home}/`` 开头的模式（含本次被测的
    ``.conda/envs`` 模式），不注入生产中不存在的模式。
    """
    home = tmp_path / 'home'
    sirius = home / '.conda' / 'envs' / 'moa' / 'bin' / 'sirius'
    sirius.parent.mkdir(parents=True)
    sirius.write_text('#!/bin/sh\necho "SIRIUS 6.6.4"\n')
    sirius.chmod(0o755)
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('SIRIUS_BIN', raising=False)
    monkeypatch.delenv('SIRIUS_EXE', raising=False)
    # PATH 不含 sirius（模拟以绝对 Python 启动、PATH 无 moa/bin）
    monkeypatch.setattr(producer.shutil, 'which', lambda *a, **k: None)
    monkeypatch.setattr(producer, '_SIRIUS_COMMON_PATHS', [])
    monkeypatch.setattr(producer, '_SIRIUS_CONDA_PATTERNS', [
        pattern for pattern in producer._SIRIUS_CONDA_PATTERNS
        if pattern.startswith('{home}/')
    ])
    return home, sirius


def test_auto_discovery_finds_hidden_conda_env_launcher(monkeypatch, tmp_path):
    home, sirius = _isolated_home_with_hidden_conda(monkeypatch, tmp_path)
    probed = []
    real_version = producer._sirius_version

    def fake_version(bin_path, conda_prefix, *a, **k):
        probed.append((bin_path, conda_prefix))
        return (6, 6, 4)

    monkeypatch.setattr(producer, '_sirius_version', fake_version)
    failures = []
    try:
        found = producer._find_sirius(startup_failures=failures)
    finally:
        monkeypatch.setattr(producer, '_sirius_version', real_version)
    assert found == str(sirius)
    # 候选仍须通过版本启动探测，并以 env 根作为 CONDA_PREFIX
    assert probed == [(str(sirius), str(home / '.conda' / 'envs' / 'moa'))]
    assert failures == []


def test_auto_discovery_skips_hidden_conda_launcher_that_fails_startup(monkeypatch, tmp_path):
    _, sirius = _isolated_home_with_hidden_conda(monkeypatch, tmp_path)
    monkeypatch.setattr(producer, '_sirius_version', lambda *a, **k: None)
    failures = []
    assert producer._find_sirius(startup_failures=failures) is None
    assert failures == [str(sirius)]


def test_missing_explicit_sirius_path_is_not_probed_and_does_not_fall_back(monkeypatch, tmp_path):
    _, hidden = _isolated_home_with_hidden_conda(monkeypatch, tmp_path)
    probed = []
    monkeypatch.setattr(
        producer, '_sirius_version', lambda path, *a, **k: probed.append(path) or (6, 6, 4),
    )
    invalid = tmp_path / 'missing' / 'sirius'
    assert not invalid.exists()
    assert producer._find_sirius(sirius_bin=str(invalid)) is None
    monkeypatch.setenv('SIRIUS_BIN', str(invalid))
    assert producer._find_sirius() is None
    # 不存在：usable() 在 isfile 处短路，不做版本探测；也绝不回退到隐藏 conda 候选
    assert probed == []
    assert str(hidden) not in probed


def test_runnable_explicit_sirius_path_failing_startup_is_probed_without_fallback(monkeypatch, tmp_path):
    _, hidden = _isolated_home_with_hidden_conda(monkeypatch, tmp_path)
    broken = tmp_path / 'broken' / 'bin' / 'sirius'
    broken.parent.mkdir(parents=True)
    broken.write_text('#!/bin/sh\nexit 1\n')
    broken.chmod(0o755)
    probed = []
    monkeypatch.setattr(
        producer, '_sirius_version', lambda bin_path, *a, **k: probed.append(bin_path) or None,
    )
    failures = []
    assert producer._find_sirius(sirius_bin=str(broken), startup_failures=failures) is None
    monkeypatch.setenv('SIRIUS_BIN', str(broken))
    assert producer._find_sirius() is None
    # 存在且可执行：版本探测发生（并记录为启动失败），但仍不回退
    assert probed == [str(broken), str(broken)]
    assert failures == [str(broken)]
    assert str(hidden) not in probed


def test_modern_project_is_a_new_file_path(monkeypatch, tmp_path):
    source, _ = _prepare(monkeypatch, tmp_path)
    observed = []
    def run(command, **kwargs):
        if 'formulas' in command:
            project = Path(command[command.index('-o') + 1])
            assert project.suffix == '.sirius'
            assert not project.exists()
            observed.append(project)
        return SimpleNamespace(returncode=0, stdout='', stderr='')
    monkeypatch.setattr(producer.subprocess, 'run', run)
    producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))
    assert len(observed) == 1
