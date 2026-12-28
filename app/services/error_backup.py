"""Forward redacted runtime ERROR logs to the configured Telegram destination."""

import asyncio
import contextvars
import hashlib
import json
import logging
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from aiogram import Bot
from aiogram.exceptions import (
    TelegramNetworkError,
    TelegramRetryAfter,
    TelegramServerError,
)
from aiogram.types import BufferedInputFile
from sqlalchemy import delete, func, select, update

from app.database.models.core import ErrorIncident as Incident
from app.database.models.core import ErrorRetry, Setting
from app.services import incident_store as store
from app.services.incident_report import Report, redact

_delivering = contextvars.ContextVar("sending_error_backup", default=False)
_seen = {}
_repeats = {}
_uploaded_id = contextvars.ContextVar("uploaded_error_id", default=None)


@dataclass
class Notice:
    text: str
    reply: int | None = None


_tasks = set()
_counts = dict(dropped=0, expired=0, merged=0, last_sent="", last_state="")


async def _destination_id(session):
    fields = (
        "error_log_mode",
        "error_log_chat_id",
        "error_log_destination",
        "backup_destination",
        "backup_chat_id",
        "backup_channel",
        "backup_last_detected_chat_id",
        "backup_last_detected_chat_type",
    )
    values = dict(
        (await session.execute(select(Setting.key, Setting.value).where(Setting.key.in_(fields)))).all()
    )
    return _routing_key(values)


def _routing_key(values):
    from app.api.admin_web import _effective_backup_chat_id
    from app.services.telegram_target import resolve_telegram_target

    mode = values.get("error_log_mode", "backup")
    if mode == "off":
        return None
    if mode == "separate":
        destination = values.get("error_log_destination", "channel")
        target = resolve_telegram_target(
            destination, values.get("error_log_chat_id", ""), default_bot_chat_id=""
        )
    else:
        destination = values.get("backup_destination") or "channel"
        target = _effective_backup_chat_id(
            destination, values.get("backup_chat_id") or values.get("backup_channel") or "", values
        )
    identity = "|".join((mode, destination, str(target or "")))
    return hashlib.sha256(identity.encode()).hexdigest()[:12]


async def diagnostics(factory):
    async with factory() as session:
        size, due, expires = (
            await session.execute(
                select(func.count(ErrorRetry.id), func.min(ErrorRetry.due), func.min(ErrorRetry.expires))
            )
        ).one()
        oldest = await session.scalar(
            select(func.min(Incident.created)).join(ErrorRetry, Incident.id == ErrorRetry.id)
        )
        oldest = oldest or (expires - timedelta(days=1) if expires else None)
        saved = await session.get(Setting, "error_delivery_metrics")
        stats = json.loads(saved.value) if saved else {}
        return dict(
            pending=size,
            oldest=oldest.isoformat() + "Z" if oldest else None,
            earliest_due=due.isoformat() + "Z" if due else None,
            worker=stats,
            api=dict(_counts),
        )


logger = logging.getLogger(__name__)
_FILENAME = "dbot-error-log.txt"


async def _upload(bot, bot_token, target, destination, payload, caption, filename=_FILENAME):
    if isinstance(bot, Bot):
        # Share the running bot's connection (including its configured proxy),
        # but always use the selected sender. Do not close the borrowed session.
        sender = Bot(token=bot_token, session=bot.session)
        message = await sender.send_document(
            target, BufferedInputFile(payload, filename=filename), caption=caption, request_timeout=10
        )
        return {"ok": True, "message_id": message.message_id}

    # Keep the existing web uploader. Never depend on the shared QR/backup volume
    # to report an error with that very volume.
    from app.api.admin_web import _telegram_send_backup

    with tempfile.TemporaryDirectory(prefix="dbot-log-") as directory:
        path = Path(directory) / filename
        path.write_bytes(payload)
        return await _telegram_send_backup(
            bot_token,
            target,
            str(path),
            destination,
            caption=caption,
            filename=filename,
            content_type="text/plain",
        )


async def _deliver(text, bot, test_backup, *, expected_destination=None):
    from app.api.admin_web import (
        _effective_backup_chat_id,
        _settings_map,
        _telegram_token,
    )
    from app.services.telegram_target import (
        is_private_invite_link,
        resolve_telegram_target,
    )

    values = await _settings_map()
    if expected_destination and _routing_key(values) != expected_destination:
        return "destination_changed"
    mode = "backup" if test_backup else values.get("error_log_mode", "backup")
    if mode == "off":
        return "off"
    if mode == "separate":
        from app.core.config import settings
        from app.services.backup_config import (
            ERROR_LOG_BOT_TOKEN_KEY,
            decrypt_secondary_bot_token,
        )

        destination = values.get("error_log_destination", "channel")
        target = resolve_telegram_target(
            destination, values.get("error_log_chat_id", ""), default_bot_chat_id=""
        )
        bot_token = (
            decrypt_secondary_bot_token(values.get(ERROR_LOG_BOT_TOKEN_KEY, ""))
            if values.get("error_log_sender_mode") == "secondary"
            else settings.BOT_TOKEN
        )
    elif mode == "backup":
        destination = values.get("backup_destination") or "channel"
        target = _effective_backup_chat_id(
            destination, values.get("backup_chat_id") or values.get("backup_channel") or "", values
        )
        bot_token = await _telegram_token(values)
    else:
        return "unconfigured"
    if (
        not target
        or not bot_token
        or is_private_invite_link(target)
        or destination not in {"bot", "group", "channel"}
    ):
        return "unconfigured"

    if isinstance(text, Notice):
        from aiogram.types import ReplyParameters

        sender = Bot(token=bot_token, session=bot.session)
        reply = (
            ReplyParameters(message_id=text.reply, allow_sending_without_reply=True) if text.reply else None
        )
        await sender.send_message(target, text.text, reply_parameters=reply, request_timeout=10)
        return "sent"
    if test_backup:
        caption = "🧪 آزمایش ارسال گزارش خطای D BOT"
        filename = _FILENAME
        payload = redact(text.replace(bot_token, "[REDACTED]")).encode()
    else:
        report = text if isinstance(text, Report) else Report.make(text)
        if report.level > store.policy(values)["level"]:
            return "filtered"
        caption = report.caption()
        filename = report.filename
        payload = report.document().replace(bot_token, "[REDACTED]").encode()
    # A panel test must also work when direct Telegram access is unavailable.
    if (test_backup or not isinstance(bot, Bot)) and values.get(
        "telegram_connection_mode", "direct"
    ) != "direct":
        from app.services.telegram_connection import (
            build_telegram_session,
            prepare_runtime_connection,
        )

        runtime = await prepare_runtime_connection(test_mode=True)
        try:
            session = await build_telegram_session(runtime)
            try:
                sender = Bot(token=bot_token, session=session)
                return await _send_with_retry(
                    sender, bot_token, target, destination, payload, caption, filename
                )
            finally:
                await session.close()
        finally:
            await runtime.close()
    return await _send_with_retry(bot, bot_token, target, destination, payload, caption, filename)


async def _send_with_retry(bot, bot_token, target, destination, payload, caption, filename):
    for attempt in range(3):
        try:
            result = await _upload(bot, bot_token, target, destination, payload, caption, filename)
            if result.get("ok") is True:
                _uploaded_id.set(result.get("message_id"))
                return "sent"
            if not result.get("retryable"):
                return "failed"
            delay = result.get("retry_after")
        except TelegramRetryAfter as exc:
            delay = exc.retry_after
        except (TelegramNetworkError, TelegramServerError, TimeoutError, ConnectionError):
            delay = None
        if attempt == 2 or (delay and delay > 5):
            return "failed"
        await asyncio.sleep(delay or 2**attempt)


async def send_error_log(text, *, bot=None, test_backup=False, node_failure=None, ref=None):
    """Return a safe delivery status. Never echo the Telegram body or credentials."""
    token = _delivering.set(True)
    from app.database.session import SessionLocal

    _uploaded_id.set(None)
    ticket = None
    local = False
    try:
        if not test_backup:
            report = text if isinstance(text, Report) else Report.make(text)
            if ref and re.fullmatch(r"[A-F0-9]{12}", ref):
                report.ref = ref
            try:
                ticket = await asyncio.wait_for(_enqueue(report, node_failure=node_failure), timeout=2)
            except Exception as exc:
                logger.warning("No persistent diagnostic queue (%s)", type(exc).__name__)
                try:
                    local = await asyncio.to_thread(store.spool, report)
                except Exception:
                    logger.warning("No confirmed local diagnostic route")
            if ticket in ("off", "merged", "filtered", "expired"):
                if ticket == "merged":
                    _counts["merged"] += 1
                return ticket
            if local:
                return "queued"
            text = report
        try:
            # Keep the Telegram message ID in this task's context on Python 3.11 as well.
            async with asyncio.timeout(25):
                status = await _deliver(
                    text, bot, test_backup, expected_destination=ticket[:12] if ticket else None
                )
        except Exception as exc:
            logger.warning("Error log delivery failed (%s)", type(exc).__name__)
            status = "failed"
        _counts["last_state"] = status
        if status == "sent":
            _counts["last_sent"] = datetime.utcnow().isoformat() + "Z"
        if ticket:
            try:
                await store.finish(SessionLocal, ticket, status, _uploaded_id.get())
                if status in ("failed", "unconfigured"):
                    async with SessionLocal() as s:
                        if await s.get(ErrorRetry, ticket):
                            return "queued"
            except Exception as exc:
                logger.warning("Diagnostic acknowledgement delayed (%s)", type(exc).__name__)
        if status in ("failed", "unconfigured"):
            _counts["dropped"] += 1
            logger.warning("Error log delivery status: %s", status)
        return status
    except Exception as exc:
        logger.warning("Error report unavailable (%s)", type(exc).__name__)
        return "failed"
    finally:
        _delivering.reset(token)


class ErrorBackupHandler(logging.Handler):
    bot = None

    def __init__(self):
        super().__init__(logging.WARNING)

    def emit(self, record):
        if _delivering.get() or getattr(record, "explicit_error_backup", False):
            return
        if record.levelno < logging.ERROR and not (
            record.name.startswith("app.")
            and record.name != __name__
            and any(
                k in str(record.msg).lower()
                for k in ("failed", "unconfirmed", "unavailable", "timeout", "deferred", "rejected")
            )
        ):
            return
        try:
            loop = asyncio.get_running_loop()
            text = self.format(record)
            from app.services.network_errors import telegram_timeout

            if record.exc_info and telegram_timeout(record.exc_info[1], record.name):
                text = "Telegram timeout | " + text
            # Formatting the timestamp into the identity defeats duplicate suppression.
            identity = (record.name, record.getMessage(), record.exc_text)
            signature = hashlib.sha256(repr(identity).encode()).hexdigest()
            now = time.monotonic()
            if now - _seen.get(signature, -float("inf")) < 30:
                _counts["merged"] += 1
                if len(_repeats) < 2000:
                    if signature not in _repeats:
                        fp = store.fingerprint(Report.make(text))
                        _repeats[signature] = [fp, 0]
                        if len(_repeats) == 1:
                            loop.call_later(30, _schedule_repeat_flush)
                    _repeats[signature][1] += 1
                return
            if len(_tasks) >= 100:
                _counts["dropped"] += 1
                logger.warning("Error log delivery queue full")
                return
            if len(_seen) >= 2000:
                _seen.pop(next(iter(_seen)))
            _seen[signature] = now
            delivery = send_error_log(text, bot=self.bot) if self.bot is not None else send_error_log(text)
            task = loop.create_task(delivery)
            _tasks.add(task)

            def done(finished):
                _tasks.discard(finished)
                if (
                    finished.cancelled()
                    or finished.exception()
                    or finished.result() not in ("sent", "queued", "merged", "filtered")
                ):
                    if _seen.get(signature) == now:
                        _seen.pop(signature, None)

            task.add_done_callback(done)
        except Exception as exc:
            logger.warning("Could not queue error log (%s)", type(exc).__name__)


def install_error_backup(bot=None):
    root = logging.getLogger()
    handler = next((h for h in root.handlers if isinstance(h, ErrorBackupHandler)), None)
    if handler is None:
        handler = ErrorBackupHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(name)s\n%(message)s"))
        root.addHandler(handler)
    if bot is not None:
        handler.bot = bot


def _safe_summary(text, ticket, *, node_failure=None):
    order = re.search(r"\border_id=(\d{1,18})\b", text)
    stage = re.search(r"\bstage=(buyer_delivery|admin_menu|record_delivery)\b", text)
    summary = (
        f"رخداد D BOT {ticket} UTC {datetime.utcnow().isoformat()}"
        + (f" order_id={order[1]}" if order else "")
        + (f" stage={stage[1]}" if stage else "")
    )
    from app.xui.client import SanaeiNodeApplyUnconfirmed

    if isinstance(node_failure, SanaeiNodeApplyUnconfirmed):
        summary += "\n" + node_failure.diagnostic_summary()
    return summary[:250]


async def _enqueue(text, factory=None, *, node_failure=None):
    from app.database.session import SessionLocal

    r = text if isinstance(text, Report) else Report.make(text)
    async with (factory or SessionLocal).begin() as s:
        route = await _destination_id(s)
        if not route:
            return "off"
        return await store.persist(
            s, r, route, await store.read_policy(s), _safe_summary(r.detail, r.ref, node_failure=node_failure)
        )


def _schedule_repeat_flush():
    if _repeats:
        task = asyncio.create_task(_flush_process_repeats())
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)


async def _flush_process_repeats():
    from app.database.session import SessionLocal

    token = _delivering.set(True)
    try:
        async with SessionLocal.begin() as s:
            route = await _destination_id(s)
            if route:
                await _flush_repeats(s, route)
            else:
                _repeats.clear()
    except Exception:
        logger.warning("Diagnostic repeat counts unavailable")
    finally:
        _delivering.reset(token)


async def _flush_repeats(s, route):
    pending = dict(_repeats)
    _repeats.clear()
    for fp, n in pending.values():
        row = await s.scalar(
            select(Incident)
            .where(Incident.id.startswith(route), Incident.fingerprint == fp, Incident.resolved.is_(None))
            .order_by(Incident.updated.desc())
            .limit(1)
            .with_for_update()
        )
        if row:
            row.occurrences += n
            row.updated = datetime.utcnow()


async def retry_errors(bot, factory=None):
    from app.database.session import SessionLocal

    factory = factory or SessionLocal
    token = _delivering.set(True)
    try:
        now = datetime.utcnow()
        async with factory.begin() as s:
            expired = await s.execute(delete(ErrorRetry).where(ErrorRetry.expires <= now))
            _counts["expired"] += max(0, expired.rowcount)
            await s.execute(delete(Incident).where(Incident.expires <= now))
            await s.merge(Setting(key="error_delivery_metrics", value=json.dumps(_counts)))
            route = await _destination_id(s)
            options = await store.read_policy(s)
            if not route:
                await s.execute(delete(ErrorRetry))
                await s.execute(update(Incident).where(Incident.delivery == "pending").values(delivery="off"))
                _repeats.clear()
            else:
                await _flush_repeats(s, route)
        await asyncio.to_thread(store.remember_route, route, options)
        try:
            await store.drain(factory, route, options)
        except Exception as exc:
            logger.warning("Diagnostic local recovery delayed (%s)", type(exc).__name__)
        if not route:
            return
        now = datetime.utcnow()
        async with factory.begin() as s:
            batch = list(
                await s.scalars(
                    select(ErrorRetry)
                    .where(ErrorRetry.due <= now)
                    .order_by(ErrorRetry.due)
                    .limit(5)
                    .with_for_update(skip_locked=True)
                )
            )
            for row in batch:
                row.attempts += 1
                row.due = now + timedelta(minutes=min(60, 2 ** min(6, row.attempts)))
        for row in batch:
            try:
                if len(row.id) != 32 or not row.id.startswith(route):
                    _counts["last_state"] = "destination_changed"
                    continue
                async with factory() as s:
                    r = await store.load_report(s, row.id)
                # Build 43 only persisted a short summary. Never invent missing context.
                if not r:
                    r = Report.make("خلاصه نسخه قبلی، برای جزئیات به لاگ سرور مراجعه کنید.\n" + row.summary)
                _uploaded_id.set(None)
                async with asyncio.timeout(15):
                    status = await _deliver(r, bot, False, expected_destination=route)
                _counts["last_state"] = status
                if status == "sent":
                    _counts["last_sent"] = datetime.utcnow().isoformat() + "Z"
                await store.finish(factory, row.id, status, _uploaded_id.get())
            except Exception as exc:
                logger.warning("Diagnostic retry delayed (%s)", type(exc).__name__)
    finally:
        _delivering.reset(token)
