# اتصال Rebecca به D BOT

این اتصال با قرارداد نسخهٔ [Rebecca v1.9.5](https://github.com/rebeccapanel/Rebecca/tree/v1.9.5) نوشته شده است.

## آماده‌سازی و اتصال

1. در Rebecca یک **Service** با دست‌کم یک **Host** بسازید. پروتکل، Inbound و Host را در Rebecca تنظیم کنید. هر کاربر Rebecca دقیقاً یک Service دارد.
2. در **My Account → API Keys** یک کلید شخصی با پیشوند `rk_` بسازید. کلید از مجوزها، سهمیه‌ها و Serviceهای مدیر صادرکننده پیروی می‌کند. برای عملیات مورد نیاز، مجوزهای مشاهدهٔ سرویس و ترافیک، ایجاد، ویرایش، حذف و ابطال اشتراک کاربران را بدهید.
3. در D BOT به **Servers → Add Server → Rebecca** بروید. آدرس HTTPS پنل را وارد کنید. اگر پراکسی معکوس برای خود API واقعاً مسیر پیشوند دارد، آن را در **Panel Web Path** بگذارید. حالا **Test & Auto Fill** را بزنید و اتصال را ذخیره کنید. ویزارد و منوی مدیریت سرور در تلگرام هم Rebecca را دارند.
4. به دسته و پلن فروش، سرور Rebecca را وصل کنید. در حالت دستی یک **Rebecca Service** انتخاب کنید. در حالت خودکار، یک Service در دسترس کافی است. برای سرور دارای چند Service، **Default Rebecca Service ID** را تنظیم کنید یا Service پلن و اکانت تست را صریح انتخاب کنید. نماینده‌ها هم از Service تعیین‌شده برای اتصال یا سیاست دستی نماینده استفاده می‌کنند.

## اشتراک، QR و پروفایل‌ها

دامنه، پورت و مسیر لینک مطلق صادرشده توسط Rebecca حفظ می‌شود. اگر API لینک نسبی بدهد، D BOT آن را با **Rebecca public subscription origin** یا در صورت خالی‌بودن، با آدرس پنل تکمیل می‌کند. این فیلد فقط دامنه و پورت عمومی را می‌گیرد. مسیر اشتراک، از جمله مسیر سفارشی، از خود پاسخ Rebecca می‌آید. اگر Rebecca لینک ثابت `subadress` را به‌عنوان لینک اصلی برگرداند، D BOT در صورت وجود از لینک مبتنی بر کلید استفاده می‌کند تا ابطال اشتراک لینک تحویل‌داده‌شده را هم عوض کند.

| کلاینت یا خروجی | پسوند مسیر |
| --- | --- |
| V2Ray Base64 برای v2rayN و v2rayNG | `/v2ray` |
| Mihomo یا Clash Meta | `/clash-meta` |
| Clash YAML | `/clash` |
| sing-box | `/sing-box` |
| Xray JSON یا V2Ray JSON | `/xray-json` یا `/v2ray-json` |
| پروفایل مستقیم Happ | `/happ` |
| کلاینت‌های دیگر | فهرست **Rebecca subscription formats** در فرم سرور |

در تلگرام، هر فرمت انتخاب‌شده لینک و QR جدا دارد. در مینی‌اپ، **لینک اشتراک و پروفایل‌های Rebecca** فرمت‌ها و کانفیگ‌های تکی اعلام‌شده توسط Rebecca را نشان می‌دهد. اگر خود Rebecca در `/info` لینک دانلود OpenVPN، WireGuard یا AmneziaWG منتشر کند، مینی‌اپ آن‌ها را از دامنهٔ پیکربندی‌شده می‌خواند. برای اشتراک روی دامنه یا پورت عمومی دیگر، همان آدرس را در **Rebecca public subscription origin** وارد کنید. بازکردن صفحهٔ اشتراک از خود مینی‌اپ هم ممکن است. کلید مدیریت به مقصد اشتراک ارسال نمی‌شود. فرمت انتخابی باید با پروتکل و تنظیمات Host سازگار باشد.

ساخت و تمدید، حجم بایتی، زمان انقضا، مصرف، فعال/غیرفعال‌کردن، حذف و ابطال لینک از API کاربران Rebecca انجام می‌شود. در ساخت مبهم، D BOT همان درخواست ایجاد را تکرار نمی‌کند و تطابق حساب را بررسی می‌کند. **IP Limit** Rebecca با HWID فرق دارد و تنظیم و ریست HWID برای این اتصال در دسترس نیست. فروش حساب مدیریت پنل PasarGuard قابلیت اختصاصی PasarGuard است.

- [OpenAPI و مسیرهای رسمی](https://github.com/rebeccapanel/Rebecca/blob/v1.9.5/internal/app/api/openapi/openapi.json)
- [قرارداد پاسخ‌ها و عملیات مدیریت کاربران](https://github.com/rebeccapanel/Rebecca/blob/v1.9.5/dashboard-next/docs/api-contract.md)
- [فرمت‌ها و مسیرهای اشتراک در پیاده‌سازی رسمی](https://github.com/rebeccapanel/Rebecca/blob/v1.9.5/internal/app/user/subscription.go)
