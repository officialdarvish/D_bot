from __future__ import annotations

import asyncio
import base64
import json
import hashlib
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from cryptography.fernet import Fernet

os.environ.setdefault('BOT_TOKEN', '123456789:AA_TestTokenForUnitTests_1234567890')
os.environ.setdefault('DATABASE_URL', 'sqlite+aiosqlite:///:memory:')
os.environ.setdefault('FERNET_KEY', 'MDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDAwMDA=')

from app.core.security import encrypt_text
from app.services.legacy_backup import (
    LegacyBackupSecretInvalid,
    LegacyBackupSecretRequired,
    legacy_source_box,
    open_legacy_secret,
)


class LegacyRestoreSecretTests(unittest.TestCase):
    def test_cross_install_legacy_secret_accepts_old_fernet_key(self) -> None:
        source_key = Fernet.generate_key()
        ciphertext = Fernet(source_key).encrypt(b'old-panel-password').decode('ascii')
        source_box = legacy_source_box(source_key.decode('ascii'), 'fernet')
        self.assertEqual(open_legacy_secret(ciphertext, source_box, 'server credential'), 'old-panel-password')

    def test_legacy_secret_can_use_old_bot_token_derived_key(self) -> None:
        source_token = '987654321:AA_OldSourceBotToken_ForRestore'
        key = base64.urlsafe_b64encode(hashlib.sha256(source_token.encode('utf-8')).digest())
        ciphertext = Fernet(key).encrypt(b'bot-derived-password').decode('ascii')
        source_box = legacy_source_box(source_token, 'bot_token')
        self.assertEqual(open_legacy_secret(ciphertext, source_box, 'server credential'), 'bot-derived-password')

    def test_legacy_secret_requests_source_secret_for_foreign_ciphertext(self) -> None:
        ciphertext = Fernet(Fernet.generate_key()).encrypt(b'old-panel-password').decode('ascii')
        with self.assertRaises(LegacyBackupSecretRequired):
            open_legacy_secret(ciphertext, None, 'server credential')

    def test_wrong_source_secret_is_rejected(self) -> None:
        ciphertext = Fernet(Fernet.generate_key()).encrypt(b'old-panel-password').decode('ascii')
        wrong_box = legacy_source_box(Fernet.generate_key().decode('ascii'), 'fernet')
        with self.assertRaises(LegacyBackupSecretInvalid):
            open_legacy_secret(ciphertext, wrong_box, 'server credential')

    def test_same_install_ciphertext_still_restores_without_extra_secret(self) -> None:
        ciphertext = encrypt_text('same-install-password')
        self.assertEqual(open_legacy_secret(ciphertext, None, 'server credential'), 'same-install-password')

# Use the same isolated database and authorized web client as encrypted-backup
# integration tests. No production service or Telegram endpoint is accessed.
from test_encrypted_backup import backup_client, key_store, new_key
from app.api import admin_web as web
from app.core.security import decrypt_text
from app.database.models import User, Server
from app.services.backup_config import BACKUP_AES_PASSWORD_KEY


async def _legacy_payload(secret, kind):
    payload = await web._export_backup_payload()
    payload['meta'] = {'app': 'D BOT', 'format': 3}
    box = legacy_source_box(secret, kind)
    payload['servers'][0]['password_encrypted'] = box.encrypt(b'source-panel-password').decode('ascii')
    payload['users'][0]['full_name'] = 'Legacy Source Customer'
    return payload


async def _snapshot(sessions):
    async with sessions() as session:
        user = await session.get(User, 1)
        server = await session.get(Server, 1)
        return user.full_name, server.password_encrypted


@pytest.mark.parametrize('kind', ['fernet', 'bot_token'])
def test_web_legacy_restore_requests_correct_source_secret_and_reencrypts(backup_client, kind):
    secret = Fernet.generate_key().decode('ascii') if kind == 'fernet' else '987654321:AA_OldSourceBotToken_ForRestore'
    client, sessions, app = backup_client
    payload = asyncio.run(_legacy_payload(secret, kind))
    files = {'file': ('legacy.json', json.dumps(payload))}
    headers = {'Accept': 'application/json'}
    # Preserve the destination's local protection mode and AES password.
    local_password = encrypt_text('Destination backup password!')
    asyncio.run(web._save_settings_map({
        'backup_protection_mode': 'aes', BACKUP_AES_PASSWORD_KEY: local_password,
    }))
    original = asyncio.run(_snapshot(sessions))
    response = client.post('/admin/backup/restore', files=files, headers=headers)
    assert response.status_code == 409 and response.json()['code'] == 'legacy_secret_required'
    assert asyncio.run(_snapshot(sessions)) == original
    wrong = Fernet.generate_key().decode('ascii') if kind == 'fernet' else '987654321:wrong-source-token'
    response = client.post('/admin/backup/restore', files=files, headers=headers,
                           data={'legacy_secret': wrong, 'legacy_secret_kind': kind})
    assert response.status_code == 400 and response.json()['code'] == 'legacy_secret_invalid'
    assert asyncio.run(_snapshot(sessions)) == original
    response = client.post('/admin/backup/restore', files=files, headers=headers,
                           data={'legacy_secret': secret, 'legacy_secret_kind': kind})
    assert response.status_code == 200, response.text
    name, encrypted = asyncio.run(_snapshot(sessions))
    assert name == 'Legacy Source Customer'
    assert encrypted != payload['servers'][0]['password_encrypted']
    assert decrypt_text(encrypted) == 'source-panel-password'
    values = asyncio.run(web._settings_map())
    assert values['backup_protection_mode'] == 'aes'
    assert values[BACKUP_AES_PASSWORD_KEY] == local_password
    assert secret not in json.dumps(values)
    # Restore retains the same authorization boundary even with the valid key.
    app.dependency_overrides.clear()
    response = client.post('/admin/backup/restore', files=files, headers=headers,
                           data={'legacy_secret': secret, 'legacy_secret_kind': kind}, follow_redirects=False)
    assert response.status_code in (401, 403, 303, 307)
    assert asyncio.run(_snapshot(sessions)) == (name, encrypted)


@pytest.mark.asyncio
async def test_bot_legacy_restore_retries_source_key_without_persisting_it(backup_client, monkeypatch):
    from app.bot.handlers.admin import settings as handler
    from app.bot.states.admin_states import RestoreBackup
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.memory import MemoryStorage
    from aiogram.fsm.storage.base import StorageKey

    _, sessions, _ = backup_client
    secret = Fernet.generate_key().decode('ascii')
    payload = await _legacy_payload(secret, 'fernet')
    raw = json.dumps(payload).encode('utf-8')
    original = await _snapshot(sessions)
    monkeypatch.setattr(handler, 'admin', lambda uid: uid == 123)
    monkeypatch.setattr(handler, 'ui_message', AsyncMock())
    monkeypatch.setattr(handler, 'main_menu_inline', AsyncMock(return_value=None))
    spy = AsyncMock(wraps=web._restore_backup_payload)
    monkeypatch.setattr(web, '_restore_backup_payload', spy)

    async def download(_, path):
        Path(path).write_bytes(raw)

    message = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        document=SimpleNamespace(file_name='legacy.json', file_size=len(raw), file_id='file'),
        bot=SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(file_path='remote')), download_file=download),
    )
    storage = MemoryStorage()
    state = FSMContext(storage, StorageKey(bot_id=1, chat_id=123, user_id=123))
    path = None
    try:
        # Non-owner cannot enter the importer.
        denied = SimpleNamespace(from_user=SimpleNamespace(id=999), document=message.document, bot=message.bot)
        await handler.restore_backup_file(denied, state)
        spy.assert_not_awaited()
        await handler.restore_backup_file(message, state)
        assert await state.get_state() == RestoreBackup.legacy_secret.state
        path = Path((await state.get_data())['legacy_backup_path'])
        assert path.exists()
        assert await _snapshot(sessions) == original

        wrong = Fernet.generate_key().decode('ascii')
        key_message = SimpleNamespace(from_user=message.from_user, text=wrong, delete=AsyncMock())
        await handler.restore_backup_legacy_secret(key_message, state)
        assert spy.await_args.kwargs == {'legacy_secret': wrong, 'legacy_secret_kind': 'fernet'}
        assert await _snapshot(sessions) == original
        assert path.exists()
        assert wrong not in json.dumps(await state.get_data())
        assert await state.get_state() == RestoreBackup.legacy_secret.state

        key_message.text = secret
        await handler.restore_backup_legacy_secret(key_message, state)
        assert spy.await_args.kwargs == {'legacy_secret': secret, 'legacy_secret_kind': 'fernet'}
        assert await state.get_state() is None
        assert not path.exists()
        assert key_message.delete.await_count == 2
        name, encrypted = await _snapshot(sessions)
        assert name == 'Legacy Source Customer'
        assert encrypted != payload['servers'][0]['password_encrypted']
        assert decrypt_text(encrypted) == 'source-panel-password'
    finally:
        if path is not None:
            path.unlink(missing_ok=True)
        await storage.close()


if __name__ == '__main__':
    unittest.main()
