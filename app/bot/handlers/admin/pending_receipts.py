"""Pending receipt inbox shared by owners and delegated card reviewers."""
from __future__ import annotations

from html import escape
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select, and_, or_, func
from app.services.order_work import needs_review, resend_existing, queued

from app.core.config import settings
from app.database.session import SessionLocal
from app.database.models import Order, PaymentCard, ResellerTopupRequest, PasarGuardPanelOrder, User, Plan, Server, ResellerPackage, ClientService
from app.bot.utils import edit_or_answer
from app.bot.ui_navigation import navigation_page, receipt_message
from app.services.receipt_inbox import visible_receipt, is_archived, archive_receipt
from app.bot.keyboards.common import back_button
from app.bot.payment_audit import order_summary, date_label, _text

from app.services.receipt_status import ORDER_RECEIPT_OPEN_STATUSES, PANEL_RECEIPT_OPEN_STATUSES, receipt_status_label

router = Router()


def _main_admin(uid: int) -> bool:
    return int(uid) in set(settings.admin_ids or []) or int(uid) in set(settings.owner_ids or [])


async def is_receipt_reviewer(uid: int) -> bool:
    if _main_admin(uid):
        return True
    async with SessionLocal() as session:
        return bool((await session.execute(select(PaymentCard.id).where(
            PaymentCard.is_active.is_(True), PaymentCard.reviewer_telegram_id == uid).limit(1))).first())


PAGE_SIZE = 20


async def _visible_receipts(uid: int, page=0, oldest=False, totals=None):
    def window(query, model):
        sort = model.id.asc() if oldest else model.id.desc()
        return query.order_by(sort).offset(page * PAGE_SIZE).limit(PAGE_SIZE + 1)

    is_admin = _main_admin(uid)
    async with SessionLocal() as session:
        open_receipt = and_(Order.status.in_(ORDER_RECEIPT_OPEN_STATUSES),
                            Order.receipt_file_id.is_not(None), Order.receipt_file_id != '')
        if is_admin:
            open_receipt = or_(open_receipt,
                and_(Order.status.in_(('processing','failed')), or_(
                    Order.checkout_key.is_not(None), Order.payment_intent.is_not(None),
                    Order.pricing_meta['verified_gateway'].as_string().is_not(None),
                    Order.pricing_meta['work_stage'].as_string()=='review')),
                and_(Order.status == 'paid', or_(
                    Order.pricing_meta['delivery_pending'].as_boolean().is_(True),
                    Order.pricing_meta['commission_pending'].as_boolean().is_(True),
                    Order.pricing_meta['bridge_review'].as_boolean().is_(True))))
        order_query = select(Order).where(visible_receipt('order',Order), open_receipt)
        panel_query = select(PasarGuardPanelOrder).where(visible_receipt('panel',PasarGuardPanelOrder),PasarGuardPanelOrder.status.in_(PANEL_RECEIPT_OPEN_STATUSES))
        if not is_admin:
            # Apply reviewer scope BEFORE the limit; other vendors must not hide this inbox.
            order_query = order_query.where(Order.receipt_reviewer_telegram_id == uid)
            panel_query = panel_query.join(PaymentCard, PasarGuardPanelOrder.card_id == PaymentCard.id).where(PaymentCard.reviewer_telegram_id == uid)
        topup_query = select(ResellerTopupRequest).where(
            visible_receipt('reseller',ResellerTopupRequest), ResellerTopupRequest.status == 'pending')
        if totals is not None:
            for q in ([order_query,panel_query,topup_query] if is_admin else [order_query,panel_query]):
                totals.append(await session.scalar(select(func.count()).select_from(q.subquery())))
        order_rows = list(await session.scalars(window(order_query, Order)))
        panel_rows = list(await session.scalars(window(panel_query, PasarGuardPanelOrder)))
        topups = list(await session.scalars(window(topup_query, ResellerTopupRequest))) if is_admin else []
        cards = {x.id: x for x in (await session.execute(select(PaymentCard))).scalars().all()}
        # Snapshot reviewer in Order is authoritative; do not retroactively
        # reassign old receipts after a payment card is edited.
        orders = [o for o in order_rows if is_admin or int(o.receipt_reviewer_telegram_id or 0) == uid]
        panels = [o for o in panel_rows if is_admin or int(getattr(cards.get(o.card_id), 'reviewer_telegram_id', 0) or 0) == uid]
        return orders, panels, topups


@router.message(Command('pending_receipts'))
async def pending_receipts_command(message: Message):
    if not await is_receipt_reviewer(message.from_user.id):
        return
    await message.answer('🧾 رسیدهای تأییدنشده', reply_markup=await pending_receipts_keyboard(message.from_user.id))


async def pending_receipts_keyboard(uid: int, page=0, oldest=False):
    totals = []
    orders, panels, topups = await _visible_receipts(uid, page, oldest, totals)
    rows = []
    # Show the buyer and purchased item in the inbox, not only a numeric order ID.
    user_ids = {o.user_id for o in [*orders[:PAGE_SIZE], *panels[:PAGE_SIZE], *topups[:PAGE_SIZE]]}
    plan_ids = {o.plan_id for o in orders[:PAGE_SIZE] if o.plan_id}
    package_ids = {o.package_id for o in topups[:PAGE_SIZE] if o.package_id}
    async with SessionLocal() as session:
        users = {u.id: u for u in (await session.execute(select(User).where(User.id.in_(user_ids)))).scalars().all()} if user_ids else {}
        plans = {p.id: p for p in (await session.execute(select(Plan).where(Plan.id.in_(plan_ids)))).scalars().all()} if plan_ids else {}
        packages = {p.id: p for p in (await session.execute(select(ResellerPackage).where(ResellerPackage.id.in_(package_ids)))).scalars().all()} if package_ids else {}
    def owner_label(row):
        u = users.get(row.user_id)
        return str((u.full_name or u.username or u.telegram_id) if u else row.user_id)[:18]
    for o in orders[:PAGE_SIZE]:
        plan = plans.get(o.plan_id)
        what = 'شارژ کیف پول' if (o.payment_method or '').startswith('wallet_topup:') else (plan.title if plan else 'خرید / تمدید')
        rows.append([InlineKeyboardButton(text=f'{receipt_status_label(o.status)} | #{o.id} {owner_label(o)} | {str(what)[:20]}', callback_data=f'pending_receipts:order:{o.id}')])
    for o in panels[:PAGE_SIZE]:
        rows.append([InlineKeyboardButton(text=f'{receipt_status_label(o.status)} | 💼 #{o.id} {owner_label(o)} | {o.username}', callback_data=f'pending_receipts:panel:{o.id}')])
    for o in topups[:PAGE_SIZE]:
        title = packages[o.package_id].title if o.package_id in packages else 'شارژ نمایندگی'
        rows.append([InlineKeyboardButton(text=f'🤝 #{o.id} {owner_label(o)} | {str(title)[:20]}', callback_data=f'pending_receipts:reseller:{o.id}')])
    if not rows:
        rows.append([InlineKeyboardButton(text='✅ رسید تأییدنشده‌ای وجود ندارد', callback_data='noop')])
    nav = []
    def route(index):
        return f'pending_receipts:list:{index}:{int(oldest)}'
    if page:
        nav.append(InlineKeyboardButton(text='قبلی', callback_data=route(page-1)))
    if any(len(part)>PAGE_SIZE for part in (orders, panels, topups)):
        nav.append(InlineKeyboardButton(text='بعدی', callback_data=route(page+1)))
    if nav:
        rows.append(nav)
    if page==0 and not oldest:
        rows.append([InlineKeyboardButton(text='🔄 بروزرسانی', callback_data='pending_receipts:list')])
    rows.append([InlineKeyboardButton(text=f'🔄 صفحه {page+1} · مجموع {sum(totals)}', callback_data=route(page)),
                 InlineKeyboardButton(text='جدیدترین اول' if oldest else 'قدیمی‌ترین اول',
                                      callback_data=f'pending_receipts:list:0:{int(not oldest)}')])
    if _main_admin(uid):
        rows.append([InlineKeyboardButton(text='🗃 بایگانی',callback_data='receipt_archive:0'),
                     InlineKeyboardButton(text='🔎 جست‌وجوی سفارش',callback_data='work:help')])
    rows.append([back_button('back:admin' if _main_admin(uid) else 'back:main')])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(F.data.regexp(r'^pending_receipts:list(?::[0-9]{1,8}:[01])?$'))
async def pending_receipts_list(callback: CallbackQuery):
    if not await is_receipt_reviewer(callback.from_user.id):
        await callback.answer('دسترسی ندارید', show_alert=True); return
    parts = callback.data.split(':')
    page, oldest = (int(parts[2]), parts[3]=='1') if len(parts)==4 else (0,False)
    await edit_or_answer(callback, '🧾 رسیدهای تأییدنشده\nفهرست بر اساس وضعیت فعلی پرداخت‌ها بروزرسانی می‌شود.',
                         reply_markup=await pending_receipts_keyboard(callback.from_user.id, page, oldest))
    await callback.answer()


@router.callback_query(F.data.startswith('pending_receipts:order:'))
@router.callback_query(F.data.startswith('pending_receipts:panel:'))
@router.callback_query(F.data.startswith('pending_receipts:reseller:'))
@navigation_page
async def pending_receipts_detail(callback: CallbackQuery):
    uid = int(callback.from_user.id)
    if not await is_receipt_reviewer(uid):
        await callback.answer('دسترسی ندارید', show_alert=True); return
    kind, oid = callback.data.split(':')[-2:]
    try: oid = int(oid)
    except ValueError:
        await callback.answer('شناسه نامعتبر', show_alert=True); return
    async with SessionLocal() as session:
        if await is_archived(session,kind,oid):
            await callback.answer('این رسید از فهرست حذف شده است.',show_alert=True);return
        if kind == 'order':
            order = await session.get(Order, oid)
            privileged = _main_admin(uid) and order and (order.status in ('failed','processing')
                or (order.status=='paid' and order.service_id and any((order.pricing_meta or {}).get(k) for k in ('delivery_pending','bridge_review','commission_pending'))))
            if not privileged and (not order or order.status not in ORDER_RECEIPT_OPEN_STATUSES
                    or not order.receipt_file_id or not (_main_admin(uid) or order.receipt_reviewer_telegram_id == uid)):
                await callback.answer('رسید موجود یا قابل مشاهده نیست', show_alert=True); return
            user = await session.get(User, order.user_id)
            plan = await session.get(Plan, order.plan_id) if order.plan_id else None
            service = await session.get(ClientService, order.service_id) if order.service_id else None
            server_id = (service.server_id if service else plan.server_id if plan else None)
            server = await session.get(Server, server_id) if server_id else None
            file_id = order.receipt_file_id
            desc = order_summary(order, user, plan, server, service, event='🧾 رسید سفارش')
            desc += '\n\nوضعیت هنگام نمایش: ' + receipt_status_label(order.status)
            data = order.pricing_meta or {}
            if order.status == 'paid':
                desc += '\n✅ پرداخت ثبت شده است. ' + ('تحویل ثبت شده.' if data.get('buyer_delivery_done') else 'تحویل تأیید نشده.')
                if data.get('commission_pending'):
                    desc += '\n⏳ پورسانت در صف تکمیل است.'
                if data.get('bridge_review'):
                    desc += '\n⚠️ گزارش تحویل بریج نیاز به بررسی دارد.'
                actions = [('📎 ارسال دوبارهٔ فایل' if (order.pricing_meta or {}).get('attachment_pending') else '📨 ارسال مجدد همان سرویس', f'work:send:{oid}')]
                if data.get('bridge_review'):
                    actions.append(('🔄 تکرار گزارش تحویل بریج', f'work:report:{oid}'))
            elif (order.pricing_meta or {}).get('sanaei_node_review'):
                desc += '\n⚠️ نتیجه اعمال تغییر در نودهای سنایی نامشخص است؛ قبل از تکرار، بررسی دستی لازم است.'
                actions = [('⚠️ بررسی دستی سنایی', f'order:node_review:{oid}')]
            elif data.get('gateway_late_payment') or data.get('bridge_late_payment'):
                desc += '\n⚠️ پرداخت دیرهنگام پس از بسته شدن سفارش. وجه و تخفیف را دستی تطبیق دهید.'
                actions = []
            elif needs_review(order) or (order.status=='failed' and not order.receipt_file_id):
                desc += '\n⚠️ نتیجه عملیات نامعلوم است. پیش از هر اقدام وجود سرویس و آخرین تمدید را بررسی کنید.'
                actions = [('🔎 بررسی نتیجه در پنل', f'work:probe:{oid}')] if _main_admin(uid) else []
            elif order.status == 'processing':
                desc += '\nاین سفارش در حال پردازش است؛ تأیید مجدد و رد رسید تا پایان عملیات غیرفعال است.'
                actions = [('🔄 بررسی وضعیت اجرا', f'work:status:{oid}')] if _main_admin(uid) else []
            else:
                label = '🔁 تلاش مجدد پس از اصلاح خطا' if order.status == 'failed' else '✅ تایید'
                if order.status == 'failed':
                    failure = (order.pricing_meta or {}).get('receipt_last_failure') or {}
                    reason = failure.get('reason') if isinstance(failure, dict) else None
                    desc += '\n' + escape(str(reason or 'ساخت یا تمدید قبلی انجام نشد؛ تنظیمات پلن و اینباندها را بررسی و اصلاح کنید.')[:600])
                actions = [(label, f'wallet_topup:approve:{oid}' if (order.payment_method or '').startswith('wallet_topup:') else f'order:approve:{oid}'),
                           ('❌ رد', f'wallet_topup:reject:{oid}' if (order.payment_method or '').startswith('wallet_topup:') else f'order:reject:{oid}')]
        elif kind == 'panel':
            order = await session.get(PasarGuardPanelOrder, oid)
            card = await session.get(PaymentCard, order.card_id) if order and order.card_id else None
            if not order or order.status not in PANEL_RECEIPT_OPEN_STATUSES or not (_main_admin(uid) or card and card.reviewer_telegram_id == uid):
                await callback.answer('سفارش قابل مشاهده نیست', show_alert=True); return
            user = await session.get(User, order.user_id)
            server = await session.get(Server, order.server_id)
            file_id = order.receipt_file_id if order.receipt_file_id != 'FREE' else None
            desc = '\n'.join([
                f'💼 رسید خرید پنل PasarGuard #{oid}',
                f'👤 نام خریدار: {_text(user.full_name if user else None)}',
                f'🔢 آیدی عددی: {_text(user.telegram_id if user else None)}',
                f'🆔 یوزرنیم تلگرام: @{_text(user.username)}' if user and user.username else '🆔 یوزرنیم تلگرام: ندارد',
                f'📦 مورد خریداری‌شده: پنل نمایندگی PasarGuard',
                f'🔐 یوزرنیم پنل: {_text(order.username)}',
                f'🖥 سرور: {_text(server.name if server else None)}',
                f'💰 مبلغ: {int(order.amount_irt or 0):,} تومان',
                f'📅 تاریخ خرید: {date_label(order.created_at)}',
            ])
            desc += '\nوضعیت: ' + receipt_status_label(order.status)
            actions = []
            if _main_admin(uid) and order.status == 'pending':
                actions = [('✅ تایید و ساخت', f'pgadmin:approve:{oid}'), ('❌ رد', f'pgadmin:reject:{oid}')]
            elif _main_admin(uid) and order.status == 'delivery_pending':
                actions = [('📨 ارسال دوباره مشخصات', f'pgadmin:deliver:{oid}')]
            elif order.status == 'review_required':
                if _main_admin(uid):
                    actions = [('🔎 پیگیری در سفارش‌های پنل', f'pgadmin:order:{oid}')]
                desc += '\nقبل از هر اقدام جدید، وجود اکانت را در پاسارگارد بررسی کنید؛ ساخت مجدد خودکار فعال نیست.'
        else:
            if not _main_admin(uid):
                await callback.answer('دسترسی ندارید', show_alert=True); return
            order = await session.get(ResellerTopupRequest, oid)
            if not order or order.status != 'pending':
                await callback.answer('سفارش موجود نیست', show_alert=True); return
            user = await session.get(User, order.user_id)
            package = await session.get(ResellerPackage, order.package_id) if order.package_id else None
            file_id = order.receipt_file_id
            desc = '\n'.join([
                f'🤝 رسید شارژ نمایندگی #{oid}',
                f'👤 نام خریدار: {_text(user.full_name if user else None)}',
                f'🔢 آیدی عددی: {_text(user.telegram_id if user else None)}',
                f'🆔 یوزرنیم تلگرام: @{_text(user.username)}' if user and user.username else '🆔 یوزرنیم تلگرام: ندارد',
                f'📦 مورد خریداری‌شده: {_text(package.title if package else "شارژ حجم نمایندگی")}',
                f'💾 حجم: {order.volume_bytes / 1024**3:.2f} گیگابایت',
                f'💰 مبلغ: {int(order.amount_irt or 0):,} تومان',
                f'📅 تاریخ خرید: {date_label(order.created_at)}',
            ])
            actions = [('✅ تایید', f'resadmin:req_approve:{oid}'), ('❌ رد', f'resadmin:req_reject:{oid}')]
    rows=[[InlineKeyboardButton(text=label,callback_data=code)] for label,code in actions]
    if kind=='order' and _main_admin(uid):
        rows.append([InlineKeyboardButton(text='📋 تاریخچه عملیات', callback_data=f'work:history:{oid}')])
    if _main_admin(uid) and order.status not in ('processing','delivery_pending','paid','review_required') and not (kind=='order' and needs_review(order)):
        rows.append([InlineKeyboardButton(text='🗑 حذف رسید از فهرست',callback_data=f'pending_receipts:delete:{kind}:{oid}')])
    rows.append([back_button('pending_receipts:list')])
    keyboard=InlineKeyboardMarkup(inline_keyboard=rows)
    # A reusable navigation page may show a different order by the time
    # a worker finishes. Only register a dedicated, immutable receipt message.
    dedicated = False
    if settings.RECEIPTS_ENABLED and kind == 'order':
        from app.receipts.matching import direct_card
        dedicated = direct_card(order)
    sender = receipt_message(_send_detail) if dedicated else _send_detail
    posted = await sender(callback, uid, file_id, desc, keyboard, oid)
    if dedicated:
        from app.receipts.telegram_sync import remember
        await remember(SessionLocal, callback.message.bot, order, uid, posted, detail=True)
    await callback.answer()


async def _send_detail(callback, uid, file_id, desc, keyboard, oid):
    if file_id:
        short_caption = desc if len(desc) <= 1000 else f'🧾 رسید سفارش #{oid}؛ جزئیات کامل در پیام بعدی.'
        delivered = False
        for send in (callback.message.bot.send_photo, callback.message.bot.send_document):
            try:
                posted = await send(uid, file_id, caption=short_caption, parse_mode='HTML', reply_markup=keyboard if len(desc) <= 1000 else None)
                delivered = True
                break
            except Exception:
                pass
        if not delivered:
            posted = await callback.message.bot.send_message(uid, desc + '\n⚠️ فایل رسید در دسترس نیست.', parse_mode='HTML', reply_markup=keyboard)
        elif len(desc) > 1000:
            posted = await callback.message.bot.send_message(uid, desc, parse_mode='HTML', reply_markup=keyboard)
    else:
        posted = await callback.message.bot.send_message(uid, desc, parse_mode='HTML', reply_markup=keyboard)
    return posted


@router.callback_query(F.data.startswith('pending_receipts:delete:'))
async def pending_receipt_delete_prompt(callback:CallbackQuery):
    if not _main_admin(callback.from_user.id):
        await callback.answer('دسترسی ندارید.',show_alert=True);return
    try:
        _,_,kind,raw=callback.data.split(':');ident=int(raw)
        if kind not in ('order','panel','reseller') or ident<=0:raise ValueError()
    except (TypeError,ValueError):
        await callback.answer('شناسه رسید معتبر نیست.',show_alert=True);return
    await edit_or_answer(callback,
        f'🗑 رسید #{ident} از فهرست تأییدنشده‌ها حذف شود؟\n\nاین کار فقط رسید را از این فهرست کنار می‌گذارد؛ سفارش، سوابق مالی و فایل رسید در دیتابیس باقی می‌مانند. پرداخت تأیید نمی‌شود و کیف پول یا سرویس تغییری نمی‌کند.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text='تأیید حذف از فهرست',callback_data=f'pending_receipts:delete_confirm:{kind}:{ident}')],
            [back_button(f'pending_receipts:{kind}:{ident}')]]))
    await callback.answer()


@router.callback_query(F.data.startswith('pending_receipts:delete_confirm:'))
async def pending_receipt_delete_confirm(callback:CallbackQuery):
    if not _main_admin(callback.from_user.id):
        await callback.answer('دسترسی ندارید.',show_alert=True);return
    try:
        _,_,kind,raw=callback.data.split(':');ident=int(raw)
        if kind not in ('order','panel','reseller') or ident<=0:raise ValueError()
    except (TypeError,ValueError):
        await callback.answer('شناسه رسید معتبر نیست.',show_alert=True);return
    try:
        async with SessionLocal() as session:
            await archive_receipt(session,kind,ident,callback.from_user.id)
            await session.commit()
    except (TypeError,ValueError) as exc:
        await edit_or_answer(callback,'❌ '+str(exc),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pending_receipts:list')]]))
        await callback.answer();return
    await edit_or_answer(callback,'✅ رسید از فهرست تأییدنشده‌ها حذف شد. سوابق سفارش و مالی حفظ شدند.',ui_final=True)
    await callback.answer()


@router.callback_query(F.data.startswith('receipt_exit:'))
async def exit_rejection(callback: CallbackQuery, state):
    from app.bot.rejection import active_draft, dismiss
    data = await active_draft(callback, state)
    if not data:
        return
    await state.clear()
    await dismiss(callback)
    if callback.data.startswith('receipt_exit:back:'):
        route = f"pending_receipts:{data['rejection_kind']}:{data['rejection_id']}"
        # Re-read permissions and current status before displaying any buttons.
        return await pending_receipts_detail(callback.model_copy(update={'data': route}))
    await callback.answer('رد رسید لغو شد. وضعیت سفارش تغییر نکرد.', show_alert=True)


def _buttons(*pairs):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=route)] for text,route in pairs])


@router.callback_query(F.data.regexp(r'^receipt_archive:[0-9]{1,8}$'))
async def archived_page(callback: CallbackQuery):
    from app.database.models import Setting
    from app.services.receipt_inbox import PREFIX
    if callback.from_user.id not in settings.admin_ids:
        return await callback.answer('دسترسی ندارید.', show_alert=True)
    page = int(callback.data.split(':')[-1])
    async with SessionLocal() as s:
        keys = list(await s.scalars(select(Setting.key).where(
            Setting.key.startswith(PREFIX, autoescape=True)).order_by(Setting.key).offset(page*20).limit(21)))
    choices = []
    for key in keys[:20]:
        kind, ident = key[len(PREFIX):].split(':')
        title = {'order':'سفارش', 'panel':'پنل', 'reseller':'شارژ نماینده'}.get(kind, '')
        if title and ident.isdecimal():
            choices.append((f'↩️ بازگردانی {title} #{ident}', f'receipt_restore:{kind}:{ident}'))
    if page:
        choices.append(('قبلی',f'receipt_archive:{page-1}'))
    if len(keys)>20:
        choices.append(('بعدی',f'receipt_archive:{page+1}'))
    choices.append(('🔙 بازگشت','pending_receipts:list'))
    await edit_or_answer(callback,'🗃 بایگانی رسیدها\nبازگردانی فقط روی نمایش در صندوق اثر دارد.',
                         reply_markup=_buttons(*choices))
    await callback.answer()


@router.callback_query(F.data.regexp(r'^receipt_restore:(order|panel|reseller):[0-9]{1,18}$'))
async def restore_receipt(callback: CallbackQuery):
    from app.database.models import Setting
    from app.services.receipt_inbox import MODELS, PREFIX
    if callback.from_user.id not in settings.admin_ids:
        return await callback.answer('دسترسی ندارید.', show_alert=True)
    _,kind,ident = callback.data.split(':')
    model,statuses = MODELS[kind]
    async with SessionLocal.begin() as s:
        item = await s.get(model, int(ident), with_for_update=True)
        archived = await s.get(Setting, f'{PREFIX}{kind}:{ident}', with_for_update=True)
        if archived:
            await s.delete(archived)
        opened = item and item.status in statuses
    await callback.answer('به صندوق برگشت.' if opened else 'این سفارش دیگر باز نیست.', show_alert=True)


@router.message(Command('order'))
async def find_order(message: Message):
    if message.from_user.id not in settings.admin_ids or message.chat.id != message.from_user.id:
        return
    oid = (message.text or '').partition(' ')[2].strip().lstrip('#')
    if not oid.isdecimal() or len(oid)>18:
        return await message.answer('شماره سفارش را مانند /order 123 بفرستید.')
    await show_history(message.bot, message.chat.id, int(oid))


async def show_history(bot, uid, oid):
    async with SessionLocal() as s:
        item = await s.get(Order, oid)
        if not item:
            return await bot.send_message(uid,'سفارش پیدا نشد.')
        data = item.pricing_meta or {}
        lines = [f'📋 سفارش #{oid} · {item.status}', f'ثبت سفارش · {item.created_at:%Y-%m-%d %H:%M} UTC']
        for field,title in (('receipt_processing_started_at','تأیید'), ('work_at','آخرین اجرا'),
                            ('reviewed_at','بررسی مدیر'), ('delivery_at','تلاش تحویل'), ('delivered_at','تحویل')):
            if data.get(field):
                lines.append(f'{title} · {str(data[field])[:19]} UTC')
        if item.paid_at:
            lines.append(f'ثبت پرداخت · {item.paid_at:%Y-%m-%d %H:%M} UTC')
        if item.status=='paid':
            lines.append('تحویل ثبت شده' if data.get('buyer_delivery_done') else 'ثبت تحویل تأیید نشده است.')
        if data.get('delivery_message_id'):
            lines.append(f"شناسهٔ پیام تحویل · {data['delivery_message_id']}")
        if isinstance(data.get('receipt_last_failure'),dict):
            lines.append(str(data['receipt_last_failure'].get('reason',''))[:300])
        if data.get('miniapp_method')=='bridge':
            lines.append('گزارش تحویل بریج ثبت شد' if data.get('bridge_delivery_reported') else 'گزارش تحویل بریج ثبت نشده است.')
        actions = []
        if item.status=='paid' and item.service_id:
            actions.append(('📨 ارسال مجدد همان سرویس', f'work:send:{oid}'))
        elif item.status in ORDER_RECEIPT_OPEN_STATUSES:
            actions.append(('مشاهدهٔ سفارش', f'pending_receipts:order:{oid}'))
        actions.append(('🔙 بازگشت','pending_receipts:list'))
    await bot.send_message(uid,'\n'.join(lines),parse_mode=None,reply_markup=_buttons(*actions))


@router.callback_query(F.data.startswith('work:'))
async def order_action(callback: CallbackQuery):
    from datetime import datetime, timedelta
    import secrets
    from app.receipts.models import ReceiptApproval
    uid = callback.from_user.id
    if uid not in settings.admin_ids or not callback.message or callback.message.chat.id != uid:
        return await callback.answer('فقط در گفت‌وگوی خصوصی مدیر اصلی.', show_alert=True)
    if callback.data=='work:help':
        return await callback.answer('شماره سفارش را مانند /order 123 بفرستید.',show_alert=True)
    _, action, raw, *args = callback.data.split(':')
    if not raw.isdecimal() or len(raw)>18:
        return await callback.answer('شماره معتبر نیست.')
    oid = int(raw)
    bot = callback.message.bot
    back = ('🔙 بازگشت','pending_receipts:list')
    if action=='history':
        await callback.answer()
        return await show_history(bot,uid,oid)
    if action=='send':
        await callback.answer()
        return await bot.send_message(uid,f'مشخصات فعلی سرویس سفارش #{oid} دوباره برای خریدار ارسال شود؟ مبلغ یا مدت تغییر نمی‌کند.',
            reply_markup=_buttons(('📨 ارسال به خریدار', f'work:deliver:{oid}'),back))
    if action=='deliver':
        await callback.answer()
        try:
            reasons = []
            sent = await resend_existing(SessionLocal,bot,oid,uid,reasons=reasons)
        except Exception:
            sent = False
        return await bot.send_message(uid,'✅ ارسال شد.' if sent else
            (reasons[0] if reasons else 'نتیجه ارسال مشخص نیست. ارتباط تلگرام و نتیجهٔ قبلی را بررسی کنید.'))
    async with SessionLocal() as s:
        item = await s.get(Order,oid,with_for_update=True)
        if not item:
            return await callback.answer('سفارش پیدا نشد.')
        data = dict(item.pricing_meta or {})
        if action=='report' and item.status=='paid' and data.get('bridge_review') and data.get('buyer_delivery_done'):
            item.pricing_meta = {**data,'bridge_review':False,'bridge_attempts':0,'bridge_due':''}
            await s.commit()
            return await callback.answer('گزارش دوباره در صف قرار گرفت.')
        if action=='status':
            job = await s.get(ReceiptApproval,oid) if settings.receipts_enabled else None
            if job and job.state=='attention' and item.status=='processing' and not data.get('work_stage'):
                if item.payment_method.startswith('wallet_topup:'):
                    # Credit and paid status commit atomically. No provider to call for a top-up.
                    item.status='waiting_receipt'
                    job.state='cancelled'
                else:
                    item.status='failed'
                    item.pricing_meta={**data,'work_stage':'review'}
                await s.commit()
                return await callback.answer('وضعیت به‌روز شد. سفارش را دوباره از صندوق باز کنید.', show_alert=True)
            return await callback.answer('کار در صف یا در حال اجراست. کار متوقف‌شده پس از ۲۰ دقیقه به بررسی می‌رود.',show_alert=True)
        if item.status!='failed' or not needs_review(item) or data.get('sanaei_node_review'):
            return await callback.answer('این اقدام دیگر معتبر نیست.', show_alert=True)
        if data.get('gateway_late_payment'):
            return await callback.answer('پرداخت پس از انقضای فاکتور، ابتدا وجه را تطبیق دهید.',show_alert=True)
        if data.get('bridge_late_payment'):
            return await callback.answer('پرداخت دیرهنگام بریج به تطبیق مالی نیاز دارد.',show_alert=True)
        if action=='resume':
            if (not args or not data.get('review_nonce') or data['review_nonce']!=args[0]
                    or data.get('review_actor')!=uid or data.get('review_until','')<datetime.utcnow().isoformat()
                    or item.payment_method.startswith('wallet_topup:')):
                return await callback.answer('تأیید بررسی معتبر نیست.',show_alert=True)
            if item.receipt_file_id:
                from app.receipts.matching import reserve_manual_reference
                if not await reserve_manual_reference(s,item):
                    return await callback.answer('شناسهٔ تراکنش مصرف شده است.',show_alert=True)
            elif not (data.get('wallet_reserved') or data.get('verified_gateway') or
                      (item.checkout_key and data.get('miniapp_method') in ('bridge','wallet','admin_free'))):
                return await callback.answer('مدرک پرداخت موجود نیست.',show_alert=True)
            for key in ('review_nonce','miniapp_needs_review','review_until'):
                data.pop(key,None)
            item.pricing_meta=queued(data,work_actor=uid,reviewed_at=datetime.utcnow().isoformat())
            item.status='processing'
            await s.commit()
            return await callback.answer('در صف ادامه قرار گرفت. پرداخت تکرار نمی‌شود.',show_alert=True)
        if action!='probe':
            return await callback.answer('درخواست معتبر نیست.')
        plan = await s.get(Plan,item.plan_id) if item.plan_id else None
        svc = await s.get(ClientService,item.service_id) if item.service_id else None
        if not plan or (item.service_id and (not svc or svc.user_id!=item.user_id)):
            return await callback.answer('پلن یا مالکیت را بررسی کنید.',show_alert=True)
        server = await s.get(Server,svc.server_id if svc else plan.server_id)
        if not server or not server.is_active:
            return await callback.answer('سرور در دسترس نیست.',show_alert=True)
        user = await s.get(User,item.user_id)
        name = ((svc.xui_email or svc.client_username) if svc else
                data.get('miniapp_username') or (item.payment_method.split(':')[1]
                if item.payment_method.startswith(('card:','crypto:')) else f'user{user.telegram_id}_{oid}'))
        await s.commit()
    await callback.answer()
    from app.bot.handlers.public.buy import XuiService, PasarGuardService, MikroTikService
    try:
        if server.server_type=='xui':
            exists = await XuiService().client_username_exists(server,name)
        elif server.server_type in ('nx','rebecca','pasarguard'):
            exists = bool(await PasarGuardService().get_user(server,name))
        elif server.server_type=='mikrotik':
            exists = bool(await MikroTikService().get_user(server,name))
        else:
            raise ValueError()
    except Exception:
        return await bot.send_message(uid,'استعلام ناموفق بود. عملیات مالی و سرویس تغییری نکرد.')
    msg = f'🔎 سفارش #{oid} · {server.name} · {name}\n' + ('این نام در پنل موجود است.' if exists else 'این نام در پنل پیدا نشد.')
    actions = []
    if (svc and exists) or (not svc and not exists):
        async with SessionLocal.begin() as s:
            current=await s.get(Order,oid,with_for_update=True)
            if (not current or current.status!='failed' or not needs_review(current)
                    or current.pricing_meta.get('work_token')!=data.get('work_token')):
                return
            nonce=secrets.token_urlsafe(8)
            current.pricing_meta={**current.pricing_meta,'review_nonce':nonce,'review_actor':uid,
                'review_until':(datetime.utcnow()+timedelta(minutes=5)).isoformat()}
        msg += '\nوجود نام به تنهایی کافی نیست. سوابق پنل، نام‌های جایگزین و تاریخ انقضا را دستی بررسی کنید. فقط اگر مطمئن هستید عملیات انجام نشده، ادامه دهید.'
        actions.append(('بررسی کردم، عملیات انجام نشده · ادامه',f'work:resume:{oid}:{nonce}'))
    else:
        msg += '\nنتیجه نیازمند تطبیق دستی با مالک و سوابق پنل است. اجرای دوباره بسته است.'
    await bot.send_message(uid,msg,parse_mode=None,reply_markup=_buttons(*actions,back))
