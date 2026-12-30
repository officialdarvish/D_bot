"""Release failed conversion claims only after reconciling both panels."""
import asyncio
import logging
from datetime import datetime
from sqlalchemy import or_
from sqlalchemy import select, update
from app.database.models import ClientService, Plan, Server, ServiceConversion, MiniAppOperation, ServiceDeletionTask
from app.services.conversion_provider import _status_matches, set_enabled
from app.services.pasarguard_service import PasarGuardService
from app.services.xui_service import XuiService
from app.services.plan_conversion import parse_panel_expiry
from app.services.service_deletion_audit import build_service_deletion_snapshot
from app.jobs.service_cleanup import enqueue_service_deletion

logger = logging.getLogger(__name__)


def node_review(item):
    return "3x-ui node application unconfirmed" in str(item.error or "").lower()


REVIEW = ('needs_review', 'failed', 'error', 'review_archived')
READY = 'retry_ready'


async def destination_absent(server, username):
    # Repair lookups may swallow list failures. Never use a best-effort None as
    # evidence that an ambiguous create did not commit.
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        try:
            await PasarGuardService()._request(server, 'GET', f'/api/user/by-username/{username}')
        except RuntimeError as exc:
            if '(404)' in str(exc): return True
            raise
        return False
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
                    if node_review(item) and not nodes_verified:
                        raise ValueError('ابتدا نبود مقصد و وضعیت مبدأ را روی تمام نودهای مربوط بررسی و تأیید کنید.')
                    source = await session.get(ClientService, item.source_service_id)
                    plan = await session.get(Plan, item.target_plan_id)
                    if (item.target_service_id or not source or source.hidden_from_owner
                            or source.user_id != item.user_id or source.reseller_id is not None
                            or source.disabled_reason == 'converted'
                            or (not source.is_active and not (node_review(item) and nodes_verified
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
                    found = await source_state(src, name)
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
    async with sessions() as session:
        item = await session.scalar(select(ServiceConversion).where(ServiceConversion.source_service_id == sid))
    # Archive meant delete in the previous UI. Reconcile those legacy entries
    # on the user's next explicit attempt, rather than preserving a hidden lock.
    if item and item.status == 'review_archived':
        await release_failed(item.id, sessions)
        return
    if item and item.status != READY:
        raise ValueError(claim_message(item))


async def _verified_target(server, plan, name, item, found):
    """Require exact existing master row; the admin separately verifies all nodes."""
    record = (found or {}).get('client') or {}
    if not _status_matches('xui', found, True) or record.get('email') != name:
        raise ValueError('کانفیگ مقصد با نام دقیق و وضعیت فعال تأیید نشد.')
    expiry = parse_panel_expiry(record.get('expiryTime'))
    try:
        quota = int(record['totalGB'])
    except (KeyError, TypeError, ValueError):
        raise ValueError('حجم مقصد در پاسخ پنل مشخص نیست.') from None
    if quota != int(item.target_total_bytes) or not expiry or abs((expiry-item.expires_at).total_seconds()) > 1:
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
    try:
        if 'usedTraffic' in traffic or 'used_traffic' in traffic:
            used = int(traffic.get('usedTraffic', traffic.get('used_traffic')))
        elif 'up' in traffic and 'down' in traffic:
            used = int(traffic['up']) + int(traffic['down'])
        else:
            raise ValueError()
    except (TypeError, ValueError):
        raise ValueError('مصرف فعلی مقصد مشخص نیست.') from None
    if not 0 <= used < quota:
        raise ValueError('مصرف مقصد نامعتبر است یا حجم آن پایان یافته است.')
    sub_id = record.get('subId') or record.get('sub_id')
    link = xui.build_subscription_link(server, sub_id, name) if sub_id else None
    if not link:
        raise ValueError('لینک اشتراک موجود مقصد تأیید نشد.')
    return quota, used, sorted(actual), link, xui._safe_uuid(record.get('id'))


async def complete_existing_sanaei(ident, sessions, *, nodes_verified=False):
    """Admin-attested node check plus fresh master reads; no remote create/update.
    Only book the already provisioned service and queue normal source cleanup.
    """
    if not nodes_verified:
        raise ValueError('تطبیق دستی همه نودهای مربوط الزامی است.')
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
                    if (not node_review(item) or not str(item.error or '').startswith(('stage=create_target:', 'stage=save_conversion:'))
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
                    if not src or not dst or dst.server_type != 'xui':
                        raise ValueError('ثبت دستی مقصد موجود فقط برای سنایی پشتیبانی می‌شود.')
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
                    if src.server_type == 'xui' and (src_found.get('client') or {}).get('email') != source_name:
                        raise ValueError('شناسه دقیق مبدأ تأیید نشد.')
                    found = await XuiService().find_client_any(dst, name)
                    quota, used, inbound_ids, link, uuid = await _verified_target(dst, plan, name, item, found)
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
                    logger.info('Manual conversion reconciliation completed conversion_id=%s target_service_id=%s', ident, target.id)
                    return target.id
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError('خواندن و ثبت قطعی مقصد تکمیل نشد؛ درخواست برای بررسی باقی ماند.') from exc
