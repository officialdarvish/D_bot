# منابع اعلان بانکی · D BOT 1.5.0 بیلد ۲۳

## راه‌اندازی

۱. از پایگاه و تنظیمات پشتیبان امن بگیرید. API، ربات و وب را از یک بیلد هماهنگ کنید. برنامهٔ اصلی باید با گواهی مالک ساخته شده باشد. در پنل به «روش‌های پرداخت ← اتصال اپ مدیریت رسید» بروید. نقش «گوشی دریافت اعلان»، کارت و بانک را انتخاب کنید. بلو زیر سامان، بانکینو زیر خاورمیانه و ویپاد زیر پاسارگاد هستند. دسترسی مدیر بررسی رسید برای ثبت منبع کافی نیست.

۲. صف قدیمی را پیش از لغو دسترسی بررسی کنید. برای استفاده از شناسایی جدید روی یک اتصال قدیمی، دسترسی قبلی گوشی اعلان را لغو، پروفایل قبلی را پس از رسیدگی به صف قطع و با لینک یک‌بارمصرف جدید جفت کنید. تغییر فرستنده در پروفایل جدید به جفت‌سازی دوباره نیاز ندارد.

۳. دسترسی اعلان اندروید را بدهید. در «افزودن منبع» اعلان پیامک یا برنامهٔ بانک را انتخاب کنید. صفحه را حداکثر پنج دقیقه باز نگه دارید. دریافت پیامک از اعلان برنامهٔ پیش‌فرض پیامک انجام می‌شود. در صورت مخفی بودن محتوا یا نبود دسترسی، بانک را دستی بررسی کنید. برای بازبینی مستقل گردش حساب از دستگاه دیگر استفاده کنید. خروج از پیش‌زمینه یا تغییر پروفایل نمونه را لغو می‌کند.

۴. قبل از ثبت، عنوان ثابت، برنامه، گواهی در صورت دسترسی و واریز را با گردش رسمی تطبیق دهید. در صورت تردید لغو کنید. نمونه ناقص فقط به شناسایی منبع کمک می‌کند. رسیدگی به واریز نمونه دستی است. هر عنوان جدید تأیید جدا می‌خواهد. منبع را از گوشی یا پنل حذف کنید. گوشی ممکن است تا بازخوانی فهرست محلی قدیمی داشته باشد. سرور هر بار اعتبار منبع را بررسی می‌کند.

## قرارداد و ایمنی

- [فهرست نسخه‌دار](../../app/receipts/bank_registry.json) از [بانک مرکزی](https://cbi.ir/BanksInstitutions/BankInstitute.aspx)، [فهرست تکمیلی](https://www.tgju.org/institutions) و سرشماره‌های گردآوری‌شده تهیه شده است. تاریخ بازبینی، تاریخ اعتبار سرشماره نیست. verified_sources خالی است. پیشوند کشور، صفر اول، فاصله و علامت مثبت هویت‌های متفاوتند. تبدیل رقم تنها برای پیشنهاد محلی است.
- GET و POST روی `/api/receipts/v1/bank-sources` با همان مجوز، دامنه و امضای دستگاه فعال انجام می‌شوند. افزودن، action=add، bank_id، registry_version=1، source_kind، app_package، notification_title، signing_cert در صورت دسترسی، sample_complete و confirmed=true می‌خواهد. حذف، action=remove، bank_id و source_id می‌خواهد. وضعیت نمونه و تأیید کاربر ادعای دستگاه‌اند. سرور برای آن‌ها اختیار مالی قائل نمی‌شود.
- هر گوشی برای کارت خود تا ۲۴ منبع دقیق دارد. انقضا زودتر از دو زمان رخ می‌دهد، پایان نشست یا ۹۰ روز پس از ثبت. اعتبار نشست فعلی حداکثر ۳۰ روز است. تأیید تکراری اعتبار را تمدید نمی‌کند. فرستنده جدید، تغییر گواهی، ابهام و انقضا نیازمند بررسی دستی هستند. خطای ۴۲۲ منبع باعث رد همان رویداد و هشدار محلی می‌شود. خطای مجوز و قطع شبکه صف را برای بررسی حفظ می‌کند.
- متن اعلان، تصویر پیامک، رمز، نام مشتری و شمارهٔ کامل کارت در نمونه و صف اعلان ثبت نمی‌شوند. فقط مشخصات منبع و کامل بودن نمونه پس از تأیید ارسال می‌شود. رویدادهای بعدی با مبلغ تومان، چهار رقم مقصد، زمان، هش شناسهٔ پیگیری و هویت منبع برای بررسی دستی ارسال می‌شوند. داده‌های ساختاریافته نیز محرمانه‌اند. بدنه و Authorization را لاگ نکنید.
- هیچ اتصال مستقیم به گردش بانکی پیاده نشده است. صدور یا تحویل خودکار از روی SMS یا اعلان، حتی با تنظیم قدیمی auto، بسته است. برای کارت مشترک، هم‌پسوند، واریز ناقص یا تعارض، گردش را دستی بررسی کنید. کنترل محلی یک گوشی جای قفل سراسری چند نصب را نمی‌گیرد.
- برای بازگشت، پس از توقف پردازش و رسیدگی به صف، حالت همهٔ کارت‌ها را دستی کنید، اتصال‌های جدید را لغو و نسخه‌های هماهنگ پیشین را بازیابی کنید. جدول‌های افزایشی را حذف نکنید. پیش از بازکردن ترافیک، وضعیت مجوز، لغو دستگاه‌ها و خاموش بودن خودکار را دوباره بررسی کنید.

## Parser evidence and boundaries

Each registry ID has a separate parser entry. Version 0 has no bank-specific template. Version 1 recognizes selected shapes for local discovery only. No external parser code, customer SMS or private fixture is bundled. Public observations came from [MuchToman fixtures](https://github.com/doxigo/muchToman/tree/2c4be49c0b703058b5454371b9d45439f5b4963a/app/src/test/resources/sms).

| Profile | Public observation IDs | Scope |
|---|---|---|
| Saman and Blu | saman-deposit-arabic-kaf, blu-deposit-neshast, blu-deposit-pol | Credit line, including a POL example |
| Refah | refah-lettered-header-with-spaces, refah-channel-glued-to-signed-deposit | Credit line or PAYA with trailing plus |
| Middle East | khavarmianeh-paya-deposit-word-last, khavarmianeh-transfer-in-card-digits | Signed PAYA or incoming transfer |
| Saderat | saderat-paya-deposit-trailing-plus, saderat-transfer-in-names-account | PAYA or transfer with account label |
| Mellat | mellat-glued-labels-no-unit | Withdrawal only. Never infer a credit, century or unit |

Generic structured credits require an unambiguous amount, currency, labelled destination, date, time and reference before review upload. Eight-digit dates are generic. No bank-specific compact Mellat credit, SATNA, card-to-card or settlement rule is asserted. Unverified, missing-year and missing-unit samples require manual reconciliation. Add sanitized observations with provenance and positive and negative parser tests before expanding any profile. Never commit original messages. Synthetic fixtures in ParserTest.java exercise normalization and rejection, not authenticity.

Run the Java assertions with NotificationParser.java and BankParser.java, org.json on the classpath and assertions enabled. Use the Android build script in unsigned mode to verify packaging. Test real sender changes, notification permissions, background queue, device reboot and owner-signed upgrade separately.
