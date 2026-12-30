from __future__ import annotations

import os
from pathlib import Path
import unittest
from unittest.mock import AsyncMock, patch
import ast
import asyncio
import pytest
from test_miniapp import client

import httpx

os.environ.setdefault('BOT_TOKEN', '123456789:AA_TestTokenForUnitTests_1234567890')
os.environ.setdefault('DATABASE_URL', 'postgresql+asyncpg://dbot:test@localhost:5432/dbot')
os.environ.setdefault('FERNET_KEY', 'MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=')

from app.xui.client import SANAEI_TARGET_VERSION, XUIClient

ROOT = Path(__file__).resolve().parents[1]


class Sanaei380CompatibilityTests(unittest.IsolatedAsyncioTestCase):
    def test_target_version_and_modern_api_contract_are_pinned(self) -> None:
        source = (ROOT / 'app/xui/client.py').read_text(encoding='utf-8')
        self.assertEqual(SANAEI_TARGET_VERSION, '3.13.5')
        for endpoint in (
            '/panel/api/clients/add',
            '/panel/api/clients/update/',
            '/panel/api/clients/bulkAdjust',
            '/panel/api/clients/bulkEnable',
            '/panel/api/clients/bulkDisable',
            '/panel/api/clients/bulkAttach',
            '/panel/api/clients/bulkDetach',
            '/panel/api/clients/bulkResetTraffic',
            '/panel/api/server/status',
            '/csrf-token',
        ):
            self.assertIn(endpoint, source)
        self.assertIn('"limitHwid"', source)
        self.assertIn('"adTag"', source)
        self.assertIn('Authorization', source)
        self.assertIn('Bearer', source)

    async def test_enable_disable_uses_v380_bulk_path_without_read_modify_write(self) -> None:
        xui = object.__new__(XUIClient)
        xui.bulk_set_enabled = AsyncMock(return_value={'success': True, 'obj': {'affected': 1}})
        result = await xui.set_client_enabled('user@example.com', True)
        xui.bulk_set_enabled.assert_awaited_once_with(['user@example.com'], True)
        self.assertTrue(result['success'])

    async def test_cookie_api_request_reauthenticates_once_on_401(self) -> None:
        xui = object.__new__(XUIClient)
        xui.api_token = ''
        xui._pool_key = 'test-cookie-pool'
        XUIClient._shared_auth_until[xui._pool_key] = 123.0
        unauthorized = httpx.HTTPStatusError(
            'unauthorized',
            request=httpx.Request('GET', 'https://panel.example/panel/api/clients/list'),
            response=httpx.Response(401, request=httpx.Request('GET', 'https://panel.example/panel/api/clients/list')),
        )
        xui._request = AsyncMock(side_effect=[unauthorized, {'success': True, 'obj': []}])
        xui.login = AsyncMock(return_value=True)
        result = await xui._client_api_request('GET', '/panel/api/clients/list')
        self.assertTrue(result['success'])
        xui.login.assert_awaited_once()
        self.assertEqual(xui._request.await_count, 2)

    async def test_invalid_bearer_401_is_not_retried(self) -> None:
        xui = object.__new__(XUIClient)
        xui.api_token = 'invalid-token'
        xui._pool_key = 'test-token-pool'
        unauthorized = httpx.HTTPStatusError(
            'unauthorized',
            request=httpx.Request('GET', 'https://panel.example/panel/api/server/status'),
            response=httpx.Response(401, request=httpx.Request('GET', 'https://panel.example/panel/api/server/status')),
        )
        xui._request = AsyncMock(side_effect=unauthorized)
        xui.login = AsyncMock(return_value=True)
        with self.assertRaises(httpx.HTTPStatusError):
            await xui._client_api_request('GET', '/panel/api/server/status')
        xui.login.assert_not_awaited()

    async def test_runtime_performance_features_are_enabled(self) -> None:
        # Startup now delegates Telegram sessions to a shared helper. Test
        # the actual connector and bound its timeout/connection limit.
        from app.services.telegram_connection import RuntimeConnection, build_telegram_session
        from app.core.config import settings
        from app.database import session as db
        from app.api.main import app
        from fastapi.responses import JSONResponse
        with patch.object(settings, 'TELEGRAM_HTTP_TIMEOUT_SECONDS', 17), patch.object(settings, 'TELEGRAM_HTTP_CONNECTION_LIMIT', 41):
            session = await build_telegram_session(RuntimeConnection('direct'))
            try:
                self.assertEqual(session.timeout, 17)
                self.assertEqual(session._connector_init['limit'], 41)
            finally:
                await session.close()
        with patch.object(settings, 'TELEGRAM_HTTP_TIMEOUT_SECONDS', 1), patch.object(settings, 'TELEGRAM_HTTP_CONNECTION_LIMIT', 1):
            session = await build_telegram_session(RuntimeConnection('direct'))
            try:
                self.assertEqual(session.timeout, 5)
                self.assertEqual(session._connector_init['limit'], 20)
            finally:
                await session.close()

        # Verify the actual client constructor shares its pool and applies
        # configured limits (no connection to the fictitious panel is made).
        with patch.object(settings, 'XUI_MAX_CONNECTIONS', 16), patch.object(settings, 'XUI_MAX_KEEPALIVE_CONNECTIONS', 6), patch.object(
            XUIClient, '_shared_clients', {}), patch.object(XUIClient, '_shared_auth_locks', {}), patch(
            'app.xui.client.httpx.AsyncClient') as constructor:
            first = XUIClient('https://panel.example','fixture','fake')
            second = XUIClient('https://panel.example','fixture','fake')
            self.assertIs(first.client, second.client)
            constructor.assert_called_once()
            limits = constructor.call_args.kwargs['limits']
            self.assertEqual(limits.max_connections, 16)
            self.assertEqual(limits.max_keepalive_connections, 6)

        with patch.object(settings, 'DATABASE_URL', 'postgresql+asyncpg://localhost/test'), patch.object(
            settings, 'DB_POOL_SIZE', 3), patch.object(settings, 'DB_MAX_OVERFLOW', 0):
            self.assertEqual(db._engine_kwargs()['pool_size'], 3)
            self.assertEqual(db._engine_kwargs()['max_overflow'], 0)
            self.assertTrue(db._engine_kwargs()['pool_use_lifo'])

        self.assertIs(app.router.default_response_class, JSONResponse)
        # Keep integration wiring checks (don't start the live bot/Redis).
        main=ast.parse((ROOT / 'app/main.py').read_text(encoding='utf-8'))
        startup=next(node for node in main.body if isinstance(node,ast.AsyncFunctionDef) and node.name=='main')
        calls=[node for node in ast.walk(startup) if isinstance(node,ast.Call)]
        self.assertTrue(any(isinstance(c.func,ast.Name) and c.func.id=='build_telegram_session' for c in calls))
        redis = next(c for c in calls if isinstance(c.func,ast.Attribute) and
            c.func.attr=='from_url' and isinstance(c.func.value,ast.Name) and c.func.value.id=='Redis')
        limit = next(k.value for k in redis.keywords if k.arg=='max_connections')
        self.assertTrue(any(isinstance(node,ast.Attribute) and node.attr=='REDIS_MAX_CONNECTIONS' for node in ast.walk(limit)))


@pytest.mark.parametrize('concurrency',[1, 2])
async def test_sync_all_servers_respects_configured_concurrency(client,monkeypatch,concurrency):
    from app.jobs import server_sync as sync
    from app.database.models import Server
    _,sessions=client
    monkeypatch.setattr(sync,'SessionLocal',sessions)
    monkeypatch.setattr(sync.settings,'SERVER_SYNC_CONCURRENCY',concurrency)
    active=maximum=0
    visited=[]
    async def refresh(session, server):
        nonlocal active,maximum
        active+=1;maximum=max(maximum,active)
        await asyncio.sleep(.01)
        visited.append(server.id)
        active-=1
        return True,[],[],''
    monkeypatch.setattr(sync,'refresh_server_inbounds',refresh)
    diag=sync.XuiService.unavailable_pending_deletes()
    monkeypatch.setattr(sync.XuiService,'pending_delete_diagnostics',AsyncMock(return_value=diag))
    await sync.sync_all_servers()
    assert maximum==concurrency and sorted(visited)==[1,2]
    async with sessions() as session:
        for sid in (1,2):
            assert (await session.get(Server,sid)).meta['sanaei_target_version']==SANAEI_TARGET_VERSION


async def test_settings_and_button_snapshots_are_cached_then_invalidated(client,monkeypatch):
    from app.database import defaults
    from app.bot.keyboards import common
    from app.database.models import Setting
    _,sessions=client
    keys=['fixture-cache',common.button_text_key('rules')]
    async def write(value):
        async with sessions() as session:
            for key in keys:
                await session.merge(Setting(key=key,value=value))
            await session.commit()
    await write('before')
    monkeypatch.setattr(defaults,'SessionLocal',sessions)
    monkeypatch.setattr(common,'SessionLocal',sessions)
    # Freeze monotonic independently, avoiding races with slower CI DB calls.
    from types import SimpleNamespace
    monkeypatch.setattr(defaults,'time',SimpleNamespace(monotonic=lambda:10.0))
    monkeypatch.setattr(common,'time',SimpleNamespace(monotonic=lambda:10.0))
    defaults.invalidate_settings_cache()
    common.invalidate_button_settings_cache()
    try:
        assert await defaults.get_setting_value(keys[0])=='before'
        assert (await common._load_button_settings(['rules']))[keys[1]]=='before'
        await write('after')
        assert await defaults.get_setting_value(keys[0])=='before'
        assert (await common._load_button_settings(['rules']))[keys[1]]=='before'
        defaults.invalidate_settings_cache()
        common.invalidate_button_settings_cache()
        assert await defaults.get_setting_value(keys[0])=='after'
        assert (await common._load_button_settings(['rules']))[keys[1]]=='after'
    finally:
        defaults.invalidate_settings_cache()
        common.invalidate_button_settings_cache()


if __name__ == '__main__':
    unittest.main()
