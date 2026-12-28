import asyncio
import logging
from time import monotonic
from datetime import datetime

from sqlalchemy import and_, delete, or_, select

from app.core.config import settings
from app.database.models import Order, PaymentCard
from app.database.session import SessionLocal
from .license_client import scope_for, status as license_status
from .automatic import enqueue_live
from .imaging import get_receipt_image, recognize
from .matching import KEEP, consume_simulated_commands, lock_account, now_utc, observe, reconcile, record_extraction
from .models import ReceiptAccount, ReceiptCommand, ReceiptObservation, ReceiptPairing, ReceiptSignal
from .parse import Extracted, utc_naive

log = logging.getLogger(__name__)


async def sync_pending_orders(instant):
    """Include uploaded, recent receipts that predate a card's app setup."""
    async with SessionLocal.begin() as session:
        mode = Order.pricing_meta['miniapp_method'].as_string()
        pending = await session.scalars(select(Order).join(
            ReceiptAccount, ReceiptAccount.card_id == Order.payment_card_id
        ).join(PaymentCard, PaymentCard.id == Order.payment_card_id).outerjoin(
            ReceiptObservation, ReceiptObservation.order_id == Order.id
        ).where(
            ReceiptObservation.order_id.is_(None), Order.status == 'waiting_receipt',
            Order.receipt_file_id.is_not(None), Order.receipt_file_id != '', Order.created_at >= instant - KEEP,
            Order.amount_irt > 0, PaymentCard.is_active.is_(True),
            or_(and_(Order.payment_method == 'wallet_topup:all', Order.plan_id.is_(None)),
                and_(Order.plan_id.is_not(None), or_(mode == 'card', and_(or_(mode.is_(None), mode == ''),
                    or_(Order.payment_method.like('card:%'), Order.payment_method.like('renew:%')))))),
        ).order_by(Order.id).limit(100))
        for order in pending:
            # There is no upload timestamp for older Telegram-origin receipts.
            submitted = order.created_at
            value = (order.pricing_meta or {}).get('miniapp_submitted_at')
            if isinstance(value, str):
                try:
                    moment = datetime.fromisoformat(value)
                    submitted = utc_naive(moment) if moment.tzinfo else moment
                except ValueError:
                    pass
            await observe(session, order, min(instant, max(order.created_at, submitted)))


async def tick():
    if not settings.receipts_enabled:
        return
    instant = now_utc()
    async with SessionLocal.begin() as session:
        # Keep case/audit rows independently of the short-lived matching evidence.
        cutoff = instant - KEEP
        await session.execute(delete(ReceiptPairing).where(ReceiptPairing.expires_at <= instant))
        await session.execute(delete(ReceiptCommand).where(ReceiptCommand.created_at < cutoff))
        await session.execute(delete(ReceiptSignal).where(ReceiptSignal.received_at < cutoff))
        await session.execute(delete(ReceiptObservation).where(ReceiptObservation.submitted_at < cutoff))
    if settings.RECEIPTS_ENABLED and (await license_status()).get('state') != 'active':
        return
    await sync_pending_orders(instant)
    async with SessionLocal() as session:
        pending = (await session.execute(select(ReceiptObservation.order_id, ReceiptObservation.card_id, Order.receipt_file_id)
                   .join(Order, Order.id == ReceiptObservation.order_id)
                   .where(ReceiptObservation.analyzed.is_(False), ReceiptObservation.deadline >= instant,
                          Order.status == 'waiting_receipt',
                          or_(Order.pricing_meta['ocr_due'].as_string().is_(None),
                              Order.pricing_meta['ocr_due'].as_string() <= instant.isoformat()))
                   .order_by(ReceiptObservation.deadline, ReceiptObservation.order_id).limit(6))).all()
        accounts = list(await session.scalars(select(ReceiptAccount.card_id)))

    for index, (order_id, card_id, file_id) in enumerate(pending):
        if index and settings.RECEIPTS_ENABLED and (await license_status()).get('state') != 'active':
            return
        try:
            extracted = await recognize(await get_receipt_image(file_id), settings.TZ)
        except (ValueError, FileNotFoundError):
            extracted = Extracted(None, None, None, None)
        except Exception as exc:
            # Telegram failures can contain authenticated file URLs. Log only the class.
            from datetime import timedelta
            async with SessionLocal.begin() as s:
                order = await s.get(Order, order_id, with_for_update=True)
                if order and order.receipt_file_id == file_id and order.status == 'waiting_receipt':
                    meta = order.pricing_meta or {}
                    tries = int(meta.get('ocr_attempts', 0)) + 1
                    if tries >= 5:
                        log.error('Receipt OCR failed order_id=%d attempts=%d (%s)', order_id, tries, type(exc).__name__)
                        item = await s.get(ReceiptObservation, order_id)
                        if item and not item.analyzed:
                            record_extraction(item, Extracted(None, None, None, None))
                        continue
                    delay = min(180, 10 * 2**min(tries,5))
                    order.pricing_meta = {**meta, 'ocr_due': (instant+timedelta(seconds=delay)).isoformat(),
                                          'ocr_attempts':tries}
            log.info('Receipt OCR deferred for order %d (%s)', order_id, type(exc).__name__)
            continue
        async with SessionLocal.begin() as session:
            if await lock_account(session, card_id):
                item = await session.get(ReceiptObservation, order_id)
                order = await session.get(Order, order_id)
                if item and order and not item.analyzed and order.receipt_file_id == file_id:
                    target = await session.get(PaymentCard, card_id)
                    if target:
                        record_extraction(item, extracted.for_card(target.card_number))

    # Keep a fresh signed check before each sensitive operation; measure without caching grants.
    check_time = 0.0
    for card_id in accounts:
        started = monotonic()
        scope = scope_for(await license_status()) if settings.RECEIPTS_ENABLED else None
        check_time += monotonic()-started
        if settings.RECEIPTS_ENABLED and not scope:
            return
        async with SessionLocal.begin() as session:
            account = await lock_account(session, card_id)
            if account:
                await reconcile(session, account, now_utc())
                if settings.RECEIPTS_ENABLED:
                    await enqueue_live(session, account, scope)
                else:
                    await consume_simulated_commands(session, account, now_utc())

    if check_time > 5:
        log.warning('Receipt licence checks delayed %d accounts by %.1fs',len(accounts),check_time)


async def run():
    while True:
        try:
            await tick()
        except Exception as exc:
            log.warning('Receipt worker iteration failed (%s)', type(exc).__name__)
        await asyncio.sleep(10)
