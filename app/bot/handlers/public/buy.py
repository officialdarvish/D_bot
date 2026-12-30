from app.bot.ui_navigation import receipt_message
from app.bot.ui_navigation import terminal_delivery
from datetime import datetime, timedelta
import asyncio
import random, string, re, secrets
from aiogram import Router, F
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.exceptions import TelegramBadRequest
from sqlalchemy import select, or_, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from app.core.config import settings
from app.database.session import SessionLocal
from app.database.models import User, Server, ServerCategory, Plan, PaymentCard, Order, ClientService, Setting, ServiceUsernameCounter
from app.bot.states.public_states import BuyFlow, QueryClient, DiscountInput
from app.bot.states.admin_states import OrderReceiptReject
from app.services.xui_service import XuiService
from app.xui.client import SanaeiNodeApplyUnconfirmed
from app.services.mikrotik_service import MikroTikService
from app.services.pasarguard_service import PasarGuardService, PasarGuardUsernameConflict, pasarguard_username_error, PASARGUARD_USERNAME_TAKEN_ERROR
from app.services.service_type_catalog import (
    infer_service_provider, normalize_service_provider, public_service_type_provider, normalize_service_type_mode, service_type_provider_key, provider_members_for_service_type,
)
from app.services.nowpayments_service import NowPaymentsService
from app.bot.payment_audit import notify_paid_order, date_label
from app.bot.keyboards.common import CB_BUY, CB_QUERY, back_button, back_main_inline, main_menu_inline, report_home_inline, rules_keyboard
from app.database.defaults import get_setting_value, WELCOME_TEXT_DEFAULT, RULES_TEXT_DEFAULT
from app.bot.utils import send_single_message, edit_or_answer, ui_message, ui_callback_message, ui_page
from app.bot.error_reporting import handle_user_facing_error, report_bot_error
from app.bot.service_presenter import send_service_info as send_service_card
from app.bot.renewal_delivery import send_renewal_confirmation
from app.services.referral_service import apply_purchase_commission, notify_commissions
from app.services.order_work import queued, needs_review, reserve_checkout, delivery_evidence
from app.core.security import encrypt_text
from app.services.renewal_scope import renewal_plan_allowed
from app.services.discount_service import apply_discount_amount, mark_discount_used, order_discount_usage_source, release_order_discount_usage
from app.services.plan_order import saved_category_order, saved_plan_order, sort_by_saved_order, sort_categories_by_saved_order
from app.services.catalog_settings import category_service_bindings, categories_for_service, service_badges
from app.services.category_visibility import category_name_key, category_button_label, sellable_category_groups, eligible_category_ids_for_servers, category_group_rows, category_is_enabled, public_provider_servers
from app.services.live_pricing import LivePricingError, plan_price_label, quote_plan, quote_from_meta, quote_lines
from app.utils.jalali import fa_date

router = Router()

async def safe_callback_answer(callback: CallbackQuery, text: str | None = None, *, show_alert: bool = False) -> None:
    """Answer callback queries without crashing on old Telegram callback IDs."""
    try:
        if text is None:
            await callback.answer()
        else:
            await callback.answer(text, show_alert=show_alert)
    except TelegramBadRequest as exc:
        msg = str(exc).lower()
        if 'query is too old' in msg or 'query id is invalid' in msg or 'response timeout expired' in msg:
            return
        raise
    except Exception:
        return


def receipt_received_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')]
    ])

RECEIPT_RECEIVED_TEXT = (
    '✅ رسید با موفقیت دریافت شد.\n\n'
    'لطفاً منتظر بمانید تا مسئول فروش رسید شما را بررسی و تایید کند.\n'
    'بعد از تایید، نتیجه از همین ربات برای شما ارسال می‌شود.'
)


SERVICE_SUCCESS_CREATED_TEXT = (
    '✅ سرویس شما با موفقیت ساخته و ارسال شد.\n\n'
    '👤 نام اختصاصی: {username}\n\n'
    'برای برگشت به صفحه اول، دکمه شروع مجدد ربات را بزنید.'
)

SERVICE_SUCCESS_CREATED_NO_USERNAME_TEXT = (
    '✅ سرویس شما با موفقیت ساخته و ارسال شد.\n\n'
    'برای برگشت به صفحه اول، دکمه شروع مجدد ربات را بزنید.'
)

SERVICE_SUCCESS_RENEWED_TEXT = (
    '✅ سرویس شما با موفقیت تمدید شد.\n\n'
    '👤 نام اختصاصی: {username}\n\n'
    'برای برگشت به صفحه اول، دکمه شروع مجدد ربات را بزنید.'
)

SERVICE_SUCCESS_RENEWED_NO_USERNAME_TEXT = (
    '✅ سرویس شما با موفقیت تمدید شد.\n\n'
    'برای برگشت به صفحه اول، دکمه شروع مجدد ربات را بزنید.'
)

SERVICE_BUILDING_TEXT = (
    '⏳ یوزر شما در حال ساخت و ارسال است. لطفاً منتظر بمانید.\n\n'
    '👤 نام اختصاصی: {username}\n'
    '📦 پلن: {plan_title}\n'
    '💾 حجم: {volume_gb} گیگ\n'
    '⏳ مدت: {duration_days} روز\n'
    '🔄 وضعیت: در حال {action}...'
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


def approved_only_keyboard(text: str = '✅ تایید شد', *, order_id: int | None = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data=f'noop:closed:order:{order_id}' if order_id else 'noop')]
    ])

def processing_only_keyboard(text: str = '⏳ در حال ساخت سرویس...') -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=text, callback_data='noop')]
    ])

def sanaei_review_keyboard(order_id: int) -> InlineKeyboardMarkup:
    # First open the review instructions; the separate confirmation cannot be
    # reached by an old ordinary receipt approval button.
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text='🔎 بازبینی و تأیید دستی سنایی', callback_data=f'order:node_review:{order_id}')
    ]])


def failed_retry_keyboard(order_id: int, *, is_renewal: bool = False) -> InlineKeyboardMarkup:
    retry_text = '🔁 تلاش مجدد تمدید' if is_renewal else '🔁 تلاش مجدد خرید جدید'
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=retry_text, callback_data=f'order:approve:{order_id}')],
        [InlineKeyboardButton(text='❌ رد رسید', callback_data=f'order:reject:{order_id}')],
    ])

@receipt_message
async def replace_admin_receipt_buttons(callback: CallbackQuery, text: str = '✅ تایید شد') -> None:
    try:
        await callback.message.edit_reply_markup(reply_markup=approved_only_keyboard(text))
    except Exception:
        pass

@receipt_message
async def edit_admin_receipt_keyboard(bot, chat_id: int | None, message_id: int | None, reply_markup: InlineKeyboardMarkup) -> None:
    if not bot or chat_id is None or message_id is None:
        return
    try:
        await bot.edit_message_reply_markup(chat_id=chat_id, message_id=message_id, reply_markup=reply_markup)
    except Exception:
        pass

@receipt_message
async def send_admin_notice(bot, chat_id: int | None, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    if not bot or chat_id is None:
        return
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
    except Exception:
        pass

async def send_buyer_notice(bot, chat_id: int | None, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    if not bot or chat_id is None:
        return
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
    except Exception:
        pass



def _positive_telegram_id(value) -> int | None:
    try:
        parsed = int(value or 0)
    except Exception:
        return None
    return parsed if parsed > 0 else None


def order_receipt_reviewer_id(order: Order | None) -> int | None:
    return _positive_telegram_id(getattr(order, 'receipt_reviewer_telegram_id', None)) if order else None


def can_review_order(telegram_id: int, order: Order | None) -> bool:
    # Main admins can always intervene; otherwise only the vendor snapshotted
    # on this order can approve or reject the receipt.
    try:
        actor = int(telegram_id)
    except Exception:
        return False
    admin_ids = {_positive_telegram_id(value) for value in (settings.admin_ids or [])}
    if actor in admin_ids:
        return True
    return bool(order and order_receipt_reviewer_id(order) == actor)


def order_receipt_targets(order: Order | None) -> list[int]:
    reviewer = order_receipt_reviewer_id(order)
    if reviewer:
        return [reviewer]
    return [int(x) for x in (settings.admin_ids or []) if _positive_telegram_id(x)]


def success_home_keyboard() -> InlineKeyboardMarkup:
    # Success/audit messages are persistent: Home removes only the button and
    # opens a fresh main menu, leaving the success text in chat.
    return report_home_inline()


@terminal_delivery
async def send_service_success_notice(bot, chat_id: int | None, *, username: str | None = None, action: str = 'ساخته و ارسال') -> None:
    if action == 'renew':
        template = SERVICE_SUCCESS_RENEWED_TEXT if username else SERVICE_SUCCESS_RENEWED_NO_USERNAME_TEXT
    else:
        template = SERVICE_SUCCESS_CREATED_TEXT if username else SERVICE_SUCCESS_CREATED_NO_USERNAME_TEXT
    text = template.format(username=username or '-')
    await send_buyer_notice(bot, chat_id, text, reply_markup=success_home_keyboard())


def service_building_text(username: str, plan_title: str, volume_gb, duration_days, *, action: str = 'ساخت و ارسال') -> str:
    try:
        volume_label = f'{float(volume_gb):g}'
    except Exception:
        volume_label = str(volume_gb or '-')
    return SERVICE_BUILDING_TEXT.format(
        username=username or '-',
        plan_title=plan_title or '-',
        volume_gb=volume_label,
        duration_days=duration_days,
        action=action,
    )


def rnd_suffix(): return ''.join(random.choices(string.ascii_lowercase + string.digits, k=4))
def extract_key(text: str) -> str:
    text=text.strip()
    m=re.search(r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}', text)
    if m: return m.group(0)
    return text.rstrip('/').split('/')[-1].split('?')[0].split('#')[0]

def valid_mikrotik_password(text: str) -> bool:
    value = text or ''
    return bool(value) and not any(ch.isspace() for ch in value)

MIKROTIK_PASSWORD_PROMPT = (
    '🔐 لطفاً پسورد سرویس را ارسال کنید.\n'
    'پسورد می‌تواند حتی یک کاراکتر باشد؛ فقط نباید فاصله یا کاراکتر سفید داشته باشد.'
)

MIKROTIK_USERNAME_PROMPT = ('لطفاً یک اسم کانفیگ انتخاب کنید.\n\n'
     'راهنمایی :\n'
     'حروف بزرگ و کوچیک انگلیسی همراه با عدد\n\n'
     'Testnemone1\n'
     'name1')

SERVICE_USERNAME_RE = re.compile(r'[A-Za-z0-9_]{1,32}')

USERNAME_FORMAT_ERROR_TEXT = '❌ یوزرنیم معتبر نیست. لطفاً فقط حروف انگلیسی، عدد یا آندرلاین ارسال کنید.'

USERNAME_TAKEN_TEXT = '❌ این یوزرنیم قبلاً ثبت شده است.'


def normalize_service_username(text: str | None) -> str:
    return (text or '').strip()


def valid_service_username(username: str) -> bool:
    return bool(SERVICE_USERNAME_RE.fullmatch(username or ''))


async def service_username_exists(session, server, username: str) -> bool:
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
            raise RuntimeError('Could not verify username on Sanaei panel; please retry after the connection recovers.') from exc
    if server.server_type == 'mikrotik':
        try:
            return bool(await MikroTikService().get_user(server, username))
        except Exception as exc:
            raise RuntimeError('Could not verify username on OpenVPN/MikroTik panel; please retry.') from exc
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        try:
            return bool(await PasarGuardService().get_user(server, username))
        except Exception as exc:
            raise RuntimeError('Could not verify username on PasarGuard panel; please retry.') from exc
    return False




async def _next_duplicate_username_number() -> int:
    """Allocate a global six-digit suffix for duplicated custom usernames.

    The allocation runs in a separate committed transaction, so a suffix is never
    reused after a timeout or a provisioning rollback. PostgreSQL and SQLite use
    atomic UPSERT operations, making this safe across concurrent bot workers.
    """
    async with SessionLocal() as counter_session:
        dialect_name = counter_session.get_bind().dialect.name
        if dialect_name == 'postgresql':
            stmt = (
                pg_insert(ServiceUsernameCounter)
                .values(id=1, next_number=2)
                .on_conflict_do_update(
                    index_elements=[ServiceUsernameCounter.id],
                    set_={'next_number': ServiceUsernameCounter.next_number + 1},
                )
                .returning(ServiceUsernameCounter.next_number - 1)
            )
            allocated = int((await counter_session.execute(stmt)).scalar_one())
        elif dialect_name == 'sqlite':
            stmt = (
                sqlite_insert(ServiceUsernameCounter)
                .values(id=1, next_number=2)
                .on_conflict_do_update(
                    index_elements=[ServiceUsernameCounter.id],
                    set_={'next_number': ServiceUsernameCounter.next_number + 1},
                )
                .returning(ServiceUsernameCounter.next_number - 1)
            )
            allocated = int((await counter_session.execute(stmt)).scalar_one())
        else:
            counter = await counter_session.get(ServiceUsernameCounter, 1, with_for_update=True)
            if counter is None:
                allocated = 1
                counter_session.add(ServiceUsernameCounter(id=1, next_number=2))
            else:
                allocated = max(int(counter.next_number or 1), 1)
                counter.next_number = allocated + 1
        await counter_session.commit()
        return allocated


async def resolve_service_username(session, server, requested: str, *, force_duplicate: bool = False) -> tuple[str, bool]:
    """Return the requested name or a deterministic six-digit alternative.

    Example: ``amir`` -> ``amir_000001`` when ``amir`` is already used. The base
    is truncated when needed so the final value always respects the 32-character
    username limit accepted by the bot and supported panels.
    """
    requested = normalize_service_username(requested)
    is_pasarguard = getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'}
    if is_pasarguard and len(requested) >= 3:
        error = pasarguard_username_error(requested)
        if error:raise ValueError(error)
    elif not valid_service_username(requested):
        raise ValueError(USERNAME_FORMAT_ERROR_TEXT)
    # Already-paid orders created by older versions may contain one/two-letter
    # names. Allocate a valid unique name without charging or creating twice.
    if getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'} and len(requested) < 3:
        force_duplicate = True
    if not force_duplicate and not await service_username_exists(session, server, requested):
        return requested, False

    base = requested[:25].rstrip('_.@-' if is_pasarguard else '_') or 'user'
    for _ in range(250):
        number = await _next_duplicate_username_number()
        candidate = f'{base}_{number:06d}'
        if not await service_username_exists(session, server, candidate):
            return candidate, True
    raise RuntimeError('Could not allocate a unique service username after 250 attempts')


async def get_service_username_error(session, server, username: str) -> str | None:
    is_pasarguard = getattr(server, 'server_type', None) in {'pasarguard','nx', 'rebecca'}
    if is_pasarguard:
        error = pasarguard_username_error(username)
        if error:return error
    elif not valid_service_username(username):
        return USERNAME_FORMAT_ERROR_TEXT
    if await service_username_exists(session, server, username):
        if is_pasarguard:return PASARGUARD_USERNAME_TAKEN_ERROR
        return '❌ این نام کلاینت قبلاً روی پنل ثبت شده است. لطفاً یک اسم دیگر انتخاب و ارسال کنید.'
    return None

async def ask_for_another_username(message: Message, reason_text: str) -> None:
    await ui_message(message, reason_text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]]))


def server_type_filter(kind: str):
    # Backward-compatible wrapper used by older callbacks. New service types use
    # an explicit provider mapping saved from Admin Web whenever available.
    return infer_service_provider(kind)

def wallet_field(server_type: str): return 'wallet_balance'

async def get_public_service_types(session) -> list[tuple[str, str, str]]:
    # Service Type is a user-facing label, while server_type is the real backend
    # provider. Older versions guessed the provider only from the label, which
    # made generic names route PasarGuard plans to X-UI and appear empty.
    rows = (await session.execute(
        select(Setting).where(Setting.key.like('service_type:custom:%'))
    )).scalars().all()
    provider_rows = (await session.execute(
        select(Setting).where(Setting.key.like('service_type_provider:%'))
    )).scalars().all()
    order_row = await session.get(Setting, 'service_type_order')
    settings_map = {str(r.key): str(r.value or '') for r in rows}
    provider_map = {str(r.key): str(r.value or '') for r in provider_rows}
    order = [x for x in ((order_row.value if order_row else '') or '').split('|') if x]
    rank = {k: i for i, k in enumerate(order)}
    service_rows = [r for r in rows if r.key.startswith('service_type:custom:') and not r.key.endswith(':active')]
    service_rows = sorted(service_rows, key=lambda r: (rank.get(r.key, 10_000), r.key))

    # Determine which providers actually have an active, public sellable plan.
    active_plans = (await session.execute(
        select(Plan).where(Plan.is_active == True, Plan.server_id.is_not(None))
    )).scalars().all()
    plan_server_ids = {int(p.server_id) for p in active_plans if getattr(p, 'server_id', None)}
    sellable_providers = set()
    if plan_server_ids:
        active_servers = (await session.execute(
            select(Server).where(Server.id.in_(plan_server_ids), Server.is_active == True)
        )).scalars().all()
        for server in active_servers:
            scope = ((server.meta or {}).get('scope') or 'public').lower()
            if scope in ('public', 'all'):
                provider = normalize_service_provider(server.server_type)
                if provider:
                    sellable_providers.add(provider)

    # A category can be published before its first plan is configured. Its
    # provider must stay selectable even when another provider is the only one
    # with sellable plans; otherwise the category would never be reachable.
    linked_categories = (await session.execute(
        select(ServerCategory).where(ServerCategory.is_active == True)
    )).scalars().all()
    linked_server_ids = {sid for category in linked_categories for sid in category_server_ids(category)}
    if linked_server_ids:
        linked_servers = (await session.execute(
            select(Server).where(Server.id.in_(linked_server_ids))
        )).scalars().all()
        for server in linked_servers:
            scope = str((server.meta or {}).get('scope') or 'public').lower()
            if scope in ('public', 'all'):
                provider = normalize_service_provider(server.server_type)
                if provider:
                    sellable_providers.add(provider)

    # A dedicated PasarGuard-only Service Type keeps separate menus by choice.
    # Otherwise a legacy V2Ray (formerly X-UI-only) menu may show both providers.
    has_dedicated_pasarguard_type = any(
        settings_map.get(f'{row.key}:active', '1') != '0' and (
            normalize_service_type_mode(provider_map.get(service_type_provider_key(row.key))) == 'pasarguard'
            or (not normalize_service_type_mode(provider_map.get(service_type_provider_key(row.key)))
                and infer_service_provider(f'{row.key} {row.value}') == 'pasarguard')
        )
        for row in service_rows
    )
    result = []
    seen = set()
    for row in service_rows:
        if settings_map.get(f'{row.key}:active', '1') == '0':
            continue
        label = (row.value or '').strip()
        if not label:
            continue
        slug = row.key.split(':')[-1].strip().lower()
        configured = provider_map.get(service_type_provider_key(row.key))
        stype = public_service_type_provider(
            slug=slug,
            label=label,
            configured=configured,
            available_providers=sellable_providers,
            has_dedicated_pasarguard_type=has_dedicated_pasarguard_type,
        )
        # The combined mode is eligible when either of its underlying public
        # providers has an active plan or linked category.
        eligible = provider_members_for_service_type(stype)
        explicit = bool(normalize_service_type_mode(configured))
        if sellable_providers and not eligible.intersection(sellable_providers) and explicit:
            continue
        kind = slug or stype
        if kind in seen:
            continue
        seen.add(kind)
        result.append((kind, label, stype))
    return result

async def get_service_type_ui(kind: str) -> tuple[bool, str]:
    if kind == 'v2ray':
        enabled = await get_setting_value('service_type_v2ray_enabled', '1')
        label = await get_setting_value('service_type_v2ray_label', 'V2Ray')
    else:
        enabled = await get_setting_value('service_type_openvpn_enabled', '1')
        label = await get_setting_value('service_type_openvpn_label', 'OpenVPN - L2TP')
    return enabled == '1', label


def category_server_ids(cat) -> list[int]:
    ids = []
    try:
        for sid in (getattr(cat, 'server_ids', None) or []):
            if int(sid) > 0 and int(sid) not in ids:
                ids.append(int(sid))
    except Exception:
        pass
    try:
        sid = int(getattr(cat, 'server_id', 0) or 0)
        if sid > 0 and sid not in ids:
            ids.append(sid)
    except Exception:
        pass
    return ids

def category_matches_servers(cat, server_ids: list[int]) -> bool:
    if not server_ids:
        return True
    linked = category_server_ids(cat)
    return bool(set(int(x) for x in server_ids) & set(linked))

def category_key(name: str) -> str:
    return category_name_key(name)

def category_group_callback(index: str | int) -> str:
    return f'buy:catgrp:{index}'

def gb(bytes_val): return bytes_val/1024**3 if bytes_val else 0

def format_gb(bytes_val: int | None, *, unlimited_when_zero: bool = False) -> str:
    value = int(bytes_val or 0)
    if unlimited_when_zero and value <= 0:
        return 'نامحدود'
    return f'{gb(value):.2f} گیگ'

def percent_bar(used: int, total: int, width: int = 14) -> str:
    if not total or total <= 0:
        return '▱' * width
    ratio = max(0, min(1, (used or 0) / total))
    filled = int(round(ratio * width))
    return '▰' * filled + '▱' * (width - filled)

def _remote_value(remote: dict | None, *keys: str):
    if not isinstance(remote, dict):
        return None
    for key in keys:
        if key in remote and remote.get(key) not in (None, ''):
            return remote.get(key)
    return None

def _int_or_zero(value) -> int:
    try:
        return max(int(float(value or 0)), 0)
    except Exception:
        return 0

def _remote_used_bytes(remote: dict | None) -> int:
    direct = _remote_value(
        remote,
        'used_bytes', 'bytes_used', 'used', 'usage_bytes', 'traffic_used_bytes',
        'used_traffic_bytes', 'total_used_bytes', 'consumed_bytes'
    )
    if direct is not None:
        return _int_or_zero(direct)
    up = _int_or_zero(_remote_value(remote, 'up', 'upload', 'upload_bytes', 'tx', 'tx_bytes'))
    down = _int_or_zero(_remote_value(remote, 'down', 'download', 'download_bytes', 'rx', 'rx_bytes'))
    return up + down

def _remote_total_bytes(remote: dict | None, fallback: int = 0) -> int:
    direct = _remote_value(
        remote,
        'volume_bytes', 'total_bytes', 'total', 'limit_bytes', 'data_limit_bytes',
        'quota_bytes', 'transfer_enable', 'totalGB'
    )
    value = _int_or_zero(direct)
    return value or int(fallback or 0)

def _remote_remaining_bytes(remote: dict | None, total: int, used: int) -> int | None:
    direct = _remote_value(
        remote,
        'remaining_bytes', 'remain_bytes', 'bytes_remaining', 'left_bytes',
        'unused_bytes', 'available_bytes', 'remaining'
    )
    if direct is not None:
        return _int_or_zero(direct)
    if total and total > 0:
        return max(total - used, 0)
    return None

def _usage_lines(total: int, used: int, remaining: int | None = None, *, prefix: str = '│ ') -> list[str]:
    remaining = max((total or 0) - (used or 0), 0) if remaining is None and total else remaining
    pct = int(((used or 0) / total) * 100) if total else 0
    remain_text = 'نامحدود' if not total else format_gb(remaining or 0)
    return [
        f'{prefix}💾 حجم کل: {format_gb(total, unlimited_when_zero=True)}',
        f'{prefix}📈 مصرف‌شده: {format_gb(used)}',
        f'{prefix}⏳ باقی‌مانده: {remain_text}',
        f'{prefix}📊 درصد مصرف: {percent_bar(used, total)} {pct}%',
    ]

def pretty_config_result(*, username: str, active: bool, plan_title: str = 'نامشخص', created_at: str = '-', expires_at: str = '-', total: int = 0, used: int = 0, uuid: str | None = None) -> str:
    remain = max((total or 0) - (used or 0), 0)
    pct = int(((used or 0) / total) * 100) if total else 0
    status_icon = '🟢' if active else '🔴'
    status_text = 'فعال' if active else 'غیرفعال'
    uuid_line = f'│ 🆔 UUID: {uuid}\n' if uuid else ''
    return (
        '✅ کانفیگ با مشخصات زیر پیدا شد\n'
        '╭━━━━━━━━━━━━━━━━━━━━╮\n'
        f'│ 🚀 نام کانفیگ: {username or "-"}\n'
        f'│ {status_icon} وضعیت: {status_text}\n'
        f'│ 📦 پلن انتخابی: {plan_title or "نامشخص"}\n'
        f'{uuid_line}'
        '╰━━━━━━━━━━━━━━━━━━━━╯\n\n'
        '📅 زمان‌بندی سرویس\n'
        f'├ 🛒 تاریخ خرید: {created_at or "-"}\n'
        f'╰ ⏳ تاریخ انقضا: {expires_at or "-"}\n\n'
        '📊 وضعیت مصرف\n'
        f'├ 💾 حجم کل: {format_gb(total, unlimited_when_zero=True)}\n'
        f'├ 📈 مصرف‌شده: {format_gb(used)}\n'
        f'├ ⏳ باقی‌مانده: {"نامحدود" if not total else format_gb(remain)}\n'
        f'╰ {percent_bar(used, total)} {pct}%'
    )


async def pick_available_username(session, server, base_username: str) -> str:
    """Compatibility wrapper for the sequential duplicate-name resolver."""
    resolved, _ = await resolve_service_username(session, server, base_username)
    return resolved

async def send_home(bot, chat_id:int, is_admin: bool=False):
    text = await get_setting_value('welcome_text', WELCOME_TEXT_DEFAULT)
    await send_single_message(bot, chat_id, text, reply_markup=await main_menu_inline(is_admin))

def is_admin_user(user_id: int) -> bool:
    return user_id in settings.admin_ids

def plan_price_text(plan, is_admin: bool = False) -> str:
    # Keep the plan button/title clean. HWID policy is shown in the plan/service
    # details instead of being appended to the visible plan title.
    if is_admin:
        return f'{plan.title} - رایگان برای مدیر'
    return f'{plan.title} - {plan_price_label(plan)}'


def _pricing_snapshot(data: dict, plan) :
    return quote_from_meta(data.get('pricing_quote') if isinstance(data, dict) else None, fallback_irt=int(getattr(plan, 'price_irt', 0) or 0))


def _payment_intro_text(data: dict, plan, *, prefix: str | None = None) -> str:
    quote = _pricing_snapshot(data, plan)
    intro = prefix or 'روش پرداخت را انتخاب کنید:'
    text = intro + '\n\n' + quote_lines(quote)
    discount_code = data.get('discount_code') if isinstance(data, dict) else None
    if discount_code:
        try:
            final_amount = int(data.get('final_amount'))
        except (TypeError, ValueError):
            final_amount = quote.amount_irt
        text += f'\n🏷 کد تخفیف: {discount_code}\n💵 مبلغ نهایی: {final_amount:,} تومان'
    text += '\n\nاگر کد تخفیف دارید، ابتدا روی «اعمال کد تخفیف» بزنید.'
    return text


async def _prepare_buy_quote(state: FSMContext, plan, *, force_refresh: bool = False):
    data = await state.get_data()
    existing = data.get('pricing_quote') if int(data.get('pricing_plan_id') or 0) == int(getattr(plan, 'id', 0) or 0) else None
    if existing and not force_refresh:
        return quote_from_meta(existing, fallback_irt=int(getattr(plan, 'price_irt', 0) or 0))
    quote = await quote_plan(plan, force_refresh=force_refresh)
    await state.update_data(pricing_plan_id=int(getattr(plan, 'id', 0) or 0), pricing_quote=quote.as_meta())
    return quote


def _order_pricing_meta(data: dict, plan, final_amount: int, discount_code: str | None = None) -> dict:
    quote = _pricing_snapshot(data, plan)
    meta = quote.as_meta()
    meta['final_amount_irt'] = int(final_amount or 0)
    if discount_code:
        meta['discount_code'] = str(discount_code)
    return meta


async def payment_state(state):
    data=await state.get_data()
    try:
        from app.services.darvish_bridge import config
        async with SessionLocal() as session:enabled=bool((await config(session)).get('enabled'))
    except Exception:enabled=False
    return {**data,'bridge_enabled':enabled}


def payment_methods_keyboard(data: dict, *, include_discount: bool = True) -> InlineKeyboardMarkup:
    rows = []
    if include_discount:
        rows.append([InlineKeyboardButton(text='🏷 اعمال کد تخفیف', callback_data='pay:discount')])
    rows.append([InlineKeyboardButton(text='کیف پول', callback_data='pay:wallet'), InlineKeyboardButton(text='کارت به کارت', callback_data='pay:card')])
    if data.get('bridge_enabled') and data.get('final_amount') != 0:rows.append([InlineKeyboardButton(text='🌉 Darvish Bridge',callback_data='pay:bridge')])
    plan_id = data.get('plan_id') or 0
    rows.append([back_button(f'buy:plan:{plan_id}')])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def show_buy_payment_methods_callback(callback: CallbackQuery, state: FSMContext, text: str | None = None, *, include_discount: bool = True) -> None:
    data = await state.get_data()
    async with SessionLocal() as session:
        plan = await session.get(Plan, int(data.get('plan_id') or 0))
    if not plan:
        await edit_or_answer(callback, 'این پلن دیگر در دسترس نیست.', reply_markup=back_main_inline())
        await safe_callback_answer(callback)
        return
    try:
        await _prepare_buy_quote(state, plan, force_refresh=False)
    except LivePricingError:
        await edit_or_answer(callback, '❌ دریافت نرخ لحظه‌ای والکس ناموفق بود. چند لحظه دیگر دوباره تلاش کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:plan:{plan.id}')]]))
        await safe_callback_answer(callback)
        return
    data = await state.get_data()
    await state.set_state(BuyFlow.payment_method)
    await edit_or_answer(
        callback,
        _payment_intro_text(data, plan, prefix=text),
        reply_markup=payment_methods_keyboard(await payment_state(state), include_discount=include_discount),
    )
    await safe_callback_answer(callback)

@router.callback_query(F.data == CB_BUY)
async def buy_start(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    async with SessionLocal() as session:
        service_types = await get_public_service_types(session)
        badges = await service_badges(session, service_types)
    rows = []
    for kind, label, stype in service_types:
        icon = badges[kind]['badge_emoji']
        rows.append([InlineKeyboardButton(text=f'{icon} {label}', callback_data=f'buy:type:{kind}')])
    if not rows:
        rows.append([InlineKeyboardButton(text='در حال حاضر هیچ نوع سرویسی فعال نیست', callback_data='noop')])
    rows.append([back_button('back:main')])
    kb=InlineKeyboardMarkup(inline_keyboard=rows)
    await edit_or_answer(callback, 'نوع سرویس را انتخاب کنید:', reply_markup=kb); await safe_callback_answer(callback)

@router.callback_query(F.data.startswith('buy:type:'))
async def buy_type(callback: CallbackQuery, state: FSMContext):
    kind=callback.data.split(':')[-1]
    async with SessionLocal() as session:
        service_types = await get_public_service_types(session)
        matched = next((row for row in service_types if row[0] == kind), None)
        stype = matched[2] if matched else server_type_filter(kind)
        all_servers=(await session.execute(select(Server))).scalars().all()
        # The category menu belongs to a *provider*, not just currently online
        # servers. Preserve public categories if their server is temporarily
        # disabled, but never use those servers for actual purchases.
        catalog_servers = public_provider_servers(all_servers, stype, active_only=False)
        servers = public_provider_servers(catalog_servers, stype, active_only=True)
        server_ids=[srv.id for srv in servers]
        catalog_server_ids=[srv.id for srv in catalog_servers]
        groups = []
        if catalog_server_ids:
            # A new category linked to an active public server must be visible
            # immediately, even before the admin creates its first plan.
            # Legacy categories with an active plan but a stale server link must
            # also remain visible. Actual purchases still require an active plan.
            sellable_plans = (await session.execute(
                select(Plan).where(
                    Plan.is_active == True,
                    Plan.server_id.in_(server_ids),
                    Plan.category_id.is_not(None),
                )
            )).scalars().all()
            sellable_category_ids = {int(p.category_id) for p in sellable_plans if getattr(p, 'category_id', None)}
            cats = (await session.execute(
                select(ServerCategory).order_by(ServerCategory.id.desc())
            )).scalars().all()
            cats = sort_categories_by_saved_order(cats, await saved_category_order(session))
            cats = categories_for_service(cats, kind, await category_service_bindings(session))
            eligible_ids = eligible_category_ids_for_servers(cats, catalog_server_ids, sellable_category_ids)
            groups = sellable_category_groups(cats, eligible_ids)

    await state.update_data(kind=kind, server_type=stype, server_ids=server_ids)
    if not catalog_servers:
        await edit_or_answer(callback, 'هیچ سرور عمومی برای این نوع سرویس ثبت نشده است. نوع پنل و دسترسی Public سرورها را بررسی کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]])); await safe_callback_answer(callback); return
    if not groups:
        await edit_or_answer(callback, 'برای این نوع سرویس هنوز دسته فعالی متصل به سرور ثبت نشده است. از بخش Categories یک سرور عمومی فعال انتخاب کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]])); await safe_callback_answer(callback); return

    category_groups = {str(i): group['ids'] for i, group in enumerate(groups)}
    await state.update_data(category_groups=category_groups)
    rows = [[InlineKeyboardButton(text=category_button_label(group['name']), callback_data=category_group_callback(i))] for i, group in enumerate(groups)]
    rows.append([back_button('menu:buy')])
    kb=InlineKeyboardMarkup(inline_keyboard=rows)
    await edit_or_answer(callback, 'دسته موردنظر را انتخاب کنید:', reply_markup=kb); await safe_callback_answer(callback)

@router.callback_query(F.data.startswith('buy:server:'))
async def buy_server(callback: CallbackQuery, state: FSMContext):
    sid=int(callback.data.split(':')[-1]); await state.update_data(server_id=sid)
    async with SessionLocal() as session:
        all_cats=(await session.execute(select(ServerCategory).order_by(ServerCategory.id.desc()))).scalars().all()
        current = await state.get_data()
        if current.get('kind'):
            all_cats = categories_for_service(all_cats, current['kind'], await category_service_bindings(session))
        sellable = (await session.execute(select(Plan.category_id).where(
            Plan.server_id == sid, Plan.is_active == True, Plan.category_id.is_not(None)
        ))).scalars().all()
        ordered = sort_categories_by_saved_order(all_cats, await saved_category_order(session))
        eligible_ids = eligible_category_ids_for_servers(ordered, [sid], sellable)
        groups = sellable_category_groups(ordered, eligible_ids)
    data=await state.get_data()
    if not groups:
        await edit_or_answer(callback, 'برای این سرور هنوز دسته فعالی ثبت نشده است.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:type:{data.get("kind", "v2ray")}')]])); await safe_callback_answer(callback); return
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=category_button_label(g['name']), callback_data='buy:cat:' + str(g['ids'][0]))] for g in groups] + [[back_button(f'buy:type:{data.get("kind", "v2ray")}')]])
    await edit_or_answer(callback, 'دسته موردنظر را انتخاب کنید:', reply_markup=kb); await safe_callback_answer(callback)

@router.callback_query(lambda c: (c.data or '').startswith('buy:cat:') or (c.data or '').startswith('buy:catgrp:'))
async def buy_category(callback: CallbackQuery, state: FSMContext):
    data=await state.get_data()
    cat_ids = []
    selected_group = None
    if callback.data.startswith('buy:catgrp:'):
        selected_group = callback.data.split(':')[-1]
        group_map = data.get('category_groups') or {}
        cat_ids = [int(x) for x in group_map.get(str(selected_group), []) if str(x).isdigit()]
    else:
        cid=int(callback.data.split(':')[-1])
        cat_ids=[cid]
    if not cat_ids:
        await edit_or_answer(callback, 'این دسته پیدا نشد. لطفاً دوباره انتخاب کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:type:{data.get("kind", "v2ray")}')]])); await safe_callback_answer(callback); return
    server_ids = [int(x) for x in (data.get('server_ids') or []) if str(x).isdigit()]
    if not server_ids:
        await edit_or_answer(callback, 'این نوع سرویس فعلاً سرور عمومی فعالی ندارد. دسته‌ها قابل مشاهده‌اند اما تا فعال شدن سرور خرید امکان‌پذیر نیست.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:type:{data.get("kind", "v2ray")}')]]))
        await safe_callback_answer(callback)
        return
    async with SessionLocal() as session:
        # Refresh group status on every callback: an old Telegram keyboard must
        # not bypass an admin's category deactivation or lose a legacy plan.
        categories=(await session.execute(select(ServerCategory))).scalars().all()
        categories = categories_for_service(categories, data.get('kind', 'v2ray'), await category_service_bindings(session))
        selected=next((row for row in categories if int(row.id) in cat_ids), None)
        siblings=category_group_rows(categories, selected) if selected else []
        if not siblings or not category_is_enabled(siblings):
            await edit_or_answer(callback, 'این دسته غیرفعال شده است. لطفاً دوباره دسته‌ها را باز کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:type:{data.get("kind", "v2ray")}')]]))
            await safe_callback_answer(callback)
            return
        cat_ids=[int(row.id) for row in siblings]
        query = select(Plan).where(Plan.category_id.in_(cat_ids), Plan.is_active == True)
        if server_ids:
            query = query.where(Plan.server_id.in_(server_ids))
        plans=(await session.execute(query)).scalars().all()
        plans=sort_by_saved_order(plans, await saved_plan_order(session, 'public'))
    await state.update_data(category_id=cat_ids[0], category_ids=cat_ids, selected_category_group=selected_group)
    if not plans:
        # A category linked only to an offline public server should stay in the
        # catalogue, but clearly explain why there is nothing to purchase.
        has_active_link = any(category_matches_servers(row, server_ids) for row in siblings)
        msg = ('سرور مرتبط با این دسته فعلاً فعال نیست. دسته در منو باقی می‌ماند اما خرید تا فعال‌شدن سرور امکان‌پذیر نیست.'
               if not has_active_link else
               'این دسته فعال است، اما هنوز پلن فعالی برای این نوع سرویس ندارد. پس از افزودن پلن در پنل مدیریت، خرید امکان‌پذیر می‌شود.')
        await edit_or_answer(callback, msg, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:type:{data.get("kind", "v2ray")}')]])); await safe_callback_answer(callback); return
    is_admin = is_admin_user(callback.from_user.id)
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=plan_price_text(p, is_admin), callback_data=f'buy:plan:{p.id}')] for p in plans] + [[back_button(f'buy:type:{data.get("kind", "v2ray")}')]])
    await edit_or_answer(callback, 'پلن موردنظر را انتخاب کنید:', reply_markup=kb); await safe_callback_answer(callback)

@router.callback_query(F.data.startswith('buy:plan:'))
async def buy_plan(callback: CallbackQuery, state: FSMContext):
    pid=int(callback.data.split(':')[-1])
    data = await state.get_data()
    async with SessionLocal() as session:
        plan = await session.get(Plan, pid)
        if plan is None or not plan.is_active:
            await edit_or_answer(callback, 'این پلن در حال حاضر در دسترس نیست. لطفاً دوباره پلن موردنظر را انتخاب کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]]))
            await safe_callback_answer(callback)
            return
        # A previously sent Telegram button must not sell a plan from a
        # category that was disabled after that keyboard was generated.
        if plan.category_id:
            category = await session.get(ServerCategory, int(plan.category_id))
            if category is None:
                await edit_or_answer(callback, 'دسته این پلن دیگر در دسترس نیست.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]]))
                await safe_callback_answer(callback)
                return
            current_categories=(await session.execute(select(ServerCategory))).scalars().all()
            allowed_categories = categories_for_service(current_categories, data['kind'], await category_service_bindings(session)) if data.get('kind') else current_categories
            if category.id not in {row.id for row in allowed_categories} or not category_is_enabled(category_group_rows(current_categories, category)):
                await edit_or_answer(callback, 'این دسته غیرفعال است. لطفاً دسته دیگری انتخاب کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]]))
                await safe_callback_answer(callback)
                return
        server = await session.get(Server, plan.server_id)
        if server is None or not server.is_active:
            await edit_or_answer(callback, 'سرور این پلن در حال حاضر در دسترس نیست. لطفاً پلن دیگری انتخاب کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]]))
            await safe_callback_answer(callback)
            return
        if str((server.meta or {}).get('scope') or 'public').lower() not in ('public', 'all'):
            await edit_or_answer(callback, 'این سرور فقط مخصوص نمایندگی است و در فروش عمومی قابل استفاده نیست.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('menu:buy')]]))
            await safe_callback_answer(callback)
            return
        user = (await session.execute(select(User).where(User.telegram_id == callback.from_user.id))).scalar_one_or_none()
    if user is None:
        # Existing chats can lose their DB row after restore/reset. Recreate it via
        # the normal registration path, without silently bypassing enabled rules.
        from app.bot.handlers.start import get_or_create_user
        user = await get_or_create_user(callback)
        if (await get_setting_value('rules_enabled', '0')) == '1' and not user.accepted_rules:
            await state.clear()
            await edit_or_answer(callback, await get_setting_value('rules_text', RULES_TEXT_DEFAULT), reply_markup=rules_keyboard())
            await safe_callback_answer(callback)
            return
    await state.update_data(plan_id=pid, server_id=server.id, category_id=plan.category_id or data.get('category_id'))
    selected_group = data.get('selected_category_group')
    back_cb = category_group_callback(selected_group) if selected_group is not None else (f'buy:cat:{getattr(plan, "category_id", data.get("category_id", 0))}' if (getattr(plan, 'category_id', None) or data.get('category_id')) else f'buy:type:{data.get("kind", "v2ray")}')
    policy=(plan.meta or {}).get('custom_tariff')
    if policy:
        await state.set_state(BuyFlow.custom_selection)
        from app.services.custom_tariff import step_prompt
        await state.update_data(custom_volume_gb=None)
        await edit_or_answer(callback,step_prompt(policy,'gb'),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(back_cb)]]))
        await safe_callback_answer(callback)
        return
    await state.set_state(BuyFlow.username)
    if getattr(server, 'server_type', '') == 'mikrotik':
        prompt = MIKROTIK_USERNAME_PROMPT
    else:
        prompt = ('لطفاً یک اسم کانفیگ انتخاب کنید.\n\n'
     'راهنمایی :\n'
     'حروف بزرگ و کوچیک انگلیسی همراه با عدد\n\n'
     'Testnemone1\n'
     'name1')
    await edit_or_answer(callback, prompt, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(back_cb)]])); await safe_callback_answer(callback)

@router.message(BuyFlow.custom_selection)
async def buy_custom_selection(message: Message,state: FSMContext):
    from app.services.custom_tariff import step_value,step_prompt
    data=await state.get_data()
    try:
        async with SessionLocal() as session:
            plan=await session.get(Plan,data['plan_id'])
            if not plan or not plan.is_active:raise ValueError('پلن دیگر در دسترس نیست.')
            policy=(plan.meta or {}).get('custom_tariff')
            volume=step_value(policy,message.text,'gb')
        await state.update_data(custom_volume_gb=volume)
        await state.set_state(BuyFlow.custom_days)
        await ui_message(message,f'حجم انتخاب‌شده: {volume} گیگابایت\n\n'+step_prompt(policy,'days'),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:plan:{plan.id}')]]))
    except (ValueError,TypeError) as exc:await ui_message(message,str(exc))


@router.message(BuyFlow.custom_days)
async def buy_custom_days(message: Message,state: FSMContext):
    from app.services.custom_tariff import selected_plan,snapshot,step_value
    data=await state.get_data()
    try:
        async with SessionLocal() as session:
            plan=await session.get(Plan,data['plan_id'])
            if not plan or not plan.is_active:raise ValueError('پلن دیگر در دسترس نیست.')
            policy=(plan.meta or {}).get('custom_tariff')
            volume=step_value(policy,data.get('custom_volume_gb'),'gb')
            days=step_value(policy,message.text,'days')
            user=await session.scalar(select(User).where(User.telegram_id==message.from_user.id))
            concrete=await snapshot(session,selected_plan(plan,volume,days),user.id)
            await session.commit()
        await state.update_data(plan_id=concrete.id,custom_parent_id=plan.id)
        await state.set_state(BuyFlow.username)
        await ui_message(message,f'پلن انتخاب‌شده: {concrete.title}\nمبلغ: {concrete.price_irt:,} تومان\nنام کانفیگ را وارد کنید:')
    except (ValueError,TypeError) as exc:
        await ui_message(message,str(exc),reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f"buy:plan:{data['plan_id']}")]]))


@router.message(BuyFlow.username)
async def buy_username(message: Message, state: FSMContext):
    username = normalize_service_username(message.text)
    data = await state.get_data()
    async with SessionLocal() as session:
        server = await session.get(Server, data['server_id'])
        plan = await session.get(Plan, data['plan_id'])
        user = (await session.execute(select(User).where(User.telegram_id == message.from_user.id))).scalar_one()
        try:
            username_error = await get_service_username_error(session, server, username)
        except RuntimeError as exc:
            await ui_message(message, f'⚠️ {exc}\nلطفاً کمی بعد دوباره تلاش کنید.')
            return
        if username_error:
            await state.set_state(BuyFlow.username)
            await ask_for_another_username(message, username_error)
            return
        # Never silently rename a customer-supplied name: it was already
        # checked against the provider above. A concurrent panel conflict is
        # handled during provisioning rather than changing the order label.
        username_was_changed = False
        if is_admin_user(message.from_user.id) and getattr(server, 'server_type', '') != 'mikrotik':
            if username_was_changed:
                await message.answer(f'ℹ️ نام درخواستی تکراری بود؛ نام اختصاصی <code>{username}</code> به‌صورت خودکار اعمال شد.', parse_mode='HTML')
            await create_admin_free_service(message, state, user, server, plan, username)
            return
    await state.update_data(username=username, username_auto_adjusted=username_was_changed, discount_code=None, final_amount=None, pricing_plan_id=None, pricing_quote=None)
    try:
        await _prepare_buy_quote(state, plan, force_refresh=True)
    except LivePricingError as exc:
        await ui_message(message, '❌ در حال حاضر نرخ لحظه‌ای والکس دریافت نمی‌شود. لطفاً چند لحظه دیگر دوباره تلاش کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:plan:{data.get("plan_id")}')]]))
        return
    if server and getattr(server, 'server_type', '') == 'mikrotik':
        await state.set_state(BuyFlow.password)
        auto_note = f'\n\nℹ️ نام درخواستی تکراری بود و <code>{username}</code> به‌صورت خودکار جایگزین شد.' if username_was_changed else ''
        await ui_message(message, MIKROTIK_PASSWORD_PROMPT + auto_note, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:plan:{data.get("plan_id")}')]]))
        return
    await state.set_state(BuyFlow.payment_method)
    data = await state.get_data()
    auto_note = f'\n\nℹ️ نام درخواستی تکراری بود و <code>{username}</code> به‌صورت خودکار جایگزین شد.' if username_was_changed else ''
    await ui_message(message, _payment_intro_text(data, plan) + auto_note, reply_markup=payment_methods_keyboard(await payment_state(state)))

@router.message(BuyFlow.password)
async def buy_mikrotik_password(message: Message, state: FSMContext):
    password = message.text or ''
    if not valid_mikrotik_password(password):
        await ui_message(message, '❌ پسورد نباید خالی باشد و نباید فاصله یا کاراکتر سفید داشته باشد؛ حتی یک کاراکتر هم قابل قبول است.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_username')]]))
        return
    await state.update_data(password=password)
    data = await state.get_data()
    if is_admin_user(message.from_user.id):
        async with SessionLocal() as session:
            server = await session.get(Server, data['server_id'])
            plan = await session.get(Plan, data['plan_id'])
            user = (await session.execute(select(User).where(User.telegram_id == message.from_user.id))).scalar_one()
            await create_admin_free_service(message, state, user, server, plan, data.get('username') or '', password=password)
        return
    await state.set_state(BuyFlow.payment_method)
    data = await state.get_data()
    async with SessionLocal() as session:
        plan = await session.get(Plan, int(data.get('plan_id') or 0))
    await ui_message(message, _payment_intro_text(data, plan) if plan else 'روش پرداخت را انتخاب کنید:', reply_markup=payment_methods_keyboard(await payment_state(state)))

@router.callback_query(F.data == 'pay:discount')
async def buy_discount_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(DiscountInput.code)
    await edit_or_answer(callback, '🏷 کد تخفیف را وارد کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]]))
    await safe_callback_answer(callback)

@router.callback_query(F.data == 'pay:back_methods')
async def buy_discount_back(callback: CallbackQuery, state: FSMContext):
    await show_buy_payment_methods_callback(callback, state, 'گزینه پرداخت را انتخاب کنید:')


@router.callback_query(F.data == 'pay:back_username')
async def buy_password_back_to_username(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    await state.set_state(BuyFlow.username)
    await edit_or_answer(callback, MIKROTIK_USERNAME_PROMPT, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:plan:{data.get("plan_id", 0)}')]]))
    await safe_callback_answer(callback)


async def cancel_receipt_draft(state: FSMContext, telegram_id: int) -> None:
    """Back may restore a UI snapshot instead of calling the old receipt handler."""
    oid = (await state.get_data()).get('order_id')
    if not oid:
        return
    async with SessionLocal() as session:
        order = await session.get(Order, int(oid), with_for_update=True)
        if (not order or order.checkout_key or order.status != 'waiting_receipt'
                or order.receipt_file_id or not order.payment_method.startswith(('card:', 'renew:'))):
            return
        owner = await session.get(User, order.user_id)
        if not owner or owner.telegram_id != telegram_id:
            return
        await release_order_discount_usage(session, order, 'cancelled')
        order.status = 'cancelled'
        await session.commit()


@router.callback_query(F.data == 'pay:back_methods_from_receipt')
async def buy_receipt_back(callback: CallbackQuery, state: FSMContext):
    await cancel_receipt_draft(state, callback.from_user.id)
    await state.update_data(order_id=None)
    await show_buy_payment_methods_callback(callback, state, 'یک مرحله برگشتید. روش پرداخت را انتخاب کنید:')

@router.message(DiscountInput.code)
async def buy_discount_apply(message: Message, state: FSMContext):
    code = (message.text or '').strip().upper().replace(' ', '')
    data = await state.get_data()
    async with SessionLocal() as session:
        plan = await session.get(Plan, data['plan_id'])
        user=(await session.execute(select(User).where(User.telegram_id == message.from_user.id))).scalar_one()
        quote = _pricing_snapshot(data, plan)
        final, err, d = await apply_discount_amount(session, code, quote.amount_irt, user.id, 'buy', int(data.get('server_id') or (plan.server_id or 0)), plan_id=plan.id)
    if err:
        await ui_message(message, '❌ ' + err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]])); return
    await state.update_data(discount_code=code, final_amount=final)
    await state.set_state(BuyFlow.payment_method)
    data = await state.get_data()
    quote = _pricing_snapshot(data, plan)
    pricing_extra = (f'\n💵 قیمت پایه: ${quote.price_usd}\n💱 نرخ لحظه‌ای والکس: {int(quote.usd_rate_tmn or 0):,} تومان' if quote.currency == 'USD' else '')
    await ui_page(message, f'✅ کد تخفیف اعمال شد.\n\nمبلغ قبلی: {quote.amount_irt:,} تومان{pricing_extra}\nمبلغ جدید: {final:,} تومان\n\nحالا روش پرداخت را انتخاب کنید:', reply_markup=payment_methods_keyboard(await payment_state(state), include_discount=False))

def is_duplicate_service_username_error(exc: BaseException) -> bool:
    tokens = (
        'duplicate email', 'email already in use', 'email is already in use',
        'email already exists', 'duplicate username', 'username already exists',
        'username already in use',
    )
    text = str(exc).casefold()
    if not any(token in text for token in tokens):
        return False
    inbound_errors = re.findall(r'inbound\s+\d+\s*:\s*([^\n\r]+)', text)
    # Do not classify a mixed per-inbound error (duplicate plus quota/permission
    # failure) as a pure duplicate rejection eligible for automatic retry.
    return all(any(token in error for token in tokens) for error in inbound_errors)


async def build_service(session, user, server, plan, username, password: str | None = None):
    # Re-check immediately before provisioning. A payment can be approved minutes
    # after the username was entered, and another user may have claimed it meanwhile.
    requested_username = username
    username, _ = await resolve_service_username(session, server, username)
    service=ClientService(user_id=user.id, server_id=server.id, plan_id=plan.id, purchase_category_id=plan.category_id, client_username=username, xui_email=username, inbound_ids=plan.inbound_ids, total_bytes=plan.volume_gb*1024**3, expires_at=(datetime.utcnow()+timedelta(days=plan.duration_days) if plan.duration_days else None))
    sub_link=None
    if server.server_type == 'xui':
        # A name may be claimed between the check and create (another worker or
        # an administrator). Retry only an explicit duplicate rejection, never a
        # timeout/ambiguous create, and never adopt another client's credentials.
        base_username = username
        for attempt in range(8):
            try:
                created = await XuiService().create_client_on_plan(server, plan, username)
                break
            except RuntimeError as exc:
                duplicate = is_duplicate_service_username_error(exc)
                if not duplicate or attempt == 7:
                    raise
                username, _ = await resolve_service_username(
                    session, server, base_username, force_duplicate=True)
                service.client_username = service.xui_email = username
        sub_link=created.get('sub_link') if isinstance(created, dict) else None
        service.sub_link=sub_link; service.xui_uuid=(str(created.get('uuid')) if isinstance(created, dict) and created.get('uuid') is not None else None)
        if isinstance(created, dict) and created.get('inbound_ids'):
            service.inbound_ids = list(created.get('inbound_ids') or [])
    elif server.server_type == 'mikrotik':
        created=await MikroTikService().create_user_on_plan(server, plan, username, password=password)
        service.sub_link=None
        service.xui_uuid=str(created.get('password') or password or '')
    elif server.server_type in {'pasarguard','nx', 'rebecca'}:
        provider = PasarGuardService()
        for attempt in range(8):
            try:
                created = await provider.create_user_on_plan(server, plan, username)
                break
            except PasarGuardUsernameConflict:
                # Retry only the provider's definite rejection of the create
                # POST. Never adopt an existing user's credentials or replay a
                # timeout, permission error or post-create HWID/link failure.
                if attempt == 7:
                    raise
                username, _ = await resolve_service_username(
                    session, server, requested_username, force_duplicate=True)
                service.client_username = service.xui_email = username
        sub_link = created.get('sub_link') if isinstance(created, dict) else None
        if isinstance(created, dict) and created.get('username'):
            service.client_username = service.xui_email = str(created['username'])
        if not sub_link:
            # Creation may already have succeeded remotely. Do not mark a
            # purchase paid/delivered without credentials, or retry creation.
            # The failed order remains available for explicit panel review.
            raise RuntimeError('PasarGuard created the user but no subscription link was available; verify the panel before retrying')
        service.sub_link = sub_link
        service.xui_uuid = str(created.get('uuid') or '') if isinstance(created, dict) else None
        if isinstance(created, dict) and created.get('inbound_ids'):
            service.inbound_ids = list(created.get('inbound_ids') or [])
    session.add(service)
    await session.flush()
    return service, sub_link

async def send_service_info(bot, chat_id, username, plan, sub_link, service_id=None, server_type='xui', password=None, server=None, reply_markup=None):
    await send_service_card(
        bot,
        chat_id,
        username,
        plan.title,
        plan.volume_gb,
        plan.duration_days,
        sub_link,
        is_test=False,
        allow_happ=True,
        service_id=service_id,
        server_type=server_type,
        password=password,
        l2tp_server=((server.meta or {}).get('l2tp_server') if server is not None else None),
        l2tp_ipsec_secret=((server.meta or {}).get('l2tp_ipsec_secret') if server is not None else None),
        reply_markup=reply_markup,
    )

async def create_admin_free_service(message: Message, state: FSMContext, user: User, server: Server, plan: Plan, username: str, password: str | None = None) -> None:
    if not is_admin_user(message.from_user.id):
        await ui_message(message, 'این امکان فقط برای مدیر فعال است.', reply_markup=back_main_inline())
        return
    await ui_message(message, service_building_text(username, plan.title, plan.volume_gb, plan.duration_days))
    async with SessionLocal() as session:
        try:
            db_user = await session.get(User, user.id)
            db_server = await session.get(Server, server.id)
            db_plan = await session.get(Plan, plan.id)
            service, sub_link = await build_service(session, db_user, db_server, db_plan, username, password=(password if db_server.server_type == 'mikrotik' else None))
            session.add(Order(user_id=db_user.id, plan_id=db_plan.id, service_id=service.id, amount_irt=0, payment_method='admin_free', status='paid'))
            await session.commit()
        except Exception as e:
            await session.rollback()
            await handle_user_facing_error(message, e, context='Public buy admin-free service creation failed', reply_markup=back_main_inline())
            await state.clear()
            return
    await state.clear()
    await send_service_info(
        message.bot,
        message.from_user.id,
        service.client_username,
        db_plan,
        sub_link,
        service.id,
        db_server.server_type,
        (service.xui_uuid if db_server.server_type == 'mikrotik' else None),
        db_server,
        reply_markup=report_home_inline(),
    )
    # The actual service-created message is the persistent report for admins.
    # Its Home button is removed by report:home while the service text stays.


@router.callback_query(F.data.in_({'pay:wallet','pay:card','pay:crypto'}))
async def buy_payment(callback: CallbackQuery, state: FSMContext):
    data=await state.get_data()
    async with SessionLocal() as session:
        user=(await session.execute(select(User).where(User.telegram_id == callback.from_user.id))).scalar_one()
        plan=await session.get(Plan,data['plan_id']); server=await session.get(Server,data['server_id'])
        username = data.get('username') or ''
        try:
            username_error = await get_service_username_error(session, server, username)
        except RuntimeError:
            await ui_callback_message(callback, '⚠️ ارتباط با پنل برای بررسی نام کلاینت برقرار نشد. لطفاً کمی بعد دوباره تلاش کنید.')
            await safe_callback_answer(callback)
            return
        if username_error:
            await state.set_state(BuyFlow.username)
            await ui_callback_message(callback, username_error, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(f'buy:plan:{data.get("plan_id", 0)}')]]))
            await safe_callback_answer(callback)
            return
        try:
            quote = await _prepare_buy_quote(state, plan, force_refresh=False)
        except LivePricingError as exc:
            await ui_callback_message(callback, '❌ دریافت نرخ لحظه‌ای والکس ناموفق بود. لطفاً چند لحظه دیگر دوباره تلاش کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]]))
            await safe_callback_answer(callback); return
        data = await state.get_data()
        final_amount = int(quote.amount_irt)
        discount_code = data.get('discount_code')
        discount_obj = None
        if callback.data == 'pay:wallet' or discount_code or final_amount == 0:
            user = await session.get(User, user.id, with_for_update=True, populate_existing=True)
            if not user or user.is_blocked or user.telegram_id != callback.from_user.id:
                await safe_callback_answer(callback, 'حساب کاربری در دسترس نیست.', show_alert=True)
                return
        if discount_code:
            final_amount, err, discount_obj = await apply_discount_amount(session, discount_code, quote.amount_irt, user.id, 'buy', server.id if server else None, plan_id=plan.id)
            if err:
                await ui_callback_message(callback, '❌ ' + err, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:discount')]])); await safe_callback_answer(callback); return
        if callback.data == 'pay:crypto' and final_amount > 0:
            order = Order(user_id=user.id, plan_id=plan.id, amount_irt=final_amount, payment_method=f'crypto:{data["username"]}' + (f':discount:{discount_code}' if discount_code else ''), status='waiting_crypto', pricing_meta=_order_pricing_meta(data, plan, final_amount, discount_code))
            if server.server_type == 'mikrotik' and data.get('password'):
                order.pricing_meta = {**order.pricing_meta, 'miniapp_password': encrypt_text(data['password'])}
            session.add(order)
            await session.flush()
            try:
                pay = await NowPaymentsService().create_payment(order_id=order.id, amount_irt=final_amount, description=f'D Bot - {plan.title}')
            except Exception as e:
                await session.rollback()
                await handle_user_facing_error(callback, e, context='Public buy crypto payment creation failed', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]]))
                await safe_callback_answer(callback); return
            order.external_payment_id = str(pay.get('payment_id') or '')
            order.external_invoice_url = pay.get('invoice_url') or pay.get('payment_url') or None
            await mark_discount_used(session, discount_obj, user.id, order_discount_usage_source(order.id, 'buy'))
            await session.commit(); await state.clear()
            pay_amount = pay.get('pay_amount') or '-'
            pay_currency = (pay.get('pay_currency') or settings.NOWPAYMENTS_PAY_CURRENCY).upper()
            address = pay.get('pay_address') or '-'
            text = (
                f'🪙 پرداخت کریپتو ساخته شد\n\n'
                f'💰 مبلغ پرداخت: {pay_amount} {pay_currency}\n'
                f'📥 آدرس کیف پول:\n`{address}`\n\n'
                f'بعد از تایید شبکه، سفارش خودکار قابل پیگیری است. شناسه سفارش: #{order.id}'
            )
            if order.external_invoice_url:
                text += f'\n\n🔗 لینک پرداخت:\n{order.external_invoice_url}'
            await ui_callback_message(callback, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]]))
            await safe_callback_answer(callback); return

        if callback.data == 'pay:wallet' or final_amount == 0:
            if user.wallet_balance < final_amount:
                await session.rollback()
                await ui_callback_message(callback, 'موجودی کیف پول اصلی کافی نیست. لطفاً کیف پول را شارژ کنید و دوباره تلاش کنید.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]]))
                await safe_callback_answer(callback)
                return
            if not server or not server.is_active or not plan or plan.server_id != server.id:
                await session.rollback()
                await handle_user_facing_error(callback, RuntimeError('Invalid plan server'),
                    context='Wallet checkout server mismatch',reply_markup=back_main_inline())
                await state.clear()
                await safe_callback_answer(callback)
                return
            meta = {**_order_pricing_meta(data, plan, final_amount, discount_code), 'miniapp_username': username}
            if server.server_type == 'mikrotik' and data.get('password'):
                meta['miniapp_password'] = encrypt_text(data['password'])
            oid = await reserve_checkout(session, callback, user, plan, final_amount,
                'wallet' + (f':discount:{discount_code}' if discount_code else ''), meta, discount_obj)
            if not oid:
                await safe_callback_answer(callback, 'این درخواست قبلاً ثبت شده است.', show_alert=True)
                return
            await state.clear()
            await safe_callback_answer(callback)
            await process_approved_order_background(oid, callback.message.bot,
                admin_chat_id=next(iter(settings.admin_ids), None))
            return
        from app.services.payment_cards import public_payment_card
        card=await public_payment_card(session,server)
        if not card:
            await ui_callback_message(callback, 'برای این سرور هنوز شماره کارت ثبت نشده است.', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods')]])); await safe_callback_answer(callback); return
        
        order=Order(
            user_id=user.id,
            plan_id=plan.id,
            amount_irt=final_amount,
            payment_method=f'card:{data["username"]}' + (f':discount:{discount_code}' if discount_code else ''),
            status='waiting_receipt',
            payment_card_id=card.id,
            receipt_reviewer_telegram_id=_positive_telegram_id(getattr(card, 'reviewer_telegram_id', None)),
            pricing_meta=_order_pricing_meta(data, plan, final_amount, discount_code),
        )
        if server.server_type == 'mikrotik' and data.get('password'):
            order.pricing_meta = {**order.pricing_meta, 'miniapp_password': encrypt_text(data['password'])}
        from app.services.order_work import set_card_deadline
        set_card_deadline(order)
        session.add(order)
        await session.flush()
        await mark_discount_used(session, discount_obj, user.id, order_discount_usage_source(order.id, 'buy'))
        await session.commit()
        await state.update_data(order_id=order.id)
    await state.set_state(BuyFlow.receipt)
    quote = _pricing_snapshot(await state.get_data(), plan)
    live_lines = ''
    if quote.currency == 'USD':
        live_lines = f'💵 قیمت پایه: ${quote.price_usd}\n💱 نرخ لحظه‌ای والکس: {int(quote.usd_rate_tmn or 0):,} تومان\n'
    await ui_callback_message(callback, f'{live_lines}💰 مبلغ قابل پرداخت: {final_amount:,} تومان\n\nلطفاً مبلغ بالا را به کارت زیر واریز کنید و عکس رسید را ارسال کنید:\n\nشماره کارت: {card.card_number}\nنام صاحب حساب: {card.owner_name}', reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button('pay:back_methods_from_receipt')]])); await safe_callback_answer(callback)

@router.message(BuyFlow.receipt, F.photo)
async def buy_receipt(message: Message, state: FSMContext):
    data=await state.get_data(); file_id=message.photo[-1].file_id
    async with SessionLocal() as session:
        order = await session.get(Order, data['order_id'], with_for_update=True)
        if not order or order.status != 'waiting_receipt' or order.receipt_file_id:
            await state.clear()
            await message.answer('این سفارش دیگر در مرحله ارسال رسید نیست.')
            return
        order.receipt_file_id = file_id
        if settings.receipts_enabled:
            from app.receipts.matching import observe
            await observe(session, order)
        plan=await session.get(Plan, order.plan_id); server=await session.get(Server, plan.server_id)
        renew_service = await session.get(ClientService, order.service_id) if (order.service_id and (order.payment_method or '').startswith('renew:')) else None
        await session.commit()
    kb=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='✅ تایید رسید', callback_data=f'order:approve:{data["order_id"]}')],[InlineKeyboardButton(text='❌ رد رسید', callback_data=f'order:reject:{data["order_id"]}')]])
    discount_code = None
    if order.payment_method and ':discount:' in order.payment_method:
        discount_code = order.payment_method.split(':discount:', 1)[1]
    pricing_meta = dict(getattr(order, 'pricing_meta', None) or {})
    original_amount = int(pricing_meta.get('base_amount_irt') or plan.price_irt or 0)
    live_info = ''
    if str(pricing_meta.get('currency') or '').upper() == 'USD':
        live_info = f'💵 قیمت دلاری: ${pricing_meta.get("price_usd") or "-"}\n💱 نرخ والکس: {int(pricing_meta.get("usd_rate_tmn") or 0):,} تومان\n'
    discount_info = f'🏷 کد تخفیف: {discount_code}\n💵 مبلغ نهایی: {order.amount_irt:,} تومان\n' if discount_code else ''
    order_kind = '🔁 نوع سفارش: تمدید\n' if renew_service else '🆕 نوع سفارش: خرید جدید\n'
    caption = (
        f'🧾 رسید سفارش #{data["order_id"]}\n'
        f'📅 تاریخ خرید: {date_label(order.created_at)}\n'
        f'━━━━━━━━━━━━━━\n'
        f'{order_kind}'
        f'👤 نام مشتری: {message.from_user.full_name}\n'
        f'🔢 آیدی عددی: {message.from_user.id}\n'
        f'🆔 یوزرنیم تلگرام: {message.from_user.username or "ندارد"}\n\n'
        f'👥 یوزرنیم سرویس: {data.get("username")}\n'
        + (f'🔗 سرویس فعلی: #{renew_service.id}\n' if renew_service else '')
        + f'📦 پلن: {plan.title}\n'
        f'{live_info}'
        f'💰 مبلغ پایه: {original_amount:,} تومان\n'
        f'{discount_info}'
        f'🖥 سرور: {server.name}\n'
        f'━━━━━━━━━━━━━━\n'
        f'وضعیت رسید را زیر این پیام ببینید.'
    )
    targets = order_receipt_targets(order)
    delivered = False
    for aid in targets:
        try:
            posted = await message.bot.send_photo(aid, file_id, caption=caption, reply_markup=kb)
            delivered = True
            if settings.RECEIPTS_ENABLED:
                from app.receipts.telegram_sync import remember
                await remember(SessionLocal, message.bot, order, int(aid), posted)
        except Exception:
            pass
    # If the selected seller cannot receive bot messages, keep the order
    # recoverable by forwarding the receipt to the main admins as a fallback.
    if not delivered and order_receipt_reviewer_id(order):
        for aid in [int(x) for x in (settings.admin_ids or []) if _positive_telegram_id(x)]:
            try:
                posted = await message.bot.send_photo(aid, file_id, caption='⚠️ ارسال رسید به مسئول فروش ناموفق بود.\n\n' + caption, reply_markup=kb)
                delivered = True
                if settings.RECEIPTS_ENABLED:
                    from app.receipts.telegram_sync import remember
                    await remember(SessionLocal, message.bot, order, int(aid), posted)
            except Exception:
                pass
    if not delivered:
        from app.services.order_work import flag_review_notice
        await flag_review_notice(SessionLocal, order.id)
    await state.clear(); await ui_message(message, RECEIPT_RECEIVED_TEXT, reply_markup=receipt_received_keyboard())

async def process_approved_order_background(
    order_id: int,
    bot,
    admin_chat_id: int | None = None,
    admin_receipt_chat_id: int | None = None,
    admin_receipt_message_id: int | None = None,
) -> None:
    """Provision the approved order outside the admin callback response path."""
    buyer_chat_id = None
    buyer_is_admin = False
    plan_title = 'نامشخص'
    plan_volume_gb = 0
    plan_duration_days = 0
    service_username = None
    service_sub_link = None
    service_id = None
    service_password = None
    service_expires_at = None
    server_type_value = 'xui'
    server_meta_value = {}
    is_renewal_order = False
    commission_amount = 0
    order_amount_irt = 0
    paid_committed = False
    buyer_notified = False
    delivery_recorded = False
    invoking = False
    review = False
    attempt = secrets.token_hex(8)

    try:
        async with SessionLocal() as session:
            try:
                order = await session.get(Order, order_id, with_for_update=True)
                if not order:
                    await send_admin_notice(bot, admin_chat_id, f'❌ سفارش #{order_id} پیدا نشد.')
                    await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, failed_retry_keyboard(order_id, is_renewal=is_renewal_order))
                    return
                if order.status == 'paid':
                    await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, approved_only_keyboard('✅ رسید تایید شد.', order_id=order_id))
                    await send_admin_notice(bot, admin_chat_id, f'✅ سفارش #{order_id} قبلاً پرداخت‌شده ثبت شده است.')
                    return
                meta = dict(order.pricing_meta or {})
                # Legacy internal callers supply an already authorized receipt.
                if (order.status == 'waiting_receipt' and order.receipt_file_id
                        and admin_chat_id and can_review_order(admin_chat_id, order)
                        and not order.payment_method.startswith('wallet_topup:')):
                    from app.receipts.matching import reserve_manual_reference
                    if not await reserve_manual_reference(session, order):
                        return
                    order.status = 'processing'
                if order.status != 'processing' or needs_review(order) or meta.get('work_stage') == 'invoking':
                    return
                # Commit a durable claim before doing any external mutation.
                order.pricing_meta = {**meta, 'work_stage': 'invoking', 'work_token': attempt,
                                      'work_at': datetime.utcnow().isoformat()}
                await session.commit()

                user = await session.get(User, order.user_id)
                plan = await session.get(Plan, order.plan_id) if order.plan_id else None
                if not user or user.is_blocked or not plan:
                    raise RuntimeError(f'Order #{order_id} is missing user or plan')

                service = None
                if (order.payment_method or '').startswith(('renew:', 'wallet_renew', 'discount_renew')):
                    service = await session.get(ClientService, order.service_id, with_for_update=True) if order.service_id else None
                    if not service or service.user_id != order.user_id:
                        raise RuntimeError(f'Order #{order_id} renewal target missing or transferred')
                    server = await session.get(Server, service.server_id)
                else:
                    server = await session.get(Server, plan.server_id) if plan else None

                if not server or not server.is_active:
                    raise RuntimeError(f'Order #{order_id} is missing server')
                if service and not ((order.pricing_meta or {}).get('miniapp_renewal') == service.id and service.server_id == plan.server_id) and not await renewal_plan_allowed(session, service, plan, persist_fallback=True):
                    raise RuntimeError(
                        f'Order #{order_id} renewal plan does not belong to the service purchase category'
                    )

                buyer_chat_id = int(user.telegram_id)
                buyer_is_admin = buyer_chat_id in settings.admin_ids
                order_amount_irt = int(order.amount_irt or 0)
                plan_title = plan.title
                plan_volume_gb = plan.volume_gb
                plan_duration_days = plan.duration_days
                server_type_value = server.server_type if server else 'xui'
                server_meta_value = dict(server.meta or {}) if server else {}

                username = (
                    order.payment_method.split(':', 1)[1].split(':discount:', 1)[0]
                    if order.payment_method and (order.payment_method.startswith('card:') or order.payment_method.startswith('crypto:'))
                    else f'user{user.telegram_id}_{order.id}'
                )
                username = str((order.pricing_meta or {}).get('miniapp_username') or username)
                pending_password = ''
                if (order.pricing_meta or {}).get('miniapp_password'):
                    from app.core.security import decrypt_text
                    pending_password = decrypt_text(order.pricing_meta['miniapp_password'])
                if server and server.server_type == 'mikrotik' and (order.external_invoice_url or '').startswith('mtpass:'):
                    pending_password = (order.external_invoice_url or '')[7:]

                is_renewal_order = bool(service and order.service_id)

                manual = meta.get('manual_sanaei')
                if manual:
                    # Use the normal paid/commission/delivery transaction, never call a panel mutation.
                    if (not is_renewal_order or server.server_type != 'xui'
                            or manual['service_id'] != service.id or manual['server_id'] != server.id
                            or manual['plan_id'] != plan.id or manual['email'] != (service.xui_email or service.client_username)):
                        raise RuntimeError('Manual renewal target changed')
                    service.plan_id = plan.id
                    service.total_bytes = manual['total']
                    service.used_bytes = manual['used']
                    service.traffic_baseline_bytes = 0
                    service.expires_at = datetime.fromisoformat(manual['expires']) if manual['expires'] else None
                    service.is_active = True
                    service.disabled_at = service.disabled_reason = service.disabled_last_notified_at = None
                    service.disabled_notify_count = 0
                    sub_link = service.sub_link
                elif is_renewal_order:
                    building_username = service.client_username or service.xui_email or username
                    if not order.checkout_key:await send_buyer_notice(bot, buyer_chat_id, service_building_text(building_username, plan.title, plan.volume_gb, plan.duration_days, action='تمدید'))
                    invoking = True
                    if server.server_type == 'xui':
                        renew_result = await XuiService().renew_client_on_plan(server, plan, service.xui_email, current_inbound_ids=list(service.inbound_ids or []))
                        renewed_inbound_ids = list((renew_result or {}).get('inbound_ids') or [])
                        if renewed_inbound_ids:
                            service.inbound_ids = renewed_inbound_ids
                    elif server.server_type == 'mikrotik':
                        renew_result = await MikroTikService().renew_user(
                            server,
                            service.xui_email or service.client_username,
                            volume_gb=plan.volume_gb,
                            expire_days=plan.duration_days,
                            previous_used_bytes=service.used_bytes,
                        )
                        service.traffic_baseline_bytes = int(renew_result.get('_traffic_baseline_bytes') or 0)
                    if server.server_type in {'pasarguard','nx', 'rebecca'}:
                        renewed = await PasarGuardService().renew_user_on_plan(server, plan, service.xui_email or service.client_username)
                        if renewed.get('sub_link'):service.sub_link=renewed['sub_link']
                        if renewed.get('uuid'):service.xui_uuid=str(renewed['uuid'])
                        if renewed.get('inbound_ids'):service.inbound_ids=list(renewed['inbound_ids'])
                    service.plan_id = plan.id
                    service.total_bytes = 0 if bool(getattr(plan,'is_unlimited',False)) else plan.volume_gb * 1024**3
                    service.used_bytes = 0
                    if server.server_type in {'nx', 'rebecca'}:
                        service.total_bytes=int(renewed['data_limit']);service.used_bytes=int(renewed['used_traffic'])
                    if server.server_type != 'mikrotik':
                        service.traffic_baseline_bytes = 0
                    service.expires_at = datetime.utcnow() + timedelta(days=plan.duration_days) if plan.duration_days else None
                    service.is_active = True
                    service.disabled_at = None
                    service.disabled_reason = None
                    service.disabled_notify_count = 0
                    service.disabled_last_notified_at = None
                    sub_link = service.sub_link
                else:
                    if not order.checkout_key:await send_buyer_notice(bot, buyer_chat_id, service_building_text(username, plan.title, plan.volume_gb, plan.duration_days))
                    invoking = True
                    service, sub_link = await build_service(session, user, server, plan, username, password=(pending_password or None))

                service_username = service.client_username or service.xui_email
                service_sub_link = sub_link
                service_id = service.id
                service_password = service.xui_uuid if (server.server_type == 'mikrotik') else None
                service_expires_at = service.expires_at
                order = await session.get(Order, order_id, with_for_update=True, populate_existing=True)
                if (order.pricing_meta or {}).get('work_token') != attempt or order.status != 'processing':
                    raise RuntimeError('Order claim changed')
                if (order.external_invoice_url or '').startswith('mtpass:'):
                    order.external_invoice_url = None
                if (order.pricing_meta or {}).get('miniapp_password'):
                    saved_meta=dict(order.pricing_meta);saved_meta.pop('miniapp_password',None);order.pricing_meta=saved_meta
                order.status = 'paid'
                if settings.receipts_enabled:
                    from app.receipts.matching import mark_confirmed
                    await mark_confirmed(session, order)
                completed_meta = dict(order.pricing_meta or {})
                completed_meta.pop('receipt_last_failure', None)
                completed_meta.update(work_stage='done', delivery_pending=True, delivery_at=datetime.utcnow().isoformat())
                order.pricing_meta = completed_meta
                order.service_id = service.id
                if not (is_renewal_order and completed_meta.get('wallet_reserved')):
                    try:
                        async with session.begin_nested():
                            commission_amount = await apply_purchase_commission(session, user, int(order.amount_irt or 0), bot, server.server_type, order_id=order.id)
                    except Exception:
                        session.info.pop('referral_notices', None)
                        order.pricing_meta = {**completed_meta, 'commission_pending': True}
                await session.commit()
                paid_committed = True
                await notify_commissions(session, bot)
            except Exception:
                await session.rollback()
                raise

        await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, approved_only_keyboard('✅ رسید تایید شد.', order_id=order_id))
        if not order.receipt_file_id and (order.pricing_meta or {}).get('miniapp_method')!='bridge':
            await notify_paid_order(bot,order_id,event='✅ خرید/تمدید انجام شد')

        if is_renewal_order and not order.checkout_key:
            delivered_message = await send_renewal_confirmation(
                bot,
                buyer_chat_id,
                username=service_username,
                plan_title=plan_title,
                volume_gb=plan_volume_gb,
                duration_days=plan_duration_days,
                expires_at=service_expires_at,
                server_type=server_type_value,
                amount_irt=order_amount_irt,
            )
        else:
            delivered_message = await send_service_card(
                bot,
                buyer_chat_id,
                service_username,
                plan_title,
                plan_volume_gb,
                plan_duration_days,
                service_sub_link,
                is_test=False,
                allow_happ=True,
                service_id=service_id,
                server_type=server_type_value,
                password=service_password,
                l2tp_server=server_meta_value.get('l2tp_server'),
                l2tp_ipsec_secret=server_meta_value.get('l2tp_ipsec_secret'),
            )

        evidence = delivery_evidence(delivered_message)
        buyer_notified = True
        async with SessionLocal() as delivered_session:
            delivered_order=await delivered_session.get(Order,order_id,with_for_update=True)
            delivered_order.pricing_meta={**(delivered_order.pricing_meta or {}), **evidence}
            await delivered_session.commit()
            delivery_recorded = True
        if evidence['attachment_pending']:
            import logging as diagnostic_logging
            diagnostic_logging.getLogger(__name__).error('Attachment delivery incomplete order_id=%s', order_id)
            await send_admin_notice(bot, admin_chat_id, f'⚠️ سفارش #{order_id} پرداخت شد. متن تحویل شد ولی ارسال فایل تأیید نشد. از صندوق رسیدها فقط فایل را دوباره بفرستید.')
            return

        admin_text = (
            ('✅ رسید تایید شد و پیام تایید تمدید برای خریدار ارسال شد.\n\n' if is_renewal_order else '✅ رسید تایید شد و سرویس فقط برای خریدار ارسال شد.\n\n')
            + f'👤 خریدار: {buyer_chat_id}\n'
            f'📦 پلن: {plan_title}\n'
            f'🔐 کانفیگ: {service_username}'
        )
        await send_admin_notice(bot, admin_chat_id, admin_text)
        if admin_chat_id and admin_chat_id != buyer_chat_id:
            await send_home(bot, admin_chat_id, True)

    except Exception as exc:
        order_is_paid = paid_committed
        if not paid_committed:
            try:
                async with SessionLocal() as session:
                    order = await session.get(Order, order_id, with_for_update=True)
                    if order and order.status == 'paid':
                        order_is_paid = True
                    elif order and order.status == 'processing' and (order.pricing_meta or {}).get('work_token') == attempt:
                        from app.services.receipt_status import receipt_failure_reason
                        order.status = 'failed'
                        meta = dict(order.pricing_meta or {})
                        review = bool(meta.get('manual_sanaei')) or (invoking and not str(exc).startswith('Required inbound memberships are missing:')) or not order.receipt_file_id
                        meta.update(work_stage='review' if review else 'failed', work_at=datetime.utcnow().isoformat())
                        meta['receipt_last_failure'] = {'reason': receipt_failure_reason(exc), 'at': datetime.utcnow().isoformat()}
                        if isinstance(exc, SanaeiNodeApplyUnconfirmed):
                            meta['sanaei_node_review'] = {'operation': exc.operation, 'nodes': list(exc.nodes), 'nonce': secrets.token_urlsafe(9)}
                        order.pricing_meta = meta
                        await session.commit()
            except Exception:
                pass

        if order_is_paid:
            await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, approved_only_keyboard('✅ رسید تایید شد.', order_id=order_id))
            stage = 'admin_menu' if delivery_recorded else 'record_delivery' if buyer_notified else 'buyer_delivery'
            await report_bot_error(bot, exc, context=f'Background admin approval delivery failed after paid order_id={order_id} stage={stage}')
            if buyer_notified:
                detail = ('پیام خریدار ارسال و ثبت شد، اما نمایش منوی مدیر با خطا مواجه شد.' if delivery_recorded
                          else 'پیام خریدار ارسال شد، اما ثبت وضعیت ارسال با خطا مواجه شد.')
            else:
                detail = 'ارسال پیام نهایی به خریدار تأیید نشد. وضعیت تحویل سرویس را بررسی کنید.'
            await send_admin_notice(bot, admin_chat_id,
                                    f'⚠️ سفارش #{order_id} پرداخت شده است. {detail}\n'
                                    'برای این سفارش دوباره سرویس نسازید یا تمدید نکنید.')
            return

        if isinstance(exc, SanaeiNodeApplyUnconfirmed):
            await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, sanaei_review_keyboard(order_id))
            await report_bot_error(bot, exc, context=f'Background admin approval service provisioning failed order_id={order_id}')
            await send_admin_notice(bot, admin_chat_id, f'⚠️ سفارش #{order_id} نیازمند بررسی دستی سنایی است.\n{exc.review_message}\nتلاش مجدد عادی غیرفعال است.', reply_markup=sanaei_review_keyboard(order_id))
            if buyer_chat_id and not (order and order.checkout_key):
                await send_buyer_notice(bot, buyer_chat_id, '✅ رسید شما ثبت شده است.\n' + exc.user_message)
            return
        if review:
            from app.receipts.telegram_sync import keyboard
            kb = keyboard('attention', order_id)
            await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, kb)
            await report_bot_error(bot, exc, context=f'Background admin approval reconciliation required order_id={order_id}')
            await send_admin_notice(bot, admin_chat_id, f'⚠️ سفارش #{order_id} نیازمند بررسی نتیجه در پنل است. ساخت یا تمدید دوباره مسدود شد.', reply_markup=kb)
            if buyer_chat_id:
                await send_buyer_notice(bot, buyer_chat_id, f'سفارش #{order_id} در دست بررسی است. دوباره پرداخت نکنید.')
            return
        await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, failed_retry_keyboard(order_id, is_renewal=is_renewal_order))
        await report_bot_error(bot, exc, context=f'Background admin approval service provisioning failed order_id={order_id}')
        await send_admin_notice(
            bot,
            admin_chat_id,
            (('❌ رسید تایید شد، اما تمدید سرویس روی پنل با خطا مواجه شد.\n\n' if is_renewal_order else '❌ رسید تایید شد، اما خرید جدید روی پنل با خطا مواجه شد.\n\n')
            + f'شماره سفارش: #{order_id}\n'
            + ('دکمه «تلاش مجدد تمدید» روی همان رسید فعال شد. ' if is_renewal_order else 'دکمه «تلاش مجدد خرید جدید» روی همان رسید فعال شد. ')
            + 'پیش از تلاش مجدد، وضعیت سرویس را بررسی کنید.')
        )
        if buyer_chat_id and not (order and order.checkout_key):
            await send_buyer_notice(
                bot,
                buyer_chat_id,
                (('✅ رسید شما تایید شد، اما تمدید سرویس با مشکل موقت مواجه شده است.\n' if is_renewal_order else '✅ رسید شما تایید شد، اما خرید جدید با مشکل موقت مواجه شده است.\n')
                + 'پشتیبانی در حال بررسی است و نتیجه از همین ربات اطلاع‌رسانی می‌شود.')
            )


async def verified_renewal(server, svc, plan, order):
    """Read the primary only. The owner separately attests downstream node state."""
    if not server or server.server_type != 'xui' or not server.is_active or svc.user_id != order.user_id:
        raise ValueError('Wrong renewal target')
    email = svc.xui_email or svc.client_username
    found = await XuiService().find_client_any(server, email, exhaustive=True)
    client = found['client']
    traffic = found.get('traffic') or {}
    quota = 0 if plan.is_unlimited else int(plan.volume_gb * 1024**3)
    expiry = int(client['expiryTime'])
    expires = datetime.utcfromtimestamp(expiry / 1000) if expiry else None
    if (not email or client.get('email') != email or client.get('enable') not in (True, 'true', '1')
            or (svc.xui_uuid and client.get('id') != svc.xui_uuid)
            or int(client['totalGB']) != quota or bool(expiry) != bool(plan.duration_days)
            or (expires and (expires <= datetime.utcnow() or
                expires < order.created_at + timedelta(days=plan.duration_days, minutes=-2)))):
        raise ValueError('Primary panel does not match the renewal')
    return dict(service_id=svc.id, server_id=server.id, email=email, plan_id=plan.id,
                total=quota, used=int(traffic.get('up') or 0) + int(traffic.get('down') or 0),
                expires=expires.isoformat(timespec='seconds') if expires else None)


@router.callback_query(F.data.startswith('order:node_review:'))
async def sanaei_node_review_cb(callback: CallbackQuery):
    oid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        order = await session.get(Order, oid)
        review = (order.pricing_meta or {}).get('sanaei_node_review') if order else None
        if not order or not can_review_order(callback.from_user.id, order) or order.status != 'failed' or not review:
            await safe_callback_answer(callback, 'سفارش نیازمند بررسی نیست یا دسترسی ندارید.', show_alert=True)
            return
        svc = await session.get(ClientService, order.service_id) if order.service_id else None
        plan = await session.get(Plan, order.plan_id) if order.plan_id else None
        server = await session.get(Server, svc.server_id) if svc else None
        is_renewal = bool(svc and plan and server and server.server_type == 'xui'
                          and svc.user_id == order.user_id and order.payment_method.startswith(
                              ('renew:', 'wallet_renew', 'discount_renew')))
    nodes = ', '.join(map(str, review.get('nodes', [])[:30])) or 'نامشخص'
    text = (f'🔎 بازبینی سفارش #{oid} · نودهای تأییدنشده: {nodes}\n'
            'وضعیت واقعی را روی پنل اصلی و تمام نودها بررسی کنید.\n')
    rows = []
    if is_renewal:
        text += (f'سرویس #{svc.id} · {svc.xui_email or svc.client_username} · {plan.title}\n'
                 'فقط پس از تأیید حجم، تاریخ، گروه و اینباندها روی همه نودها، تمدید انجام‌شده را ثبت کنید.\n')
        try:
            snapshot = await verified_renewal(server, svc, plan, order)
        except Exception:
            text += 'تطبیق پنل اصلی ناموفق بود. اطلاعات را بررسی و دوباره بازبینی کنید.\n'
        else:
            text += f"انقضای پنل اصلی (UTC): {snapshot['expires'] or 'نامحدود'}\n"
            if callback.from_user.id in settings.admin_ids:
                rows.append([InlineKeyboardButton(text='✅ همه نودها را بررسی کردم · ثبت بدون تمدید مجدد',
                    callback_data=f'order:approve:node_done:{review["nonce"]}:{oid}')])
    text += 'تلاش مجدد فقط در صورت عدم اعمال یا بازگردانی کامل عملیات قبلی مجاز است.'
    rows.extend([
        [InlineKeyboardButton(text='🔎 بازبینی دوباره', callback_data=f'order:node_review:{oid}')],
        [InlineKeyboardButton(text='↻ عدم اعمال را بررسی کردم · تلاش مجدد',
                              callback_data=f'order:approve:node_checked:{review["nonce"]}:{oid}')],
    ])
    await callback.message.answer(text, parse_mode=None, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith('order:approve:'))
async def approve_order_cb(callback: CallbackQuery):
    oid = int(callback.data.split(':')[-1])
    bot = callback.message.bot if callback.message else getattr(callback, 'bot', None)
    admin_chat_id = callback.message.chat.id if callback.message else callback.from_user.id
    admin_receipt_chat_id = callback.message.chat.id if callback.message else None
    admin_receipt_message_id = callback.message.message_id if callback.message else None

    async with SessionLocal() as session:
        order = await session.get(Order, oid, with_for_update=True)
        if not order:
            await mark_message_status(callback, '❌ سفارش پیدا نشد.')
            await safe_callback_answer(callback, 'سفارش پیدا نشد.', show_alert=True)
            return
        if not can_review_order(callback.from_user.id, order):
            await safe_callback_answer(callback, 'شما مسئول تایید این سفارش نیستید.', show_alert=True)
            return

        if (needs_review(order) and not (order.pricing_meta or {}).get('sanaei_node_review')) or order.payment_method.startswith('wallet_topup:'):
            await safe_callback_answer(callback, 'ابتدا وضعیت سفارش را در صندوق بررسی کنید.', show_alert=True)
            return
        if order.status in ('waiting_receipt', 'failed') and not order.receipt_file_id and not (order.pricing_meta or {}).get('sanaei_node_review'):
            await safe_callback_answer(callback, 'هنوز رسیدی برای این سفارش ارسال نشده است.', show_alert=True)
            return

        is_renewal = bool((order.payment_method or '').startswith('renew:') and order.service_id)
        operation_name = 'تمدید' if is_renewal else 'خرید جدید'

        if order.status == 'paid':
            await mark_message_status(callback, '✅ رسید تایید شد.')
            await safe_callback_answer(callback, 'این سفارش قبلاً انجام شده است.', show_alert=True)
            return
        if order.status == 'processing':
            await mark_message_status(callback, f'⏳ {operation_name} در حال انجام است...')
            await safe_callback_answer(callback, f'{operation_name} در حال انجام است.', show_alert=False)
            return
        if order.status in {'rejected', 'cancelled'}:
            await mark_message_status(callback, '❌ این رسید قبلاً رد/لغو شده است.')
            await safe_callback_answer(callback, 'این رسید قبلاً رد یا لغو شده است.', show_alert=True)
            return
        node_review = (order.pricing_meta or {}).get('sanaei_node_review')
        is_review_confirmation = (callback.data or '').startswith('order:approve:node_checked:')
        explicitly_checked = bool(node_review and node_review.get('nonce') and (callback.data or '') == f'order:approve:node_checked:{node_review["nonce"]}:{oid}')
        manual = (callback.data or '').startswith('order:approve:node_done:')
        snapshot = None
        if manual:
            if (not node_review or not node_review.get('nonce') or order.status != 'failed'
                    or callback.from_user.id not in settings.admin_ids or not order.service_id
                    or not order.payment_method.startswith(('renew:', 'wallet_renew', 'discount_renew'))
                    or callback.data != f'order:approve:node_done:{node_review["nonce"]}:{oid}'):
                return await safe_callback_answer(callback, 'تأیید دستی معتبر نیست.', show_alert=True)
            try:
                svc = await session.get(ClientService, order.service_id, with_for_update=True)
                server = await session.get(Server, svc.server_id)
                plan = await session.get(Plan, order.plan_id)
                snapshot = await verified_renewal(server, svc, plan, order)
            except Exception:
                return await safe_callback_answer(callback, 'وضعیت پنل قابل تأیید نیست. سفارش تغییر نکرد.', show_alert=True)
        if node_review and not explicitly_checked and not manual:
            await safe_callback_answer(callback, 'ابتدا وضعیت نودها را دستی بررسی کنید.', show_alert=True)
            await edit_admin_receipt_keyboard(bot, admin_receipt_chat_id, admin_receipt_message_id, sanaei_review_keyboard(oid))
            return
        if is_review_confirmation and not explicitly_checked:
            await safe_callback_answer(callback, 'این تأیید بررسی دیگر معتبر نیست.', show_alert=True)
            return
        if order.status not in {'waiting_receipt', 'failed'}:
            await mark_message_status(callback, f'⚠️ وضعیت سفارش: {order.status}')
            await safe_callback_answer(callback, f'وضعیت سفارش: {order.status}', show_alert=True)
            return

        from app.receipts.matching import reserve_manual_reference
        if order.receipt_file_id and not await reserve_manual_reference(session,order):
            await safe_callback_answer(callback,'شناسهٔ پیگیری قبلاً مصرف شده است.',show_alert=True)
            return
        order.status = 'processing'
        meta = dict(order.pricing_meta or {})
        meta = queued(meta, work_actor=admin_chat_id, receipt_chat=admin_receipt_chat_id,
                      receipt_message=admin_receipt_message_id)
        meta['receipt_processing_started_at'] = datetime.utcnow().isoformat()
        if explicitly_checked or manual:
            if manual:
                meta['manual_sanaei'] = {**snapshot, 'actor': callback.from_user.id, 'nodes': node_review.get('nodes', [])}
            meta.pop('miniapp_needs_review', None)
            meta.pop('sanaei_node_review', None)
            meta['sanaei_node_review_checked_at'] = datetime.utcnow().isoformat()
        order.pricing_meta = meta
        await session.commit()

    await safe_callback_answer(callback, f'رسید تایید شد؛ {operation_name} در پس‌زمینه شروع شد.', show_alert=False)
    await edit_admin_receipt_keyboard(
        bot,
        admin_receipt_chat_id,
        admin_receipt_message_id,
        processing_only_keyboard(f'⏳ {operation_name} در حال انجام...'),
    )

    asyncio.create_task(process_approved_order_background(
        oid,
        bot,
        admin_chat_id=admin_chat_id,
        admin_receipt_chat_id=admin_receipt_chat_id,
        admin_receipt_message_id=admin_receipt_message_id,
    ))


@router.callback_query(F.data.startswith('order:reject:'))
async def reject_order_cb(callback: CallbackQuery, state: FSMContext):
    oid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        order = await session.get(Order, oid)
        if not order:
            await mark_message_status(callback, '❌ سفارش پیدا نشد.')
            await safe_callback_answer(callback, 'سفارش پیدا نشد.', show_alert=True)
            return
        if not can_review_order(callback.from_user.id, order):
            await safe_callback_answer(callback, 'شما مسئول بررسی این سفارش نیستید.', show_alert=True)
            return
        if needs_review(order) or not order.receipt_file_id or order.payment_method.startswith('wallet_topup:'):
            await safe_callback_answer(callback, 'ابتدا وضعیت سفارش را در صندوق بررسی کنید.', show_alert=True)
            return
        if order.status == 'paid':
            await mark_message_status(callback, '✅ این رسید قبلاً تایید شده است.')
            await safe_callback_answer(callback, 'این رسید قبلاً تایید شده است.', show_alert=True)
            return
        if order.status == 'processing':
            await mark_message_status(callback, '⏳ سرویس در حال ساخت است.')
            await safe_callback_answer(callback, 'در زمان ساخت امکان رد رسید نیست.', show_alert=True)
            return
        if order.status == 'rejected':
            await mark_message_status(callback, '❌ رسید رد شد')
            await safe_callback_answer(callback, 'این رسید قبلاً رد شده است.', show_alert=True)
            return

    from app.bot.rejection import prompt
    await prompt(callback, state, OrderReceiptReject.reason, 'order', oid,
        f"""✍️ دلیل رد رسید سفارش #{oid} را بنویسید.

همین متن برای کاربر ارسال و در سابقه سفارش ذخیره می‌شود.""",
        f'order:approve:{oid}',
        reject_order_id=oid,
        reject_receipt_chat_id=(callback.message.chat.id if callback.message else callback.from_user.id),
        reject_receipt_message_id=(callback.message.message_id if callback.message else None),
    )
    await safe_callback_answer(callback, 'دلیل رد را به‌صورت پیام ارسال کنید.', show_alert=False)


@router.message(OrderReceiptReject.reason)
async def reject_order_reason(message: Message, state: FSMContext):
    reason = (message.text or '').strip()
    if not reason:
        await message.answer('❌ دلیل رد نمی‌تواند خالی باشد. لطفاً متن دلیل را ارسال کنید.')
        return
    if len(reason) > 1500:
        await message.answer('❌ متن دلیل خیلی طولانی است. حداکثر ۱۵۰۰ کاراکتر ارسال کنید.')
        return

    data = await state.get_data()
    oid = int(data.get('reject_order_id') or 0)
    receipt_chat_id = data.get('reject_receipt_chat_id')
    receipt_message_id = data.get('reject_receipt_message_id')
    async with SessionLocal() as session:
        order = await session.get(Order, oid, with_for_update=True)
        if not order:
            await state.clear()
            await message.answer('❌ سفارش پیدا نشد.')
            return
        if not can_review_order(message.from_user.id, order):
            await state.clear()
            await message.answer('❌ شما مسئول بررسی این سفارش نیستید.')
            return
        if needs_review(order) or not order.receipt_file_id or order.payment_method.startswith('wallet_topup:'):
            await state.clear()
            await message.answer('ابتدا وضعیت سفارش را در صندوق بررسی کنید.')
            return
        if order.status == 'paid':
            await state.clear()
            await edit_admin_receipt_keyboard(message.bot, receipt_chat_id, receipt_message_id, status_only_keyboard('✅ رسید تایید شد'))
            await message.answer('این رسید قبلاً تایید شده است.')
            return
        if order.status == 'processing':
            await state.clear()
            await edit_admin_receipt_keyboard(message.bot, receipt_chat_id, receipt_message_id, status_only_keyboard('⏳ سرویس در حال ساخت است'))
            await message.answer('سرویس در حال ساخت است و رسید قابل رد نیست.')
            return
        if order.status == 'rejected':
            await state.clear()
            await edit_admin_receipt_keyboard(message.bot, receipt_chat_id, receipt_message_id, status_only_keyboard('❌ رسید رد شد'))
            await message.answer('این رسید قبلاً رد شده است.')
            return
        user = await session.get(User, order.user_id)
        plan = await session.get(Plan, order.plan_id) if order.plan_id else None
        if order.status == 'cancelled':
            await state.clear()
            await message.answer('این سفارش قبلاً لغو شده است.')
            return
        await release_order_discount_usage(session, order, 'rejected')
        order.status = 'rejected'
        order.rejection_reason = reason
        order.rejected_by = message.from_user.id
        order.rejected_at = datetime.utcnow()
        await session.commit()

    await edit_admin_receipt_keyboard(
        message.bot, receipt_chat_id, receipt_message_id, status_only_keyboard('❌ رسید رد شد')
    )
    if user and not order.checkout_key:
        kind = 'تمدید سرویس' if (order.payment_method or '').startswith('renew:') else 'خرید سرویس'
        rejection_text = (
            f"""❌ رسید شما رد شد.

🧾 شماره سفارش: #{oid}
📌 نوع درخواست: {kind}
📦 تعرفه: {plan.title if plan else '-'}
💰 مبلغ: {int(order.amount_irt or 0):,} تومان

📝 دلیل رد:
{reason}"""
        )
        await message.bot.send_message(
            user.telegram_id,
            rejection_text,
            reply_markup=success_home_keyboard(),
        )
    await state.clear()
    try:
        await message.delete()
    except Exception:
        pass
    await send_home(message.bot, message.from_user.id, True)


def query_home_keyboard(back_cb: str = 'back:main') -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[back_button(back_cb)]])


def query_result_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [back_button('menu:query')],
        [InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')],
    ])


def _query_server_label(server: Server) -> str:
    meta = server.meta or {}
    name = str(meta.get('display_name') or server.name or '').strip()
    if server.server_type == 'mikrotik':
        router = str(meta.get('router_name') or server.username or '').strip()
        return f'{name} ({router})' if router and router not in name else name
    return name


def _query_needs_password(server: Server) -> bool:
    meta = server.meta or {}
    protocol = str(meta.get('default_protocol') or '').lower()
    return server.server_type in ('mikrotik', 'openvpn', 'l2tp') or protocol in ('openvpn', 'l2tp')


async def _query_public_servers(session) -> list[Server]:
    rows = (await session.execute(select(Server).where(Server.is_active == True).order_by(Server.id.asc()))).scalars().all()
    return [s for s in rows if ((s.meta or {}).get('scope') or 'public') in ('public', 'all')]


async def _query_public_servers_by_type(session, stype: str) -> list[Server]:
    # V2Ray Service Type can list both Sanaei and PasarGuard; the eventual
    # per-server lookup still uses the concrete server.server_type.
    rows = (await session.execute(
        select(Server).where(Server.is_active == True).order_by(Server.id.asc())
    )).scalars().all()
    return public_provider_servers(rows, stype, active_only=True)


def query_category_group_callback(index: str | int) -> str:
    return f'query:catgrp:{index}'


async def _query_prompt_username(callback: CallbackQuery, state: FSMContext, server_ids: list[int], *, back_cb: str = 'menu:query') -> None:
    async with SessionLocal() as session:
        servers = (await session.execute(select(Server).where(Server.id.in_(server_ids), Server.is_active == True))).scalars().all() if server_ids else []
    if not servers:
        await ui_callback_message(callback, 'برای این نوع سرویس، سرور فعالی جهت استعلام پیدا نشد.', reply_markup=query_home_keyboard(back_cb))
        await safe_callback_answer(callback)
        return
    server_type = (await state.get_data()).get('server_type') or (servers[0].server_type if servers else '')
    await state.update_data(
        query_server_ids=[s.id for s in servers],
        server_id=None,
        needs_password=False,
        server_type=server_type,
    )
    await state.set_state(QueryClient.username)
    if server_type == 'mikrotik':
        text = (
            '👤 یوزرنیم سرویس OpenVPN / MikroTik را ارسال کنید.\n\n'
            'ربات فقط داخل سرورهای متصل به همین نوع سرویس جست‌وجو می‌کند و بعد از پیدا شدن، مشخصات کامل کانفیگ را نمایش می‌دهد.'
        )
    else:
        text = (
            '👤 یوزرنیم اختصاصی V2Ray را ارسال کنید.\n\n'
            'ربات فقط داخل سرورهای متصل به همین نوع سرویس جست‌وجو می‌کند و بعد از پیدا شدن، مشخصات کامل کانفیگ را نمایش می‌دهد.'
        )
    await ui_callback_message(callback, text, reply_markup=query_home_keyboard(back_cb))
    await safe_callback_answer(callback)


def _openvpn_expire_value(local: ClientService | None, remote: dict | None):
    remote_exp = _remote_value(remote, 'expire_at', 'expires_at', 'expiry', 'expiration', 'valid_until')
    return remote_exp or (local.expires_at if local else None)

def _openvpn_active(local: ClientService | None, remote: dict | None) -> bool:
    if isinstance(remote, dict):
        if bool(remote.get('disabled') or remote.get('expired')):
            return False
        if 'enabled' in remote:
            return bool(remote.get('enabled'))
        if 'active' in remote:
            return bool(remote.get('active'))
    return bool(local.is_active) if local else True

def _openvpn_result_text(server: Server, username: str, password: str, local: ClientService | None, plan: Plan | None, remote: dict | None = None) -> str:
    local_total = int(local.total_bytes or 0) if local else 0
    local_used = int(local.used_bytes or 0) if local else 0
    used = _remote_used_bytes(remote) if remote else local_used
    if remote and used <= 0 and local_used > 0:
        used = local_used
    total = _remote_total_bytes(remote, local_total) if remote else local_total
    remaining = _remote_remaining_bytes(remote, total, used) if remote else max(total - used, 0) if total else None
    active = _openvpn_active(local, remote)
    status_icon = '🟢' if active else '🔴'
    status_text = 'فعال' if active else 'غیرفعال'
    expires_at = _openvpn_expire_value(local, remote)
    password_text = password or (local.xui_uuid if local and local.xui_uuid else '-')
    lines = [
        '✅ مشخصات سرویس OpenVPN / MikroTik پیدا شد',
        '╭━━━━━━━━━━━━━━━━━━━━╮',
        f'│ 🖥 سرور: {_query_server_label(server)}',
        f'│ 👤 Username: {username}',
        f'│ 🔐 Password: {password_text}',
        f'│ {status_icon} وضعیت: {status_text}',
        f'│ 📦 پلن: {plan.title if plan else "نامشخص"}',
        f'│ ⏳ انقضا: {fa_date(expires_at) if expires_at else "نامحدود"}',
        '│',
        '│ 📊 وضعیت حجم و مصرف',
    ]
    lines += _usage_lines(total, used, remaining)
    if remote:
        lines += [
            '│',
            f'│ 🌐 IP ریموت: {remote.get("remote_address") or remote.get("ip") or "-"}',
            f'│ 🔌 آنلاین: {"بله" if remote.get("online") else "خیر"}',
            f'│ 🚦 وضعیت پنل: {"غیرفعال" if remote.get("disabled") else "فعال"}',
            f'│ ⚡ سرعت صف: {remote.get("queue_max_limit") or remote.get("rate_limit") or "-"}',
        ]
    if local and local.sub_link:
        lines.append(f'│ 🔗 لینک/فایل: {local.sub_link}')
    lines += ['╰━━━━━━━━━━━━━━━━━━━━╯']
    return '\n'.join(lines)


def _client_username_match(username: str):
    return (
        (ClientService.client_username == username)
        | (ClientService.xui_email == username)
        | (ClientService.xui_uuid == username)
    )


async def _find_local_query_service(session, server_ids: list[int], username: str) -> ClientService | None:
    if not server_ids or not username:
        return None
    return (await session.execute(
        select(ClientService)
        .where(ClientService.server_id.in_(server_ids), _client_username_match(username))
        .order_by(ClientService.is_active.desc(), ClientService.id.desc())
    )).scalars().first()


async def _render_local_query_service(session, server: Server, local: ClientService, username: str, password: str = '') -> str:
    plan = await session.get(Plan, local.plan_id) if local and local.plan_id else None
    if server.server_type == 'mikrotik':
        remote = None
        try:
            remote = await MikroTikService().get_user(server, local.client_username or username)
        except Exception:
            remote = None
        return _openvpn_result_text(server, local.client_username or username, password, local, plan, remote)

    used = int(local.used_bytes or 0)
    total = int(local.total_bytes or 0)
    active = bool(local.is_active)
    uuid = local.xui_uuid or None
    if server.server_type in {'pasarguard','nx', 'rebecca'}:
        try:
            pg_user = await PasarGuardService().get_user(server, local.client_username or username)
        except Exception:
            pg_user = None
        if pg_user:
            used = int(pg_user.get('used_bytes') or used)
            total = int(pg_user.get('total_bytes') or total)
            active = bool(pg_user.get('enabled', active))
            uuid = str(pg_user.get('id') or uuid or '')
    try:
        found = await XuiService().find_client_any(server, local.xui_email or local.client_username or username) if server.server_type == 'xui' else None
    except Exception:
        found = None
    if found:
        c = found.get('client', {}) or {}
        tr = found.get('traffic') or {}
        up = int(tr.get('up', 0) or 0)
        down = int(tr.get('down', 0) or 0)
        remote_total = int(tr.get('total', c.get('totalGB', 0)) or 0)
        used = (up + down) or used
        total = remote_total or total
        active = bool(c.get('enable', active))
        uuid = c.get('id') or uuid
    return pretty_config_result(
        username=local.client_username or local.xui_email or username,
        active=active,
        plan_title=plan.title if plan else 'نامشخص',
        created_at=fa_date(local.created_at, empty='-') if local.created_at else '-',
        expires_at=fa_date(local.expires_at) if local.expires_at else 'نامحدود',
        total=total,
        used=used,
        uuid=uuid,
    )


async def _process_query_lookup(message: Message, state: FSMContext, password: str = '') -> None:
    data = await state.get_data()
    selected_server_id = int(data.get('server_id') or 0)
    if selected_server_id:
        server_ids = [selected_server_id]
    else:
        server_ids = [int(x) for x in (data.get('query_server_ids') or []) if str(x).isdigit()]
    username = extract_key(str(data.get('username') or message.text or ''))
    result_text = ''
    if not server_ids:
        await state.clear()
        await ui_message(message, 'برای استعلام، اول نوع سرویس کانفیگ را انتخاب کنید.', reply_markup=query_home_keyboard())
        return

    async with SessionLocal() as session:
        servers = (await session.execute(
            select(Server).where(Server.id.in_(server_ids), Server.is_active == True).order_by(Server.id.asc())
        )).scalars().all()
        server_map = {s.id: s for s in servers}
        if not servers:
            await state.clear()
            await ui_message(message, 'برای این نوع سرویس، سرور فعالی پیدا نشد. لطفاً دوباره تلاش کنید.', reply_markup=query_home_keyboard())
            return

        # First, use the bot database to find the exact server already connected to this username.
        # This prevents searching unrelated servers and makes the lookup follow the user's chosen service type.
        local = await _find_local_query_service(session, list(server_map.keys()), username)
        if local and local.server_id in server_map:
            result_text = await _render_local_query_service(session, server_map[local.server_id], local, username, password)
        else:
            # Fallback for configs that exist on the panel but are not stored locally yet.
            for server in servers:
                if server.server_type == 'mikrotik':
                    remote = None
                    try:
                        remote = await MikroTikService().get_user(server, username)
                    except Exception:
                        remote = None
                    if remote:
                        result_text = _openvpn_result_text(server, username, password, None, None, remote)
                        break
                    continue

                if server.server_type in {'pasarguard','nx', 'rebecca'}:
                    try:
                        pg_user = await PasarGuardService().get_user(server, username)
                    except Exception:
                        pg_user = None
                    if pg_user:
                        result_text = pretty_config_result(
                            username=pg_user.get('username') or username,
                            active=bool(pg_user.get('enabled', False)),
                            plan_title='نامشخص',
                            created_at='-',
                            expires_at=str(pg_user.get('expire') or 'نامحدود'),
                            total=int(pg_user.get('total_bytes') or 0),
                            used=int(pg_user.get('used_bytes') or 0),
                            uuid=str(pg_user.get('id') or '') or None,
                        )
                        break
                    continue

                found = None
                try:
                    found = await XuiService().find_client_any(server, username, exhaustive=True) if server.server_type == 'xui' else None
                except Exception:
                    found = None
                if found:
                    c = found.get('client', {}) or {}
                    tr = found.get('traffic') or {}
                    up = int(tr.get('up', 0) or 0)
                    down = int(tr.get('down', 0) or 0)
                    total = int(tr.get('total', c.get('totalGB', 0)) or 0)
                    result_text = pretty_config_result(
                        username=c.get('email') or username or '-',
                        active=bool(c.get('enable', True)),
                        plan_title='نامشخص',
                        created_at='-',
                        expires_at='-',
                        total=total or 0,
                        used=(up or 0) + (down or 0),
                        uuid=c.get('id') or None,
                    )
                    break
    await state.clear()
    await ui_message(message, result_text or 'کانفیگ با این یوزرنیم داخل سرورهای متصل به نوع سرویس انتخاب‌شده پیدا نشد.', reply_markup=query_result_keyboard())

@router.callback_query(F.data == CB_QUERY)
async def query_start(callback: CallbackQuery, state: FSMContext):
    async with SessionLocal() as session:
        service_types = await get_public_service_types(session)
        badges = await service_badges(session, service_types)
    await state.clear()
    rows = []
    for kind, label, stype in service_types:
        icon = badges[kind]['badge_emoji']
        rows.append([InlineKeyboardButton(text=f'{icon} {label}', callback_data=f'query:type:{kind}')])
    if not rows:
        rows.append([InlineKeyboardButton(text='فعلاً نوع سرویس فعالی برای استعلام ثبت نشده', callback_data='noop')])
    rows.append([back_button('back:main')])
    await ui_callback_message(callback, 'نوع سرویس کانفیگ را انتخاب کنید:', reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await safe_callback_answer(callback)


@router.callback_query(F.data.startswith('query:type:'))
async def query_pick_type(callback: CallbackQuery, state: FSMContext):
    kind = callback.data.split(':')[-1]
    async with SessionLocal() as session:
        service_types = await get_public_service_types(session)
        matched = next((row for row in service_types if row[0] == kind), None)
        stype = matched[2] if matched else server_type_filter(kind)
        label = matched[1] if matched else ('OpenVPN / MikroTik' if stype == 'mikrotik' else 'V2Ray')
        servers = await _query_public_servers_by_type(session, stype)
        server_ids = [s.id for s in servers]
    await state.update_data(
        query_kind=kind,
        query_service_label=label,
        server_type=stype,
        query_server_ids=server_ids,
        server_id=None,
        needs_password=False,
    )
    if not servers:
        await ui_callback_message(callback, 'برای این نوع سرویس، سرور فعالی جهت استعلام ثبت نشده است.', reply_markup=query_home_keyboard('menu:query'))
        await safe_callback_answer(callback)
        return
    await _query_prompt_username(callback, state, server_ids, back_cb='menu:query')


@router.callback_query(lambda c: (c.data or '').startswith('query:catgrp:') or (c.data or '').startswith('query:cat:'))
async def query_pick_category(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if callback.data.startswith('query:catgrp:'):
        group_key = callback.data.split(':')[-1]
        group_map = data.get('query_category_groups') or {}
        cat_ids = [int(x) for x in group_map.get(str(group_key), []) if str(x).isdigit()]
        back_cb = f'query:type:{data.get("query_kind", "v2ray")}'
    else:
        cat_ids = [int(callback.data.split(':')[-1])]
        back_cb = f'query:type:{data.get("query_kind", "v2ray")}'
    if not cat_ids:
        await ui_callback_message(callback, 'این دسته پیدا نشد. دوباره انتخاب کنید.', reply_markup=query_home_keyboard(back_cb))
        await safe_callback_answer(callback)
        return
    all_server_ids = [int(x) for x in (data.get('query_server_ids') or []) if str(x).isdigit()]
    async with SessionLocal() as session:
        cats = (await session.execute(select(ServerCategory).where(ServerCategory.id.in_(cat_ids)))).scalars().all()
        linked_ids = []
        for cat in cats:
            for sid in category_server_ids(cat):
                if sid in all_server_ids and sid not in linked_ids:
                    linked_ids.append(sid)
        servers = (await session.execute(select(Server).where(Server.id.in_(linked_ids), Server.is_active == True).order_by(Server.id.asc()))).scalars().all() if linked_ids else []
    server_ids = [s.id for s in servers]
    if not server_ids:
        await ui_callback_message(callback, 'برای این دسته سرور فعالی پیدا نشد.', reply_markup=query_home_keyboard(back_cb))
        await safe_callback_answer(callback)
        return
    await state.update_data(query_selected_category_ids=cat_ids, query_server_ids=server_ids, server_id=None)
    await _query_prompt_username(callback, state, server_ids, back_cb=back_cb)


@router.callback_query(F.data.startswith('query:server:'))
async def query_pick_server(callback: CallbackQuery, state: FSMContext):
    sid = int(callback.data.split(':')[-1])
    async with SessionLocal() as session:
        server = await session.get(Server, sid)
    if not server:
        await ui_callback_message(callback, 'سرور انتخاب‌شده پیدا نشد.', reply_markup=query_home_keyboard())
        await safe_callback_answer(callback)
        return
    await state.update_data(server_id=sid, query_server_ids=[sid], needs_password=False, server_type=server.server_type)
    await state.set_state(QueryClient.username)
    text = 'یوزرنیم کانفیگ را ارسال کنید:'
    await ui_callback_message(callback, text, reply_markup=query_home_keyboard('menu:query'))
    await safe_callback_answer(callback)


@router.message(QueryClient.username)
async def query_username(message: Message, state: FSMContext):
    username = extract_key(message.text or '')
    if not username:
        await ui_message(message, 'یوزرنیم معتبر نیست. دوباره ارسال کنید.', reply_markup=query_home_keyboard())
        return
    await state.update_data(username=username)
    await _process_query_lookup(message, state)


@router.callback_query(F.data == 'query:back_username')
async def query_back_to_username(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    server_ids = [int(x) for x in (data.get('query_server_ids') or []) if str(x).isdigit()]
    sid = int(data.get('server_id') or 0)
    if sid and sid not in server_ids:
        server_ids = [sid]
    if not server_ids:
        await query_start(callback, state)
        return
    await _query_prompt_username(callback, state, server_ids, back_cb=f'query:type:{data.get("query_kind", "v2ray")}')


@router.message(QueryClient.password)
async def query_password(message: Message, state: FSMContext):
    await _process_query_lookup(message, state, password=(message.text or '').strip())


async def _bridge_purchase_input(session,user_id,state):
    import uuid
    from app.api.miniapp_checkout import QuoteInput
    data=await state.get_data()
    user=await session.scalar(select(User).where(User.telegram_id==user_id))
    plan=await session.get(Plan,int(data.get('plan_id') or 0))
    if not user or not plan:raise ValueError('خرید را دوباره از انتخاب پلن شروع کنید.')
    selected=(plan.meta or {}).get('custom_selection') or {}
    if selected and (plan.meta or {}).get('custom_owner_id')!=user.id:raise ValueError('این پلن متعلق به شما نیست.')
    body=QuoteInput(plan_id=selected.get('parent_id',plan.id),username=data.get('username') or '',password=data.get('mt_password') or data.get('password') or '',discount_code=data.get('discount_code') or '',volume_gb=selected.get('volume_gb'),duration_days=selected.get('duration_days'))
    return user,body


@router.callback_query(F.data=='pay:bridge')
async def bridge_payment_quote(callback:CallbackQuery,state:FSMContext):
    from app.api.miniapp_checkout import validate_purchase
    from app.services import darvish_bridge as bridge
    import uuid
    try:
        async with SessionLocal() as session:
            user,body=await _bridge_purchase_input(session,callback.from_user.id,state)
            plan,server,name,pricing,amount,discount,card,code=await validate_purchase(session,user,body)
            quote=await bridge.quote(session,amount)
            if not quote:raise ValueError('روش پرداخت درویش بریج غیرفعال است.')
        await state.update_data(bridge_checkout_input=body.model_dump(),bridge_amount=amount,bridge_minor=quote['amount_minor'],bridge_key=str(uuid.uuid4()))
        await edit_or_answer(callback,'🌉 Darvish Bridge\n\nمبلغ دقیق پرداخت: '+quote['display']+'\nپس از تأیید رسید در بریج، سرویس خودکار برای شما ارسال می‌شود.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='تأیید و ساخت فاکتور',callback_data='pay:bridge_confirm')],[InlineKeyboardButton(text='بازگشت',callback_data='pay:back_methods')]]))
    except Exception as exc:
        await edit_or_answer(callback,str(getattr(exc,'detail',None) or exc),reply_markup=back_main_inline())
    await safe_callback_answer(callback)


@router.callback_query(F.data=='pay:bridge_confirm')
async def bridge_payment_confirm(callback:CallbackQuery,state:FSMContext):
    from app.api.miniapp_checkout import CheckoutInput,create_checkout
    from app.services.darvish_bridge import ensure_invoice
    try:
        data=await state.get_data()
        if not data.get('bridge_checkout_input'):raise ValueError('ابتدا مبلغ پرداخت را بررسی کنید.')
        async with SessionLocal() as session:user=await session.scalar(select(User).where(User.telegram_id==callback.from_user.id))
        if not user:raise ValueError('ابتدا /start را بزنید.')
        result=await create_checkout(CheckoutInput(**data['bridge_checkout_input'],key=data['bridge_key'],method='bridge',expected_amount_irt=data['bridge_amount'],expected_bridge_minor=data['bridge_minor']),user)
        link=(result.get('bridge') or {}).get('url')
        if not link:raise ValueError('ساخت فاکتور هنوز کامل نشده است؛ با همین دکمه دوباره تلاش کنید. دوباره پرداخت نکنید.')
        await edit_or_answer(callback,'🌉 فاکتور درویش بریج آماده شد.\nمبلغ: '+result['bridge']['display']+'\nپس از تأیید واریز، سرویس فقط برای خریدار ارسال می‌شود.',reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text='پرداخت و ارسال رسید',url=link)],[back_button('restart:start')]]))
    except Exception as exc:
        await callback.message.answer(str(getattr(exc,'detail',None) or exc))
    await safe_callback_answer(callback)
