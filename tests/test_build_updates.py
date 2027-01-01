import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from scripts import dbot_release_gate as gate
from app.services import web_update
from test_web_update_vps import worker_at, SHA, PREVIOUS

MODEL = dict(version='1.5.1', build=3, channel='main', schema=1, distribution='build')
RUN = dict(path='.github/workflows/release.yml', head_sha=SHA, head_repository={'full_name':gate.REPO},
           head_branch='main', event='push', status='completed', conclusion='success')


def fixture(monkeypatch, run=RUN, model=MODEL):
    def get(url):
        if url == gate.BUILD_RUNS:
            return {'workflow_runs':[run]}
        assert url == f'https://raw.githubusercontent.com/{gate.REPO}/{SHA}/update.json'
        return model
    monkeypatch.setattr(gate, '_json', get)


@pytest.mark.parametrize('change', [
    {'head_sha':'main'}, {'head_branch':'other'}, {'event':'pull_request'},
    {'conclusion':'failure'}, {'status':'in_progress'}, {'path':'unrelated'},
    {'head_repository':{'full_name':'other/repo'}},
])
def test_no_unvalidated_sources(monkeypatch,change):
    fixture(monkeypatch, dict(RUN, **change))
    with pytest.raises(gate.ReleaseError):
        gate.load_update()


@pytest.mark.parametrize('change',[{'build':0},{'channel':'preview'},{'distribution':'other'}])
def test_bad_metadata(monkeypatch,change):
    fixture(monkeypatch,model=dict(MODEL,**change))
    with pytest.raises(gate.ReleaseError):
        gate.load_update()


async def test_dashboard_uses_build_without_release_or_pin(monkeypatch,tmp_path):
    fixture(monkeypatch)
    monkeypatch.setattr(web_update,'PENDING_BUILD',tmp_path/'absent')
    monkeypatch.setattr(web_update,'_cache',None)
    for build in (1,2,3,4):
        monkeypatch.setattr(web_update,'local_manifest',lambda:dict(MODEL,build=build))
        result=await web_update.check(force=True)
        assert result['available']==(build<3)
        assert result['commit']==SHA and result['latest']['build']==3


@pytest.mark.parametrize('bad',['none','moved','mismatch','older'])
def test_worker_commit_and_backup(monkeypatch,tmp_path,bad):
    fixture(monkeypatch)
    worker=worker_at(tmp_path)
    job=dict(id='12345678-1234-1234-1234-123456789abc',commit=SHA,version='1.5.1',build=3)
    (tmp_path/'update.json').write_text(json.dumps(dict(MODEL,build=4 if bad=='older' else 1)))
    calls=[]
    def run(args,**kw):
        calls.append(args)
        if args[:3]==['git','rev-parse','FETCH_HEAD^{commit}']:
            return SimpleNamespace(stdout=PREVIOUS if bad=='moved' else SHA)
        if args[:2]==['git','show']:
            return SimpleNamespace(stdout=json.dumps(dict(MODEL,build=5) if bad=='mismatch' else MODEL))
        if args[:3]==['git','rev-parse','HEAD']:return SimpleNamespace(stdout=PREVIOUS)
        if 'pg_dump' in str(args):kw['stdout'].write(b'backup')
        return SimpleNamespace(stdout='')
    monkeypatch.setattr(worker,'run',run)
    monkeypatch.setattr(worker,'snapshot_images',Mock(return_value=tmp_path/'restore'))
    monkeypatch.setattr(worker,'healthy',lambda job:True)
    (worker.QUEUE/'request.json').write_text(json.dumps(job))
    worker.process_update()
    state=worker.read_json(worker.QUEUE/'status.json')
    if bad!='none':
        assert state['state']=='failed'
        assert not any('checkout' in cmd for cmd in calls)
        return
    assert state['state']=='completed'
    assert (worker.QUEUE/state['backup']).read_bytes()==b'backup'
    assert ['git','fetch','--no-tags','https://github.com/officialdarvish/D_bot.git',SHA] in calls
    assert ['git','merge-base','--is-ancestor','HEAD',SHA] in calls


def test_build_cli_uses_validated_sha_without_tag(monkeypatch,capsys):
    fixture(monkeypatch)
    assert gate.main()==0
    assert capsys.readouterr().out.strip()=='build '+SHA


def test_one_time_upgrade_binds_requested_commit(monkeypatch,tmp_path):
    fixture(monkeypatch)
    worker=worker_at(tmp_path)
    monkeypatch.setattr(worker,'configure',lambda app:None)
    monkeypatch.setattr(worker.os,'geteuid',lambda:0)
    install=Mock(return_value=True)
    restart=Mock()
    monkeypatch.setattr(worker,'process_update',install)
    monkeypatch.setattr(worker,'run',restart)
    with pytest.raises(SystemExit):
        worker.install_build(tmp_path,PREVIOUS)
    install.assert_not_called()
    worker.install_build(tmp_path,SHA)
    assert install.call_args.args[0]['commit']==SHA
    assert install.call_args.args[0]['build']==3
    restart.assert_called_once_with(['systemctl','restart','dbot-web-update.service'],timeout=60)
