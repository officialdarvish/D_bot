"""Owner-approved schedules and zero-network date reminders/UI refreshes."""
import ast
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from app.database.models import ClientService, Server
from app.jobs import service_alerts as alerts
from app.services import panel_snapshot as snap
from test_miniapp import client, signed


def test_approved_schedule_and_legacy_env_floor():
    root = Path(__file__).parents[1]
    calls = {}
    for node in ast.walk(ast.parse((root / 'app/main.py').read_text())):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_job':
            args = {kw.arg: kw.value for kw in node.keywords}
            if isinstance(args.get('id'), ast.Constant):
                calls[args['id'].value] = (node.func, args)
    expected = {'service_alerts': ('minutes', 30), 'cached_expiry_alerts': ('minutes', 5),
                'all_provider_usage_sync': ('minutes', 45), 'service_cleanup': ('hours', 8),
                'panel_volume_sync': ('minutes', 60), 'reseller_payg_billing': ('minutes', 10),
                'pasarguard_panel_payg': ('minutes', 10), 'reseller_payg_suspension': ('minutes', 10),
                'payg_job_gate': ('minutes', 1)}
    for job, (unit, interval) in expected.items():
        assert ast.literal_eval(calls[job][1][unit]) == interval
    assert isinstance(calls['service_cleanup'][1]['next_run_time'], ast.Await)
    seconds = calls['server_auto_sync'][1]['seconds']
    assert isinstance(seconds, ast.Call) and seconds.func.id == 'max' and ast.literal_eval(seconds.args[0]) == 1800
    assert 'SERVER_SYNC_SECONDS=1800' in (root / '.env.example').read_text()
    assert 'SERVER_SYNC_SECONDS="1800"' in (root / 'install.sh').read_text()
    assert 'mikrotik_usage_sync' not in calls and 'pasarguard_usage_sync' not in calls


def test_20_minute_reminder_uses_recent_verified_data_not_remote(client, monkeypatch):
    _, sessions = client
    monkeypatch.setattr(alerts, 'SessionLocal', sessions)
    monkeypatch.setattr(alerts, '_expiry_samples', {})
    expiry = datetime.utcnow() + timedelta(minutes=19)
    panel = AsyncMock(side_effect=AssertionError('DB reminder must never read provider'))
    monkeypatch.setattr(snap, 'refresh_panel_snapshot', panel)
    bot = SimpleNamespace(send_message=AsyncMock())
    async def run():
        async with sessions() as s:
            svc = await s.get(ClientService, 1)
            svc.expires_at = expiry
            svc.is_active = True
            svc.notify_24h_sent = svc.notify_2h_sent = True
            svc.notify_20m_sent = False
            alerts._expiry_samples[svc.id] = (datetime.utcnow()-timedelta(minutes=12), alerts._expiry_identity(svc))
            await s.commit()
        await alerts.scan_cached_expiry_alerts(bot)
        await alerts.scan_cached_expiry_alerts(bot)
        assert bot.send_message.await_count == 1
        assert '20 دقیقه' in bot.send_message.await_args.args[1]
        assert 'آخرین تاریخ تأییدشده' in bot.send_message.await_args.args[1]
        async with sessions() as s:
            svc = await s.get(ClientService, 1)
            assert svc.notify_20m_sent and svc.is_active
            svc.expires_at += timedelta(days=30)
            svc.notify_20m_sent = False
            await s.commit()
        await alerts.scan_cached_expiry_alerts(bot)
        assert 1 not in alerts._expiry_samples
        assert bot.send_message.await_count == 1
        assert panel.await_count == 0
    asyncio.run(run())


def test_old_or_unverified_date_not_used_for_notification(client, monkeypatch):
    _, sessions = client
    monkeypatch.setattr(alerts, 'SessionLocal', sessions)
    monkeypatch.setattr(alerts, '_expiry_samples', {})
    bot = SimpleNamespace(send_message=AsyncMock())
    async def run():
        async with sessions() as s:
            svc = await s.get(ClientService, 1)
            svc.expires_at = datetime.utcnow()+timedelta(minutes=15)
            alerts._expiry_samples[svc.id]=(datetime.utcnow()-timedelta(minutes=36),alerts._expiry_identity(svc))
            await s.commit()
        await alerts.scan_cached_expiry_alerts(bot)
        assert not alerts._expiry_samples and not bot.send_message.await_count
    asyncio.run(run())


def test_miniapp_cached_session_does_not_read_ordinary_provider(client, monkeypatch):
    http, _ = client
    from app.services import miniapp_usage
    refresh = AsyncMock(side_effect=AssertionError('automatic refresh must not read panel'))
    monkeypatch.setattr(miniapp_usage, 'refresh_usage', refresh)
    assert http.get('/api/miniapp/session?cached=true').status_code == 401
    response = http.get('/api/miniapp/session?cached=true', headers={'X-Telegram-Init-Data': signed()})
    assert response.status_code == 200 and response.json()['services']
    assert refresh.await_count == 0
    page = (Path(__file__).parents[1]/'frontend/app/miniapp/page.tsx').read_text()
    assert "if(force&&result.buttons.my_services)result=await api<Snapshot>('/usage')" in page
    assert "try{const result=await api<Snapshot>('/session?cached=true')" in page


def test_known_expired_row_is_not_checked_by_half_hour_scan(client, monkeypatch):
    _, sessions = client
    monkeypatch.setattr(alerts, 'SessionLocal', sessions)
    monkeypatch.setattr(alerts, '_expiry_samples', {})
    remote=AsyncMock(side_effect=AssertionError('known expired row belongs to eight-hour scan'))
    monkeypatch.setattr(alerts, 'verified_panel_snapshot', remote)
    bot=SimpleNamespace(send_message=AsyncMock())
    async def run():
        async with sessions() as session:
            svc=await session.get(ClientService,1)
            svc.is_active=False
            svc.disabled_at=svc.expires_at=datetime.utcnow()-timedelta(days=1)
            svc.disabled_reason='expired'
            (await session.get(ClientService,2)).hidden_from_owner=True
            await session.commit()
        await alerts.scan_service_alerts(bot)
        remote.assert_not_awaited()
        bot.send_message.assert_not_awaited()
    asyncio.run(run())
