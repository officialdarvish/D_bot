"""Open an opaque case in private Telegram chat and record staff follow-up."""

from aiogram import F, Router
from fastapi import HTTPException
from .license_client import require_active
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select

from app.core.config import settings
from app.database.models import Order, User
from app.database.session import SessionLocal
from .api import can_read, redact_human_text
from .matching import direct_card, lock_account, now_utc
from .models import ReceiptAudit, ReceiptCase

router = Router()


async def authorized_case(session, key, actor):
    if not settings.receipts_enabled:
        return None, None
    try:
        await require_active()
    except HTTPException:
        return None, None
    case = await session.scalar(select(ReceiptCase).where(ReceiptCase.key == key))
    order = await session.get(Order, case.order_id) if case else None
    if not order or not direct_card(order) or not can_read(actor, order):
        return None, None
    return case, order


@router.message(F.chat.type == 'private', F.text.regexp(r'^/start(?:@\w+)? rc_[\w-]{32}$'))
async def open_case(message: Message, state: FSMContext):
    key = message.text.split()[-1][3:]
    async with SessionLocal() as session:
        case, order = await authorized_case(session, key, message.from_user.id)
        if not case:
            await message.answer('پرونده در دسترس نیست.', parse_mode=None)
            return
        events = (await session.scalars(select(ReceiptAudit).where(ReceiptAudit.order_id == order.id)
                  .order_by(ReceiptAudit.id.desc()).limit(6))).all()
        names = {'flag': 'دلیل گزارش', 'resolve': 'راه‌حل', 'message_test': 'پیام آزمایشی',
                 'message_pending': 'در انتظار ارسال پیام', 'message_sent': 'پیام ارسال‌شده',
                 'message_unknown': 'نتیجه ارسال نامشخص'}
        history = '\n'.join(f'{names.get(e.action, e.action)}: {e.text[:180]}' for e in reversed(events))
        buttons = [[InlineKeyboardButton(text='پیام به مشتری', callback_data=f'rcmsg:{key}')]]
        if case.status == 'open':
            buttons.append([InlineKeyboardButton(text='ثبت حل پرونده', callback_data=f'rcresolve:{key}')])
        await state.clear()
        await message.answer(f'پرونده رسید #{order.id}\nوضعیت: {"باز" if case.status == "open" else "حل‌شده"}\n{history}',
                             parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))


@router.callback_query(F.data.regexp(r'^rc(?:msg|resolve):[\w-]{32}$'), F.message.chat.type == 'private')
async def ask_text(callback: CallbackQuery, state: FSMContext):
    action, key = callback.data.split(':')
    async with SessionLocal() as session:
        case, _ = await authorized_case(session, key, callback.from_user.id)
        if not case:
            await callback.answer('دسترسی ندارید.', show_alert=True)
            return
    await state.set_state('receipt_case_input')
    await state.update_data(receipt_case_key=key, receipt_case_action=action)
    await callback.message.answer('متن پیام به مشتری را بنویسید.' if action == 'rcmsg' else 'دلیل و نتیجهٔ رسیدگی را بنویسید.', parse_mode=None)
    await callback.answer()


@router.message(StateFilter('receipt_case_input'), F.chat.type == 'private', F.text)
async def record_text(message: Message, state: FSMContext):
    data = await state.get_data()
    text = redact_human_text(message.text)
    if not 3 <= len(text) <= 500:
        await message.answer('متن باید بین 3 تا 500 نویسه باشد.', parse_mode=None)
        return
    action = data.get('receipt_case_action')
    to_customer = None
    event_id = None
    async with SessionLocal.begin() as session:
        case, order = await authorized_case(session, data.get('receipt_case_key'), message.from_user.id)
        if not case or action not in {'rcmsg', 'rcresolve'}:
            await state.clear()
            await message.answer('پرونده در دسترس نیست.', parse_mode=None)
            return
        await lock_account(session, order.payment_card_id)
        await session.refresh(case)
        instant = now_utc()
        audit = ReceiptAudit(order_id=order.id, actor=message.from_user.id, text=text, created_at=instant,
                             telegram_message_id=message.message_id)
        if action == 'rcresolve':
            if case.status != 'open':
                await state.clear()
                await message.answer('پرونده قبلاً حل شده است.', parse_mode=None)
                return
            case.status, case.updated_at = 'resolved', instant
            audit.action = 'resolve'
        else:
            previous = await session.scalar(select(ReceiptAudit.id).where(
                ReceiptAudit.order_id == order.id, ReceiptAudit.actor == message.from_user.id,
                ReceiptAudit.telegram_message_id == message.message_id))
            if previous:
                await state.clear()
                return
            customer = await session.get(User, order.user_id)
            allowed = settings._parse_ids(settings.RECEIPTS_TEST_CUSTOMER_IDS)
            to_customer = customer.telegram_id if customer and (settings.RECEIPTS_ENABLED or customer.telegram_id in allowed) else None
            audit.action = 'message_pending' if to_customer else 'message_test'
        session.add(audit)
        await session.flush()
        event_id = audit.id
        oid = order.id
    await state.clear()
    if to_customer:
        try:
            await message.bot.send_message(to_customer, f'پیام پشتیبانی دربارهٔ سفارش #{oid}\n{text}', parse_mode=None)
            delivery = 'message_sent'
        except Exception:
            delivery = 'message_unknown'
        async with SessionLocal.begin() as session:
            audit = await session.get(ReceiptAudit, event_id)
            audit.action = delivery
        await message.answer('پیام به مشتری ارسال شد.' if delivery == 'message_sent' else 'نتیجهٔ ارسال نامشخص است؛ تاریخچه را بررسی کنید.', parse_mode=None)
    else:
        await message.answer('نتیجهٔ رسیدگی ثبت شد.' if action == 'rcresolve' else 'پیام آزمایشی در تاریخچه ثبت شد.', parse_mode=None)
