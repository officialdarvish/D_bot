"""Dispatch persisted app approvals through the original D BOT order worker."""

import asyncio
import logging
from datetime import timedelta
from hashlib import sha256

from sqlalchemy import select, update

from app.core.config import settings
from app.database.models import Order, PaymentCard
from app.database.session import SessionLocal
from .license_client import scope_for, status as license_status
from .matching import KEEP, direct_card, lock_account, now_utc, reused_receipt
from .automatic import validate_claim
from .parse import normalize
from .models import ReceiptAccount, ReceiptApproval, ReceiptCase, ReceiptCredential, ReceiptObservation

REVIEW_AFTER = timedelta(minutes=20)
log = logging.getLogger(__name__)


async def claim(oid: int, scope: str):
    from .api import can_read

    instant = now_utc()
    async with SessionLocal.begin() as session:
        # Same lock order as queue creation; prevents races with policy/card
        # changes while claiming a payment.
        prior_item = await session.get(ReceiptObservation, oid)
        account = await lock_account(session, prior_item.card_id) if prior_item else None
        result = await session.execute(update(ReceiptApproval).where(
            ReceiptApproval.order_id == oid, ReceiptApproval.state == 'queued'
        ).values(state='running', started_at=instant).returning(ReceiptApproval))
        job = result.scalar_one_or_none()
        if job is None:
            return None
        order = await session.get(Order, oid, with_for_update=True)
        key = await session.get(ReceiptCredential, job.credential_id, populate_existing=True)
        case = await session.get(ReceiptCase, oid)
        item = await session.get(ReceiptObservation, oid, populate_existing=True)
        card = await session.get(PaymentCard, item.card_id) if item else None
        instant = now_utc()
        auto = bool(order and (order.pricing_meta or {}).get('receipt_approved_from') == 'bank_auto')
        authentication_ok = (
            await validate_claim(session, account, order, item, key, job, scope)
            if auto and account and item and order and key else
            bool(not auto and order and can_read(job.actor, order) and key
                 and not key.revoked and key.expires_at > instant
                 and key.role == 'review' and key.actor == job.actor)
        )
        if (not order or not scope or (order.pricing_meta or {}).get('receipt_approval_scope') != scope
                or order.status != 'processing' or not order.receipt_file_id or not direct_card(order)
                or order.amount_irt != job.amount_irt or sha256(order.receipt_file_id.encode()).hexdigest() != job.receipt_digest
                or not authentication_ok
                or not item or item.file_digest != job.receipt_digest or item.submitted_at < instant - KEEP
                or order.payment_card_id != item.card_id or not card or not card.is_active or not account
                or account.card_id != item.card_id
                or normalize(card.card_number).replace(' ', '').replace('-', '')[-4:] != account.suffix
                or (case and case.status == 'open') or await reused_receipt(session, order)):
            job.state = 'cancelled'
            if order and order.status == 'processing':
                order.status = 'waiting_receipt'
                order.pricing_meta = {k: v for k, v in (order.pricing_meta or {}).items() if k not in {
                    'receipt_processing_started_at', 'receipt_approved_from', 'receipt_approved_by',
                    'receipt_approval_scope', 'receipt_match_reason',
                }}
            return None
        if order.payment_method == 'wallet_topup:all':
            from app.bot.handlers.public.account import credit_wallet
            try:
                async with session.begin_nested():
                    await credit_wallet(session,order)
            except ValueError:
                job.state='attention'
                return None
            job.state='done'
        return job.actor


async def finish(oid: int):
    async with SessionLocal.begin() as session:
        job = await session.get(ReceiptApproval, oid, with_for_update=True)
        order = await session.get(Order, oid)
        if job and job.state in {'running', 'attention'}:
            job.state = 'done' if order and order.status == 'paid' else 'attention'


async def dispatch():
    if not settings.RECEIPTS_ENABLED:
        return
    from app.api.miniapp import telegram_bot
    from app.bot.handlers.public.buy import process_approved_order_background
    async with SessionLocal.begin() as session:
        # Match local final state after an interrupted worker without contacting
        # the provider a second time.
        paid = select(Order.id).where(Order.status == 'paid')
        await session.execute(update(ReceiptApproval).where(
            ReceiptApproval.state.in_(['running', 'attention']),
            ReceiptApproval.order_id.in_(paid),
        ).values(state='done'))
        await session.execute(update(ReceiptApproval).where(
            ReceiptApproval.state == 'running', ReceiptApproval.started_at < now_utc() - REVIEW_AFTER
        ).values(state='attention'))
        order_ids = list(await session.scalars(select(ReceiptApproval.order_id).where(
            ReceiptApproval.state == 'queued').order_by(ReceiptApproval.created_at).limit(10)))
    if not order_ids:
        return
    # A connection startup failure leaves unclaimed work ready for a safe retry.
    async with telegram_bot() as bot:
        for oid in order_ids:
            scope = scope_for(await license_status())
            if not scope:
                break
            actor = await claim(oid, scope)
            if actor is None:
                continue
            # A crash during provider mutation is ambiguous. Only queued jobs
            # are claimed, so recovery cannot provision again automatically.
            try:
                async with SessionLocal() as session:
                    order = await session.get(Order, oid)
                    if order and order.payment_method == 'wallet_topup:all':
                        from app.database.models import User
                        from app.bot.handlers.public.account import notify_wallet_credit
                        user = await session.get(User,order.user_id)
                        if order.status=='paid' and user:
                            await notify_wallet_credit(bot,order,user)
                        continue
                await process_approved_order_background(oid, bot, admin_chat_id=actor)
            except Exception:
                await finish(oid)
                raise
            await finish(oid)

async def run():
    while True:
        try:
            await dispatch()
        except Exception as exc:
            log.warning('Receipt approval dispatch failed (%s)', type(exc).__name__)
        await asyncio.sleep(3)
