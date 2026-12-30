"""Release failed conversion claims only after reconciling both panels."""
import asyncio
import logging
from datetime import datetime, timedelta
from sqlalchemy import or_
from sqlalchemy import select, update
from app.database.models import ClientService, Plan, Server, ServiceConversion, MiniAppOperation, ServiceDeletionTask, User
from app.services.conversion_provider import _status_matches, set_enabled
from app.services.pasarguard_service import PasarGuardService
from app.services.xui_service import XuiService
from app.services.plan_conversion import parse_panel_expiry
from app.services.usage_counters import account_counters, counter
from app.services.service_deletion_audit import build_service_deletion_snapshot
from app.jobs.service_cleanup import enqueue_service_deletion

logger = logging.getLogger(__name__)


def node_review(item):
    return "3x-ui node application unconfirmed" in str(item.error or "").lower()


REVIEW = ('needs_review', 'failed', 'error', 'review_archived')
READY = 'retry_ready'


# Every new attempt writes its start timestamp and stage before any remote
# mutation. The active path bounds each mutation to 180 seconds, so the
# 15-minute window leaves ample room for an in-flight attempt to finish.
CLAIM_MAX_AGE = timedelta(minutes=15)
PANEL_MUTATION_TIMEOUT = 180
INTERRUPTED = 'conversion_interrupted'
_STAGE_PREFIXES = ('disable_source', 'create_target', 'save_conversion')
DELIVERY_CLAIM = '\nmanual_delivery=claimed'
DELIVERY_SENT = '\nmanual_delivery=sent'
DELIVERY_UNKNOWN = '\nmanual_delivery=uncertain'


def interrupted_review(item):
    return INTERRUPTED in str(item.error or '')


def requires_manual_verification(item):
    return node_review(item) or interrupted_review(item)


def existing_target_review(item):
    detail = str(item.error or '')
    return requires_manual_verification(item) and detail.startswith(
        ('stage=create_target:', 'stage=save_conversion:', 'stage=unknown:'))


async def mark_conversion_stage(ident, sessions, stage):
    """Persist the stage before its side effect, and never write after losing a claim."""
    if stage not in _STAGE_PREFIXES:
        raise ValueError('Invalid conversion stage')
    async with sessions() as session:
        claimed = await session.execute(update(ServiceConversion).where(
            ServiceConversion.id == ident, ServiceConversion.status == 'reserved'
        ).values(error=f'stage={stage}: processing'))
        if claimed.rowcount != 1:
            raise RuntimeError('Conversion reservation is no longer active.')
        await session.commit()


async def sweep_abandoned_conversions(sessions=None, *, source_id=None, ident=None, now=None):
    """Promote expired claims to manual review; never touch either panel.

    An in-flight worker is not actionable before its generous lease expires.
    CAS and row locks also protect a concurrent successful conversion.
    Legacy reservations did not persist stages; mark them unknown, not absent.
    """
    if sessions is None:
        from app.database.session import SessionLocal
        sessions = SessionLocal
    cutoff = (now or datetime.utcnow()) - CLAIM_MAX_AGE
    changed = 0
    async with sessions() as session:
        conditions = [ServiceConversion.status.in_(('reserved', 'retry_check')),
                      ServiceConversion.created_at <= cutoff]
        if source_id is not None:
            conditions.append(ServiceConversion.source_service_id == source_id)
        if ident is not None:
            conditions.append(ServiceConversion.id == ident)
        rows = (await session.scalars(select(ServiceConversion).where(*conditions)
            .order_by(ServiceConversion.created_at.asc()).limit(100)
            .with_for_update(skip_locked=True))).all()
        for row in rows:
            detail = str(row.error or '')
            stage = next((name for name in _STAGE_PREFIXES if detail.startswith(f'stage={name}:')), 'unknown')
            result = await session.execute(update(ServiceConversion).where(
                ServiceConversion.id == row.id, ServiceConversion.status == row.status,
                ServiceConversion.created_at == row.created_at,
            ).values(status='needs_review', error=f'stage={stage}: {INTERRUPTED}; verify the source and destination manually before deciding.'))
            changed += int(result.rowcount or 0)
        await session.commit()
    if changed:
        logger.warning('Interrupted conversion claims moved to manual review: %s', changed)
    return changed


async def destination_absent(server, username):
    # The adapter's own verified missing contract must succeed. A routing 404,
    # invalid payload or unavailable panel is not proof of absence.
    if server.server_type in {'pasarguard', 'nx', 'rebecca'}:
        return await PasarGuardService().get_user(server, username) is None
    if server.server_type == 'xui':
        return not await XuiService().client_username_exists(server, username)
    raise ValueError('نوع پنل مقصد برای آزادسازی درخواست پشتیبانی نمی‌شود.')


async def source_state(server, username, *, strict=False):
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        return await PasarGuardService().get_user(server, username)
    if server.server_type == 'xui':
        return await XuiService().find_client_any(server, username, exhaustive=not strict)
    raise ValueError('نوع پنل مبدأ برای آزادسازی درخواست پشتیبانی نمی‌شود.')


async def release_failed(ident, sessions, *, nodes_verified=False):
    """Transactional claim lock survives concurrent admins and rolls back on crash.

    No quota/expiry changes and no target deletion. A disabled source is restored
    only after a strict absence check. The unique row is reused by the next try.
    """
    await sweep_abandoned_conversions(sessions, ident=ident)
    try:
        async with asyncio.timeout(45):
            async with sessions() as session:
                async with session.begin():
                    locked = await session.execute(update(ServiceConversion).where(
                        ServiceConversion.id == ident, ServiceConversion.status.in_(REVIEW)
                    ).values(status='retry_check'))
                    if locked.rowcount != 1:
                        item = await session.get(ServiceConversion, ident)
                        if item and item.status == READY: return
                        raise ValueError('وضعیت درخواست تغییر کرده است؛ فهرست را بروزرسانی کنید.')
                    item = await session.get(ServiceConversion, ident)
                    if requires_manual_verification(item) and not nodes_verified:
                        raise ValueError('ابتدا نبود مقصد و وضعیت مبدأ را روی تمام نودهای مربوط بررسی و تأیید کنید.')
                    source = await session.get(ClientService, item.source_service_id)
                    plan = await session.get(Plan, item.target_plan_id)
                    if (item.target_service_id or not source or source.hidden_from_owner
                            or source.user_id != item.user_id or source.reseller_id is not None
                            or source.disabled_reason == 'converted'
                            or (not source.is_active and not (requires_manual_verification(item) and nodes_verified
                                and source.disabled_reason in ('panel', 'disabled_on_panel')))):
                        raise ValueError('ثبت یا تکمیل مقصد محتمل است؛ درخواست آزاد نشد. ابتدا کانفیگ‌های مبدأ و مقصد را بررسی کنید.')
                    src = await session.get(Server, source.server_id)
                    dst = await session.get(Server, plan.server_id) if plan and plan.server_id else None
                    name = source.xui_email or source.client_username
                    if not src or not dst or not name:
                        raise ValueError('اطلاعات سرور مبدأ یا مقصد ناقص است؛ درخواست آزاد نشد.')
                    target_name = f'cv{source.id}_{item.target_plan_id}'
                    if not await destination_absent(dst, target_name):
                        raise ValueError('کانفیگ مقصد در پنل وجود دارد؛ برای جلوگیری از اعتبار تکراری درخواست آزاد نشد. ابتدا مقصد را بررسی کنید.')
                    from app.services.service_grace import local_terminal_reason, mark_service_active
                    if local_terminal_reason(source):
                        raise ValueError('مبدأ منقضی یا بدون حجم است؛ درخواست آزاد نشد.')
                    found = await source_state(src, name, strict=True)
                    reported_name = ((found.get('client') or {}).get('email') if src.server_type == 'xui' else found.get('username')) if isinstance(found, dict) else None
                    if (reported_name is not None or interrupted_review(item)) and not exact_source_name(src.server_type, found, name):
                        raise ValueError('شناسه دقیق مبدأ تأیید نشد؛ درخواست آزاد نشد.')
                    if not _status_matches(src.server_type, found, True):
                        if not _status_matches(src.server_type, found, False):
                            raise ValueError('وضعیت مبدأ فعال یا غیرفعال تأیید نشده است؛ درخواست آزاد نشد.')
                        await set_enabled(src, name, True)
                    # Check again after restoring the source. Do not unlock if
                    # a previously delayed target write has become visible.
                    if not await destination_absent(dst, target_name):
                        raise ValueError('مقصد در بررسی دوباره موجود است؛ درخواست برای رسیدگی مدیر نگه داشته شد.')
                    if not source.is_active:
                        mark_service_active(source)
                    item.status = READY
                    # Old drafts/queued confirmations must not consume a newly
                    # released claim. A new preview/key is always required.
                    ops = (await session.scalars(select(MiniAppOperation).where(
                        MiniAppOperation.user_id == item.user_id,
                        MiniAppOperation.kind == 'public_convert',
                        MiniAppOperation.status.in_(('draft', 'queued'))))).all()
                    for op in ops:
                        if (op.payload or {}).get('service_id') == source.id:
                            op.status = 'failed'
                            op.result = {'retryable': True, 'message': 'درخواست قبلی آزاد شد؛ یک پیش‌نمایش جدید دریافت کنید.'}
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('بررسی قطعی پنل‌ها کامل نشد؛ درخواست آزاد نشد. اتصال پنل‌ها را بررسی و دوباره تلاش کنید.') from exc


def claim_message(item):
    if item.status == 'completed':
        return f'تبدیل درخواست #{item.id} قبلاً تکمیل شده است؛ کانفیگ جدید را در کانفیگ‌های من ببینید.'
    if item.status in ('reserved', 'retry_check'):
        return f'درخواست #{item.id} در حال انجام یا بررسی است؛ کمی بعد دوباره بررسی کنید.'
    return f'درخواست خطادار #{item.id} هنوز آزاد نشده است؛ مدیر باید از «بررسی مجدد درخواست‌های تغییر تعرفه» دکمه حذف و آزادسازی را بزند.'


async def ensure_available(sid, sessions):
    await sweep_abandoned_conversions(sessions, source_id=sid)
    async with sessions() as session:
        item = await session.scalar(select(ServiceConversion).where(ServiceConversion.source_service_id == sid))
    # Archive meant delete in the previous UI. Reconcile those legacy entries
    # on the user's next explicit attempt, rather than preserving a hidden lock.
    if item and item.status == 'review_archived':
        await release_failed(item.id, sessions)
        return
    if item and item.status != READY:
        raise ValueError(claim_message(item))


def exact_source_name(kind, found, name):
    if not isinstance(found, dict):
        return False
    value = (found.get('client') or {}).get('email') if kind == 'xui' else found.get('username')
    return value == name


async def _verified_target(server, plan, name, item, found):
    """Require exact existing master row; the admin separately verifies all nodes."""
    record = (found or {}).get('client') or {}
    if not _status_matches('xui', found, True) or record.get('email') != name:
        raise ValueError('کانفیگ مقصد با نام دقیق و وضعیت فعال تأیید نشد.')
    expiry = parse_panel_expiry(record.get('expiryTime'))
    try:
        quota = counter(record['totalGB'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('حجم مقصد در پاسخ پنل مشخص نیست.') from None
    if quota is None or quota != int(item.target_total_bytes) or not expiry or abs((expiry-item.expires_at).total_seconds()) > 1:
        raise ValueError('حجم یا انقضای مقصد با درخواست رزروشده تطابق ندارد.')
    xui = XuiService()
    expected = set(xui._configured_inbound_ids(server, plan))
    try:
        actual = {int(n) for n in found.get('inbound_ids', [])}
    except (ValueError, TypeError):
        raise ValueError('اینباندهای مقصد قابل تأیید نیستند.') from None
    if not expected or actual != expected:
        raise ValueError('اینباندهای مقصد با تعرفه مطابقت ندارد یا مشخص نیست.')
    traffic = await xui.query_client(server, name)
    if not isinstance(traffic, dict):
        raise ValueError('مصرف فعلی مقصد مشخص نیست.')
    if not traffic.get('usage_known', True):
        used = None
    elif 'usedTraffic' in traffic or 'used_traffic' in traffic:
        used = counter(traffic.get('usedTraffic', traffic.get('used_traffic')))
    else:
        up, down = counter(traffic.get('up')), counter(traffic.get('down'))
        used = counter(up + down) if up is not None and down is not None else None
    if used is None:
        raise ValueError('مصرف فعلی مقصد مشخص نیست.')
    if not 0 <= used < quota:
        raise ValueError('مصرف مقصد نامعتبر است یا حجم آن پایان یافته است.')
    sub_id = record.get('subId') or record.get('sub_id')
    link = xui.build_subscription_link(server, sub_id, name) if sub_id else None
    if not link:
        raise ValueError('لینک اشتراک موجود مقصد تأیید نشد.')
    return quota, used, sorted(actual), link, xui._safe_uuid(record.get('id'))


def conversion_operation_matches(item, op):
    """Match the original request, not simply a user's latest unrelated action."""
    payload = op.payload or {}
    quote = payload.get('quote') or {}
    if not isinstance(quote, dict):
        return False
    try:
        return (op.user_id == item.user_id
            and payload.get('service_id') == item.source_service_id
            and int(quote['source_id']) == item.source_service_id
            and int(quote['target_plan_id']) == item.target_plan_id
            and int(quote['source_rate']) == item.source_rate_irt
            and int(quote['dest_rate']) == item.target_rate_irt
            and abs(int(quote['source_remaining_bytes'])-item.source_remaining_bytes) <= 1024**2
            and item.expires_at is not None
            and quote['expires_at'] == item.expires_at.isoformat())
    except (KeyError, TypeError, ValueError):
        return False


async def conversion_operation_result(session, op):
    """Recover a crashed Mini App response from the durable conversion claim.

    None means the matching claim is active and the operation must stay held.
    No remote panel writes take place here.
    """
    payload = op.payload or {}
    claim = await session.scalar(select(ServiceConversion).where(
        ServiceConversion.source_service_id == payload.get('service_id'),
        ServiceConversion.user_id == op.user_id))
    if claim and claim.status in ('reserved', 'retry_check'):
        return None
    if claim and claim.status == 'completed' and conversion_operation_matches(claim, op):
        svc = await session.get(ClientService, claim.target_service_id) if claim.target_service_id else None
        if svc and svc.user_id == op.user_id and not svc.hidden_from_owner and svc.reseller_id is None:
            return 'done', {'service_id': svc.id, 'message': 'تبدیل تعرفه انجام شد؛ کانفیگ جدید آماده است.'}
    if claim and claim.status not in (READY, 'completed'):
        return 'failed', {'retryable':False, 'message':claim_message(claim)}
    return 'failed', {'retryable':False,
        'message':'عملیات قطع شده است؛ وضعیت کانفیگ را قبل از درخواست جدید بررسی کنید.'}


async def _verified_account_target(server, plan, name, item, found):
    """Check exact target user identity, entitlement, routing and known usage."""
    if not exact_source_name(server.server_type, found, name) or not _status_matches(server.server_type, found, True):
        raise ValueError('کانفیگ مقصد با نام دقیق و وضعیت فعال تأیید نشد.')
    used, quota = account_counters(found)
    expiry = parse_panel_expiry(found.get('expire'))
    if quota != item.target_total_bytes or not expiry or abs((expiry-item.expires_at).total_seconds()) > 1:
        raise ValueError('حجم یا انقضای مقصد با درخواست رزروشده تطابق ندارد.')
    if used is None or not 0 <= used < quota:
        raise ValueError('مصرف فعلی مقصد معتبر نیست.')
    if server.server_type == 'rebecca':
        from app.services.rebecca_service import service_id
        expected = {service_id(server, plan.inbound_ids)}
    elif server.server_type == 'nx':
        expected = set(PasarGuardService._clean_ids(plan.inbound_ids or (server.meta or {}).get('inbound_ids')))
    else:
        expected = set(PasarGuardService._effective_group_ids(server, plan))
    actual = set(PasarGuardService._clean_ids(found.get('inbound_ids') or found.get('group_ids')))
    if not expected or actual != expected:
        raise ValueError('گروه‌ها یا قالب‌های مقصد با تعرفه تطابق ندارد.')
    link = PasarGuardService().resolve_subscription_link(server, found)
    if not link:
        raise ValueError('لینک اشتراک موجود مقصد تأیید نشد.')
    return quota, used, sorted(actual), link, str(found.get('uuid') or found.get('id') or '')


async def complete_existing_sanaei(ident, sessions, *, nodes_verified=False):
    """Admin-attested node/panel check plus fresh reads; no remote create/update.
    Only book the already provisioned service and queue normal source cleanup.
    """
    if not nodes_verified:
        raise ValueError('تطبیق دستی همه نودهای مربوط الزامی است.')
    await sweep_abandoned_conversions(sessions, ident=ident)
    try:
        async with asyncio.timeout(45):
            async with sessions() as session:
                async with session.begin():
                    locked = await session.execute(update(ServiceConversion).where(
                        ServiceConversion.id == ident, ServiceConversion.status.in_(REVIEW)
                    ).values(status='retry_check'))
                    if locked.rowcount != 1:
                        item = await session.get(ServiceConversion, ident)
                        if item and item.status == 'completed' and item.target_service_id:
                            return item.target_service_id
                        raise ValueError('وضعیت درخواست تغییر کرده است.')
                    item = await session.get(ServiceConversion, ident)
                    if (not existing_target_review(item)
                            or item.target_service_id or not item.expires_at
                            or item.expires_at <= datetime.utcnow() or item.target_total_bytes <= 0):
                        raise ValueError('این درخواست برای ثبت مقصد موجود قابل تأیید نیست.')
                    source = await session.get(ClientService, item.source_service_id)
                    plan = await session.get(Plan, item.target_plan_id)
                    if (not source or source.user_id != item.user_id or source.reseller_id is not None
                            or source.hidden_from_owner or source.disabled_reason == 'converted' or not plan
                            or not plan.is_active or not plan.category_id or plan.is_unlimited):
                        raise ValueError('مالکیت یا وضعیت مبدأ یا تعرفه مقصد قابل تأیید نیست.')
                    src = await session.get(Server, source.server_id)
                    dst = await session.get(Server, plan.server_id)
                    if not src or not dst or dst.server_type not in {'xui', 'pasarguard', 'nx', 'rebecca'}:
                        raise ValueError('پنل مقصد برای ثبت دستی پشتیبانی نمی‌شود.')
                    name = f'cv{source.id}_{item.target_plan_id}'
                    source_name = source.xui_email or source.client_username
                    if not source_name or (src.id == dst.id and source_name.casefold() == name.casefold()):
                        raise ValueError('شناسه مبدأ معتبر نیست.')
                    pending = await session.scalar(select(ServiceDeletionTask.id).where(
                        ServiceDeletionTask.source_service_id == source.id,
                        ServiceDeletionTask.status.in_(('pending', 'retry', 'processing'))).limit(1))
                    if pending:
                        raise ValueError('حذف مبدأ قبلاً در صف قرار گرفته است؛ ابتدا وضعیت آن را بررسی کنید.')
                    duplicate = await session.scalar(select(ClientService.id).where(
                        ClientService.server_id == dst.id,
                        or_(ClientService.client_username == name, ClientService.xui_email == name)).limit(1))
                    if duplicate:
                        raise ValueError('رکورد مقصد قبلاً در ربات وجود دارد؛ درخواست ثبت نشد.')
                    src_found = await source_state(src, source_name, strict=True)
                    if not _status_matches(src.server_type, src_found, False):
                        raise ValueError('غیرفعال بودن مبدأ تأیید نشد؛ ثبت مقصد متوقف شد.')
                    if not exact_source_name(src.server_type, src_found, source_name):
                        raise ValueError('شناسه دقیق مبدأ تأیید نشد.')
                    if dst.server_type == 'xui':
                        found = await XuiService().find_client_any(dst, name)
                        quota, used, inbound_ids, link, uuid = await _verified_target(dst, plan, name, item, found)
                    else:
                        found = await PasarGuardService().get_user(dst, name)
                        quota, used, inbound_ids, link, uuid = await _verified_account_target(dst, plan, name, item, found)
                    # No panel operation is retried, and current usage is retained.
                    target = ClientService(user_id=item.user_id, server_id=dst.id, plan_id=plan.id,
                        purchase_category_id=plan.category_id, client_username=name, xui_email=name,
                        xui_uuid=uuid, sub_link=link, inbound_ids=inbound_ids, total_bytes=quota,
                        used_bytes=used, expires_at=item.expires_at, is_active=True)
                    session.add(target)
                    await session.flush()
                    item.target_service_id = target.id
                    item.status = 'completed'
                    item.completed_at = datetime.utcnow()
                    source.is_active = False
                    source.disabled_reason = 'converted'
                    source.disabled_at = datetime.utcnow()
                    snapshot = await build_service_deletion_snapshot(session, source, server=src,
                        source='conversion', reason='converted')
                    await enqueue_service_deletion(session, source, reason='converted', deletion_snapshot=snapshot)
                    ops = (await session.scalars(select(MiniAppOperation).where(
                        MiniAppOperation.user_id == item.user_id,
                        MiniAppOperation.kind == 'public_convert',
                        MiniAppOperation.status.in_(('queued', 'processing', 'failed'))))).all()
                    for op in ops:
                        if conversion_operation_matches(item, op):
                            op.status = 'done'
                            op.result = {'service_id': target.id, 'message': 'تبدیل تعرفه پس از بررسی مدیر تکمیل شد.'}
                            op.updated_at = datetime.utcnow()
                    logger.info('Manual conversion reconciliation completed conversion_id=%s target_service_id=%s', ident, target.id)
                    return target.id
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('خواندن و ثبت قطعی مقصد تکمیل نشد؛ درخواست برای بررسی باقی ماند.') from exc


async def notify_manual_conversion(ident, service_id, sessions, bot):
    """At-most-once customer notice, no subscription link or admin chat data.

    Persist a delivery claim before calling Telegram. If its result is lost,
    do not blindly retry; the customer can always read their own service.
    """
    if bot is None:
        return 'unavailable'
    async with sessions() as session:
        async with session.begin():
            item = await session.get(ServiceConversion, ident, with_for_update=True)
            if not item or item.status != 'completed' or item.target_service_id != service_id:
                return 'unavailable'
            original = item.error or ''
            if DELIVERY_SENT in original:
                return 'sent'
            if DELIVERY_CLAIM in original or DELIVERY_UNKNOWN in original:
                return 'uncertain'
            svc = await session.get(ClientService, service_id)
            user = await session.get(User, item.user_id)
            if not user or int(user.telegram_id or 0) <= 0 or not svc or svc.user_id != item.user_id or svc.reseller_id is not None or svc.hidden_from_owner:
                return 'unavailable'
            recipient = int(user.telegram_id)
            claim = original[:1400] + DELIVERY_CLAIM
            # Explicit compare-and-set also protects concurrent SQLite callbacks.
            previous = ServiceConversion.error.is_(None) if item.error is None else ServiceConversion.error == item.error
            changed = await session.execute(update(ServiceConversion).where(
                ServiceConversion.id == ident, ServiceConversion.status == 'completed',
                ServiceConversion.target_service_id == service_id, previous
            ).values(error=claim))
            if changed.rowcount != 1:
                return 'uncertain'
    state = 'sent'
    marker = DELIVERY_SENT
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
    try:
        async with asyncio.timeout(15):
            await bot.send_message(recipient,
                '✅ تبدیل تعرفه شما پس از بررسی مدیر تکمیل شد. سرویس جدید در «کانفیگ‌های من» ثبت شده است و می‌توانید اطلاعات اتصال را از همان بخش دریافت کنید.',
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                    text='کانفیگ‌های من', callback_data='menu:my_services')]]))
    except Exception as exc:
        # Delivery may have happened even if the request timed out.
        state, marker = 'uncertain', DELIVERY_UNKNOWN
        logger.warning('Manual conversion delivery unconfirmed conversion_id=%s error_type=%s', ident, type(exc).__name__)
    async with sessions() as session:
        await session.execute(update(ServiceConversion).where(
            ServiceConversion.id == ident, ServiceConversion.error == claim,
            ServiceConversion.status == 'completed', ServiceConversion.target_service_id == service_id
        ).values(error=original[:1400] + marker))
        await session.commit()
    return state
