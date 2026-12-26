"""Reconcile dedicated admin keyboards from committed order state.

Store identifiers, never photos, captions, credentials or message contents. A
failed Telegram request does not retry the financial operation. An edit is
idempotent even if the worker crashes before acknowledging it.
"""
import asyncio
from datetime import timedelta
from hashlib import sha256
import logging

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import case, delete, select, update

from app.core.config import settings
from app.database.models import Order
from app.database.session import SessionLocal
from .matching import conflict_safe_insert, direct_card, now_utc
from .models import ReceiptApproval, ReceiptObservation, ReceiptReviewMessage as Message

log = logging.getLogger(__name__)


async def remember(factory, bot, order, chat_id, sent, *, detail=False):
    """Register only a positive ID returned by Telegram for this exact private chat."""
    if not settings.RECEIPTS_ENABLED or not direct_card(order) or not order.receipt_file_id:
        return
    mid, bot_id = getattr(sent, 'message_id', None), getattr(bot, 'id', None)
    if not all(type(v) is int and v > 0 for v in (chat_id, mid, bot_id)):
        return
    if getattr(getattr(sent, 'chat', None), 'id', chat_id) != chat_id:
        return
    for attempt in range(3):
        try:
            async with factory.begin() as session:
                await session.execute(conflict_safe_insert(session, Message).values(
                    order_id=order.id, bot_id=bot_id, chat_id=chat_id, message_id=mid,
                    file_digest=sha256(order.receipt_file_id.encode()).hexdigest(),
                    shown=order.status, due=now_utc(), is_detail=detail,
                ).on_conflict_do_nothing())
            return
        except Exception as exc:
            if attempt < 2:
                await asyncio.sleep(.2 * (attempt + 1))
                continue
            log.error('Receipt status registration failed order=%d (%s)', order.id, type(exc).__name__)
            # Do not leave live action buttons on an untracked photo.
            try:
                await bot.edit_message_reply_markup(chat_id=chat_id, message_id=mid,
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(
                        text='مشاهدهٔ وضعیت و بررسی', callback_data=f'pending_receipts:order:{order.id}')]]))
            except Exception as edit_error:
                log.warning('Receipt fallback unavailable order=%d (%s)', order.id, type(edit_error).__name__)


def keyboard(status, oid):
    labels = {'paid':'✅ رسید تأیید شد', 'rejected':'❌ رسید رد شد',
              'cancelled':'🚫 سفارش لغو شد', 'processing':'⏳ در حال پردازش',
              'attention':'⚠️ وضعیت تحویل نیاز به بررسی دارد', 'failed':'⚠️ تحویل ناموفق',
              'matched':'🔎 رسید و اعلان تطبیق دارند', 'waiting_receipt':'🧾 منتظر بررسی',
              'obsolete':'این رسید دیگر قابل بررسی نیست'}
    rows = [[InlineKeyboardButton(text=labels.get(status, labels['obsolete']), callback_data='noop')]]
    if status in ('waiting_receipt', 'matched', 'failed', 'attention'):
        # Open the current authorized detail instead of reconstructing a stale
        # approve/reject or retry action after cancellation or delivery failure.
        rows.append([InlineKeyboardButton(text='مشاهدهٔ وضعیت و بررسی', callback_data=f'pending_receipts:order:{oid}')])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def changes(bot_id):
    state = case(
        ((Order.status == 'processing') & (ReceiptApproval.state == 'attention'), 'attention'),
        (~Message.is_detail & (Order.status == 'waiting_receipt') & (ReceiptObservation.state == 'suggested')
         & (ReceiptObservation.reason == 'exact_match'), 'matched'),
        else_=Order.status)
    return (select(Message.id, state.label('current'), Order.receipt_file_id)
        .join(Order, Order.id == Message.order_id)
        .outerjoin(ReceiptApproval, ReceiptApproval.order_id == Order.id)
        .outerjoin(ReceiptObservation, ReceiptObservation.order_id == Order.id)
        .where(Message.bot_id == bot_id, Message.due <= now_utc(), Message.shown != state))


async def sync_one(factory, bot, ident):
    # A short committed lease serializes multiple API replicas. Read the
    # status again when taking the lease. Never hold a DB lock across HTTP.
    async with factory.begin() as session:
        candidate = (await session.execute(changes(bot.id).where(Message.id == ident))).first()
        if not candidate:
            return
        lease = now_utc() + timedelta(seconds=90)
        msg = (await session.execute(update(Message).where(
            Message.id == ident, Message.due <= now_utc(), Message.shown != candidate.current
        ).values(due=lease, shown='unknown').returning(Message))).scalar_one_or_none()
        if not msg:
            return
        state = candidate.current
        if sha256((candidate.receipt_file_id or '').encode()).hexdigest() != msg.file_digest:
            state = 'obsolete'
        chat, mid, oid, attempts = msg.chat_id, msg.message_id, msg.order_id, msg.attempts

    done = state in ('paid', 'rejected', 'cancelled', 'obsolete')
    retry = 0
    try:
        await asyncio.wait_for(bot.edit_message_reply_markup(
            chat_id=chat, message_id=mid, reply_markup=keyboard(state, oid)), timeout=15)
    except TelegramBadRequest as exc:
        detail = exc.message.lower()
        if 'message is not modified' in detail:
            pass
        elif any(t in detail for t in ('message to edit not found', "message can't be edited", 'chat not found')):
            done = True
        else:
            retry = 60
    except TelegramForbiddenError:
        done = True
    except TelegramRetryAfter as exc:
        retry = max(1, exc.retry_after)
    except Exception as exc:
        log.warning('Receipt status edit deferred (%s)', type(exc).__name__)
        retry = min(300, 2 ** min(9, attempts + 1))

    guard = (Message.id == ident, Message.due == lease)
    async with factory.begin() as session:
        if retry:
            # Unknown outcome. Force re-evaluation even if the order reverts
            # while Telegram is unreachable.
            await session.execute(update(Message).where(*guard).values(
                due=now_utc()+timedelta(seconds=retry), shown='unknown', attempts=attempts+1))
        elif done:
            await session.execute(delete(Message).where(*guard))
        else:
            await session.execute(update(Message).where(*guard).values(
                shown=state, due=now_utc(), attempts=0))


async def dispatch():
    from app.api.miniapp import telegram_bot
    if not settings.RECEIPTS_ENABLED:
        return
    bot_id = int(settings.BOT_TOKEN.split(':', 1)[0])
    async with SessionLocal() as session:
        ids = list(await session.scalars(changes(bot_id).order_by(Message.due, Message.id).limit(24)))
    if ids:
        async with telegram_bot() as bot:
            for ident in ids:
                await sync_one(SessionLocal, bot, ident)


async def run():
    while True:
        try:
            await dispatch()
        except Exception as exc:
            log.warning('Receipt Telegram reconciliation deferred (%s)', type(exc).__name__)
        await asyncio.sleep(3)
