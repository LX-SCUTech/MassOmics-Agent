"""SIRIUS 成功版本探测的进程内缓存（最小补丁）。

覆盖：相同成功探测只执行一次 subprocess；失败不缓存、下次重试；
launcher 脚本 / 应用 jar / java 变化后失效；workspace 隔离；不缓存输出状态。
"""
from types import SimpleNamespace

import pytest

from src.tools.identification import _de_novo as producer


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch):
    """每个用例使用独立缓存，避免用例间共享状态。"""
    monkeypatch.setattr(producer, '_SIRIUS_VERSION_CACHE', {})


def _fake_install(tmp_path):
    """造一个 conda 形态假安装：envs/moa/bin/sirius + bin/java + share/sirius-*/app/*.jar。"""
    prefix = tmp_path / 'envs' / 'moa'
    (prefix / 'bin').mkdir(parents=True)
    sirius = prefix / 'bin' / 'sirius'
    sirius.write_text('#!/bin/sh\necho "SIRIUS 6.6.4"\n')
    sirius.chmod(0o755)
    (prefix / 'bin' / 'java').write_text('fake-java')
    app = prefix / 'share' / 'sirius-6.6.4' / 'app'
    app.mkdir(parents=True)
    (app / 'sirius.jar').write_text('jar-v1')
    return str(sirius), str(prefix), app / 'sirius.jar'


def _count_runs(monkeypatch, response):
    calls = []

    def run(command, **kwargs):
        calls.append(list(command))
        return response(len(calls))

    monkeypatch.setattr(producer.subprocess, 'run', run)
    return calls


def _ok(_attempt=1):
    return SimpleNamespace(returncode=0, stdout='SIRIUS 6.6.4\n', stderr='')


def test_repeated_success_probe_runs_subprocess_once(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    workspace = str(tmp_path / 'ws')
    assert producer._sirius_version(sirius, prefix, workspace=workspace) == (6, 6, 4)
    assert producer._sirius_version(sirius, prefix, workspace=workspace) == (6, 6, 4)
    # 无 workspace 与给定 workspace 各探测一次，共两次；同一 workspace 不重复
    assert len(calls) == 2
    assert calls[0][-1] == '--version'
    assert f'--workspace={workspace}' in calls[1]


def test_failure_is_not_cached_and_retried(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(
        monkeypatch,
        lambda attempt: SimpleNamespace(
            returncode=0 if attempt >= 2 else 1,
            stdout='SIRIUS 6.6.4\n' if attempt >= 2 else '',
            stderr='Login ERROR: cannot reach server' if attempt < 2 else '',
        ),
    )
    assert producer._sirius_version(sirius, prefix) is None
    assert producer._SIRIUS_VERSION_CACHE == {}
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert len(calls) == 2


def test_zero_exit_without_version_is_not_cached(monkeypatch, tmp_path):
    # 登录/网络失败常以 exit 0 + SEVERE 文本出现：不得缓存
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(
        monkeypatch,
        lambda _attempt: SimpleNamespace(returncode=0, stdout='SEVERE network down', stderr=''),
    )
    assert producer._sirius_version(sirius, prefix) is None
    assert producer._sirius_version(sirius, prefix) is None
    assert producer._SIRIUS_VERSION_CACHE == {}
    assert len(calls) == 2


def test_launcher_script_change_invalidates(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    with open(sirius, 'a') as fh:
        fh.write('# upgraded launcher\n')
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert len(calls) == 2


def test_application_jar_change_invalidates(monkeypatch, tmp_path):
    sirius, prefix, jar = _fake_install(tmp_path)
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    (tmp_path / 'envs' / 'moa' / 'share' / 'sirius-6.6.4' / 'app' / 'sirius.jar').write_text('jar-v2-content')
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert len(calls) == 2


def test_real_jar_target_change_invalidates(monkeypatch, tmp_path):
    # 应用 jar 位于 share/sirius-*/app：升级后 jar 目标路径变化即失效
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    new_app = tmp_path / 'envs' / 'moa' / 'share' / 'sirius-6.7.0' / 'app'
    new_app.mkdir(parents=True)
    (new_app / 'sirius.jar').write_text('jar-v3')
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert len(calls) == 2


def test_java_change_invalidates(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    (tmp_path / 'envs' / 'moa' / 'bin' / 'java').write_text('fake-java-upgraded')
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert len(calls) == 2


def test_symlink_retarget_invalidates(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    other = tmp_path / 'alt' / 'bin'
    other.mkdir(parents=True)
    alt = other / 'sirius'
    alt.write_text('#!/bin/sh\necho "SIRIUS 6.7.0"\n')
    alt.chmod(0o755)
    link = tmp_path / 'sirius-link'
    link.symlink_to(sirius)
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(str(link), prefix) == (6, 6, 4)
    link.unlink()
    link.symlink_to(alt)
    assert producer._sirius_version(str(link), prefix) == (6, 6, 4)
    assert len(calls) == 2


def test_workspaces_are_isolated(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(monkeypatch, _ok)
    ws_a = str(tmp_path / 'ws-a')
    ws_b = str(tmp_path / 'ws-b')
    assert producer._sirius_version(sirius, prefix, workspace=ws_a) == (6, 6, 4)
    assert producer._sirius_version(sirius, prefix, workspace=ws_b) == (6, 6, 4)
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert producer._sirius_version(sirius, prefix, workspace=ws_a) == (6, 6, 4)
    assert len(calls) == 3
    assert f'--workspace={ws_a}' in calls[0]
    assert f'--workspace={ws_b}' in calls[1]
    assert not any(str(arg).startswith('--workspace=') for arg in calls[2])


def test_cache_stores_only_version_not_output_state(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    calls = _count_runs(
        monkeypatch,
        lambda _attempt: SimpleNamespace(
            returncode=0,
            stdout='SIRIUS 6.6.4\nLogin found, network OK\n',
            stderr='token=secret',
        ),
    )
    assert producer._sirius_version(sirius, prefix) == (6, 6, 4)
    assert list(producer._SIRIUS_VERSION_CACHE.values()) == [(6, 6, 4)]
    assert len(calls) == 1


def test_missing_launcher_failure_is_not_cached(monkeypatch, tmp_path):
    missing = str(tmp_path / 'missing' / 'sirius')
    calls = []

    def unavailable(command, **kwargs):
        calls.append(command)
        raise FileNotFoundError(missing)

    monkeypatch.setattr(producer.subprocess, 'run', unavailable)
    assert producer._sirius_version(missing, None) is None
    assert producer._sirius_version(missing, None) is None
    assert producer._SIRIUS_VERSION_CACHE == {}
    assert len(calls) == 2


def test_find_sirius_and_annotation_preserve_workspace_isolation(monkeypatch, tmp_path):
    """自动发现重复使用缓存，正式调用的独立 workspace 单独探测。"""
    sirius, prefix, _ = _fake_install(tmp_path)
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv('HOME', str(home))
    monkeypatch.delenv('SIRIUS_BIN', raising=False)
    monkeypatch.delenv('SIRIUS_EXE', raising=False)
    monkeypatch.delenv('MOA_SIRIUS_WORKSPACE', raising=False)
    monkeypatch.setattr(producer.shutil, 'which', lambda *a, **k: None)
    monkeypatch.setattr(producer, '_SIRIUS_COMMON_PATHS', [])
    monkeypatch.setattr(producer, '_SIRIUS_CONDA_PATTERNS', [
        '{home}/.conda/envs/*/bin/sirius',
    ])
    hidden = home / '.conda' / 'envs' / 'moa'
    (hidden / 'bin').mkdir(parents=True)
    import shutil as _shutil
    _shutil.copytree(prefix, hidden, dirs_exist_ok=True)

    source = tmp_path / 'input'
    source.mkdir()
    (source / 'differential_spectra.mgf').write_text(
        'BEGIN IONS\nTITLE=F1\nPEPMASS=179.034\nCHARGE=1+\n100 10\nEND IONS\n'
    )
    (source / 'differential_feature_table.csv').write_text('Feature_ID,mz,rt\nF1,179.034,1\n')
    monkeypatch.setattr(producer, '_parse_sirius_summaries', lambda *a, **k: 'unused.csv')

    calls = _count_runs(monkeypatch, _ok)
    found = producer._find_sirius()
    assert found == str(hidden / 'bin' / 'sirius')
    assert producer._sirius_conda_prefix(found) == str(hidden)
    assert producer._find_sirius() == found
    producer.sirius_annotation_impl(str(source), str(tmp_path / 'output'))
    version_calls = [c for c in calls if c[-1] == '--version']
    assert len(version_calls) == 2


def test_path_java_replacement_invalidates_cache(monkeypatch, tmp_path):
    sirius, prefix, _ = _fake_install(tmp_path)
    (tmp_path / 'envs' / 'moa' / 'bin' / 'java').chmod(0o755)
    monkeypatch.setenv('PATH', str(tmp_path / 'envs' / 'moa' / 'bin'))
    calls = _count_runs(monkeypatch, _ok)
    assert producer._sirius_version(sirius, None) == (6, 6, 4)
    (tmp_path / 'envs' / 'moa' / 'bin' / 'java').write_text('path-java-replaced')
    assert producer._sirius_version(sirius, None) == (6, 6, 4)
    assert len(calls) == 2
