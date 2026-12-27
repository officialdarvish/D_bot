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
import androidx.compose.runtime.saveable.rememberSaveable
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
@Composable internal fun Preferences(s:Screen,vm:ReceiptModel,pane:SettingsPane,screenshotsAllowed:Boolean,
    setScreenshotOptIn:(Boolean)->Unit,open:(SettingsPane)->Unit){
    val context=LocalContext.current
    val build=remember(context) { context.packageManager.getPackageInfo(context.packageName,0) }
    @Suppress("DEPRECATION")
    val code=if(Build.VERSION.SDK_INT>=28)build.longVersionCode else build.versionCode.toLong()
    var quarantine by remember(s.id){mutableStateOf(false)}
    var disconnect by remember{mutableStateOf(false)}
    var confirmScreenshots by remember{mutableStateOf(false)}
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=12.dp),verticalArrangement=Arrangement.spacedBy(Gap)){
        if(pane==SettingsPane.MAIN){
            Block(s.t("ظاهر و زبان","Appearance")){
                Text(s.t("تم","Theme"),style=MaterialTheme.typography.titleSmall)
                Row(Modifier.horizontalScroll(rememberScrollState()),horizontalArrangement=Arrangement.spacedBy(5.dp)){
                    for((mode,label) in listOf("system" to s.t("سیستم","System"),"dark" to s.t("تاریک","Dark"),"light" to s.t("روشن","Light"))){
                        FilterChip(s.themeMode==mode,{vm.theme(mode)},{Text(label)})
                    }
                }
                Text(s.t("زبان","Language"),style=MaterialTheme.typography.titleSmall)
                Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){
                    FilterChip(s.fa,{vm.language(true)},{Text("فارسی")})
                    FilterChip(!s.fa,{vm.language(false)},{Text("English")})
                }
            }
            Block(s.t("حریم خصوصی","Privacy")){
                Toggle(s.t("اجازه گرفتن اسکرین‌شات","Allow screenshots"),screenshotsAllowed){enabled->
                    if(enabled)confirmScreenshots=true else setScreenshotOptIn(false)
                }
                Hint(s.t("فقط برای نشست فعلی. صفحهٔ ورود لینک، منابع بانکی واقعی و جزئیات رسید واقعی همچنان محافظت می‌شوند.",
                    "Current session only. Pairing, live bank sources and live receipt details remain protected."))
            }
            if(confirmScreenshots)Confirm(s,s.t("اجازه گرفتن اسکرین‌شات؟","Allow screenshots?"),
                s.t("تصویر یا ضبط صفحه ممکن است مبلغ، شناسه و مشخصات اتصال را نشان دهد. قبل از اشتراک بررسی کنید. با خروج از برنامه این اجازه خاموش می‌شود.",
                    "Screenshots or recordings may show amounts, order IDs and connection information. Review before sharing. This resets when you leave the app."),
                {confirmScreenshots=false}){setScreenshotOptIn(true)}
            if(s.demo)Action(s.t("خروج از پیش‌نمایش","Exit preview")){vm.demo(false)}
            else Block{
                MenuRow(s.t("اتصالات","Connections"),s.profile?.host.orEmpty()){open(SettingsPane.CONNECTIONS)}
                HorizontalDivider()
                MenuRow(s.t("دسترسی‌ها","Permissions"),s.t("پیامک، اعلان و باتری","SMS, notifications and battery")){open(SettingsPane.PERMISSIONS)}
            }
        }
        if(pane!=SettingsPane.MAIN && s.demo){
            Block(s.t("پیش‌نمایش","Preview")){
                PulseTag(s,s.t("بدون اتصال واقعی","No live connection"),PulseTone.NEUTRAL)
                Hint(if(pane==SettingsPane.CONNECTIONS)s.t("برای مدیریت اتصال واقعی، از پیش‌نمایش خارج شوید و لینک پنل را وارد کنید.",
                    "Exit preview and pair a panel to manage real connections.")
                    else s.t("در پیش‌نمایش هیچ مجوز حساسی درخواست نمی‌شود. ابتدا به پنل متصل شوید.",
                    "No sensitive permissions are requested in preview. Pair your panel first."))
                Action(s.t("بازگشت به تنظیمات","Back to settings")){open(SettingsPane.MAIN)}
            }
        }
        if(pane==SettingsPane.CONNECTIONS && !s.demo){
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
                    if(p.id==s.id) {
                        Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(6.dp)){
                            Text(label,Modifier.weight(1f))
                            PulseTag(s,s.t("انتخاب‌شده","Selected"),PulseTone.INFO)
                        }
                        Hint(p.host)
                    } else MenuRow(label,p.host+" · "+s.t("برای بررسی انتخاب کنید","Select to check"),!s.loading){vm.select(p.id)}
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
        }
        if(pane==SettingsPane.PERMISSIONS && !s.demo){
            if(!s.receiver)Block(s.t("دریافت واریز","Deposit capture")){
                InfoRow(s.t("پیامک","SMS"),s.accessLabel(AccessUiState.NOT_REQUIRED))
                InfoRow(s.t("اعلان بانکی","Bank notifications"),s.accessLabel(AccessUiState.NOT_REQUIRED))
                Hint(s.t("نقش مدیر برای بررسی دستی به این مجوزها نیاز ندارد. منبع مخصوص کارت را در بخش منابع بانکی تنظیم کنید.",
                    "Reviewers need no deposit access. Configure a card-specific receiver in Bank sources."))
            }
            Permissions(s,s.profile?.device==true)
        }
        Hint("DApp "+build.versionName+" • "+code+"\n© 2026 Darvish Style / D BOT")
    }
}

@Composable internal fun QueueStatus(s:Screen,vm:ReceiptModel) {
    Hint(s.t("در صف ارسال: ","Pending uploads: ")+s.num(s.queued))
    if(s.paused)Hint(s.t("ارسال متوقف است. دسترسی، روش انتخاب‌شده و اعتبار منبع همین کارت را بررسی کنید. صف قبلی حفظ شده است.",
        "Uploads paused. Check permission, the chosen method and this card’s source validity. The queue is preserved."))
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
    if(s.queued>0 || s.warning)Action(s.t("تلاش دوباره برای موارد مجاز","Retry eligible uploads")){vm.retry()}
}

internal fun Context.hasSms()=checkSelfPermission(android.Manifest.permission.RECEIVE_SMS)==PackageManager.PERMISSION_GRANTED
internal fun Context.hasListener():Boolean=runCatching {
    val service=ComponentName(this,DepositListener::class.java)
    if(Build.VERSION.SDK_INT>=27)getSystemService(NotificationManager::class.java)!!.isNotificationListenerAccessGranted(service)
    else Settings.Secure.getString(contentResolver,"enabled_notification_listeners").orEmpty().split(':')
        .any{ComponentName.unflattenFromString(it)==service}
}.getOrDefault(false)

@Composable internal fun Welcome(s:Screen) {
    var step by rememberSaveable { mutableIntStateOf(1) }
    if(step==0)return
    Block(s.t("شروع کار","Getting started")+"  "+s.num(step)+" / "+s.num(2)) {
        LinearProgressIndicator(progress={step/2f},modifier=Modifier.fillMaxWidth())
        Hint(if(step==1)s.t("برای بررسی دستی رسیدها فقط لینک پنل را وارد کنید. نقش مدیر به پیامک یا اعلان بانکی نیاز ندارد.",
            "Enter a panel link to review receipts manually. Reviewers need no SMS or bank notification access.")
        else s.t("برای دریافت واریز پس از اتصال، در «منابع بانکی» یک روش را برای کارت انتخاب و منبع را تأیید کنید. دسترسی‌ها اختیاری‌اند و صندوق پیامک خوانده نمی‌شود.",
            "To capture deposits after pairing, choose a method in Bank sources and verify the source for that card. Permissions are optional. DApp does not read the inbox."))
        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.SpaceBetween){
            TextButton(onClick={step=0}) { Text(s.t("رد شدن","Skip")) }
            TextButton(onClick={step=if(step==1)2 else 0}) {
                Text(if(step==1)s.t("دسترسی‌های اختیاری","Optional access") else s.t("شروع","Get started"))
            }
        }
    }
}

@Composable internal fun Permissions(s:Screen,bank:Boolean){
    if(s.demo)return
    val ctx=LocalContext.current
    val id=s.child.ifEmpty{s.id}
    var tick by remember{mutableIntStateOf(0)}
    val decisions=remember(ctx){ctx.getSharedPreferences("permission_ui_v1",Context.MODE_PRIVATE)}
    fun attempted(type:Channel)=decisions.getBoolean(type.name,false)
    fun record(type:Channel){decisions.edit().putBoolean(type.name,true).apply();tick++}
    var prompt by remember(id){mutableStateOf("")}
    var choice by rememberSaveable(id){mutableStateOf("")}
    var failed by remember(id){mutableStateOf(false)}
    // A grant belongs to the whole app. Only the explicit card action below starts capture.
    val request=rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()){granted->
        tick++;failed=!granted
    }
    LifecycleResumeEffect(id){tick++;onPauseOrDispose{}}
    val alerts=remember(tick){ctx.getSystemService(NotificationManager::class.java)?.areNotificationsEnabled()==true}
    val battery=remember(tick){ctx.getSystemService(PowerManager::class.java)?.isIgnoringBatteryOptimizations(ctx.packageName)==true}
    fun settings(intent:Intent){failed=runCatching{ctx.startActivity(intent)}.isFailure}
    fun ask(permission:String){failed=runCatching{request.launch(permission)}.isFailure}
    fun listenerSettings()=settings(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
    fun appSettings()=settings(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+ctx.packageName)))
    if(bank && s.receiver && id.isNotBlank()) {
        val label=s.profiles.firstOrNull{it.id==id}?.suffix.orEmpty()
        Block(s.t("دریافت واریز","Deposit capture")+"  •••• "+label){
            Hint(s.t("یک روش کافی است. در حالت دستی هر دو را خاموش بگذارید. پیامک به‌تنهایی اصالت پرداخت را ثابت نمی‌کند.",
                "One method is enough. Leave both off for manual review. SMS alone cannot prove payment."))
            for(type in Channel.entries) {
                val sms=type==Channel.SMS
                val name=if(sms)s.t("پیامک جدید","Incoming SMS") else s.t("اعلان بانکی","Bank notifications")
                val active=remember(tick,type,id){Consent.active(ctx,id,type)}
                if(sms && !ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_TELEPHONY) && !active)continue
                val granted=remember(tick,type){if(sms)ctx.hasSms() else ctx.hasListener()}
                val rationale=if(sms)(ctx as? android.app.Activity)?.shouldShowRequestPermissionRationale(android.Manifest.permission.RECEIVE_SMS)==true else false
                val access=accessUiState(true,granted,active,attempted(type),rationale)
                Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(7.dp)){
                    Text(name,Modifier.weight(1f),style=MaterialTheme.typography.titleSmall)
                    PulseTag(s,s.accessLabel(access),when(access){
                        AccessUiState.GRANTED->PulseTone.GOOD
                        AccessUiState.DENIED,AccessUiState.DENIED_OR_RESTRICTED->PulseTone.ERROR
                        else->PulseTone.NEUTRAL
                    })
                }
                if(access==AccessUiState.DENIED_OR_RESTRICTED){
                    Hint(s.t("اندروید ممکن است مجوز را محدود کرده باشد. DApp نمی‌تواند آن را به اجبار فعال کند؛ بررسی دستی همچنان در دسترس است.",
                        "Android may restrict this permission. DApp cannot force access; manual review remains available."))
                    TextButton(onClick={appSettings()}){Text(s.t("بررسی تنظیمات برنامه در اندروید","Review Android app settings"))}
                }
                if(active) {
                    Action("✓  "+name+" · "+s.t("توقف برای این کارت","Stop for this card")){
                        failed=!Consent.set(ctx,id,type,false);tick++;choice=""
                    }
                    if(!sms) TextButton(onClick={listenerSettings()}){Text(s.t("لغو دسترسی در اندروید","Revoke in Android"))}
                } else Action(if(granted)s.t("فعال‌سازی برای این کارت","Enable for this card")+" · "+name
                    else s.t("تنظیم مجوز","Set permission")+" · "+name) {choice=type.name;failed=false}
            }
            Channel.entries.find{it.name==choice}?.let { type ->
                val sms=type==Channel.SMS
                val granted=remember(tick,type){if(sms)ctx.hasSms() else ctx.hasListener()}
                HorizontalDivider()
                Text(if(granted)s.t("۲ از ۲ · فعال‌سازی برای این کارت","2 of 2 · Enable for this card")
                    else s.t("۱ از ۲ · دسترسی اندروید","1 of 2 · Android access"))
                Hint(if(sms)s.t("اندروید پیامک‌های جدید را به برنامه تحویل می‌دهد. فقط فرستنده‌های مشخص برای تشخیص واریز بررسی می‌شوند. صندوق و پیامک‌های زمان توقف خوانده نمی‌شوند.",
                    "Android delivers new SMS to DApp. Only selected senders are checked for deposits. No inbox access or recovery of messages from periods when capture was off.")
                    else s.t("اندروید دسترسی به اعلان‌های برنامه‌های دیگر را می‌دهد. DApp ابتدا برنامهٔ مبدأ را بررسی می‌کند. فقط اعلان منبع انتخابی برای تشخیص واریز خوانده می‌شود.",
                    "Android grants access to other apps’ notifications. DApp checks the posting app first and reads selected sources for deposits."))
                Hint(s.t("نمونه‌گیری روی گوشی است. برای منبع تأییدشده حتی در پس‌زمینه، مبلغ، زمان، مشخصات مقصد و منبع و هش پیگیری در صف رمزگذاری‌شده می‌مانند و با HTTPS به این پنل می‌روند. متن و رمز ارسال نمی‌شوند.",
                    "Sampling is local. For verified sources, even in the background, the encrypted queue stores amount, time, destination details, source and hashed reference for HTTPS delivery to this panel. No message body or OTP is sent."))
                Text(s.profile?.host.orEmpty())
                Hint(s.t("با توقف این کارت یا لغو دسترسی در تنظیمات اندروید، دریافت و ارسال متوقف می‌شود. با فعال‌سازی دوباره، صف قبلی این منبع هم ارسال می‌شود.",
                    "Stop this card or revoke access in Android settings to pause collection and uploads. Enabling again resumes this source’s pending queue."))
                if(granted)Action(s.t("موافقم و برای این کارت فعال می‌کنم","Agree and enable for this card"),primary=true){
                    failed=!Consent.set(ctx,id,type,true)
                    if(!failed){choice="";UploadJob.send(ctx.applicationContext,id)}
                    tick++
                }
                else Action(if(sms)s.t("درخواست مجوز پیامک","Request SMS permission") else s.t("تنظیم دسترسی اعلان","Open notification access"),primary=true){
                    record(type)
                    if(sms)ask(android.Manifest.permission.RECEIVE_SMS) else listenerSettings()
                }
                Action(s.t("فعلاً نه","Not now")){choice="";failed=false}
            }
        }
    }
    Block(s.t("دسترسی‌های اختیاری","Optional access")){
        if(bank || !s.licence)Action((if(alerts)"✓ " else "")+s.t("اعلان‌های DApp","DApp alerts")){prompt="alerts"}
        if(!bank && !s.licence) {
            var active by remember(s.id){mutableStateOf(ReceiptMonitor.active==s.id)}
            LaunchedEffect(s.id){while(true){active=ReceiptMonitor.active==s.id;delay(1500)}}
            Hint(s.t("پایش زنده با پنل فقط با انتخاب شما تا توقف یا محدودیت اندروید فعال است.",
                "Live panel sync runs only when started, until stopped by you or Android."))
            Action(if(active)s.t("توقف پایش زنده","Stop live sync") else s.t("شروع پایش زنده","Start live sync"),active || alerts){
                val intent=Intent(ctx,ReceiptMonitor::class.java)
                failed=runCatching{if(active)ctx.stopService(intent) else ctx.startForegroundService(intent.putExtra("profile",s.id))}.isFailure
            }
        }
        Hint(if(battery)s.t("بهینه‌سازی باتری برای برنامه خاموش است.","Battery optimization is off for DApp.")
            else s.t("مدیریت باتری ممکن است زمان‌بندی را به تأخیر بیندازد.","Battery management may delay scheduled work."))
        Action(s.t("مدیریت باتری","Battery settings")){prompt="battery"}
        Action(s.t("تنظیمات برنامه","App settings")){appSettings()}
        if(failed) Hint(s.t("دسترسی فعال نشد. بررسی دستی در دسترس است. در صورت تمایل تنظیمات اندروید را بررسی کنید.",
            "Access unavailable. Manual review still works. You can check Android settings."))
    }
    if(prompt=="alerts")Confirm(s,s.t("اعلان‌های خود DApp","DApp’s own alerts"),
        s.t("فقط برای هشدار ظرفیت صف یا تغییر رسید در پس‌زمینه روی این گوشی است. جزئیات مالی نمایش داده نمی‌شود. اطلاعاتی به بیرون نمی‌فرستد. از تنظیمات اعلان برنامه قابل لغو است.",
            "Show queue warnings or receipt updates on this phone in the background, without financial details. This permission sends nothing off-device. Turn it off in app notification settings."),{prompt=""}){
        if(!alerts && Build.VERSION.SDK_INT>=33)ask(android.Manifest.permission.POST_NOTIFICATIONS)
        else settings(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,ctx.packageName))
    }
    if(prompt=="battery")Confirm(s,s.t("مدیریت باتری","Battery settings"),
        s.t("کاهش محدودیت می‌تواند به اجرای صف و بررسی اتصال در پس‌زمینه کمک کند و مصرف باتری را افزایش دهد. دسترسی به داده یا مقصد جدیدی اضافه نمی‌شود. از همین تنظیمات قابل بازگشت است.",
            "Less restriction may help background uploads and connection checks but can use more battery. No new data access or destinations. You can undo changes in the same settings."),{prompt=""}){
        settings(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
    }
}
