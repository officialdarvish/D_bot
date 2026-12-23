"""Isolated admin HTTP contracts for reset and historical revenue exports."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.api import admin_web as web
from app.database.base import Base
from app.database.models import User, Order, Setting
from app.receipts.models import ReceiptAutoClaim, ReceiptCredential, ReceiptPairing


@pytest.fixture
def dashboard_admin(tmp_path, monkeypatch):
    engine = create_async_engine('sqlite+aiosqlite:///' + str(tmp_path / 'dashboard.sqlite'))
    @event.listens_for(engine.sync_engine, 'connect')
    def enable_foreign_keys(dbapi_connection, _):
        cur = dbapi_connection.cursor()
        cur.execute('PRAGMA foreign_keys=ON')
        cur.close()
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    now = datetime.utcnow()
    first = now - timedelta(days=9)
    last = now - timedelta(days=2)

    async def seed():
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as session:
            session.add(User(id=1, telegram_id=101, full_name='Fixture customer'))
            await session.flush()
            session.add_all([
                Order(id=1, user_id=1, amount_irt=100, payment_method='wallet', status='paid', created_at=first),
                Order(id=2, user_id=1, amount_irt=250, payment_method='wallet', status='approved', created_at=last),
                Order(id=3, user_id=1, amount_irt=999, payment_method='wallet', status='pending', created_at=last),
                Setting(key='web_path', value='private'),
                Setting(key='web_admin_username', value='owner'),
                Setting(key='backup_chat_id', value='fixture'),
                Setting(key='initial_setup_done', value='1'),
                ReceiptCredential(id=1, digest='a'*64, role='review', actor=101, expires_at=now + timedelta(days=1)),
                ReceiptPairing(digest='b'*64, role='review', actor=101, expires_at=now + timedelta(days=1)),
                ReceiptAutoClaim(reference='c'*64, order_id=99, card_id=99, signal_id=99,
                                 scope='d'*64, configured_at=first, created_at=first),
            ])
            await session.commit()
    asyncio.run(seed())
    monkeypatch.setattr(web, 'SessionLocal', sessions)
    monkeypatch.setattr(web, '_sessions', {})
    monkeypatch.setattr(web, '_failed_logins', {})
    monkeypatch.setattr(web, '_resource_stats', lambda: [])
    app = FastAPI()
    app.include_router(web.router)
    @app.middleware('http')
    async def install_prefix(request, call_next):
        request.state.dbot_web_prefix = '/private'
        return await call_next(request)
    with TestClient(app) as api:
        yield api, sessions, first, last
    asyncio.run(engine.dispose())


def login(api):
    web._sessions['fixture-session'] = {'username':'owner', 'expires_at': datetime.utcnow()+timedelta(hours=1),
                                       'csrf':'fixture-csrf', 'credential_version':''}
    api.cookies.set('dbot_admin_token', 'fixture-session')
    return {'Accept':'application/json', 'X-CSRF-Token':'fixture-csrf'}


def test_factory_reset_requires_owner_session_csrf_and_exact_confirmation(dashboard_admin):
    api, sessions, _, _ = dashboard_admin
    path = '/admin/settings/factory-reset'
    assert api.post(path, data={'confirm':'FACTORY RESET'}, headers={'Accept':'application/json'}).status_code == 401
    headers = login(api)
    assert api.post(path, data={'confirm':'FACTORY RESET'}, headers={'Accept':'application/json'}).status_code == 403
    assert api.post(path, data={'confirm':'FACTORY RESET'}, headers={**headers, 'Origin':'https://foreign.example'}).status_code == 403
    for wrong in ('', 'RESET', ' FACTORY RESET '):
        assert api.post(path, data={'confirm':wrong}, headers=headers).status_code == 400
    async def verify_untouched():
        async with sessions() as session:
            assert await session.get(User, 1)
            assert not (await session.get(ReceiptCredential, 1)).revoked
            assert await session.get(ReceiptPairing, 'b'*64)
    asyncio.run(verify_untouched())

    response = api.post(path, data={'confirm':'FACTORY RESET'}, headers=headers)
    assert response.status_code == 200 and response.json()['redirect'] == '/private/setup', response.text
    async def verify_reset():
        async with sessions() as session:
            assert await session.get(User, 1) is None
            assert not (await session.scalars(select(Order))).all()
            assert (await session.get(Setting, 'initial_setup_done')).value == '0'
            assert (await session.get(Setting, 'web_admin_username')).value == 'owner'
            assert (await session.get(Setting, 'web_path')).value == 'private'
            assert await session.get(Setting, 'backup_chat_id') is None
            assert (await session.get(ReceiptCredential, 1)).revoked
            assert await session.get(ReceiptPairing, 'b'*64) is None
            assert await session.get(ReceiptAutoClaim, 'c'*64)
    asyncio.run(verify_reset())


def test_dashboard_manual_reset_persists_without_losing_paid_report_history(dashboard_admin, monkeypatch):
    api, sessions, first, last = dashboard_admin
    headers = login(api)
    dashboard = '/admin/api/v2/dashboard'
    reset = '/admin/api/v2/dashboard/revenue-reset'
    report = '/admin/orders-report/pdf'
    old = api.get(dashboard, headers=headers).json()
    assert old['stats']['monthly_sales'] == 350
    assert sum(row['sales'] for row in old['chart_ranges'][0]['data']) == 350
    assert old['chart_ranges'][0]['range'] == old['revenue_cycle']['days'] == 30
    assert api.post(reset, headers={'Accept':'application/json'}).status_code == 403
    started = api.post(reset, headers=headers).json()['cycle_start']
    updated = api.get(dashboard, headers=headers).json()
    assert updated['revenue_cycle']['start'] == started
    assert updated['stats']['monthly_sales'] == 0
    assert api.get(dashboard, headers=headers).json()['revenue_cycle']['start'] == started

    calls = []
    actual = web.sales_report_pdf
    def capture(title, label, total, rows, **kwargs):
        calls.append((label, total, rows, kwargs))
        return actual(title, label, total, rows, **kwargs)
    monkeypatch.setattr(web, 'sales_report_pdf', capture)
    all_history = api.get(report, params={'all':1}, headers=headers)
    assert all_history.status_code == 200 and all_history.content.startswith(b'%PDF')
    assert all_history.headers['content-type'] == 'application/pdf'
    assert calls[-1][1] == 350
    assert len(calls[-1][2]) == 2
    assert sum(row['revenue'] for row in calls[-1][3]['monthly_rows']) == 350
    assert sum(row['revenue'] for row in calls[-1][3]['period_rows']) == 350
    date = last.date().isoformat()
    selected = api.get(report, params={'start_date':date,'end_date':date}, headers=headers)
    assert selected.status_code == 200 and calls[-1][1] == 250
    for invalid in ({'start_date':'bad-date'}, {'start_date':'2026-03-02','end_date':'2026-03-01'}, {'end_date':'9999-12-31'}):
        assert api.get(report, params=invalid, headers=headers).status_code == 400
    async def persisted():
        async with sessions() as session:
            assert (await session.get(Setting, web.DASHBOARD_REVENUE_ANCHOR_KEY)).value == started
            assert len((await session.scalars(select(Order))).all()) == 3
    asyncio.run(persisted())
