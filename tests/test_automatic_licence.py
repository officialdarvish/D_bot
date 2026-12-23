import secrets
import sys
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from hashlib import sha256

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

import app.core.config as config
from app.core.api_start import proxy_peers
from app.receipts import issuer_discovery as lookup
from app.receipts import license_client as lic
from app.receipts.license_protocol import encode,message


def test_only_loopback_compose_uses_exact_single_gateway(tmp_path):
    routes=tmp_path/'route'
    env={'DOMAIN_NAME':'panel.example.org','DBOT_API_BIND_PREFIX':'127.0.0.1:'}
    def route(peer):
        import socket
        encoded = int.from_bytes(socket.inet_aton(peer),sys.byteorder)
        return f'eth0 00000000 {encoded:08X} 0003 0 0 0 00000000 0 0 0\n'
    entry=route('172.21.0.1')
    routes.write_text('header\n'+entry)
    assert proxy_peers(env,routes)=='127.0.0.1,172.21.0.1'
    assert proxy_peers({**env,'DBOT_API_BIND_PREFIX':'0.0.0.0:'},routes)=='127.0.0.1'
    assert proxy_peers({**env,'FORWARDED_ALLOW_IPS':'10.9.9.1'},routes)=='10.9.9.1'
    for invalid in [entry+route('172.23.0.1'),route('8.8.8.8'),'bad input','']:
        routes.write_text('header\n'+invalid)
        assert proxy_peers(env,routes)=='127.0.0.1'


def test_response_must_match_origin_timestamp_bot_nonce_and_signature(monkeypatch):
    issuer=Ed25519PrivateKey.generate()
    origin='https://issuer.example.org'
    monkeypatch.setattr(config,'OFFICIAL_RECEIPTS_ISSUER_FINGERPRINT',sha256(origin.encode()).hexdigest())
    monkeypatch.setattr(lookup,'OFFICIAL_RECEIPTS_PUBLIC_KEY',encode(issuer.public_key().public_bytes_raw()))
    nonce=secrets.token_urlsafe(32)
    stamp=str(int(time.time()))
    def reply(host='issuer.example.org',timestamp=stamp,key=issuer):
        sig=encode(key.sign(message('issuer-route',101,'customer_bot',timestamp,nonce,host)))
        return f'/dbot_endpoint {timestamp} {nonce} {host} {sig}'
    args=(101,'customer_bot',stamp,nonce)
    assert lookup.verified_origin(reply(),*args)==origin
    for invalid in [reply('other.example.org'),reply('127.0.0.1'),reply(key=Ed25519PrivateKey.generate())]:
        with pytest.raises(ValueError):
            lookup.verified_origin(invalid,*args)
    old=str(int(stamp)-120)
    with pytest.raises(ValueError):
        lookup.verified_origin(reply(timestamp=old),101,'customer_bot',old,nonce)
    for wrong in [(102,'customer_bot',stamp,nonce),(101,'other_bot',stamp,nonce),(101,'customer_bot',stamp,'x'*43)]:
        with pytest.raises(ValueError):
            lookup.verified_origin(reply(),*wrong)


async def test_failed_discovery_does_not_send_code_or_write_binding(monkeypatch,tmp_path):
    from app.api import miniapp
    from contextlib import asynccontextmanager
    bot=AsyncMock()
    @asynccontextmanager
    async def session():
        yield bot
    monkeypatch.setattr(miniapp,'telegram_bot',session)
    monkeypatch.setattr(lic,'STATE_DIR',tmp_path)
    for field,value in dict(RECEIPTS_ENABLED=True, RECEIPTS_LICENSE_URL='',
                            RECEIPTS_LICENSE_PUBLIC_KEY=lic.OFFICIAL_RECEIPTS_PUBLIC_KEY,
                            PUBLIC_BASE_URL='https://panel.example.org').items():
        monkeypatch.setattr(config.settings,field,value)
    monkeypatch.setattr(lic,'bot_identity',AsyncMock(return_value=(123,'fixture_bot')))
    monkeypatch.setattr(lic,'discover',AsyncMock(side_effect=TimeoutError))
    monkeypatch.setattr(lic,'remote',AsyncMock())
    with pytest.raises(lic.LicenseFailure) as err:
        await lic.activate('DBR1-'+secrets.token_urlsafe(32))
    assert err.value.state=='discovery_failed'
    assert bot.await_args.args[0].model_dump(exclude_none=True)=={'can_communicate_with_bots':True}
    lic.remote.assert_not_awaited()
    assert not list(tmp_path.iterdir())


async def test_inbox_drops_unauthorized_private_bot_messages():
    redis=AsyncMock()
    handler=AsyncMock()
    event=SimpleNamespace(from_user=SimpleNamespace(is_bot=True,username='other_bot',id=1),
                          chat=SimpleNamespace(type='private',id=1),text='/dbot_endpoint invalid',forward_origin=None)
    await lookup.RouteInbox(redis)(handler,event,{})
    redis.set.assert_not_awaited()
    handler.assert_not_awaited()
    event.from_user.is_bot=False
    await lookup.RouteInbox(redis)(handler,event,{})
    handler.assert_awaited_once()
