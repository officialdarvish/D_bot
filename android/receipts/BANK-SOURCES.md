# منابع اعلان بانکی · D BOT 1.5.0 بیلد ۳۰

## سیاست اختیاری و محدود هر کارت

- مسیر وب `POST /admin/api/v2/receipt-app/policy` علاوه بر تنظیمات قبلی، channel با یکی از مقادیر `bank_sms`، `bank_notification`، `either`، فهرست selected از شناسه‌های منبع جداشده با کاما، risk و exclusive_card می‌گیرد. برای خودکار باید mode=auto، enabled=true و paused=false باشد. تغییر منبع، دستگاه یا بانک نیاز به بررسی دوباره دارد. تأیید محلی یک فرستنده، مجوز تحویل به آن نمی‌دهد. برای توقف از `/pause` با card_id یا `/pause-all` در همان مسیر و نشست وب با CSRF استفاده کنید.
- در حالت either یک رویداد مجاز کافی است. فقط فرستنده یا عنوان دقیق، بسته و گواهی ثبت‌شده مجازند. پیامک مستقیم مسیر ویژهٔ android.telephony.sms دارد. شمارهٔ 09999987641 در سامان با برچسب بلو نمایش داده می‌شود. هیچ پیشوند یا wildcard مجاز نیست. وضعیت manual_only در رجیستری نشان می‌دهد رجیستری به‌تنهایی مجوز خودکار نمی‌دهد.
- رویداد POST به `/api/receipts/v1/signals` با امضای گوشی و UUID ثابت ارسال می‌شود. برای کارت کامل، destination_proof برابر SHA-256 روی UUID، نویسهٔ : و شمارهٔ بدون فاصله است. برای مقصد ماسک‌شده، فقط چهار رقم پایانی قابل تطبیق است. شمارهٔ کامل از پیامک در صف قرار نمی‌گیرد. مبلغ به تومان، مقصد، زمان، شناسهٔ پیگیری هش‌شده و تصویر سفارش در سرور کنترل می‌شوند.
- رویداد پیش یا پس از رسید پذیرفته می‌شود. تحویل فقط برای سفارش جدید پس از فعال‌سازی، رویداد حداکثر ۱۵ دقیقه‌ای، پس از ۳۰ ثانیه مهلت بررسی هم‌پوشانی و در محدودهٔ مهلت سفارش ممکن است. ثبت هم‌زمان دو کانال هم‌خوان فقط یک مصرف دارد. تعارض مبلغ یا زمان برای شناسهٔ یکسان تحویل خودکار را متوقف می‌کند. رزرو شناسه پس از حذف شواهد نیز باقی می‌ماند.
- تحویل برای سفارش خرید و تمدید مستقیم و شارژ اصلی wallet_topup:all انجام می‌شود. اعتبار پنل متصل همچنان از صف شارژ قبلی استفاده می‌کند. درخواست‌های مستقل بستهٔ نمایندگی و کیف پول مصرفی در مسیر بررسی خودشان باقی می‌مانند. کلید رزرو فقط در همان پایگاه مشترک است. تا ایجاد کنترل اتمیک میان نصب‌ها برای هر پروژه از کارت جدا استفاده کنید.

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
- پیامک، اعلان گوشی و عکس رسید قابل جعل هستند. امضای درخواست، کنترل دستگاه و تطبیق اطلاعات، واریز قطعی را اثبات نمی‌کنند. هیچ استعلام تسویه از بانک انجام نمی‌شود. اگر ریسک قابل پذیرش نیست، حالت پیشنهاد یا بررسی دستی را نگه دارید.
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
