"""Isolated PAYG tests (do not require live panel, DB or bot credentials)."""
import ast
import asyncio
import importlib.util
import re
from pathlib import Path
import sys
import types

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock
from test_miniapp import client

ROOT = Path(__file__).resolve().parents[1]


def load_meter():
    """Load the metering policy with network/database boundaries replaced."""
    src = (ROOT / 'app/services/pasarguard_panel_meter.py').read_text()
    tree = ast.parse(src)
    functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name in ('price_for_usage', 'PanelMeterAPI')]
    mod = ast.fix_missing_locations(ast.Module(body=functions, type_ignores=[]))
    namespace = {'__name__':'test_meter', 'GIB': 1024**3, 'PasarGuardService':type('PasarGuardService',(),{}), 'log':None,
                 'datetime':__import__('datetime').datetime, 'select':None}
    exec(compile(mod, 'panel_meter.py', 'exec'), namespace)
    return namespace


def test_cost_rounding_and_no_per_minute_duplicate_fees():
    price = load_meter()['price_for_usage']
    assert price(0,0,12000,3600) == (0,0)
    assert price(1024**3,3600,12000,3600) == (12000,3600)
    total = price(1024**3 // 60, 60, 12000,3600)
    assert total == (200,60)
    assert price(1024**3 // 60,60,12000,3600) == total
    assert price(1024**3,3600,0,0) == (0,0)


def test_ownership_enforced_before_bulk_user_mutation():
    class MockClient:
        def __init__(self, user_admin):
            self.user_admin = user_admin
            self.calls = []
        async def _request(self, server, method, path, **kwargs):
            self.calls.append((method,path,kwargs))
            if method == 'GET':
                return {'total':1, 'users':[{'id':56,'admin':{'id':self.user_admin},
                                              'used_traffic':55, 'status':'active'}]}
            return {}
    klass = load_meter()['PanelMeterAPI']
    server=object();order=types.SimpleNamespace(admin_id=42)
    fake=MockClient(41)
    with pytest.raises(RuntimeError,match='outside'):
        asyncio.run(klass(fake).set_users(server,order,False))
    assert all(m != 'POST' for m, _, _ in fake.calls)
    fake=MockClient(42)
    rows=asyncio.run(klass(fake).set_users(server,order,False))
    assert rows == [56]
    assert any(method == 'POST' and path == '/api/users/bulk/disable' and payload['json']=={'ids':[56]}
               for method,path,payload in fake.calls)
    assert fake.calls[0][2]['params']['admin_ids'] == 42


def test_sold_panel_controls_do_not_replace_normal_reseller_request():
    menu=(ROOT/'app/bot/keyboards/common.py').read_text()
    reseller=(ROOT/'app/bot/handlers/public/reseller.py').read_text()
    main=(ROOT/'app/main.py').read_text()
    assert "callback_data=CB_RESELLER" in menu
    assert "callback_data='pgsale:shop'" in menu
    assert "callback_data='pgsale:panels'" in menu
    assert "'pgsale:panel:'" in main
    assert 'show_panel_sale' not in reseller


def test_web_pricing_roundtrip_and_scheduler_wiring(client, monkeypatch):
    """Use the real unified Web Admin save/read routes and database.

    The old test looked for pricing labels in admin-dashboard.tsx after the
    form was moved to ResellerOnboardingSettings.
    """
    from app.api import admin_web as web
    from app.database.models import Server, PaymentCard, PasarGuardPanelOrder, PasarGuardPanelMeter
    from app.services.pasarguard_panel_sales import PanelResellerProvisioner
    _, sessions = client
    monkeypatch.setattr(web, 'SessionLocal', sessions)
    async def seed():
        async with sessions() as session:
            session.add(Server(id=3, name='PAYG', server_type='pasarguard',
                panel_url='https://panel.example',username='fixture',password_encrypted='synthetic',
                meta={'scope':'reseller','reseller_billing_modes':['payg'],'reseller_payg_rate_irt':100}))
            await session.flush()
            session.add_all([
                PaymentCard(server_id=3,server_type='panel_reseller',card_number='1111222233334444',owner_name='Fixture'),
                PasarGuardPanelOrder(id=1,user_id=1,server_id=3,username='Purchased',amount_irt=1200,
                    receipt_file_id='fixture',status='approved',admin_id=55),
                PasarGuardPanelMeter(order_id=1,gb_price_irt=300,hourly_price_irt=12,
                    traffic_bytes=1024**3,total_charged_irt=300)])
            await session.commit()
    asyncio.run(seed())
    # Only network/permission checks are mocked; validation and persistence
    # remain the same paths used by the browser.
    access=AsyncMock();role=AsyncMock()
    monkeypatch.setattr(PanelResellerProvisioner,'require_provisioning_access',access)
    monkeypatch.setattr(PanelResellerProvisioner,'ensure_safe_role',role)
    app=FastAPI();app.include_router(web.router);app.dependency_overrides[web._auth_user]=lambda:'admin'
    numbers={'server_id':'3','price_irt':'1200','gb_price_irt':'300','hourly_price_irt':'12',
             'max_users':'25','min_initial_gb':'5'}
    values={**{'pasarguard_panel_sales_'+k:v for k,v in numbers.items()},
        'pasarguard_panel_sales_enabled':'1','pasarguard_panel_sales_payg_enabled':'1',
        'pasarguard_panel_sales_volume_enabled':'0'}
    headers={'Accept':'application/json'}
    with TestClient(app) as c:
        bad=c.post('/admin/reseller-onboarding/settings',headers=headers,
            data={**values,'pasarguard_panel_sales_gb_price_irt':'0'})
        assert bad.status_code==400 and 'positive PAYG price per GB' in bad.text
        role.assert_not_awaited()
        saved=c.post('/admin/reseller-onboarding/settings',headers=headers,data=values)
        assert saved.status_code==200,saved.text
        access.assert_awaited_once();role.assert_awaited_once()
        data=c.get('/admin/api/v2/reseller-onboarding').json()
        assert all(data['settings']['pasarguard_panel_sales_'+k]==v for k,v in numbers.items())
        panel=c.get('/admin/api/v2/pasarguard-panel-sales').json()
        assert all(panel['settings'][k]==v for k,v in numbers.items())
        assert panel['servers']==[{'name':'PAYG','id':3}]
        assert panel['orders'][0]['traffic_bytes']==1024**3 and panel['orders'][0]['charged_irt']==300
        app.dependency_overrides.clear()
        assert c.get('/admin/api/v2/pasarguard-panel-sales').status_code in (401,403)
    # Check the component/API wiring without tying labels to their old module.
    tsx=(ROOT/'frontend/components/reseller-onboarding-settings.tsx').read_text()
    assert "'/admin/reseller-onboarding/settings'" in tsx and "'/admin/api/v2/reseller-onboarding'" in tsx
    assert all(f"'pasarguard_panel_sales_{k}'" in tsx or k=='server_id' and 'pasarguard_panel_sales_server_id' in tsx for k in numbers)
    dashboard=(ROOT/'frontend/components/admin-dashboard.tsx').read_text()
    assert '<ResellerOnboardingSettings' in dashboard and 'className="table-scroll"' in dashboard
    css=(ROOT/'frontend/app/globals.css').read_text()
    assert re.search(r'\.table-scroll\s*\{[^}]*overflow-x:\s*auto',css)
    # Runtime scheduler activation/pause and bounded metering are covered
    # independently by the real AsyncIOScheduler tests in test_payg_scheduler.
    calls=[node for node in ast.walk(ast.parse((ROOT/'app/main.py').read_text()))
           if isinstance(node, ast.Call) and getattr(node.func,'attr',None)=='add_job']
    jobs={kw.value.value:call for call in calls for kw in call.keywords if kw.arg=='id' and isinstance(kw.value,ast.Constant)}
    charge=jobs['pasarguard_panel_payg']
    assert charge.args[0].id=='sync_panel_payg'
    assert ast.literal_eval(next(kw.value for kw in charge.keywords if kw.arg=='minutes'))==10
    assert jobs['payg_job_gate'].args[0].id=='reconcile_payg_jobs'


def test_wallet_checkpoints_and_auto_suspend_reenable_are_present():
    src=(ROOT/'app/services/pasarguard_panel_meter.py').read_text()
    assert 'with_for_update' in src
    assert 'locked.total_charged_irt' in src
    assert 'account.wallet_balance = balance - paid' in src
    assert 'm.auto_disabled_user_ids' in src
    assert 'await self.set_users(server, order, False, only_ids=active_ids, verified_users=users)' in src
    assert 'only_ids=restore_ids' in src
