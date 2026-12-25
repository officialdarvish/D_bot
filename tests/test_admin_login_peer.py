from fastapi import Request
import pytest

from app.api import admin_web
from app.core.api_start import scheme_proxy
from app.core.config import settings


def request(peer, *chain):
    return Request({'type': 'http', 'scheme': 'http', 'client': (peer, 9010) if peer else None,
                    'headers': [(b'x-forwarded-for', value.encode()) for value in chain]})


def test_failed_logins_stay_in_one_bucket(monkeypatch):
    monkeypatch.setattr(settings, 'TRUSTED_PROXY_IPS', '')
    monkeypatch.setattr(settings, 'ADMIN_MAX_LOGIN_ATTEMPTS', 3)
    monkeypatch.setattr(admin_web, '_failed_logins', {})
    for n in range(3):
        admin_web._record_login_failure(request('192.0.2.1', f'203.0.113.{n}'), 'Admin')
    assert admin_web._login_blocked(request('192.0.2.1'), ' admin ')
    assert not admin_web._login_blocked(request('192.0.2.2'), 'admin')


@pytest.mark.parametrize('peer,headers,expected', [
    (None, ['203.0.113.1'], 'unknown'),
    ('192.0.2.1', ['203.0.113.1'], '192.0.2.1'),
    ('127.0.0.1', ['203.0.113.1, 198.51.100.1'], '198.51.100.1'),
    ('::1', ['203.0.113.1', '2001:0db8::1, 127.0.0.1'], '2001:db8::1'),
    ('127.0.0.1', ['203.0.113.1, invalid'], '127.0.0.1'),
    ('127.0.0.1', ['::1'], '127.0.0.1'),
    ('127.0.0.1', ['fe80::1%scope'], '127.0.0.1'),
])
def test_proxy_boundary(monkeypatch, peer, headers, expected):
    monkeypatch.setattr(settings, 'TRUSTED_PROXY_IPS', '127.0.0.1, ::1')
    assert admin_web._client_ip(request(peer, *headers)) == expected


@pytest.mark.asyncio
async def test_https_forwarding_does_not_change_peer(monkeypatch):
    monkeypatch.setattr(settings, 'TRUSTED_PROXY_IPS', '')
    scope = request('127.0.0.1', '192.0.2.9').scope
    scope['headers'].append((b'x-forwarded-proto', b'https'))

    async def handle(scope, receive, send):
        assert scope['scheme'] == 'https'
        assert admin_web._client_ip(Request(scope)) == '127.0.0.1'
        monkeypatch.setattr(settings, 'TRUSTED_PROXY_IPS', '127.0.0.1')
        assert admin_web._client_ip(Request(scope)) == '192.0.2.9'

    await scheme_proxy(handle, '127.0.0.1')(scope, None, None)
