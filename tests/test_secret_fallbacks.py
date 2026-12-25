import base64
import hashlib
import time

import jwt
import pytest
from cryptography.fernet import Fernet, InvalidToken

from app.auth import jwt as auth
from app.core import security
from app.core.config import settings


@pytest.fixture
def fallback(monkeypatch):
    monkeypatch.setattr(settings, 'BOT_TOKEN', 'synthetic-' + 'b' * 40)
    monkeypatch.setattr(settings, 'FERNET_KEY', '')
    monkeypatch.setattr(settings, 'JWT_SECRET', '')
    monkeypatch.setattr(settings, 'JWT_LEGACY_CUTOFF', 0)
    monkeypatch.setattr(security, 'fernet', security._cipher())


def test_separated_keys_and_legacy_reads(fallback, caplog):
    security.warn_missing_secrets()
    assert 'JWT_SECRET' in caplog.text and 'FERNET_KEY' in caplog.text
    assert settings.BOT_TOKEN not in caplog.text
    assert bytes.fromhex(auth._jwt_secret()) != base64.urlsafe_b64decode(security._key())
    old = Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.BOT_TOKEN.encode()).digest()))
    assert security.decrypt_text(old.encrypt(b'old').decode()) == 'old'
    new = security.encrypt_text('new').encode()
    assert Fernet(security._key()).decrypt(new) == b'new'
    with pytest.raises(InvalidToken):
        old.decrypt(new)
    assert auth.verify_token(auth.create_token({'sub': 'test'}))['sub'] == 'test'


def test_explicit_keys_are_unchanged(fallback, monkeypatch, caplog):
    key = Fernet.generate_key()
    monkeypatch.setattr(settings, 'FERNET_KEY', key.decode())
    monkeypatch.setattr(settings, 'JWT_SECRET', 'j' * 48)
    security.warn_missing_secrets()
    assert not caplog.records
    assert auth._jwt_secret() == 'j' * 48
    assert security._cipher().decrypt(Fernet(key).encrypt(b'old')) == b'old'


def test_old_jwt_is_opt_in_and_time_limited(fallback, monkeypatch):
    now = int(time.time())
    def old(exp):
        return jwt.encode({'sub': 'test', 'exp': exp}, settings.BOT_TOKEN, algorithm='HS256')
    token = old(now + 600)
    with pytest.raises(jwt.InvalidSignatureError):
        auth.verify_token(token)
    monkeypatch.setattr(settings, 'JWT_LEGACY_CUTOFF', now)
    assert auth.verify_token(token)['sub'] == 'test'
    with pytest.raises(jwt.InvalidSignatureError):
        auth.verify_token(old(now + 43201))
    with pytest.raises(jwt.ExpiredSignatureError):
        auth.verify_token(old(now - 60))
    monkeypatch.setattr(settings, 'JWT_LEGACY_CUTOFF', now - 43201)
    with pytest.raises(jwt.InvalidSignatureError):
        auth.verify_token(token)
