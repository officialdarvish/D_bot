import json
from types import SimpleNamespace

import httpx
import pytest

from app.services import rebecca_service
from app.services.pasarguard_service import PasarGuardService, PasarGuardUsernameConflict
from app.services.rebecca_service import RebeccaAPIError, RebeccaCreateUnconfirmed, RebeccaService, panel_parts, service_id
from app.services.rebecca_subscription import subscription_links


@pytest.fixture
def server():
    return SimpleNamespace(
        server_type='rebecca', panel_url='https://panel.example/deploy',
        subscription_url='https://public.example:8443', password_encrypted='opaque',
        meta={'inbound_ids': [2, 7], 'rebecca_default_service_id': 7,
              'rebecca_subscription_formats': ['v2ray', 'clash-meta', 'sing-box', 'xray-json']},
    )


@pytest.fixture
def plan():
    return SimpleNamespace(volume_gb=0.25, duration_days=2, inbound_ids=[7], hwid_limit=0, is_test_account=True)


def route_api(monkeypatch, handler):
    client = httpx.AsyncClient
    monkeypatch.setattr(rebecca_service, 'decrypt_text', lambda value: 'rk_integration_key')
    monkeypatch.setattr(rebecca_service.httpx, 'AsyncClient',
                        lambda **kwargs: client(transport=httpx.MockTransport(handler), **kwargs))


def record(**fields):
    return {'username': 'sample@01', 'status': 'active', 'used_traffic': 0,
            'data_limit': 0, 'expire': None, 'service_id': 7,
            'credential_key': 'first-key', 'subscription_url': '/my-sub/sample@01/first-key',
            'links': ['vless://secret@example.test:443#sample'], **fields}


def test_panel_issued_subscription_urls_keep_path_query_fragment_and_alias(server):
    absolute = 'https://Generated.example:10443/my-sub/%2fopaque/?a=x%26y&b=1#sample'
    data = {
        'subscription_url': '/my-sub/customer-alias?extra=1',
        'subscription_urls': {
            'primary': '/my-sub/customer-alias?extra=1',
            'subadress': '/my-sub/customer-alias?extra=1',
            'key-username@10443': absolute,
            'key': '/my-sub/%2fopaque',
            'external': 'javascript:alert(1)',
        },
    }
    primary, links = subscription_links(server, data)
    assert primary == 'https://public.example:8443/my-sub/customer-alias?extra=1'
    assert [row['url'] for row in links] == [primary, absolute, 'https://public.example:8443/my-sub/%2fopaque']
    assert [row['format'] for row in links] == ['primary', 'key-username@10443', 'key']
    remote = RebeccaService().normalize(server, record(**data))
    assert remote['sub_link'] == remote['subscription_page'] == primary
    assert subscription_links(server, {'subscription_url': absolute})[0] == absolute
    assert subscription_links(server, {'subscription_urls': {'primary': absolute}})[0] == absolute


def test_panel_connection_path_and_service_selection(server):
    assert panel_parts('https://panel.example:443/deploy/api/v2') == (
        'https://panel.example:443', '/deploy/', 'https://panel.example:443/deploy'
    )
    with pytest.raises(ValueError):
        service_id(server, [2, 7])


@pytest.mark.asyncio
async def test_shared_adapter_lifecycle(monkeypatch, server, plan):
    rows = {}
    requests = []

    def handle(req):
        requests.append((req.method, req.url.path))
        path = req.url.path.removeprefix('/deploy')
        assert req.headers['authorization'] == 'Bearer rk_integration_key'
        def send(payload, status=200):
            return httpx.Response(status, json=payload)
        if path == '/api/v2/services':
            return send({'services': [{'id': 2, 'name': 'Broken', 'has_hosts': False, 'broken': True},
                                      {'id': 7, 'name': 'VLESS', 'has_hosts': True, 'broken': False}], 'total': 2})
        if path == '/api/users':
            return send({'users': list(rows.values()), 'total': len(rows)})
        if req.method == 'POST' and path == '/api/v2/users':
            payload = json.loads(req.content)
            assert payload['service_id'] == 7
            assert payload['data_limit'] == 268435456
            assert 'inbounds' not in payload and 'ip_limit' not in payload
            row = record(**payload)
            rows[row['username']] = row
            return send(row, 201)
        if path == '/api/user/sample@01/usage':
            return send({'username': 'sample@01', 'usages': []})
        if path == '/api/user/sample@01/revoke_sub':
            row = rows['sample@01']
            row.update(credential_key='new-key', subscription_url='/my-sub/sample@01/new-key')
            return send(row)
        if path in {'/api/user/sample@01', '/api/v2/users/sample@01'}:
            if not rows:
                return send({'detail': 'User not found'}, 404)
            row = rows['sample@01']
            if req.method == 'PUT':
                row.update(json.loads(req.content))
            if req.method == 'DELETE':
                rows.clear()
                return send({'username': 'sample@01', 'status': 'deleted'})
            return send(row)
        raise AssertionError(path)

    route_api(monkeypatch, handle)
    provider = PasarGuardService()
    probe = await provider.probe_server(server)
    assert probe['groups'] == [{'id': 7, 'name': 'VLESS'}]
    assert not await provider.get_user(server, 'sample@01')
    created = await provider.create_user_on_plan(server, plan, 'sample@01')
    assert created['group_ids'] == [7]
    assert created['sub_link'] == 'https://public.example:8443/my-sub/sample@01/first-key'
    before = len(requests)
    assert await provider.current_subscription_link(server, 'sample@01', created) == created['sub_link']
    assert len(requests) == before
    assert (await provider.add_volume(server, 'sample@01', 16))['data_limit'] == 268435472
    assert (await provider.add_days(server, 'sample@01', 2))['expire'] == created['expire'] + 172800
    assert (await provider.set_enabled(server, 'sample@01', False))['disabled']
    assert (await provider.renew_user_on_plan(server, plan, 'sample@01'))['status'] == 'active'
    assert (await provider.revoke_subscription(server, 'sample@01'))['sub_link'].endswith('/new-key')
    await provider.delete_user(server, 'sample@01')
    assert not await provider.get_user(server, 'sample@01')


@pytest.mark.asyncio
@pytest.mark.parametrize('same_request', [True, False])
async def test_lost_create_reply_reconciled_only_when_attributable(monkeypatch, server, plan, same_request):
    payload = {}
    writes = 0

    def handle(req):
        nonlocal writes
        if req.method == 'POST':
            writes += 1
            payload.update(json.loads(req.content))
            if not same_request:
                payload['note'] = 'someone else'
            raise httpx.ReadTimeout('lost reply', request=req)
        if req.url.path.endswith('/usage'):
            return httpx.Response(200, json={'username': 'sample@01', 'usages': []})
        return httpx.Response(200, json=record(**payload))

    route_api(monkeypatch, handle)
    if same_request:
        assert (await RebeccaService().create_user_on_plan(server, plan, 'sample@01'))['service_id'] == 7
    else:
        with pytest.raises(RebeccaCreateUnconfirmed):
            await RebeccaService().create_user_on_plan(server, plan, 'sample@01')
    assert writes == 1


@pytest.mark.asyncio
async def test_permission_and_wrong_api_path_do_not_look_like_missing_user(monkeypatch, server, plan):
    def handle(req):
        if req.method == 'POST':
            return httpx.Response(409, json={'detail': 'User username already exists'})
        if req.url.path.endswith('/usage'):
            return httpx.Response(403, json={'detail': 'Viewing user traffic is disabled.'})
        if req.url.path.endswith('/wrong'):
            return httpx.Response(404, text='Wrong reverse proxy path')
        return httpx.Response(200, json=record())

    route_api(monkeypatch, handle)
    with pytest.raises(PasarGuardUsernameConflict):
        await RebeccaService().create_user_on_plan(server, plan, 'sample@01')
    for username in ('sample@01', 'wrong'):
        with pytest.raises(RebeccaAPIError):
            await RebeccaService().get_user(server, username)


@pytest.mark.asyncio
async def test_profile_metadata_uses_public_origin_without_api_key(monkeypatch, server):
    def handle(req):
        assert req.url.host == 'public.example'
        assert req.url.path == '/my-sub/sample@01/first-key/info'
        assert 'authorization' not in req.headers
        return httpx.Response(200, json={'user': {'username': 'sample@01'}, 'openvpn': {
            'downloads': ['https://public.example:8443/my-sub/sample@01/first-key/ov/node.ovpn']}})
    route_api(monkeypatch, handle)
    provider = RebeccaService()
    remote = provider.normalize(server, record())
    profiles = await provider.published_profiles(server, remote)
    assert profiles == [{'format': 'file', 'label': 'OpenVPN',
                         'url': 'https://public.example:8443/my-sub/sample@01/first-key/ov/node.ovpn'}]
    assert not await provider.published_profiles(server, {**remote, 'subscription_page': 'https://elsewhere.example/sub/key'})


from test_miniapp import client, signed


def test_admin_add_discovers_service_and_keeps_key_out_of_json(client, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.api import admin_web

    _, sessions = client
    monkeypatch.setattr(admin_web, 'SessionLocal', sessions)
    def handle(req):
        assert req.headers['authorization'] == 'Bearer rk_integration_key'
        if req.url.path == '/deploy/api/v2/services':
            return httpx.Response(200, json={'services': [{'id': 7, 'name': 'Service', 'has_hosts': True}],
                                             'total': 1})
        if req.url.path == '/deploy/api/users':
            return httpx.Response(200, json={'users': []})
        raise AssertionError(req.url.path)
    route_api(monkeypatch, handle)
    app = FastAPI()
    app.include_router(admin_web.router)
    app.dependency_overrides[admin_web._auth_user] = lambda: 'owner'
    form = {'server_type': 'rebecca', 'name': 'Rebecca', 'panel_url': 'https://panel.example/deploy',
            'api_key': 'rk_integration_key', 'rebecca_default_service_id': '7'}
    with TestClient(app) as api:
        test = api.post('/admin/servers/test', data=form, headers={'X-Requested-With': 'fetch'})
        assert test.json()['inbounds'] == [{'id': 7, 'name': 'Service'}], test.text
        saved = api.post('/admin/servers/add', data=form, headers={'X-Requested-With': 'fetch'})
        assert saved.status_code == 200, saved.text
        found = api.get('/admin/api/v2/servers')
        data = next(item for item in found.json()['items'] if item['server_type'] == 'rebecca')
        assert data['rebecca_default_service_id'] == 7
        assert data['inbound_ids'] == [7]
        assert 'rk_integration_key' not in found.text


def test_miniapp_serves_panel_link_and_matching_qr_only_to_service_owner(client, monkeypatch):
    import asyncio
    from base64 import b64decode
    from app.database.models import ClientService, Server

    api, sessions = client
    async def enable():
        async with sessions() as session:
            server = await session.get(Server, 1)
            server.server_type = 'rebecca'
            server.meta = {**server.meta, 'rebecca_subscription_formats': ['v2ray', 'sing-box']}
            svc = await session.get(ClientService, 1)
            svc.sub_link = 'https://example.com/old/stale/v2ray'
            await session.commit()
    asyncio.run(enable())
    primary = 'https://example.com/my-sub/alias?extra=1&name=client#mine'
    alternate = 'https://example.com:8443/my-sub/key#mine'
    def handle(req):
        path = req.url.path
        if path == '/api/user/mine':
            return httpx.Response(200, json=record(username='mine', used_traffic=1, subscription_url=primary,
                subscription_urls={'subadress': primary, 'key-username@8443': alternate}))
        if path.endswith('/info'):
            assert 'authorization' not in req.headers
            return httpx.Response(200, json={'user': {'username': 'mine'}})
        raise AssertionError(path)
    route_api(monkeypatch, handle)
    path = '/api/miniapp/services/1/rebecca-links'
    assert api.get(path, headers={'X-Telegram-Init-Data': signed(user_id=22)}).status_code == 404
    headers = {'X-Telegram-Init-Data': signed()}
    links = api.get(path, headers=headers)
    assert links.status_code == 200, links.text
    assert 'no-store' in links.headers['cache-control']
    assert links.json()['page'] == primary
    assert [row['url'] for row in links.json()['subscriptions']] == [primary, alternate]
    qr = api.get(path + '?qr=key-username%408443', headers=headers)
    assert qr.json()['url'] == alternate
    assert b64decode(qr.json()['png']).startswith(b'\x89PNG')
    assert api.get(path + '?qr=v2ray', headers=headers).status_code == 404
    direct = api.get('/api/miniapp/services/1/link', headers=headers).json()
    assert direct == {'link': primary, 'happ_url': 'happ://add/' + primary}

    async def saved_link():
        async with sessions() as session:
            return (await session.get(ClientService, 1)).sub_link
    assert asyncio.run(saved_link()) == primary


@pytest.mark.asyncio
async def test_revoke_accepts_rotated_credential_under_panel_stable_alias(monkeypatch, server):
    alias = '/my-sub/alias'
    keys = ['old-key', 'new-key']
    def handle(req):
        key = keys[0 if req.method == 'GET' else 1]
        return httpx.Response(200, json=record(used_traffic=1, subscription_url=alias, credential_key=key,
                                               subscription_urls={'key': f'/my-sub/{key}'}))
    route_api(monkeypatch, handle)
    provider = RebeccaService()
    assert (await provider.revoke_subscription(server, 'sample@01'))['sub_link'] == 'https://public.example:8443' + alias
    keys[1] = keys[0]
    with pytest.raises(RuntimeError, match='did not confirm subscription rotation'):
        await provider.revoke_subscription(server, 'sample@01')


@pytest.mark.asyncio
async def test_telegram_link_and_qr_use_the_same_unchanged_url(monkeypatch, tmp_path):
    from html.parser import HTMLParser
    from unittest.mock import AsyncMock
    from app.bot import service_presenter
    from app.bot.config_delivery import plain_html
    from app.services import delivery_templates, user_content

    primary = 'https://example.com:8443/private/alias%2Fvalue/?x=%26&name=buyer#mine'
    captured = []
    qr = tmp_path / 'qr.png'
    qr.touch()
    def make_qr(link, **kwargs):
        captured.append(link)
        return qr

    monkeypatch.setattr(service_presenter, 'make_qr_card', make_qr)
    monkeypatch.setattr(user_content, 'background_bytes', AsyncMock(return_value=None))
    monkeypatch.setattr(delivery_templates, 'selected_caption', AsyncMock(return_value=None))
    from app.bot import custom_texts
    monkeypatch.setattr(custom_texts, 'customize_text', AsyncMock(side_effect=lambda text: text))
    bot = SimpleNamespace(send_photo=AsyncMock())
    class Links(HTMLParser):
        def handle_starttag(self, tag, attrs):
            if tag == 'a':
                captured.append(dict(attrs)['href'])

    await service_presenter.send_service_info(bot, 1, 'mine', 'Rebecca plan', 4, 15, primary, server_type='rebecca')
    bot.send_photo.assert_awaited_once()
    caption = bot.send_photo.await_args.kwargs['caption']
    Links().feed(caption)
    assert captured == [primary, primary]
    assert plain_html(caption).splitlines()[-1] == primary
