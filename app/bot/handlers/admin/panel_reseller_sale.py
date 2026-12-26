"""D Bot owner-only administration of delegated PasarGuard panel sales."""
from __future__ import annotations

import logging
from datetime import datetime
from aiogram import Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select

from app.bot.states.admin_states import PasarGuardPanelSalePrice
from app.bot.utils import edit_or_answer, ui_message
from app.core.roles import is_owner
from app.core.security import decrypt_text
from app.database.defaults import get_setting_value, set_setting_value
from app.database.models import Server, PasarGuardPanelOrder, PasarGuardPanelMeter, PaymentCard, User
from app.bot.payment_audit import notify_receipt_review, date_label
from app.database.session import SessionLocal
from app.services.pasarguard_panel_sales import PanelResellerProvisioner, login_url

router = Router()
logger = logging.getLogger(__name__)


def _owner(callback):
    return is_owner(callback.from_user.id)


def _kb(*buttons):
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=c)] for t, c in buttons])


@router.callback_query(F.data == 'pgadmin:settings')
async def panel_sale_settings(callback: CallbackQuery, state: FSMContext):
    if not _owner(callback):
        await callback.answer('دسترسی ندارید.', show_alert=True); return
    await state.clear()
    enabled = await get_setting_value('pasarguard_panel_sales_enabled', '0') == '1'
    price = int(await get_setting_value('pasarguard_panel_sales_price_irt', '0') or 0)
    gb = int(await get_setting_value('pasarguard_panel_sales_gb_price_irt', '0') or 0)
    hour = int(await get_setting_value('pasarguard_panel_sales_hourly_price_irt', '0') or 0)
    maximum = int(await get_setting_value('pasarguard_panel_sales_max_users', '0') or 0)
    sid = int(await get_setting_value('pasarguard_panel_sales_server_id', '0') or 0)
    async with SessionLocal() as session:
        server = await session.get(Server, sid) if sid else None
    await edit_or_answer(callback,
        f'💼 فروش پنل نمایندگی PasarGuard\n\n'
        f'وضعیت: {"🟢 فعال" if enabled else "🔴 غیرفعال"}\n'
        f'پنل: {server.name if server and server.server_type == "pasarguard" else "انتخاب نشده"}\n'
        f'قیمت خرید اولیه: {price:,} تومان {"(رایگان)" if price == 0 else ""}\n'
        f'PAYG هر گیگ: {gb:,} تومان\n'
        f'حق نمایندگی ساعتی: {hour:,} تومان\n'
        f'حداکثر تعداد کاربران: {maximum or "نامحدود"}\n\n'
        'پنل باید HTTPS باشد و مجوز ساخت ادمین با Role محدود OWN داشته باشد (Owner یا Admin مجاز).\n'
        'برای دریافت رسید، کارت فعال از نوع نمایندگی یا متعلق به سرور انتخابی لازم است.',
        reply_markup=_kb(
            (('🔴 غیرفعال کردن' if enabled else '🟢 فعال کردن'), 'pgadmin:toggle'),
            ('🖥 انتخاب پنل PasarGuard', 'pgadmin:server'),
            ('💰 قیمت خرید اولیه / رایگان', 'pgadmin:edit:price'),
            ('📊 قیمت هر گیگ', 'pgadmin:edit:gb'),
            ('⏱ قیمت هر ساعت', 'pgadmin:edit:hour'),
            ('👥 محدودیت تعداد کاربر', 'pgadmin:edit:max'),
            ('🧾 سفارش‌های پنل', 'pgadmin:orders'),
            ('🔙 تنظیمات نمایندگان', 'admin:resellers')))
    await callback.answer()


@router.callback_query(F.data == 'pgadmin:server')
async def panel_sale_servers(callback: CallbackQuery):
    if not _owner(callback): return
    async with SessionLocal() as session:
        servers = (await session.execute(select(Server).where(Server.is_active.is_(True), Server.server_type == 'pasarguard').order_by(Server.id))).scalars().all()
        servers = [srv for srv in servers if (srv.meta or {}).get('scope') in {'reseller','all'}]
    if not servers:
        await edit_or_answer(callback, 'پنل PasarGuard فعال در لیست سرورها وجود ندارد.', reply_markup=_kb(('🔙 برگشت', 'pgadmin:settings')))
    else:
        await edit_or_answer(callback, 'پنل مخصوص فروش نمایندگی را انتخاب کنید:', reply_markup=_kb(*[(f'🖥 {s.name}', f'pgadmin:setserver:{s.id}') for s in servers], ('🔙 برگشت','pgadmin:settings')))
    await callback.answer()


@router.callback_query(F.data.startswith('pgadmin:setserver:'))
async def panel_sale_set_server(callback: CallbackQuery):
    if not _owner(callback): return
    sid = int(callback.data.rsplit(':',1)[-1])
    async with SessionLocal() as session:
        server = await session.get(Server, sid)
        if not server or not server.is_active or server.server_type != 'pasarguard' or (server.meta or {}).get('scope') not in {'reseller','all'}:
            await callback.answer('پنل معتبر نیست.', show_alert=True); return
    try:
        await PanelResellerProvisioner().require_provisioning_access(server)
        login_url(server)
    except Exception as exc:
        logger.warning('PasarGuard panel owner configuration failed server_id=%s: %s', sid, exc)
        await callback.answer('اتصال باید HTTPS باشد و اجازه ساخت Admin با Role محدود داشته باشد؛ خطای جزئی در لاگ ثبت شد.', show_alert=True); return
    await set_setting_value('pasarguard_panel_sales_server_id', str(sid))
    await set_setting_value('pasarguard_panel_sales_enabled', '0')
    await edit_or_answer(callback, '✅ پنل ثبت شد. فروش تا زمان فعال‌سازی مجدد خاموش است.', reply_markup=_kb(('⚙️ تنظیمات فروش','pgadmin:settings')))
    await callback.answer()


@router.callback_query(F.data.startswith('pgadmin:edit:'))
async def panel_sale_price(callback: CallbackQuery, state: FSMContext):
    if not _owner(callback): return
    field = callback.data.rsplit(':', 1)[-1]
    if field not in {'price', 'gb', 'hour', 'max'}:
        await callback.answer('گزینه نامعتبر است.', show_alert=True); return
    await state.clear(); await state.update_data(pg_sale_field=field); await state.set_state(PasarGuardPanelSalePrice.amount)
    await edit_or_answer(callback, 'یک عدد صحیح غیرمنفی وارد کنید. عدد ۰ برای خرید اولیه = رایگان؛ سقف کاربر ۰ = نامحدود.', reply_markup=_kb(('🔙 برگشت','pgadmin:settings')))
    await callback.answer()


@router.message(PasarGuardPanelSalePrice.amount)
async def panel_sale_price_save(message: Message, state: FSMContext):
    if not is_owner(message.from_user.id): return
    raw = (message.text or '').strip().replace(',', '').replace(' ', '')
    data = await state.get_data()
    field = data.get('pg_sale_field')
    key = {'price': 'pasarguard_panel_sales_price_irt', 'gb': 'pasarguard_panel_sales_gb_price_irt', 'hour': 'pasarguard_panel_sales_hourly_price_irt', 'max': 'pasarguard_panel_sales_max_users'}.get(field)
    if not key or not raw.isdigit() or int(raw) > (100000 if field == 'max' else 10_000_000_000):
        await ui_message(message, 'عدد معتبر و غیرمنفی وارد کنید.'); return
    await set_setting_value(key, raw)
    await set_setting_value('pasarguard_panel_sales_enabled', '0')
    await state.clear(); await ui_message(message, f'✅ تعرفه: {int(raw):,} تومان. فروش برای ایمنی تا فعال‌سازی مجدد خاموش می‌ماند.', reply_markup=_kb(('⚙️ تنظیمات','pgadmin:settings')))


@router.callback_query(F.data == 'pgadmin:toggle')
async def panel_sale_toggle(callback: CallbackQuery):
    if not _owner(callback): return
    if await get_setting_value('pasarguard_panel_sales_enabled', '0') == '1':
        await set_setting_value('pasarguard_panel_sales_enabled', '0')
        await panel_sale_settings(callback, _NoState()); return
    try:
        sid = int(await get_setting_value('pasarguard_panel_sales_server_id', '0') or 0)
        price = int(await get_setting_value('pasarguard_panel_sales_price_irt', '0') or 0)
        async with SessionLocal() as session:
            server = await session.get(Server, sid) if sid else None
            from app.services.payment_cards import reseller_payment_card
            card = await reseller_payment_card(session, server.id if server else None)
        if not server or not server.is_active or server.server_type != 'pasarguard' or price < 0 or (price > 0 and not card):
            raise RuntimeError('Panel, price and active payment card are required')
        provider = PanelResellerProvisioner()
        await provider.require_provisioning_access(server)
        login_url(server)
        # Role is validated before enabling public sales: no fallback to wide privileges.
        await provider.ensure_safe_role(server)
    except Exception as exc:
        logger.warning('PasarGuard panel sales enable rejected: %s', exc)
        await callback.answer('مجوز ساخت Admin/Role محدود، آدرس HTTPS، تعرفه و کارت پرداخت را بررسی کنید.', show_alert=True)
        return
    await set_setting_value('pasarguard_panel_sales_enabled', '1')
    await panel_sale_settings(callback, _NoState())


class _NoState:
    async def clear(self): pass


@router.callback_query(F.data == 'pgadmin:orders')
async def panel_sale_orders(callback: CallbackQuery):
    if not _owner(callback): return
    async with SessionLocal() as session:
        orders = (await session.execute(select(PasarGuardPanelOrder).order_by(PasarGuardPanelOrder.id.desc()).limit(30))).scalars().all()
    kb = _kb(*[(f'#{o.id} | {o.username} | {o.status}',f'pgadmin:order:{o.id}') for o in orders], ('🔙 فروش پنل','pgadmin:settings'))
    await edit_or_answer(callback, '🧾 آخرین سفارش‌های پنل نمایندگی:', reply_markup=kb)
    await callback.answer()


@router.callback_query(F.data.startswith('pgadmin:order:'))
async def panel_sale_order_detail(callback: CallbackQuery):
    if not _owner(callback): return
    oid = int(callback.data.rsplit(':',1)[-1])
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid)
        user = await session.get(User, order.user_id) if order else None
    if not order:
        await callback.answer('سفارش پیدا نشد.', show_alert=True); return
    options=[]
    if order.status == 'pending':
        options = [('✅ تأیید و ساخت پنل', f'pgadmin:approve:{oid}'),('❌ رد رسید',f'pgadmin:reject:{oid}')]
    if order.status == 'delivery_pending':
        options = [('📨 ارسال دوباره مشخصات', f'pgadmin:deliver:{oid}')]
    if order.status == 'review_required':
        options = [('🔎 استعلام حساب و نقش', f'pgadmin:probe:{oid}'),
                   ('⚠️ ابطال پس از بررسی دستی پنل', f'pgadmin:cancelreview:{oid}')]
    await edit_or_answer(callback,
        f'سفارش پنل #{oid}\nکاربر: {user.full_name if user else "-"}\n'
        f'Telegram ID: {user.telegram_id if user else "-"}\nنام کاربری: {order.username}\n'
        f'مبلغ: {order.amount_irt:,} تومان\nوضعیت: {order.status}',
        reply_markup=_kb(*options, ('🔙 سفارش‌ها','pgadmin:orders')))
    await callback.answer()


async def _deliver(bot, oid: int) -> bool:
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
        if not order or order.delivery_started or order.status != 'delivery_pending' or not order.password_encrypted or not order.admin_id:
            return False
        user = await session.get(User, order.user_id)
        server = await session.get(Server, order.server_id)
        password = decrypt_text(order.password_encrypted)
        destination = user.telegram_id
        text = (f'🎉 تبریک! شما با موفقیت به‌عنوان نماینده ما انتخاب شدید.\n'
                f'✅ پنل نمایندگی PasarGuard شما فعال شد!\n\n'
                f'🌐 لینک ورود: {login_url(server)}\n'
                f'👤 نام کاربری: {order.username}\n🔑 رمز عبور: {password}\n\n'
                '🔒 دسترسی شما محدود به ساخت، مشاهده، ویرایش، تمدید و حذف یوزرهای متعلق به خودتان است.\n'
                'پس از اولین ورود، در صورت نیاز رمز را تغییر دهید و این پیام را نزد خود محفوظ نگه دارید.')
        order.delivery_started = started = datetime.utcnow()
        await session.commit()
    try:
        posted = await bot.send_message(
            destination, text, parse_mode=None,
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')
            ]]),
        )
        if not getattr(posted,'message_id',None):
            return False
    except Exception as exc:
        from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
        if isinstance(exc, (TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter)):
            async with SessionLocal.begin() as s:
                row = await s.get(PasarGuardPanelOrder, oid, with_for_update=True)
                if row and row.status == 'delivery_pending' and row.delivery_started == started:
                    row.delivery_started = None
        logger.warning('Panel delivery unconfirmed order=%s type=%s', oid, type(exc).__name__)
        return False
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
        if order and order.status == 'delivery_pending' and order.delivery_started == started:
            order.delivery_started = None
            # Password remains encrypted at rest so its owner can explicitly reveal it in My Panels.
            order.status = 'approved'
            await session.commit()
    # The buyer can open a fresh home menu using the explicit restart button above.
    # Do not send an unsolicited home screen to the admin or buyer after fulfillment.
    return True


@router.callback_query(F.data.startswith('pgadmin:approve:'))
async def panel_sale_approve(callback: CallbackQuery):
    if not _owner(callback):
        await callback.answer('دسترسی ندارید.', show_alert=True); return
    oid = int(callback.data.rsplit(':',1)[-1])
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
        if not order or order.status != 'pending':
            await callback.answer('این سفارش قابل تأیید مجدد نیست.', show_alert=True); return
        server = await session.get(Server, order.server_id)
        if not server or not server.is_active or server.server_type != 'pasarguard' or (server.meta or {}).get('scope') not in {'reseller','all'}:
            await callback.answer('پنل در دسترس نیست.', show_alert=True); return
        username, password = order.username, decrypt_text(order.password_encrypted)
        order.status = 'processing'
        order.reviewed_at = datetime.utcnow()
        await session.commit()
    try:
        await callback.answer('در حال ساخت اکانت محدود در PasarGuard...')
    except Exception as exc:
        logger.warning('Panel acknowledgement failed order=%s (%s)', oid, type(exc).__name__)
    try:
        result = await PanelResellerProvisioner().create_account(server, username, password, max_users=int(order.payg_max_users or 0))
    except Exception:
        logger.exception('PasarGuard panel account provisioning failed for order %s', oid)
        async with SessionLocal() as session:
            order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
            if order and order.status == 'processing':
                # A network timeout could occur AFTER upstream creation; no blind retry.
                order.status = 'review_required'
                from app.database.models import MiniAppOperation
                op=await session.scalar(select(MiniAppOperation).where(MiniAppOperation.kind=='reseller_join',MiniAppOperation.result['panel_id'].as_integer()==oid))
                if op:
                    op.status='review';op.result={**op.result,'message':'ساخت پنل نیازمند بررسی مدیر است؛ دوباره پرداخت نکنید.'}
                await session.commit()
        await callback.message.answer(f'⚠️ سفارش #{oid}: ساخت/تأیید پنل کامل نشد. قبل از هر تلاش جدید، یوزرنیم را در PasarGuard بررسی کنید. هیچ اکانت گسترده‌ای ایجاد نمی‌شود.')
        return
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
        if not order or order.status != 'processing':
            logger.error('Panel order %s changed during provisioning; operator review required', oid)
            return
        order.admin_id = int(result['admin_id']) if result.get('admin_id') is not None else None
        if not order.admin_id:
            order.status = 'review_required'
            from app.database.models import MiniAppOperation
            parent=await session.scalar(select(MiniAppOperation).where(MiniAppOperation.kind=='reseller_join',MiniAppOperation.result['panel_id'].as_integer()==oid))
            if parent:
                parent.status='review';parent.result={**parent.result,'message':'شناسه پنل ساخته‌شده تأیید نشد؛ مدیر باید سفارش را بررسی کند.'}
        else:
            order.role_id = int(result['role_id'])
            order.status = 'delivery_pending'
            session.add(PasarGuardPanelMeter(order_id=order.id, gb_price_irt=int(order.payg_gb_price_irt or 0),
                hourly_price_irt=int(order.payg_hourly_price_irt or 0), max_users=int(order.payg_max_users or 0)))
            from app.services.reseller_onboarding import finalize_panel
            await finalize_panel(session, order)
            order.reviewed_by = callback.from_user.id
            order.reviewed_at = datetime.utcnow()
        await session.commit()
    if not order.admin_id:
        await callback.message.answer('⚠️ حساب ساخته شد اما Admin ID برنگشت؛ ارسال مشخصات تا بررسی متوقف است.')
        return
    sent = await _deliver(callback.message.bot, oid)
    if sent:
        async with SessionLocal() as session:
            approved_order = await session.get(PasarGuardPanelOrder, oid)
            buyer = await session.get(User, approved_order.user_id) if approved_order else None
            approved_server = await session.get(Server, approved_order.server_id) if approved_order else None
        if approved_order:
            summary = (
                f'✅ رسید پنل نمایندگی PasarGuard تأیید شد\n'
                f'🧾 شماره سفارش: #{oid}\n'
                f'👤 نام خریدار: {buyer.full_name if buyer else "-"}\n'
                f'🔢 آیدی عددی: {buyer.telegram_id if buyer else "-"}\n'
                f'🆔 یوزرنیم تلگرام: @{buyer.username if buyer and buyer.username else "ندارد"}\n'
                f'📦 پنل خریداری‌شده: {approved_order.username}\n'
                f'🖥 سرور: {approved_server.name if approved_server else "-"}\n'
                f'💰 مبلغ: {approved_order.amount_irt:,} تومان\n'
                f'📅 تاریخ خرید: {date_label(approved_order.created_at)}'
            )
            await notify_receipt_review(callback.message.bot, summary, reviewer_id=callback.from_user.id)
    await callback.message.answer('✅ پنل ساخته شد و مشخصات ورود ارسال شد.' if sent else
        f'⚠️ پنل ساخته شد اما تحویل مشخصات تأیید نشد.  در سفارش #{oid} دکمه ارسال دوباره مشخصات موجود است.')
    try:
        await callback.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ تایید شد',callback_data='noop')]]))
    except Exception: pass


@router.callback_query(F.data.startswith('pgadmin:deliver:'))
async def panel_sale_deliver(callback: CallbackQuery):
    if not _owner(callback): return
    oid = int(callback.data.rsplit(':',1)[-1])
    sent = await _deliver(callback.message.bot, oid)
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid)
    if sent or (order and order.status == 'approved'):
        await callback.answer('✅ ارسال شد.' if sent else 'این سفارش قبلاً تحویل شده است.', show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=_kb(('✅ تحویل شد','noop')))
        except Exception as exc:
            logger.info('Panel status edit unavailable (%s)',type(exc).__name__)
    elif order and order.delivery_started:
        await callback.answer('نتیجه ارسال هنوز مشخص نیست. ابتدا تحویل به خریدار را بررسی کنید.', show_alert=True)
        stamp = order.delivery_started.strftime('%Y%m%d%H%M%S%f')
        await callback.message.answer(f'سفارش #{oid} • خریدار از «پنل‌های من» هم به مشخصات دسترسی دارد. فقط پس از بررسی عدم تحویل، ارسال را آزاد کنید.',
            reply_markup=_kb(('پس از بررسی، تحویل نشده است', f'pgadmin:unlock:{oid}:{stamp}'),('بازگشت',f'pgadmin:order:{oid}')))
    else:
        await callback.answer('ارسال انجام نشد. وضعیت سفارش و دسترسی خریدار به ربات را بررسی کنید.',show_alert=True)


@router.callback_query(F.data.regexp(r'^pgadmin:unlock:\d+:\d{20}$'))
async def unlock_delivery(callback: CallbackQuery):
    if not _owner(callback): return
    _,_,oid,stamp = callback.data.split(':')
    async with SessionLocal.begin() as session:
        order = await session.get(PasarGuardPanelOrder,int(oid),with_for_update=True)
        if (order and order.status=='delivery_pending' and order.delivery_started
                and order.delivery_started.strftime('%Y%m%d%H%M%S%f')==stamp
                and (datetime.utcnow()-order.delivery_started).total_seconds() >= 120):
            order.delivery_started=None
            result='ارسال مجدد از جزئیات سفارش مجاز شد. هنوز پیامی ارسال نشده است.'
        else:
            result='این درخواست قدیمی است یا هنوز دو دقیقه از شروع ارسال نگذشته است.'
    await callback.answer(result,show_alert=True)


@router.callback_query(F.data.startswith('pgadmin:reject:'))
async def panel_sale_reject(callback: CallbackQuery, state: FSMContext):
    from app.bot.rejection import PanelReceiptReject, prompt
    if not _owner(callback): return
    oid = int(callback.data.rsplit(':',1)[-1])
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid)
        if not order or order.status != 'pending':
            await callback.answer('این سفارش قابل رد نیست.', show_alert=True); return
    await prompt(callback, state, PanelReceiptReject.confirm, 'panel', oid,
                 f'رسید خرید پنل #{oid} رد شود؟', f'pgadmin:approve:{oid}',
                 original_message=callback.message.message_id)
    await callback.answer()


@router.callback_query(F.data.startswith('pgadmin:confirm_reject:'))
async def confirm_panel_rejection(callback: CallbackQuery, state: FSMContext):
    from app.bot.rejection import active_draft, dismiss
    if not _owner(callback): return
    data = await active_draft(callback, state)
    if not data or data['rejection_kind'] != 'panel': return
    oid = data['rejection_id']
    await state.clear()
    await dismiss(callback)
    if data.get('close_review'):
        return await _close_review(callback,oid)
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
        if not order or order.status != 'pending':
            await callback.answer('این سفارش قابل رد نیست.', show_alert=True); return
        user = await session.get(User, order.user_id)
        destination = user.telegram_id
        order.status = 'rejected'; order.password_encrypted = None
        order.reviewed_at = datetime.utcnow(); order.reviewed_by = callback.from_user.id
        await session.commit()
    try:
        await callback.message.bot.send_message(destination, f'❌ رسید خرید پنل نمایندگی (سفارش #{oid}) تأیید نشد. برای پیگیری به پشتیبانی پیام دهید.')
    except Exception: logger.exception('Failed to notify rejected panel order %s', oid)
    try:
        await callback.message.bot.edit_message_reply_markup(chat_id=callback.message.chat.id, message_id=data['original_message'], reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='❌ رد شد',callback_data='noop')]]))
    except Exception: pass
    await callback.answer('سفارش رد شد.', show_alert=True)


@router.callback_query(F.data.startswith('pgadmin:cancelreview:'))
async def panel_sale_cancel_failed(callback: CallbackQuery, state: FSMContext):
    from app.bot.rejection import PanelReceiptReject, prompt
    if not _owner(callback): return
    oid = int(callback.data.rsplit(':',1)[-1])
    await prompt(callback, state, PanelReceiptReject.confirm, 'panel', oid,
        f'سفارش #{oid} فقط پس از تطبیق حساب پنل و تعیین تکلیف وجه بسته شود. وضعیت را بررسی کرده‌اید؟',
        f'pgadmin:order:{oid}', close_review=True)
    await callback.answer()


async def _close_review(callback, oid):
    """Manual terminal state only, never a blind second provisioning attempt."""
    if not _owner(callback): return
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid, with_for_update=True)
        if not order or order.status != 'review_required':
            await callback.answer('این سفارش در وضعیت بررسی نیست.', show_alert=True); return
        order.status = 'rejected'
        order.rejection_reason = 'بستن پس از تأیید بررسی دستی حساب و وجه توسط مدیر'
        from app.database.models import MiniAppOperation
        parent=await session.scalar(select(MiniAppOperation).where(MiniAppOperation.kind=='reseller_join',MiniAppOperation.result['panel_id'].as_integer()==oid))
        if parent and parent.status in {'review','processing'}:
            parent.status='rejected';parent.result={**parent.result,'message':'سفارش پنل پس از بررسی مدیر بسته شد؛ برای پیگیری پرداخت با پشتیبانی تماس بگیرید.'}
        order.password_encrypted = None
        order.reviewed_by = callback.from_user.id
        order.reviewed_at = datetime.utcnow()
        await session.commit()
    await callback.answer('سفارش برای بررسی دستی بسته شد. حساب احتمالی در PasarGuard را بررسی/حذف کنید.', show_alert=True)


@router.callback_query(F.data.startswith('pgadmin:probe:'))
async def panel_sale_probe(callback: CallbackQuery):
    from app.services.pasarguard_panel_sales import _verify_reseller_role
    if not _owner(callback):
        return
    oid = int(callback.data.rsplit(':', 1)[-1])
    async with SessionLocal() as session:
        order = await session.get(PasarGuardPanelOrder, oid)
        if not order or order.status != 'review_required':
            return await callback.answer('این سفارش در وضعیت بررسی نیست.', show_alert=True)
        server = await session.get(Server, order.server_id)
        if not server or not server.is_active or server.server_type != 'pasarguard':
            return await callback.answer('سرور سفارش در دسترس نیست.', show_alert=True)
    await callback.answer()
    provider = PanelResellerProvisioner()
    try:
        # Never use ensure_safe_role here. It can write to the upstream panel.
        await provider.require_provisioning_access(server)
        result = await provider.client._request(server, 'GET', '/api/admins',
            params={'username': order.username, 'limit': 100})
        hits = [a for a in result['admins'] if a['username'].casefold() == order.username.casefold()]
        if len(hits) != 1:
            summary = 'یک حساب یکتا پیدا نشد. سوابق پنل را دستی بررسی کنید.'
        else:
            row = hits[0]
            role_id = int(row['role']['id'])
            role = await provider.client._request(server, 'GET', f'/api/admin-role/{role_id}')
            _verify_reseller_role(role)
            overrides = row.get('permission_overrides') or {}
            if (row.get('is_sudo') or row.get('status') != 'active'
                    or int(role['id']) != role_id or (order.role_id and role_id != order.role_id)
                    or set(overrides) - {'max_users'}
                    or int(overrides.get('max_users') or 0) != int(order.payg_max_users or 0)):
                summary = 'حساب پیدا شد. نقش، محدودیت یا وضعیت آن مطابق سفارش نیست.'
            elif not order.admin_id or int(row['id']) != order.admin_id:
                summary = 'نام، نقش و سقف کاربر مطابق است. تعلق حساب به سفارش احراز نشد.'
            else:
                summary = 'شناسه، نقش و سقف کاربر مطابق است. تحویل را دستی بررسی کنید.'
    except Exception:
        summary = 'استعلام یا بررسی نقش کامل نشد. وضعیت حساب نامشخص است.'
    await callback.message.bot.send_message(callback.from_user.id,
        f'🔎 سفارش پنل #{oid} · {summary} هیچ تغییری اعمال نشد.', parse_mode=None)
