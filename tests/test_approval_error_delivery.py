"""Approval receipts with real database state and simulated Telegram responses."""
import asyncio
import logging
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from aiogram import Bot
from aiogram.methods import SendDocument, SendMessage
from cryptography.fernet import Fernet
import pytest
from sqlalchemy import select

from app.api import admin_web
from app.bot import error_reporting, service_presenter
from app.bot.handlers.public import buy
from app.core.config import settings
from app.database.models import ClientService, Order
from app.services import disk_cleanup, error_backup
from app.services.backup_config import BACKUP_SECONDARY_BOT_TOKEN_KEY, encrypt_secondary_bot_token
from test_error_log_destination import routing
from test_failed_receipt_inbox import receipts
from test_miniapp import client


@pytest.mark.parametrize('mode, expected', [
    ('backup', 'فایل گزارش فنی'), ('off', 'غیرفعال'), ('separate', 'تنظیم نشده'),
])
async def test_order_trace_uses_selected_sender_once_without_disk(monkeypatch, mode, expected, tmp_path):
    token = '111111:test-main'
    secondary = '222222:test-backup'
    monkeypatch.setattr(settings, 'BOT_TOKEN', token)
    monkeypatch.setattr(settings, 'FERNET_KEY', Fernet.generate_key().decode())
    monkeypatch.setattr(settings, 'OWNER_IDS', '99')
    values = {'error_log_mode': mode, 'backup_chat_id': '-100123', 'backup_sender_mode': 'secondary',
              BACKUP_SECONDARY_BOT_TOKEN_KEY: encrypt_secondary_bot_token(secondary)}
    monkeypatch.setattr(admin_web, '_settings_map', AsyncMock(return_value=values))
    forbidden = Mock(side_effect=AssertionError('unexpected disk upload'))
    monkeypatch.setattr(admin_web, '_telegram_send_backup', forbidden)
    monkeypatch.setattr(disk_cleanup, 'ARTIFACT_DIR', tmp_path / 'blocked')
    disk_cleanup.ARTIFACT_DIR.touch()
    bot = Bot(token=token)
    calls = []

    async def request(sender, method, **kwargs):
        calls.append((sender.token, method))
        return SimpleNamespace(message_id=12)

    monkeypatch.setattr(bot.session, 'make_request', request)
    root = logging.getLogger()
    handler = error_backup.ErrorBackupHandler()
    root.addHandler(handler)
    try:
        try:
            raise OSError('password=private https://example.invalid/sensitive')
        except OSError as exc:
            await error_reporting.report_bot_error(
                bot, exc, context='Background admin approval delivery failed after paid order_id=12 stage=buyer_delivery')
        await asyncio.gather(*list(error_backup._tasks))
    finally:
        root.removeHandler(handler)
        await bot.session.close()

    forbidden.assert_not_called()
    if mode == 'backup':
        sender, document = calls.pop(0)
        assert sender == secondary and isinstance(document, SendDocument)
        assert document.chat_id == '-100123' and document.document.filename.startswith('DBOT-4002-') and document.document.filename.endswith('.txt')
        trace = document.document.data.decode()
        assert 'order_id=12' in trace and 'stage=buyer_delivery' in trace
        assert 'Traceback' in trace and 'OSError' in trace and 'test_approval_error_delivery.py' in trace
        assert 'private' not in trace and 'sensitive' not in trace and secondary not in trace
    assert len(calls) == 1
    sender, message = calls[0]
    assert isinstance(message, SendMessage) and sender == token and message.chat_id == 99
    assert expected in message.text and '#12' in message.text and 'private' not in message.text


@pytest.mark.parametrize('response, attempts, status', [
    ({'ok': False, 'retryable': True, 'retry_after': 1}, 2, 'sent'),
    ({'ok': False, 'message': 'denied'}, 1, 'failed'),
    ({'ok': False, 'retryable': True, 'retry_after': 120}, 1, 'failed'),
])
async def test_delivery_checks_negative_responses(monkeypatch, response, attempts, status):
    monkeypatch.setattr(admin_web, '_settings_map', AsyncMock(return_value={'backup_chat_id': '-100123'}))
    upload = AsyncMock(side_effect=[response, {'ok': True}])
    monkeypatch.setattr(error_backup, '_upload', upload)
    monkeypatch.setattr(error_backup.asyncio, 'sleep', AsyncMock())
    assert await error_backup.send_error_log('test') == status
    assert upload.await_count == attempts
    assert not error_backup._delivering.get()


def test_web_test_sends_only_a_file_to_saved_backup_target(routing, monkeypatch):
    api, current, writes, validate = routing
    current.update(error_log_mode='off', backup_destination='group', backup_chat_id='-100123')
    files = []

    async def send(token, target, path, destination, **kwargs):
        assert (target, destination) == ('-100123', 'group')
        assert Path(path).read_text() == 'D BOT error log delivery test'
        assert kwargs['filename'] == 'dbot-error-log.txt'
        files.append(Path(path))
        return {'ok': len(files) == 1, 'message': 'sensitive'}

    monkeypatch.setattr(admin_web, '_telegram_send_backup', send)
    for code in (200, 502):
        response = api.post('/admin/backup/error-logs/test', headers={'Accept': 'application/json'},
                            data={'mode': 'backup', 'chat_id': '-100999', 'bot_token': 'ignored'})
        assert response.status_code == code and 'sensitive' not in response.text
    assert len(files) == 2 and not any(p.exists() for p in files)
    assert not writes and current['error_log_mode'] == 'off'
    validate.assert_not_awaited()


@pytest.mark.parametrize('stage', ['buyer_delivery', 'admin_menu'])
async def test_failure_after_payment_never_rebuilds_or_misreports_delivery(receipts, monkeypatch, stage):
    sessions, bot = receipts

    async def create(session, user, server, plan, username, **kwargs):
        svc = ClientService(user_id=user.id, server_id=server.id, plan_id=plan.id,
                            client_username=username, xui_email=username)
        session.add(svc)
        await session.flush()
        return svc, 'https://example.invalid/sub'

    build = AsyncMock(side_effect=create)
    monkeypatch.setattr(buy, 'build_service', build)
    monkeypatch.setattr(buy, 'report_bot_error', error_reporting.report_bot_error)
    upload = AsyncMock(return_value='failed')
    monkeypatch.setattr(error_backup, 'send_error_log', upload)
    if stage == 'buyer_delivery':
        buy.send_service_card.side_effect = PermissionError('file unavailable')
    else:
        buy.send_home.side_effect = RuntimeError('menu unavailable')
    await buy.process_approved_order_background(10, bot, admin_chat_id=99)
    assert upload.await_count == 1
    assert f'stage={stage}' in upload.await_args.args[0]
    assert 'ارسال فایل لاگ تأیید نشد' in bot.send_message.await_args.args[1]
    notice = buy.send_admin_notice.await_args.args[2]
    assert 'برای ادمین‌ها ارسال شد' not in notice
    assert ('نمایش منوی مدیر' in notice) == (stage == 'admin_menu')
    await buy.process_approved_order_background(10, bot, admin_chat_id=99)
    build.assert_awaited_once()
    buy.send_service_card.assert_awaited_once()
    async with sessions() as session:
        order = await session.get(Order, 10)
        assert order.status == 'paid' and order.service_id
        assert bool(order.pricing_meta.get('buyer_delivery_done')) == (stage == 'admin_menu')
        assert (await session.scalars(select(ClientService).where(
            ClientService.client_username == 'receipt_user'))).one().id == order.service_id


async def test_unwritable_qr_keeps_complete_text_for_buyer(monkeypatch):
    from app.services import user_content
    bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
    monkeypatch.setattr(user_content, 'background_bytes', AsyncMock(return_value=None))
    monkeypatch.setattr(service_presenter, 'build_delivery_caption', AsyncMock(return_value='Custom template'))
    monkeypatch.setattr(service_presenter, 'make_qr_card', Mock(side_effect=PermissionError()))
    await service_presenter.send_service_info(bot, 77, 'user', 'Plan', 5, 6, 'https://example.invalid/key?a=1&b=2')
    bot.send_photo.assert_not_called()
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args == (77, 'Custom template\n<code>https://example.invalid/key?a=1&amp;b=2</code>')


def test_old_root_volume_is_never_modified(tmp_path, monkeypatch):
    import os
    from types import SimpleNamespace as NS
    legacy = tmp_path / 'old'
    legacy.mkdir()
    original = Path.lstat

    def info(path):
        actual = original(path)
        if path == legacy:
            return NS(st_uid=0, st_mode=actual.st_mode)
        return actual

    if os.geteuid() == 0:
        pytest.skip('Requires an unprivileged user')
    monkeypatch.setattr(Path, 'lstat', info)
    monkeypatch.setattr(disk_cleanup, 'ARTIFACT_DIR', legacy)
    with disk_cleanup.temporary_artifact(suffix='.png') as temp:
        private = Path(temp.name).parent
        assert private != legacy and private.stat().st_uid == os.geteuid()
        assert private.stat().st_mode & 0o777 == 0o700
    assert not list(legacy.iterdir())


async def test_proxy_test_upload_closes_only_its_own_session(monkeypatch):
    from app.services import telegram_connection
    current = {'backup_chat_id': '-100123', 'telegram_connection_mode': 'proxy'}
    monkeypatch.setattr(settings, 'BOT_TOKEN', '111111:test-main')
    monkeypatch.setattr(admin_web, '_settings_map', AsyncMock(return_value=current))
    runtime = SimpleNamespace(close=AsyncMock())
    session = AsyncMock(return_value=SimpleNamespace(message_id=22))
    prepare = AsyncMock(return_value=runtime)
    monkeypatch.setattr(telegram_connection, 'prepare_runtime_connection', prepare)
    monkeypatch.setattr(telegram_connection, 'build_telegram_session', AsyncMock(return_value=session))
    assert await error_backup.send_error_log('test', test_backup=True) == 'sent'
    prepare.assert_awaited_once_with(test_mode=True)
    session.assert_awaited_once()
    session.close.assert_awaited_once()
    runtime.close.assert_awaited_once()


async def test_duplicate_suppression_allows_retry_after_failure(monkeypatch):
    send = AsyncMock(side_effect=['failed', 'sent'])
    monkeypatch.setattr(error_backup, 'send_error_log', send)
    handler = error_backup.ErrorBackupHandler()
    handler.setFormatter(logging.Formatter('%(asctime)s %(message)s'))
    for i in range(3):
        record = logging.LogRecord('backup-test', logging.ERROR, __file__, 1, 'same report', (), None)
        record.created += i
        handler.emit(record)
        await asyncio.gather(*list(error_backup._tasks))
    assert send.await_count == 2


async def test_sanaei_approval_report_file_includes_safe_node_reason(monkeypatch, caplog):
    from app.xui.client import _require_node_application, SanaeiNodeApplyUnconfirmed
    monkeypatch.setattr(settings, 'OWNER_IDS', '99')
    monkeypatch.setattr(admin_web, '_settings_map', AsyncMock(return_value={'backup_chat_id': '-100123'}))
    monkeypatch.setattr(settings, 'BOT_TOKEN', '111111:test-main')
    monkeypatch.setattr(error_backup, '_enqueue', AsyncMock(return_value=None))
    upload = AsyncMock(return_value={'ok': True})
    monkeypatch.setattr(error_backup, '_upload', upload)
    bot = SimpleNamespace(send_message=AsyncMock())
    response = {'success': True, 'msg': 'PRIVATE_PROVIDER_BODY', 'obj': {'nodePending': True, 'nodeResults': [
        {'nodeId': 7, 'status': 'pending', 'reason': 'timeout'},
        {'nodeId': 8, 'status': 'failed', 'reason': 'password=PRIVATE_REASON https://private.invalid'},
    ]}}
    with caplog.at_level(logging.ERROR):
        try:
            _require_node_application(response, 'POST', '/panel/api/clients/update/PRIVATE_CLIENT')
        except SanaeiNodeApplyUnconfirmed as exc:
            await error_reporting.report_bot_error(bot, exc, context='Background admin approval service provisioning failed order_id=1110')
    upload.assert_awaited_once()
    details = upload.await_args.args[4].decode()
    assert 'order_id=1110' in details and 'Traceback:' in details
    assert 'nodeId=7 status=pending reason=timeout' in details
    assert 'nodeId=8 status=failed reason=unrecognized' in details
    assert 'operation=update | method=POST' in details and 'PRIVATE' not in details
    assert 'nodeId=7 status=pending reason=timeout' in caplog.text
    assert 'PRIVATE' not in caplog.text
    assert 'nodeId=7' not in bot.send_message.await_args.args[1]  # admin message stays concise
    exc = error_backup._enqueue.await_args.kwargs['node_failure']
    retry = error_backup._safe_summary('order_id=1110 PRIVATE_INPUT', 'fixture-ticket', node_failure=exc)
    assert 'order_id=1110' in retry and 'nodeId=7 status=pending reason=timeout' in retry
    assert 'PRIVATE' not in retry and len(retry) <= 250
