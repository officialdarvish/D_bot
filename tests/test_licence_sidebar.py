"""Owner-facing licence management reuses the established signed receipt gate."""
from datetime import datetime, timedelta
from unittest.mock import AsyncMock
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.core.config import OFFICIAL_RECEIPTS_PUBLIC_KEY, Settings, settings
from app.receipts import panel, license_client
from app.receipts.license_protocol import decode

@pytest.fixture
def config(monkeypatch):
    for name in ('RECEIPTS_ENABLED','RECEIPTS_TEST_ENABLED','RECEIPTS_LICENSE_URL','RECEIPTS_LICENSE_PUBLIC_KEY'):
        monkeypatch.delenv(name, raising=False)
    return dict(BOT_TOKEN='123456:fixture-token',DATABASE_URL='sqlite+aiosqlite:///:memory:',_env_file=None)


def test_defaults_enable_gate_preserve_legacy_optout_and_custom_issuer(config):
    fresh=Settings(**config)
    assert fresh.RECEIPTS_ENABLED and not fresh.RECEIPTS_TEST_ENABLED
    assert not fresh.RECEIPTS_LICENSE_URL
    assert decode(fresh.RECEIPTS_LICENSE_PUBLIC_KEY,32)==decode(OFFICIAL_RECEIPTS_PUBLIC_KEY,32)
    old=Settings(**config,RECEIPTS_LICENSE_URL='',RECEIPTS_LICENSE_PUBLIC_KEY='')
    assert old.RECEIPTS_LICENSE_URL==fresh.RECEIPTS_LICENSE_URL and old.RECEIPTS_LICENSE_PUBLIC_KEY==fresh.RECEIPTS_LICENSE_PUBLIC_KEY
    assert not Settings(**config,RECEIPTS_ENABLED=False).RECEIPTS_ENABLED
    simulation=Settings(**config,RECEIPTS_TEST_ENABLED=True)
    assert simulation.RECEIPTS_TEST_ENABLED and not simulation.RECEIPTS_ENABLED
    custom=Settings(**config,RECEIPTS_LICENSE_URL='https://issuer.example.org')
    assert not custom.RECEIPTS_LICENSE_PUBLIC_KEY
    assert Settings(**config,RECEIPTS_LICENSE_URL='https://issuer.example.org',RECEIPTS_LICENSE_PUBLIC_KEY='custom').RECEIPTS_LICENSE_PUBLIC_KEY=='custom'


async def test_default_gate_requires_real_entitlement(monkeypatch, tmp_path):
    monkeypatch.setattr(license_client,'STATE_DIR',tmp_path)
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    monkeypatch.setattr(settings,'RECEIPTS_LICENSE_URL','https://issuer.example.org')
    monkeypatch.setattr(settings,'RECEIPTS_LICENSE_PUBLIC_KEY',OFFICIAL_RECEIPTS_PUBLIC_KEY)
    check=AsyncMock()
    monkeypatch.setattr(license_client,'remote',check)
    assert await license_client.status()=={'state':'unused'}
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc: await license_client.require_active()
    assert exc.value.status_code==403
    check.assert_not_awaited()


async def test_licence_owner_route_and_original_activation_gate(monkeypatch):
    from app.api import admin_web
    app=FastAPI();app.include_router(panel.licence_router)
    monkeypatch.setattr(admin_web,'db_setting',AsyncMock(return_value=''))
    monkeypatch.setitem(admin_web._sessions,'licence-fixture',{'csrf':'csrf-fixture','username':'owner','expires_at':datetime.utcnow()+timedelta(minutes=5)})
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    monkeypatch.setattr(settings,'PUBLIC_BASE_URL','https://panel.example.org')
    monkeypatch.setattr(settings,'RECEIPTS_LICENSE_URL','https://issuer.example.org')
    monkeypatch.setattr(settings,'RECEIPTS_LICENSE_PUBLIC_KEY',OFFICIAL_RECEIPTS_PUBLIC_KEY)
    monkeypatch.setattr(panel,'status',AsyncMock(return_value={'state':'unused'}))
    activate=AsyncMock(return_value={'state':'active','id':'1234567890abcdef','days_left':30})
    monkeypatch.setattr(panel,'activate',activate)
    endpoint='/admin/api/v2/licence'
    admin={'Cookie':'dbot_admin_token=licence-fixture','X-CSRF-Token':'csrf-fixture','Origin':'https://panel.example.org'}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://panel.example.org') as web:
        assert (await web.get(endpoint)).status_code==401
        result=await web.get(endpoint,headers=admin)
        assert result.status_code==200 and result.headers['Cache-Control']=='no-store'
        assert result.json()['purchase_url']=='https://t.me/officialdarvish_bot'
        assert result.json()['activation_configured'] is True
        assert result.json()['panel_ready'] is True
        monkeypatch.setattr(settings,'PUBLIC_BASE_URL','https://other.example.org')
        wrong_host = await web.get(endpoint,headers=admin)
        assert wrong_host.json()['panel_ready'] is False
        assert wrong_host.json()['panel_issue']=='host'
        assert 'other.example.org' not in wrong_host.text
        monkeypatch.setattr(settings,'PUBLIC_BASE_URL','https://panel.example.org')
        assert 'issuer' not in result.json() and 'issuer.example.org' not in result.text
        assert OFFICIAL_RECEIPTS_PUBLIC_KEY not in result.text
        assert (await web.post(endpoint+'/activate',data={'code':'fixture'},headers={'Cookie':admin['Cookie']})).status_code==403
        assert (await web.post(endpoint+'/activate',data={'code':'fixture'},headers={**admin,'Origin':'https://evil.example'})).status_code in {400,403}
        activate.assert_not_awaited()
        result=await web.post(endpoint+'/activate',data={'code':' fixture '},headers=admin)
        assert result.status_code==200 and result.json()['license']['state']=='active' and 'fixture' not in result.text
        activate.assert_awaited_once_with('fixture')
        monkeypatch.setattr(settings,'RECEIPTS_ENABLED',False)
        assert not (await web.get(endpoint,headers=admin)).json()['live_enabled']
        assert (await web.post(endpoint+'/activate',data={'code':'fixture'},headers=admin)).status_code==404
        activate.assert_awaited_once_with('fixture')


def test_export_sidebar_and_receipt_activation_paths():
    root=Path(__file__).resolve().parents[1]
    dashboard=(root/'frontend/components/admin-dashboard.tsx').read_text()
    assert dashboard.index("key: 'licence', title: 'Licence'")<dashboard.index("key: 'settings', title: 'Settings'")
    assert '<AdminDashboard initialSection="licence"' in (root/'frontend/app/admin/licence/page.tsx').read_text()
    assert 'https://t.me/officialdarvish_bot' in (root/'frontend/components/licence-section.tsx').read_text()

async def test_unprovisioned_fails_closed_and_legacy_checks_preserve_scope(monkeypatch,tmp_path):
    import time
    from hashlib import sha256
    import app.core.config as config_module
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from app.receipts.license_protocol import encode
    lic=license_client
    fixture_url="https://issuer.example.org"
    monkeypatch.setattr(config_module,"OFFICIAL_RECEIPTS_ISSUER_FINGERPRINT",sha256(fixture_url.encode()).hexdigest())
    signing=Ed25519PrivateKey.generate()
    pin=encode(signing.public_key().public_bytes_raw())
    monkeypatch.setattr(lic,"OFFICIAL_RECEIPTS_PUBLIC_KEY",pin)
    monkeypatch.setattr(lic,"STATE_DIR",tmp_path)
    monkeypatch.setattr(settings,"RECEIPTS_ENABLED",True)
    monkeypatch.setattr(settings,"RECEIPTS_LICENSE_URL","")
    monkeypatch.setattr(settings,"RECEIPTS_LICENSE_PUBLIC_KEY",pin)
    monkeypatch.setattr(settings,"PUBLIC_BASE_URL","https://panel.example.org")
    monkeypatch.setattr(lic,"bot_identity",AsyncMock(return_value=(123,"fixture_bot")))
    assert await lic.status()=={"state":"unconfigured"}
    assert not lic.activation_configured()
    lic.write_state("binding.json",{"id":"1234567890abcdef","ip":"8.8.8.8","issuer":"https://evil.example.org"})
    with pytest.raises(lic.LicenseFailure): lic.issuer_url()
    lic.write_state("binding.json",{"id":"1234567890abcdef","ip":"127.0.0.1","issuer":fixture_url})
    with pytest.raises(lic.LicenseFailure): lic.issuer_url()
    lic.write_state("binding.json",{"id":"1234567890abcdef","ip":"8.8.8.8","issuer":fixture_url})
    lic.key(create=True)
    async def signed_check(path,body):
        assert path=="/v1/check"
        expires=int(time.time())+86400
        identity=("8.8.8.8",123,"fixture_bot","panel.example.org")
        return {"id":body["id"],"state":"active","expires":expires,"signature":lic.sign(signing,"entitlement",body["id"],"active",expires,*identity,body["nonce"])}
    check=AsyncMock(side_effect=signed_check)
    monkeypatch.setattr(lic,"remote",check)
    active=await lic.status()
    assert active["state"]=="active"
    scope=lic.scope_for(active)
    assert scope
    with pytest.raises(lic.LicenseFailure) as failure:
        await lic.activate("DBR1-"+"A"*43)
    assert failure.value.state=="unconfigured"
    assert check.await_count==1
    monkeypatch.setattr(settings,"RECEIPTS_LICENSE_URL",fixture_url)
    assert lic.activation_configured() and lic.scope_for(active)==scope

async def test_old_and_new_activation_endpoints_refuse_unprovisioned_issuer(monkeypatch,tmp_path):
    from app.api import admin_web
    app=FastAPI();app.include_router(panel.licence_router);app.include_router(panel.router)
    monkeypatch.setattr(admin_web,'db_setting',AsyncMock(return_value=''))
    monkeypatch.setitem(admin_web._sessions,'licence-fixture',{'csrf':'csrf-fixture','username':'owner','expires_at':datetime.utcnow()+timedelta(minutes=5)})
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    monkeypatch.setattr(settings,'PUBLIC_BASE_URL','https://panel.example.org')
    monkeypatch.setattr(settings,'RECEIPTS_LICENSE_URL','')
    monkeypatch.setattr(settings,'RECEIPTS_LICENSE_PUBLIC_KEY',OFFICIAL_RECEIPTS_PUBLIC_KEY)
    monkeypatch.setattr(license_client,'STATE_DIR',tmp_path)
    check=AsyncMock()
    monkeypatch.setattr(license_client,'remote',check)
    admin={'Cookie':'dbot_admin_token=licence-fixture','X-CSRF-Token':'csrf-fixture','Origin':'https://panel.example.org'}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://panel.example.org') as web:
        status=await web.get('/admin/api/v2/licence',headers=admin)
        assert status.json()['issuer_issue']=='missing'
        assert not status.json()['activation_configured'] and status.json()['license']=={'state':'unconfigured'}
        assert 'issuer' not in status.json()
        for path in ('/admin/api/v2/licence/activate','/admin/api/v2/receipt-app/license'):
            result=await web.post(path,data={'code':'DBR1-'+'A'*43},headers=admin)
            assert result.status_code==503
            assert 'DBR1-' not in result.text
    check.assert_not_awaited()

def test_managed_domain_fallback_uses_only_server_configuration(monkeypatch):
    monkeypatch.setattr(settings, 'DOMAIN_NAME', 'panel.example.org')
    monkeypatch.setattr(settings, 'ENABLE_HTTPS', True)
    monkeypatch.setattr(settings, 'NGINX_HTTPS_PORT', 443)
    monkeypatch.setattr(settings, 'PUBLIC_BASE_URL', '')
    assert license_client.panel_domain()=='panel.example.org'
    for field,value in [('ENABLE_HTTPS',False),('NGINX_HTTPS_PORT',8443),('DOMAIN_NAME','127.0.0.1'),
                        ('PUBLIC_BASE_URL','http://other.example.org'),('DOMAIN_NAME','')]:
        with monkeypatch.context() as m:
            m.setattr(settings,field,value)
            with pytest.raises(license_client.LicenseFailure):
                license_client.panel_domain()
    monkeypatch.setattr(settings,'PUBLIC_BASE_URL','https://explicit.example.org')
    assert license_client.panel_domain()=='explicit.example.org'


async def test_only_trusted_nginx_peer_can_forward_https(monkeypatch):
    from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware
    app=FastAPI()
    app.include_router(panel.licence_router)
    app.dependency_overrides[panel._auth_user]=lambda: 'owner'
    monkeypatch.setattr(settings,'RECEIPTS_ENABLED',True)
    monkeypatch.setattr(settings,'PUBLIC_BASE_URL','')
    monkeypatch.setattr(settings,'DOMAIN_NAME','panel.example.org')
    monkeypatch.setattr(settings,'ENABLE_HTTPS',True)
    monkeypatch.setattr(settings,'NGINX_HTTPS_PORT',443)
    monkeypatch.setattr(panel,'status',AsyncMock(return_value={'state':'unused'}))
    proxy=ProxyHeadersMiddleware(app,trusted_hosts='127.0.0.1,172.19.0.1')
    for peer,proto,expected in [('172.19.0.1','https',True),('172.19.0.2','https',False),('172.19.0.1','http',False)]:
        transport=httpx.ASGITransport(app=proxy,client=(peer,5555))
        async with httpx.AsyncClient(transport=transport,base_url='http://panel.example.org') as client:
            response=await client.get('/admin/api/v2/licence',headers={'X-Forwarded-Proto':proto})
            assert response.json()['panel_ready'] is expected
            assert response.json()['panel_issue']==(None if expected else 'https')
