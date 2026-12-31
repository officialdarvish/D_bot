"""Persian incident catalogue. Only controlled labels and numeric IDs enter captions."""

import json
import re
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.core.security import fernet
from app.services.web_update import local_manifest

LEVELS = {1: "🔴 بحرانی", 2: "🟠 مهم", 3: "🟡 هشدار", 4: "🔵 اطلاع‌رسانی"}
# First match wins. Stages after settlement must never suggest provisioning again.
RULES = (
    (3102, 2, "خواندن تصویر رسید پس از پنج تلاش", "receipt ocr failed"),
    (1003, 3, "دریافت پیام‌های جدید از تلگرام", "failed to fetch updates"),
    (4008, 1, "تحویل ناقص فایل سرویس پس از پرداخت", "attachment delivery incomplete"),
    (4004, 3, "نمایش منوی مدیر پس از ثبت تحویل", "stage=admin_menu"),
    (4003, 1, "ثبت تحویل پس از ارسال به خریدار", "stage=record_delivery"),
    (4002, 1, "تحویل تأییدنشده به خریدار پس از پرداخت", "stage=buyer_delivery", "delivery failed after paid"),
    (3302, 1, "بررسی نتیجه سفارش در پنل", "reconciliation required"),
    (4001, 1, "ساخت یا تمدید سرویس پس از تأیید مدیر", "background admin approval"),
    (4201, 2, "ابطال و ساخت مجدد لینک اشتراک", "revoke/regenerate", "regenerate link"),
    (4301, 2, "دریافت دستگاه‌های متصل", "hwid device list"),
    (4302, 2, "حذف دستگاه", "hwid device delete"),
    (4303, 2, "بازنشانی محدودیت دستگاه", "hwid clear", "hwid"),
    (4401, 2, "ساخت حساب آزمایشی", "test account"),
    (4101, 2, "تمدید سرویس", "renew"),
    (4005, 2, "ارسال اطلاعات اشتراک", "subscription delivery", "service card"),
    (4006, 2, "ساخت سرویس", "service creation", "create user", "build_service"),
    (4007, 2, "انتقال مالکیت سرویس", "ownership transfer"),
    (5301, 2, "همگام‌سازی سرور", "server sync failed"),
    (5302, 2, "دریافت ورودی‌های سرور", "inbound fetch", "server refresh", "inbound sync"),
    (5303, 2, "آزمایش اتصال سرور", "server confirm test", "invalid plan server"),
    (5002, 2, "اعمال تغییرات روی نود سنایی", "sanaeinodeapplyunconfirmed"),
    (5101, 2, "ارتباط با پاسارگارد", "pasarguard", "pasar_guard"),
    (5001, 2, "ارتباط با سنایی", "xui", "x-ui", "sanaei"),
    (5201, 2, "مدیریت اوپن‌وی‌پی‌ان", "openvpn"),
    (8301, 2, "افزایش حجم نمایندگی", "reseller add volume"),
    (8302, 2, "افزایش مدت نمایندگی", "reseller add days"),
    (8303, 2, "بررسی نام کاربری نمایندگی", "username availability"),
    (8304, 2, "مدیریت نمایندگی", "reseller"),
    (1101, 2, "بررسی عضویت اجباری", "channel membership"),
    (1102, 2, "بررسی دسترسی مدیر کانال", "channel admin"),
    (1201, 2, "ارسال پیام خصوصی", "private message"),
    (1202, 3, "ارسال اعلان سرویس", "notification failed", "service alert", "notice failed"),
    (8002, 2, "بازیابی نسخه پشتیبان", "restore"),
    (8001, 2, "تهیه یا ارسال نسخه پشتیبان", "backup"),
    (8201, 2, "گواهی امنیتی دامنه", "website ssl", "certificate_verify_failed"),
    (8101, 2, "به‌روزرسانی سامانه", "web_update", "installation failed"),
    (6001, 2, "اعتبارسنجی مجوز", "licence", "license"),
    (6101, 2, "ارتباط با برنامه رسید", "dapp", "device heartbeat"),
    (6201, 2, "تطبیق خودکار رسید", "receipts.matching", "receipts.worker", "receipt match"),
    (3301, 2, "رسیدگی به سفارش", "approval"),
    (3101, 2, "پردازش رسید بانکی", "receipt"),
    (3201, 2, "پرداخت ارز دیجیتال", "crypto", "nowpayments"),
    (3001, 2, "پرداخت یا کیف پول", "payment", "wallet"),
    (7001, 2, "پردازش درخواست مینی‌اپ", "mini app", "miniapp"),
    (7201, 2, "احراز هویت", "authentication", "login failed"),
    (
        1002,
        3,
        "انتظار برای پاسخ تلگرام",
        "telegram timeout",
        "telegramnetworkerror",
        "failed to fetch updates",
    ),
    (1001, 2, "ارتباط با تلگرام", "telegram", "aiogram"),
    (2101, 2, "ذخیره اطلاعات", "uniqueviolation", "duplicate key", "integrityerror"),
    (2001, 2, "ارتباط با پایگاه داده", "postgres", "database", "asyncpg", "sqlalchemy"),
    (7101, 2, "پنل مدیریت", "admin_web", "app.api"),
    (9101, 2, "پردازش پس‌زمینه", "app.jobs", "apscheduler", "background"),
    (9001, 2, "منابع سرور", "memoryerror", "no space left", "permissionerror"),
    (3303, 2, "پردازش سفارش", "order_id="),
    (1203, 2, "پردازش پیام یا دکمه کاربر", "unhandled bot handler"),
)
ACTIONS = {
    1001: "وضعیت اتصال، مجوز ربات و دسترسی به گفتگوی مقصد را بررسی کنید.",
    1101: "مدیر بودن ربات و مجوز بررسی عضویت کاربران در کانال را بررسی کنید.",
    1102: "شناسه کانال و دسترسی‌های مدیریتی ربات را بررسی کنید.",
    1201: "در دسترس بودن گفتگو و مجوز ارسال پیام به گیرنده را بررسی کنید.",
    1202: "پیش از تکرار اعلان، سابقه ارسال و دسترسی به گفتگو را بررسی کنید.",
    1203: "نوع پیام یا دکمه و آخرین مرحله ثبت‌شده در فایل را بررسی کنید.",
    2001: "دسترسی ربات به پایگاه داده و وضعیت اتصال‌های باز را بررسی کنید.",
    2101: "رکورد موجود و محدودیت‌های ثبت داده را پیش از تکرار عملیات بررسی کنید.",
    3001: "گردش کیف پول و وضعیت سفارش را تطبیق دهید و دوباره مبلغی کسر نکنید.",
    3101: "وضعیت رسید را در صندوق رسیدها بررسی کنید. خطای پردازش نشانه رد پرداخت نیست.",
    3201: "وضعیت تراکنش و شناسه فاکتور را در درگاه پرداخت بررسی کنید.",
    3301: "ابتدا وضعیت سفارش و تصمیم قبلی مدیر را در صندوق رسیدها بررسی کنید.",
    3303: "سوابق پرداخت و تحویل را با شماره سفارش تطبیق دهید.",
    4005: "فعال بودن اشتراک و وضعیت ارسال پیام را بررسی کنید.",
    4006: "پیش از ساخت مجدد، وجود حساب مشتری را در پنل بررسی کنید.",
    4007: "مالک فعلی سرویس و وضعیت درخواست انتقال را بررسی کنید.",
    4101: "تاریخ انقضا و حجم سرویس را در پنل بررسی کنید تا تمدید تکراری انجام نشود.",
    4301: "اتصال به پنل و امکان نمایش دستگاه‌های این سرویس را بررسی کنید.",
    4302: "فهرست دستگاه‌ها را دوباره بخوانید و وضعیت همان دستگاه را بررسی کنید.",
    4303: "محدودیت دستگاه و مجوز اعمال تغییرات در پنل را بررسی کنید.",
    4401: "وجود حساب آزمایشی در پنل و سهمیه استفاده‌شده را بررسی کنید.",
    5001: "ارتباط با پنل سنایی و دسترسی به ورودی انتخاب‌شده را بررسی کنید.",
    5002: "وضعیت هر نود را با پنل سنایی تطبیق دهید و تغییر را تکرار نکنید.",
    5101: "وضعیت عملیات و سطح دسترسی حساب ربات را در پاسارگارد بررسی کنید.",
    5201: "وضعیت حساب و پروفایل سرویس را روی سرور بررسی کنید.",
    5302: "فهرست ورودی‌های فعال سرور و مجوز خواندن آن‌ها را بررسی کنید.",
    5303: "نشانی، پورت و دسترسی حساب پنل را در تنظیمات سرور بررسی کنید.",
    6001: "اعتبار مجوز و آخرین همگام‌سازی آن را در پنل بررسی کنید.",
    6101: "زمان آخرین اتصال دستگاه و وضعیت اتصال آن به پنل را بررسی کنید.",
    6201: "نتیجه تطبیق خودکار را در صندوق رسیدها با سفارش مقایسه کنید.",
    7001: "مرحله درخواست را در فایل بررسی کنید. قبل از تکرار خرید، سفارش‌های کاربر را ببینید.",
    7101: "مسیر درخواست و وضعیت ثبت تغییرات در پنل را بررسی کنید.",
    7201: "اعتبار حساب و تنظیمات ورود را بررسی کنید. رمز یا کد ورود را ارسال نکنید.",
    8002: "سازگاری فایل و کلید بازیابی را پیش از تلاش بعدی بررسی کنید.",
    8101: "شماره بیلد نصب‌شده و آخرین مرحله به‌روزرسانی را بررسی کنید.",
    8201: "نام دامنه، تاریخ اعتبار و زنجیره گواهی را بررسی کنید.",
    8301: "پیش از تکرار درخواست، حجم فعلی و گردش اعتبار نماینده را بررسی کنید.",
    8302: "تاریخ پایان سرویس و گردش اعتبار نماینده را بررسی کنید.",
    8303: "وجود نام کاربری را روی سرور مقصد بررسی کنید.",
    8304: "مجوز، اعتبار و وضعیت عملیات نماینده را در پنل بررسی کنید.",
    9001: "فضای ذخیره‌سازی، حافظه آزاد و دسترسی پردازش را بررسی کنید.",
    9101: "زمان آخرین اجرای موفق و نام کار زمان‌بندی‌شده را در لاگ سرور بررسی کنید.",
    3102: "تصویر رسید و وضعیت سفارش را بررسی کنید. صرفاً براساس خطای خواندن تصویر تصمیم نگیرید.",
    1003: "در صورت تداوم، اتصال ربات به تلگرام را بررسی کنید.",
    4008: "ارسال متن تأیید شده است. وضعیت پیوست را بررسی کنید و فقط فایل لازم را بفرستید.",
    4001: "نتیجه را در پنل بررسی کنید. تا روشن شدن وضعیت، ساخت یا تمدید را تکرار نکنید.",
    4002: "وضعیت ارسال به خریدار را بررسی کنید. سرویس را دوباره نسازید.",
    4003: "سابقه تحویل را تطبیق دهید. سرویس را دوباره نسازید و پیام را تکرار نکنید.",
    4004: "منوی مدیریت را دوباره باز کنید. سفارش تحویل شده است.",
    3302: "پیش از هر اقدام، سرویس را در پنل با سفارش تطبیق دهید.",
    4201: "ابتدا اعتبار لینک فعلی و نتیجه تغییر در پنل را بررسی کنید.",
    5304: "اتصال و زمان پاسخ پنل را بررسی کنید؛ اطلاعات قبلی سرویس حفظ شده است.",
    5305: "خطای API و محل ثبت‌شده را بررسی کنید؛ وضعیت تأییدنشده معادل حذف سرویس نیست.",
    5301: "اتصال، دسترسی و پاسخ پنل این سرور را بررسی کنید.",
    1002: "در صورت تداوم، مسیر اتصال ربات به تلگرام را بررسی کنید.",
    8001: "فضای دیسک، مقصد پشتیبان و مجوز ارسال فایل را بررسی کنید.",
}
REASONS = (
    ("اطلاعات ورود به پنل پذیرفته نشد.", "ورود ربات به پنل سنایی ناموفق بود"),
    ("دسترسی لازم به فایل یا پوشه وجود ندارد.", "دسترسی ربات به فایل"),
    ("ورودی لازم برای سرویس روی پنل پیدا نشد.", "اینباندهای موردنیاز", "اینباند فعال و معتبری"),
    ("مهلت پاسخ‌گویی به دکمه تمام شده است.", "زمان پاسخ‌گویی به دکمه گذشته"),
    ("محتوای پیام تغییری نکرده است.", "محتوای پیام تغییری نکرده"),
    ("کاربر ربات را مسدود کرده است.", "کاربر ربات را مسدود کرده"),
    ("ارسال پیوست تأیید نشد.", "attachment delivery incomplete"),
    ("در زمان مجاز پاسخی دریافت نشد.", "پاسخ سرویس مقصد در زمان مجاز دریافت نشد"),
    ("تأیید اعمال تغییرات روی نود دریافت نشد.", "sanaeinodeapplyunconfirmed"),
    ("نتیجه ساخت حساب در پاسارگارد نامشخص است.", "pasarguardcreateunconfirmed"),
    ("مهلت پاسخ‌گویی به دکمه تمام شده است.", "query is too old", "query id is invalid"),
    ("کاربر ربات را مسدود کرده است.", "bot was blocked"),
    ("گفتگو در دسترس نیست.", "chat not found", "user is deactivated"),
    ("محتوای پیام تغییری نکرده است.", "message is not modified"),
    ("تلگرام قالب‌بندی پیام را نپذیرفت.", "can't parse entities"),
    (
        "تعداد درخواست‌ها از حد مجاز عبور کرده است.",
        "telegramretryafter",
        "too many requests",
        "http 429",
        "status=429",
    ),
    ("هویت فرستنده تأیید نشد.", "unauthorized", "authentication failed", "http 401", "status=401"),
    (
        "مجوز لازم وجود ندارد.",
        "forbidden",
        "permissionerror",
        "permission denied",
        "not enough rights",
        "http 403",
        "status=403",
    ),
    ("منبع درخواستی پیدا نشد.", "http 404", "status=404", "404 not found"),
    ("درگاه پاسخ معتبری دریافت نکرد.", "http 502", "status=502", "bad gateway"),
    ("اعتبار گواهی امنیتی تأیید نشد.", "certificate_verify_failed", "sslcertverificationerror"),
    ("فضای ذخیره‌سازی پر شده است.", "no space left", "errno=28"),
    ("حافظه کافی نیست.", "memoryerror", "out of memory"),
    ("مقدار تکراری با محدودیت یکتایی سازگار نیست.", "uniqueviolation", "unique constraint", "duplicate key"),
    ("پایگاه داده اجازه ثبت این تغییر را نداد.", "integrityerror"),
    ("اتصال به مقصد پذیرفته نشد.", "connectionrefused", "connection refused", "errno=111"),
    ("در زمان مجاز پاسخی دریافت نشد.", "timeout", "timed out"),
    ("ارتباط شبکه برقرار نماند.", "networkerror", "connection reset", "connecterror"),
)


def classify(text):
    low = text.casefold().replace("telegram_id", "actor_id")
    # A provider mentioned in stack frames is not necessarily the failed operation.
    # An actor identifier is not evidence that the Telegram transport failed.
    head = low.partition("traceback")[0]
    code, level, title = next(
        ((n, l, t) for n, l, t, *keys in RULES if any(k in head for k in keys)),
        (9900, 2, "خطای داخلی دسته‌بندی‌نشده"),
    )
    if "panel snapshot unavailable" in head:
        if "failure=timeout" in head or "timeouterror" in head:
            code, level, title = 5304, 3, "مهلت دریافت وضعیت سرویس از پنل"
        else:
            code, level, title = 5305, 3, "خطای دریافت وضعیت سرویس از پنل"
    if "sanaeinodeapplyunconfirmed" in head:
        code, level, title = 5002, 2, "اعمال تغییرات روی نود سنایی"
    if code == 9900:
        tail = low.splitlines()[-1] if low else ""
        code, level, title = next(
            (
                (n, l, t)
                for n, l, t, *keys in RULES
                if n not in (4001, 4002, 4003, 4004, 3302) and any(k in tail for k in keys)
            ),
            (code, level, title),
        )
    if " | critical | " in head:
        level = 1
    elif " | warning | " in head and level == 2 and code not in (5301,):
        level = 3
    reason = next(
        (r for r, *keys in REASONS if any(k in low for k in keys)),
        "علت قطعی مشخص نیست. جزئیات فنی در فایل ثبت شده است.",
    )
    if code == 5305 and "credential_hint=key_rejected_possible_exhaustion" in head:
        reason = "پنل کلید API را نپذیرفت. اعتبار، انقضا، لغوشدن و سقف تعداد درخواست‌های کلید را در پنل بررسی کنید؛ علت قطعی از پاسخ 401 قابل تشخیص نیست. اطلاعات قبلی سرویس حفظ شده است."
    elif code == 5305 and "credential_hint=rate_limited" in head:
        reason = "پنل با HTTP 429 محدودیت درخواست اعلام کرد؛ خواندن خودکار با وقفه انجام می‌شود و اطلاعات قبلی سرویس حفظ شده است."
    elif code == 5305 and "failure=api" in head:
        reason = "پنل پاسخ خطای API داد؛ کد HTTP و محل خطا در فایل ثبت شده است."
    elif code == 5305 and "failure=transport" in head:
        reason = "ارتباط خواندن اطلاعات پنل برقرار نماند."
    return code, level, title, reason


def redact(text):
    for key in (
        "BOT_TOKEN",
        "DATABASE_URL",
        "JWT_SECRET",
        "FERNET_KEY",
        "BACKUP_ENCRYPTION_KEY",
        "REDIS_URL",
        "WEB_ADMIN_PASSWORD",
        "NOWPAYMENTS_API_KEY",
        "NOWPAYMENTS_IPN_SECRET",
        "BACKUP_SIGNING_SECRET",
    ):
        value = getattr(settings, key, None)
        if value:
            text = text.replace(str(value), "[REDACTED]")
    text = re.sub(r"""(?i)\b[a-z][a-z0-9+.-]*://[^\s"'<>]+""", "[URL REDACTED]", text)
    text = re.sub(r"\b\d{5,15}:[A-Za-z0-9_-]{20,}\b", "[BOT TOKEN REDACTED]", text)
    text = re.sub(
        r"(?im)^.*(?:authorization|cookie|set-cookie|x-api-key)\s*[:=].*$", "[HEADER REDACTED]", text
    )
    text = re.sub(
        r"""(?i)(password|passwd|authorization|api[_-]?key|token|secret|otp|cookie|private_key|رمز)([\s"']*[:=]\s*)(?:bearer\s+|basic\s+)?(?:"[^"\n]*"|'[^'\n]*'|[^\s,}]+)""",
        r"\1\2[REDACTED]",
        text,
    )
    text = re.sub(r"(?i)\bbearer\s+\S+|\bgAAAAA[\w=-]{50,}|\beyJ[\w-]+\.[\w-]+\.[\w-]+", "[REDACTED]", text)
    text = re.sub(
        r"(?im)^.*(?:detail: key |\[(?:sql|parameters):|(?:response body|request body|payload)\s*[:=])[\s\S]*",
        "[DATA REDACTED]",
        text,
    )
    text = re.sub(
        r"(?im)\b(?:password|passwd|authorization|cookie|secret|otp|api[_-]?key|token)\b[\x22\x27]?[ \t]*[:=][ \t]*\[REDACTED\].*$",
        "[SECRET REDACTED]",
        text,
    )
    return re.sub(r"(?<!\d)(?:\d[ -]?){15}\d(?!\d)", "[CARD REDACTED]", text)


@dataclass
class Report:
    ref: str
    code: int
    level: int
    title: str
    reason: str
    action: str
    created: str
    version: str
    ids: dict
    detail: str

    @classmethod
    def make(cls, text):
        clean = redact(text)
        if len(clean) > 65536:
            clean = clean[:32000] + "\n[بخشی از گزارش طولانی حذف شد]\n" + clean[-32000:]
        head = clean.partition("Traceback")[0]
        ids = dict(re.findall(r"\b(order|server|user|telegram|service|conversion)_id=(\d{1,19})\b", head))
        order = re.search(r"Mini App [^\n#]+#(\d{1,18})", head)
        if order:
            ids.setdefault("order", order[1])
        code, level, title, reason = classify(clean)
        meta = local_manifest()
        return cls(
            secrets.token_hex(6).upper(),
            code,
            level,
            title,
            reason,
            ACTIONS.get(code, "گزارش فنی و وضعیت عملیات را با شناسه رخداد بررسی کنید."),
            datetime.utcnow().isoformat(),
            f"{meta['version']} · Build {meta['build']}",
            ids,
            clean,
        )

    @property
    def filename(self):
        return f"DBOT-{self.code}-{self.ref}.txt"

    def caption(self, count=1):
        when = (
            datetime.fromisoformat(self.created)
            .replace(tzinfo=timezone.utc)
            .astimezone(ZoneInfo(settings.TZ))
        )
        labels = {"order": "سفارش", "server": "سرور", "service": "سرویس", "conversion": "درخواست تبدیل"}
        ids = " · ".join(f"{v} #{self.ids[k]}" for k, v in labels.items() if k in self.ids)
        affected = re.search(r"\baffected_services=(\d{1,9})\b", self.detail.partition("Traceback")[0]) if self.code in (5304, 5305) else None
        return "\n".join(
            filter(
                None,
                [
                    f"{LEVELS[self.level]} | {self.title}",
                    f"DB-{self.code} · INC-{self.ref}",
                    ids,
                    self.reason,
                    f"تعداد سرویس‌های درگیر در این بررسی: {affected[1]}" if affected else "",
                    "🛠 " + self.action,
                    f"تعداد رخدادها تا این لحظه {count}" if count > 1 else "",
                    f"{when:%Y-%m-%d %H:%M:%S %z} · D BOT {self.version}",
                ],
            )
        )

    def document(self):
        return self.caption() + f"\n\nگزارش فنی · UTC {self.created}Z\n" + self.detail

    def seal(self):
        return fernet.encrypt(json.dumps(asdict(self), ensure_ascii=False).encode()).decode()

    @classmethod
    def open(cls, blob):
        return cls(**json.loads(fernet.decrypt(blob.encode())))
