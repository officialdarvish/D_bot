from __future__ import annotations

import logging
import re
import traceback
from datetime import datetime
from typing import Any

logger = logging.getLogger(__name__)

GENERIC_USER_ERROR_TEXT = '❌ خطایی رخ داده\nهرچه زودتر با پشتیبانی در ارتباط باشید.'


def _safe_get(obj: Any, attr: str, default: Any = None) -> Any:
    try:
        return getattr(obj, attr, default)
    except Exception:
        return default


def _event_user(event: Any) -> Any:
    return _safe_get(event, 'from_user')


def _event_chat(event: Any) -> Any:
    chat = _safe_get(event, 'chat')
    if chat is not None:
        return chat
    msg = _safe_get(event, 'message')
    return _safe_get(msg, 'chat')


def _event_bot(event: Any, explicit_bot: Any = None) -> Any:
    if explicit_bot is not None:
        return explicit_bot
    bot = _safe_get(event, 'bot')
    if bot is not None:
        return bot
    msg = _safe_get(event, 'message')
    return _safe_get(msg, 'bot')


def _clip(value: Any, limit: int = 800) -> str:
    text = str(value or '')
    if len(text) > limit:
        return text[:limit] + '...'
    return text


def _context_fa(context: str) -> str:
    """Return a user-friendly Persian area name without leaking internal code labels."""
    raw = str(context or '').strip()
    low = raw.lower()
    rules = (
        (('unhandled bot handler exception',), 'پردازش پیام یا دکمه کاربر'),
        (('reseller renew user on panel failed',), 'تمدید سرویس نماینده روی پنل'),
        (('reseller create user failed',), 'ساخت سرویس توسط نماینده'),
        (('background admin approval service provisioning failed',), 'ساخت یا تمدید سرویس پس از تأیید مدیر'),
        (('background admin approval', 'stage=admin_menu'), 'نمایش منوی مدیر پس از تحویل سفارش'),
        (('background admin approval', 'stage=record_delivery'), 'ثبت وضعیت تحویل سفارش'),
        (('background admin approval delivery failed',), 'ارسال نتیجه سفارش پس از تأیید مدیر'),
        (('renew', 'reseller'), 'تمدید سرویس نماینده'),
        (('create', 'reseller'), 'ساخت سرویس نماینده'),
        (('test account',), 'ساخت اکانت تست'),
        (('service cleanup',), 'پاک‌سازی سرویس‌های منقضی‌شده'),
        (('backup',), 'پشتیبان‌گیری ربات'),
        (('telegram',), 'ارتباط ربات با تلگرام'),
        (('x-ui',), 'ارتباط با پنل سنایی'),
        (('xui',), 'ارتباط با پنل سنایی'),
    )
    for tokens, label in rules:
        if all(token in low for token in tokens):
            return label
    from app.services.incident_report import classify
    return classify(raw)[2]


def _error_reason_fa(exc: BaseException, *, allow_custom: bool = True) -> str:
    """Translate common technical failures into concise Persian admin explanations.

    The raw exception and traceback are intentionally kept only in server logs.
    """
    text = str(exc or '').strip()
    low = f'{type(exc).__name__} {text}'.lower()

    from app.xui.client import SanaeiNodeApplyUnconfirmed
    if isinstance(exc, SanaeiNodeApplyUnconfirmed):
        return exc.review_message
    if type(exc).__name__ == 'PasarGuardCreateUnconfirmed':
        return 'نتیجه ساخت اکانت در پاسارگارد نامشخص است؛ پیش از تکرار عملیات، نام را در پنل بررسی کنید تا اکانت تکراری ساخته نشود.'
    if 'query is too old' in low or 'query id is invalid' in low or 'response timeout expired' in low:
        return 'زمان پاسخ‌گویی به دکمه گذشته است یا دکمه مربوط به یک پیام قدیمی بوده است.'
    if 'message is not modified' in low:
        return 'محتوای پیام تغییری نکرده بود و تلگرام اجازه ویرایش مجدد همان پیام را نداد.'
    if 'message to edit not found' in low or 'message can\'t be edited' in low or 'message cannot be edited' in low:
        return 'پیامی که ربات قصد ویرایش آن را داشت دیگر در دسترس یا قابل ویرایش نبود.'
    if 'bot was blocked' in low or 'forbidden: bot was blocked' in low:
        return 'کاربر ربات را مسدود کرده و امکان ارسال پیام به او وجود ندارد.'
    if 'chat not found' in low or 'user is deactivated' in low:
        return 'گفتگو یا حساب کاربر در تلگرام در دسترس نیست.'
    if 'readtimeout' in low or 'read timeout' in low or 'timed out' in low or 'timeout' in low:
        return 'پاسخ سرویس مقصد در زمان مجاز دریافت نشد. احتمال کندی موقت پنل، شبکه یا سرور وجود دارد.'
    if 'connecttimeout' in low or 'connect timeout' in low or 'connection refused' in low or 'connecterror' in low:
        return 'اتصال به سرویس مقصد برقرار نشد. وضعیت شبکه، پنل و سرور را بررسی کنید.'
    if 'networkerror' in low or 'serverdisconnected' in low or 'connection reset' in low:
        return 'ارتباط شبکه با سرویس مقصد قطع شد یا پاسخ کامل دریافت نشد.'
    if any(token in low for token in ('username already', 'email already', 'duplicate username', 'duplicate email', 'already in use')):
        return 'یوزرنیم یا نام اختصاصی انتخاب‌شده تکراری است و قبلاً استفاده شده است.'
    if 'required inbound memberships are missing' in low or ('inbound' in low and 'missing' in low):
        return 'برخی اینباندهای موردنیاز سرویس روی پنل موجود یا متصل نیستند. تنظیمات اینباند و سرور را بررسی کنید.'
    if 'manual reseller inbound mode has no selected inbound' in low or ('manual' in low and 'inbound' in low and 'selected' in low):
        return 'حالت اینباند نماینده روی دستی است اما هیچ اینباندی برای او انتخاب نشده است.'
    if 'x-ui login failed' in low:
        return 'ورود ربات به پنل سنایی ناموفق بود. نام کاربری، رمز عبور و آدرس پنل را بررسی کنید.'
    if 'no active 3x-ui inbound' in low:
        return 'هیچ اینباند فعال و معتبری برای ساخت سرویس روی پنل پیدا نشد.'
    if 'insufficient' in low and ('quota' in low or 'volume' in low or 'balance' in low):
        return 'حجم یا اعتبار کافی برای انجام این عملیات وجود ندارد.'
    if 'unique constraint' in low or 'duplicate key' in low:
        return 'اطلاعات تکراری باعث شد ثبت داده در پایگاه‌داده انجام نشود.'
    if 'database is locked' in low or 'operationalerror' in low and 'database' in low:
        return 'پایگاه‌داده موقتاً در دسترس نبود یا هم‌زمان در حال استفاده بود.'
    if isinstance(exc, PermissionError) or 'unsafe temporary artifact directory' in low:
        return 'دسترسی ربات به فایل یا پوشه موقت کافی نیست. مجوزهای فضای ذخیره‌سازی را بررسی کنید.'
    if "can't parse entities" in low or 'cannot parse entities' in low:
        return 'تلگرام قالب‌بندی پیام را نپذیرفت. متن و قالب کارت سرویس را بررسی کنید.'
    if 'not enough rights' in low or 'chat_write_forbidden' in low:
        return 'ربات مجوز ارسال در گفتگوی مقصد را ندارد.'
    if 'file is too big' in low or 'request entity too large' in low:
        return 'حجم فایل بیشتر از حد مجاز است.'
    from app.services.incident_report import classify
    reason=classify(low)[3]
    if not reason.startswith('علت قطعی'):
        return reason
    if allow_custom and any('\u0600' <= ch <= '\u06ff' for ch in text):
        return _clip(text, 600)

    return 'یک خطای داخلی غیرمنتظره رخ داد.'


def _chat_type_fa(chat_type: Any) -> str:
    return {
        'private': 'خصوصی',
        'group': 'گروه',
        'supergroup': 'سوپرگروه',
        'channel': 'کانال',
    }.get(str(chat_type or '').lower(), 'نامشخص')


def _event_type_fa(event: Any) -> str:
    if _safe_get(event, 'data') is not None:
        return 'فشردن دکمه'
    if _safe_get(event, 'text') is not None or _safe_get(event, 'caption') is not None:
        return 'ارسال پیام'
    if _safe_get(event, 'message') is not None:
        return 'رویداد مربوط به پیام'
    return 'رویداد داخلی ربات'


async def report_bot_error(bot: Any, exc: BaseException, context: str = '', event: Any = None) -> None:
    """Send admins a Persian, non-technical error report; keep raw details in server logs."""
    from app.services.network_errors import telegram_timeout
    from app.xui.client import SanaeiNodeApplyUnconfirmed
    node_failure = exc if isinstance(exc, SanaeiNodeApplyUnconfirmed) else None
    from app.services.incident_report import ACTIONS, classify
    user_id = _safe_get(_event_user(event),'id')
    if isinstance(user_id,int):
        context += f' telegram_id={user_id}'
    if telegram_timeout(exc,context) and not context.startswith('Background admin approval'):
        context='Telegram timeout | '+context
    code,_,title,_ = classify(context+' '+type(exc).__name__)
    action = ACTIONS.get(code, 'جزئیات فنی را با زمان رخداد در لاگ سرور تطبیق دهید.')
    approval = context.startswith('Background admin approval ')
    delivery_note = 'جزئیات فنی و مسیر اجرای خطا فقط در لاگ سرور و فایل گزارش خطا (در صورت ارسال) قابل مشاهده است.'
    if approval:
        from app.services.error_backup import send_error_log
        import secrets
        ref = secrets.token_hex(6).upper()
        # The owner gets one confirmed result. Never include SQL parameters,
        # locals, arbitrary provider bodies or subscription URLs in the report.
        frames = ''.join(f'  {f.filename}:{f.lineno} in {f.name}\n'
                         for f in traceback.extract_tb(exc.__traceback__))
        detail = f'{datetime.now().isoformat()} | {context}\nTraceback:\n{frames}{type(exc).__name__}'
        if isinstance(exc, OSError) and exc.errno is not None:
            detail += f' errno={exc.errno}'
        detail += f'\n{_error_reason_fa(exc, allow_custom=False)}'
        if node_failure is not None:
            detail += '\n' + node_failure.diagnostic_log()
        logger.error('%s', detail, extra={'explicit_error_backup': True})
        if node_failure is not None:
            status = await send_error_log(detail, bot=bot, node_failure=node_failure, ref=ref)
        else:
            status = await send_error_log(detail, bot=bot, ref=ref)
        delivery_note = {
            'queued': 'ارسال فایل تأیید نشد. گزارش در صف ارسال مجدد قرار گرفت.',
            'filtered': 'ارسال این سطح در تنظیمات مرکز خطاها غیرفعال است.',
            'sent': 'فایل گزارش فنی به مقصد لاگ خطا ارسال شد.',
            'off': 'ارسال فایل لاگ در تنظیمات بکاپ غیرفعال است.',
            'unconfigured': 'مقصد یا ربات ارسال لاگ تنظیم نشده است. تنظیمات بکاپ را بررسی کنید.',
        }.get(status, 'ارسال فایل لاگ تأیید نشد. اتصال و مجوز ارسال فایل در مقصد بکاپ یا لاگ را بررسی کنید.')
        if status in ('sent','queued','filtered'):
            delivery_note = f'INC-{ref} · {delivery_note}'
        match = re.search(r'\border_id=(\d+)', context)
        if match:
            delivery_note = f'سفارش #{match[1]} · {delivery_note}'

    else:
        # Exclude customer input, provider bodies and source lines from forwarded traces.
        frames = ''.join(f'  {f.filename}:{f.lineno} in {f.name}\n'
                         for f in traceback.extract_tb(exc.__traceback__))
        node_info = '\n'+node_failure.diagnostic_log() if node_failure is not None else ''
        logger.error('Bot error | context=%s\nTraceback:\n%s%s\n%s%s',context,frames,
                     type(exc).__name__, _error_reason_fa(exc,allow_custom=False),node_info)
        if telegram_timeout(exc, context):
            return

    try:
        from app.core.config import settings
        admin_ids = list(dict.fromkeys(settings.owner_ids or settings.admin_ids or []))
    except Exception:
        admin_ids = []

    try:
        chat = _event_chat(event)
        user_line = str(user_id) if isinstance(user_id,int) else '-'
        chat_line = '-'
        if chat is not None:
            chat_line = f'{_safe_get(chat, "id", "-")} | {_chat_type_fa(_safe_get(chat, "type", None))}'

        text = (
            '🚨 گزارش خطای ربات\n'
            '━━━━━━━━━━━━━━━━\n'
            f'📍 DB-{code} · {title}\n'
            f'❌ دلیل: {_error_reason_fa(exc, allow_custom=False)}\n'
            f'🛠 {action}\n'
            f'👤 کاربر: {user_line}\n'
            f'💬 گفتگو: {chat_line}\n'
            f'🧭 نوع عملیات: {_event_type_fa(event)}\n'
            f'🕒 زمان ثبت: {datetime.now().strftime("%Y-%m-%d %H:%M:%S")}\n'
            '━━━━━━━━━━━━━━━━\n'
            f'ℹ️ {delivery_note}'
        )

        if not admin_ids:
            return
        if bot is None:
            return
        for admin_id in admin_ids:
            try:
                await bot.send_message(admin_id, _clip(text, 3600))
            except Exception:
                logger.exception('Failed to send bot error report to admin_id=%s', admin_id)
    except Exception:
        logger.exception('Failed to report bot error')


async def show_generic_error(event: Any, reply_markup: Any = None, text: str = GENERIC_USER_ERROR_TEXT) -> None:
    """Show a safe generic error to the end user without technical details."""
    try:
        from app.bot.utils import ui_message, ui_callback_message
        if _safe_get(event, 'message') is not None and _safe_get(event, 'data') is not None:
            try:
                await event.answer('خطایی رخ داده؛ لطفاً با پشتیبانی در ارتباط باشید.', show_alert=True)
            except Exception:
                pass
            await ui_callback_message(event, text, reply_markup=reply_markup)
            return
        if _safe_get(event, 'chat') is not None:
            await ui_message(event, text, reply_markup=reply_markup)
            return
        bot = _event_bot(event)
        chat = _event_chat(event)
        if bot is not None and chat is not None:
            await bot.send_message(chat.id, text, reply_markup=reply_markup)
    except Exception:
        logger.exception('Failed to show generic error to user')


async def handle_user_facing_error(event: Any, exc: BaseException, context: str = '', reply_markup: Any = None, bot: Any = None) -> None:
    await report_bot_error(_event_bot(event, bot), exc, context=context, event=event)
    from app.services.pasarguard_service import PasarGuardCreateUnconfirmed
    from app.xui.client import SanaeiNodeApplyUnconfirmed
    text = exc.user_message if isinstance(exc, (PasarGuardCreateUnconfirmed, SanaeiNodeApplyUnconfirmed)) else GENERIC_USER_ERROR_TEXT
    await show_generic_error(event, reply_markup=reply_markup, text=text)
