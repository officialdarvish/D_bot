"""Host provisioning with local fixtures only. No Docker or external issuer."""
import importlib.util
from pathlib import Path
import subprocess
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('setup_tool', ROOT/'scripts/licence-setup.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
ORIGIN = 'https://issuer.example.org'
PEER = '172.20.0.1'
ENV = 'DOMAIN_NAME=panel.example.org\nPUBLIC_BASE_URL=\nENABLE_HTTPS=true\nKEEP=test\n'


def test_explicit_config_preserved():
    values = tool.changes(tool.options(ENV), PEER, ORIGIN)
    assert values['PUBLIC_BASE_URL']=='https://panel.example.org'
    assert values['FORWARDED_ALLOW_IPS']=='127.0.0.1,'+PEER
    assert values['DBOT_API_BIND_PREFIX']=='127.0.0.1:'
    assert values['RECEIPTS_LICENSE_URL']==ORIGIN
    updated = tool.domain_tool['updated_env'](ENV,values)
    assert 'KEEP=test' in updated
    again = tool.changes(tool.options(updated),PEER,'')
    assert not {'PUBLIC_BASE_URL','RECEIPTS_LICENSE_URL'} & again.keys()


@pytest.mark.parametrize('bad', [
    {'FORWARDED_ALLOW_IPS':'*'}, {'FORWARDED_ALLOW_IPS':'10.0.0.99'},
    {'ENABLE_HTTPS':'false'}, {'NGINX_HTTPS_PORT':'8443'},
    {'PUBLIC_BASE_URL':'https://other.example.org'}, {'DOMAIN_NAME':'127.0.0.1'}
])
def test_custom_and_insecure_config_is_not_overwritten(bad):
    with pytest.raises(ValueError):
        tool.changes({**tool.options(ENV),**bad},PEER,ORIGIN)


@pytest.mark.parametrize('candidate',['http://issuer.example.org','DBR1-synthetic','https://user@issuer.example.org',
                                      'https://issuer.example.org/path','https://issuer.example.org?x=y'])
def test_rejects_non_origin(candidate):
    with pytest.raises(ValueError):
        tool.changes(tool.options(ENV),PEER,candidate)


def test_pinned_origin_check(monkeypatch):
    from app.core import config
    from hashlib import sha256
    import io
    import sys
    monkeypatch.setattr(config.settings,'RECEIPTS_ENABLED',True)
    monkeypatch.setattr(config.settings,'RECEIPTS_TEST_ENABLED',False)
    monkeypatch.setattr(config.settings,'RECEIPTS_LICENSE_URL','')
    monkeypatch.setattr(config.settings,'RECEIPTS_LICENSE_PUBLIC_KEY',config.OFFICIAL_RECEIPTS_PUBLIC_KEY)
    monkeypatch.setattr(config,'OFFICIAL_RECEIPTS_ISSUER_FINGERPRINT',sha256(ORIGIN.encode()).hexdigest())
    for address,status in [('https://other.example.org',1),(ORIGIN,0)]:
        monkeypatch.setattr(sys,'stdin',io.StringIO(address))
        with pytest.raises(SystemExit) as exc:
            exec(tool.CHECK_ISSUER,{})
        assert exc.value.code==status


@pytest.mark.parametrize('published',['127.0.0.1:8000','0.0.0.0:8000','health-failure'])
def test_apply_checks_isolation_and_restores_env_on_failure(tmp_path,monkeypatch,published):
    path=tmp_path/'.env'
    path.write_text(ENV)
    values=tool.changes(tool.options(ENV),PEER,ORIGIN)
    def run(args,**kw):
        assert ORIGIN not in str(args)
        if 'port' in args:
            return '127.0.0.1:8000' if published=='health-failure' else published
        if 'curl' in args and published=='health-failure':
            raise subprocess.CalledProcessError(1,args)
        return ''
    mocked=Mock(side_effect=run)
    monkeypatch.setattr(tool,'run',mocked)
    monkeypatch.setattr(tool,'gateway',lambda _:PEER)
    if published=='127.0.0.1:8000':
        tool.apply(path,ENV,values,['docker','compose'])
        assert 'KEEP=test' in path.read_text() and ORIGIN in path.read_text()
    else:
        with pytest.raises((ValueError,subprocess.CalledProcessError)):
            tool.apply(path,ENV,values,['docker','compose'])
        assert path.read_text()==ENV
        assert sum('up' in c.args[0] for c in mocked.call_args_list)==2
