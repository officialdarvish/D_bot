<picture>
  <img src="docs/images/readme-hero-rebecca.png" alt="D BOT با پنل‌های Sanaei، PasarGuard، MikroTik، NX Panel و Rebecca" width="100%" />
</picture>

<p align="center" dir="rtl"><strong>فروش اشتراک VPN، دریافت پرداخت و مدیریت نمایندگی در تلگرام.</strong><br><a href="README.md">English</a></p>

<p align="center"><a href="LICENSE"><img src="https://img.shields.io/badge/License-Proprietary-red" alt="License: Proprietary" /></a></p>

<a id="features"></a>

## ✨ امکانات

- 🤖 **ربات فروش و مینی‌اپ تلگرام** · فروشگاه و پنل مشتری داخل تلگرام.
- 🖥️ **وب‌پنل مدیریت** · مدیریت سرورها، پلن‌ها و کاربران به فارسی و انگلیسی.
- 🎟️ **اشتراک و اکانت تست** · فروش، تمدید و تحویل لینک اشتراک و QR.
- 💳 **پرداخت و تخفیف** · کیف پول، کارت‌به‌کارت و کد تخفیف.
- 🤝 **نمایندگی** · بستهٔ حجمی و پرداخت بر اساس مصرف (PAYG).
- 🎨 **شخصی‌سازی** · ویرایش متن‌ها و دکمه‌های ربات و مینی‌اپ.
- 🛠️ **D Bot Center** · با دستور `sudo dbot` روی VPS سرویس‌ها و لاگ‌ها را بررسی کن، آپدیت و بکاپ بگیر یا Nginx و SSL را تنظیم کن.
- 🔐 **بکاپ** · ساخت و بازیابی بکاپ رمزگذاری‌شده از وب‌پنل.

🔌 **پنل‌های پشتیبانی‌شده** · Sanaei / 3x-ui، PasarGuard، MikroTik / OpenVPN، NX Panel و Rebecca

<a id="install"></a>

## 🚀 نصب سریع

دامنه را به VPS لینوکسی وصل کن و دستور زیر را با دسترسی root اجرا کن.

```bash
bash <(curl -fsSL https://raw.githubusercontent.com/officialdarvish/D_bot/main/install.sh)
```

برای نصب از ZIP، [آخرین ریلیز](https://github.com/officialdarvish/D_bot/releases/latest) را دانلود کن و در پوشهٔ استخراج‌شده `sudo bash install.sh` را اجرا کن. سپس در **Wizard Setup** پنل را متصل کن و اولین پلن فروش را بساز.

اگر مستقیماً از سورس و بدون Docker اجرا می‌کنی، ابتدا [خروجی وب‌پنل را بساز و بررسی کن](docs/FRONTEND_RELEASE.md). خروجی رسمی ریلیز با نسخهٔ همان سورس ساخته و اعتبارسنجی می‌شود.

📚 [راه‌اندازی و به‌روزرسانی](docs/WEB_SETUP_UPDATE_STATUS_FA.md) · [NX Panel](docs/NX_PANEL_FA.md) · [Rebecca](docs/REBECCA_PANEL_FA.md) · [لایسنس و اپ مدیریت رسید](docs/LICENCE-FA.md)

## 💬 تلگرام

👤 **مدیر پروژه** [@itsme_Darvish](https://t.me/itsme_Darvish) · 📣 **کانال** [@officialdarvishchannel](https://t.me/officialdarvishchannel) · 👥 **گروه** [@official_darvish](https://t.me/official_darvish)

---

آمار ناشناس نصب به‌صورت پیش‌فرض فعال است و از شناسهٔ تصادفی نصب استفاده می‌کند. [داده‌ها و تنظیمات](integrations/installation_counter/README.md)

## مجوز نرم‌افزار (License)

D BOT نرم‌افزاری اختصاصی با سورس قابل مشاهده است؛ دسترسی عمومی به معنای مجوز متن‌باز نیست. استفاده شخصی و تجاری نیازمند اجازه معتبر است. توزیع، فروش مجدد خود نرم‌افزار، تغییر برند و دور زدن کنترل‌های مجوز ممنوع‌اند مگر در حدود اجازه صریح یا قانون. حقوق اشخاص ثالث و مجوزهای معتبر پیشین محفوظ‌اند. [متن انگلیسی مرجع](LICENSE) و [ترجمه فارسی](LICENSE.fa.md) را بخوانید.

مدیر پروژه [@officialdarvish](https://github.com/officialdarvish). نام، لوگو و انتساب D BOT باید حفظ شوند. [مجوز سورس](LICENSE) · [حقوق طراحی](DESIGN_COPYRIGHT.md)
