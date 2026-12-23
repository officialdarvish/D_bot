from app.services.disk_cleanup import temporary_artifact
import asyncio
import json
import logging
import os
import re
import tempfile
from html import escape
from datetime import datetime
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile, BufferedInputFile, ChatMemberUpdated
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramRetryAfter
from sqlalchemy import select, func, delete
from app.core.config import settings
from app.core.roles import is_owner
from app.core.session_timeouts import MAX_SESSION_MINUTES, MIN_SESSION_MINUTES, WEB_SESSION_TIMEOUT, session_minutes, validate_session_minutes
from app.database.session import SessionLocal
from app.database.models import User, Setting, PaymentCard, ClientService, Server, ServerCategory, Plan, Order, Ticket, TicketMessage, WalletTransaction, TestAccountUsage, DiscountCode, ResellerAccount
from app.bot.states.admin_states import TestAccountConfig, PaymentCardConfig, PaymentTextConfig, RulesTextConfig, BroadcastFlow, ForwardBroadcastFlow, RestoreBackup, ServiceTypeConfig, AddDiscountCode, EditDiscountCode, WebsiteSettings, WebsiteCommandSetup, ReferralSettingsConfig, UserInfoLookup, PrivateMessageFlow
from app.bot.keyboards.common import BTN_USERS, BTN_PAYMENT_CHANNEL, BTN_RULES, BTN_BUTTONS, BTN_BROADCAST, BTN_PRIVATE_MESSAGE, BTN_DISCOUNTS, CB_USERS, CB_PAYMENT_CHANNEL, CB_RULES, CB_BUTTONS, CB_BROADCAST, CB_FORWARD_BROADCAST, CB_PRIVATE_MESSAGE, CB_DISCOUNTS, CB_BACKUP, CB_RESTORE, back_button, back_admin_inline, main_menu_inline, private_message_user_actions
from app.database.defaults import get_setting_value, set_setting_value, set_setting_values, WELCOME_TEXT_DEFAULT, RULES_TEXT_DEFAULT
from app.bot.utils import edit_or_answer, ui_message, ui_callback_message, ui_page, delete_active_ui_message, remember_ui_message
from app.bot.error_reporting import handle_user_facing_error, report_bot_error
from app.services.xui_service import XuiService
from app.services.traffic_units import parse_positive_trial_gb, format_gb_decimal
from app.services.web_credentials import read_web_credentials, save_web_credentials, validate_web_admin_username
from app.services.web_access import read_web_access

router = Router()
logger = logging.getLogger(__name__)

@router.my_chat_member()
async def remember_backup_target(event: ChatMemberUpdated):
    """Remember the real numeric ID when this bot is promoted in a channel/group.

    A private invite link is never a valid Bot API chat ID. Telegram does expose
    the real ID in my_chat_member updates, so the web backup page can use it
    automatically after the bot is made administrator.
    """
    chat_type = str(getattr(event.chat.type, 'value', event.chat.type))
    if chat_type not in {'channel', 'group', 'supergroup'}:
        return
    new_status = str(getattr(event.new_chat_member.status, 'value', event.new_chat_member.status))
    if new_status not in {'administrator', 'creator'}:
        return
    detected_id = str(event.chat.id)
    detected_title = str(event.chat.title or '')
    destination = 'channel' if chat_type == 'channel' else 'group'
    current_target = await get_setting_value('backup_chat_id', '')
    current_destination = await get_setting_value('backup_destination', destination)
    values = {
        'backup_last_detected_chat_id': detected_id,
        'backup_last_detected_chat_type': chat_type,
        'backup_last_detected_chat_title': detected_title,
        'backup_last_detected_at': datetime.utcnow().isoformat(),
    }
    # Replace empty/invite-link configuration automatically. Do not overwrite a
    # different explicit numeric/public target merely because the bot is admin
    # in another channel too.
    from app.services.telegram_target import is_private_invite_link
    if (not current_target or is_private_invite_link(current_target)) and current_destination == destination:
        values['backup_chat_id'] = detected_id
        values['backup_admin_ok'] = '1'
        values['backup_last_test_message'] = f'Private {destination} detected automatically: {detected_title or detected_id}'
    await save_web_settings_bulk(values)


def admin(uid): return is_owner(uid)
async def set_value(key, value): await set_setting_value(key, value)

async def save_web_setting(key: str, value: str) -> None:
    # The bot and API share this table; use the same atomic write and cache refresh.
    await set_setting_value(key, value)


async def save_web_settings_bulk(values: dict[str, str]) -> None:
    await set_setting_values(values)

@router.channel_post()
async def detect_existing_private_backup_channel(message: Message):
    """Resolve an already-configured private invite from a new channel post.

    This is useful when the bot had been made administrator before this version
    was installed, so no fresh my_chat_member update is available. The handler
    stores the numeric ID silently and never edits or deletes the channel post.
    """
    if str(getattr(message.chat.type, 'value', message.chat.type)) != 'channel':
        return
    current_destination = await get_setting_value('backup_destination', 'channel')
    current_target = await get_setting_value('backup_chat_id', '')
    from app.services.telegram_target import is_private_invite_link
    if current_destination != 'channel' or (current_target and not is_private_invite_link(current_target)):
        return
    detected_id = str(message.chat.id)
    detected_title = str(message.chat.title or '')
    await save_web_settings_bulk({
        'backup_chat_id': detected_id,
        'backup_last_detected_chat_id': detected_id,
        'backup_last_detected_chat_type': 'channel',
        'backup_last_detected_chat_title': detected_title,
        'backup_last_detected_at': datetime.utcnow().isoformat(),
        'backup_admin_ok': '1',
        'backup_last_test_message': f'Private channel detected automatically: {detected_title or detected_id}',
    })

@router.callback_query(F.data == CB_PAYMENT_CHANNEL)
@router.callback_query(F.data == 'admin:payment_channel')
async def payment_settings(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    async with SessionLocal() as session:
        cards=(await session.execute(select(PaymentCard).order_by(PaymentCard.id.asc()))).scalars().all()
    ch=await get_setting_value('channel_url', '')
    channel_required=await get_setting_value('force_join_enabled', '1')
    payment_text=await get_setting_value('payment_text', 'Not set')
    info='💳 تنظیمات درگاه و Channel\n━━━━━━━━━━━━━━━━\n\n'
    info += f'📢 Channel اجباری: {ch or "Not set"}\n'
    info += f'👁 وضعیت عضویت اجباری: {"On" if channel_required == "1" else "Off"}\n\n'
    info += f'📝 متن پرداخت: {payment_text[:120]}\n\n'
    if cards:
        info += '💳 کارت‌های ثبت‌شده:\n'
        for c in cards:
            status='🟢 Enabled' if c.is_active else '🔴 Disabled'
            scope = 'نماینده‌ها' if c.server_type == 'reseller' else f'سرور: {c.server_id or c.server_type}'
            reviewer = getattr(c, 'reviewer_telegram_id', None) or 'ادمین‌های اصلی'
            info += f'#{c.id} | {status} | {c.card_number} | {c.owner_name} | {scope} | تاییدکننده: {reviewer}\n'
    else:
        info += 'هنوز شماره کارتی Not set است.'
    rows=[
        [InlineKeyboardButton(text='➕ افزودن شماره کارت سرویس‌ها', callback_data='paycard:add')],
        [InlineKeyboardButton(text='➕ افزودن کارت مخصوص نماینده‌ها', callback_data='paycard:add_reseller')],
        [InlineKeyboardButton(text='📢 تغییر Channel اجباری', callback_data='channel:set'), InlineKeyboardButton(text='👁 On/Off عضویت', callback_data='channel:toggle_required')],
        [InlineKeyboardButton(text='📝 تغییر متن پرداخت', callback_data='payment_text:set')],
    ]
    for c in cards:
        rows.append([InlineKeyboardButton(text=f'💳 کارت #{c.id}', callback_data=f'paycard:detail:{c.id}')])
    rows.append([back_button('admin:sales_section')])
    await edit_or_answer(callback, info, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await callback.answer()

@router.callback_query(F.data == 'paycard:add')
async def paycard_add(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear(); await state.update_data(card_scope='server'); await state.set_state(PaymentCardConfig.card_number)
    await edit_or_answer(callback, '💳 شماره کارت را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]])); await callback.answer()


@router.callback_query(F.data == 'paycard:add_reseller')
async def paycard_add_reseller(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear(); await state.update_data(card_scope='reseller'); await state.set_state(PaymentCardConfig.card_number)
    await edit_or_answer(callback, '💳 شماره کارت مخصوص نماینده‌ها را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]])); await callback.answer()

@router.message(PaymentCardConfig.card_number)
async def paycard_number(message: Message, state: FSMContext):
    await state.update_data(card_number=message.text.strip())
    await state.set_state(PaymentCardConfig.owner_name)
    await ui_message(message, '👤 نام صاحب کارت را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]]))

@router.message(PaymentCardConfig.owner_name)
async def paycard_owner(message: Message, state: FSMContext):
    await state.update_data(owner_name=message.text.strip())
    await state.set_state(PaymentCardConfig.reviewer_telegram_id)
    await ui_message(
        message,
        '🔢 آیدی عددی تلگرام فردی که باید رسیدهای این کارت را دریافت و تایید کند وارد کنید.\n\n'
        'اگر عدد 0 را وارد کنید، رسیدها مثل قبل برای ادمین‌های اصلی ارسال می‌شوند.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]]),
    )

@router.message(PaymentCardConfig.reviewer_telegram_id)
async def paycard_reviewer(message: Message, state: FSMContext):
    raw = (message.text or '').strip()
    try:
        reviewer_telegram_id = int(raw)
    except Exception:
        await ui_message(message, '❌ فقط آیدی عددی تلگرام را وارد کنید؛ یا برای ادمین‌های اصلی عدد 0 را بفرستید.')
        return
    if reviewer_telegram_id < 0:
        await ui_message(message, '❌ آیدی عددی نمی‌تواند منفی باشد.')
        return
    await state.update_data(reviewer_telegram_id=reviewer_telegram_id)
    data = await state.get_data()
    if data.get('card_scope') == 'reseller':
        async with SessionLocal() as session:
            session.add(PaymentCard(
                server_id=None,
                server_type='reseller',
                card_number=data['card_number'],
                owner_name=data['owner_name'],
                reviewer_telegram_id=(reviewer_telegram_id or None),
                is_active=True,
            ))
            await session.commit()
        await state.clear()
        await ui_message(message, '✅ کارت مخصوص نماینده‌ها ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]]))
        return
    async with SessionLocal() as session:
        all_servers=(await session.execute(select(Server).where(Server.is_active == True))).scalars().all()
        servers=[s for s in all_servers if ((s.meta or {}).get('scope') or 'public') in {'public', 'all'}]
    if not servers:
        await ui_message(message, 'هیچ سرور فعال برای فروش عمومی ثبت نشده است.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]])); await state.clear(); return
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=s.name, callback_data=f'paycard:server:{s.id}')] for s in servers] + [[back_button('admin:payment_channel')]])
    await state.set_state(PaymentCardConfig.server_id)
    await ui_message(message, 'این شماره کارت برای کدوم سرور استفاده بشه؟', reply_markup=kb)

@router.callback_query(F.data.startswith('paycard:server:'))
async def paycard_server(callback: CallbackQuery, state: FSMContext):
    data=await state.get_data(); sid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        server=await session.get(Server,sid)
        session.add(PaymentCard(server_id=sid, server_type=server.server_type, card_number=data['card_number'], owner_name=data['owner_name'], reviewer_telegram_id=(int(data.get('reviewer_telegram_id') or 0) or None), is_active=True))
        await session.commit()
    await state.clear(); await edit_or_answer(callback, '✅ شماره کارت برای سرور انتخاب‌شده ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]])); await callback.answer()


@router.message(F.text.startswith('https://t.me/'))
async def set_channel(message: Message):
    if not admin(message.from_user.id): return
    await set_value('channel_url', message.text.strip().replace(' ', ''))
    await ui_message(message, '✅ Channel ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))



@router.callback_query(F.data.startswith('paycard:detail:'))
async def paycard_detail(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        c=await session.get(PaymentCard, cid)
    if not c:
        await callback.answer('کارت پیدا نشد.', show_alert=True); return
    status='🟢 Enabled' if c.is_active else '🔴 Disabled'
    card_usage = 'نماینده‌ها' if c.server_type == 'reseller' else f'سرور {c.server_id or c.server_type}'
    text=(
        '💳 مدیریت شماره کارت\n━━━━━━━━━━━━━━━━\n\n'
        f'🆔 شناسه: {c.id}\n'
        f'💳 شماره کارت: {c.card_number}\n'
        f'👤 نام صاحب کارت: {c.owner_name}\n'
        f'🔢 آیدی دریافت/تایید رسید: {getattr(c, "reviewer_telegram_id", None) or "ادمین‌های اصلی"}\n'
        f'🖥 کاربرد: {card_usage}\n'
        f'👁 وضعیت: {status}'
    )
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✏️ تغییر شماره کارت', callback_data=f'paycard:edit:number:{cid}')],
        [InlineKeyboardButton(text='✏️ تغییر نام صاحب کارت', callback_data=f'paycard:edit:owner:{cid}')],
        [InlineKeyboardButton(text='🔢 تغییر آیدی دریافت رسید', callback_data=f'paycard:edit:reviewer:{cid}')],
        [InlineKeyboardButton(text='👁 Enabled/Disabled', callback_data=f'paycard:toggle:{cid}')],
        [InlineKeyboardButton(text='🗑 حذف کارت', callback_data=f'paycard:delete:{cid}')],
        [back_button('admin:payment_channel')],
    ])
    await edit_or_answer(callback, text, reply_markup=kb); await callback.answer()

@router.callback_query(F.data.startswith('paycard:edit:'))
async def paycard_edit_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    _,_,field,cid=callback.data.split(':')
    await state.clear()
    await state.update_data(edit_card_id=int(cid), edit_card_field=field)
    await state.set_state(PaymentCardConfig.edit_value)
    label = 'شماره کارت جدید' if field == 'number' else ('آیدی عددی جدید دریافت رسید (0 = ادمین‌های اصلی)' if field == 'reviewer' else 'نام صاحب کارت جدید')
    await edit_or_answer(callback, f'{label} را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'paycard:detail:{cid}')]]))
    await callback.answer()

@router.message(PaymentCardConfig.edit_value)
async def paycard_edit_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data=await state.get_data(); cid=int(data.get('edit_card_id')); field=data.get('edit_card_field')
    async with SessionLocal() as session:
        c=await session.get(PaymentCard, cid)
        if c:
            if field == 'number':
                c.card_number=message.text.strip()
            elif field == 'reviewer':
                try:
                    reviewer_id = int((message.text or '').strip())
                except Exception:
                    await ui_message(message, '❌ فقط آیدی عددی را وارد کنید یا عدد 0 را بفرستید.')
                    return
                if reviewer_id < 0:
                    await ui_message(message, '❌ آیدی عددی نمی‌تواند منفی باشد.')
                    return
                c.reviewer_telegram_id = reviewer_id or None
            else:
                c.owner_name=message.text.strip()
            await session.commit()
    await state.clear()
    await ui_message(message, '✅ تغییرات کارت ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'paycard:detail:{cid}')]]))

@router.callback_query(F.data.startswith('paycard:toggle:'))
async def paycard_toggle(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        c=await session.get(PaymentCard, cid)
        if c:
            c.is_active=not c.is_active
            await session.commit()
    await paycard_detail(callback)

@router.callback_query(F.data.startswith('paycard:delete:'))
async def paycard_delete_ask(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cid=int(callback.data.split(':')[-1])
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ بله، کارت حذف شود', callback_data=f'paycard:delete_confirm:{cid}')],
        [back_button(f'paycard:detail:{cid}')],
    ])
    await edit_or_answer(callback, '⚠️ مطمئنی می‌خواهی این کارت حذف شود؟', reply_markup=kb); await callback.answer()

@router.callback_query(F.data.startswith('paycard:delete_confirm:'))
async def paycard_delete(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cid=int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        c=await session.get(PaymentCard, cid)
        if c:
            await session.delete(c)
            await session.commit()
    await edit_or_answer(callback, '✅ کارت حذف شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]]))
    await callback.answer()

@router.callback_query(F.data == 'channel:toggle_required')
async def channel_toggle_required(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cur=await get_setting_value('force_join_enabled', '1')
    await set_value('force_join_enabled', '0' if cur == '1' else '1')
    await payment_settings(callback)

@router.callback_query(F.data == 'payment_text:set')
async def payment_text_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear(); await state.set_state(PaymentTextConfig.text)
    await edit_or_answer(callback, '📝 متن پرداخت جدید را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]]))
    await callback.answer()

@router.message(PaymentTextConfig.text)
async def payment_text_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await set_value('payment_text', message.text.strip())
    await state.clear()
    await ui_message(message, '✅ متن پرداخت ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:payment_channel')]]))

def _private_message_confirm_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text='✅ ارسال پیام', callback_data='private_message:send'),
            InlineKeyboardButton(text='✏️ تغییر پیام', callback_data='private_message:edit_message'),
        ],
        [InlineKeyboardButton(text='🔢 تغییر آیدی عددی', callback_data='private_message:edit_target')],
        [back_button('admin:user_interaction')],
    ])


async def _private_target_label(telegram_id: int) -> str:
    async with SessionLocal() as session:
        user = (await session.execute(select(User).where(User.telegram_id == telegram_id))).scalar_one_or_none()
    if not user:
        return str(telegram_id)
    username = f'@{user.username}' if user.username else 'بدون یوزرنیم'
    name = user.full_name or 'بدون نام'
    return f'{name} | {username} | {telegram_id}'


@router.message(F.text == BTN_PRIVATE_MESSAGE)
@router.callback_query(F.data == CB_PRIVATE_MESSAGE)
async def private_message_start(event, state: FSMContext):
    if not admin(event.from_user.id): return
    await state.clear()
    await state.set_state(PrivateMessageFlow.telegram_id)
    text = (
        '✉️ ارسال پیام خصوصی\n\n'
        'آیدی عددی تلگرام کاربر را وارد کنید.\n'
        'برای ارسال پیام، وجود یوزرنیم لازم نیست.\n\n'
        'مثال: 123456789'
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]])
    if isinstance(event, CallbackQuery):
        await edit_or_answer(event, text, reply_markup=kb)
        await event.answer()
    else:
        await ui_message(event, text, reply_markup=kb)


@router.message(PrivateMessageFlow.telegram_id)
async def private_message_target(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    raw = (message.text or '').strip()
    if not raw.isdigit() or int(raw) <= 0:
        await ui_message(
            message,
            '❌ آیدی نامعتبر است. فقط آیدی عددی مثبت تلگرام را وارد کنید.\nمثال: 123456789',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]),
        )
        return
    telegram_id = int(raw)
    await state.update_data(target_telegram_id=telegram_id)
    await state.set_state(PrivateMessageFlow.message)
    label = await _private_target_label(telegram_id)
    await ui_message(
        message,
        f'✅ گیرنده: {label}\n\nحالا پیامی که می‌خواهید برای کاربر ارسال شود را بفرستید.\nمتن، عکس، ویدیو، فایل و سایر پیام‌های قابل Copy در تلگرام پشتیبانی می‌شوند.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text='🔢 تغییر آیدی عددی', callback_data='private_message:edit_target')],
            [back_button('admin:user_interaction')],
        ]),
    )


@router.message(PrivateMessageFlow.message)
async def private_message_capture(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    telegram_id = data.get('target_telegram_id')
    if not telegram_id:
        await state.set_state(PrivateMessageFlow.telegram_id)
        await ui_message(message, '❌ آیدی گیرنده پیدا نشد. دوباره آیدی عددی کاربر را وارد کنید.')
        return
    await state.update_data(source_chat_id=message.chat.id, source_message_id=message.message_id)
    label = await _private_target_label(int(telegram_id))
    preview = ''
    if message.text:
        compact = message.text.strip()
        if len(compact) > 500:
            compact = compact[:500] + '…'
        preview = f'\n\n📝 متن:\n{compact}'
    elif message.caption:
        compact = message.caption.strip()
        if len(compact) > 500:
            compact = compact[:500] + '…'
        preview = f'\n\n📝 کپشن:\n{compact}'
    else:
        preview = '\n\n📎 پیام غیرمتنی ثبت شد.'
    # Keep the admin's source message intact until confirmation because the
    # delivery step uses Telegram copy_message with this exact message_id.
    # The confirmation itself MUST become the active UI message. Otherwise
    # FreshCallbackOnlyMiddleware treats its inline buttons as stale and drops
    # private_message:send before this module ever receives the callback.
    await delete_active_ui_message(message.bot, message.chat.id, exclude_message_id=message.message_id)
    confirmation = await message.answer(
        f'✉️ پیام خصوصی آماده ارسال است.\n\n👤 گیرنده: {label}{preview}\n\nارسال شود؟',
        reply_markup=_private_message_confirm_kb(),
    )
    remember_ui_message(confirmation.chat.id, confirmation.message_id)


@router.callback_query(F.data == 'private_message:edit_target')
async def private_message_edit_target(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(PrivateMessageFlow.telegram_id)
    await edit_or_answer(
        callback,
        '🔢 آیدی عددی جدید کاربر را وارد کنید:',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]),
    )
    await callback.answer()


@router.callback_query(F.data == 'private_message:edit_message')
async def private_message_edit_message(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    data = await state.get_data()
    if not data.get('target_telegram_id'):
        await state.set_state(PrivateMessageFlow.telegram_id)
        await edit_or_answer(callback, '🔢 ابتدا آیدی عددی کاربر را وارد کنید:')
    else:
        await state.set_state(PrivateMessageFlow.message)
        await edit_or_answer(
            callback,
            '✏️ پیام جدید را ارسال کنید:',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]),
        )
    await callback.answer()


@router.callback_query(F.data.startswith('private_admin:reply:'))
async def private_message_quick_reply(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id):
        return
    try:
        telegram_id = int((callback.data or '').rsplit(':', 1)[-1])
    except (TypeError, ValueError):
        await callback.answer('آیدی کاربر نامعتبر است.', show_alert=True)
        return
    if telegram_id <= 0:
        await callback.answer('آیدی کاربر نامعتبر است.', show_alert=True)
        return

    await state.clear()
    await state.update_data(target_telegram_id=telegram_id)
    await state.set_state(PrivateMessageFlow.message)
    label = await _private_target_label(telegram_id)

    # The reply notification is proactive and may not be the owner's active UI
    # message. Create a fresh active prompt instead of editing the notification.
    await delete_active_ui_message(callback.bot, callback.from_user.id)
    prompt = await callback.bot.send_message(
        callback.from_user.id,
        f'✍️ پاسخ خصوصی برای کاربر:\n{label}\n\nپیام جدید را ارسال کنید:',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text='🔢 تغییر آیدی عددی', callback_data='private_message:edit_target')],
            [back_button('admin:user_interaction')],
        ]),
    )
    remember_ui_message(prompt.chat.id, prompt.message_id)
    await callback.answer('پیام پاسخ را ارسال کنید')


@router.callback_query(F.data == 'private_message:send')
async def private_message_send(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    data = await state.get_data()
    telegram_id = data.get('target_telegram_id')
    source_chat_id = data.get('source_chat_id')
    source_message_id = data.get('source_message_id')
    if not telegram_id or not source_chat_id or not source_message_id:
        await callback.answer('اطلاعات پیام کامل نیست. دوباره تلاش کنید.', show_alert=True)
        return
    try:
        await callback.bot.copy_message(
            chat_id=int(telegram_id),
            from_chat_id=int(source_chat_id),
            message_id=int(source_message_id),
            reply_markup=private_message_user_actions(callback.from_user.id),
        )
    except Exception as exc:
        await report_bot_error(
            callback.bot,
            exc,
            context=f'Admin private message delivery failed target_id={telegram_id}',
            event=callback,
        )
        err_text = str(exc).strip()
        if len(err_text) > 350:
            err_text = err_text[:350] + '…'
        await edit_or_answer(
            callback,
            '❌ ارسال پیام ناموفق بود.\n\n'
            'اگر کاربر ربات را Start نکرده باشد، ربات را Block کرده باشد یا Chat ID معتبر نباشد، تلگرام اجازه ارسال نمی‌دهد.\n\n'
            f'خطا: {err_text or type(exc).__name__}',
            reply_markup=_private_message_confirm_kb(),
        )
        await callback.answer('ارسال ناموفق بود', show_alert=True)
        return
    label = await _private_target_label(int(telegram_id))
    await state.clear()
    await edit_or_answer(
        callback,
        f'✅ پیام خصوصی با موفقیت ارسال شد.\n\n👤 گیرنده: {label}',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]),
    )
    await callback.answer('پیام ارسال شد')


@router.message(F.text == BTN_USERS)
@router.callback_query(F.data == CB_USERS)
async def user_info_hint(event, state: FSMContext):
    if not admin(event.from_user.id): return
    await state.clear()
    await state.set_state(UserInfoLookup.telegram_id)
    target = event.message if isinstance(event, CallbackQuery) else event
    await ui_page(
        target,
        '👥 اطلاعات کاربران\n\nفقط آیدی عددی تلگرام کاربر را وارد کنید تا اطلاعات کامل نمایش داده شود.\nمثال: 123456789',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]])
    )
    if isinstance(event, CallbackQuery): await event.answer()


async def _send_user_info_by_numeric_id(message: Message, telegram_id: int, state: FSMContext | None = None):
    async with SessionLocal() as session:
        user = (await session.execute(select(User).where(User.telegram_id == telegram_id))).scalar_one_or_none()
        if not user:
            await ui_message(message, '❌ کاربری با این آیدی عددی پیدا نشد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))
            return
        active = (await session.execute(select(func.count(ClientService.id)).where(ClientService.user_id == user.id, ClientService.is_active == True))).scalar() or 0
        total_services = (await session.execute(select(func.count(ClientService.id)).where(ClientService.user_id == user.id))).scalar() or 0
        orders_count = (await session.execute(select(func.count(Order.id)).where(Order.user_id == user.id))).scalar() or 0
        paid_amount = (await session.execute(select(func.coalesce(func.sum(Order.amount_irt), 0)).where(Order.user_id == user.id, Order.status == 'paid'))).scalar() or 0
        reseller = (await session.execute(select(ResellerAccount).where(ResellerAccount.user_id == user.id))).scalar_one_or_none()
        services = (await session.execute(select(ClientService).where(ClientService.user_id == user.id).order_by(ClientService.id.desc()))).scalars().all()
        server_ids = {int(svc.server_id) for svc in services if getattr(svc, 'server_id', None)}
        server_map = {}
        if server_ids:
            server_rows = (await session.execute(select(Server).where(Server.id.in_(server_ids)))).scalars().all()
            server_map = {int(row.id): row for row in server_rows}
        xui_services = [
            svc for svc in services
            if getattr(svc, 'server_id', None)
            and str(getattr(server_map.get(int(svc.server_id)), 'server_type', '') or '').lower() == 'xui'
            and (getattr(svc, 'xui_email', None) or getattr(svc, 'client_username', None))
        ]
    if state:
        await state.clear()
    joined = fa_date(user.joined_at, empty='-') if user.joined_at else '-'
    reseller_text = 'ندارد'
    if reseller:
        reseller_text = 'فعال' if reseller.is_active else 'غیرفعال'
        if reseller.expires_at:
            reseller_text += f' | انقضا: {fa_date(reseller.expires_at)}'
    username = f'@{user.username}' if user.username else 'ندارد'
    text = (
        '👤 اطلاعات کامل کاربر\n'
        '━━━━━━━━━━━━━━━━\n'
        f'🔢 آیدی عددی: <code>{user.telegram_id}</code>\n'
        f'🆔 یوزرنیم: {username}\n'
        f'👤 نام: {user.full_name or "-"}\n'
        f'🚫 مسدود: {"بله" if user.is_blocked else "خیر"}\n'
        f'✅ قوانین: {"پذیرفته" if user.accepted_rules else "نپذیرفته"}\n'
        f'📅 عضویت: {joined}\n\n'
        '💰 کیف پول‌ها\n'
        f'▫️ اصلی: {int(user.wallet_balance or 0):,} تومان\n'
        f'▫️ V2Ray: {int(user.wallet_v2ray_balance or 0):,} تومان\n'
        f'▫️ OpenVPN: {int(user.wallet_openvpn_balance or 0):,} تومان\n\n'
        '📦 سرویس‌ها و خریدها\n'
        f'▫️ سرویس فعال: {active}\n'
        f'▫️ کل سرویس‌ها: {total_services}\n'
        f'▫️ تعداد سفارش‌ها: {orders_count}\n'
        f'▫️ مجموع پرداخت موفق: {int(paid_amount or 0):,} تومان\n\n'
        f'🤝 نمایندگی: {reseller_text}'
    )
    user_rows = []
    if xui_services:
        user_rows.append([InlineKeyboardButton(text=f'🖥 مدیریت HWID سرویس‌ها ({len(xui_services)})', callback_data=f'admin:hwid_user:{user.id}')])
    user_rows.append([back_button('admin:user_interaction')])
    await ui_message(message, text, parse_mode='HTML', reply_markup=InlineKeyboardMarkup(inline_keyboard=user_rows))


@router.message(UserInfoLookup.telegram_id)
async def user_info_by_state(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    raw = (message.text or '').strip()
    if not raw.isdigit():
        await ui_message(message, '❌ فقط آیدی عددی تلگرام کاربر را وارد کنید. جستجو با یوزرنیم غیرفعال شد.')
        return
    await _send_user_info_by_numeric_id(message, int(raw), state)


@router.message(F.text.startswith('user '))
async def user_info(message: Message):
    if not admin(message.from_user.id): return
    key = message.text.replace('user ', '').strip()
    if not key.isdigit():
        await ui_message(message, '❌ اطلاعات کاربران فقط با آیدی عددی قابل جستجو است. مثال:\nuser 123456789', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))
        return
    await _send_user_info_by_numeric_id(message, int(key), None)



def _admin_hwid_time(value) -> str:
    try:
        raw = int(value or 0)
        if raw <= 0:
            return '-'
        if raw > 10_000_000_000:
            raw //= 1000
        return datetime.fromtimestamp(raw).strftime('%Y-%m-%d %H:%M')
    except Exception:
        return '-'


def _admin_hwid_device_label(row: dict) -> str:
    model = str(row.get('deviceModel') or '').strip()
    os_name = str(row.get('deviceOs') or '').strip()
    os_version = str(row.get('osVersion') or '').strip()
    ua = str(row.get('userAgent') or '').strip()
    label = model or 'Unknown device'
    os_text = ' '.join(x for x in (os_name, os_version) if x)
    if os_text:
        label += f' · {os_text}'
    elif ua:
        label += f' · {ua[:28]}'
    return label[:56]


@router.callback_query(F.data.startswith('admin:hwid_user:'))
async def admin_hwid_user_services(callback: CallbackQuery):
    if not admin(callback.from_user.id):
        return
    try:
        user_id = int((callback.data or '').split(':')[-1])
    except Exception:
        await callback.answer('درخواست نامعتبر است.', show_alert=True)
        return
    async with SessionLocal() as session:
        user = await session.get(User, user_id)
        services = (await session.execute(
            select(ClientService).where(ClientService.user_id == user_id).order_by(ClientService.id.desc())
        )).scalars().all()
        server_ids = {int(s.server_id) for s in services if getattr(s, 'server_id', None)}
        server_map = {}
        if server_ids:
            rows = (await session.execute(select(Server).where(Server.id.in_(server_ids)))).scalars().all()
            server_map = {int(row.id): row for row in rows}
    if not user:
        await callback.answer('کاربر پیدا نشد.', show_alert=True)
        return
    xui_services = [
        svc for svc in services
        if getattr(svc, 'server_id', None)
        and str(getattr(server_map.get(int(svc.server_id)), 'server_type', '') or '').lower() == 'xui'
        and (getattr(svc, 'xui_email', None) or getattr(svc, 'client_username', None))
    ]
    rows = []
    for svc in xui_services[:30]:
        name = str(svc.client_username or svc.xui_email or f'Service #{svc.id}')
        state_icon = '🟢' if svc.is_active else '⚪️'
        rows.append([InlineKeyboardButton(text=f'{state_icon} {name[:42]}', callback_data=f'admin:hwid_svc:{svc.id}')])
    if not rows:
        rows.append([InlineKeyboardButton(text='هیچ سرویس 3x-ui دارای HWID پیدا نشد', callback_data='noop')])
    rows.append([back_button('admin:user_interaction')])
    label = f'@{user.username}' if user.username else str(user.telegram_id)
    await edit_or_answer(
        callback,
        f'🖥 مدیریت HWID کاربر\n\n👤 {label}\nیک سرویس را انتخاب کنید:',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


async def _render_admin_hwid_service(callback: CallbackQuery, service_id: int) -> bool:
    async with SessionLocal() as session:
        svc = await session.get(ClientService, service_id)
        server = await session.get(Server, svc.server_id) if svc and svc.server_id else None
        plan = await session.get(Plan, svc.plan_id) if svc and svc.plan_id else None
    if not svc or not server or str(server.server_type or '').lower() != 'xui':
        await callback.answer('سرویس 3x-ui پیدا نشد.', show_alert=True)
        return False
    email = str(svc.xui_email or svc.client_username or '').strip()
    if not email:
        await callback.answer('شناسه کلاینت در پنل ثبت نشده است.', show_alert=True)
        return False
    try:
        status = await XuiService().get_client_hwids(server, email)
    except Exception as exc:
        await handle_user_facing_error(callback, exc, context='Admin HWID device list failed')
        return False
    devices = list(status.get('devices') or [])
    limit = max(int(status.get('limit') or 0), 0)
    used = int(status.get('used') or len(devices))
    remaining = status.get('remaining')
    plan_limit = max(int(getattr(plan, 'hwid_limit', 0) or 0), 0) if plan else 0
    lines = [
        '🖥 مدیریت HWID سرویس',
        '━━━━━━━━━━━━━━',
        f'👤 Client: {email}',
        f'📦 Plan: {getattr(plan, "title", None) or "-"}',
        f'🔒 Plan limit: {"نامحدود" if plan_limit <= 0 else plan_limit}',
        f'🔒 Panel limit: {"نامحدود" if limit <= 0 else limit}',
        f'📱 Registered: {used}',
        f'🟢 Remaining: {"نامحدود" if limit <= 0 else max(int(remaining or 0), 0)}',
        '',
    ]
    if devices:
        lines.append('دستگاه‌ها:')
        for idx, row in enumerate(devices[:12], 1):
            lines.append(f'{idx}) {_admin_hwid_device_label(row)} | آخرین اتصال: {_admin_hwid_time(row.get("lastSeen"))}')
    else:
        lines.append('هیچ دستگاهی ثبت نشده است.')
    buttons = []
    for row in devices[:8]:
        try:
            device_id = int(row.get('id') or 0)
        except Exception:
            device_id = 0
        if device_id > 0:
            buttons.append([InlineKeyboardButton(text=f'🗑 {_admin_hwid_device_label(row)}', callback_data=f'admin:hwid_del:{service_id}:{device_id}')])
    if devices:
        buttons.append([InlineKeyboardButton(text='🧹 پاک کردن همه دستگاه‌ها', callback_data=f'admin:hwid_clear:{service_id}')])
    buttons.append([InlineKeyboardButton(text='🔄 بروزرسانی', callback_data=f'admin:hwid_svc:{service_id}')])
    buttons.append([InlineKeyboardButton(text='🔙 سرویس‌های HWID کاربر', callback_data=f'admin:hwid_user:{svc.user_id}')])
    await edit_or_answer(callback, '\n'.join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    return True


@router.callback_query(F.data.startswith('admin:hwid_svc:'))
async def admin_hwid_service(callback: CallbackQuery):
    if not admin(callback.from_user.id):
        return
    try:
        service_id = int((callback.data or '').split(':')[-1])
    except Exception:
        await callback.answer('درخواست نامعتبر است.', show_alert=True)
        return
    if await _render_admin_hwid_service(callback, service_id):
        await callback.answer()


@router.callback_query(F.data.startswith('admin:hwid_del:'))
async def admin_hwid_delete_device(callback: CallbackQuery):
    if not admin(callback.from_user.id):
        return
    try:
        parts = (callback.data or '').split(':')
        service_id, device_id = int(parts[-2]), int(parts[-1])
    except Exception:
        await callback.answer('درخواست نامعتبر است.', show_alert=True)
        return
    async with SessionLocal() as session:
        svc = await session.get(ClientService, service_id)
        server = await session.get(Server, svc.server_id) if svc and svc.server_id else None
    if not svc or not server or str(server.server_type or '').lower() != 'xui':
        await callback.answer('سرویس 3x-ui پیدا نشد.', show_alert=True)
        return
    try:
        await XuiService().delete_client_hwid(server, svc.xui_email or svc.client_username, device_id)
    except Exception as exc:
        await handle_user_facing_error(callback, exc, context='Admin HWID device delete failed')
        return
    await _render_admin_hwid_service(callback, service_id)
    await callback.answer('✅ دستگاه HWID حذف شد')


@router.callback_query(F.data.startswith('admin:hwid_clear:'))
async def admin_hwid_clear_prompt(callback: CallbackQuery):
    if not admin(callback.from_user.id):
        return
    try:
        service_id = int((callback.data or '').split(':')[-1])
    except Exception:
        await callback.answer('درخواست نامعتبر است.', show_alert=True)
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ تایید پاک‌سازی HWID', callback_data=f'admin:hwid_clear_confirm:{service_id}')],
        [InlineKeyboardButton(text='❌ انصراف', callback_data=f'admin:hwid_svc:{service_id}')],
    ])
    await edit_or_answer(callback, '⚠️ همه دستگاه‌های HWID این سرویس پاک شوند؟\n\nپس از پاک‌سازی، دستگاه بعدی هنگام دریافت Subscription دوباره ثبت می‌شود.', reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith('admin:hwid_clear_confirm:'))
async def admin_hwid_clear_confirm(callback: CallbackQuery):
    if not admin(callback.from_user.id):
        return
    try:
        service_id = int((callback.data or '').split(':')[-1])
    except Exception:
        await callback.answer('درخواست نامعتبر است.', show_alert=True)
        return
    async with SessionLocal() as session:
        svc = await session.get(ClientService, service_id)
        server = await session.get(Server, svc.server_id) if svc and svc.server_id else None
    if not svc or not server or str(server.server_type or '').lower() != 'xui':
        await callback.answer('سرویس 3x-ui پیدا نشد.', show_alert=True)
        return
    try:
        await XuiService().clear_client_hwids(server, svc.xui_email or svc.client_username)
    except Exception as exc:
        await handle_user_facing_error(callback, exc, context='Admin HWID clear failed')
        return
    await _render_admin_hwid_service(callback, service_id)
    await callback.answer('✅ همه HWIDها پاک شدند')

def buttons_kb(bot_enabled='1', test_enabled='1', test_visible='1'):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text=f'🤖 ربات: {"On" if bot_enabled == "1" else "Off"}', callback_data='buttons:toggle_bot'),
            InlineKeyboardButton(text=f'🎁 اکانت تست: {"On" if test_enabled == "1" else "Off"}', callback_data='buttons:toggle_test'),
        ],
        [
            InlineKeyboardButton(text=f'👁 دکمه تست: {"نمایش" if test_visible == "1" else "حذف"}', callback_data='buttons:toggle_test_visible'),
            InlineKeyboardButton(text='⚙️ تنظیمات تست', callback_data='buttons:test_config'),
        ],
        [InlineKeyboardButton(text='🌐 وب سایت', callback_data='admin:website_settings')],
        [InlineKeyboardButton(text='🔙 بازگشت', callback_data='admin:bot_settings')],
    ])

@router.message(F.text == BTN_BUTTONS)
@router.callback_query(F.data == CB_BUTTONS)
async def buttons_menu(event):
    if not admin(event.from_user.id): return
    bot_enabled = await get_setting_value('bot_enabled', '1')
    test_enabled = await get_setting_value('test_account_enabled', '1')
    test_visible = await get_setting_value('test_account_button_visible', '1')
    text = '🔘 مدیریت دکمه‌ها و اکانت تست\n\nاز این بخش می‌توانید اکانت تست را On/Off کنید و مشخص کنید از کدام سرور و Inbound ساخته شود.'
    if isinstance(event, CallbackQuery):
        await edit_or_answer(event, text, reply_markup=buttons_kb(bot_enabled, test_enabled, test_visible)); await event.answer()
    else:
        await event.answer(text, reply_markup=buttons_kb(bot_enabled, test_enabled, test_visible))

@router.callback_query(F.data == 'buttons:toggle_bot')
async def toggle_bot(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cur = await get_setting_value('bot_enabled', '1')
    await set_value('bot_enabled', '0' if cur == '1' else '1')
    await buttons_menu(callback)

@router.callback_query(F.data == 'buttons:toggle_test')
async def toggle_test(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cur = await get_setting_value('test_account_enabled', '1')
    await set_value('test_account_enabled', '0' if cur == '1' else '1')
    await buttons_menu(callback)

@router.callback_query(F.data == 'buttons:toggle_test_visible')
async def toggle_test_visible(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    cur = await get_setting_value('test_account_button_visible', '1')
    await set_value('test_account_button_visible', '0' if cur == '1' else '1')
    await buttons_menu(callback)


SERVICE_TYPE_ITEMS = {
    'v2ray': {
        'title': 'V2Ray / 3x-ui',
        'enabled_key': 'service_type_v2ray_enabled',
        'label_key': 'service_type_v2ray_label',
        'default_label': 'V2Ray',
    },
    'openvpn': {
        'title': 'OpenVPN - L2TP',
        'enabled_key': 'service_type_openvpn_enabled',
        'label_key': 'service_type_openvpn_label',
        'default_label': 'OpenVPN - L2TP',
    },
}

async def service_types_text() -> str:
    lines = [
        '🧩 تنظیمات نوع سرویس‌ها',
        '━━━━━━━━━━━━━━━━',
        '',
        'از این بخش می‌توانید گزینه‌های نوع سرویس در خرید را On/Off کنید یا متن دکمه‌ها را تغییر دهید.',
        '',
    ]
    for key, item in SERVICE_TYPE_ITEMS.items():
        enabled = await get_setting_value(item['enabled_key'], '1')
        label = await get_setting_value(item['label_key'], item['default_label'])
        lines.append(f'• {"🟢 Enabled" if enabled == "1" else "🔴 Disabled"} | {item["title"]}')
        lines.append(f'  متن دکمه: {label}')
    return '\n'.join(lines)

def service_types_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔵 V2Ray / 3x-ui', callback_data='stype:detail:v2ray')],
        [InlineKeyboardButton(text='🟣 OpenVPN - L2TP', callback_data='stype:detail:openvpn')],
        [back_button(CB_BUTTONS)],
    ])

async def service_type_detail_text(kind: str) -> str:
    item = SERVICE_TYPE_ITEMS.get(kind)
    if not item:
        return '❌ نوع سرویس پیدا نشد.'
    enabled = await get_setting_value(item['enabled_key'], '1')
    label = await get_setting_value(item['label_key'], item['default_label'])
    return (
        f'🧩 مدیریت نوع سرویس\n'
        f'━━━━━━━━━━━━━━━━\n\n'
        f'📌 نوع اصلی: {item["title"]}\n'
        f'🏷 متن دکمه خرید: {label}\n'
        f'👁 وضعیت نمایش در خرید: {"🟢 Enabled" if enabled == "1" else "🔴 Disabled"}\n\n'
        f'با Disabled کردن این گزینه، کاربر دیگر هنگام خرید این نوع سرویس را نمی‌بیند.'
    )

def service_type_detail_kb(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='👁 Enabled / Disabled', callback_data=f'stype:toggle:{kind}')],
        [InlineKeyboardButton(text='✏️ تغییر متن دکمه', callback_data=f'stype:rename:{kind}')],
        [back_button('admin:sales_section')],
    ])

@router.callback_query(F.data == 'buttons:service_types')
async def service_types_menu(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear()
    await edit_or_answer(callback, await service_types_text(), reply_markup=service_types_kb())
    await callback.answer()

@router.callback_query(F.data.startswith('stype:detail:'))
async def service_type_detail(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    kind = callback.data.split(':')[-1]
    await edit_or_answer(callback, await service_type_detail_text(kind), reply_markup=service_type_detail_kb(kind))
    await callback.answer()

@router.callback_query(F.data.startswith('stype:toggle:'))
async def service_type_toggle(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    kind = callback.data.split(':')[-1]
    item = SERVICE_TYPE_ITEMS.get(kind)
    if not item:
        await callback.answer('نوع سرویس پیدا نشد.', show_alert=True); return
    cur = await get_setting_value(item['enabled_key'], '1')
    await set_value(item['enabled_key'], '0' if cur == '1' else '1')
    await edit_or_answer(callback, await service_type_detail_text(kind), reply_markup=service_type_detail_kb(kind))
    await callback.answer('وضعیت تغییر کرد.')

@router.callback_query(F.data.startswith('stype:rename:'))
async def service_type_rename_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    kind = callback.data.split(':')[-1]
    item = SERVICE_TYPE_ITEMS.get(kind)
    if not item:
        await callback.answer('نوع سرویس پیدا نشد.', show_alert=True); return
    await state.clear()
    await state.update_data(service_type_kind=kind)
    await state.set_state(ServiceTypeConfig.value)
    current = await get_setting_value(item['label_key'], item['default_label'])
    await edit_or_answer(
        callback,
        f'✏️ متن جدید دکمه خرید را وارد کنید:\n\nمتن فعلی: {current}\n\nمثال: مولتی لوکیشن V2Ray',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'stype:detail:{kind}')]])
    )
    await callback.answer()

@router.message(ServiceTypeConfig.value)
async def service_type_rename_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    kind = data.get('service_type_kind')
    item = SERVICE_TYPE_ITEMS.get(kind)
    if not item:
        await state.clear()
        await ui_message(message, '❌ نوع سرویس پیدا نشد.', reply_markup=buttons_kb())
        return
    value = message.text.strip()
    if not value:
        await ui_message(message, '❌ متن نمی‌تواند خالی باشد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'stype:detail:{kind}')]]))
        return
    await set_value(item['label_key'], value[:80])
    await state.clear()
    await ui_message(message, '✅ متن نوع سرویس ذخیره شد.\n\n' + await service_type_detail_text(kind), reply_markup=service_type_detail_kb(kind))


async def _telegram_test_targets() -> list[dict]:
    raw = await get_setting_value('test_account_targets_json', '[]')
    try:
        rows = json.loads(raw or '[]')
    except Exception:
        rows = []
    normalized = []
    seen = set()
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                sid = int(row.get('server_id') or 0)
            except Exception:
                continue
            if sid <= 0 or sid in seen:
                continue
            ids = []
            for item in (row.get('inbound_ids') or []):
                try:
                    iid = int(item.get('id') if isinstance(item, dict) else item)
                except Exception:
                    continue
                if iid > 0 and iid not in ids:
                    ids.append(iid)
            normalized.append({'server_id': sid, 'inbound_ids': ids})
            seen.add(sid)
    if normalized:
        return normalized
    sid = await get_setting_value('test_account_server_id', '')
    if str(sid).isdigit():
        ids = [int(x) for x in re.split(r'[,\s]+', await get_setting_value('test_account_inbound_ids', '')) if x.isdigit()]
        return [{'server_id': int(sid), 'inbound_ids': ids}]
    return []


async def test_config_text() -> str:
    targets = await _telegram_test_targets()
    volume = await get_setting_value('test_account_volume_gb', '1')
    duration = await get_setting_value('test_account_duration_days', '1')
    lines = []
    if targets:
        async with SessionLocal() as session:
            for index, target in enumerate(targets, start=1):
                server = await session.get(Server, int(target['server_id']))
                if not server:
                    lines.append(f'{index}. Server #{target["server_id"]} (Not found)')
                    continue
                ids = target.get('inbound_ids') or []
                inbound_text = ','.join(str(x) for x in ids) if ids else ('بدون Inbound' if server.server_type == 'mikrotik' else 'Auto')
                lines.append(f'{index}. {server.name} | {server.server_type} | {inbound_text}')
    server_text = '\n'.join(lines) if lines else 'Not set'
    return (
        '🎁 تنظیمات اکانت تست\n'
        '━━━━━━━━━━━━━━━━\n\n'
        f'🖥 سرورهای انتخاب‌شده: {len(targets)}\n{server_text}\n\n'
        f'💾 حجم هر اکانت: {volume} گیگ\n'
        f'📅 مدت هر اکانت: {duration} روز\n\n'
        'ℹ️ انتخاب چند سرور و Inbound مستقل هر سرور از Web Admin → Test Account انجام می‌شود.'
    )


def test_config_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🖥 انتخاب سریع یک سرور', callback_data='testcfg:server')],
        [InlineKeyboardButton(text='💾 تغییر حجم', callback_data='testcfg:volume')],
        [InlineKeyboardButton(text='📅 تغییر مدت', callback_data='testcfg:duration')],
        [InlineKeyboardButton(text='♻️ ریست دریافت‌کنندگان تست', callback_data='testcfg:reset_all')],
        [back_button(CB_BUTTONS)],
    ])


@router.callback_query(F.data == 'testcfg:reset_all')
async def test_config_reset_all_confirm(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    async with SessionLocal() as session:
        count = (await session.execute(select(func.count(TestAccountUsage.id)))).scalar_one()
    text = (
        '⚠️ <b>ریست اکانت‌های تست</b>\n'
        '━━━━━━━━━━━━━━━━\n\n'
        f'👥 تعداد کاربرانی که قبلاً اکانت تست گرفته‌اند: <b>{count}</b>\n\n'
        'با تایید این گزینه، همه این کاربران می‌توانند دوباره اکانت تست دریافت کنند.\n\n'
        'آیا مطمئن هستید؟'
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ بله، ریست کن', callback_data='testcfg:reset_all_confirm')],
        [InlineKeyboardButton(text='❌ انصراف', callback_data='buttons:test_config')],
    ])
    await edit_or_answer(callback, text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data == 'testcfg:reset_all_confirm')
async def test_config_reset_all_do(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    async with SessionLocal() as session:
        count = (await session.execute(select(func.count(TestAccountUsage.id)))).scalar_one()
        await session.execute(delete(TestAccountUsage))
        await session.commit()
    text = (
        '✅ <b>ریست انجام شد</b>\n'
        '━━━━━━━━━━━━━━━━\n\n'
        f'♻️ تعداد <b>{count}</b> رکورد دریافت اکانت تست ریست شد.\n'
        'از این به بعد همه کاربران می‌توانند دوباره اکانت تست بگیرند.'
    )
    await edit_or_answer(callback, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('buttons:test_config')]]))
    await callback.answer('ریست شد.')

@router.callback_query(F.data == 'buttons:test_config')
async def test_config_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear()
    await edit_or_answer(callback, await test_config_text(), reply_markup=test_config_kb())
    await callback.answer()

@router.callback_query(F.data == 'testcfg:server')
async def test_config_server_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    async with SessionLocal() as session:
        all_servers = (await session.execute(select(Server).where(Server.is_active == True).order_by(Server.id.asc()))).scalars().all()
        servers = [s for s in all_servers if (s.meta or {}).get('scope') != 'reseller' and s.server_type in {'xui', 'pasarguard', 'nx', 'rebecca', 'mikrotik'}]
    if not servers:
        await callback.answer('هیچ سرور فعالی برای اکانت تست ثبت نشده است.', show_alert=True); return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f'{s.name} | {s.server_type} | ID {s.id}', callback_data=f'testcfg:server_pick:{s.id}')]
        for s in servers
    ] + [[back_button('buttons:test_config')]])
    await edit_or_answer(
        callback,
        '🖥 انتخاب سریع سرور اکانت تست\n\nاین گزینه تنظیم Multi-Server فعلی را با همین یک سرور جایگزین می‌کند. برای انتخاب چند سرور از Web Admin → Test Account استفاده کنید:',
        reply_markup=kb,
    )
    await callback.answer()


@router.callback_query(F.data.startswith('testcfg:server_pick:'))
async def test_config_server_pick(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    sid = callback.data.split(':')[-1]
    inbound_ids = []
    async with SessionLocal() as session:
        server = await session.get(Server, int(sid)) if str(sid).isdigit() else None
        if not server or not server.is_active:
            await callback.answer('سرور در دسترس نیست.', show_alert=True); return
        if server.server_type == 'xui':
            try:
                ok, rows = await XuiService().test_server(server)
                if ok:
                    for row in rows or []:
                        try:
                            iid = int(row.get('id')) if isinstance(row, dict) else int(row)
                        except Exception:
                            continue
                        if iid > 0 and iid not in inbound_ids:
                            inbound_ids.append(iid)
            except Exception:
                inbound_ids = []
        if server.server_type == 'rebecca':
            from app.services.rebecca_service import service_id
            try:
                inbound_ids = [service_id(server, [])]
            except ValueError:
                await callback.answer('Service پیش‌فرض Rebecca را در وب‌پنل تعیین کنید.', show_alert=True)
                return
        if server.server_type != 'mikrotik' and not inbound_ids:
            for item in ((server.meta or {}).get('inbound_ids') or []):
                try:
                    iid = int(item.get('id') if isinstance(item, dict) else item)
                except Exception:
                    continue
                if iid > 0 and iid not in inbound_ids:
                    inbound_ids.append(iid)
    await set_value('test_account_server_id', sid)
    await set_value('test_account_inbound_ids', ','.join(str(i) for i in inbound_ids))
    await set_value('test_account_targets_json', json.dumps([{'server_id': int(sid), 'inbound_ids': inbound_ids}], separators=(',', ':')))
    await edit_or_answer(callback, await test_config_text(), reply_markup=test_config_kb())
    await callback.answer('سرور اکانت تست ذخیره شد.')


@router.callback_query(F.data.in_({'testcfg:inbounds','testcfg:volume','testcfg:duration'}))
async def test_config_field_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    field = callback.data.split(':')[-1]
    await state.clear()
    await state.update_data(testcfg_field=field)
    if field == 'inbounds':
        await state.set_state(TestAccountConfig.inbound_ids)
        prompt = '🔢 Inbound ID های اکانت تست را با کاما وارد کنید. مثال:\n1,2,3'
    elif field == 'volume':
        await state.set_state(TestAccountConfig.volume)
        prompt = '💾 حجم اکانت تست را به گیگ وارد کنید (بدون سقف ۱ گیگ).\nمثال: 0.1 حدود ۱۰۰ مگابایت | 0.2 حدود ۲۰۰ مگابایت | 2.5 گیگ'
    else:
        await state.set_state(TestAccountConfig.duration)
        prompt = '📅 مدت اکانت تست را به روز وارد کنید:'
    await edit_or_answer(callback, prompt, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('buttons:test_config')]]))
    await callback.answer()

@router.message(TestAccountConfig.inbound_ids)
async def test_config_inbounds(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await set_value('test_account_inbound_ids', message.text.strip())
    await state.clear()
    await ui_message(message, '✅ Inbound اکانت تست ذخیره شد.', reply_markup=test_config_kb())

@router.message(TestAccountConfig.volume)
async def test_config_volume(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    try:
        value = format_gb_decimal(parse_positive_trial_gb(message.text or ''))
    except ValueError:
        await ui_message(message, '❌ حجم معتبر وارد کنید؛ مثل 0.1، 0.2، 1 یا 5 گیگ. حجم باید بزرگ‌تر از صفر باشد.')
        return
    await set_value('test_account_volume_gb', value)
    await state.clear()
    await ui_message(message, f'✅ حجم اکانت تست: {value} گیگ ذخیره شد.', reply_markup=test_config_kb())

@router.message(TestAccountConfig.duration)
async def test_config_duration(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await set_value('test_account_duration_days', message.text.strip())
    await state.clear()
    await ui_message(message, '✅ مدت اکانت تست ذخیره شد.', reply_markup=test_config_kb())

# Forwarded channel posts must use forward_message (not copy_message) to preserve
# the original Telegram channel attribution. Bot API forwardMessage cannot accept
# reply_markup, so the restart keyboard is delivered in a separate message.
@router.callback_query(F.data == CB_FORWARD_BROADCAST)
async def forward_broadcast_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id):
        return
    await state.set_state(ForwardBroadcastFlow.channel_post)
    await edit_or_answer(
        callback,
        '↪️ پست کانال را مستقیم به این ربات فوروارد کنید.\n'
        'پس از دریافت، پیش‌نمایش نمایش داده می‌شود و با تأیید شما برای کاربران ارسال خواهد شد.\n'
        'نکته: پست‌های دارای محافظت از فوروارد قابل ارسال نیستند.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]),
    )
    await callback.answer()


@router.message(ForwardBroadcastFlow.channel_post)
async def forward_broadcast_preview(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    origin = message.forward_origin
    origin_type = str(getattr(getattr(origin, 'type', None), 'value', getattr(origin, 'type', '')))
    if origin_type != 'channel':
        await ui_message(message, '❌ لطفاً یک پست را مستقیماً از کانال تلگرام فوروارد کنید؛ پیام معمولی یا فوروارد از کاربر قابل قبول نیست.')
        return
    if message.has_protected_content:
        await ui_message(message, '❌ این پست دارای محافظت محتواست و امکان فوروارد ندارد.')
        return

    # Keep two possible sources:
    # 1) the real channel post (best source: preserves the channel attribution/views),
    # 2) the copy the admin forwarded to the bot (fallback when the bot cannot access
    #    the original channel directly).
    origin_chat = getattr(origin, 'chat', None)
    origin_message_id = getattr(origin, 'message_id', None)
    await state.update_data(
        forward_chat_id=message.chat.id,
        forward_message_id=message.message_id,
        forward_origin_chat_id=getattr(origin_chat, 'id', None),
        forward_origin_message_id=origin_message_id,
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ تأیید و فوروارد همگانی', callback_data='forward_broadcast:send')],
        [InlineKeyboardButton(text='🔁 انتخاب پست دیگر', callback_data=CB_FORWARD_BROADCAST)],
        [back_button('admin:user_interaction')],
    ])
    await ui_message(message, '📨 پیش‌نمایش پست بالا دریافت شد.\n\n'
                     'با تأیید، همان پست همراه نام کانال برای کاربران فوروارد می‌شود و '
                     'دکمه «🔄 شروع مجدد ربات» در پیام جداگانه زیر آن قرار می‌گیرد.\n'
                     'تعداد بازدید کانال را خود تلگرام محاسبه می‌کند و افزایش View تضمین‌شده نیست.', reply_markup=kb)


async def _forward_with_flood_wait(bot, chat_id: int, from_chat_id: int, message_id: int):
    for attempt in range(3):
        try:
            return await bot.forward_message(chat_id=chat_id, from_chat_id=from_chat_id, message_id=message_id)
        except TelegramRetryAfter as exc:
            if attempt == 2:
                raise
            await asyncio.sleep(min(max(float(exc.retry_after), 1), 120) + 0.5)


async def _forward_with_source_fallback(
    bot,
    chat_id: int,
    from_chat_id: int,
    message_id: int,
    fallback_chat_id: int | None = None,
    fallback_message_id: int | None = None,
):
    try:
        return await _forward_with_flood_wait(bot, chat_id, from_chat_id, message_id), False
    except Exception as primary_exc:
        if (
            fallback_chat_id is None
            or fallback_message_id is None
            or (int(fallback_chat_id) == int(from_chat_id) and int(fallback_message_id) == int(message_id))
        ):
            raise
        logger.info(
            'Forward broadcast primary source failed; trying admin-forwarded fallback | target=%s source=%s/%s error=%r',
            chat_id, from_chat_id, message_id, primary_exc,
        )
        result = await _forward_with_flood_wait(
            bot, chat_id, int(fallback_chat_id), int(fallback_message_id)
        )
        return result, True


async def run_forward_broadcast(
    bot,
    admin_chat_id: int,
    from_chat_id: int,
    message_id: int,
    fallback_chat_id: int | None = None,
    fallback_message_id: int | None = None,
):
    sent = failed = restart_failed = fallback_used = 0
    restart_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')],
    ])
    async with SessionLocal() as session:
        user_ids = (await session.execute(
            select(User.telegram_id).where(User.is_blocked.is_(False)).order_by(User.id.asc())
        )).scalars().all()
    for user_id in dict.fromkeys(int(i) for i in user_ids if i):
        try:
            _, used_fallback = await _forward_with_source_fallback(
                bot,
                user_id,
                from_chat_id,
                message_id,
                fallback_chat_id=fallback_chat_id,
                fallback_message_id=fallback_message_id,
            )
            sent += 1
            if used_fallback:
                fallback_used += 1
        except Exception as exc:
            logger.warning(
                'Forward broadcast failed | target=%s source=%s/%s fallback=%s/%s error=%r',
                user_id, from_chat_id, message_id, fallback_chat_id, fallback_message_id, exc,
            )
            failed += 1
            continue
        try:
            await bot.send_message(user_id, 'برای بازگشت به ربات:', reply_markup=restart_kb)
        except TelegramRetryAfter as exc:
            await asyncio.sleep(min(max(float(exc.retry_after), 1), 120) + 0.5)
            try:
                await bot.send_message(user_id, 'برای بازگشت به ربات:', reply_markup=restart_kb)
            except Exception:
                restart_failed += 1
        except Exception:
            restart_failed += 1
        await asyncio.sleep(0.05)
    await bot.send_message(
        admin_chat_id,
        f'✅ فوروارد همگانی پایان یافت.\n\n👥 کاربران: {len(set(user_ids))}\n'
        f'✅ فوروارد موفق: {sent}\n❌ ناموفق: {failed}\n'
        f'↪️ استفاده از منبع جایگزین: {fallback_used}\n'
        f'⚠️ دکمه شروع مجدد ارسال نشد: {restart_failed}',
    )


@router.callback_query(F.data == 'forward_broadcast:send')
async def forward_broadcast_send(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id):
        return
    if await state.get_state() != ForwardBroadcastFlow.channel_post.state:
        await callback.answer('این پیش‌نمایش منقضی شده؛ دوباره پست را انتخاب کنید.', show_alert=True)
        return
    data = await state.get_data()
    forwarded_chat = data.get('forward_chat_id')
    forwarded_id = data.get('forward_message_id')
    origin_chat = data.get('forward_origin_chat_id')
    origin_id = data.get('forward_origin_message_id')
    if not forwarded_chat or not forwarded_id:
        await callback.answer('ابتدا پست کانال را فوروارد کنید.', show_alert=True)
        return

    # Never preflight the admin-forwarded copy back into the exact same private
    # chat. Telegram can reject that self-forward even though the same source is
    # perfectly valid when forwarded to other users. That false-negative was the
    # reason valid channel posts were repeatedly rejected with “pick another”.
    # If the original channel source is available, test that distinct source once.
    # If the bot cannot access the channel directly, silently fall back to the
    # message the admin already forwarded to the bot.
    source_chat = int(forwarded_chat)
    source_id = int(forwarded_id)
    fallback_chat = None
    fallback_id = None
    if origin_chat and origin_id:
        try:
            probe = await _forward_with_flood_wait(
                callback.bot, callback.from_user.id, int(origin_chat), int(origin_id)
            )
            source_chat = int(origin_chat)
            source_id = int(origin_id)
            fallback_chat = int(forwarded_chat)
            fallback_id = int(forwarded_id)
            try:
                await callback.bot.delete_message(callback.from_user.id, probe.message_id)
            except Exception:
                pass
        except Exception as exc:
            logger.info(
                'Original channel source is not directly accessible; using admin-forwarded copy | channel=%s/%s error=%r',
                origin_chat, origin_id, exc,
            )

    await state.clear()
    await edit_or_answer(callback, '⏳ ارسال گروهی شروع شد؛ گزارش پس از پایان ارسال خواهد شد.')
    asyncio.create_task(run_forward_broadcast(
        callback.bot,
        callback.from_user.id,
        source_chat,
        source_id,
        fallback_chat_id=fallback_chat,
        fallback_message_id=fallback_id,
    ))
    await callback.answer('فوروارد همگانی آغاز شد')


# Broadcast flow: stores all /start users from the users table and sends a preview before delivery.
@router.message(F.text == BTN_BROADCAST)
@router.callback_query(F.data == CB_BROADCAST)
async def broadcast_start(event, state: FSMContext):
    if not admin(event.from_user.id): return
    await state.set_state(BroadcastFlow.message)
    text='📢 متن پیام همگانی را وارد کنید:'
    if isinstance(event, CallbackQuery):
        await edit_or_answer(event, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]])); await event.answer()
    else:
        await event.answer(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))

@router.message(BroadcastFlow.message)
async def broadcast_preview(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await state.update_data(text=message.text)
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ ارسال کن', callback_data='broadcast:send'), InlineKeyboardButton(text='✏️ اصلاح کن', callback_data='broadcast:edit')],
        [back_button('admin:user_interaction')]
    ])
    await ui_message(message, '📢 پیش‌نمایش پیام همگانی:\n\n' + message.text + '\n\nارسال کنم یا اصلاح می‌کنید؟', reply_markup=kb)

@router.callback_query(F.data == 'broadcast:edit')
async def broadcast_edit(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(BroadcastFlow.message)
    await edit_or_answer(callback, '✏️ متن اصلاح‌شده را ارسال کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))
    await callback.answer()

async def finish_home_later(bot, chat_id: int, delay: int = 3):
    await asyncio.sleep(delay)
    await bot.send_message(chat_id, await get_setting_value('welcome_text', WELCOME_TEXT_DEFAULT), reply_markup=await main_menu_inline(True))

async def run_broadcast(bot, admin_chat_id: int, text: str):
    sent = failed = last_no = 0
    restart_kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='🔄 شروع مجدد', callback_data='restart:start')]])
    async with SessionLocal() as session:
        users=(await session.execute(select(User).where(User.is_blocked == False).order_by(User.id.asc()))).scalars().all()
    for idx, user in enumerate(users, start=1):
        last_no = idx
        try:
            await bot.send_message(user.telegram_id, text, reply_markup=restart_kb)
            sent += 1
            await asyncio.sleep(0.04)
        except Exception:
            failed += 1
    await bot.send_message(admin_chat_id, f'✅ ارسال پیام همگانی تمام شد.\n\n👥 کل کاربران: {len(users)}\n✅ ارسال موفق: {sent}\n❌ ناموفق: {failed}\n🔢 آخرین شماره بررسی‌شده: {last_no}')
    await asyncio.sleep(5)
    await bot.send_message(admin_chat_id, await get_setting_value('welcome_text', WELCOME_TEXT_DEFAULT), reply_markup=await main_menu_inline(True))

@router.callback_query(F.data == 'broadcast:send')
async def broadcast_send(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    data=await state.get_data(); text=data.get('text')
    await state.clear()
    if not text:
        await callback.answer('متنی Not set است.', show_alert=True); return
    await edit_or_answer(callback, '⏳ در حال ارسال هستم؛ این کار ممکن است زمان‌بر باشد...')
    asyncio.create_task(finish_home_later(callback.message.bot, callback.from_user.id, 3))
    asyncio.create_task(run_broadcast(callback.message.bot, callback.from_user.id, text))
    await callback.answer('ارسال شروع شد')

from app.bot.states.admin_states import WelcomeTextConfig, ChannelConfig

@router.callback_query(F.data == 'rules:edit_welcome')
async def edit_welcome_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(WelcomeTextConfig.text)
    await ui_callback_message(callback, 'متن جدید پیام صفحه اول را ارسال کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))
    await callback.answer()

@router.message(WelcomeTextConfig.text)
async def save_welcome_text(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await set_value('welcome_text', message.text)
    await state.clear()
    await ui_message(message, '✅ متن صفحه اول ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))

@router.callback_query(F.data == 'channel:set')
async def channel_set_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(ChannelConfig.url)
    await ui_callback_message(callback, 'لینک Channel اجباری را ارسال کنید. مثال:\nhttps://t.me/yourchannel', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))
    await callback.answer()

@router.message(ChannelConfig.url)
async def channel_save_state(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await set_value('channel_url', message.text.strip().replace(' ', ''))
    await state.clear()
    await ui_message(message, '✅ Channel اجباری ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))


@router.callback_query(F.data == 'rules:edit_rules')
async def edit_rules_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(RulesTextConfig.text)
    await ui_callback_message(callback, 'متن جدید قوانین و تاییدیه اولیه را ارسال کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))
    await callback.answer()

@router.message(RulesTextConfig.text)
async def save_rules_text(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    await set_value('rules_text', message.text)
    await state.clear()
    await ui_message(message, '✅ متن قوانین و تاییدیه اولیه ذخیره شد.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]))

@router.callback_query(F.data == CB_RULES)
async def rules_menu_new(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    current_rules = await get_setting_value('rules_text', RULES_TEXT_DEFAULT)
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✏️ تغییر متن صفحه اول', callback_data='rules:edit_welcome')],
        [InlineKeyboardButton(text='⚠️ تغییر متن قوانین اولیه', callback_data='rules:edit_rules')],
        [back_button('admin:user_interaction')]
    ])
    await edit_or_answer(callback, '📜 مدیریت متن خوشامدگویی و قوانین:\n\nمتن قوانین فعلی:\n' + current_rules[:800], reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data == CB_BACKUP)
async def backup_send(callback: CallbackQuery):
    if not admin(callback.from_user.id):
        return
    path = ''
    try:
        # Use the same portable v4 exporter as the web panel. This keeps every
        # database table and every encrypted credential cross-installation safe.
        from app.api.admin_web import _write_backup_file, _backup_filename, _backup_recovery_document

        path = await _write_backup_file()
        filename = _backup_filename(path)
        keys = _backup_recovery_document(path, filename)
        if keys is not None:
            await callback.message.answer_document(BufferedInputFile(keys, filename='dbot-recovery-keys.json'),
                caption='🔑 فهرست کامل کلیدهای بازیابی D BOT؛ محرمانه است. نسخه آفلاین نگه دارید.')
        await callback.message.answer_document(
            FSInputFile(path, filename=filename),
            caption=(
                '📦 بک‌آپ پرتابل D BOT آماده شد.\n\n'
                '✅ حالت حفاظت مطابق تنظیمات وب‌پنل\n'
                'در حالت AES، برای بازیابی رمز زمان ساخت بکاپ لازم است.'
            ),
        )
        await ui_callback_message(
            callback,
            await get_setting_value('welcome_text', WELCOME_TEXT_DEFAULT),
            reply_markup=await main_menu_inline(True),
        )
        await callback.answer('بک‌آپ پرتابل ساخته شد')
    except Exception as exc:
        await handle_user_facing_error(
            callback.message,
            exc,
            context='Admin portable backup failed',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:bot_settings')]]),
        )
        await callback.answer('ساخت بک‌آپ ناموفق بود', show_alert=True)
    finally:
        if path:
            try:
                os.unlink(path)
            except OSError:
                pass


async def _delete_restore_temp_later(path: str, delay_seconds: int = 900) -> None:
    await asyncio.sleep(delay_seconds)
    try:
        os.unlink(path)
    except OSError:
        pass


@router.callback_query(F.data == CB_RESTORE)
async def restore_backup_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id):
        return
    previous = await state.get_data()
    previous_path = str(previous.get('legacy_backup_path') or '')
    if previous_path:
        try:
            os.unlink(previous_path)
        except OSError:
            pass
    await state.clear()
    await state.set_state(RestoreBackup.file)
    kb = InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]])
    await edit_or_answer(
        callback,
        '♻️ فایل بک‌آپ دیتابیس .dbot یا .json را ارسال کنید.\n\n'
        '✅ فایل را می‌توانید از VPS یا نصب دیگری گرفته باشید.\n'
        '⚠️ اطلاعات فعلی دیتابیس مقصد با اطلاعات بک‌آپ جایگزین می‌شود.',
        reply_markup=kb,
    )
    await callback.answer()


@router.message(RestoreBackup.file, F.document)
async def restore_backup_file(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    doc = message.document
    if not (doc.file_name or '').lower().endswith(('.json', '.dbot')):
        await ui_message(
            message,
            '❌ فایل بک‌آپ .dbot یا .json را ارسال کنید.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:user_interaction')]]),
        )
        return

    from app.core.config import settings as backup_settings
    max_size = int(backup_settings.BACKUP_MAX_UPLOAD_BYTES)
    if doc.file_size and doc.file_size > max_size:
        await ui_message(message, '❌ فایل بک‌آپ بیش از حد بزرگ است.')
        return
    tmp = temporary_artifact(delete=False, suffix='.dbot')
    tmp.close()
    keep_tmp = False
    try:
        telegram_file = await message.bot.get_file(doc.file_id)
        await message.bot.download_file(telegram_file.file_path, tmp.name)
        if os.path.getsize(tmp.name) > max_size:
            raise ValueError('Backup file is too large')

        # Use the web panel's shared validator/importer so Telegram and web
        # restore have exactly the same trust, checksum and portability rules.
        from app.api.admin_web import _restore_backup_payload, LegacyBackupSecretRequired

        from app.services.encrypted_backup import BackupKeyRequired, BackupPasswordRequired, decode_backup, MAGIC, PASSWORD_VERSION
        try:
            with open(tmp.name, 'rb') as fh:
                raw = fh.read(max_size + 1)
            password = ''
            if raw.startswith(MAGIC + bytes([PASSWORD_VERSION])):
                from app.api.admin_web import _settings_map
                from app.services.backup_config import backup_password
                try:
                    password = backup_password(await _settings_map())
                except ValueError:
                    pass
            data = await asyncio.to_thread(decode_backup, raw, password=password)
            restored = await _restore_backup_payload(data)
        except (LegacyBackupSecretRequired, BackupKeyRequired, BackupPasswordRequired) as exc:
            keep_tmp = True
            await state.update_data(legacy_backup_path=tmp.name)
            aes = isinstance(exc, BackupPasswordRequired)
            encrypted = isinstance(exc, BackupKeyRequired) or aes
            await state.update_data(encrypted_backup=encrypted, aes_backup=aes)
            await state.set_state(RestoreBackup.recovery_key if encrypted else RestoreBackup.legacy_secret)
            asyncio.create_task(_delete_restore_temp_later(tmp.name))
            await ui_message(
                message,
                ('🔐 رمز AES زمان ساخت بکاپ را ارسال کنید؛ VPS یا کلید قدیمی لازم نیست.\n'
                 'رمز فقط برای همین بازیابی استفاده می‌شود و پیام آن تا حد امکان حذف می‌شود.' if aes else
                 '🔐 فایل با کلید این نصب باز نشد. کلید بازیابی مبدا یا فایل dbot-recovery-keys.json را ارسال کنید.\n'
                 'کلید فقط برای همین بازیابی استفاده می‌شود؛ فایل خراب یا کلید نادرست رد می‌شود.\n'
                 'پیام کلید پس از دریافت تا حد امکان حذف می‌شود.\n' if encrypted else
                '🔐 این بک‌آپ از نوع قدیمی است و رمز سرورها با کلید VPS مبدا ذخیره شده.\n\n'
                'کلید قدیمی را در پیام بعدی ارسال کنید:\n'
                '• FERNET_KEY نمایش‌داده‌شده در دستور dbot credentials روی VPS قبلی\n'
                '• یا اگر FERNET_KEY خالی بوده، توکن قدیمی ربات تلگرام\n\n'
                'این مقدار فقط برای همین Restore استفاده می‌شود و ذخیره نخواهد شد.\n'
                f'جزئیات: {exc}'),
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:bot_settings')]]),
            )
            return

        total = sum(restored.values())
        await state.clear()
        await ui_message(
            message,
            '✅ بک‌آپ پرتابل با موفقیت ری‌استور و سینک شد.\n\n'
            f'📊 تعداد رکوردهای بازیابی‌شده: {total}\n'
            '🔐 نام کاربری و رمز وب نیز در Credentials Center به‌روز شد.',
            reply_markup=await main_menu_inline(True),
        )
    except Exception as exc:
        await state.clear()
        await handle_user_facing_error(
            message,
            exc,
            context='Admin portable restore failed',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:bot_settings')]]),
        )
    finally:
        if not keep_tmp:
            try:
                os.unlink(tmp.name)
            except OSError:
                pass


@router.message(RestoreBackup.recovery_key, F.text)
@router.message(RestoreBackup.legacy_secret, F.text)
async def restore_backup_legacy_secret(message: Message, state: FSMContext):
    await _restore_backup_secret(message, state, message.text or '')


@router.message(RestoreBackup.recovery_key, F.document)
async def restore_backup_key_file(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    data = await state.get_data()
    if data.get('aes_backup'):
        await ui_message(message, '🔐 رمز AES را به صورت متن ارسال کنید؛ فایل کلید برای این حالت کاربرد ندارد.')
        return
    document = message.document
    if document.file_size and document.file_size > 131072:
        await ui_message(message, '❌ فایل کلید بیش از حد بزرگ است.')
        return
    import io
    stream = io.BytesIO()
    try:
        remote = await message.bot.get_file(document.file_id)
        await message.bot.download_file(remote.file_path, stream)
        raw = stream.getvalue()
        if len(raw) > 131072:
            raise ValueError('Recovery key list is too large.')
        secret = raw.decode('utf-8').strip()
        from app.services.encrypted_backup import bundle_keys
        bundle_keys(secret)
    except (ValueError, UnicodeError):
        await ui_message(message, '❌ فایل کلید معتبر نیست. فایل dbot-recovery-keys.json یا کلید صحیح را ارسال کنید.')
        return
    await _restore_backup_secret(message, state, secret)


async def _restore_backup_secret(message: Message, state: FSMContext, secret: str):
    if not admin(message.from_user.id):
        return
    try:
        await message.delete()
    except Exception:
        pass
    if not secret:
        await ui_message(message, '❌ رمز یا کلید خالی است. مقدار اصلی مربوط به این بکاپ را ارسال کنید.')
        return

    state_data = await state.get_data()
    path = str(state_data.get('legacy_backup_path') or '')
    if not path or not os.path.exists(path):
        await state.clear()
        await ui_message(
            message,
            '❌ فایل موقت Restore پیدا نشد. لطفاً دوباره فایل بک‌آپ را ارسال کنید.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:bot_settings')]]),
        )
        return

    completed = False
    try:
        from app.services.encrypted_backup import decode_backup
        encrypted = bool(state_data.get('encrypted_backup'))
        aes = bool(state_data.get('aes_backup'))
        with open(path, 'rb') as fh:
            raw = fh.read()
        data = await asyncio.to_thread(decode_backup, raw, key=secret.strip() if encrypted and not aes else '', password=secret if aes else '')
        from app.api.admin_web import (
            _restore_backup_payload,
            LegacyBackupSecretRequired,
            LegacyBackupSecretInvalid,
        )
        kind = 'bot_token' if ':' in secret else 'fernet'
        restored = await _restore_backup_payload(
            data,
            legacy_secret='' if encrypted else secret,
            legacy_secret_kind=kind,
        )
        total = sum(restored.values())
        completed = True
        await state.clear()
        await ui_message(
            message,
            '✅ بک‌آپ با کلید مبدا باز شد و کامل روی این نصب سینک شد.\n\n'
            f'📊 تعداد رکوردهای بازیابی‌شده: {total}\n'
            '🔐 تمام رمزهای سرورها برای FERNET_KEY نصب جدید دوباره رمزگذاری شدند.',
            reply_markup=await main_menu_inline(True),
        )
    except ValueError as exc:
        await ui_message(
            message,
            f'❌ کلید نادرست است یا فایل خراب شده است.\n\n{exc}\n\nرمز یا کلید صحیح مبدا را دوباره ارسال کنید.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:bot_settings')]]),
        )
    except Exception as exc:
        await state.clear()
        await handle_user_facing_error(
            message,
            exc,
            context='Admin legacy portable restore failed',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:bot_settings')]]),
        )
    finally:
        if completed:
            try:
                os.unlink(path)
            except OSError:
                pass

# ---- Discount code management ----
from sqlalchemy.exc import IntegrityError

def discounts_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='➕ افزودن کد درصدی', callback_data='discount:add:percent')],
        [InlineKeyboardButton(text='➕ افزودن کد مبلغی', callback_data='discount:add:fixed')],
        [InlineKeyboardButton(text='📋 لیست کدهای تخفیف', callback_data='discount:list')],
        [back_button('admin:sales_section')],
    ])

@router.message(F.text == BTN_DISCOUNTS)
@router.callback_query(F.data == CB_DISCOUNTS)
async def discounts_menu(event, state: FSMContext = None):
    if not admin(event.from_user.id): return
    text = '🏷 مدیریت کد تخفیف\n\nکد تخفیف می‌تواند به دو حالت ساخته شود:\n\n1️⃣ درصدی: درصدی از مبلغ کم می‌شود.\n2️⃣ مبلغی: مقدار مشخصی از مبلغ کم می‌شود.\n\nاین کدها برای خرید جدید، تمدید سرویس و خرید بسته نمایندگی قابل استفاده هستند.'
    if isinstance(event, CallbackQuery):
        await edit_or_answer(event, text, reply_markup=discounts_kb()); await event.answer()
    else:
        await event.answer(text, reply_markup=discounts_kb())

@router.callback_query(F.data.startswith('discount:add:'))
async def discount_add_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    dtype = callback.data.split(':')[-1]
    await state.clear(); await state.update_data(discount_type=dtype); await state.set_state(AddDiscountCode.code)
    await edit_or_answer(callback, 'کد تخفیف را وارد کنید. مثال: OFF20', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:discounts')]]))
    await callback.answer()

@router.message(AddDiscountCode.code)
async def discount_code_save_code(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    code = (message.text or '').strip().upper().replace(' ', '')
    if not code:
        await ui_message(message, 'کد معتبر وارد کنید.'); return
    await state.update_data(code=code); await state.set_state(AddDiscountCode.value)
    data = await state.get_data()
    if data.get('discount_type') == 'percent':
        await ui_message(message, 'درصد تخفیف را وارد کنید. مثال: 20')
    else:
        await ui_message(message, 'مبلغ تخفیف را به تومان وارد کنید. مثال: 50000')

@router.message(AddDiscountCode.value)
async def discount_code_save_value(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    try:
        value = int((message.text or '').replace(',', '').strip())
    except ValueError:
        await ui_message(message, 'فقط عدد وارد کنید.'); return
    if data.get('discount_type') == 'percent' and not (1 <= value <= 100):
        await ui_message(message, 'درصد باید بین 1 تا 100 باشد.'); return
    if value <= 0:
        await ui_message(message, 'مقدار باید بزرگتر از صفر باشد.'); return
    await state.update_data(value=value); await state.set_state(AddDiscountCode.max_uses)
    await ui_message(message, 'حداکثر تعداد استفاده کلی را وارد کنید. برای نامحدود عدد 0 را بزنید.')

@router.message(AddDiscountCode.max_uses)
async def discount_code_save_max_uses(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    try:
        max_uses = int((message.text or '').replace(',', '').strip())
    except ValueError:
        await ui_message(message, 'فقط عدد وارد کنید.'); return
    await state.update_data(max_uses=max_uses)
    await state.set_state(AddDiscountCode.per_user_limit)
    await ui_message(message, 'هر کاربر چند بار بتواند از این کد استفاده کند؟\nبرای پیش‌فرض عدد 1، برای نامحدود عدد 0 را بزنید.')

@router.message(AddDiscountCode.per_user_limit)
async def discount_code_finish(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data()
    try:
        per_user_limit = int((message.text or '').replace(',', '').strip())
    except ValueError:
        await ui_message(message, 'فقط عدد وارد کنید.'); return
    async with SessionLocal() as session:
        dc = DiscountCode(code=data['code'], discount_type=data['discount_type'], value=int(data['value']), max_uses=int(data.get('max_uses', 0)), per_user_limit=per_user_limit, used_count=0, is_active=True)
        session.add(dc)
        try:
            await session.commit()
            msg = '✅ کد تخفیف ذخیره شد.'
        except IntegrityError:
            await session.rollback()
            msg = '❌ این کد قبلاً ثبت شده است.'
    await state.clear()
    await ui_message(message, msg, reply_markup=discounts_kb())

@router.callback_query(F.data == 'discount:list')
async def discount_list(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    async with SessionLocal() as session:
        items = (await session.execute(select(DiscountCode).where(DiscountCode.archived_at.is_(None)).order_by(DiscountCode.id.desc()).limit(30))).scalars().all()
    if not items:
        await edit_or_answer(callback, 'هنوز کد تخفیفی ثبت نشده است.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:discounts')]])); await callback.answer(); return
    lines = ['📋 لیست کدهای تخفیف\n']
    rows = []
    for d in items:
        kind = 'درصدی' if d.discount_type == 'percent' else 'مبلغی'
        val = f'{d.value}٪' if d.discount_type == 'percent' else f'{d.value:,} تومان'
        limit = 'نامحدود' if d.max_uses == 0 else str(d.max_uses)
        per_user = 'نامحدود' if getattr(d, 'per_user_limit', 1) == 0 else str(getattr(d, 'per_user_limit', 1))
        status = '🟢 Enabled' if d.is_active else '🔴 Disabled'
        lines.append(f'🎟 {d.code}  #{d.id}\n├ نوع: {kind} | مقدار: {val}\n├ مصرف کلی: {d.used_count}/{limit}\n├ محدودیت هر کاربر: {per_user} بار\n╰ وضعیت: {status}\n')
        rows.append([InlineKeyboardButton(text=f'⚙️ مدیریت {d.code}', callback_data=f'discount:detail:{d.id}')])
    rows.append([back_button('admin:discounts')])
    await edit_or_answer(callback, '\n'.join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await callback.answer()

@router.callback_query(F.data.startswith('discount:toggle:'))
async def discount_toggle(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        d = await session.get(DiscountCode, did, with_for_update=True)
        if d and d.archived_at is None:
            d.is_active = not d.is_active
            await session.commit()
    await discount_list(callback)


@router.callback_query(F.data.startswith('discount:detail:'))
async def discount_detail(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        d = await session.get(DiscountCode, did)
    if not d or d.archived_at is not None:
        await callback.answer('کد حذف شده یا پیدا نشد.', show_alert=True); return
    kind = 'درصدی' if d.discount_type == 'percent' else 'مبلغی'
    val = f'{d.value}٪' if d.discount_type == 'percent' else f'{d.value:,} تومان'
    limit = 'نامحدود' if d.max_uses == 0 else f'{d.max_uses} بار'
    per_user = 'نامحدود' if getattr(d, 'per_user_limit', 1) == 0 else f'{getattr(d, "per_user_limit", 1)} بار'
    text = (
        f'🏷 مدیریت کد تخفیف\n━━━━━━━━━━━━━━━━\n\n'
        f'🎟 کد: {d.code}\n'
        f'📌 نوع: {kind}\n'
        f'💰 مقدار: {val}\n'
        f'🔢 مصرف کلی: {d.used_count} / {limit}\n'
        f'👤 محدودیت هر کاربر: {per_user}\n'
        f'⚙️ وضعیت: {"Enabled" if d.is_active else "Disabled"}'
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✏️ تغییر مقدار/درصد', callback_data=f'discount:edit_value:{did}')],
        [InlineKeyboardButton(text='🔢 تغییر سقف کلی', callback_data=f'discount:edit_max:{did}')],
        [InlineKeyboardButton(text='👤 تغییر سقف هر کاربر', callback_data=f'discount:edit_user:{did}')],
        [InlineKeyboardButton(text='🟢/🔴 Enabled یا Disabled', callback_data=f'discount:toggle:{did}')],
        [InlineKeyboardButton(text='🗑 حذف کد', callback_data=f'discount:delete:{did}')],
        [back_button('discount:list')],
    ])
    await state.clear()
    await edit_or_answer(callback, text, reply_markup=kb)
    await callback.answer()

@router.callback_query(F.data.startswith('discount:edit_value:'))
async def discount_edit_value_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1])
    await state.clear(); await state.update_data(edit_discount_id=did); await state.set_state(EditDiscountCode.value)
    await edit_or_answer(callback, 'مقدار جدید را وارد کنید. برای درصد فقط عدد 1 تا 100 و برای مبلغ عدد تومان:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'discount:detail:{did}')]]))
    await callback.answer()

@router.message(EditDiscountCode.value)
async def discount_edit_value_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data(); did = int(data['edit_discount_id'])
    try: value = int((message.text or '').replace(',', '').strip())
    except ValueError:
        await ui_message(message, 'فقط عدد وارد کنید.'); return
    async with SessionLocal() as session:
        d = await session.get(DiscountCode, did, with_for_update=True)
        if not d or d.archived_at is not None:
            await state.clear()
            await ui_message(message, 'کد حذف شده یا پیدا نشد.', reply_markup=discounts_kb()); return
        if d.discount_type == 'percent' and not (1 <= value <= 100):
            await ui_message(message, 'درصد باید بین 1 تا 100 باشد.'); return
        d.value = value; await session.commit()
    await state.clear(); await ui_message(message, '✅ مقدار کد تخفیف تغییر کرد.', reply_markup=discounts_kb())

@router.callback_query(F.data.startswith('discount:edit_max:'))
async def discount_edit_max_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1]); await state.clear(); await state.update_data(edit_discount_id=did); await state.set_state(EditDiscountCode.max_uses)
    await edit_or_answer(callback, 'سقف استفاده کلی را وارد کنید. برای نامحدود عدد 0:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'discount:detail:{did}')]])); await callback.answer()

@router.message(EditDiscountCode.max_uses)
async def discount_edit_max_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data(); did = int(data['edit_discount_id'])
    try: value = int((message.text or '').replace(',', '').strip())
    except ValueError:
        await ui_message(message, 'فقط عدد وارد کنید.'); return
    async with SessionLocal() as session:
        d = await session.get(DiscountCode, did, with_for_update=True)
        if not d or d.archived_at is not None:
            await state.clear()
            await ui_message(message, 'کد حذف شده یا پیدا نشد.', reply_markup=discounts_kb()); return
        d.max_uses = value; await session.commit()
    await state.clear(); await ui_message(message, '✅ سقف کلی تغییر کرد.', reply_markup=discounts_kb())

@router.callback_query(F.data.startswith('discount:edit_user:'))
async def discount_edit_user_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1]); await state.clear(); await state.update_data(edit_discount_id=did); await state.set_state(EditDiscountCode.per_user_limit)
    await edit_or_answer(callback, 'هر کاربر چند بار بتواند استفاده کند؟ برای نامحدود عدد 0:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'discount:detail:{did}')]])); await callback.answer()

@router.message(EditDiscountCode.per_user_limit)
async def discount_edit_user_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    data = await state.get_data(); did = int(data['edit_discount_id'])
    try: value = int((message.text or '').replace(',', '').strip())
    except ValueError:
        await ui_message(message, 'فقط عدد وارد کنید.'); return
    async with SessionLocal() as session:
        d = await session.get(DiscountCode, did, with_for_update=True)
        if not d or d.archived_at is not None:
            await state.clear()
            await ui_message(message, 'کد حذف شده یا پیدا نشد.', reply_markup=discounts_kb()); return
        d.per_user_limit = value; await session.commit()
    await state.clear(); await ui_message(message, '✅ محدودیت هر کاربر تغییر کرد.', reply_markup=discounts_kb())

@router.callback_query(F.data.startswith('discount:delete:'))
async def discount_delete_ask(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1])
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ بله، کد حذف شود', callback_data=f'discount:delete_confirm:{did}')],
        [back_button(f'discount:detail:{did}')],
    ])
    await edit_or_answer(callback, '⚠️ مطمئنی می‌خواهی این کد تخفیف حذف شود؟', reply_markup=kb); await callback.answer()

@router.callback_query(F.data.startswith('discount:delete_confirm:'))
async def discount_delete(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    did = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        from app.services.discount_service import remove_discount
        d = await session.get(DiscountCode, did, with_for_update=True)
        if d:
            deleted = await remove_discount(session, d)
            await session.commit()
            if not deleted:
                await callback.message.answer('کد تخفیف حذف شد؛ تاریخچه استفاده در آرشیو وب‌پنل حفظ شد.')
    await discount_list(callback)





# ---------------- Website admin panel settings ----------------
async def _notify_admins(bot, text: str, reply_markup=None) -> None:
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=reply_markup)
        except Exception:
            pass


def _website_back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='⬅️ برگشت', callback_data='admin:website_settings')]])

async def _get_web_settings_text() -> str:
    access = await read_web_access()
    credentials = await read_web_credentials()
    timeout = session_minutes(await get_setting_value(WEB_SESSION_TIMEOUT))
    cert_status = await get_setting_value('web_ssl_status', 'not_configured')
    password = (f'<code>{escape(credentials.password)}</code>' if credentials.password_available
                else 'قابل نمایش نیست؛ از «تغییر Password» رمز جدید ثبت کنید.')
    return (
        '🌐 تنظیمات وب سایت\n━━━━━━━━━━━━━━━━\n\n'
        f'🔗 آدرس ورود: <code>{escape(access.login_url)}</code>\n'
        f'📂 مسیر وب: <code>{escape(access.prefix)}</code>\n'
        f'👤 Username: <code>{escape(credentials.username)}</code>\n'
        f'🔐 Password: {password}\n'
        f'⏱ مدت نشست وب: {timeout} دقیقه\n'
        f'🛡 وضعیت SSL: {escape(cert_status)}\n\n'
        'با دکمه ورود، سایت را باز کنید و اطلاعات بالا را وارد کنید.\n'
        'اگر آدرس شامل SERVER_IP است، ابتدا دامنه سایت را ثبت کنید.\n\n'
        'دستور سریع ربات: /websetup your-domain.com'
    )


async def _website_kb() -> InlineKeyboardMarkup:
    access = await read_web_access()
    rows = []
    if 'SERVER_IP' not in access.login_url:
        rows.append([InlineKeyboardButton(text='🌐 ورود به پنل وب‌سایت', url=access.login_url)])
    rows.extend([
        [InlineKeyboardButton(text='👤 تغییر Username', callback_data='website:set_username'), InlineKeyboardButton(text='🔐 تغییر Password', callback_data='website:set_password')],
        [InlineKeyboardButton(text='🌍 تغییر دامنه و دریافت SSL', callback_data='website:set_domain')],
        [InlineKeyboardButton(text='⏱ تغییر مدت نشست وب', callback_data='website:set_timeout')],
        [back_button('admin:bot_settings')],
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)



def _normalize_domain(raw: str) -> str:
    return (raw or '').strip().replace('https://', '').replace('http://', '').strip('/').split('/')[0]


def _valid_domain(domain: str) -> bool:
    import re
    return bool(re.match(r'^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$', domain or ''))


async def _run_web_ssl(domain: str) -> tuple[bool, str]:
    cmd = f"bash scripts/setup_web_ssl.sh {domain}"
    try:
        proc = await asyncio.create_subprocess_shell(cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await proc.communicate()
        output = ((out or b'') + b'\n' + (err or b'')).decode(errors='ignore').strip()
        if proc.returncode == 0:
            return True, output[-1800:] or 'SSL applied successfully'
        return False, output[-3500:] or 'Unknown SSL error'
    except Exception as exc:
        return False, str(exc)


async def _start_domain_ssl_flow(message: Message, state: FSMContext, domain: str) -> None:
    domain = _normalize_domain(domain)
    if not _valid_domain(domain):
        await state.set_state(WebsiteCommandSetup.domain)
        await ui_message(
            message,
            '🌍 دامنه معتبر نیست. دامنه را بدون https وارد کنید.\n\nمثال:\nexample.com',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]])
        )
        return
    await state.clear()
    await save_web_setting('web_domain', domain)
    await set_value('web_ssl_status', 'running')
    await ui_message(message, f'⏳ دامنه ذخیره شد. در حال دریافت SSL برای:\n{domain}\n\nبعد از موفقیت، Username و Password پنل سایت را از شما می‌پرسم.')
    ok_ssl, msg = await _run_web_ssl(domain)
    if not ok_ssl:
        await set_value('web_ssl_status', 'error')
        await set_value('web_ssl_message', msg)
        await ui_message(
            message,
            f'❌ SSL برای دامنه Enabled نشد.\n🌍 Domain: {domain}\n\n{msg[-3000:]}',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]])
        )
        return
    await set_value('web_ssl_status', 'active')
    await set_value('web_ssl_message', msg)
    await state.update_data(web_setup_domain=domain)
    await state.set_state(WebsiteCommandSetup.username)
    await ui_message(
        message,
        f'✅ SSL با موفقیت Enabled شد.\n🌍 Domain: {domain}\n\nحالا Username جدید پنل سایت را ارسال کنید:',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]])
    )


@router.message(Command('websetup'))
@router.message(Command('site_setup'))
@router.message(Command('sslsetup'))
async def website_command_setup_start(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    parts = (message.text or '').split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        await _start_domain_ssl_flow(message, state, parts[1].strip())
        return
    await state.clear()
    await state.set_state(WebsiteCommandSetup.domain)
    await ui_message(
        message,
        '🌐 راه‌اندازی دامنه، SSL و اطلاعات ورود سایت\n\nدامنه را بدون https ارسال کنید.\nمثال:\nexample.com\n\nیا مستقیم بزنید:\n/websetup example.com',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]])
    )


@router.message(WebsiteCommandSetup.domain)
async def website_command_domain_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    await _start_domain_ssl_flow(message, state, message.text or '')


@router.message(WebsiteCommandSetup.username)
async def website_command_username_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    username = (message.text or '').strip()
    try:
        username = validate_web_admin_username(username)
    except ValueError as exc:
        await ui_message(message, f'❌ {exc}')
        return
    await state.update_data(web_setup_username=username)
    await state.set_state(WebsiteCommandSetup.password)
    await ui_message(message, '🔐 حالا Password جدید پنل سایت را ارسال کنید.\nحداقل ۸ کاراکتر باشد.')


@router.message(WebsiteCommandSetup.password)
async def website_command_password_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id):
        return
    password = message.text or ''
    if len(password) < 8:
        await ui_message(message, '❌ Password باید حداقل ۸ کاراکتر باشد.')
        return
    data = await state.get_data()
    domain = data.get('web_setup_domain') or await get_setting_value('web_domain', '')
    username = data.get('web_setup_username') or 'admin'
    try:
        await save_web_credentials(
            username=username,
            password=password,
            updated_by='telegram-websetup',
        )
    except ValueError as exc:
        await ui_message(message, f'❌ {exc}')
        return
    await state.clear()
    url = (await read_web_access()).login_url
    await ui_message(
        message,
        f'''✅ تنظیمات ورود سایت ذخیره و با Credentials Center همگام شد.

🌍 Login URL: <code>{escape(url)}</code>
👤 Username: <code>{escape(username)}</code>
🔐 Password: <code>{escape(password)}</code>

از این به بعد با همین اطلاعات وارد پنل Owner شوید.''',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]])
    )

@router.callback_query(F.data == 'admin:website_settings')
async def website_settings_menu(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    await edit_or_answer(callback, await _get_web_settings_text(), reply_markup=await _website_kb())
    await callback.answer()


@router.callback_query(F.data == 'website:set_username')
async def website_username_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(WebsiteSettings.username)
    await edit_or_answer(callback, '👤 Username جدید پنل سایت را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]]))
    await callback.answer()


@router.message(WebsiteSettings.username)
async def website_username_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    username = (message.text or '').strip()
    try:
        await save_web_credentials(username=username, updated_by='telegram-settings')
    except ValueError as exc:
        await ui_message(message, f'❌ {exc}')
        return
    await state.clear()
    await ui_message(message, f'''✅ Username سایت همان لحظه به‌روزرسانی و با Credentials Center همگام شد.
👤 Username فعلی: {username}

برای ورود بعدی از همین Username استفاده کنید.''', reply_markup=await _website_kb())


@router.callback_query(F.data == 'website:set_password')
async def website_password_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(WebsiteSettings.password)
    await edit_or_answer(callback, '🔐 Password جدید پنل سایت را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]]))
    await callback.answer()


@router.message(WebsiteSettings.password)
async def website_password_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    password = message.text or ''
    if len(password) < 8:
        await ui_message(message, '❌ Password باید حداقل ۸ کاراکتر باشد.', reply_markup=await _website_kb())
        return
    try:
        await save_web_credentials(password=password, updated_by='telegram-settings')
    except ValueError as exc:
        await ui_message(message, f'❌ {exc}', reply_markup=await _website_kb())
        return
    await state.clear()
    await ui_message(message, '''✅ Password سایت همان لحظه به‌روزرسانی و با Credentials Center همگام شد.
🔐 برای Login بعدی از Password جدید استفاده کنید.''', reply_markup=await _website_kb())


@router.callback_query(F.data == 'website:set_timeout')
async def website_timeout_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(WebsiteSettings.token_timeout)
    await edit_or_answer(callback, f'⏱ مدت نشست وب را به دقیقه وارد کنید ({MIN_SESSION_MINUTES} تا {MAX_SESSION_MINUTES}).', reply_markup=_website_back_kb())
    await callback.answer()


@router.message(WebsiteSettings.token_timeout)
async def website_timeout_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    try:
        value = validate_session_minutes(message.text or '')
    except ValueError:
        await ui_message(message, f'❌ یک عدد صحیح از {MIN_SESSION_MINUTES} تا {MAX_SESSION_MINUTES} وارد کنید.', reply_markup=_website_back_kb())
        return
    await save_web_setting(WEB_SESSION_TIMEOUT, str(value))
    await state.clear()
    await ui_message(message, f'✅ مدت نشست‌های جدید وب روی {value} دقیقه تنظیم شد.', reply_markup=await _website_kb())


@router.callback_query(F.data == 'website:set_domain')
async def website_domain_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.set_state(WebsiteSettings.domain)
    await edit_or_answer(callback, '🌍 دامنه سایت را بدون https وارد کنید. مثال:\nexample.com', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:website_settings')]]))
    await callback.answer()


@router.message(WebsiteSettings.domain)
async def website_domain_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    import asyncio, re
    domain = message.text.strip().replace('https://','').replace('http://','').strip('/')
    if not re.match(r'^[A-Za-z0-9.-]+\.[A-Za-z]{2,}$', domain):
        await ui_message(message, '❌ دامنه معتبر نیست.', reply_markup=await _website_kb()); return
    await save_web_setting('web_domain', domain)
    await set_value('web_ssl_status', 'running')
    await state.clear()

    # Send SSL progress as a brand-new message, not by editing the previous website menu.
    await message.answer('⏳ دامنه ذخیره شد. در حال دریافت SSL روی VPS هستم...')

    cmd = f"bash scripts/setup_web_ssl.sh {domain}"
    try:
        proc = await asyncio.create_subprocess_shell(cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        out, err = await proc.communicate()
        output = ((out or b'') + b'\n' + (err or b'')).decode(errors='ignore')
        if proc.returncode == 0:
            await set_value('web_ssl_status', 'active')
            await _notify_admins(message.bot, f'✅ SSL سایت با موفقیت Enabled شد.\n🌍 Domain: {domain}', reply_markup=_website_back_kb())
        else:
            error = output[-3500:] or 'Unknown SSL error'
            await set_value('web_ssl_status', 'error')
            await _notify_admins(
                message.bot,
                f'❌ خطا در دریافت SSL سایت\n🌍 Domain: {domain}\n\n{error}',
                reply_markup=_website_back_kb(),
            )
    except Exception as e:
        await set_value('web_ssl_status', 'error')
        await report_bot_error(message.bot, e, context=f'Website SSL command failed for domain={domain}', event=message)
        await _notify_admins(
            message.bot,
            f'❌ خطایی رخ داده. هرچه زودتر با پشتیبانی در ارتباط باشید.\n🌍 Domain: {domain}',
            reply_markup=_website_back_kb(),
        )


# =========================
# Referral settings
# =========================
from app.services.referral_service import referral_status_text
from app.utils.jalali import fa_date


def referral_settings_kb(reward_enabled: str = '0', commission_enabled: str = '0') -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f'1️⃣ ارسال یوزر به ازای دعوت | {"🟢 On" if reward_enabled == "1" else "🔴 Off"}', callback_data='refset:reward')],
        [InlineKeyboardButton(text=f'2️⃣ پورسانت به ازای خرید | {"🟢 On" if commission_enabled == "1" else "🔴 Off"}', callback_data='refset:commission')],
        [back_button('admin:user_interaction')],
    ])


@router.callback_query(F.data == 'admin:referral_settings')
async def referral_settings_menu(callback: CallbackQuery):
    if not admin(callback.from_user.id): return
    reward_enabled = await get_setting_value('referral_reward_service_enabled', '0')
    commission_enabled = await get_setting_value('referral_commission_enabled', '0')
    await edit_or_answer(callback, await referral_status_text(), reply_markup=referral_settings_kb(reward_enabled, commission_enabled))
    await callback.answer()


@router.callback_query(F.data == 'refset:reward')
async def referral_reward_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear()
    async with SessionLocal() as session:
        servers=(await session.execute(select(Server).where(Server.is_active == True).order_by(Server.id.asc()))).scalars().all()
    rows=[]
    for s in servers:
        rows.append([InlineKeyboardButton(text=f'🖥 {s.name}', callback_data=f'refset:reward_server:{s.id}')])
    rows.append([back_button('admin:referral_settings')])
    await state.set_state(ReferralSettingsConfig.reward_server_id)
    await edit_or_answer(callback, '🎁 ارسال یوزر به ازای دعوت\n\nاول سرور هدیه را انتخاب کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(F.data.startswith('refset:reward_server:'))
async def referral_reward_server(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    sid=int(callback.data.split(':')[-1])
    await state.update_data(reward_server_id=sid)
    await state.set_state(ReferralSettingsConfig.reward_volume)
    await edit_or_answer(callback, '📦 چند گیگ هدیه داده شود؟\nفقط عدد وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:referral_settings')]]))
    await callback.answer()


@router.message(ReferralSettingsConfig.reward_volume)
async def referral_reward_volume(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    try:
        value=int(message.text.strip().replace(',', ''))
        if value <= 0: raise ValueError()
    except Exception:
        await ui_message(message, '❌ حجم باید عدد مثبت باشد. دوباره وارد کنید:')
        return
    await state.update_data(reward_volume=value)
    await state.set_state(ReferralSettingsConfig.reward_days)
    await ui_message(message, '⏳ چند روز اعتبار داشته باشد؟\nفقط عدد وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:referral_settings')]]))


@router.message(ReferralSettingsConfig.reward_days)
async def referral_reward_days(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    try:
        value=int(message.text.strip().replace(',', ''))
        if value <= 0: raise ValueError()
    except Exception:
        await ui_message(message, '❌ تعداد روز باید عدد مثبت باشد. دوباره وارد کنید:')
        return
    await state.update_data(reward_days=value)
    await state.set_state(ReferralSettingsConfig.reward_invites)
    await ui_message(message, '👥 به ازای چند دعوت این سرویس داده شود؟\nفقط عدد وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:referral_settings')]]))


@router.message(ReferralSettingsConfig.reward_invites)
async def referral_reward_invites(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    try:
        value=int(message.text.strip().replace(',', ''))
        if value <= 0: raise ValueError()
    except Exception:
        await ui_message(message, '❌ تعداد دعوت باید عدد مثبت باشد. دوباره وارد کنید:')
        return
    data=await state.get_data()
    await set_value('referral_reward_service_enabled', '1')
    await set_value('referral_reward_server_id', str(data.get('reward_server_id')))
    await set_value('referral_reward_volume_gb', str(data.get('reward_volume')))
    await set_value('referral_reward_days', str(data.get('reward_days')))
    await set_value('referral_reward_invites', str(value))
    await state.clear()
    text=(
        '✅ شرط ارسال یوزر به ازای دعوت ثبت شد.\n\n'
        f'🖥 سرور: {data.get("reward_server_id")}\n'
        f'📦 حجم: {data.get("reward_volume")} گیگ\n'
        f'⏳ مدت: {data.get("reward_days")} روز\n'
        f'👥 شرط: هر {value} دعوت'
    )
    await ui_message(message, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:referral_settings')]]))
    # Show previous page again in a new message, as requested.
    reward_enabled = await get_setting_value('referral_reward_service_enabled', '0')
    commission_enabled = await get_setting_value('referral_commission_enabled', '0')
    await ui_message(message, await referral_status_text(), reply_markup=referral_settings_kb(reward_enabled, commission_enabled))


@router.callback_query(F.data == 'refset:commission')
async def referral_commission_start(callback: CallbackQuery, state: FSMContext):
    if not admin(callback.from_user.id): return
    await state.clear()
    await state.set_state(ReferralSettingsConfig.commission_percent)
    await edit_or_answer(callback, '💰 پورسانت به ازای خرید\n\nدرصد پورسانت را وارد کنید. مثال: 10', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:referral_settings')]]))
    await callback.answer()


@router.message(ReferralSettingsConfig.commission_percent)
async def referral_commission_save(message: Message, state: FSMContext):
    if not admin(message.from_user.id): return
    raw=message.text.strip().replace('%','').replace(',', '.')
    try:
        percent=float(raw)
        if percent < 0 or percent > 100: raise ValueError()
    except Exception:
        await ui_message(message, '❌ درصد باید عددی بین 0 تا 100 باشد. دوباره وارد کنید:')
        return
    await set_value('referral_commission_enabled', '1' if percent > 0 else '0')
    await set_value('referral_commission_percent', str(percent).rstrip('0').rstrip('.') if isinstance(percent, float) else str(percent))
    await state.clear()
    await ui_message(message, f'✅ پورسانت خرید ثبت شد: {percent:g}٪\nاز این به بعد درصد خرید کاربران زیرمجموعه به کیف پول معرف اضافه می‌شود.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('admin:referral_settings')]]))
    reward_enabled = await get_setting_value('referral_reward_service_enabled', '0')
    commission_enabled = await get_setting_value('referral_commission_enabled', '0')
    await ui_message(message, await referral_status_text(), reply_markup=referral_settings_kb(reward_enabled, commission_enabled))
