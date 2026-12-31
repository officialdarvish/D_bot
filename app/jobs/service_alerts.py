from __future__ import annotations

import asyncio
import logging
import weakref
from datetime import datetime, timedelta

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select, or_, and_

from app.database.session import SessionLocal
from app.database.transaction_retry import is_deadlock
from app.database.models import (
    ClientService,
    User,
    Server,
    TestAccountUsage,
)
from app.services.panel_snapshot import verified_panel_snapshot
from app.services.reseller_service import drop_inactive_reservation
from app.services.service_grace import (
    SERVICE_RENEWAL_GRACE, AUTO_PURGE_DISABLED_REASONS,
    is_auto_purge_service,
    local_terminal_reason,
    mark_service_active,
    mark_service_disabled,
)

logger = logging.getLogger(__name__)

GB = 1024 ** 3
MB = 1024 ** 2
DISABLED_PURGE_AFTER = SERVICE_RENEWAL_GRACE
DISABLED_NOTIFY_INTERVAL = timedelta(hours=24)
DISABLED_NOTIFY_WINDOW = DISABLED_PURGE_AFTER

# A date reminder can be sent between remote scans, but only from a recent
# authoritative positive sample with matching owner/identity/date. Not used
# for deletion, suspension, or any accounting operation.
EXPIRY_SAMPLE_MAX_AGE = timedelta(minutes=35)
_expiry_samples = {}
_alert_locks = weakref.WeakKeyDictionary()

def _alert_lock():
    return _alert_locks.setdefault(asyncio.get_running_loop(), asyncio.Lock())

def _expiry_identity(svc):
    return (svc.user_id, svc.server_id, svc.xui_email, svc.client_username, svc.xui_uuid, svc.expires_at)



def gb(b):
    return b / GB if b else 0


def _is_tombstone(svc: ClientService | None) -> bool:
    if not svc:
        return True
    name = (svc.client_username or '')
    return name.startswith('deleted_')


def _disable_reason(svc: ClientService, now: datetime) -> str | None:
    return local_terminal_reason(svc, now)


def _reason_fa(reason: str | None) -> str:
    if reason == 'expired':
        return 'پایان تاریخ سرویس'
    if reason == 'volume':
        return 'اتمام حجم سرویس'
    return 'غیرفعال شدن سرویس'


async def _is_test_service(session, svc: ClientService | None) -> bool:
    if not svc or not getattr(svc, 'id', None):
        return False
    if str(getattr(svc, 'client_username', '') or '').lower().startswith('test_') or str(getattr(svc, 'xui_email', '') or '').lower().startswith('test_'):
        return True
    row = (await session.execute(
        select(TestAccountUsage.id)
        .where(TestAccountUsage.service_id == svc.id)
        .limit(1)
    )).scalar_one_or_none()
    return row is not None


def _renew_keyboard(svc: ClientService) -> InlineKeyboardMarkup:
    if getattr(svc, 'reseller_id', None):
        return InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text='🔁 تمدید سرویس نمایندگی', callback_data=f'reseller:renew:{svc.id}')],
            [InlineKeyboardButton(text='👥 یوزرهای نمایندگی', callback_data='reseller:users')],
            [InlineKeyboardButton(text='🏠 خانه', callback_data='home:main')],
        ])
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔁 تمدید سرویس', callback_data=f'svc:renew_menu:{svc.id}')],
        [InlineKeyboardButton(text='📦 کانفیگ‌های من', callback_data='menu:my_services')],
        [InlineKeyboardButton(text='🏠 خانه', callback_data='home:main')],
    ])


async def _notify_disabled_service(bot, session, svc: ClientService, now: datetime) -> None:
    if await _is_test_service(session, svc):
        return
    user = await session.get(User, svc.user_id)
    if not user:
        return
    disabled_at = getattr(svc, 'disabled_at', None) or now
    delete_at = disabled_at + DISABLED_PURGE_AFTER
    hours_left = max(int((delete_at - now).total_seconds() // 3600), 0)
    reason = getattr(svc, 'disabled_reason', None) or _disable_reason(svc, now)
    username = svc.client_username or svc.xui_email or f'#{svc.id}'
    used_gb = gb(svc.used_bytes or 0)
    total_gb = gb(svc.total_bytes or 0)
    remain_gb = max(total_gb - used_gb, 0)
    owner_line = 'این یوزر مربوط به بخش نمایندگی شماست.' if getattr(svc, 'reseller_id', None) else 'این کانفیگ مربوط به خرید عمومی شماست.'
    text = (
        '⚠️ سرویس شما غیرفعال شده است\n\n'
        f'👤 کانفیگ: {username}\n'
        f'📌 علت: {_reason_fa(reason)}\n'
        f'📊 مصرف‌شده: {used_gb:.2f} گیگ از {total_gb:.2f} گیگ\n'
        f'⏳ باقی‌مانده: {remain_gb:.2f} گیگ\n'
        f'📅 تاریخ انقضا: {svc.expires_at.strftime("%Y-%m-%d") if svc.expires_at else "نامحدود"}\n\n'
        f'{owner_line}\n'
        'برای جلوگیری از حذف کامل، سرویس را تمدید کنید.\n'
        'در صورتی که تمایل به تمدید سرویس خود ندارید، لطفاً از قسمت «کانفیگ‌های من» آن را حذف کنید.\n'
        f'در صورت تمدید نشدن، پس از حدود {hours_left} ساعت، در اولین پاک‌سازی دوره‌ای از ربات و پنل حذف می‌شود.'
    )
    try:
        await bot.send_message(user.telegram_id, text, reply_markup=_renew_keyboard(svc))
        svc.disabled_last_notified_at = now
        svc.disabled_notify_count = int(getattr(svc, 'disabled_notify_count', 0) or 0) + 1
    except Exception as exc:
        logger.warning('Disabled service notification failed service_id=%s user_id=%s: %s', svc.id, user.id, exc)


def _service_scope(session):
    service_id = session.info.get('alert_service_id')
    return ClientService.id == service_id if service_id is not None else True


async def _backfill_disabled_tracking(session, now: datetime) -> list[ClientService]:
    # Older versions and panel-sync paths may have already set is_active=False
    # without storing the 72-hour renewal window. Backfill it safely: known
    # expirations use expires_at; quota/manual panel states start at this scan.
    rows = (await session.execute(
        select(ClientService)
        .where(ClientService.hidden_from_owner.is_(False))
        .where(_service_scope(session))
        .where(ClientService.is_active == False)
        .where(ClientService.disabled_at == None)
        .where(or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')))
        .order_by(ClientService.id.asc())
        .limit(200)
    )).scalars().all()
    for svc in rows:
        if await verified_panel_snapshot(session, svc) is None or svc.is_active:
            continue
        mark_service_disabled(
            svc,
            now,
            reason=_disable_reason(svc, now) or svc.disabled_reason or 'disabled_on_panel',
        )
        svc.disabled_notify_count = 0
        svc.disabled_last_notified_at = None
        if getattr(svc, 'reseller_id', None):
            await drop_inactive_reservation(session, svc)
    if rows:
        await session.flush()
    return rows


async def _mark_newly_disabled_services(session, now: datetime) -> list[ClientService]:
    # The local record identifies candidates only; remote verification is mandatory.
    candidates = (await session.execute(
        select(ClientService)
        .where(ClientService.hidden_from_owner.is_(False))
        .where(_service_scope(session))
        .where(ClientService.is_active == True)
        .where(or_(ClientService.disabled_at.is_(None), ClientService.disabled_at == None))
        .where(or_(
            and_(ClientService.expires_at != None, ClientService.expires_at <= now),
            and_(ClientService.total_bytes > 0, ClientService.used_bytes >= ClientService.total_bytes),
        ))
        .order_by(ClientService.id.asc())
        .limit(200)
    )).scalars().all()
    marked: list[ClientService] = []
    for svc in candidates:
        if await verified_panel_snapshot(session, svc) is None or svc.is_active:
            continue
        reason = _disable_reason(svc, now)
        if not reason:
            continue
        mark_service_disabled(svc, now, reason=reason)
        svc.disabled_notify_count = 0
        svc.disabled_last_notified_at = None
        if getattr(svc, 'reseller_id', None):
            await drop_inactive_reservation(session, svc)
        marked.append(svc)
    if marked:
        await session.flush()
    return marked


async def _process_disabled_services(bot, session, now: datetime) -> None:
    disabled = (await session.execute(
        select(ClientService)
        .where(ClientService.hidden_from_owner.is_(False))
        .where(_service_scope(session))
        .where(ClientService.is_active == False)
        .where(ClientService.disabled_at != None)
        .where(or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')))
        .order_by(ClientService.disabled_at.asc(), ClientService.id.asc())
        .limit(300)
    )).scalars().all()

    for svc in disabled:
        if await verified_panel_snapshot(session, svc) is None or svc.is_active:
            continue
        disabled_at = svc.disabled_at or now
        age = now - disabled_at
        is_test_service = await _is_test_service(session, svc)

        # A manual/user panel disable is not an expiry event. Keep it visible
        # and manageable; only ended or missing services use the 72-hour purge.
        if not is_auto_purge_service(svc, now):
            continue

        if is_test_service:
            # Test accounts must never receive disabled/expiry reminders.
            # The dedicated cleanup worker removes them at a due scan after six hours and
            # persists panel retries independently from this notification job.
            continue

        if age >= DISABLED_PURGE_AFTER:
            # A dedicated cleanup queue removes the local row at/after the deadline
            # and retries panel deletion even when the panel is temporarily
            # unreachable. Do not send more reminders after the grace period.
            continue

        last = getattr(svc, 'disabled_last_notified_at', None)
        should_notify = age <= DISABLED_NOTIFY_WINDOW and (last is None or (now - last) >= DISABLED_NOTIFY_INTERVAL)
        if should_notify:
            await _notify_disabled_service(bot, session, svc, now)
            await session.flush()


async def _send_regular_pre_expiry_alerts(bot, session, now: datetime) -> None:
    # Do not prefilter by cached quota/expiry: manual panel edits may move
    # either boundary in both directions. Every active service is verified.
    q = (select(ClientService)
         .where(ClientService.hidden_from_owner.is_(False), ClientService.is_active.is_(True))
         .where(_service_scope(session))
         .where(or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')))
         .order_by(ClientService.id.asc()))
    services = (await session.execute(q)).scalars().all()
    for svc in services:
        if await verified_panel_snapshot(session, svc) is not True or not svc.is_active:
            continue
        if await _is_test_service(session, svc):
            continue
        user = await session.get(User, svc.user_id)
        if not user:
            continue
        remain = max((svc.total_bytes or 0) - (svc.used_bytes or 0), 0)
        kb = _renew_keyboard(svc)
        try:
            if svc.total_bytes and remain <= GB and not getattr(svc, 'notify_1gb_sent', False):
                await bot.send_message(user.telegram_id, f'⚠️ اشتراک شما با یوزرنیم {svc.client_username} 1 گیگابایت یا کمتر حجم دارد. برای ادامه استفاده سرویس را تمدید کنید.', reply_markup=kb)
                setattr(svc, 'notify_1gb_sent', True)
            if svc.total_bytes and remain <= 500 * MB and not getattr(svc, 'notify_500mb_sent', False):
                await bot.send_message(user.telegram_id, f'⚠️ حجم باقی‌مانده سرویس {svc.client_username} به 500 مگابایت یا کمتر رسیده است. برای ادامه استفاده سرویس را تمدید کنید.', reply_markup=kb)
                svc.notify_500mb_sent = True
            if svc.total_bytes and remain <= 100 * MB and not getattr(svc, 'notify_100mb_sent', False):
                await bot.send_message(user.telegram_id, f'⚠️ حجم اشتراک شما با یوزرنیم {svc.client_username} 100 مگابایت یا کمتر مانده است. برای ادامه استفاده سرویس را تمدید کنید.', reply_markup=kb)
                setattr(svc, 'notify_100mb_sent', True)
            await _send_date_alerts(bot, svc, user, now, kb)
        except Exception as exc:
            logger.warning('Regular service alert failed service_id=%s: %s', svc.id, exc)


async def _send_date_alerts(bot, svc, user, now, kb, *, cached=False):
    if not svc.expires_at:
        return
    delta = svc.expires_at - now
    checks = [
        ('notify_24h_sent', timedelta(hours=24), 'کمتر از 24 ساعت'),
        ('notify_2h_sent', timedelta(hours=2), 'کمتر از 2 ساعت'),
        ('notify_20m_sent', timedelta(minutes=20), 'کمتر از 20 دقیقه'),
    ]
    for attr, limit, label in checks:
        if timedelta(0) < delta <= limit and not getattr(svc, attr, False):
            prefix = 'طبق آخرین تاریخ تأییدشده، ' if cached else ''
            await bot.send_message(user.telegram_id, f'⏰ {prefix}از زمان سرویس {svc.client_username} {label} باقی مانده است.', reply_markup=kb)
            setattr(svc, attr, True)


async def scan_cached_expiry_alerts(bot):
    """Database-only reminders between API scans; never verify or mutate remote state."""
    for service_id in list(_expiry_samples):
        # Do not let a long remote scan block all time-sensitive reminders.
        # Serialize just one service at a time to avoid double-sending flags.
        async with _alert_lock():
            record = _expiry_samples.get(service_id)
            if record is None:
                continue
            sample_time, identity = record
            now = datetime.utcnow()
            if now - sample_time > EXPIRY_SAMPLE_MAX_AGE:
                _expiry_samples.pop(service_id, None)
                continue
            expiry = identity[-1]
            if not expiry or not timedelta(0) < expiry - now <= timedelta(hours=24):
                continue
            async with SessionLocal() as session:
                try:
                    svc = await session.get(ClientService, service_id)
                    if (not svc or not svc.is_active or svc.hidden_from_owner or _is_tombstone(svc)
                            or _expiry_identity(svc) != identity):
                        _expiry_samples.pop(service_id, None)
                        continue
                    if await _is_test_service(session, svc):
                        continue
                    user = await session.get(User, svc.user_id)
                    if user:
                        await _send_date_alerts(bot, svc, user, now, _renew_keyboard(svc), cached=True)
                        await session.commit()
                except Exception:
                    await session.rollback()
                    logger.exception('Cached date reminder failed service_id=%s', service_id)


async def scan_service_alerts(bot):
    await _scan_service_alerts(bot)


async def _scan_service_alerts(bot):
    now = datetime.utcnow()
    async with SessionLocal() as session:
        ids = list((await session.execute(select(ClientService.id)
            .where(ClientService.hidden_from_owner.is_(False))
            # Known terminated services have an independent eight-hour cleanup
            # scan. Detect new endings here, but do not repeatedly query ended
            # accounts during the regular half-hour status scan.
            .where(or_(ClientService.is_active.is_(True), ClientService.disabled_at.is_(None),
                       ClientService.disabled_reason.is_(None),
                       ~ClientService.disabled_reason.in_(AUTO_PURGE_DISABLED_REASONS)))
            .where(or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')))
            .order_by(ClientService.reseller_id.asc(), ClientService.id.asc()))).scalars().all())
    panel_cache, failed_servers = {}, set()
    for previous in set(_expiry_samples) - set(ids):
        _expiry_samples.pop(previous, None)
    for service_id in ids:
        async with _alert_lock(), SessionLocal() as session:
            now = datetime.utcnow()
            session.info.update(alert_scan=True, alert_service_id=service_id,
                                alert_xui_panels=panel_cache, snapshot_failed_servers=failed_servers)
            try:
                await _send_regular_pre_expiry_alerts(bot, session, now)
                await _mark_newly_disabled_services(session, now)
                await _backfill_disabled_tracking(session, now)
                await _process_disabled_services(bot, session, now)
                # Record only a successfully committed, verified active sample;
                # a failed scan must not keep an older sample eligible.
                sample = None
                if session.info.get('verified_panel_snapshots', {}).get(service_id) is True:
                    svc = await session.get(ClientService, service_id)
                    if svc and svc.is_active and svc.expires_at and not svc.hidden_from_owner:
                        sample = (session.info.get('snapshot_observed_at') or now, _expiry_identity(svc))
                await session.commit()
                if sample:
                    _expiry_samples[service_id] = sample
                else:
                    _expiry_samples.pop(service_id, None)
            except Exception as exc:
                _expiry_samples.pop(service_id, None)
                await session.rollback()
                # Telegram sends are not replayed in a DB retry loop. A failed
                # service is reconsidered on the next scheduled alert scan.
                if is_deadlock(exc):
                    logger.warning('Service alert deferred after deadlock service_id=%s', service_id)
                else:
                    logger.exception('Service alert failed service_id=%s', service_id)
