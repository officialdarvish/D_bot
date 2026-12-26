package ir.dbot.receipts

import android.app.NotificationManager
import android.content.*
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.provider.Settings
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import kotlinx.coroutines.delay

private fun localTime(time:Long)=java.text.DateFormat.getDateTimeInstance().format(java.util.Date(time))

@Composable internal fun Toggle(label:String,checked:Boolean,onChange:(Boolean)->Unit) {
    Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically){
        Text(label,Modifier.weight(1f))
        Switch(checked,onChange)
    }
}
@Composable internal fun Preferences(s:Screen,vm:ReceiptModel){
    val context=LocalContext.current
    val build=remember(context) { context.packageManager.getPackageInfo(context.packageName,0) }
    @Suppress("DEPRECATION")
    val code=if(Build.VERSION.SDK_INT>=28)build.longVersionCode else build.versionCode.toLong()
    var quarantine by remember(s.id){mutableStateOf(false)}
    var disconnect by remember{mutableStateOf(false)}
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=12.dp),verticalArrangement=Arrangement.spacedBy(Gap)){
        Block(s.t("ظاهر و زبان","Appearance")){
            Toggle(s.t("حالت تاریک","Dark theme"),s.dark){vm.appearance(s.fa,it)}
            Toggle("فارسی  /  English",s.fa){vm.appearance(it,s.dark)}
        }
        if(s.demo) Action(s.t("خروج از پیش‌نمایش","Exit preview")){vm.demo(false)}
        else {
            Block(s.t("اتصال و لایسنس","Connection and licence")){
                Text(s.profile?.host.orEmpty())
                Hint(when(s.online){
                    true->s.t("درخواست پنل پذیرفته شد","Panel request accepted")
                    false->s.t("اتصال تأیید نشد","Connection unverified")
                    null->s.t("بررسی اتصال…","Checking connection…")
                })
                Hint(s.t("مدیریت اعتبار در D Licence انجام می‌شود. برای فعال‌سازی، کد را در وب D BOT وارد کنید.",
                    "D Licence manages validity. Activate your code on D BOT web."))
                QueueStatus(s,vm)
            }
            Block(s.t("پروفایل‌ها","Profiles")){
                for(p in s.profiles.filter{it.parent.isEmpty()}){
                    val label=(if(p.project=="dbot")"D BOT" else "D Licence")+"  ·  "+
                        (if(p.device)"•••• "+p.suffix else s.t("مدیر","Reviewer"))
                    Action((if(p.id==s.id)"✓  " else "")+label+"\n"+p.host,!s.loading && p.id!=s.id){vm.select(p.id)}
                }
                if(s.pollAt>0) {
                    Hint(s.t("آخرین پایش زمان‌بندی‌شده","Last scheduled check")+" • "+localTime(s.pollAt)+
                        if(s.pollOk)s.t(" • موفق"," • OK") else s.t(" • ناموفق"," • Failed"))
                    if(!s.pollOk && s.lastSuccess>0) Hint(s.t("آخرین موفقیت ","Last success ")+localTime(s.lastSuccess))
                } else Hint(s.t("هنوز پایش پس‌زمینه ثبت نشده است.","No background check recorded yet."))
                if(s.blocked) Action(s.t("بایگانی صف و قطع اتصال","Archive queue and disconnect"),!s.loading){quarantine=true}
                if(s.archived.isNotEmpty()) {
                    Hint(s.t("صف‌های بایگانی‌شده برای بررسی دستی","Archived queues for manual review"))
                    s.archived.forEach{Text(it)}
                }
                Action(s.t("افزودن اتصال","Add connection"),!s.loading,true){vm.add(true)}
                Action(s.t("قطع اتصال فعلی","Disconnect current profile"),!s.loading && s.queued==0){disconnect=true}
            }
            if(quarantine && s.blocked)Confirm(s,s.t("قطع اتصال مسدودشده؟","Disconnect blocked profile?"),
                s.t("صف‌های وابسته فقط در این گوشی رمزگذاری و بایگانی می‌شوند. رسیدها را دستی بررسی کنید. به اتصال تازه منتقل نمی‌شوند.",
                    "Related queues stay encrypted on this phone for manual reconciliation. They cannot be sent through a new connection."),
                {quarantine=false}){quarantine=false;vm.quarantine()}
            if(disconnect)Confirm(s,s.t("قطع اتصال؟","Disconnect?"),s.t("اتصال محلی و منابع وابسته حذف می‌شوند. برای اتصال دوباره لینک تازه لازم است.",
                "Removes the local profile and its linked sources. A fresh pairing link will be required."),{disconnect=false}){vm.disconnect()}
            Permissions(s,s.profile?.device==true)
        }
        Hint("DApp "+build.versionName+" • "+code+"\n© 2026 Darvish Style / D BOT")
    }
}

@Composable internal fun QueueStatus(s:Screen,vm:ReceiptModel) {
    Hint(s.t("در صف ارسال: ","Pending uploads: ")+s.num(s.queued))
    if(s.nearLimit) Hint(s.t("صف دستگاه به سقف ۵۰۰ رویداد نزدیک شده. اتصال را بررسی کنید.",
        "A device queue is near the 500-event limit. Check connectivity."))
    if(s.missed>0 || s.invalid>0) Hint(s.t(
        "از زمان اتصال، ثبت‌نشده به علت پر بودن صف ${s.num(s.missed)}، نامعتبر ${s.num(s.invalid)}. این موارد را دستی بررسی کنید.",
        "Since pairing, ${s.missed} not queued and ${s.invalid} invalid. Review manually."))
    if(s.lastUpload>0) Hint(s.t("آخرین ارسال موفق · ","Last upload · ")+
        java.text.DateFormat.getDateTimeInstance().format(java.util.Date(s.lastUpload)))
    if(s.missedFrom>0)Hint(s.t("بازهٔ ثبت‌نشده ","Missed interval ")+localTime(s.missedFrom)+" – "+localTime(s.missedUntil))
    if(s.warning)Text(s.t("صف یا دسترسی دستگاه را بررسی کنید. موارد نامعتبر را دستی پیگیری کنید.",
        "Check upload status and device access. Review invalid events manually."),color=MaterialTheme.colorScheme.error)
    if(s.queued>0 || s.warning)Action(s.t("ارسال دوباره","Retry upload")){vm.retry()}
}

internal fun Context.hasSms()=checkSelfPermission(android.Manifest.permission.RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED
internal fun Context.hasListener():Boolean=runCatching {
    val service=ComponentName(this,DepositListener::class.java)
    if(Build.VERSION.SDK_INT>=27)getSystemService(NotificationManager::class.java)!!.isNotificationListenerAccessGranted(service)
    else Settings.Secure.getString(contentResolver,"enabled_notification_listeners").orEmpty().split(':')
        .any{ComponentName.unflattenFromString(it)==service}
}.getOrDefault(false)

@Composable internal fun Permissions(s:Screen,bank:Boolean){
    val ctx=LocalContext.current
    var tick by remember{mutableIntStateOf(0)}
    var prompt by remember{mutableStateOf("")}
    var failed by remember{mutableStateOf(false)}
    val launcher=rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()){granted-> tick++;failed=!granted}
    LifecycleResumeEffect(Unit){tick++;onPauseOrDispose{}}
    val alerts=remember(tick){ctx.getSystemService(NotificationManager::class.java)!!.areNotificationsEnabled()}
    val sms=remember(tick){ctx.hasSms()}
    val listener=remember(tick){ctx.hasListener()}
    val battery=remember(tick){ctx.getSystemService(PowerManager::class.java)!!.isIgnoringBatteryOptimizations(ctx.packageName)}
    fun settings(intent:Intent){failed=runCatching{ctx.startActivity(intent)}.isFailure}
    fun appSettings()=settings(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+ctx.packageName)))
    Block(s.t("دسترسی‌ها و پس‌زمینه","Permissions and background")){
        if(bank) {
            Hint(s.t("دریافت از یک منبع کافی است. پس از دادن مجوز، منبع هر کارت را جداگانه تأیید کنید.",
                "One source is enough. After granting access, verify each card’s source separately."))
            if(ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY))
                Action((if(sms)"✓ " else "")+s.t("پیامک جدید","Incoming SMS")){if(sms)appSettings() else prompt="sms"}
            Action((if(listener)"✓ " else "")+s.t("اعلان‌های بانکی","Bank notifications")){
                if(listener)settings(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS)) else prompt="notifications"
            }
        } else if(!s.licence) {
            var active by remember{mutableStateOf(ReceiptMonitor.active==s.id)}
            LaunchedEffect(s.id){while(true){active=ReceiptMonitor.active==s.id;delay(1500)}}
            Hint(s.t("اعلان تغییر رسیدها بدون اطلاعات مالی. پایش زنده فقط با انتخاب شما و تا توقف یا محدودیت اندروید فعال است.",
                "Receipt updates contain no financial details. Live sync runs only when started, until stopped by you or Android."))
            Action((if(alerts)"✓ " else "")+s.t("اعلان‌های DApp","DApp alerts")){
                if(!alerts && Build.VERSION.SDK_INT>=33)launcher.launch(android.Manifest.permission.POST_NOTIFICATIONS)
                else settings(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,ctx.packageName))
            }
            Action(if(active)s.t("توقف پایش زنده","Stop live sync") else s.t("شروع پایش زنده","Start live sync"),active || alerts){
                val intent=Intent(ctx,ReceiptMonitor::class.java)
                failed=runCatching{if(active)ctx.stopService(intent) else ctx.startForegroundService(intent.putExtra("profile",s.id))}.isFailure
            }
        }
        Hint(if(battery)s.t("بهینه‌سازی باتری برای برنامه خاموش است.","Battery optimization is off for DApp.")
            else s.t("زمان‌بندی ممکن است به دلیل مدیریت باتری به تأخیر بیفتد.","Battery management may delay scheduled work."))
        Action(s.t("مدیریت باتری","Battery settings")){settings(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))}
        Action(s.t("تنظیمات برنامه","App settings")){appSettings()}
        if(failed) Hint(s.t("دسترسی یا عملیات در دسترس نیست. از بررسی دستی استفاده کنید.","Access or action unavailable. Use manual review."))
    }
    if(prompt.isNotEmpty()){
        val direct=prompt=="sms"
        val scope=if(direct)s.t("اندروید پیامک‌های جدید را در اختیار DApp می‌گذارد. برنامه صندوق پیامک را نمی‌خواند.",
            "Android delivers new SMS to DApp. DApp does not read the inbox.")
        else s.t("اندروید دسترسی به اعلان‌های برنامه‌های دیگر را می‌دهد. هنگام شناسایی منبع، اعلان‌های احتمالی روی گوشی بررسی می‌شوند.",
            "Android allows access to other apps’ notifications. During discovery, candidate notifications are examined locally.")
        Confirm(s,s.t("اجازهٔ پردازش برای تطبیق رسید","Allow receipt matching"),scope+"\n\n"+
            s.t("حتی در پس‌زمینه، مبلغ، زمان، مشخصات مقصد و منبع و هش پیگیریِ واریزهای منطبق در صف رمزگذاری‌شده ذخیره و به پنل مربوط ارسال می‌شوند. متن کامل و رمز ارسال نمی‌شوند. این دسترسی اختیاری و از تنظیمات اندروید قابل لغو است.",
                "Even in the background, matching deposits’ amount, time, destination details, source and hashed reference are queued in encrypted storage and sent to the corresponding panel. No full text or OTP is sent. Optional, revocable in Android settings."),{prompt=""}){
            if(direct)launcher.launch(android.Manifest.permission.RECEIVE_SMS)
            else settings(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
        }
    }
}
