"""Payment and provisioning boundaries. Never repeat an uncertain external mutation."""
import logging
from datetime import datetime, timedelta
from hashlib import sha256

from sqlalchemy import select

from app.database.models import Order, WalletTransaction
from app.services.discount_service import mark_discount_used, order_discount_usage_source


def queued(meta, **context):
    now = datetime.utcnow().isoformat()
    return {**(meta or {}), **context, 'work_stage': 'queued', 'work_at': now}


def needs_review(order):
    meta = order.pricing_meta or {}
    last = meta.get('receipt_last_failure') or {}
    legacy = (order.status=='failed' and not meta.get('work_stage') and isinstance(last,dict)
              and any(word in str(last.get('reason') or '') for word in ('زمان مجاز','نامشخص','timeout')))
    return bool(legacy or (order.status == 'failed' and not order.receipt_file_id) or meta.get('work_stage') == 'review' or meta.get('miniapp_needs_review')
                or meta.get('sanaei_node_review'))


from typing import NamedTuple


class PartialDelivery(NamedTuple):
    message: object


def delivery_evidence(message):
    partial = isinstance(message, PartialDelivery)
    if partial:
        message = message.message
    mid = getattr(message, 'message_id', None)
    if type(mid) is not int or mid <= 0:
        raise RuntimeError('Service delivery requires a working subscription link')
    fields = {'buyer_delivery_done': True, 'delivery_pending': False,
              'delivered_at': datetime.utcnow().isoformat()}
    fields['attachment_pending'] = partial
    if partial:
        fields.update(buyer_delivery_done=False, delivery_pending=True, delivered_at=None)
    fields['delivery_message_id'] = mid
    return fields


def intent(callback, user_id, target):
    msg = callback.message
    revision = getattr(msg, 'edit_date', None) or getattr(msg, 'date', None)
    value = f'{user_id}:{msg.chat.id}:{msg.message_id}:{revision}:{target}'
    return sha256(value.encode()).hexdigest()


async def reserve_checkout(session, callback, user, plan, amount, method, meta, discount, service=None):
    """Caller owns the refreshed buyer lock. Commit the debit and job together."""
    target = f'renew:{service.id}' if service else f'buy:{meta["miniapp_username"]}'
    key = intent(callback, user.id, target)
    if await session.scalar(select(Order.id).where(Order.payment_intent == key)):
        return None
    if service and await session.scalar(select(Order.id).where(
            Order.service_id == service.id, Order.status.in_(('processing', 'miniapp_queued'))
            | ((Order.status == 'failed') & (Order.pricing_meta['work_stage'].as_string() == 'review')))):
        return None
    if amount < 0 or user.wallet_balance < amount:
        raise ValueError('Insufficient wallet balance')
    order = Order(user_id=user.id, plan_id=plan.id, service_id=service.id if service else None,
                  amount_irt=amount, payment_method=method, status='processing', payment_intent=key,
                  pricing_meta=queued(meta, wallet_reserved=True))
    session.add(order)
    await session.flush()
    if amount:
        user.wallet_balance -= amount
        session.add(WalletTransaction(user_id=user.id, amount_irt=-amount, tx_type='purchase',
                                      description=f'Order #{order.id}'))
    await mark_discount_used(session, discount, user.id, order_discount_usage_source(
        order.id, 'renew' if service else 'buy'))
    await session.commit()
    return order.id


async def flag_review_notice(factory, oid):
    async with factory.begin() as s:
        order = await s.get(Order, oid, with_for_update=True)
        if order and order.status == 'waiting_receipt' and order.receipt_file_id:
            order.pricing_meta = {**(order.pricing_meta or {}), 'review_notice_due': datetime.utcnow().isoformat()}


async def recover_orders(bot, factory=None):
    """Retry only work known not to have reached a provider. Stale claims go to the owner."""
    from app.core.config import settings
    from app.database.session import SessionLocal
    from app.bot.handlers.public.buy import process_approved_order_background
    from app.receipts.telegram_sync import keyboard
    from app.receipts.models import ReceiptApproval
    from app.services.referral_service import apply_purchase_commission, notify_commissions
    from app.database.models import User, ClientService, Server, PasarGuardPanelOrder
    from sqlalchemy import or_
    factory = factory or SessionLocal
    now = datetime.utcnow()
    meta = Order.pricing_meta
    recipients = list(dict.fromkeys(settings.admin_ids))
    owner = next(iter(recipients), None)
    async with factory() as s:
        todo = list(await s.scalars(select(Order.id).where(
            Order.status == 'processing', meta['work_stage'].as_string() == 'queued',
            meta['work_at'].as_string() <= (now - timedelta(seconds=10)).isoformat()
        ).order_by(Order.id).limit(10)))
        untracked = meta['work_stage'].as_string().is_(None)
        if settings.receipts_enabled:
            untracked &= ~Order.id.in_(select(ReceiptApproval.order_id).where(ReceiptApproval.state == 'queued'))
        stale = list(await s.scalars(select(Order.id).where(
            Order.status == 'processing',
            or_(meta['work_stage'].as_string() == 'invoking',
                untracked),
            Order.created_at < now - timedelta(minutes=20)
        ).order_by(Order.id).limit(100)))
        notices = list(await s.scalars(select(Order.id).where(
            Order.status.in_(('waiting_receipt','failed','paid')), meta['review_notice_due'].as_string() <= now.isoformat()
        ).order_by(meta['review_notice_due'].as_string()).limit(10)))
        commissions = list(await s.scalars(select(Order.id).where(
            Order.status == 'paid', meta['commission_pending'].as_boolean().is_(True),
            or_(meta['commission_due'].as_string().is_(None),
                meta['commission_due'].as_string() <= now.isoformat())
        ).order_by(Order.id).limit(10)))
    async with factory.begin() as s:
        for panel in await s.scalars(select(PasarGuardPanelOrder).where(
                PasarGuardPanelOrder.status == 'processing',
                or_(PasarGuardPanelOrder.reviewed_at.is_(None),
                    PasarGuardPanelOrder.reviewed_at < now - timedelta(minutes=20))
        ).order_by(PasarGuardPanelOrder.id).limit(50).with_for_update(skip_locked=True)):
            if panel.reviewed_at is None:
                panel.reviewed_at = now  # Start the grace period for older unmarked claims.
            else:
                panel.status = 'review_required'
    for oid in stale:
        try:
            async with factory.begin() as s:
                order = await s.get(Order, oid, with_for_update=True)
                if not order or order.status != 'processing':
                    continue
                data = order.pricing_meta or {}
                if data.get('work_stage') not in ('invoking', None):
                    continue
                job = await s.get(ReceiptApproval, oid) if settings.receipts_enabled else None
                if job and job.state == 'queued':
                    continue
                try:
                    started = datetime.fromisoformat(data.get('work_at') or data.get('receipt_processing_started_at')
                                                     or data.get('miniapp_processing_at') or '')
                except (TypeError, ValueError):
                    started = order.created_at
                if started > now - timedelta(minutes=20):
                    continue
                if order.payment_method.startswith('wallet_topup:') and job and job.state == 'attention':
                    order.status = 'waiting_receipt'
                    job.state = 'cancelled'
                    continue
                order.status = 'failed'
                order.pricing_meta = {**data, 'work_stage': 'review', 'work_at': now.isoformat(), 'review_notice_due': now.isoformat(),
                                      'receipt_last_failure': {'reason': 'پردازش متوقف شده است. ابتدا نتیجه را در پنل بررسی کنید.'}}
            notices.append(oid)
        except Exception as exc:
            logging.getLogger(__name__).error('Recovery item failed order=%d type=%s', oid, type(exc).__name__)
    for oid in dict.fromkeys(notices):
        try:
            if not owner:
                break
            async with factory.begin() as s:
                order = await s.get(Order, oid, with_for_update=True)
                if not order or order.status not in ('waiting_receipt','failed','paid'):
                    continue
                status = order.status
                data = order.pricing_meta or {}
                if status == 'paid' and not data.get('commission_review'):
                    continue
                if data.get('review_notice_due','~') > now.isoformat():
                    continue
                order.pricing_meta = {**data, 'review_notice_due': (now + timedelta(minutes=10)).isoformat()}
            reason = {'failed':'پردازش متوقف شده است. ابتدا نتیجه را در پنل بررسی کنید.',
                      'paid':'پورسانت معلق است. خریدار و سرور را بررسی کنید.',
                      'waiting_receipt':'در صندوق منتظر بررسی است.'}[status]
            for recipient in recipients:
                try:
                    await bot.send_message(recipient, f'⚠️ رسید #{oid} {reason}',
                                           reply_markup=keyboard('waiting_receipt' if status=='paid' else status,oid))
                    break
                except Exception:
                    continue
            else:
                continue
            async with factory.begin() as s:
                order = await s.get(Order, oid, with_for_update=True)
                if order:
                    order.pricing_meta = {k:v for k,v in order.pricing_meta.items() if k != 'review_notice_due'}
        except Exception as exc:
            logging.getLogger(__name__).error('Recovery item failed order=%d type=%s', oid, type(exc).__name__)
    for oid in todo:
        try:
            async with factory() as s:
                order = await s.get(Order, oid)
                if not order or order.status != 'processing' or order.pricing_meta.get('work_stage') != 'queued':
                    continue
                data = order.pricing_meta
            await process_approved_order_background(oid, bot, data.get('work_actor') or owner,
                                                    data.get('receipt_chat'), data.get('receipt_message'))
        except Exception as exc:
            logging.getLogger(__name__).error('Recovery item failed order=%d type=%s', oid, type(exc).__name__)
    for oid in commissions:
        try:
            async with factory.begin() as s:
                order = await s.get(Order, oid, with_for_update=True)
                if (not order or order.status != 'paid' or not order.pricing_meta.get('commission_pending')
                        or order.pricing_meta.get('commission_due', '') > now.isoformat()):
                    continue
                order.pricing_meta = {**order.pricing_meta, 'commission_due': (now + timedelta(minutes=5)).isoformat()}
            async with factory() as s:
                order = await s.get(Order, oid, with_for_update=True)
                if not order or order.status != 'paid' or not order.pricing_meta.get('commission_pending'):
                    continue
                buyer = await s.get(User, order.user_id)
                svc = await s.get(ClientService, order.service_id) if order.service_id else None
                server = await s.get(Server, svc.server_id) if svc else None
                if not buyer or not server:
                    attempts = int(order.pricing_meta.get('commission_attempts',0)) + 1
                    details = {**order.pricing_meta, 'commission_attempts':attempts,
                               'commission_reason':'missing_buyer' if not buyer else 'missing_server'}
                    if attempts >= 3:
                        if not details.get('commission_review'):
                            details['review_notice_due'] = now.isoformat()
                        details.update(commission_review=True,commission_due=(now+timedelta(days=1)).isoformat())
                    order.pricing_meta = details
                    await s.commit()
                    continue
                await apply_purchase_commission(s, buyer, order.amount_irt, bot, server.server_type, order_id=order.id)
                order.pricing_meta = {**order.pricing_meta, 'commission_pending': False, 'commission_review': False, 'commission_reason': None}
                await s.commit()
                await notify_commissions(s, bot)
        except Exception as exc:
            logging.getLogger(__name__).error('Recovery item failed order=%d type=%s', oid, type(exc).__name__)


async def resend_existing(factory, bot, oid, actor, *, reasons=None):
    """Only deliver a committed, currently owned service. Never provision or charge."""
    from app.core.config import settings
    from app.database.models import User, ClientService, Plan, Server
    from app.bot.handlers.public.buy import send_service_card
    def denied(reason):
        if reasons is not None:
            reasons.append(reason)
        return False

    if actor not in settings.admin_ids:
        return denied('دسترسی ندارید.')
    async with factory() as s:
        order = await s.get(Order, oid, with_for_update=True)
        if not order or order.status != 'paid' or not order.service_id:
            return denied('سفارش پرداخت‌شده با سرویس معتبر پیدا نشد.')
        data = order.pricing_meta or {}
        if data.get('delivery_at','') > (datetime.utcnow()-timedelta(seconds=60)).isoformat():
            return denied('ارسال قبلی هنوز در مهلت یک دقیقه‌ای است. کمی بعد دوباره بررسی کنید.')
        svc = await s.get(ClientService, order.service_id, with_for_update=True)
        buyer = await s.get(User, order.user_id)
        if (not svc or not buyer or buyer.is_blocked or svc.user_id != buyer.id or not svc.is_active
                or svc.disabled_at or (svc.expires_at and svc.expires_at <= datetime.utcnow())):
            return denied('مالکیت، وضعیت خریدار یا اعتبار سرویس تغییر کرده است.')
        plan = await s.get(Plan, svc.plan_id) if svc.plan_id else None
        server = await s.get(Server, svc.server_id)
        if not plan or not server or not server.is_active or svc.reseller_id:
            return denied('پلن، سرور یا نوع حساب برای این ارسال مجاز نیست.')
        meta = server.meta or {}
        order.pricing_meta = {**data, 'delivery_at': datetime.utcnow().isoformat(), 'resend_by': actor}
        await s.commit()
    async with factory() as s:
        # Transfers check the committed 60-second delivery lease. The Happ presenter
        # can refresh the service through its own session without a self-deadlock.
        current = await s.get(ClientService, svc.id)
        if (not current or current.user_id != buyer.id or not current.is_active or current.disabled_at
                or current.plan_id != plan.id or current.server_id != server.id
                or (current.expires_at and current.expires_at <= datetime.utcnow())):
            return denied('سرویس در حین آماده‌سازی تغییر کرد. سفارش را بازخوانی کنید.')
        if server.server_type != 'xui' and not (current.xui_uuid if server.server_type == 'mikrotik' else current.sub_link):
            return denied('اطلاعات اتصال سرویس کامل نیست.')
        await s.commit()
        import asyncio
        if data.get('attachment_pending'):
            from app.bot.profile_delivery import send_openvpn_profile_document
            message = await asyncio.wait_for(send_openvpn_profile_document(bot, int(buyer.telegram_id), current.id),30)
            if not message:
                return denied('پروفایل قبلی در دسترس نیست. تنظیمات فایل را بررسی کنید.')
        else:
            message = await asyncio.wait_for(send_service_card(
                bot, int(buyer.telegram_id), current.client_username or current.xui_email, plan.title,
                plan.volume_gb, plan.duration_days, current.sub_link, is_test=False, allow_happ=True,
                service_id=current.id, server_type=server.server_type,
                password=current.xui_uuid if server.server_type == 'mikrotik' else None,
                l2tp_server=meta.get('l2tp_server'), l2tp_ipsec_secret=meta.get('l2tp_ipsec_secret')), 30)
    async with factory.begin() as s:
        order = await s.get(Order, oid, with_for_update=True)
        if not order or order.status != 'paid' or order.service_id != svc.id:
            return denied('وضعیت سفارش تغییر کرد. نتیجه را پیش از تلاش مجدد بررسی کنید.')
        order.pricing_meta = {**order.pricing_meta, **delivery_evidence(message)}
    if isinstance(message, PartialDelivery):
        return denied("متن ارسال شد. تحویل فایل نیازمند بررسی است.")
    return True


def set_card_deadline(order):
    from app.core.config import settings
    hours = settings.CARD_DRAFT_TTL_HOURS
    if 1 <= hours <= 8760:
        order.pricing_meta = {**(order.pricing_meta or {}),
                              'draft_until': (datetime.utcnow() + timedelta(hours=hours)).isoformat()}


async def expire_card_drafts(factory=None):
    from app.database.session import SessionLocal
    from app.services.discount_service import release_order_discount_usage
    now = datetime.utcnow()
    # Only new drafts with an explicit deadline. Never infer expiry from age.
    async with (factory or SessionLocal).begin() as s:
        rows = await s.scalars(select(Order).where(
            Order.status == 'waiting_receipt', Order.receipt_file_id.is_(None),
            Order.external_payment_id.is_(None), Order.paid_at.is_(None),
            Order.payment_card_id.is_not(None),
            Order.payment_method.startswith('card:') | Order.payment_method.startswith('renew:'),
            Order.pricing_meta['draft_until'].as_string() <= now.isoformat()
        ).order_by(Order.id).limit(30).with_for_update(skip_locked=True))
        for order in rows:
            data = order.pricing_meta
            try:
                if datetime.fromisoformat(data['draft_until']) > now:
                    continue
            except (TypeError, ValueError):
                continue
            if data.get('upload_until','') > now.isoformat():
                continue
            if (data.get('miniapp_method') not in (None, 'card') or data.get('work_stage')
                    or data.get('verified_gateway') or data.get('wallet_reserved')):
                continue
            await release_order_discount_usage(s, order, 'cancelled')
            order.status = 'cancelled'
            order.pricing_meta = {k:v for k,v in data.items() if k != 'miniapp_password'}
