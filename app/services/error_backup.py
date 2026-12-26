"""Forward redacted runtime ERROR logs to the configured Telegram destination."""
import asyncio
import contextvars
from datetime import datetime, timedelta
import secrets
import hashlib
import logging
from pathlib import Path
import re
import tempfile
import time

from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.types import BufferedInputFile

_delivering = contextvars.ContextVar('sending_error_backup', default=False)
_seen = {}
_tasks = set()
_counts = dict(dropped=0, expired=0, merged=0, last_sent='', last_state='')


async def _destination_id(session):
    from app.database.models import Setting
    from sqlalchemy import select
    fields = ('error_log_mode','error_log_chat_id','error_log_destination','backup_destination',
              'backup_chat_id','backup_channel','backup_last_detected_chat_id','backup_last_detected_chat_type')
    values = dict((await session.execute(select(Setting.key, Setting.value).where(Setting.key.in_(fields)))).all())
    return _routing_key(values)


def _routing_key(values):
    from app.api.admin_web import _effective_backup_chat_id
    from app.services.telegram_target import resolve_telegram_target
    mode = values.get('error_log_mode','backup')
    if mode=='off':
        return None
    if mode=='separate':
        destination = values.get('error_log_destination','channel')
        target = resolve_telegram_target(destination, values.get('error_log_chat_id',''), default_bot_chat_id='')
    else:
        destination = values.get('backup_destination') or 'channel'
        target = _effective_backup_chat_id(destination, values.get('backup_chat_id') or values.get('backup_channel') or '', values)
    identity = '|'.join((mode, destination, str(target or '')))
    return hashlib.sha256(identity.encode()).hexdigest()[:12]


async def diagnostics(factory):
    from sqlalchemy import select,func
    from app.database.models.core import ErrorRetry,Setting
    import json
    async with factory() as session:
        size, due, expires = (await session.execute(select(
            func.count(ErrorRetry.id),func.min(ErrorRetry.due),func.min(ErrorRetry.expires)))).one()
        oldest = expires - timedelta(days=1) if expires else None
        saved=await session.get(Setting,'error_delivery_metrics')
        stats=json.loads(saved.value) if saved else {}
        return dict(pending=size, oldest=oldest.isoformat()+'Z' if oldest else None,
                    earliest_due=due.isoformat()+'Z' if due else None, worker=stats, api=dict(_counts))

logger = logging.getLogger(__name__)
_FILENAME = 'dbot-error-log.txt'
_CAPTION = '🚨 گزارش خطای D Bot · جزئیات در فایل پیوست'


def redact(text):
    from app.core.config import settings
    for value in [settings.BOT_TOKEN, settings.DATABASE_URL, settings.JWT_SECRET,
                  settings.FERNET_KEY, settings.BACKUP_ENCRYPTION_KEY]:
        if value:
            text = text.replace(str(value), '[REDACTED]')
    text = re.sub(r'\b\d{5,15}:[A-Za-z0-9_-]{20,}\b', '[BOT TOKEN REDACTED]', text)
    text = re.sub(r'''(?i)\b[a-z][a-z0-9+.-]*://[^\s"'<>]+''', '[URL REDACTED]', text)
    text = re.sub(r'''(?i)(password|authorization|api[_-]?key|token|secret|otp)([\s"']*[:=][\s"']*)(?:bearer\s+|basic\s+)?[^\s,}"']+''',
                  r'\1\2[REDACTED]', text)
    return re.sub(r'(?ims)^\[parameters:.*', '[SQL parameters redacted]', text)


async def _upload(bot, bot_token, target, destination, payload, caption):
    if isinstance(bot, Bot):
        # Share the running bot's connection (including its configured proxy),
        # but always use the selected sender. Do not close the borrowed session.
        sender = Bot(token=bot_token, session=bot.session)
        await sender.send_document(target, BufferedInputFile(payload, filename=_FILENAME),
                                   caption=caption, request_timeout=10)
        return {'ok': True}

    # Keep the existing web uploader. Never depend on the shared QR/backup volume
    # to report an error with that very volume.
    from app.api.admin_web import _telegram_send_backup
    with tempfile.TemporaryDirectory(prefix='dbot-log-') as directory:
        path = Path(directory) / _FILENAME
        path.write_bytes(payload)
        return await _telegram_send_backup(bot_token, target, str(path), destination,
                                           caption=caption, filename=_FILENAME, content_type='text/plain')


async def _deliver(text, bot, test_backup, *, expected_destination=None):
    from app.api.admin_web import _settings_map, _effective_backup_chat_id, _telegram_token
    from app.services.telegram_target import is_private_invite_link, resolve_telegram_target
    values = await _settings_map()
    if expected_destination and _routing_key(values) != expected_destination:
        return 'destination_changed'
    mode = 'backup' if test_backup else values.get('error_log_mode', 'backup')
    if mode == 'off':
        return 'off'
    if mode == 'separate':
        from app.services.backup_config import ERROR_LOG_BOT_TOKEN_KEY, decrypt_secondary_bot_token
        from app.core.config import settings
        destination = values.get('error_log_destination', 'channel')
        target = resolve_telegram_target(destination, values.get('error_log_chat_id', ''), default_bot_chat_id='')
        bot_token = (decrypt_secondary_bot_token(values.get(ERROR_LOG_BOT_TOKEN_KEY, ''))
                     if values.get('error_log_sender_mode') == 'secondary' else settings.BOT_TOKEN)
    elif mode == 'backup':
        destination = values.get('backup_destination') or 'channel'
        target = _effective_backup_chat_id(destination, values.get('backup_chat_id') or values.get('backup_channel') or '', values)
        bot_token = await _telegram_token(values)
    else:
        return 'unconfigured'
    if not target or not bot_token or is_private_invite_link(target) or destination not in {'bot', 'group', 'channel'}:
        return 'unconfigured'

    caption = '🧪 D BOT · Error log delivery test' if test_backup else _CAPTION
    payload = redact(text.replace(bot_token, '[REDACTED]')).encode('utf-8')
    # A panel test must also work when direct Telegram access is unavailable.
    if (test_backup or not isinstance(bot, Bot)) and values.get('telegram_connection_mode', 'direct') != 'direct':
        from app.services.telegram_connection import prepare_runtime_connection, build_telegram_session
        runtime = await prepare_runtime_connection(test_mode=True)
        try:
            session = await build_telegram_session(runtime)
            try:
                sender = Bot(token=bot_token, session=session)
                return await _send_with_retry(sender, bot_token, target, destination, payload, caption)
            finally:
                await session.close()
        finally:
            await runtime.close()
    return await _send_with_retry(bot, bot_token, target, destination, payload, caption)


async def _send_with_retry(bot, bot_token, target, destination, payload, caption):
    for attempt in range(3):
        try:
            result = await _upload(bot, bot_token, target, destination, payload, caption)
            if result.get('ok') is True:
                return 'sent'
            if not result.get('retryable'):
                return 'failed'
            delay = result.get('retry_after')
        except TelegramRetryAfter as exc:
            delay = exc.retry_after
        except (TelegramNetworkError, TelegramServerError, TimeoutError, ConnectionError):
            delay = None
        if attempt == 2 or (delay and delay > 5):
            return 'failed'
        await asyncio.sleep(delay or 2 ** attempt)


async def send_error_log(text, *, bot=None, test_backup=False, node_failure=None):
    """Return a safe delivery status. Never echo the Telegram body or credentials."""
    token = _delivering.set(True)
    ticket = None
    try:
        if not test_backup:
            try:
                ticket = await asyncio.wait_for(_enqueue(text, node_failure=node_failure) if node_failure is not None else _enqueue(text), timeout=1.5)
            except Exception as exc:
                logger.warning('No persistent diagnostic queue (%s)', type(exc).__name__)
        try:
            status = await asyncio.wait_for(_deliver(text, bot, test_backup), timeout=25)
        except Exception as exc:
            logger.warning('Error log delivery failed (%s)', type(exc).__name__)
            status = 'failed'
        _counts['last_state']=status
        if status=='sent':
            _counts['last_sent']=datetime.utcnow().isoformat()+'Z'
        if ticket and status in {'sent','off'}:
            try:
                await _forget(ticket)
            except Exception as exc:
                logger.warning('Diagnostic acknowledgement delayed (%s)',type(exc).__name__)
        if status in {'failed', 'unconfigured'}:
            logger.warning('Error log delivery status: %s', status)
        return 'queued' if status in ('failed','unconfigured') and ticket else status
    finally:
        _delivering.reset(token)


class ErrorBackupHandler(logging.Handler):
    bot = None

    def __init__(self):
        super().__init__(logging.ERROR)

    def emit(self, record):
        if _delivering.get() or getattr(record, 'explicit_error_backup', False):
            return
        from app.services.network_errors import telegram_timeout
        if record.exc_info and telegram_timeout(record.exc_info[1], record.name):
            return
        try:
            loop = asyncio.get_running_loop()
            text = self.format(record)
            # Formatting the timestamp into the identity defeats duplicate suppression.
            identity = (record.name, record.getMessage(), record.exc_text)
            signature = hashlib.sha256(repr(identity).encode()).hexdigest()
            now = time.monotonic()
            if now - _seen.get(signature, -float('inf')) < 30:
                _counts['merged']+=1
                return
            if len(_tasks) >= 100:
                _counts['dropped']+=1
                logger.warning('Error log delivery queue full')
                return
            if len(_seen) >= 2000:
                _seen.pop(next(iter(_seen)))
            _seen[signature] = now
            delivery = send_error_log(text, bot=self.bot) if self.bot is not None else send_error_log(text)
            task = loop.create_task(delivery)
            _tasks.add(task)

            def done(finished):
                _tasks.discard(finished)
                if finished.cancelled() or finished.exception() or finished.result() != 'sent':
                    if _seen.get(signature) == now:
                        _seen.pop(signature, None)
            task.add_done_callback(done)
        except Exception as exc:
            logger.warning('Could not queue error log (%s)', type(exc).__name__)


def install_error_backup(bot=None):
    root = logging.getLogger()
    handler = next((h for h in root.handlers if isinstance(h, ErrorBackupHandler)), None)
    if handler is None:
        handler = ErrorBackupHandler()
        handler.setFormatter(logging.Formatter('%(asctime)s | %(levelname)s | %(name)s\n%(message)s'))
        root.addHandler(handler)
    if bot is not None:
        handler.bot = bot


def _safe_summary(text, ticket, *, node_failure=None):
    order = re.search(r'\border_id=(\d{1,18})\b', text)
    stage = re.search(r'\bstage=(buyer_delivery|admin_menu|record_delivery)\b', text)
    summary = (f'D BOT incident {ticket} UTC {datetime.utcnow().isoformat()}'
               + (f' order_id={order[1]}' if order else '')
               + (f' stage={stage[1]}' if stage else ''))
    from app.xui.client import SanaeiNodeApplyUnconfirmed
    if isinstance(node_failure, SanaeiNodeApplyUnconfirmed):
        summary += '\n' + node_failure.diagnostic_summary()
    # The existing database column intentionally stores only compact safe summaries.
    return (summary + '\nDelivery delayed. Check the server log for this timestamp.')[:250]


async def _enqueue(text, factory=None, *, node_failure=None):
    from app.database.session import SessionLocal
    from app.database.models.core import ErrorRetry
    from sqlalchemy import select
    now = datetime.utcnow()
    async with (factory or SessionLocal).begin() as s:
        destination = await _destination_id(s)
        if destination is None:
            return None
        ticket = destination + secrets.token_hex(10)
        if await s.scalar(select(ErrorRetry.id).offset(999).limit(1)):
            _counts['dropped']+=1
            logger.warning('Diagnostic retry capacity reached')
            return None
        s.add(ErrorRetry(id=ticket, summary=_safe_summary(text, ticket, node_failure=node_failure),
                         due=now+timedelta(minutes=2), expires=now+timedelta(days=1)))
    return ticket


async def _forget(ticket, factory=None):
    from sqlalchemy import delete
    from app.database.session import SessionLocal
    from app.database.models.core import ErrorRetry
    async with (factory or SessionLocal).begin() as s:
        await s.execute(delete(ErrorRetry).where(ErrorRetry.id==ticket))


async def retry_errors(bot, factory=None):
    from sqlalchemy import delete, select
    from app.database.session import SessionLocal
    from app.database.models.core import ErrorRetry
    factory = factory or SessionLocal
    token = _delivering.set(True)
    try:
        now = datetime.utcnow()
        async with factory.begin() as s:
            from app.database.models import Setting
            import json
            expired=await s.execute(delete(ErrorRetry).where(ErrorRetry.expires<=now))
            _counts['expired']+=max(0,expired.rowcount)
            if any(_counts.values()):
                await s.merge(Setting(key='error_delivery_metrics',value=json.dumps(_counts)))
            destination = await _destination_id(s)
            if destination is None:
                await s.execute(delete(ErrorRetry))
                return
            batch = list(await s.scalars(select(ErrorRetry).where(ErrorRetry.due<=now)
                                       .order_by(ErrorRetry.due).limit(5).with_for_update(skip_locked=True)))
            for row in batch:
                row.attempts += 1
                row.due = now + timedelta(minutes=min(60, 2**min(6,row.attempts)))
        for row in batch:
            try:
                if len(row.id)!=32 or not row.id.startswith(destination):
                    _counts['last_state']='destination_changed'
                    continue
                status = await asyncio.wait_for(_deliver(row.summary,bot,False,expected_destination=destination),timeout=15)
                _counts['last_state']=status
                if status=='sent':
                    _counts['last_sent']=datetime.utcnow().isoformat()+'Z'
                if status in ('sent','off'):
                    await _forget(row.id, factory)
            except Exception as exc:
                logger.warning('Diagnostic retry delayed (%s)', type(exc).__name__)
    finally:
        _delivering.reset(token)
