import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from app.services import web_update
from test_web_update_vps import worker_at


def test_staged_build_requires_explicit_pin_and_next_build(tmp_path, monkeypatch):
    path = tmp_path / 'pending.json'
    monkeypatch.setattr(web_update, 'PENDING_BUILD', path)
    official = Mock(return_value={'commit': 'official'})
    monkeypatch.setattr(web_update, 'load_release', official)
    local = {'version': '1.5.1', 'build': 1}
    assert web_update.panel_candidate(local) == official.return_value
    payload = {'commit': 'a'*40, 'manifest': dict(local, schema=1, channel='main', build=2)}
    path.write_text(json.dumps(payload))
    assert web_update.panel_candidate(local) == payload
    for invalid in [dict(local, build=2), dict(local, version='1.5.0')]:
        with pytest.raises(ValueError):
            web_update.panel_candidate(invalid)
    official.assert_called_once()


def test_host_enforces_pin_base_and_ancestry(tmp_path, monkeypatch):
    worker = worker_at(tmp_path)
    path = worker.PRIVATE / 'panel-build.json'
    data = {'base': 'b'*40, 'commit': 'a'*40}
    path.write_text(json.dumps(data))
    path.chmod(0o600)
    (tmp_path / 'update.json').write_text('{"version":"1.5.1","build":1}')
    job = {'version': '1.5.1', 'build': 2, 'commit': data['commit']}
    run = Mock(return_value=SimpleNamespace(stdout=data['base']))
    monkeypatch.setattr(worker, 'run', run)
    info = SimpleNamespace(st_uid=0, st_mode=path.lstat().st_mode)
    monkeypatch.setattr(type(path), 'lstat', lambda self: info)
    worker.verify_staged_build(path, job)
    run.assert_called_with(['git','merge-base','--is-ancestor',data['base'],data['commit']])
    for invalid in [dict(job, commit='c'*40),dict(job, build=1),dict(job, version='1.6.0')]:
        with pytest.raises(ValueError):
            worker.verify_staged_build(path, invalid)
    run.return_value.stdout = 'd'*40
    with pytest.raises(ValueError, match='base changed'):
        worker.verify_staged_build(path, job)
    info.st_uid = 10001
    with pytest.raises(ValueError, match='Unsafe'):
        worker.verify_staged_build(path, job)
