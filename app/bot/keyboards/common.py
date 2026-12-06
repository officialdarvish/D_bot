from __future__ import annotations

import asyncio
import time

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from sqlalchemy import select

from app.database.models import Setting
from app.database.defaults import get_setting_value
from app.database.session import SessionLocal

BTN_BUY = 'خرید کانفیگ 🛒'
BTN_MY_SERVICES = 'کانفیگ های من 📱'
BTN_CONVERT = 'تبدیل تعرفه 🔄'
BTN_ACCOUNT = 'حساب کاربری 👨‍💼'
BTN_TEST_ACCOUNT = 'اکانت تست 🧪'
BTN_TICKETS = 'تیکت های من 📨'
BTN_REFERRAL = 'زیرمجموعه گیری 🎁'
BTN_REFERRAL_SETTINGS = 'زیرمجموعه گیری 🎁'
BTN_QUERY = 'مشخصات کانفیگ 🧯'
BTN_RESELLER_REQUEST = 'درخواست نمایندگی 🤝'
BTN_RESELLER_MENU = 'منو نمایندگی 🤝'
BTN_ADMIN = 'مدیریت ربات ⚙️'
BTN_ACCEPT_RULES = '✅ قوانین را قبول دارم'
BTN_WALLET_TOPUP = 'شارژ کردن کیف پول 💳'

BTN_SERVERS = 'مدیریت سرور 🖥'
BTN_CATEGORIES = 'مدیریت دسته‌ها 🗂'
BTN_PLANS = 'مدیریت پلن‌های فروش 📋'
BTN_DISCOUNTS = 'کد تخفیف 🏷'
BTN_PAYMENT_CHANNEL = 'درگاه پرداخت 💳'
BTN_BROADCAST = 'ارسال پیام همگانی 📢'
BTN_FORWARD_BROADCAST = 'فوروارد پیام همگانی ↪️'
BTN_PRIVATE_MESSAGE = 'ارسال پیام خصوصی ✉️'
BTN_WALLET_ADJUST = 'کیف پول 💰'
BTN_USERS = 'اطلاعات کاربران 👥'
BTN_RULES = 'متن خوشامدگویی و قوانین 📜'
BTN_BUTTONS = 'مدیریت دکمه‌ها 🔘'
BTN_WEBSITE_SETTINGS = 'وب سایت 🌐'
BTN_BACKUP = 'بک آپ 📦'
BTN_RESTORE = 'ری استور بک آپ ♻️'
BTN_RESELLERS = 'تنظیمات نمایندگی 🤝'
BTN_BACK = '🔙 بازگشت'

CB_BUY = 'menu:buy'
CB_MY_SERVICES = 'menu:my_services'
CB_ACCOUNT = 'menu:account'
CB_TEST_ACCOUNT = 'menu:test_account'
CB_TICKETS = 'menu:tickets'
CB_REFERRAL = 'menu:referral'
CB_REFERRAL_SETTINGS = 'admin:referral_settings'
CB_QUERY = 'menu:query'
CB_RESELLER = 'menu:reseller'
CB_ADMIN = 'menu:admin'
CB_BACK_MAIN = 'back:main'
CB_BACK_ADMIN = 'back:admin'

CB_SERVERS = 'admin:servers'
CB_CATEGORIES = 'admin:categories'
CB_PLANS = 'admin:plans'
CB_DISCOUNTS = 'admin:discounts'
CB_PAYMENT_CHANNEL = 'admin:payment_channel'
CB_BROADCAST = 'admin:broadcast'
CB_FORWARD_BROADCAST = 'admin:forward_broadcast'
CB_PRIVATE_MESSAGE = 'admin:private_message'
CB_WALLET_ADJUST = 'admin:wallet_adjust'
CB_USERS = 'admin:users'
CB_RULES = 'admin:rules'
CB_BUTTONS = 'admin:buttons'
CB_BACKUP = 'admin:backup'
CB_RESTORE = 'admin:restore'
CB_RESELLERS = 'admin:resellers'
BTN_SALES_SECTION = 'بخش فروش 🛒'
BTN_USER_INTERACTION = 'تعامل با کاربر 👥'
BTN_BOT_SETTINGS = 'تنظیمات ربات ⚙️'
BTN_RECONCILE_EXPIRED = 'بررسی لیست منقضی ها 🧹'
CB_SALES_SECTION = 'admin:sales_section'
CB_USER_INTERACTION = 'admin:user_interaction'
CB_BOT_SETTINGS = 'admin:bot_settings'
CB_RECONCILE_EXPIRED = 'admin:reconcile_expired'

# User-facing buttons configurable from Admin Web > Settings > Bottom.
BUTTON_DEFAULTS: dict[str, tuple[str, bool]] = {
    'buy': (BTN_BUY, True),
    'my_services': (BTN_MY_SERVICES, True),
    'convert': (BTN_CONVERT, True),
    'account': (BTN_ACCOUNT, True),
    'test_account': (BTN_TEST_ACCOUNT, True),
    'tickets': (BTN_TICKETS, True),
    'referral': (BTN_REFERRAL, True),
    'query': (BTN_QUERY, True),
    'reseller_request': (BTN_RESELLER_REQUEST, True),
    'reseller_menu': (BTN_RESELLER_MENU, True),
    'panel_sales': ('🛒 فروش پنل نمایندگی', True),
    'admin': (BTN_ADMIN, True),
    'wallet_topup': (BTN_WALLET_TOPUP, True),
    'tutorials': ('آموزش 📚', True),
    'rules': ('قوانین 📜', True),
}


def button_text_key(name: str) -> str:
    return f'button_{name}_text'


def button_enabled_key(name: str) -> str:
    return f'button_{name}_enabled'


# A single callback can ask for the same button flags in middleware and again
# while rendering the next menu. Cache the small settings set briefly so hot
# navigation does not spend two database round-trips per click.
_BUTTON_SETTINGS_CACHE: dict[str, str] = {}
_BUTTON_SETTINGS_CACHE_UNTIL: float = 0.0
_BUTTON_SETTINGS_CACHE_LOCK = asyncio.Lock()
_BUTTON_SETTINGS_CACHE_TTL_SECONDS = 2.0


def invalidate_button_settings_cache() -> None:
    global _BUTTON_SETTINGS_CACHE_UNTIL
    _BUTTON_SETTINGS_CACHE.clear()
    _BUTTON_SETTINGS_CACHE_UNTIL = 0.0


async def _load_button_settings(names: list[str] | None = None) -> dict[str, str]:
    global _BUTTON_SETTINGS_CACHE, _BUTTON_SETTINGS_CACHE_UNTIL
    requested = names or list(BUTTON_DEFAULTS)
    feature_keys=['feature_'+name for name in ('resellers','trials','tutorials','wallet')]
    now = time.monotonic()
    if _BUTTON_SETTINGS_CACHE_UNTIL > now:
        keys = {key for name in requested for key in (button_text_key(name), button_enabled_key(name))} | set(feature_keys)
        return {key: value for key, value in _BUTTON_SETTINGS_CACHE.items() if key in keys}

    async with _BUTTON_SETTINGS_CACHE_LOCK:
        now = time.monotonic()
        if _BUTTON_SETTINGS_CACHE_UNTIL <= now:
            all_keys = [
                key
                for name in BUTTON_DEFAULTS
                for key in (button_text_key(name), button_enabled_key(name))
            ]
            async with SessionLocal() as session:
                rows = (await session.execute(select(Setting).where(Setting.key.in_(all_keys+feature_keys)))).scalars().all()
            _BUTTON_SETTINGS_CACHE = {row.key: str(row.value or '') for row in rows}
            _BUTTON_SETTINGS_CACHE_UNTIL = time.monotonic() + _BUTTON_SETTINGS_CACHE_TTL_SECONDS

    keys = {key for name in requested for key in (button_text_key(name), button_enabled_key(name))} | set(feature_keys)
    return {key: value for key, value in _BUTTON_SETTINGS_CACHE.items() if key in keys}


def _button_value(values: dict[str, str], name: str) -> tuple[str, bool]:
    default_text, default_enabled = BUTTON_DEFAULTS[name]
    text = values.get(button_text_key(name), '').strip() or default_text
    enabled_raw = values.get(button_enabled_key(name), '1' if default_enabled else '0').strip().lower()
    enabled = enabled_raw not in {'0', 'false', 'off', 'no', 'disabled'}
    if name == 'reseller_request':
        # The menu switch is the master control for all users. The separate
        # request switch can additionally hide applications from new customers.
        enabled = enabled and _button_value(values, 'reseller_menu')[1]
    if name == 'panel_sales':
        enabled = enabled and _button_value(values, 'reseller_request')[1]
    feature={'reseller_request':'resellers','reseller_menu':'resellers','panel_sales':'resellers','test_account':'trials','tutorials':'tutorials','account':'wallet','wallet_topup':'wallet'}.get(name)
    if feature:enabled=enabled and values.get('feature_'+feature,'1')=='1'
    return text[:64], enabled


async def get_user_button(name: str) -> tuple[str, bool]:
    if name not in BUTTON_DEFAULTS:
        raise KeyError(name)
    values = await _load_button_settings([name, 'reseller_menu', 'reseller_request'] if name == 'panel_sales' else [name, 'reseller_menu'] if name == 'reseller_request' else [name])
    return _button_value(values, name)


def back_button(callback_data: str = CB_BACK_MAIN):
    return InlineKeyboardButton(text=BTN_BACK, callback_data=callback_data)


def reseller_package_label(volume_gb: int | float, price_text: str) -> str:
    return f'پلن حجم | {volume_gb:g} گیگ | {price_text}'


def report_home_inline() -> InlineKeyboardMarkup:
    """Home button for persistent audit/notification messages.

    The report itself must remain in chat. The callback handler removes only
    this keyboard and opens a fresh main-menu page for the person who clicked.
    """
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text='🔄 شروع مجدد ربات', callback_data='restart:start')
    ]])


def private_message_user_actions(admin_id: int) -> InlineKeyboardMarkup:
    """Actions shown under an admin private message delivered to a user."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✍️ پاسخ به پیام', callback_data=f'private_chat:reply:{int(admin_id)}')],
        [InlineKeyboardButton(text='✅ خاتمه گفتگو', callback_data='private_chat:end')],
    ])


def private_message_admin_actions(user_id: int) -> InlineKeyboardMarkup:
    """Quick reply action shown to the owner when a user answers a private message."""
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='✍️ پاسخ به کاربر', callback_data=f'private_admin:reply:{int(user_id)}')],
    ])


def _pair_rows(buttons: list[InlineKeyboardButton]) -> list[list[InlineKeyboardButton]]:
    return [buttons[i:i + 2] for i in range(0, len(buttons), 2)]


async def main_menu_inline(is_admin: bool = False, show_test: bool = True, is_reseller: bool = False, telegram_id: int | None = None) -> InlineKeyboardMarkup:
    values = await _load_button_settings([
        'buy', 'my_services', 'account', 'test_account', 'tickets', 'referral',
        'query', 'reseller_request', 'reseller_menu', 'panel_sales', 'admin', 'tutorials', 'rules',
    ])

    buttons: list[InlineKeyboardButton] = []
    for name, callback_data in (
        ('buy', CB_BUY),
        ('my_services', CB_MY_SERVICES),
        ('account', CB_ACCOUNT),
    ):
        text, enabled = _button_value(values, name)
        if enabled:
            buttons.append(InlineKeyboardButton(text=text, callback_data=callback_data))

    test_text, test_enabled = _button_value(values, 'test_account')
    from app.services.trial_policy import trial_enabled
    if show_test and trial_enabled(test_enabled, await get_setting_value('test_account_button_visible', '1'), await get_setting_value('test_account_enabled', '1')):
        buttons.append(InlineKeyboardButton(text=test_text, callback_data=CB_TEST_ACCOUNT))

    for name, callback_data in (
        ('tickets', CB_TICKETS),
        ('referral', CB_REFERRAL),
        ('query', CB_QUERY),
        ('tutorials', 'menu:tutorials'),
        ('rules', 'menu:rules'),
    ):
        text, enabled = _button_value(values, name)
        if enabled:
            buttons.append(InlineKeyboardButton(text=text, callback_data=callback_data))

    rows = _pair_rows(buttons)

    # Convert is available only from My Configs → selected service.
    if not is_admin:
        if telegram_id:
            from app.database.models import PaymentCard
            async with SessionLocal() as session:
                is_reviewer = bool((await session.execute(select(PaymentCard.id).where(
                    PaymentCard.reviewer_telegram_id == telegram_id, PaymentCard.is_active.is_(True)).limit(1))).first())
            if is_reviewer:
                rows.append([InlineKeyboardButton(text='🧾 نمایش رسیدهای تایید نشده', callback_data='pending_receipts:list')])
        reseller_name = 'reseller_menu' if is_reseller else 'reseller_request'
        reseller_text, reseller_enabled = _button_value(values, reseller_name)
        if reseller_enabled:
            rows.append([InlineKeyboardButton(text=reseller_text, callback_data=CB_RESELLER)])
        panel_text, panel_visible = _button_value(values, 'panel_sales')
        if panel_visible and await get_setting_value('pasarguard_panel_sales_enabled', '0') == '1':
            rows.append([InlineKeyboardButton(text=panel_text, callback_data='pgsale:shop')])
        if telegram_id:
            from app.database.models import User, PasarGuardPanelOrder
            async with SessionLocal() as session:
                user = (await session.execute(select(User.id).where(User.telegram_id == telegram_id))).scalar_one_or_none()
                owned = (await session.execute(select(PasarGuardPanelOrder.id).where(
                    PasarGuardPanelOrder.user_id == user, PasarGuardPanelOrder.status.in_(['approved', 'delivery_pending'])).limit(1))).first() if user else None
            if owned:
                rows.append([InlineKeyboardButton(text='🌐 ورود به پنل نمایندگی (وب سایت)', callback_data='pgsale:panels')])
        return InlineKeyboardMarkup(inline_keyboard=rows)

    reseller_text, reseller_enabled = _button_value(values, 'reseller_menu')
    if reseller_enabled:
        rows.append([InlineKeyboardButton(text=reseller_text, callback_data=CB_RESELLER)])
    admin_text, admin_enabled = _button_value(values, 'admin')
    if admin_enabled:
        rows.append([InlineKeyboardButton(text=admin_text, callback_data=CB_ADMIN)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_panel_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=BTN_SALES_SECTION, callback_data=CB_SALES_SECTION), InlineKeyboardButton(text=BTN_USER_INTERACTION, callback_data=CB_USER_INTERACTION)],
        [InlineKeyboardButton(text=BTN_BOT_SETTINGS, callback_data=CB_BOT_SETTINGS), InlineKeyboardButton(text=BTN_RESELLERS, callback_data=CB_RESELLERS)],
        [InlineKeyboardButton(text='🧾 نمایش رسیدهای تایید نشده', callback_data='pending_receipts:list')],
        [InlineKeyboardButton(text='🔎 بررسی مجدد درخواست‌های تغییر تعرفه', callback_data='admin:conversions')],
        [InlineKeyboardButton(text=BTN_RECONCILE_EXPIRED, callback_data=CB_RECONCILE_EXPIRED)],
        [back_button(CB_BACK_MAIN)],
    ])


def sales_section_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=BTN_SERVERS, callback_data=CB_SERVERS), InlineKeyboardButton(text=BTN_CATEGORIES, callback_data=CB_CATEGORIES)],
        [InlineKeyboardButton(text='🧩 نوع سرویس‌ها', callback_data='buttons:service_types'), InlineKeyboardButton(text=BTN_PLANS, callback_data=CB_PLANS)],
        [InlineKeyboardButton(text=BTN_PAYMENT_CHANNEL, callback_data=CB_PAYMENT_CHANNEL), InlineKeyboardButton(text=BTN_DISCOUNTS, callback_data=CB_DISCOUNTS)],
        [back_button(CB_BACK_ADMIN)],
    ])


def user_interaction_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='📤 انتقال مالکیت کانفیگ', callback_data='admin:ownership_services')],
        [InlineKeyboardButton(text='حذف کانفیگ از لیست ربات', callback_data='admin:unlink_service')],
        [InlineKeyboardButton(text=BTN_PRIVATE_MESSAGE, callback_data=CB_PRIVATE_MESSAGE), InlineKeyboardButton(text=BTN_BROADCAST, callback_data=CB_BROADCAST)],
        [InlineKeyboardButton(text=BTN_FORWARD_BROADCAST, callback_data=CB_FORWARD_BROADCAST)],
        [InlineKeyboardButton(text=BTN_TICKETS, callback_data=CB_TICKETS), InlineKeyboardButton(text=BTN_USERS, callback_data=CB_USERS)],
        [InlineKeyboardButton(text=BTN_WALLET_ADJUST, callback_data=CB_WALLET_ADJUST), InlineKeyboardButton(text=BTN_RULES, callback_data=CB_RULES)],
        [InlineKeyboardButton(text=BTN_REFERRAL_SETTINGS, callback_data=CB_REFERRAL_SETTINGS)],
        [InlineKeyboardButton(text='آموزش 📚', callback_data='admin:tutorials'), InlineKeyboardButton(text='نمایش دکمه قوانین 📜', callback_data='content:visibility:rules')],
        [back_button(CB_BACK_ADMIN)],
    ])


def bot_settings_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=BTN_WEBSITE_SETTINGS, callback_data='admin:website_settings')],
        [InlineKeyboardButton(text='بک گراند بارکد 🖼', callback_data='admin:qr_background')],
        [back_button(CB_BACK_ADMIN)],
    ])


def back_main_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[back_button(CB_BACK_MAIN)]])


def back_admin_inline() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[back_button(CB_BACK_ADMIN)]])


def rules_keyboard() -> InlineKeyboardMarkup:
    # Acceptance is intentionally always available; disabling it would lock every
    # new user out of the bot. Its text remains managed from the rules message page.
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=BTN_ACCEPT_RULES, callback_data='rules:accept')]])


# Compatibility aliases.
async def public_menu():
    return await main_menu_inline(False)


async def admin_menu():
    return await main_menu_inline(True)


def admin_panel_menu():
    return admin_panel_inline()
