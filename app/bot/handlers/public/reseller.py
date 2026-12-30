from __future__ import annotations
from app.bot.ui_navigation import receipt_message
from app.bot.ui_navigation import terminal_delivery
from datetime import datetime, timedelta
from types import SimpleNamespace
from aiogram import Router, F
from aiogram.filters import StateFilter
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func, or_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
import qrcode, tempfile, re, logging, random, string, asyncio, uuid, os
from qrcode.exceptions import DataOverflowError
from app.bot.config_delivery import send_config_photo, send_config_text
from app.database.session import SessionLocal
from app.database.models import User, Server, Plan, PaymentCard, ResellerAccount, ResellerPackage, ResellerTopupRequest, ResellerAccessRequest, ClientService, ResellerServiceActivity, DiscountCode, DiscountUsage, ResellerUsernameCounter
from app.bot.keyboards.common import CB_RESELLER, back_button, back_main_inline, main_menu_inline, get_user_button, report_home_inline, reseller_package_label
from app.bot.states.public_states import ResellerCreateUser, ResellerTopupFlow, ResellerDiscountInput, ResellerRenewUser, ResellerAddVolume, ResellerAddDays
from app.bot.utils import send_single_message, edit_or_answer, ui_message, forget_ui_message
from app.bot.error_reporting import handle_user_facing_error
from app.bot.service_presenter import build_service_caption, build_delivery_caption, send_service_info as send_service_card, config_restart_keyboard
from app.bot.qr_card import make_qr_card
from app.services.reseller_service import (
    gb_to_bytes, bytes_to_gb, get_user_reseller, is_reseller_access_active,
    reseller_stats, remaining_bytes, reserve_volume_for_service,
    refund_unused_volume, drop_inactive_reservation, create_reseller_access_request,
    ensure_reseller_for_user, apply_package, apply_reseller_usage_delta,
    reconcile_reseller_accounting, sync_reseller_service_panel_snapshot,
    allocated_reseller_volume, unused_reseller_volume, begin_reseller_cycle, logical_reseller_usage, lock_reseller_accounting,
)
from app.services.xui_service import XuiService
from app.services.mikrotik_service import MikroTikService
from app.services.pasarguard_service import PasarGuardService, pasarguard_username_error, PASARGUARD_USERNAME_TAKEN_ERROR
from app.xui.client import XuiClientPayload, SanaeiNodeApplyUnconfirmed
from app.core.config import settings
from app.database.defaults import get_setting_value, WELCOME_TEXT_DEFAULT
from app.services.plan_order import saved_plan_order, sort_by_saved_order
from app.services.live_pricing import (
    LivePricingError,
    format_usd,
    plan_currency,
    plan_price_label,
    quote_from_meta,
    quote_lines,
    quote_plan,
)
from app.services.service_grace import is_tombstone, visible_in_my_services
from app.jobs.service_cleanup import (
    enqueue_service_deletion,
    notify_service_deletion_task_admin,
    record_completed_service_deletion,
)
from app.services.service_deletion_audit import build_service_deletion_snapshot
from app.utils.jalali import fa_date

from app.services.reseller_billing import is_payg, capacity_bytes, server_allows

router = Router()

def receipt_received_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')]
    ])

RECEIPT_RECEIVED_TEXT = (
    '✅ رسید با موفقیت دریافت شد.\n\n'
    'لطفاً منتظر بمانید تا مدیر رسید شما را بررسی و تایید کند.\n'
    'بعد از تایید، نتیجه از همین ربات برای شما ارسال می‌شود.'
)


def status_only_keyboard(text: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data='noop')]
    ])

@receipt_message
async def mark_message_status(callback: CallbackQuery, text: str) -> None:
    try:
        await callback.message.edit_reply_markup(reply_markup=status_only_keyboard(text))
    except Exception:
        pass

logger = logging.getLogger(__name__)


def _activity_error_message(exc: BaseException | None) -> str:
    if exc is None:
        return ''
    text = str(exc).strip()
    if not text:
        text = repr(exc)
    return text[:1800]


async def _record_reseller_failure_activity(
    *,
    reseller_id: int,
    service_id: int | None,
    server_id: int | None,
    action: str,
    event_key: str,
    username: str,
    requested_volume_bytes: int,
    previous_volume_bytes: int = 0,
    duration_days: int = 0,
    expires_at: datetime | None = None,
    quota_before_bytes: int | None = None,
    error: BaseException | None = None,
    extra_meta: dict | None = None,
) -> None:
    """Persist a failed reseller operation after the main transaction rolls back.

    Failure logging uses a fresh transaction so a panel error cannot erase its own
    audit record.  The current reseller quota is read again after rollback, which
    makes accidental deductions visible in the admin activity list.
    """
    try:
        async with SessionLocal() as log_session:
            reseller = await log_session.get(ResellerAccount, reseller_id)
            quota_after = int(reseller.total_bytes or 0) if reseller else 0
            meta = {
                'source': 'reseller_bot',
                'status': 'failed',
                'requested_volume_bytes': int(requested_volume_bytes or 0),
                'deducted_bytes': max((int(quota_before_bytes or 0) - quota_after), 0) if quota_before_bytes is not None else 0,
                'quota_before_bytes': int(quota_before_bytes or 0),
                'quota_after_bytes': quota_after,
                'quota_delta_bytes': quota_after - int(quota_before_bytes or 0),
                'error_type': type(error).__name__ if error is not None else 'Error',
                'error_message': _activity_error_message(error),
                'rolled_back': True,
            }
            if extra_meta:
                meta.update(extra_meta)
            log_session.add(ResellerServiceActivity(
                reseller_id=reseller_id,
                service_id=service_id,
                server_id=server_id,
                action=action,
                event_key=event_key,
                username=username or '-',
                volume_bytes=int(requested_volume_bytes or 0),
                previous_volume_bytes=int(previous_volume_bytes or 0),
                duration_days=int(duration_days or 0),
                expires_at=expires_at,
                meta=meta,
                created_at=datetime.utcnow(),
            ))
            await log_session.commit()
    except Exception:
        logger.exception('Failed to write reseller failure activity action=%s reseller_id=%s service_id=%s', action, reseller_id, service_id)


def _online_identity_tokens(*values: object) -> set[str]:
    """Normalize client identifiers for online checks without exposing IPs."""
    tokens: set[str] = set()
    for value in values:
        if value is None:
            continue
        text = str(value).strip()
        if not text or text == '-':
            continue
        raw = text.lower()
        tokens.add(raw)
        if '@' in raw:
            local = raw.split('@', 1)[0].strip()
            if local:
                tokens.add(local)
        # Subscription links can contain useful identifiers in query/path parts.
        for piece in re.split(r'[^a-zA-Z0-9_@.:-]+', raw):
            piece = piece.strip()
            if len(piece) >= 4:
                tokens.add(piece)
    return tokens


def _online_status_from_identifiers(svc, online_clients: list[str]) -> bool:
    service_tokens = _online_identity_tokens(
        getattr(svc, 'xui_email', None),
        getattr(svc, 'client_username', None),
        getattr(svc, 'xui_uuid', None),
        getattr(svc, 'sub_link', None),
    )
    if not service_tokens:
        return False
    for item in online_clients or []:
        item_tokens = _online_identity_tokens(item)
        if service_tokens.intersection(item_tokens):
            return True
    return False


async def reseller_realtime_online_status(server: Server | None, svc) -> str:
    """Return a simple realtime online/offline label, never the connected IP list."""
    if not server or not svc:
        return 'نامشخص'
    try:
        if server.server_type == 'xui':
            online_clients = await XuiService().get_online_clients(server)
            return '🟢 آنلاین همین الان' if _online_status_from_identifiers(svc, online_clients) else '⚫ آفلاین'
        if server.server_type == 'mikrotik':
            found = await MikroTikService().get_user(server, svc.xui_email or svc.client_username)
            if not found:
                return '⚫ آفلاین'
            for key in ('online', 'is_online', 'connected', 'active_now'):
                if key in found:
                    return '🟢 آنلاین همین الان' if bool(found.get(key)) else '⚫ آفلاین'
            return 'نامشخص'
    except Exception as e:
        logger.warning('Failed to read realtime reseller online status for service %s: %s', getattr(svc, 'id', None), e)
        return 'نامشخص'
    return 'نامشخص'

async def apply_reseller_discount(session, code: str | None, amount: int, user_id: int | None = None) -> tuple[int, str | None, DiscountCode | None]:
    if not code:
        return amount, None, None
    clean = code.strip().upper().replace(' ', '')
    d = (await session.execute(select(DiscountCode).where(DiscountCode.code == clean, DiscountCode.is_active == True, DiscountCode.archived_at.is_(None)).with_for_update())).scalar_one_or_none()
    if not d:
        return amount, 'کد تخفیف معتبر نیست.', None
    if d.expires_at and d.expires_at <= datetime.utcnow():
        return amount, 'کد تخفیف منقضی شده است.', None
    if d.max_uses and d.used_count >= d.max_uses:
        return amount, 'ظرفیت استفاده از این کد تکمیل شده است.', None
    if user_id and getattr(d, 'per_user_limit', 1):
        used_by_user = (await session.execute(select(func.count(DiscountUsage.id)).where(DiscountUsage.discount_id == d.id, DiscountUsage.user_id == user_id))).scalar() or 0
        if used_by_user >= d.per_user_limit:
            return amount, f'شما قبلاً از این کد {used_by_user} بار استفاده کرده‌اید و سقف استفاده شما تکمیل شده است.', None
    discount = int(amount * min(max(d.value, 0), 100) / 100) if d.discount_type == 'percent' else int(d.value)
    return max(amount - discount, 0), None, d

async def mark_reseller_discount_used(session, discount_obj: DiscountCode | None, user_id: int) -> None:
    if not discount_obj:
        return
    discount_obj.used_count += 1
    session.add(DiscountUsage(discount_id=discount_obj.id, user_id=user_id, source='reseller'))

async def send_home(bot, chat_id:int, is_admin: bool=False):
    text = await get_setting_value('welcome_text', WELCOME_TEXT_DEFAULT)
    await send_single_message(bot, chat_id, text, reply_markup=await main_menu_inline(is_admin))


def success_home_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')]
    ])


@terminal_delivery
async def send_reseller_success_notice(bot, chat_id: int, username: str | None = None, *, action: str = 'create') -> None:
    title = '✅ یوزر نمایندگی با موفقیت تمدید شد.' if action == 'renew' else '✅ یوزر نمایندگی با موفقیت ساخته و ارسال شد.'
    extra = f'\n\n👤 اسم کانفیگ: {username}' if username else ''
    await bot.send_message(chat_id, title + extra + '\n\nبرای برگشت به صفحه اول، دکمه شروع مجدد ربات را بزنید.', reply_markup=success_home_keyboard())


def is_admin_user(user_id: int) -> bool:
    return user_id in settings.admin_ids

def format_irt_dot(amount: int) -> str:
    return f'{int(amount):,}'.replace(',', '.')

def reseller_package_button_text(package: ResellerPackage, is_admin: bool = False) -> str:
    price_text = 'رایگان برای مدیر' if is_admin else plan_price_label(package)
    return reseller_package_label(package.volume_gb, price_text)


def _reseller_pricing_snapshot(data: dict, package: ResellerPackage):
    meta = data.get('reseller_pricing_quote') if isinstance(data, dict) else None
    return quote_from_meta(meta, fallback_irt=int(getattr(package, 'price_irt', 0) or 0))


async def _prepare_reseller_quote(state: FSMContext, package: ResellerPackage, *, force_refresh: bool = False, telegram_id: int | None = None):
    data = await state.get_data()
    if telegram_id:
        from app.services.reseller_management import profile,quote_package
        async with SessionLocal() as s:
            _,account=await get_user_reseller(s,telegram_id)
            if account:
                from app.services.reseller_service import reseller_package_server_ids
                from app.services.custom_tariff import package_available
                if not package_available(package,telegram_id) or not package.server_id or package.server_id not in reseller_package_server_ids(account):
                    raise LivePricingError('بسته حجمی متعلق به سرور مجاز نمایندگی نیست.')
            personal=await profile(s,f'account:{account.id}') if account else {}
            if personal.get('volume_rate'):
                quote=await quote_package(s,account,package)
                await state.update_data(reseller_pricing_package_id=package.id,reseller_pricing_quote=quote.as_meta())
                return quote
    same_package = int(data.get('reseller_pricing_package_id') or 0) == int(getattr(package, 'id', 0) or 0)
    existing = data.get('reseller_pricing_quote') if same_package else None
    if existing and not force_refresh:
        return quote_from_meta(existing, fallback_irt=int(getattr(package, 'price_irt', 0) or 0))
    quote = await quote_plan(package, force_refresh=force_refresh)
    await state.update_data(
        reseller_pricing_package_id=int(getattr(package, 'id', 0) or 0),
        reseller_pricing_quote=quote.as_meta(),
    )
    return quote


def _reseller_live_price_details(quote) -> str:
    if getattr(quote, 'currency', 'IRT') != 'USD':
        return ''
    return (
        f'💵 قیمت پایه: ${format_usd(quote.price_usd)}\n'
        f'💱 نرخ لحظه‌ای والکس: {int(quote.usd_rate_tmn or 0):,} تومان\n'
    )

def reseller_payment_kb(pid: int, *, include_discount: bool = True) -> InlineKeyboardMarkup:
    rows = []
    if include_discount:
        rows.append([InlineKeyboardButton(text='🏷 اعمال کد تخفیف', callback_data='reseller:discount')])
    rows.append([InlineKeyboardButton(text='💳 پرداخت کارت به کارت', callback_data='reseller:pay_card')])
    rows.append([back_button('reseller:topup')])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def reseller_menu(payg: bool = False) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='💳 شارژ کیف پول نمایندگی' if payg else '➕ شارژ حجم', callback_data='paygwallet:topup' if payg else 'reseller:topup'), InlineKeyboardButton(text='🧩 ساخت یوزر', callback_data='reseller:create')],
        [InlineKeyboardButton(text='👥 یوزرها', callback_data='reseller:users')],
        [InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')],
    ])


async def reseller_menu_for(telegram_id):
    async with SessionLocal() as session:
        _, account = await get_user_reseller(session, telegram_id)
    return reseller_menu(is_payg(account))


def reseller_back_kb(target: str = 'menu:reseller') -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='🔙 برگشت به منو نمایندگی', callback_data=target)]])

def install_text(link: str | None) -> str:
    return (
        f'🔗 لینک اتصال:\n{link or "لینک ساخته نشد"}\n\n'
        '⚠️ فقط و فقط برنامه Happ مورد تایید ما هستش.\n'
        'اگر از برنامه دیگری استفاده می‌کنید، هرچه زودتر Happ را از App Store یا Google Play دانلود و نصب کنید.\n\n'
        'در غیر این صورت، وصل نشدن سرورها مسئولیتش با خود شماست و در پشتیبانی خدماتی ارائه نمی‌شود.\n\n'
        '✅ مراحل اضافه کردن در Happ:\n'
        '1) Happ را باز کنید.\n'
        '2) روی + بزنید.\n'
        '3) Import / Subscription را انتخاب کنید.\n'
        '4) لینک را وارد و ذخیره کنید.\n\n'
        '♻️ هر ۱۲ ساعت از داخل Happ گزینه Update / Refresh Subscription را بزنید.'
    )

def reseller_home_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')], [InlineKeyboardButton(text='💼 منو نمایندگی', callback_data='menu:reseller')]])

def reseller_service_visible_filters(reseller_id: int):
    return (
        ClientService.reseller_id == reseller_id,
        or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')),
    )


def reseller_owns_visible_service(svc: ClientService | None, reseller: ResellerAccount | None) -> bool:
    return bool(
        svc
        and reseller
        and svc.reseller_id == reseller.id
        and not is_tombstone(svc)
        and visible_in_my_services(svc, datetime.utcnow())
    )

def reseller_users_kb(services: list[ClientService]) -> InlineKeyboardMarkup:
    rows = []
    current_row = []
    for s in services:
        remain = max((s.total_bytes or 0) - (s.used_bytes or 0), 0)
        status = '🟢' if s.is_active else '🔴'
        btn = InlineKeyboardButton(
            text=f'{status} {s.client_username} | {bytes_to_gb(s.used_bytes)}GB مصرف | {bytes_to_gb(remain)}GB مانده',
            callback_data=f'reseller:user:{s.id}'
        )
        current_row.append(btn)
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    rows.append([
        InlineKeyboardButton(text='🔄 بروزرسانی مصرف', callback_data='reseller:users_refresh'),
        InlineKeyboardButton(text='🔙 برگشت به منو نمایندگی', callback_data='menu:reseller'),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def reseller_create_prompt_text(remaining_gb: float) -> str:
    return '👤 لطفاً اسم کانفیگ مشتری را ارسال کنید.'

def reseller_created_text(username: str, volume: float, days: int, link: str | None, remaining_gb: float, *, server_type: str = 'xui', password: str | None = None) -> str:
    return build_service_caption(
        username=username,
        title=f'نمایندگی | {volume:g} گیگ | {days} روز',
        volume_gb=volume,
        duration_days=days,
        sub_link=link,
        is_test=False,
        server_type=server_type,
        password=password,
    )

async def send_reseller_created_admin_notice(bot, reseller_user, username: str, volume: float, days: int, expires_at, hwid_limit: int = 0) -> None:
    text = (
        '🧩 ساخت یوزر توسط نماینده\n'
        '━━━━━━━━━━━━━━━━\n'
        f'👤 اسم کانفیگ: {username}\n'
        f'💾 حجم: {volume:g} گیگ\n'
        f'📅 مدت: {days} روز\n'
        f'👥 محدودیت کاربر: {"نامحدود" if int(hwid_limit or 0) == 0 else int(hwid_limit)}\n'
        f'⏳ انقضا: {fa_date(expires_at)}\n'
        f'🤝 نماینده: {getattr(reseller_user, "full_name", None) or "-"} | {getattr(reseller_user, "id", "-")}'
    )
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=report_home_inline())
        except Exception:
            pass

RESELLER_USERNAME_RE = re.compile(r'[A-Za-z0-9_]{1,32}')

RESELLER_USERNAME_FORMAT_ERROR_TEXT = '❌ اسم کانفیگ معتبر نیست. لطفاً فقط حروف انگلیسی، عدد یا آندرلاین ارسال کنید.'

RESELLER_USERNAME_TAKEN_TEXT = '⚠️ اسم کانفیگی که انتخاب کرده‌اید تکراری است.'


def normalize_reseller_username(text: str | None) -> str:
    return (text or '').strip()


def valid_reseller_username(username: str) -> bool:
    return bool(RESELLER_USERNAME_RE.fullmatch(username or ''))


def clean_username(text: str) -> str:
    return re.sub(r'[^A-Za-z0-9_]', '', (text or '').strip().replace(' ', ''))


async def reseller_username_exists(session, server: Server | None, username: str) -> bool:
    local = (await session.execute(
        select(ClientService.id).where(
            (func.lower(ClientService.client_username) == username.lower()) | (func.lower(ClientService.xui_email) == username.lower()),
            or_(ClientService.client_username.is_(None), ~ClientService.client_username.like('deleted_%')),
        ).limit(1)
    )).scalar_one_or_none()
    if local:
        return True
    if not server:
        return False
    if server.server_type == 'xui':
        try:
            return bool(await XuiService().client_username_exists(server, username))
        except Exception as exc:
            raise RuntimeError("امکان بررسی نام کلاینت در پنل وجود ندارد؛ دوباره تلاش کنید.") from exc
    if server.server_type == 'mikrotik':
        try:
            return bool(await MikroTikService().get_user(server, username))
        except Exception:
            return False
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        try:
            return bool(await PasarGuardService().get_user(server, username))
        except Exception as exc:
            raise RuntimeError('بررسی نام در پاسارگارد انجام نشد؛ کمی بعد دوباره تلاش کنید. تا تأیید نام، ساخت ادامه پیدا نمی‌کند.') from exc
    return False



async def _next_reseller_duplicate_number() -> int:
    """Allocate an independent sequential suffix for reseller duplicate names.

    The counter is separate from normal/public sales, so reseller alternatives
    are generated as 0001, 0002, ... regardless of duplicate names elsewhere.
    """
    async with SessionLocal() as counter_session:
        dialect_name = counter_session.get_bind().dialect.name
        if dialect_name == 'postgresql':
            stmt = (pg_insert(ResellerUsernameCounter).values(id=1, next_number=2)
                    .on_conflict_do_update(index_elements=[ResellerUsernameCounter.id], set_={'next_number': ResellerUsernameCounter.next_number + 1})
                    .returning(ResellerUsernameCounter.next_number - 1))
            allocated = int((await counter_session.execute(stmt)).scalar_one())
        elif dialect_name == 'sqlite':
            stmt = (sqlite_insert(ResellerUsernameCounter).values(id=1, next_number=2)
                    .on_conflict_do_update(index_elements=[ResellerUsernameCounter.id], set_={'next_number': ResellerUsernameCounter.next_number + 1})
                    .returning(ResellerUsernameCounter.next_number - 1))
            allocated = int((await counter_session.execute(stmt)).scalar_one())
        else:
            counter = await counter_session.get(ResellerUsernameCounter, 1, with_for_update=True)
            if counter is None:
                allocated = 1
                counter_session.add(ResellerUsernameCounter(id=1, next_number=2))
            else:
                allocated = max(int(counter.next_number or 1), 1)
                counter.next_number = allocated + 1
        await counter_session.commit()
        return allocated


async def allocate_reseller_duplicate_username(session, server: Server | None, username: str) -> str:
    """Return the next unique reseller name using a 4+ digit sequential suffix."""
    username = normalize_reseller_username(username)
    base_source = re.sub(r'_\d{4,}$', '', username) or username or 'user'
    for _ in range(500):
        number = await _next_reseller_duplicate_number()
        suffix = str(number).zfill(4)
        max_base = max(1, 32 - len(suffix) - 1)
        base = base_source[:max_base].rstrip('_.@-' if getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'} else '_') or 'user'
        candidate = f'{base}_{suffix}'
        if not await reseller_username_exists(session, server, candidate):
            return candidate
    raise RuntimeError('امکان ساخت نام یکتای جدید برای سرویس نماینده وجود نداشت.')


async def resolve_reseller_username(session, server: Server | None, username: str) -> tuple[str, bool]:
    username = normalize_reseller_username(username)
    if getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'} and len(username) >= 3:
        error = pasarguard_username_error(username)
        if error:raise ValueError(error)
    elif not valid_reseller_username(username):
        raise ValueError(RESELLER_USERNAME_FORMAT_ERROR_TEXT)
    if getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'} and len(username) < 3:
        return await allocate_reseller_duplicate_username(session, server, username), True
    if not await reseller_username_exists(session, server, username):
        return username, False
    return await allocate_reseller_duplicate_username(session, server, username), True


def is_reseller_duplicate_username_error(exc: BaseException) -> bool:
    text = str(exc or '').lower()
    return any(token in text for token in (
        'email already in use', 'email is already in use', 'email already exists',
        'duplicate email', 'username already in use', 'username already exists',
        'duplicate username', 'already used', 'already exists',
    ))


async def get_reseller_username_error(session, server: Server | None, username: str) -> str | None:
    if getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'}:
        error = pasarguard_username_error(username)
        if error:return error
        if await reseller_username_exists(session, server, username):
            return PASARGUARD_USERNAME_TAKEN_ERROR
    elif not valid_reseller_username(username):
        return RESELLER_USERNAME_FORMAT_ERROR_TEXT
    return None

def rnd_suffix() -> str:
    return ''.join(random.choices(string.ascii_lowercase + string.digits, k=4))


def normalize_inbound_ids(value) -> list[int]:
    ids: list[int] = []
    if value is None:
        return ids
    if isinstance(value, str):
        items = re.split(r'[,\s]+', value.strip())
    elif isinstance(value, (list, tuple, set)):
        items = list(value)
    else:
        items = [value]
    for item in items:
        if isinstance(item, dict):
            item = item.get('id') or item.get('inbound_id') or item.get('inboundId')
        try:
            iid = int(item)
        except Exception:
            continue
        if iid > 0 and iid not in ids:
            ids.append(iid)
    return ids


def reseller_inbound_mode(reseller: ResellerAccount | None) -> str:
    """Return the per-account inbound policy for reseller-created users."""
    return 'manual' if str(getattr(reseller, 'inbound_mode', '') or '').strip().lower() == 'manual' else 'automatic'


def reseller_manual_inbound_ids(reseller: ResellerAccount | None) -> list[int]:
    return normalize_inbound_ids(getattr(reseller, 'inbound_ids', None) or [])


def reseller_server_policy(reseller: ResellerAccount | None, server: Server | None) -> tuple[str, list[int]]:
    """Use per-server selections; fall back to legacy primary-server settings."""
    if not reseller or not server:
        return 'automatic', []
    mapping = getattr(reseller, 'inbound_policies', None) or {}
    specific = mapping.get(str(server.id)) if isinstance(mapping, dict) else None
    if isinstance(specific, dict):
        mode = 'manual' if specific.get('mode') == 'manual' else 'automatic'
        ids = normalize_inbound_ids(specific.get('inbound_ids') or [])
        return mode, ids if mode == 'manual' else []
    if server.id == reseller.server_id and server.server_type == 'xui':
        return reseller_inbound_mode(reseller), reseller_manual_inbound_ids(reseller)
    return 'automatic', []


def reseller_server_group(reseller,server):
    if not reseller or not server or server.server_type!='xui':return ''
    entry=(getattr(reseller,'inbound_policies',None) or {}).get(str(server.id),{})
    if 'group_name' in entry:return str(entry.get('group_name') or '').strip()
    return str(getattr(reseller,'group_name','') or '').strip() if server.id==reseller.server_id else ''


async def resolve_reseller_build_target(session, reseller: ResellerAccount, selected_server_id: int | None = None) -> tuple[Server | None, list[int]]:
    """Resolve reseller creation target without any separate build-settings flow.

    Source of truth is the reseller-specific server itself:
    1) the server attached to the reseller account/package;
    2) if missing/invalid, the newest active server whose meta.scope allows reseller use.

    Inbound policy is stored on the reseller account itself. Automatic mode
    follows all active inbounds on the assigned reseller server; manual mode uses
    only the administrator-selected reseller.inbound_ids. Public plan inbound
    settings are never used for reseller-created users.
    """
    def is_reseller_server(server: Server | None) -> bool:
        return bool(server and (server.meta or {}).get('scope') in {'reseller','all'})

    allowed = [int(x) for x in (getattr(reseller, 'allowed_server_ids', None) or []) if str(x).isdigit() and int(x) > 0]
    if allowed:
        chosen = int(selected_server_id or reseller.server_id or allowed[0])
        if chosen not in allowed:
            return None, []
        server = await session.get(Server, chosen)
        if not server or not server.is_active or not is_reseller_server(server) or server.server_type not in {'xui', 'pasarguard', 'nx', 'rebecca', 'mikrotik'}:
            return None, []
        # An explicit allowlist still requires reseller-only scope at provisioning time.
    else:
        if selected_server_id and int(selected_server_id) != int(reseller.server_id or 0):
            return None, []
    if not allowed:
        server = await session.get(Server, reseller.server_id) if getattr(reseller, 'server_id', None) else None
    if allowed and (not server or not server.is_active):
        return None, []
    # Never silently choose a default or some other reseller server.
    # The administrator must grant explicit server access.

    if not server or not server.is_active or not is_reseller_server(server):
        return None, []

    if not server_allows(reseller, server):
        return None, []

    mode, manual_ids = reseller_server_policy(reseller, server)
    if server.server_type == 'rebecca':
        return server, manual_ids if mode == 'manual' else []
    if server.server_type in {'pasarguard','nx'}:
        meta = server.meta or {}
        rows = meta.get('inbounds') or []
        groups = normalize_inbound_ids([
            row.get('id') for row in rows if isinstance(row, dict) and row.get('enable', row.get('enabled', True)) is not False
        ] or meta.get('inbound_ids') or [])
        return server, manual_ids if mode == 'manual' else groups
    if server.server_type != 'xui':
        return server, []
    if mode == 'manual':
        return server, manual_ids
    # This cached list is used only for readiness/UI checks. The actual create
    # path fetches the live panel list again when automatic=True.
    meta = server.meta or {}
    rows = meta.get('inbounds') or []
    live_cached = normalize_inbound_ids([
        row.get('id') for row in rows
        if isinstance(row, dict) and row.get('enable', row.get('enabled', True)) is not False
    ] or meta.get('inbound_ids') or [])
    return server, live_cached


async def pick_available_reseller_username(session, server: Server, base_username: str) -> str:
    resolved, _ = await resolve_reseller_username(session, server, base_username)
    return resolved


def _reseller_effective_used_bytes(svc, raw):
    """Exclude traffic carried over when a panel did not reset on renewal."""
    return logical_reseller_usage(svc, raw)

async def sync_reseller_service_from_panel(session, svc) -> bool | None:
    """Refresh reseller client usage from X-UI before showing it.

    Returns True if refreshed, False if the panel says the client is missing,
    and None if panel/server is unavailable. This keeps reseller pages showing
    real used/remaining traffic instead of stale local values.
    """
    server = await session.get(Server, svc.server_id) if svc and getattr(svc, 'server_id', None) else None
    if not svc:
        return None
    if not server:
        return await sync_reseller_service_panel_snapshot(session, svc)
    if server.server_type == 'mikrotik':
        try:
            found = await MikroTikService().get_user(server, svc.xui_email or svc.client_username)
            if not found:
                svc.is_active = False
                await drop_inactive_reservation(session, svc)
                await session.flush()
                return False
            baseline = int(getattr(svc, 'traffic_baseline_bytes', 0) or 0)
            effective_used = MikroTikService.logical_used_bytes(found, baseline, svc.used_bytes or 0)
            await apply_reseller_usage_delta(session, svc, effective_used, confirmed_reset=False)
            if found.get('volume_bytes') is not None:
                svc.total_bytes = MikroTikService.logical_total_bytes(found, baseline, svc.total_bytes or 0)
            svc.is_active = not bool(found.get('disabled') or found.get('expired'))
            if not svc.is_active:
                await drop_inactive_reservation(session, svc)
            await session.flush()
            return True
        except Exception as e:
            logger.warning('Failed to sync reseller MikroTik service %s: %s', getattr(svc, 'id', None), e)
            return None
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        try:
            found = await PasarGuardService().get_user(server, svc.xui_email or svc.client_username)
            if not found:
                svc.is_active = False
                await drop_inactive_reservation(session, svc)
                await session.flush()
                return False
            from app.services.usage_counters import account_counters, logical_quota
            used, total = account_counters(found)
            if used is None or total is None: return None
            effective = _reseller_effective_used_bytes(svc, used)
            total = logical_quota(total, svc.traffic_baseline_bytes)
            if total is None: return None
            await apply_reseller_usage_delta(session, svc, effective, confirmed_reset=False)
            svc.total_bytes = total
            svc.is_active = bool(found.get('enabled', True))
            if found.get('sub_link'):
                svc.sub_link = found.get('sub_link')
            if not svc.is_active:
                await drop_inactive_reservation(session, svc)
            await session.flush()
            return True
        except Exception as e:
            logger.warning('Failed to sync reseller PasarGuard service %s: %s', getattr(svc, 'id', None), e)
            return None
    if server.server_type != 'xui':
        return None
    try:
        found = await XuiService().find_client_any(server, svc.xui_email or svc.client_username)
        if not found:
            repaired = await sync_reseller_service_panel_snapshot(session, svc)
            if repaired:
                return True
            if await XuiService().client_username_exists(server, svc.xui_email or svc.client_username):
                return None
            svc.is_active = False
            await drop_inactive_reservation(session, svc)
            await session.flush()
            return False
        c = found.get('client') or {}
        tr = found.get('traffic') or {}
        from app.services.usage_counters import xui_counters, logical_quota
        used, total = xui_counters(found)
        if used is None or total is None: return None
        effective = _reseller_effective_used_bytes(svc, used)
        total = logical_quota(total, svc.traffic_baseline_bytes)
        if total is None: return None
        await apply_reseller_usage_delta(session, svc, effective, confirmed_reset=False)
        svc.total_bytes = total
        svc.is_active = bool(c.get('enable', svc.is_active))
        if not svc.is_active:
            await drop_inactive_reservation(session, svc)
        subid = c.get('subId') or c.get('sub_id') or tr.get('subId') or tr.get('sub_id')
        if subid:
            # Keep the Happ-only link intact across background traffic syncs.
            # Never overwrite the encrypted link with the normal panel URL.
            svc.sub_link = XuiService().build_subscription_link(server, subid, svc.xui_email or svc.client_username)
        await session.flush()
        return True
    except Exception as e:
        logger.warning('Failed to sync reseller service %s from panel: %s', getattr(svc, 'id', None), e)
        return None

async def sync_all_reseller_services(session, reseller: ResellerAccount, *, commit: bool = True, active_servers_only: bool = False) -> None:
    query=select(ClientService).where(*reseller_service_visible_filters(reseller.id))
    if active_servers_only:query=query.join(Server,Server.id==ClientService.server_id).where(Server.is_active.is_(True))
    services = (await session.execute(query)).scalars().all()
    changed = False
    verified = {}
    for svc in services:
        result = await sync_reseller_service_from_panel(session, svc)
        verified[svc.id] = result
        if result is not None:
            changed = True
    await reconcile_reseller_accounting(session, reseller)
    if changed:
        if commit:
            await session.commit()
        else:
            await session.flush()
    elif not commit:
        await session.flush()
    return verified

async def require_reseller(callback: CallbackQuery):
    async with SessionLocal() as session:
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller:
            return None, None, 'شما هنوز نماینده نیستید. از بخش شارژ حجم یک بسته نمایندگی خریداری کنید.'
        if not is_reseller_access_active(reseller):
            return user, reseller, '⛔️ اعتبار نمایندگی شما تمام شده است. سرویس‌های ساخته‌شده فعال می‌مانند، اما دسترسی نمایندگی قطع شده است.'
        return user, reseller, None


async def reseller_dashboard_text(session, reseller: ResellerAccount) -> str:
    await sync_all_reseller_services(session, reseller, commit=False)
    stats = await reseller_stats(session, reseller)
    if is_payg(reseller):
        return (f'💼 نمایندگی Pay As You Go\n\n💳 موجودی کیف پول نمایندگی: {int(reseller.wallet_balance_irt or 0):,} تومان\n'
                f'👥 یوزر فعال: {stats["total_users"]}\n📊 مصرف تاریخی: {bytes_to_gb(stats["used_bytes"])} گیگ\n'
                '⏱ هزینه مصرف هر ۳۰ دقیقه با تعرفه هر سرور تسویه می‌شود.\nدر صورت اتمام اعتبار، کانفیگ‌ها متوقف می‌شوند.')
    return (
        '💼 <b>منو نمایندگی D Bot</b>\n'
        '━━━━━━━━━━━━━━━━━━━━━━\n\n'
        '📊 <b>وضعیت لحظه‌ای نمایندگی</b>\n\n'
        f'👥 <b>تعداد یوزرهای فعال:</b> {stats["total_users"]}\n'
        f'📦 <b>Total / حجم قابل ساخت:</b> {bytes_to_gb(stats["total_bytes"])} گیگ\n'
        f'🔒 <b>Reserved / رزرو فعال:</b> {bytes_to_gb(stats["reserved_bytes"])} گیگ\n'
        f'📉 <b>Used / مصرف تاریخی:</b> {bytes_to_gb(stats["used_bytes"])} گیگ\n'
        f'💾 <b>Remaining / باقی‌مانده:</b> {bytes_to_gb(stats["remaining_bytes"])} گیگ\n\n'
        f'⏳ <b>اعتبار باقی‌مانده:</b> {stats["days_left"]} روز\n\n'
        '━━━━━━━━━━━━━━━━━━━━━━\n'
        'از دکمه‌های زیر می‌توانید حجم شارژ کنید، یوزر بسازید یا یوزرها را مدیریت کنید.'
    )

async def notify_owners_for_reseller_access(callback: CallbackQuery, request_id: int, user: User) -> None:
    full_name = user.full_name or callback.from_user.full_name or '-'
    username = user.username or callback.from_user.username or '-'
    text = (
        '🔐 درخواست دسترسی نمایندگی جدید\n\n'
        f'شماره درخواست: #{request_id}\n'
        f'کاربر: {full_name} | @{username}\n'
        f'Telegram ID: {user.telegram_id}\n\n'
        'برای باز شدن قفل صفحه نمایندگی این کاربر، تایید را بزنید.'
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ نمایندگی حجمی', callback_data=f'resadmin:access_approve:{request_id}')],
        [InlineKeyboardButton(text='💳 PAYG ساخت کانفیگ (سنایی / PasarGuard)',callback_data=f'resadmin:access_config_payg:{request_id}')],
        [InlineKeyboardButton(text='💼 Pay As You Go (PasarGuard)', callback_data=f'resadmin:access_payg:{request_id}')],
        [InlineKeyboardButton(text='❌ رد درخواست', callback_data=f'resadmin:access_reject:{request_id}')],
    ])
    for owner_id in settings.owner_ids:
        try:
            await callback.message.bot.send_message(owner_id, text, reply_markup=kb)
        except Exception:
            pass

@router.callback_query(F.data == CB_RESELLER)
async def reseller_home(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    async with SessionLocal() as session:
        user = (await session.execute(select(User).where(User.telegram_id == callback.from_user.id))).scalar_one_or_none()
        if not user:
            user = User(telegram_id=callback.from_user.id, username=callback.from_user.username, full_name=callback.from_user.full_name)
            session.add(user)
            await session.flush()
        reseller = (await session.execute(select(ResellerAccount).where(ResellerAccount.user_id == user.id))).scalar_one_or_none()
        button_name = 'reseller_menu' if (callback.from_user.id in settings.admin_ids or (reseller and is_reseller_access_active(reseller))) else 'reseller_request'
        _, button_enabled = await get_user_button(button_name)
        if not button_enabled:
            await edit_or_answer(callback, 'این بخش در حال حاضر توسط مدیریت غیرفعال شده است.', reply_markup=back_main_inline())
            await callback.answer('این بخش غیرفعال است.', show_alert=True)
            return
        if callback.from_user.id in settings.admin_ids:
            reseller = await ensure_reseller_for_user(session, user.id, None, 0)
            reseller.is_active = True
            reseller.expires_at = None
            await session.commit()
            await edit_or_answer(callback, await reseller_dashboard_text(session, reseller), reply_markup=reseller_menu(is_payg(reseller)), parse_mode='HTML')
            await callback.answer()
            return
        access_req = (await session.execute(select(ResellerAccessRequest).where(ResellerAccessRequest.user_id == user.id))).scalar_one_or_none()
        if reseller and is_reseller_access_active(reseller):
            await edit_or_answer(callback, await reseller_dashboard_text(session, reseller), reply_markup=reseller_menu(is_payg(reseller)), parse_mode='HTML')
            await callback.answer()
            return
        from app.bot.handlers.public.reseller_join import shop
        await session.commit()
        await shop(callback, state)
        return
        if access_req and access_req.status == 'approved_payg':
            await edit_or_answer(callback, '✅ درخواست نمایندگی Pay As You Go تأیید شده است. از منوی «فروش پنل نمایندگی» مراحل خرید و دریافت پنل را ادامه دهید.',
                reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text='🛒 فروش پنل نمایندگی', callback_data='pgsale:shop')],
                    [back_button('restart:start')]]))
            await callback.answer(); return
        if access_req and access_req.status == 'pending':
            await edit_or_answer(callback, '⏳ درخواست نمایندگی شما قبلاً ثبت شده و منتظر تایید مدیر است.\nبعد از تایید، همین بخش برای شما باز می‌شود.', reply_markup=back_main_inline())
            await callback.answer('درخواست شما در انتظار تایید است.', show_alert=True)
            return
        if access_req and access_req.status == 'rejected':
            access_req = await create_reseller_access_request(session, user.id)
        else:
            access_req = await create_reseller_access_request(session, user.id)
        await session.commit()
        await session.refresh(access_req)
    await notify_owners_for_reseller_access(callback, access_req.id, user)
    await edit_or_answer(callback, '✅ درخواست نمایندگی شما برای مدیر ارسال شد.\nتا زمانی که مدیر تایید نکند، این صفحه قفل می‌ماند.', reply_markup=back_main_inline())
    await callback.answer('درخواست برای مدیر ارسال شد.', show_alert=True)

@router.callback_query(F.data == 'reseller:topup')
async def reseller_topup(callback: CallbackQuery, state: FSMContext):
    _, account, error = await require_reseller(callback)
    if error:
        await callback.answer(error, show_alert=True); return
    if is_payg(account):
        from app.bot.handlers.public.reseller_wallet import wallet_start
        return await wallet_start(callback, state)
    await state.clear()
    async with SessionLocal() as session:
        packages = (await session.execute(select(ResellerPackage).where(ResellerPackage.is_active == True))).scalars().all()
        packages = [p for p in packages if p.server_id==account.server_id]
        packages = sort_by_saved_order(packages, await saved_plan_order(session, 'reseller'))
    if not packages:
        await edit_or_answer(callback, 'فعلاً هیچ بسته نمایندگی ثبت نشده است.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:reseller')]])); await callback.answer(); return
    rows = []
    for p in packages:
        rows.append([InlineKeyboardButton(text=reseller_package_button_text(p, is_admin_user(callback.from_user.id)), callback_data=f'reseller:pkg:{p.id}')])
    rows.append([back_button('menu:reseller')])
    await edit_or_answer(callback, '📦 بسته نمایندگی موردنظر را انتخاب کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)); await callback.answer()

@router.callback_query(F.data.startswith('reseller:pkg:'))
async def reseller_pkg(callback: CallbackQuery, state: FSMContext):
    pid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        pkg = await session.get(ResellerPackage, pid)
        server = await session.get(Server, pkg.server_id) if pkg else None
    from app.services.custom_tariff import normalize,package_available
    if not package_available(pkg,callback.from_user.id):
        await callback.answer('بسته پیدا نشد.', show_alert=True); return
    policy=normalize((pkg.meta or {}).get('custom_tariff'))
    if policy:
        await state.set_state('reseller_custom_selection')
        from app.services.custom_tariff import step_prompt
        await state.update_data(custom_package_id=pid,custom_volume_gb=None)
        await edit_or_answer(callback,step_prompt(policy,'gb'),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:topup')]]))
        await callback.answer();return
    if callback.from_user.id in settings.admin_ids:
        async with SessionLocal() as session:
            user = (await session.execute(select(User).where(User.telegram_id == callback.from_user.id))).scalar_one_or_none()
            if not user:
                user = User(telegram_id=callback.from_user.id, username=callback.from_user.username, full_name=callback.from_user.full_name)
                session.add(user); await session.flush()
            req = ResellerTopupRequest(user_id=user.id, package_id=pkg.id, amount_irt=0, volume_bytes=gb_to_bytes(pkg.volume_gb), status='pending')
            session.add(req); await session.flush()
            await apply_package(session, req, source='admin_free_package', actor_telegram_id=callback.from_user.id)
            await session.commit()
        await edit_or_answer(callback, f'✅ بسته نمایندگی رایگان برای مدیر فعال شد.\nحجم اضافه‌شده: {pkg.volume_gb:g} گیگ\nاعتبار: {pkg.reseller_validity_days} روز')
        await send_home(callback.message.bot, callback.from_user.id, True)
        await callback.answer()
        return
    try:
        quote = await _prepare_reseller_quote(state, pkg, telegram_id=callback.from_user.id)
    except LivePricingError:
        logger.exception('Wallex reseller package quote failed package_id=%s', pid)
        await edit_or_answer(
            callback,
            '❌ دریافت نرخ لحظه‌ای دلار از Wallex ممکن نشد. لطفاً چند لحظه بعد دوباره تلاش کنید.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:topup')]]),
        )
        await callback.answer()
        return
    await state.update_data(package_id=pid, reseller_discount_code=None, reseller_final_amount=quote.amount_irt)
    price_block = quote_lines(quote)
    text = (
        '💼 خرید بسته نمایندگی\n\n'
        '━━━━━━━━━━━━━━━━━━\n'
        f'📦 پلن انتخابی\n{pkg.title}\n\n'
        f'🖥 سرور:\n{server.name if server else "-"}\n\n'
        f'💾 حجم قابل استفاده:\n{pkg.volume_gb} گیگابایت\n\n'
        f'⏳ مدت اعتبار نمایندگی:\n{pkg.reseller_validity_days} روز\n\n'
        f'{price_block}\n'
        '━━━━━━━━━━━━━━━━━━\n\n'
        'اگر کد تخفیف دارید، ابتدا روی اعمال کد تخفیف بزنید.'
    )
    await edit_or_answer(callback, text, reply_markup=reseller_payment_kb(pid)); await callback.answer()

async def _custom_reseller_package(session,data,telegram_id):
    from app.services.custom_tariff import normalize
    pkg=await session.get(ResellerPackage,int(data.get('custom_package_id') or 0))
    if not pkg or not pkg.is_active or not normalize((pkg.meta or {}).get('custom_tariff')):raise ValueError('بسته فعال نیست.')
    _,account=await get_user_reseller(session,telegram_id)
    from app.services.reseller_service import reseller_package_server_ids
    if telegram_id not in settings.admin_ids and (not account or pkg.server_id not in reseller_package_server_ids(account)):raise ValueError('بسته در دسترس نیست.')
    return pkg


@router.message(StateFilter('reseller_custom_selection'))
async def reseller_custom_selection(message:Message,state:FSMContext):
    from app.services.custom_tariff import step_value,step_prompt
    data=await state.get_data()
    try:
        async with SessionLocal() as session:
            pkg=await _custom_reseller_package(session,data,message.from_user.id)
            policy=(pkg.meta or {}).get('custom_tariff')
            volume=step_value(policy,message.text,'gb')
        await state.update_data(custom_volume_gb=volume)
        await state.set_state('reseller_custom_days')
        await ui_message(message,f'حجم انتخاب‌شده: {volume} گیگابایت\n\n'+step_prompt(policy,'days'),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pkg.id}')]]))
    except (ValueError,TypeError) as exc:await ui_message(message,str(exc))


@router.message(StateFilter('reseller_custom_days'))
async def reseller_custom_days(message:Message,state:FSMContext):
    from app.services.custom_tariff import reseller_selection,reseller_snapshot,step_value
    data=await state.get_data()
    try:
        async with SessionLocal() as session:
            pkg=await _custom_reseller_package(session,data,message.from_user.id)
            policy=(pkg.meta or {}).get('custom_tariff')
            volume=step_value(policy,data.get('custom_volume_gb'),'gb')
            days=step_value(policy,message.text,'days')
            selected=reseller_selection(pkg,volume,days)
            row=await reseller_snapshot(session,selected,message.from_user.id)
            await session.commit();pid=row.id
        await state.set_state(None)
        await ui_message(message,f'GB: {selected.volume_gb} | Days: {selected.reseller_validity_days}\n{selected.price_irt:,} تومان',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='ادامه / Continue',callback_data=f'reseller:pkg:{pid}')],[back_button('reseller:topup')]]))
    except (ValueError,TypeError) as exc:
        await ui_message(message,str(exc),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f"reseller:pkg:{data.get('custom_package_id',0)}")]]))


@router.callback_query(F.data == 'reseller:discount')
async def reseller_discount_start(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    pid = int(data.get('package_id') or 0)
    await state.set_state(ResellerDiscountInput.code)
    await edit_or_answer(callback, '🏷 کد تخفیف نمایندگی را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]]))
    await callback.answer()

@router.message(ResellerDiscountInput.code)
async def reseller_discount_apply(message: Message, state: FSMContext):
    code = (message.text or '').strip().upper().replace(' ', '')
    data = await state.get_data(); pid = int(data.get('package_id') or 0)
    async with SessionLocal() as session:
        pkg = await session.get(ResellerPackage, pid)
        if not pkg:
            await ui_message(message, 'بسته پیدا نشد.', reply_markup=await reseller_menu_for(message.from_user.id)); await state.clear(); return
        user=(await session.execute(select(User).where(User.telegram_id == message.from_user.id))).scalar_one()
        try:
            quote = await _prepare_reseller_quote(state, pkg, telegram_id=message.from_user.id)
        except LivePricingError:
            logger.exception('Wallex reseller discount quote failed package_id=%s', pid)
            await ui_message(message, '❌ دریافت نرخ لحظه‌ای دلار از Wallex ممکن نشد. لطفاً دوباره تلاش کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]]))
            return
        final, err, d = await apply_reseller_discount(session, code, quote.amount_irt, user.id)
    if err:
        await ui_message(message, '❌ ' + err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]])); return
    await state.update_data(reseller_discount_code=code, reseller_final_amount=final)
    live_extra = _reseller_live_price_details(quote)
    await ui_message(message, f'✅ کد تخفیف اعمال شد.\n\n{live_extra}مبلغ قبلی: {quote.amount_irt:,} تومان\nمبلغ جدید: {final:,} تومان\n\nبرای ادامه پرداخت را بزنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='💳 پرداخت کارت به کارت', callback_data='reseller:pay_card')],[back_button(f'reseller:pkg:{pid}')]]))

@router.callback_query(F.data == 'reseller:pay_card')
async def reseller_pay_card(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data(); pid = int(data.get('package_id') or 0)
    async with SessionLocal() as session:
        pkg = await session.get(ResellerPackage, pid)
        server = await session.get(Server, pkg.server_id) if pkg else None
        from app.services.payment_cards import reseller_payment_card
        card = await reseller_payment_card(session, pkg.server_id if pkg else None)
    if not pkg:
        await callback.answer('بسته پیدا نشد.', show_alert=True); return
    if not card:
        await edit_or_answer(callback, 'برای خرید حجم نمایندگی هنوز کارت پرداخت ثبت نشده است. لطفاً با پشتیبانی تماس بگیرید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]])); await callback.answer(); return
    try:
        # Refresh USD plans exactly when the user enters the payment step so the
        # displayed card-to-card amount uses the current Wallex market rate.
        quote = await _prepare_reseller_quote(state, pkg, force_refresh=(plan_currency(pkg) == 'USD'),telegram_id=callback.from_user.id)
    except LivePricingError:
        logger.exception('Wallex reseller checkout quote failed package_id=%s', pid)
        await edit_or_answer(callback, '❌ دریافت نرخ لحظه‌ای دلار از Wallex ممکن نشد. لطفاً چند لحظه بعد دوباره تلاش کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]]))
        await callback.answer()
        return
    data = await state.get_data()
    discount_code = data.get('reseller_discount_code')
    final_amount = quote.amount_irt
    if discount_code:
        async with SessionLocal() as session:
            user = (await session.execute(select(User).where(User.telegram_id == callback.from_user.id))).scalar_one_or_none()
            if not user:
                await callback.answer('کاربر پیدا نشد.', show_alert=True)
                return
            final_amount, err, _ = await apply_reseller_discount(session, str(discount_code), quote.amount_irt, user.id)
        if err:
            await edit_or_answer(callback, '❌ ' + err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]]))
            await callback.answer()
            return
    await state.update_data(reseller_final_amount=final_amount)
    await state.set_state(ResellerTopupFlow.receipt)
    card_number = str(card.card_number or '').replace(' ', '')
    pretty_card = card_number if card_number else '-'
    text = (
        '💼 خرید بسته نمایندگی\n\n'
        '━━━━━━━━━━━━━━━━━━\n'
        f'📦 پلن انتخابی\n{pkg.title}\n\n'
        f'🖥 سرور:\n{server.name if server else "-"}\n\n'
        f'💾 حجم قابل استفاده:\n{pkg.volume_gb} گیگابایت\n\n'
        f'⏳ مدت اعتبار نمایندگی:\n{pkg.reseller_validity_days} روز\n\n'
        f'{_reseller_live_price_details(quote)}'
        f'💰 مبلغ قابل پرداخت:\n{final_amount:,} تومان\n'
        '━━━━━━━━━━━━━━━━━━\n\n'
        '💳 اطلاعات پرداخت\n\n'
        f'🔹 شماره کارت\n{pretty_card}\n\n'
        f'👤 صاحب حساب\n{card.owner_name or "-"}\n\n'
        '━━━━━━━━━━━━━━━━━━\n\n'
        '📸 بعد از واریز، تصویر رسید پرداخت را همینجا ارسال کنید.\n'
        '⚠️ درخواست شما پس از بررسی و تأیید مدیریت فعال خواهد شد.'
    )
    await edit_or_answer(callback, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]])); await callback.answer()

async def notify_admins_for_reseller_topup(message: Message, request_id: int, user: User, pkg: ResellerPackage, receipt_file_id: str | None = None, is_photo: bool = False, final_amount: int | None = None, discount_code: str | None = None, pricing_quote: dict | None = None) -> None:
    full_name = user.full_name or message.from_user.full_name or '-'
    username = user.username or message.from_user.username or '-'
    quote = quote_from_meta(pricing_quote, fallback_irt=int(pkg.price_irt if pkg else 0))
    original_amount = int(quote.amount_irt)
    final_display_amount = int(final_amount if final_amount is not None else original_amount)
    discount_line = f'🏷 کد تخفیف: {discount_code}\n💵 مبلغ نهایی: {format_irt_dot(final_display_amount)} تومان\n' if discount_code else ''
    live_line = ''
    if quote.currency == 'USD':
        live_line = f'💵 قیمت دلاری: ${format_usd(quote.price_usd)}\n💱 نرخ Wallex: {int(quote.usd_rate_tmn or 0):,} تومان\n'
    caption = (
        '🧾 رسید جدید شارژ حجم نمایندگی  \n  \n'
        f'شماره درخواست: #{request_id}  \n'
        f'کاربر: {full_name} | @{username}  \n'
        f'Telegram ID: {user.telegram_id}  \n\n'
        f'📦 پلن: {pkg.title if pkg else "-"}  \n'
        f'💾 حجم: {pkg.volume_gb if pkg else "-"} گیگ  \n'
        f'{live_line}'
        f'💰 مبلغ: {format_irt_dot(original_amount)} تومان  \n'
        f'{discount_line}\n'
        'برای تایید یا رد رسید، یکی از دکمه‌های زیر را بزنید.'
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ تایید و افزودن حجم', callback_data=f'resadmin:req_approve:{request_id}')],
        [InlineKeyboardButton(text='❌ رد درخواست', callback_data=f'resadmin:req_reject:{request_id}')],
        [InlineKeyboardButton(text='📋 مشاهده درخواست', callback_data=f'resadmin:req:{request_id}')],
    ])

    admin_ids = sorted(set(settings.owner_ids or settings.admin_ids))
    if not admin_ids:
        logger.warning('No owner/admin id configured for reseller topup request #%s', request_id)
        return

    for admin_id in admin_ids:
        copied = False
        try:
            # This is the most reliable path: it copies the exact receipt message,
            # regardless of whether the user sent a photo, document, screenshot file, etc.
            await message.bot.copy_message(
                chat_id=admin_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
            )
            copied = True
        except Exception as e:
            logger.warning('Failed to copy reseller receipt #%s to admin %s: %s', request_id, admin_id, e)

        try:
            await message.bot.send_message(admin_id, caption, reply_markup=kb)
        except Exception as e:
            logger.warning('Failed to notify admin %s for reseller topup #%s: %s', admin_id, request_id, e)

        if not copied and receipt_file_id:
            # Legacy fallback for Telegram clients where copy_message fails.
            try:
                if is_photo:
                    await message.bot.send_photo(admin_id, receipt_file_id, caption=f'رسید درخواست #{request_id}')
                else:
                    await message.bot.send_document(admin_id, receipt_file_id, caption=f'رسید درخواست #{request_id}')
            except Exception as e:
                logger.warning('Failed legacy receipt send for reseller topup #%s to admin %s: %s', request_id, admin_id, e)

@router.message(ResellerTopupFlow.receipt)
async def reseller_receipt(message: Message, state: FSMContext):
    data = await state.get_data()
    pid = int(data.get('package_id') or 0)
    is_photo = bool(message.photo)
    receipt = None
    if message.photo:
        receipt = message.photo[-1].file_id
    elif message.document:
        receipt = message.document.file_id
    elif message.video:
        receipt = message.video.file_id
    elif message.animation:
        receipt = message.animation.file_id
    if not receipt:
        await ui_message(message, 'لطفاً رسید را به صورت عکس، اسکرین‌شات یا فایل ارسال کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:pkg:{pid}')]])); return
    async with SessionLocal() as session:
        user = (await session.execute(select(User).where(User.telegram_id == message.from_user.id))).scalar_one_or_none()
        if not user:
            user = User(telegram_id=message.from_user.id, username=message.from_user.username, full_name=message.from_user.full_name)
            session.add(user)
            await session.flush()
        pkg = await session.get(ResellerPackage, pid)
        if not pkg:
            await ui_message(message, 'بسته نمایندگی پیدا نشد. لطفاً دوباره از بخش شارژ حجم اقدام کنید.', reply_markup=await reseller_menu_for(message.from_user.id))
            await state.clear()
            return
        if plan_currency(pkg) == 'USD' and not data.get('reseller_pricing_quote'):
            await ui_message(message, '❌ اطلاعات نرخ لحظه‌ای این پرداخت منقضی شده است. لطفاً بسته نمایندگی را دوباره انتخاب کرده و وارد مرحله پرداخت شوید.', reply_markup=await reseller_menu_for(message.from_user.id))
            await state.clear()
            return
        quote = _reseller_pricing_snapshot(data, pkg)
        raw_final_amount = data.get('reseller_final_amount')
        final_amount = int(raw_final_amount) if raw_final_amount is not None else int(quote.amount_irt)
        discount_code = data.get('reseller_discount_code')
        if discount_code:
            user=(await session.execute(select(User).where(User.telegram_id == message.from_user.id))).scalar_one()
            final_amount, err, discount_obj = await apply_reseller_discount(session, discount_code, quote.amount_irt, user.id)
            if err:
                await ui_message(message, '❌ ' + err, reply_markup=await reseller_menu_for(message.from_user.id)); await state.clear(); return
            await mark_reseller_discount_used(session, discount_obj, user.id)
        req = ResellerTopupRequest(user_id=user.id, package_id=pid, amount_irt=final_amount, volume_bytes=gb_to_bytes(pkg.volume_gb), receipt_file_id=receipt, status='pending')
        session.add(req); await session.commit(); await session.refresh(req)
        # keep plain objects usable after the session closes
        user_info = SimpleNamespace(id=user.id, telegram_id=user.telegram_id, username=user.username, full_name=user.full_name)
        pkg_info = SimpleNamespace(id=pkg.id, title=pkg.title, volume_gb=pkg.volume_gb, price_irt=pkg.price_irt, meta=dict(pkg.meta or {}))
        request_id = req.id
    await notify_admins_for_reseller_topup(message, request_id, user_info, pkg_info, receipt, is_photo, final_amount, discount_code, pricing_quote=data.get('reseller_pricing_quote'))
    await state.clear()
    await ui_message(message, RECEIPT_RECEIVED_TEXT, reply_markup=receipt_received_keyboard())

@router.callback_query(F.data == 'reseller:create')
async def reseller_create_start(callback: CallbackQuery, state: FSMContext):
    user, reseller, err = await require_reseller(callback)
    if err:
        await edit_or_answer(callback, err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:reseller')]])); await callback.answer(); return
    await state.clear(); await state.update_data(operation_id=uuid.uuid4().hex)
    if is_payg(reseller) and int(reseller.wallet_balance_irt or 0) <= 0:
        await edit_or_answer(callback, 'ابتدا کیف پول نمایندگی را شارژ کنید.', reply_markup=reseller_menu(True)); await callback.answer(); return
    async with SessionLocal() as session:
        fresh_reseller = await session.get(ResellerAccount, reseller.id)
        if fresh_reseller:
            await sync_all_reseller_services(session, fresh_reseller, commit=True)
            await session.refresh(fresh_reseller)
            remaining = bytes_to_gb(capacity_bytes(fresh_reseller))
            allowed = [int(x) for x in (fresh_reseller.allowed_server_ids or []) if str(x).isdigit()]
            if not allowed and fresh_reseller.server_id:
                allowed = [fresh_reseller.server_id]
            if not allowed:
                default_server, _ = await resolve_reseller_build_target(session, fresh_reseller)
                if default_server:
                    allowed = [default_server.id]
            servers = (await session.execute(select(Server).where(Server.id.in_(allowed), Server.is_active.is_(True)))).scalars().all() if allowed else []
            servers = [srv for srv in servers if (srv.meta or {}).get('scope') in {'reseller','all'} and server_allows(fresh_reseller, srv)]
            # Legacy account fallback still uses only its default assigned server.
            if servers:
                await state.update_data(reseller_server_options=[server.id for server in servers])
        else:
            remaining = 0
            servers = []
    if not servers:
        await edit_or_answer(callback, 'سروری برای این نماینده تنظیم نشده است. از مدیریت درخواست کنید سرور انتخاب کند.', reply_markup=reseller_back_kb())
    elif len(servers) > 1:
        rows = [[InlineKeyboardButton(text=f'🖥 {sv.name} ({"Sanaei" if sv.server_type == "xui" else "PasarGuard" if sv.server_type == "pasarguard" else "NX" if sv.server_type == "nx" else "Rebecca" if sv.server_type == "rebecca" else "OpenVPN"})', callback_data=f'reseller:buildserver:{sv.id}')] for sv in servers]
        rows.append([back_button('menu:reseller')])
        await edit_or_answer(callback, '🖥 سرور ساخت کانفیگ را انتخاب کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    else:
        await state.update_data(reseller_target_server_id=servers[0].id)
        await state.set_state(ResellerCreateUser.username)
        await edit_or_answer(callback, reseller_create_prompt_text(remaining), reply_markup=reseller_back_kb(), parse_mode='HTML')
    await callback.answer()

@router.callback_query(F.data.startswith('reseller:buildserver:'))
async def reseller_choose_build_server(callback: CallbackQuery, state: FSMContext):
    try:
        server_id = int(callback.data.rsplit(':', 1)[-1])
    except (ValueError, TypeError):
        await callback.answer('سرور نامعتبر است.', show_alert=True); return
    choices = (await state.get_data()).get('reseller_server_options') or []
    if server_id not in choices:
        await callback.answer('دسترسی این سرور معتبر نیست. دوباره از منو شروع کنید.', show_alert=True); return
    _, reseller, error = await require_reseller(callback)
    if error:
        await callback.answer(error, show_alert=True); return
    async with SessionLocal() as session:
        live = await session.get(ResellerAccount, reseller.id)
        server, _ = await resolve_reseller_build_target(session, live, server_id)
        if not server:
            await callback.answer('این سرور دیگر مجاز نیست.', show_alert=True); return
        remain = bytes_to_gb(capacity_bytes(live))
    await state.update_data(reseller_target_server_id=server_id)
    await state.set_state(ResellerCreateUser.username)
    await edit_or_answer(callback, reseller_create_prompt_text(remain), reply_markup=reseller_back_kb(), parse_mode='HTML')
    await callback.answer()



@router.message(ResellerCreateUser.username)
async def reseller_create_username(message: Message, state: FSMContext):
    username = normalize_reseller_username(message.text)
    target_id = int((await state.get_data()).get('reseller_target_server_id') or 0)
    async with SessionLocal() as session:
        _, reseller = await get_user_reseller(session, message.from_user.id)
        if not reseller or not is_reseller_access_active(reseller):
            await ui_message(message, 'دسترسی نمایندگی فعال نیست.', reply_markup=back_main_inline())
            await state.clear()
            return
        server, inbounds = await resolve_reseller_build_target(session, reseller, target_id)
        inbound_mode = reseller_server_policy(reseller, server)[0]
        if not server or (server.server_type in {'xui', 'pasarguard', 'nx', 'rebecca'} and inbound_mode == 'manual' and not inbounds):
            await ui_message(message, 'سرور نمایندگی یا تنظیمات ساخت یوزر آماده نیست. در حالت Manual باید حداقل یک Inbound برای همین نماینده انتخاب شده باشد.', reply_markup=await reseller_menu_for(message.from_user.id))
            await state.clear()
            return
        try:
            username_error = await get_reseller_username_error(session, server, username)
        except RuntimeError as exc:
            await state.set_state(ResellerCreateUser.username)
            await ui_message(message, str(exc), reply_markup=reseller_back_kb())
            return
        if username_error:
            await state.set_state(ResellerCreateUser.username)
            await ui_message(message, username_error, reply_markup=reseller_back_kb())
            return
        try:
            username, username_was_changed = await resolve_reseller_username(session, server, username)
        except RuntimeError as exc:
            await handle_user_facing_error(message, exc, context="Reseller username availability check failed", reply_markup=reseller_back_kb())
            return
    async with SessionLocal() as session:
        _, reseller = await get_user_reseller(session, message.from_user.id)
        if reseller:
            await sync_all_reseller_services(session, reseller, commit=True)
            await session.refresh(reseller)
            max_create_gb = bytes_to_gb(capacity_bytes(reseller))
        else:
            max_create_gb = 0
    await state.update_data(username=username, username_auto_adjusted=username_was_changed, max_create_gb=max_create_gb)
    await state.set_state(ResellerCreateUser.volume)
    auto_note = (f'\n\n⚠️ اسم کانفیگی که انتخاب کرده‌اید تکراری است.\n' f'✅ نام جدید به‌صورت خودکار انتخاب شد: <code>{username}</code>') if username_was_changed else ''
    await ui_message(
        message,
        ('💾 سقف ترافیک کانفیگ را به گیگ وارد کنید. هزینه فقط از مصرف واقعی، هر ۳۰ دقیقه از کیف پول نمایندگی کم می‌شود.' if reseller and is_payg(reseller) else f'💾 لطفاً حجم کانفیگ را به گیگ ارسال کنید.\nحداکثر قابل ساخت: {max_create_gb:g} گیگ') + auto_note,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:create')]])
    )

@router.message(ResellerCreateUser.volume)
async def reseller_create_volume(message: Message, state: FSMContext):
    try: volume = float(message.text.replace(',', '.').strip())
    except Exception:
        await ui_message(message, 'فقط عدد حجم را وارد کنید. مثلا 10'); return
    if volume <= 0:
        await ui_message(message, 'حجم باید بیشتر از صفر باشد.'); return
    async with SessionLocal() as session:
        _, reseller = await get_user_reseller(session, message.from_user.id)
        if not reseller or not is_reseller_access_active(reseller):
            await ui_message(message, 'دسترسی نمایندگی فعال نیست.', reply_markup=back_main_inline()); await state.clear(); return
        await sync_all_reseller_services(session, reseller, commit=True)
        await session.refresh(reseller)
        available_bytes = capacity_bytes(reseller)
        if available_bytes < gb_to_bytes(volume):
            await ui_message(
                message,
                f'❌ حجم کافی نیست. حداکثر حجمی که الان می‌توانید بسازید: {bytes_to_gb(available_bytes):g} گیگ',
                reply_markup=await reseller_menu_for(message.from_user.id)
            )
            await state.clear(); return
    await state.update_data(volume=volume)
    await state.set_state(ResellerCreateUser.duration)
    await ui_message(message, '📅 لطفاً مدت اعتبار کانفیگ را به روز ارسال کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:create_back_volume')]]))

@router.callback_query(F.data == 'reseller:create_back_volume')
async def reseller_create_back_volume(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    max_create_gb = data.get('max_create_gb')
    if max_create_gb is None:
        async with SessionLocal() as session:
            _, reseller = await get_user_reseller(session, callback.from_user.id)
            if reseller:
                await sync_all_reseller_services(session, reseller, commit=True)
                await session.refresh(reseller)
                max_create_gb = bytes_to_gb(capacity_bytes(reseller))
            else:
                max_create_gb = 0
    await state.set_state(ResellerCreateUser.volume)
    await edit_or_answer(
        callback,
        f'💾 لطفاً حجم کانفیگ را به گیگ ارسال کنید.\nحداکثر قابل ساخت: {float(max_create_gb):g} گیگ',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:create')]])
    )
    await callback.answer()


@router.message(ResellerCreateUser.duration)
async def reseller_create_duration(message: Message, state: FSMContext):
    try:
        days = int((message.text or '').strip())
    except Exception:
        await ui_message(message, 'فقط عدد روز را وارد کنید. مثلا 30')
        return
    if days <= 0:
        await ui_message(message, 'مدت باید بیشتر از صفر باشد.')
        return
    await state.update_data(duration=days)
    data = await state.get_data()
    async with SessionLocal() as session:
        server = await session.get(Server, data.get('reseller_target_server_id')) if data.get('reseller_target_server_id') else None
    if server and server.server_type == 'rebecca':
        await finish_reseller_create(message, state, 0)
        return
    await state.set_state(ResellerCreateUser.hwid_limit)
    await ui_message(
        message,
        '👥 این کانفیگ چند کاربره باشد؟\n\n'
        '• برای استفاده بدون محدودیت کاربر عدد 0 را وارد کنید.\n'
        '• برای محدودیت، یک عدد از 1 تا 10 وارد کنید.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:create_back_duration')]]),
    )

@router.callback_query(F.data == 'reseller:create_back_duration')
async def reseller_create_back_duration(callback: CallbackQuery, state: FSMContext):
    await state.set_state(ResellerCreateUser.duration)
    await edit_or_answer(
        callback,
        '📅 لطفاً مدت اعتبار کانفیگ را به روز ارسال کنید.',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:create_back_volume')]]),
    )
    await callback.answer()

@router.message(ResellerCreateUser.hwid_limit)
async def reseller_create_hwid_limit(message: Message, state: FSMContext):
    try:
        hwid_limit = int((message.text or '').strip())
    except Exception:
        await ui_message(message, '❌ فقط عدد وارد کنید. عدد 0 برای نامحدود یا عدد 1 تا 10 برای محدودیت کاربر.')
        return
    if hwid_limit < 0 or hwid_limit > 10:
        await ui_message(message, '❌ مقدار مجاز فقط 0 تا 10 است. 0 یعنی بدون محدودیت کاربر.')
        return
    await finish_reseller_create(message, state, hwid_limit)


async def finish_reseller_create(message: Message, state: FSMContext, hwid_limit: int):
    await state.update_data(hwid_limit=hwid_limit)
    data = await state.get_data(); username = data['username']; volume = float(data['volume']); days = int(data['duration']); volume_bytes = gb_to_bytes(volume)
    hwid_limit = int(data.get('hwid_limit') or 0)
    target_id = int(data.get('reseller_target_server_id') or 0)
    operation_id = str(data.get('operation_id') or uuid.uuid4().hex)
    await state.update_data(operation_id=operation_id)
    logger.info('Reseller create user started telegram_id=%s username=%s volume=%s days=%s hwid=%s', message.from_user.id, username, volume, days, hwid_limit)
    async with SessionLocal() as session:
        user, reseller = await get_user_reseller(session, message.from_user.id)
        if not reseller or not is_reseller_access_active(reseller):
            await ui_message(message, 'دسترسی نمایندگی فعال نیست.', reply_markup=back_main_inline()); await state.clear(); return
        server, inbounds = await resolve_reseller_build_target(session, reseller, target_id)
        reseller_mode = reseller_server_policy(reseller, server)[0] if server else 'automatic'
        if not server or (server.server_type in {'xui', 'pasarguard', 'nx', 'rebecca'} and reseller_mode == 'manual' and not inbounds):
            await ui_message(message, 'سرور نمایندگی یا تنظیمات ساخت یوزر آماده نیست. در حالت دستی X-UI باید Inbound ID معتبر ثبت شود و برای MikroTik باید Router/API آماده باشد.', reply_markup=await reseller_menu_for(message.from_user.id)); await state.clear(); return
        # Keep scalar IDs/values before rollback/commit. Do not access ORM objects inside
        # the exception logger, because async SQLAlchemy may try a lazy DB load there and
        # raise MissingGreenlet.
        server_id_value = server.id
        user_id_value = user.id
        reseller_id_value = reseller.id
        created_sub_link = None
        created_service_id = None
        created_password = None
        quota_before_bytes = None
        try:
            username_error = await get_reseller_username_error(session, server, username)
            if username_error:
                await state.set_state(ResellerCreateUser.username)
                await ui_message(message, username_error, reply_markup=reseller_back_kb())
                return
            username, _ = await resolve_reseller_username(session, server, username)
            await state.update_data(username=username)
            await sync_all_reseller_services(session, reseller, commit=False)
            reseller = (await session.execute(
                select(ResellerAccount).where(ResellerAccount.id == reseller_id_value).with_for_update().execution_options(populate_existing=True)
            )).scalar_one_or_none()
            if not reseller:
                await ui_message(message, 'دسترسی نمایندگی فعال نیست.', reply_markup=back_main_inline()); await state.clear(); return
            allowed_now = [int(item) for item in (reseller.allowed_server_ids or []) if str(item).isdigit()]
            if (allowed_now and server_id_value not in allowed_now) or (not allowed_now and server_id_value != reseller.server_id):
                raise RuntimeError('This server was removed from the reseller allowed server list. Start again.')
            # Re-read the per-reseller inbound policy after locking the account so
            # an admin edit made while this flow was open takes effect immediately.
            if server.server_type in {'xui', 'pasarguard', 'nx', 'rebecca'}:
                reseller_mode, manual_inbounds = reseller_server_policy(reseller, server)
                if reseller_mode == 'manual' and not manual_inbounds:
                    raise RuntimeError('Manual reseller inbound/group mode has no selections. Edit the reseller and choose the correct server options.')
                if server.server_type == 'xui':
                    inbounds = manual_inbounds if reseller_mode == 'manual' else []
                    selected_group = reseller_server_group(reseller,server)
                else:
                    # PasarGuard does not use XUI client groups. Refresh any
                    # manual selections after locking the reseller row.
                    inbounds = manual_inbounds if reseller_mode == 'manual' else inbounds
            await reconcile_reseller_accounting(session, reseller)
            quota_before_bytes = int(reseller.total_bytes or 0)
            available_bytes = capacity_bytes(reseller)
            if available_bytes < volume_bytes:
                await ui_message(
                    message,
                    f'❌ حجم کافی نیست. حداکثر حجمی که الان می‌توانید بسازید: {bytes_to_gb(available_bytes):g} گیگ',
                    reply_markup=await reseller_menu_for(message.from_user.id),
                )
                await state.clear(); return
            await ui_message(
                message,
                '⏳ یوزر با مشخصات زیر درحال ساخت و ارسال است. لطفاً منتظر بمانید.\n\n'
                f'👤 اسم کانفیگ: {username}\n'
                f'💾 حجم: {volume:g} گیگ\n'
                f'📅 مدت: {days} روز\n'
                f'👥 محدودیت کاربر: {"نامحدود" if hwid_limit == 0 else hwid_limit}\n'
                f'⏳ انقضا: {fa_date(datetime.utcnow() + timedelta(days=days))}'
            )
            await reserve_volume_for_service(session, reseller, volume_bytes)

            # The panel can still report a duplicate after our pre-check (for
            # example because another worker created the same name in between).
            # Do not fail the reseller purchase in that case: allocate the next
            # reseller-only 0001/0002/... suffix and retry provisioning.
            duplicate_notice_sent = False
            for duplicate_attempt in range(8):
                try:
                    if server.server_type == 'mikrotik':
                        _Plan = type('MikroTikResellerPlan', (), {'volume_gb': volume, 'duration_days': days, 'inbound_ids': []})
                        result = await asyncio.wait_for(MikroTikService().create_user_on_plan(server, _Plan, username), timeout=60)
                    elif server.server_type in {'pasarguard','nx', 'rebecca'}:
                        _Plan = type('PasarGuardResellerPlan', (), {
                            'volume_gb': volume, 'duration_days': days, 'inbound_ids': inbounds, 'hwid_limit': hwid_limit,'enforce_group_ids':reseller_mode=='manual',
                        })
                        result = await asyncio.wait_for(PasarGuardService().create_user_on_plan(server, _Plan, username), timeout=max(90, float(settings.PASARGUARD_CREATE_TIMEOUT_SECONDS) + 45))
                    else:
                        xui_service = XuiService()
                        result = await asyncio.wait_for(
                            xui_service.create_client_on_inbounds(
                                server,
                                inbounds if reseller_mode == 'manual' else [],
                                XuiClientPayload(email=username, total_gb=volume, expire_days=days, limit_hwid=hwid_limit),
                                automatic=(reseller_mode == 'automatic'),
                                group_name=selected_group,
                            ),
                            timeout=60,
                        )
                    break
                except Exception as panel_exc:
                    if not is_reseller_duplicate_username_error(panel_exc) or duplicate_attempt >= 7:
                        raise
                    previous_username = username
                    username = await allocate_reseller_duplicate_username(session, server, previous_username)
                    await state.update_data(username=username, username_auto_adjusted=True)
                    logger.info(
                        'Reseller duplicate username auto-renamed telegram_id=%s old=%s new=%s',
                        message.from_user.id, previous_username, username,
                    )
                    if not duplicate_notice_sent:
                        try:
                            await message.answer(
                                '⚠️ اسم کانفیگی که انتخاب کرده‌اید تکراری است.\n'
                                f'✅ نام جدید به‌صورت خودکار انتخاب شد: <code>{username}</code>',
                                parse_mode='HTML',
                            )
                        except Exception:
                            pass
                        duplicate_notice_sent = True
            if not isinstance(result, dict):
                raise RuntimeError('پاسخ پنل نامعتبر بود.')
            created_sub_link = result.get('sub_link')
            created_password = result.get('password')
            svc = ClientService(
                user_id=user_id_value,
                server_id=server_id_value,
                reseller_id=reseller_id_value,
                reseller_reserved_bytes=0 if is_payg(reseller) else volume_bytes,
                client_username=username,
                xui_email=username,
                xui_uuid=(str(result.get('password') or result.get('uuid')) if (result.get('password') or result.get('uuid')) is not None else None),
                inbound_ids=normalize_inbound_ids((result or {}).get('inbound_ids') or inbounds),
                sub_link=created_sub_link if server.server_type != 'mikrotik' else None,
                total_bytes=volume_bytes,
                used_bytes=0,
                expires_at=datetime.utcnow()+timedelta(days=days),
                is_active=True,
            )
            session.add(svc)
            await session.flush()
            created_service_id = svc.id
            # Freeze the reseller's real sellable quota *after* the service row
            # exists and all accounting changes are applied.  The activity card
            # must keep this historical value even if the reseller buys more
            # quota or creates other users later.
            await reconcile_reseller_accounting(session, reseller)
            await session.flush()
            quota_after_bytes = int(remaining_bytes(reseller))
            session.add(ResellerServiceActivity(
                reseller_id=reseller_id_value,
                service_id=svc.id,
                server_id=server_id_value,
                action='create',
                event_key=f'create:{svc.id}',
                username=username,
                volume_bytes=volume_bytes,
                previous_volume_bytes=0,
                duration_days=days,
                expires_at=svc.expires_at,
                meta={
                    'source': 'reseller_bot',
                    'status': 'success',
                    'operation_id': operation_id,
                    'deducted_bytes': volume_bytes,
                    'added_bytes': 0,
                    'quota_before_bytes': int(quota_before_bytes or 0),
                    'quota_after_bytes': quota_after_bytes,
                    'quota_remaining_after_bytes': quota_after_bytes,
                    'quota_delta_bytes': quota_after_bytes - int(quota_before_bytes or 0),
                    'quota_snapshot_version': 2,
                    'hwid_limit': hwid_limit,
                },
                created_at=svc.created_at,
            ))
            await session.commit()
        except asyncio.TimeoutError as e:
            await session.rollback()
            await _record_reseller_failure_activity(
                reseller_id=reseller_id_value,
                service_id=None,
                server_id=server_id_value,
                action='create_failed',
                event_key=f'create_failed:{reseller_id_value}:{operation_id}:{datetime.utcnow().strftime("%Y%m%d%H%M%S%f")}',
                username=username,
                requested_volume_bytes=volume_bytes,
                duration_days=days,
                expires_at=datetime.utcnow() + timedelta(days=days),
                quota_before_bytes=quota_before_bytes,
                error=e,
                extra_meta={'operation_id': operation_id, 'failure_stage': 'panel_create_timeout', 'hwid_limit': hwid_limit},
            )
            try:
                if server and getattr(server, 'server_type', None) == 'xui':
                    await XuiService().delete_client(server, username)
                elif server and getattr(server, 'server_type', None) == 'mikrotik':
                    await MikroTikService().delete_user(server, username)
            except Exception:
                pass
            logger.exception(
                'Reseller create user timed out telegram_id=%s username=%s server_id=%s volume=%s days=%s',
                message.from_user.id, username, server_id_value, volume, days,
            )
            await ui_message(
                message,
                '❌ ساخت یوزر ناموفق بود:\nاتصال به پنل یا ساخت کانفیگ بیشتر از حد معمول طول کشید. لطفاً سرورهای نماینده و Inbound IDهای ثبت‌شده را بررسی کنید و دوباره تست کنید.',
                reply_markup=await reseller_menu_for(message.from_user.id),
            )
            await state.clear(); return
        except Exception as e:
            await session.rollback()
            await _record_reseller_failure_activity(
                reseller_id=reseller_id_value,
                service_id=None,
                server_id=server_id_value,
                action='create_failed',
                event_key=f'create_failed:{reseller_id_value}:{operation_id}:{datetime.utcnow().strftime("%Y%m%d%H%M%S%f")}',
                username=username,
                requested_volume_bytes=volume_bytes,
                duration_days=days,
                expires_at=datetime.utcnow() + timedelta(days=days),
                quota_before_bytes=quota_before_bytes,
                error=e,
                extra_meta={'operation_id': operation_id, 'failure_stage': 'panel_create', 'hwid_limit': hwid_limit},
            )
            if not isinstance(e, SanaeiNodeApplyUnconfirmed):
                try:
                    if server and getattr(server, 'server_type', None) == 'xui':
                        await XuiService().delete_client(server, username)
                    elif server and getattr(server, 'server_type', None) == 'mikrotik':
                        await MikroTikService().delete_user(server, username)
                except Exception:
                    pass
            logger.exception(
                'Reseller create user failed for telegram_id=%s username=%s server_id=%s volume=%s days=%s',
                message.from_user.id, username, server_id_value, volume, days,
            )
            await handle_user_facing_error(message, e, context='Reseller create user failed', reply_markup=await reseller_menu_for(message.from_user.id)); await state.clear(); return
    await state.clear()
    remaining_after = 0
    async with SessionLocal() as session:
        _, r_after = await get_user_reseller(session, message.from_user.id)
        if r_after:
            await reconcile_reseller_accounting(session, r_after)
            remaining_after = bytes_to_gb(remaining_bytes(r_after))
    caption = await build_delivery_caption(username=username, title=f'نمایندگی | {volume:g} گیگ | {days} روز', volume_gb=volume, duration_days=days, sub_link=created_sub_link, server_type=server.server_type if 'server' in locals() and server else 'xui', password=created_password)
    if server.server_type in {'nx', 'rebecca'}:
        await send_service_card(message.bot, message.from_user.id, username, f'نمایندگی | {volume:g} گیگ | {days} روز', volume, days, created_sub_link, is_test=False, service_id=created_service_id, server_type=server.server_type)
    elif created_sub_link:
        qr_path = None
        try:
            from app.services.user_content import background_bytes
            qr_path = make_qr_card(
                created_sub_link,
                background_bytes=await background_bytes(),
                title='VPN BOT',
                subtitle='RESELLER',
                username=username,
                plan_title=f'نمایندگی | {volume:g} گیگ | {days} روز',
                volume_gb=volume,
                duration_days=days,
                server_name='Multi Location',
            )
            await send_config_photo(message.bot, message.chat.id, FSInputFile(qr_path), caption,
                                    reply_markup=config_restart_keyboard())
        except DataOverflowError:
            await send_config_text(message.bot, message.chat.id, caption,
                                   reply_markup=config_restart_keyboard())
        finally:
            if qr_path:
                try:
                    os.unlink(qr_path)
                except OSError:
                    pass
    else:
        await send_service_card(message.bot, message.from_user.id, username, f'نمایندگی | {volume:g} گیگ | {days} روز', volume, days, None, is_test=False, service_id=created_service_id, server_type=server.server_type if 'server' in locals() and server else 'xui', password=created_password)
    await send_reseller_created_admin_notice(
        message.bot,
        message.from_user,
        username,
        volume,
        days,
        datetime.utcnow() + timedelta(days=days),
        hwid_limit=hwid_limit,
    )

@router.callback_query(F.data == 'reseller:users')
async def reseller_users(callback: CallbackQuery):
    user, reseller, err = await require_reseller(callback)
    if err:
        await edit_or_answer(callback, err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:reseller')]])); await callback.answer(); return
    async with SessionLocal() as session:
        reseller = await session.get(ResellerAccount, reseller.id)
        services = (await session.execute(select(ClientService).where(*reseller_service_visible_filters(reseller.id)).order_by(ClientService.id.desc()))).scalars().all()
        now = datetime.utcnow()
        services = [svc for svc in services if visible_in_my_services(svc, now)]
    if not services:
        await edit_or_answer(callback, '📭 هنوز هیچ یوزری نساخته‌اید.', reply_markup=reseller_back_kb()); await callback.answer(); return
    await edit_or_answer(callback, '👥 یوزرهای نمایندگی شما\n\nبرای جلوگیری از کندی، مصرف به‌صورت دستی با دکمه بروزرسانی آپدیت می‌شود.', reply_markup=reseller_users_kb(services)); await callback.answer()

@router.callback_query(F.data == 'reseller:users_refresh')
async def reseller_users_refresh(callback: CallbackQuery):
    user, reseller, err = await require_reseller(callback)
    if err:
        await edit_or_answer(callback, err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:reseller')]])); await callback.answer(); return
    await callback.answer('در حال بروزرسانی مصرف...', show_alert=False)
    async with SessionLocal() as session:
        reseller = await session.get(ResellerAccount, reseller.id)
        if reseller:
            await sync_all_reseller_services(session, reseller)
        services = (await session.execute(select(ClientService).where(*reseller_service_visible_filters(reseller.id)).order_by(ClientService.id.desc()))).scalars().all()
        now = datetime.utcnow()
        services = [svc for svc in services if visible_in_my_services(svc, now)]
    if not services:
        await edit_or_answer(callback, '📭 هنوز هیچ یوزری نساخته‌اید.', reply_markup=reseller_back_kb()); return
    await edit_or_answer(callback, '👥 یوزرهای نمایندگی شما\n\n✅ مصرف یوزرها بروزرسانی شد.', reply_markup=reseller_users_kb(services))

@router.callback_query(F.data.startswith('reseller:user:'))
async def reseller_user_detail(callback: CallbackQuery):
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        svc = await session.get(ClientService, sid)
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True); return
        await sync_reseller_service_from_panel(session, svc)
        await session.commit()
        await session.refresh(svc)
        server = await session.get(Server, svc.server_id)
    online_text = await reseller_realtime_online_status(server, svc)
    remain = max((svc.total_bytes or 0)-(svc.used_bytes or 0),0)
    status_text = 'فعال' if svc.is_active else 'غیرفعال'
    expire_text = fa_date(svc.expires_at, empty='-') if svc.expires_at else '-'
    sub_link_text = svc.sub_link or '-'
    if server and server.server_type == 'nx' and svc.sub_link:
        from app.services.nx_subscription import subscription_links
        sub_link_text='\n\n'.join(row['label']+'\n'+row['url'] for row in subscription_links(server,svc.sub_link))
    text = (
        '👤 اطلاعات یوزر\n\n'
        f'نام: {svc.client_username}\n'
        f'وضعیت سرویس: {status_text}\n'
        f'وضعیت اتصال: {online_text}\n'
        f'حجم کل: {bytes_to_gb(svc.total_bytes)} گیگ\n'
        f'مصرف‌شده: {bytes_to_gb(svc.used_bytes)} گیگ\n'
        f'باقی‌مانده: {bytes_to_gb(remain)} گیگ\n'
        f'انقضا: {expire_text}\n\n'
        f'لینک:\n{sub_link_text}'
    )
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text='➕ حجم اضافه', callback_data=f'reseller:addvol:{sid}'),
            InlineKeyboardButton(text='📅 تاریخ اضافه', callback_data=f'reseller:adddays:{sid}'),
        ],
        [
            InlineKeyboardButton(text='🔄 تمدید سرویس', callback_data=f'reseller:renew:{sid}'),
            InlineKeyboardButton(text='🔁 باطل کردن لینک و ارسال لینک جدید', callback_data=f'reseller:revoke:{sid}'),
        ],
        [
            InlineKeyboardButton(text='🗑 حذف کانفیگ', callback_data=f'reseller:delete:{sid}'),
            InlineKeyboardButton(text='📖 نمایش راهنمای اتصال', callback_data=f'reseller:help:{sid}'),
        ],
        [back_button('reseller:users')],
    ])
    if server and server.server_type in {'nx', 'rebecca'}:
        kb.inline_keyboard.insert(0,[InlineKeyboardButton(text='📲 دریافت لینک و QR ساب',callback_data=f'svc:nx-sub:{sid}')])
    await edit_or_answer(callback, text, reply_markup=kb); await callback.answer()


def parse_positive_float(text: str) -> float | None:
    raw = (text or '').replace('گیگ', '').replace('GB', '').replace('gb', '').strip()
    try:
        value = float(raw)
    except Exception:
        return None
    return value if value > 0 else None

def parse_positive_int(text: str) -> int | None:
    raw = (text or '').replace('روز', '').replace('day', '').replace('days', '').strip()
    try:
        value = int(raw)
    except Exception:
        return None
    return value if value > 0 else None

def reseller_service_expiry_with_added_days(current_expires_at, add_days: int) -> datetime:
    now = datetime.utcnow()
    base = current_expires_at if current_expires_at and current_expires_at > now else now
    return base + timedelta(days=add_days)


@router.callback_query(F.data.startswith('reseller:addvol:'))
async def reseller_add_volume_start(callback: CallbackQuery, state: FSMContext):
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        svc = await session.get(ClientService, sid)
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True)
            return
        await sync_all_reseller_services(session, reseller, commit=True)
        await session.refresh(reseller)
        reseller_remaining = capacity_bytes(reseller)
        max_gb = bytes_to_gb(reseller_remaining)
        current_total_gb = bytes_to_gb(svc.total_bytes or 0)
        current_used_gb = bytes_to_gb(svc.used_bytes or 0)
    await state.clear()
    await state.update_data(service_id=sid, max_volume_gb=max_gb, operation_id=uuid.uuid4().hex)
    await state.set_state(ResellerAddVolume.volume)
    await edit_or_answer(
        callback,
        '➕ حجم اضافه برای یوزر نمایندگی\n\n'
        'این گزینه فقط حجم کل کانفیگ را زیاد می‌کند و مصرف فعلی را صفر نمی‌کند.\n'
        'اگر کانفیگ غیرفعال باشد، بعد از افزایش حجم فعال می‌شود.\n\n'
        f'حجم فعلی کانفیگ: {current_total_gb:g} گیگ\n'
        f'مصرف فعلی: {current_used_gb:g} گیگ\n'
        f'حجم قابل اضافه از سهمیه شما: {max_gb:g} گیگ\n\n'
        'چند گیگ اضافه شود؟\nمثال: 20',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:user:{sid}')]])
    )
    await callback.answer()


@router.message(ResellerAddVolume.volume)
async def reseller_add_volume_apply(message: Message, state: FSMContext):
    volume = parse_positive_float(message.text or '')
    if volume is None:
        await ui_message(message, '❌ حجم معتبر نیست. فقط عدد گیگ را وارد کنید. مثال: 20')
        return
    data = await state.get_data()
    sid = int(data.get('service_id') or 0)
    operation_id = str(data.get('operation_id') or uuid.uuid4().hex)
    await state.update_data(operation_id=operation_id)
    add_bytes = gb_to_bytes(volume)
    try:
        async with SessionLocal() as session:
            user, reseller = await get_user_reseller(session, message.from_user.id)
            if reseller:
                reseller = (await session.execute(
                    select(ResellerAccount).where(ResellerAccount.id == reseller.id).with_for_update()
                )).scalar_one_or_none()
            svc = (await session.execute(
                select(ClientService).where(ClientService.id == sid).with_for_update()
            )).scalar_one_or_none()
            if not reseller_owns_visible_service(svc, reseller):
                await state.clear()
                await ui_message(message, '❌ یوزر پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
                return
            if svc.disabled_reason=='mode_switch_manual' or not reseller.is_active:
                await ui_message(message, 'این کانفیگ در انتظار تمدید دستی مدیر پس از تبدیل سیستم مالی است.',reply_markup=reseller_back_kb('reseller:users'));return
            await sync_all_reseller_services(session, reseller, commit=False)
            await session.refresh(reseller)
            quota_before_bytes = int(reseller.total_bytes or 0)
            reseller_remaining = capacity_bytes(reseller)
            if reseller_remaining < add_bytes:
                await ui_message(
                    message,
                    '❌ حجم باقی‌مانده نمایندگی برای این افزایش حجم کافی نیست.\n\n'
                    f'حجم قابل اضافه: {bytes_to_gb(reseller_remaining):g} گیگ',
                    reply_markup=reseller_back_kb(f'reseller:user:{sid}')
                )
                return
            server = await session.get(Server, svc.server_id)
            if not server:
                await state.clear()
                await ui_message(message, '❌ سرور این یوزر پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
                return
            current_total = int(svc.total_bytes or 0)
            new_total = current_total + add_bytes
            if not server_allows(reseller, server):
                raise ValueError('سیستم مالی نماینده در این سرور مجاز نیست.')
            await reserve_volume_for_service(session, reseller, add_bytes)
            try:
                if server.server_type == 'xui':
                    await XuiService().add_client_volume(server, svc.xui_email, volume)
                elif server.server_type == 'mikrotik':
                    await MikroTikService().update_user(server, svc.xui_email or svc.client_username, volume_gb=bytes_to_gb(new_total))
                    try:
                        await MikroTikService().enable_user(server, svc.xui_email or svc.client_username)
                    except Exception:
                        pass
                elif server.server_type in {'pasarguard','nx', 'rebecca'}:
                    await PasarGuardService().update_user(
                        server, svc.xui_email or svc.client_username,
                        data_limit_bytes=new_total, status='active',
                    )
            except Exception as e:
                reseller_id_value = int(reseller.id)
                server_id_value = int(svc.server_id or server.id)
                username_value = svc.client_username or svc.xui_email or '-'
                await session.rollback()
                await _record_reseller_failure_activity(
                    reseller_id=reseller_id_value,
                    service_id=sid,
                    server_id=server_id_value,
                    action='add_volume_failed',
                    event_key=f'add_volume_failed:{sid}:{operation_id}:{datetime.utcnow().strftime("%Y%m%d%H%M%S%f")}',
                    username=username_value,
                    requested_volume_bytes=add_bytes,
                    previous_volume_bytes=current_total,
                    quota_before_bytes=quota_before_bytes,
                    error=e,
                    extra_meta={'operation_id': operation_id, 'failure_stage': 'panel_add_volume'},
                )
                await handle_user_facing_error(message, e, context='Reseller add volume failed', reply_markup=reseller_back_kb(f'reseller:user:{sid}'))
                return
            previous_allocation = allocated_reseller_volume(svc)
            svc.total_bytes = new_total
            svc.reseller_reserved_bytes = 0 if is_payg(reseller) else previous_allocation + add_bytes
            svc.is_active = True
            svc.disabled_at = None
            svc.disabled_reason = None
            svc.disabled_notify_count = 0
            svc.disabled_last_notified_at = None
            svc.notify_1gb_sent = False
            svc.notify_100mb_sent = False
            username = svc.client_username or svc.xui_email or '-'
            await reconcile_reseller_accounting(session, reseller)
            remaining_quota = remaining_bytes(reseller)
            activity_at = datetime.utcnow()
            session.add(ResellerServiceActivity(
                reseller_id=reseller.id,
                service_id=svc.id,
                server_id=svc.server_id,
                action='add_volume',
                event_key=f'add_volume:{svc.id}:{operation_id}',
                username=username,
                volume_bytes=add_bytes,
                previous_volume_bytes=current_total,
                duration_days=0,
                expires_at=svc.expires_at,
                meta={
                    'source': 'reseller_bot',
                    'status': 'success',
                    'operation_id': operation_id,
                    'added_to_service_bytes': add_bytes,
                    'deducted_bytes': add_bytes,
                    'quota_before_bytes': quota_before_bytes,
                    'quota_after_bytes': int(remaining_quota),
                    'quota_remaining_after_bytes': int(remaining_quota),
                    'quota_delta_bytes': int(remaining_quota) - quota_before_bytes,
                    'quota_snapshot_version': 2,
                    'service_total_before_bytes': current_total,
                    'service_total_after_bytes': new_total,
                },
                created_at=activity_at,
            ))
            await session.commit()
    finally:
        pass
    await state.clear()
    await ui_message(
        message,
        '✅ حجم کانفیگ اضافه شد.\n\n'
        f'👤 یوزر: {username}\n'
        f'➕ حجم اضافه‌شده: {volume:g} گیگ\n'
        f'💾 حجم کل جدید: {bytes_to_gb(new_total):g} گیگ\n'
        f'📦 باقی‌مانده سهمیه نماینده: {bytes_to_gb(remaining_quota):g} گیگ\n'
        '🟢 وضعیت: فعال',
        reply_markup=reseller_back_kb(f'reseller:user:{sid}')
    )


@router.callback_query(F.data.startswith('reseller:adddays:'))
async def reseller_add_days_start(callback: CallbackQuery, state: FSMContext):
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        svc = await session.get(ClientService, sid)
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True)
            return
        expire_text = fa_date(svc.expires_at, empty='-') if svc.expires_at else '-'
    await state.clear()
    await state.update_data(service_id=sid, operation_id=uuid.uuid4().hex)
    await state.set_state(ResellerAddDays.days)
    await edit_or_answer(
        callback,
        '📅 تاریخ اضافه برای یوزر نمایندگی\n\n'
        'این گزینه فقط روز به تاریخ انقضا اضافه می‌کند و حجم/مصرف را تغییر نمی‌دهد.\n'
        'اگر کانفیگ غیرفعال باشد، بعد از افزایش تاریخ فعال می‌شود.\n\n'
        f'تاریخ فعلی انقضا: {expire_text}\n\n'
        'چند روز اضافه شود؟\nمثال: 30',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:user:{sid}')]])
    )
    await callback.answer()


@router.message(ResellerAddDays.days)
async def reseller_add_days_apply(message: Message, state: FSMContext):
    days = parse_positive_int(message.text or '')
    if days is None:
        await ui_message(message, '❌ تعداد روز معتبر نیست. فقط عدد مثبت وارد کنید. مثال: 30')
        return
    data = await state.get_data()
    sid = int(data.get('service_id') or 0)
    operation_id = str(data.get('operation_id') or uuid.uuid4().hex)
    await state.update_data(operation_id=operation_id)
    try:
        async with SessionLocal() as session:
            user, reseller = await get_user_reseller(session, message.from_user.id)
            if reseller:
                reseller = (await session.execute(select(ResellerAccount).where(ResellerAccount.id == reseller.id).with_for_update())).scalar_one_or_none()
            svc = (await session.execute(
                select(ClientService).where(ClientService.id == sid).with_for_update()
            )).scalar_one_or_none()
            if not reseller_owns_visible_service(svc, reseller):
                await state.clear()
                await ui_message(message, '❌ یوزر پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
                return
            if svc.disabled_reason=='mode_switch_manual' or not reseller.is_active:
                await ui_message(message, 'این کانفیگ در انتظار تمدید دستی مدیر پس از تبدیل سیستم مالی است.',reply_markup=reseller_back_kb('reseller:users'));return
            await reconcile_reseller_accounting(session, reseller)
            quota_before_bytes = int(reseller.total_bytes or 0)
            if is_payg(reseller) and int(reseller.wallet_balance_irt or 0) <= 0:
                await ui_message(message, 'ابتدا کیف پول نمایندگی را شارژ کنید.', reply_markup=reseller_menu(True)); return
            server = await session.get(Server, svc.server_id)
            if not server:
                await state.clear()
                await ui_message(message, '❌ سرور این یوزر پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
                return
            old_expire = svc.expires_at
            new_expires_at = reseller_service_expiry_with_added_days(old_expire, days)
            expire_days_for_panel = max((new_expires_at.date() - datetime.utcnow().date()).days, 1)
            try:
                if server.server_type == 'xui':
                    await XuiService().add_client_days(server, svc.xui_email, days)
                elif server.server_type == 'mikrotik':
                    await MikroTikService().update_user(server, svc.xui_email or svc.client_username, expire_days=expire_days_for_panel)
                    try:
                        await MikroTikService().enable_user(server, svc.xui_email or svc.client_username)
                    except Exception:
                        pass
                elif server.server_type in {'pasarguard','nx', 'rebecca'}:
                    await PasarGuardService().update_user(
                        server, svc.xui_email or svc.client_username,
                        expire_at=new_expires_at, status='active',
                    )
            except Exception as e:
                reseller_id_value = int(reseller.id)
                server_id_value = int(svc.server_id or server.id)
                username_value = svc.client_username or svc.xui_email or '-'
                await session.rollback()
                await _record_reseller_failure_activity(
                    reseller_id=reseller_id_value,
                    service_id=sid,
                    server_id=server_id_value,
                    action='add_days_failed',
                    event_key=f'add_days_failed:{sid}:{operation_id}:{datetime.utcnow().strftime("%Y%m%d%H%M%S%f")}',
                    username=username_value,
                    requested_volume_bytes=0,
                    duration_days=days,
                    expires_at=new_expires_at,
                    quota_before_bytes=quota_before_bytes,
                    error=e,
                    extra_meta={'operation_id': operation_id, 'failure_stage': 'panel_add_days'},
                )
                await handle_user_facing_error(message, e, context='Reseller add days failed', reply_markup=reseller_back_kb(f'reseller:user:{sid}'))
                return
            svc.expires_at = new_expires_at
            svc.is_active = True
            svc.disabled_at = None
            svc.disabled_reason = None
            svc.disabled_notify_count = 0
            svc.disabled_last_notified_at = None
            svc.notify_24h_sent = False
            svc.notify_2h_sent = False
            svc.notify_20m_sent = False
            username = svc.client_username or svc.xui_email or '-'
            await reconcile_reseller_accounting(session, reseller)
            await session.flush()
            quota_after_bytes = int(remaining_bytes(reseller))
            activity_at = datetime.utcnow()
            session.add(ResellerServiceActivity(
                reseller_id=reseller.id,
                service_id=svc.id,
                server_id=svc.server_id,
                action='add_days',
                event_key=f'add_days:{svc.id}:{operation_id}',
                username=username,
                volume_bytes=0,
                previous_volume_bytes=int(svc.total_bytes or 0),
                duration_days=days,
                expires_at=new_expires_at,
                meta={
                    'source': 'reseller_bot',
                    'status': 'success',
                    'operation_id': operation_id,
                    'deducted_bytes': 0,
                    'quota_before_bytes': quota_before_bytes,
                    'quota_after_bytes': quota_after_bytes,
                    'quota_remaining_after_bytes': quota_after_bytes,
                    'quota_delta_bytes': quota_after_bytes - quota_before_bytes,
                    'quota_snapshot_version': 2,
                    'old_expires_at': old_expire.isoformat() if old_expire else None,
                },
                created_at=activity_at,
            ))
            await session.commit()
    finally:
        pass
    await state.clear()
    await ui_message(
        message,
        '✅ تاریخ کانفیگ اضافه شد.\n\n'
        f'👤 یوزر: {username}\n'
        f'📅 روز اضافه‌شده: {days} روز\n'
        f'⏳ تاریخ انقضای جدید: {fa_date(new_expires_at)}\n'
        '🟢 وضعیت: فعال',
        reply_markup=reseller_back_kb(f'reseller:user:{sid}')
    )


@router.callback_query(F.data.startswith('reseller:renew:'))
async def reseller_renew_start(callback: CallbackQuery, state: FSMContext):
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        svc = await session.get(ClientService, sid)
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True)
            return
        # Refresh all reseller services first so Total/Reserved/Remaining and Used display
        # are calculated from the latest traffic, not stale local values.
        await sync_all_reseller_services(session, reseller, commit=False)
        await session.refresh(svc)
        await session.refresh(reseller)
        current_reserved = int(svc.reseller_reserved_bytes or svc.total_bytes or 0)
        current_used = int(svc.used_bytes or 0)
        release_bytes = max(current_reserved - current_used, 0)
        await reconcile_reseller_accounting(session, reseller)
        reseller_remaining = capacity_bytes(reseller)
        max_gb = bytes_to_gb(reseller_remaining + release_bytes)
        current_gb = bytes_to_gb(current_reserved)
        used_gb = bytes_to_gb(current_used)
        release_gb = bytes_to_gb(release_bytes)
        total_gb = bytes_to_gb(reseller.total_bytes or 0)
        reserved_gb = bytes_to_gb(reseller.reserved_bytes or 0)
    await state.clear()
    await state.update_data(service_id=sid, max_volume_gb=max_gb, operation_id=uuid.uuid4().hex)
    await state.set_state(ResellerRenewUser.volume)
    await edit_or_answer(
        callback,
        '🔄 تمدید سرویس نمایندگی\n\n'
        'در تمدید، رزرو دوره قبلی آزاد می‌شود و حجم دوره جدید دوباره رزرو می‌شود.\n'
        'Used فقط نمایش مصرف است و از ظرفیت باقی‌مانده کم نمی‌شود.\n\n'
        f'حجم دوره فعلی این یوزر: {current_gb:g} گیگ\n'
        f'مصرف‌شده تا الان: {used_gb:g} گیگ\n'
        f'رزرو آزادشونده: {release_gb:g} گیگ\n\n'
        f'سهمیه کل نماینده: {total_gb:g} گیگ\n'
        f'رزروشده از سهمیه: {reserved_gb:g} گیگ\n'
        f'حجم قابل تمدید بعد از آزادسازی رزرو: {max_gb:g} گیگ\n\n'
        'چند گیگ برای دوره جدید این یوزر تمدید شود؟\nمثال: 100',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:user:{sid}')]])
    )
    await callback.answer()

@router.message(ResellerRenewUser.volume)
async def reseller_renew_volume(message: Message, state: FSMContext):
    raw = (message.text or '').replace('گیگ', '').replace('GB', '').replace('gb', '').strip()
    try:
        volume = float(raw)
    except ValueError:
        await ui_message(message, '❌ حجم معتبر نیست. فقط عدد گیگ را وارد کنید. مثال: 100')
        return
    if volume <= 0:
        await ui_message(message, '❌ حجم باید بیشتر از صفر باشد.')
        return
    max_volume = (await state.get_data()).get('max_volume_gb')
    if max_volume is not None and volume > float(max_volume):
        await ui_message(message, f'❌ حداکثر حجمی که می‌توانید برای این یوزر تمدید کنید {float(max_volume):g} گیگ است.')
        return
    await state.update_data(volume=volume)
    await state.set_state(ResellerRenewUser.duration)
    await ui_message(
        message,
        '📅 تاریخ انقضا را وارد کنید.\n\nمی‌توانید تعداد روز بنویسید مثل 30\nیا تاریخ دقیق مثل 2026-12-30',
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:renew_back_volume')]])
    )

@router.callback_query(F.data == 'reseller:renew_back_volume')
async def reseller_renew_back_volume(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    sid = int(data.get('service_id') or 0)
    max_gb = data.get('max_volume_gb')
    await state.set_state(ResellerRenewUser.volume)
    text = '🔄 تمدید سرویس نمایندگی\n\n'
    if max_gb is not None:
        text += f'حجم قابل تمدید از سهمیه نماینده: {float(max_gb):g} گیگ\n\n'
    text += 'چند گیگ برای دوره جدید این یوزر تمدید شود؟\nمثال: 100'
    await edit_or_answer(
        callback,
        text,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'reseller:user:{sid}' if sid else 'reseller:users')]])
    )
    await callback.answer()


@router.message(ResellerRenewUser.duration)
async def reseller_renew_duration(message: Message, state: FSMContext):
    data = await state.get_data()
    sid = int(data.get('service_id'))
    volume = float(data.get('volume'))
    operation_id = str(data.get('operation_id') or uuid.uuid4().hex)
    await state.update_data(operation_id=operation_id)
    raw = (message.text or '').strip()
    now = datetime.utcnow()
    expire_days = 0
    expires_at = None
    try:
        if re.match(r'^\d{4}-\d{2}-\d{2}$', raw):
            expires_at = datetime.strptime(raw, '%Y-%m-%d')
            expire_days = max((expires_at.date() - now.date()).days, 1)
        else:
            expire_days = int(raw)
            if expire_days <= 0:
                raise ValueError()
            expires_at = now + timedelta(days=expire_days)
    except Exception:
        await ui_message(message, '❌ تاریخ انقضا معتبر نیست. تعداد روز مثل 30 یا تاریخ مثل 2026-12-30 وارد کنید.')
        return

    new_bytes = gb_to_bytes(volume)
    try:
        async with SessionLocal() as session:
            # Lock the reseller and service rows so two fast renew requests cannot
            # spend the same remaining reseller quota at the same time.
            user, reseller = await get_user_reseller(session, message.from_user.id)
            if reseller:
                reseller = (await session.execute(
                    select(ResellerAccount)
                    .where(ResellerAccount.id == reseller.id)
                    .with_for_update()
                )).scalar_one_or_none()
            svc = (await session.execute(
                select(ClientService)
                .where(ClientService.id == sid)
                .with_for_update()
            )).scalar_one_or_none()
            if not reseller_owns_visible_service(svc, reseller):
                await state.clear()
                await ui_message(message, '❌ یوزر پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
                return
            if svc.disabled_reason=='mode_switch_manual' or not reseller.is_active:
                await ui_message(message, 'این کانفیگ در انتظار تمدید دستی مدیر پس از تبدیل سیستم مالی است.',reply_markup=reseller_back_kb('reseller:users'));return

            renew_event_key = f'renew:{sid}:op:{operation_id}'
            existing_success = (await session.execute(
                select(ResellerServiceActivity).where(ResellerServiceActivity.event_key == renew_event_key)
            )).scalar_one_or_none()
            if existing_success:
                # The same FSM operation may be submitted again if Telegram/UI
                # delivery failed after commit. Never charge reseller quota twice.
                await reconcile_reseller_accounting(session, reseller)
                duplicate_remaining = remaining_bytes(reseller)
                await state.clear()
                await ui_message(
                    message,
                    '✅ این تمدید قبلاً با موفقیت ثبت شده است و هیچ حجم اضافه‌ای دوباره از سهمیه شما کم نشد.\n\n'
                    f'📦 سهمیه فعلی نماینده: {bytes_to_gb(duplicate_remaining):g} گیگ',
                    reply_markup=reseller_back_kb(f'reseller:user:{sid}')
                )
                return

            # Refresh all reseller services before settlement so the quota uses
            # the latest traffic counters before calculating unused return.
            verified = await sync_all_reseller_services(session, reseller, commit=False)
            if verified.get(sid) is not True:
                await session.rollback()
                await ui_message(message,'⚠️ مصرف دوره قبل از پنل تأیید نشد؛ برای جلوگیری از تسویه اشتباه، تمدید انجام نشد.',reply_markup=reseller_back_kb(f'reseller:user:{sid}'))
                return
            await session.refresh(svc)
            await session.refresh(reseller)

            old_reserved_bytes = allocated_reseller_volume(svc)
            old_used_bytes = int(svc.used_bytes or 0)
            old_expires_at = svc.expires_at
            old_unused_bytes = unused_reseller_volume(svc)
            await reconcile_reseller_accounting(session, reseller)
            quota_before_bytes = int(reseller.total_bytes or 0)
            reseller_remaining = capacity_bytes(reseller)
            effective_remaining = reseller_remaining + old_unused_bytes
            # Renew is a NEW reseller cycle with settlement of the previous cycle.
            # Only the unused part of the old service returns to the reseller pool;
            # consumed traffic stays spent and only appears in Used statistics.
            if effective_remaining < new_bytes:
                await ui_message(
                    message,
                    '❌ حجم باقی‌مانده نمایندگی برای این تمدید کافی نیست.\n\n'
                    f'مانده فعلی نماینده: {bytes_to_gb(reseller_remaining):g} گیگ\n'
                    f'حجم مصرف‌نشده قابل برگشت از دوره قبلی: {bytes_to_gb(old_unused_bytes):g} گیگ\n'
                    f'حجم قابل تمدید بعد از تسویه دوره قبلی: {bytes_to_gb(effective_remaining):g} گیگ',
                    reply_markup=reseller_back_kb(f'reseller:user:{sid}')
                )
                return
            server = await session.get(Server, svc.server_id)
            if not server:
                await state.clear()
                await ui_message(message, '❌ سرور این یوزر پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
                return
            reseller_id_value = int(reseller.id)
            server_id_value = int(svc.server_id or server.id)
            username_value = svc.client_username or svc.xui_email or '-'
            await ui_message(
                message,
                '⏳ یوزر با مشخصات زیر درحال تمدید و ارسال است. لطفاً منتظر بمانید.\n\n'
                f'👤 اسم کانفیگ: {svc.client_username or svc.xui_email or "-"}\n'
                f'💾 حجم جدید: {volume:g} گیگ\n'
                f'📅 مدت: {expire_days} روز\n'
                f'⏳ انقضا: {fa_date(expires_at)}'
            )
            released_bytes = await refund_unused_volume(session, svc, reseller, refresh=False)
            await reserve_volume_for_service(session, reseller, new_bytes)
            svc.reseller_reserved_used_baseline = 0
            renew_baseline_bytes = 0
            try:
                if server.server_type == 'xui':
                    identifiers = [svc.xui_email, svc.client_username, svc.xui_uuid, svc.sub_link]
                    # Renewal re-applies THIS reseller's inbound policy after
                    # enable. Automatic means every live inbound; Manual means the
                    # exact administrator-selected set. This repairs Sanaei's
                    # auto-detach-on-expiry behavior without leaking another
                    # reseller's/server-wide policy into this account.
                    xui_service = XuiService()
                    reseller_mode, reseller_inbounds = reseller_server_policy(reseller, server)
                    if reseller_mode == 'manual' and not reseller_inbounds:
                        raise RuntimeError('Manual reseller inbound mode has no selected inbound. Edit the reseller and select at least one inbound.')
                    reset_info = await xui_service.renew_reseller_client_any(
                        server,
                        identifiers,
                        volume,
                        expire_days,
                        inbound_mode=reseller_mode,
                        inbound_ids=reseller_inbounds,
                    )
                    selected_group=reseller_server_group(reseller,server)
                    if selected_group or 'group_name' in (reseller.inbound_policies or {}).get(str(server.id),{}):
                        await xui_service.apply_reseller_group(server,reset_info.get('panel_email') or svc.xui_email or svc.client_username,selected_group)
                    # If the client was found by UUID/subId/link, keep the local
                    # database aligned with the real email stored in the panel.
                    panel_email = (reset_info or {}).get('panel_email')
                    found_after = (reset_info or {}).get('found') or {}
                    if panel_email:
                        svc.xui_email = panel_email
                        if not svc.client_username:
                            svc.client_username = panel_email
                    client_after = (found_after or {}).get('client') or {}
                    renewed_inbound_ids = normalize_inbound_ids(
                        ((reset_info or {}).get('result') or {}).get('inbound_ids')
                        or (found_after or {}).get('inbound_ids')
                    )
                    if renewed_inbound_ids:
                        svc.inbound_ids = renewed_inbound_ids
                    sub_after = client_after.get('subId') or client_after.get('sub_id')
                    if sub_after:
                        svc.sub_link = XuiService().build_subscription_link(server, str(sub_after), svc.xui_email or svc.client_username)
                    # Read the panel counter after renewal.  If resetTraffic did
                    # not really zero the remote counter, this value becomes the
                    # baseline and will not be counted as new-cycle usage.
                    try:
                        after = found_after or await XuiService().find_client_by_identifiers(server, svc.xui_email, svc.client_username, svc.xui_uuid, svc.sub_link)
                        tr = (after or {}).get('traffic') or {}
                        renew_baseline_bytes = int((tr.get('up', 0) or 0) + (tr.get('down', 0) or 0))
                    except Exception:
                        renew_baseline_bytes = old_used_bytes
                elif server.server_type == 'mikrotik':
                    renew_result = await MikroTikService().renew_user(
                        server,
                        svc.xui_email or svc.client_username,
                        volume_gb=volume,
                        expire_days=expire_days,
                        previous_used_bytes=old_used_bytes,
                    )
                    renew_baseline_bytes = int(renew_result.get('_traffic_baseline_bytes') or 0)
                elif server.server_type in {'pasarguard','nx', 'rebecca'}:
                    _,group_ids=await resolve_reseller_build_target(session,reseller,server.id)
                    if not group_ids:raise RuntimeError('No valid PasarGuard group is configured for this reseller.')
                    _Plan = type('PasarGuardResellerRenewPlan', (), {
                        'volume_gb': volume, 'duration_days': expire_days, 'inbound_ids': group_ids, 'hwid_limit': 0,'enforce_group_ids':reseller_server_policy(reseller,server)[0]=='manual',
                    })
                    renewed = await PasarGuardService().renew_user_on_plan(
                        server, _Plan, svc.xui_email or svc.client_username,
                    )
                    if renewed.get('subscription_url') or renewed.get('sub_link'):
                        svc.sub_link = renewed.get('subscription_url') or renewed.get('sub_link')
                    svc.inbound_ids=list(renewed.get('inbound_ids') or group_ids)
                    if renewed.get('uuid'):svc.xui_uuid=str(renewed['uuid'])
                    renew_baseline_bytes = int(renewed.get('_traffic_baseline_bytes') or 0)
            except Exception as e:
                await session.rollback()
                await _record_reseller_failure_activity(
                    reseller_id=reseller_id_value,
                    service_id=sid,
                    server_id=server_id_value,
                    action='renew_failed',
                    event_key=f'renew_failed:{sid}:{operation_id}:{datetime.utcnow().strftime("%Y%m%d%H%M%S%f")}',
                    username=username_value,
                    requested_volume_bytes=new_bytes,
                    previous_volume_bytes=old_reserved_bytes,
                    duration_days=expire_days,
                    expires_at=expires_at,
                    quota_before_bytes=quota_before_bytes,
                    error=e,
                    extra_meta={
                        'operation_id': operation_id,
                        'failure_stage': 'panel_renew',
                        'old_used_bytes': old_used_bytes,
                        'old_unused_bytes': old_unused_bytes,
                        'old_expires_at': old_expires_at.isoformat() if old_expires_at else None,
                        'requested_deduction_bytes': new_bytes,
                    },
                )
                await handle_user_facing_error(message, e, context='Reseller renew user on panel failed', reply_markup=reseller_back_kb(f'reseller:user:{sid}'))
                return
            svc.total_bytes = new_bytes
            svc.used_bytes = 0
            begin_reseller_cycle(svc, 0 if is_payg(reseller) else new_bytes)
            svc.traffic_baseline_bytes = int(max(renew_baseline_bytes, 0))
            svc.expires_at = expires_at
            svc.is_active = True
            svc.disabled_at = None
            svc.disabled_reason = None
            svc.disabled_notify_count = 0
            svc.disabled_last_notified_at = None
            svc.notify_1gb_sent = False
            svc.notify_100mb_sent = False
            svc.notify_24h_sent = False
            svc.notify_2h_sent = False
            svc.notify_20m_sent = False
            username = svc.client_username or svc.xui_email or '-'
            activity_at = datetime.utcnow()
            # Renewal first settles the old cycle (unused return), then reserves
            # the new cycle.  Snapshot only after both steps and after the service
            # row contains the new allocation, otherwise the List can show 0 GB
            # or a stale pre-renew value.
            await reconcile_reseller_accounting(session, reseller)
            await session.flush()
            quota_after_bytes = int(remaining_bytes(reseller))
            session.add(ResellerServiceActivity(
                reseller_id=reseller.id,
                service_id=svc.id,
                server_id=svc.server_id,
                action='renew',
                event_key=renew_event_key,
                username=username,
                volume_bytes=new_bytes,
                previous_volume_bytes=old_reserved_bytes,
                duration_days=expire_days,
                expires_at=expires_at,
                meta={
                    'source': 'reseller_bot',
                    'status': 'success',
                    'operation_id': operation_id,
                    'old_used_bytes': old_used_bytes,
                    'old_unused_bytes': old_unused_bytes,
                    'released_bytes': int(released_bytes or 0),
                    'deducted_bytes': new_bytes,
                    'added_bytes': 0,
                    'quota_before_bytes': quota_before_bytes,
                    'quota_after_bytes': quota_after_bytes,
                    'quota_remaining_after_bytes': quota_after_bytes,
                    'quota_delta_bytes': quota_after_bytes - quota_before_bytes,
                    'quota_snapshot_version': 2,
                    'old_expires_at': old_expires_at.isoformat() if old_expires_at else None,
                },
                created_at=activity_at,
            ))
            remaining_quota = quota_after_bytes
            await session.commit()
    finally:
        pass
    await state.clear()
    try:
        await message.delete()
    except Exception:
        pass
    await ui_message(
        message,
        '✅ یوزر نمایندگی با موفقیت تمدید شد.\n\n'
        f'👤 یوزر: {username}\n'
        f'💾 حجم دوره جدید: {volume:g} گیگ\n'
        f'📅 تاریخ انقضا: {fa_date(expires_at)}\n'
        f'↩️ حجم مصرف‌نشده برگشتی از دوره قبلی: {bytes_to_gb(released_bytes):g} گیگ\n'
        f'📦 باقی‌مانده سهمیه نماینده: {bytes_to_gb(remaining_quota):g} گیگ\n'
        '♻️ ترافیک مصرفی دوره جدید ریست شد.\n'
        '📉 حجم تمدید جدید از سهمیه قابل فروش نماینده کم شد.\n'
        '🟢 وضعیت: فعال\n\n'
        'برای برگشت به صفحه اول، دکمه شروع مجدد ربات را بزنید.',
        reply_markup=config_restart_keyboard(success_home_keyboard()),
    )

@router.callback_query(F.data.startswith('reseller:delete:'))
async def reseller_delete_user_ask(callback: CallbackQuery):
    sid = int(callback.data.split(':')[-1])
    kb=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✅ تایید حذف کانفیگ', callback_data=f'reseller:delete_confirm:{sid}')],
        [back_button(f'reseller:user:{sid}')],
    ])
    await edit_or_answer(callback, '⚠️ این کانفیگ از پنل و ربات حذف می‌شود. مطمئن هستید؟', reply_markup=kb); await callback.answer()

@router.callback_query(F.data.startswith('reseller:delete_confirm:'))
async def reseller_delete_user(callback: CallbackQuery):
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        svc = await session.get(ClientService, sid)
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True); return
        await lock_reseller_accounting(session, reseller.id)
        reseller = await session.get(ResellerAccount, reseller.id, populate_existing=True)
        svc = await session.get(ClientService, sid, with_for_update=True, populate_existing=True)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True); return
        server = await session.get(Server, svc.server_id)
        try:
            final_usage_verified = (await sync_reseller_service_panel_snapshot(session, svc, strict_server=True)) is True
        except Exception:
            final_usage_verified = False
        name = svc.client_username or svc.xui_email or '-'
        email = svc.xui_email or svc.client_username or '-'
        total_gb = bytes_to_gb(svc.total_bytes)
        used_gb = bytes_to_gb(svc.used_bytes)
        expire_text = fa_date(svc.expires_at, empty='-') if svc.expires_at else '-'
        deletion_snapshot = await build_service_deletion_snapshot(
            session,
            svc,
            server=server,
            owner=user,
            actor=callback.from_user,
            source='reseller_manual',
            reason='reseller_delete',
        )
        deletion_task_id = None
        panel_already_missing = False
        panel_delete_queued = False
        if server and server.server_type == 'xui':
            try:
                await XuiService().delete_client(server, svc.xui_email, svc.client_username, svc.xui_uuid, svc.sub_link)
            except Exception as e:
                msg_l = str(e).lower()
                if 'not found' in msg_l or 'not exist' in msg_l or 'not exists' in msg_l or 'record not found' in msg_l:
                    panel_already_missing = True
                else:
                    panel_delete_queued = True
        elif server and server.server_type in {'pasarguard','nx', 'rebecca'}:
            try:
                await PasarGuardService().delete_user(server, svc.xui_email or svc.client_username)
            except Exception as e:
                msg_l = str(e).lower()
                if '404' in msg_l or 'not found' in msg_l or 'not exist' in msg_l or 'not exists' in msg_l or 'record not found' in msg_l:
                    panel_already_missing = True
                else:
                    panel_delete_queued = True
        elif server and server.server_type in ('mikrotik', 'openvpn', 'l2tp'):
            try:
                await MikroTikService().delete_user(server, svc.xui_email or svc.client_username)
            except Exception as e:
                msg_l = str(e).lower()
                # If the client was already manually removed from 3x-ui, allow
                # local cleanup. Other panel errors must stop the local delete
                # so the bot and panel never get out of sync.
                if 'not found' in msg_l or 'not exist' in msg_l or 'not exists' in msg_l or 'record not found' in msg_l:
                    panel_already_missing = True
                else:
                    panel_delete_queued = True
        await reconcile_reseller_accounting(session,reseller)
        deletion_quota_before=int(remaining_bytes(reseller))
        deletion_volume=int(svc.total_bytes or 0)
        deletion_used=int(svc.used_bytes or 0)
        # Refund only after deletion is confirmed and the final read was valid.
        # Hold the allocation when the panel is unavailable; a queued worker
        # can settle after a fresh sample, or leave a manual review trail.
        refund = 0
        refund_state = 'pending' if panel_delete_queued else 'review'
        if not panel_delete_queued and final_usage_verified:
            refund = await refund_unused_volume(session, svc, reseller, refresh=False)
            refund_state = 'settled'
        deletion_snapshot['reseller_refund_state'] = refund_state
        deletion_snapshot['reseller_refunded_bytes'] = refund
        if panel_delete_queued:
            deletion_task = await enqueue_service_deletion(
                session,
                svc,
                now=datetime.utcnow(),
                reason='reseller_delete',
                deletion_snapshot=deletion_snapshot,
                reseller_volume_released=True,
            )
            deletion_task_id = deletion_task.id
        else:
            panel_status = (
                'already_missing' if panel_already_missing else
                'deleted' if server and server.server_type in ('xui', 'pasarguard', 'nx', 'rebecca', 'mikrotik', 'openvpn', 'l2tp') else
                'local_deleted'
            )
            deletion_task = await record_completed_service_deletion(
                session,
                svc,
                now=datetime.utcnow(),
                reason='reseller_delete',
                deletion_snapshot=deletion_snapshot,
                panel_status=panel_status,
            )
            deletion_task_id = deletion_task.id
            # Soft-delete and keep identifiers as tombstone for safe future cleanup.
            svc.is_active = False
            old_name = (svc.client_username or svc.xui_email or 'client')
            svc.client_username = f'deleted_{svc.id}_{old_name}'[:150]
        session.add(ResellerServiceActivity(
            reseller_id=reseller.id,service_id=svc.id,server_id=svc.server_id,
            action='delete',event_key=f'delete:{svc.id}',username=name,
            volume_bytes=deletion_volume,previous_volume_bytes=deletion_volume,expires_at=svc.expires_at,
            meta={'source':'reseller_manual','status':'success','released_bytes':int(refund or 0),
                  'old_used_bytes':deletion_used,'old_unused_bytes':max(deletion_volume-deletion_used,0),
                  'quota_before_bytes':deletion_quota_before,'quota_after_bytes':int(remaining_bytes(reseller)),
                  'quota_remaining_after_bytes':int(remaining_bytes(reseller)),
                  'quota_delta_bytes':int(refund or 0),'quota_snapshot_version':2,
                  'panel_cleanup_pending':bool(panel_delete_queued),'refund_state':refund_state},
        ))
        await session.commit()
    await notify_service_deletion_task_admin(
        callback.message.bot,
        task_id=deletion_task_id,
        limit=1,
    )
    result_title = (
        '🕓 سرویس از ربات حذف شد و پاک‌سازی پنل در صف تلاش مجدد قرار گرفت'
        if panel_delete_queued else
        '✅ سرویس شما با موفقیت حذف شد'
    )
    msg = (
        result_title + '\n\n'
        '🗑 سرویس شما با مشخصات زیر حذف شد:\n'
        '━━━━━━━━━━━━━━━━\n'
        f'👤 نام کانفیگ: {name}\n'
        f'🆔 ایمیل/یوزرنیم پنل: {email}\n'
        f'💾 حجم کل: {total_gb:.2f} گیگ\n'
        f'📊 مصرف‌شده: {used_gb:.2f} گیگ\n'
        f'⏳ تاریخ انقضا: {expire_text}\n\n'
        f'↩️ حجم مصرف‌نشده برگشتی به سهمیه نماینده: {bytes_to_gb(refund):g} گیگ'
        + ('\n🔁 حذف از پنل پس از برقراری اتصال خودکار انجام می‌شود.' if panel_delete_queued else '')
        + ('\n⚠️ بازگشت حجم تا تأیید مصرف و حذف روی پنل، معلق است؛ مدیر می‌تواند گزارش را بررسی کند.' if refund_state != 'settled' else '')
    )
    await edit_or_answer(
        callback,
        msg,
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:users')]])
    )
    if panel_delete_queued:
        await callback.answer('از ربات حذف شد؛ پاک‌سازی پنل در صف قرار گرفت')
    elif panel_already_missing:
        await callback.answer('کانفیگ داخل پنل نبود؛ از ربات حذف شد')
    else:
        await callback.answer('✅ سرویس حذف شد')

@router.callback_query(F.data.startswith('reseller:revoke:'))
async def reseller_revoke(callback: CallbackQuery):
    sid = int(callback.data.split(':')[-1])

    # Rotate subscription/UUID, then send the renewed config with the same
    # beautiful delivery card used by normal purchases.  Do not send the old
    # plain QR/text block here.
    async with SessionLocal() as session:
        svc = await session.get(ClientService, sid)
        user, reseller = await get_user_reseller(session, callback.from_user.id)
        if not reseller_owns_visible_service(svc, reseller):
            await callback.answer('یوزر پیدا نشد.', show_alert=True)
            return

        if is_payg(reseller) and int(reseller.wallet_balance_irt or 0) <= 0:
            await callback.answer('ابتدا کیف پول نمایندگی را شارژ کنید.', show_alert=True); return
        server = await session.get(Server, svc.server_id)
        if not server:
            await edit_or_answer(callback, '❌ سرور این کانفیگ پیدا نشد.', reply_markup=reseller_back_kb('reseller:users'))
            await callback.answer()
            return

        try:
            if server.server_type == 'mikrotik':
                new = await MikroTikService().rotate_password(server, svc.xui_email or svc.client_username)
                svc.xui_uuid = str(new.get('password') or svc.xui_uuid or '')
                svc.sub_link = None
            else:
                if server.server_type in {'pasarguard','nx', 'rebecca'}:
                    new = await PasarGuardService().revoke_subscription(server, svc.xui_email or svc.client_username)
                else:
                    new = await XuiService().revoke_and_new_link(server, svc.xui_email or svc.client_username)
                svc.xui_uuid = (str(new.get('uuid')) if isinstance(new, dict) and new.get('uuid') is not None else None)
                svc.sub_link = new.get('sub_link')
            await session.commit()
            await session.refresh(svc)
        except Exception as e:
            await session.rollback()
            await handle_user_facing_error(callback, e, context='Reseller revoke/regenerate service link failed', reply_markup=reseller_back_kb(f'reseller:user:{sid}'))
            await callback.answer()
            return

        # Snapshot values before leaving the async SQLAlchemy session to avoid
        # lazy-load/MissingGreenlet issues and to keep the outgoing card stable.
        username = svc.client_username or svc.xui_email or '-'
        link = svc.sub_link
        volume_gb = bytes_to_gb(svc.total_bytes or svc.reseller_reserved_bytes or 0)
        if svc.created_at and svc.expires_at:
            try:
                duration_days = max((svc.expires_at.date() - svc.created_at.date()).days, 0)
            except Exception:
                duration_days = 0
        elif svc.expires_at:
            try:
                duration_days = max((svc.expires_at.date() - datetime.utcnow().date()).days, 0)
            except Exception:
                duration_days = 0
        else:
            duration_days = 0
        plan_title = f'نمایندگی | {volume_gb:g} گیگ | {duration_days} روز'

    caption = build_service_caption(
        username=username,
        title=plan_title,
        volume_gb=volume_gb,
        duration_days=duration_days,
        sub_link=link,
        is_test=False,
        server_type=server.server_type if 'server' in locals() and server else 'xui',
        password=svc.xui_uuid if 'svc' in locals() and svc else None,
    )

    # Send the renewed config EXACTLY like the normal public purchase flow:
    # same QR card, same caption builder, and no extra inline buttons under the
    # service card.  Navigation stays in the original message.
    try:
        await send_service_card(
            callback.message.bot,
            callback.from_user.id,
            username,
            plan_title,
            volume_gb,
            duration_days,
            link,
            is_test=False,
            service_id=sid,
            server_type=server.server_type if 'server' in locals() and server else 'xui',
            password=svc.xui_uuid if 'svc' in locals() and svc else None,
        )
        await edit_or_answer(
            callback,
            ('✅ کلید اشتراک در Rebecca تغییر کرد و لینک اعلام‌شده توسط پنل ارسال شد.'
             if server.server_type == 'rebecca' else '✅ لینک قبلی باطل شد و لینک جدید دقیقاً مثل خرید عمومی برای شما ارسال شد.'),
            reply_markup=reseller_home_kb(),
        )
        await callback.answer('✅ لینک جدید ارسال شد')
    except Exception:
        # Fallback keeps the same purchase-style text if QR generation/sending fails.
        # Never send a fallback caption containing the raw subscription on
        # Happ-only servers after a Telegram QR delivery failure.
        await edit_or_answer(callback, caption, parse_mode='HTML', reply_markup=config_restart_keyboard(reseller_home_kb()))
        await callback.answer('✅ لینک جدید ساخته شد')

@router.callback_query(F.data.startswith('reseller:help:'))
async def reseller_help(callback: CallbackQuery):
    await edit_or_answer(callback, '📖 راهنمای اتصال\n\n⚠️ فقط و فقط برنامه Happ مورد تایید ما هستش. اگر از برنامه دیگری استفاده می‌کنید، هرچه زودتر از App Store یا Google Play نصبش کنید.\n\nدر غیر این صورت، وصل نشدن سرورها مسئولیتش با خود شماست و در پشتیبانی خدماتی ارائه نمی‌شود.\n\n✅ مراحل اضافه کردن در Happ:\n1) برنامه Happ را باز کنید.\n2) روی + بزنید.\n3) Import / Subscription را انتخاب کنید.\n4) لینک ساب را وارد و ذخیره کنید.\n\n♻️ هر ۱۲ ساعت برای بروزرسانی، داخل Happ روی Subscription همان سرویس بزنید و Update / Refresh Subscription را انتخاب کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('reseller:users')]])); await callback.answer()
