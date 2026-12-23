# تحویل D BOT 1.5.0 Build 11

مبنای عمومی `ff4c3221ee8c7af1d0fee3e9a30ea3ca76a4fcb2` است. این تغییر در شاخهٔ main با همان نسخه، بیلد ۱۱ و اپ 0.3.0 با versionCode برابر ۳ ارائه می‌شود. [نصب، قرارداد و بازگشت](docs/receipts-fa.md) و [راهنمای اپ](android/receipts/README.md) را بخوانید.

| وضعیت | شواهد و محیط | دامنه |
|---|---|---|
| PASS | گزارش قبلی Build 11، tests/test_receipts_lab.py و frontend/tests | ۴۳ تست PostgreSQL و ۴۹ تست فرانت‌اند روی مبنای قبلی |
| PASS | گزارش قبلی، ASGI محلی و سرویس مرکزی Build 13 | یک آزمون قرارداد با ارتباطات ساختگی و ۵۹ تست سرویس مرکزی |
| FAIL | اجرای سراسری قبلی | ۱۴۵۱ موفق و ۱۶ شکست مشترک با Build 10. اختلاف‌ها در داشبورد و گزارش‌ها، کارت و قالب تحویل، آموزش، بازیابی قدیمی، PasarGuard، نماینده و منوی وب ثبت شدند. |
| FAIL | OCR قبلی | در ۲ تصویر از ۴ مورد، اختلاف مبلغ یا مقصد به بررسی دستی رفت. |
| N/A | اصلاحات بعدی در app/receipts، پنل و Android | اجرای مجدد به مالک سپرده شده است. نتایج قبلی به کامیت جدید تعمیم داده نمی‌شوند. |
| BLOCKED | staging با TLS، تلگرام واقعی، شبیه‌ساز و گوشی | تأیید میدانی، TalkBack، اعلان، قطع شبکه، restart و reboot و آزمون بازیابی PostgreSQL در staging ثبت نشده‌اند. |
| BLOCKED | امضای تولید و ارتقا | به APK معتبر 0.2.0 و تطبیق گواهی با کلید مالک در محیط امن نیاز دارد. |
| N/A | تحویل خودکار بانکی، انتشار نسخه و استقرار | غیرفعال یا خارج از محدودهٔ این بیلد |

## بررسی بعدی مالک

- در staging با دادهٔ ساختگی ابتدا نصب تازه و ارتقا از Build 10، سپس بازگشت و بازیابی در پایگاهی جدا را بررسی کنید. بازیابی کامل اطلاعات مشتری و کلیدها اثبات نشده است.
- در اپ اصلی و پنل، صدور، فعال‌سازی، تمدید، انقضا، تعلیق و رفع آن، ابطال، اتصال مجدد و تغییر هویت را مقایسه کنید. دو نصب با یک کد، شناسه و امضای نامعتبر، بازپخش، تغییر وضعیت حین کار و قطع سرویس را هم بررسی کنید.
- در tests/test_receipts_lab.py سناریوهای تفکیک دستگاه، تعویض مجوز، خطاهای HTTP، timeout، رسید تکراری و ارقام فارسی قرار دارد. tests/test_receipt_ocr_visual.py با RECEIPTS_OCR_CHROMIUM برابر مسیر Chromium، Playwright، فونت‌ها و Tesseract شش نمونهٔ ساختگی تولید می‌کند. مقادیر مبهم باید دستی بمانند.
- پیش‌نمایش آفلاین مدرک اتصال نیست. تحویل بانکی خودکار به منبع مستقل تأیید بانک و تصمیم صریح مالک نیاز دارد.

## Build 12 | Receipt connection / bank signal policy

Same D Licence entitlement; opt-in automatic banking match is off by default. Android source supports isolated profiles and per-profile encrypted queues; private compatible panel orders may have string IDs. One explicitly allowlisted bank mobile notification or bank SMS is enough only with exact unique transaction reference, amount, card and time; local atomic permanent claim protects delivery. Shared-card automation unsupported. No signed APK, production tests or deployment. Owner performs acceptance tests.
