package ir.dbot.receipts

import android.Manifest.permission.*
import android.app.NotificationManager
import android.content.*
import android.content.pm.PackageManager
import android.net.Uri
import android.os.*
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

@Composable private fun AccessHeader(mark:Mark,label:String,detail:String,owner:String=""){
    Row(Modifier.fillMaxWidth().padding(vertical=4.dp),verticalAlignment=Alignment.CenterVertically,
        horizontalArrangement=Arrangement.spacedBy(12.dp)){
        Glyph(mark,24,MaterialTheme.colorScheme.primary)
        Column(Modifier.weight(1f)){
            Row(verticalAlignment=Alignment.CenterVertically){
                Text(label,Modifier.weight(1f),style=MaterialTheme.typography.titleMedium)
                if(owner.isNotBlank() && !compact())Hint(owner)
            }
            Hint(detail)
        }
    }
}

@Composable private fun StatusBadge(s:Screen,state:AccessUiState) {
    PulseTag(s,s.accessLabel(state),when(state){
        AccessUiState.GRANTED->PulseTone.GOOD
        AccessUiState.NOT_REQUIRED->PulseTone.NEUTRAL
        AccessUiState.NOT_GRANTED->PulseTone.WAITING
        else->PulseTone.ERROR
    },Modifier.widthIn(max=140.dp))
}

@Composable internal fun Permissions(s:Screen,bank:Boolean,sync:(()->Unit)?=null) {
    val ctx=LocalContext.current
    val id=s.child.ifEmpty{s.id}
    val preflight=id.isBlank()
    val eligible=bank || preflight || s.demo
    val receiver=bank && s.receiver && id.isNotBlank() && !s.demo
    val prefs=remember(ctx){ctx.getSharedPreferences("permission_ui_v1",Context.MODE_PRIVATE)}
    var tick by remember{mutableIntStateOf(0)}
    var prompt by remember(id){mutableStateOf("")}
    var failed by remember{mutableStateOf(false)}
    var used by rememberSaveable(id){mutableStateOf("")}
    LifecycleResumeEffect(id){tick++;onPauseOrDispose{}}
    val check=remember(tick){ctx.smsAccess()}
    val sms=check.granted
    val listener=remember(tick){ctx.hasListener()}
    val alerts=remember(tick){ctx.getSystemService(NotificationManager::class.java)?.areNotificationsEnabled()==true &&
        (Build.VERSION.SDK_INT<33 || ctx.checkSelfPermission(POST_NOTIFICATIONS)==PackageManager.PERMISSION_GRANTED)}
    val battery=remember(tick){ctx.getSystemService(PowerManager::class.java)?.isIgnoringBatteryOptimizations(ctx.packageName)==true}
    val smsState=accessUiState(eligible,sms,check.restricted,prefs.getBoolean("denied_sms",false))
    var listenerBlocked by remember{mutableStateOf(AccessSession.listenerSettingsBlocked)}
    val listenerState=accessUiState(eligible,listener,listenerBlocked,false)
    val alertState=accessUiState(true,alerts,Build.VERSION.SDK_INT>=33 && ctx.policyDenies(POST_NOTIFICATIONS),prefs.getBoolean("denied_alerts",false))
    LaunchedEffect(sms,listener,alerts){
        // A later Android grant supersedes a past negative callback.
        if(sms || listener || alerts) prefs.edit().apply{
            if(sms)remove("denied_sms")
            if(listener){AccessSession.listenerSettingsBlocked=false;listenerBlocked=false}
            if(alerts)remove("denied_alerts")
        }.apply()
    }
    val smsRequest=rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()){granted->
        prefs.edit().putBoolean("denied_sms",!granted).apply();tick++;failed=false
    }
    val alertRequest=rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()){granted->
        prefs.edit().putBoolean("denied_alerts",!granted).apply();tick++;failed=false
    }
    fun settings(intent:Intent):Boolean{
        return try{ctx.startActivity(intent);failed=false;true}catch(_:ActivityNotFoundException){failed=true;false}
            catch(_:SecurityException){failed=true;false}
    }
    fun appSettings(){settings(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS,Uri.parse("package:"+ctx.packageName)))}
    fun listenerSettings(){
        listenerBlocked=false
        AccessSession.listenerSettingsBlocked=false
        val component=ComponentName(ctx,DepositListener::class.java)
        fun denied(){
            listenerBlocked=true
            AccessSession.listenerSettingsBlocked=true
            failed=true
        }
        if(Build.VERSION.SDK_INT>=30){
            try{
                ctx.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_DETAIL_SETTINGS)
                    .putExtra(Settings.EXTRA_NOTIFICATION_LISTENER_COMPONENT_NAME,component.flattenToString()))
                return
            } catch(_:ActivityNotFoundException){
                // This ROM has no per-service activity. Use Android's standard list.
            } catch(_:SecurityException){denied();return}
        }
        try{
            ctx.startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
            failed=false
        } catch(_:SecurityException){denied()}
        catch(_:ActivityNotFoundException){failed=true}
        tick++
    }
    fun select(key:String){prompt=key;used=key;failed=false}
    val review=s.t("بررسی تنظیمات برنامه","Review system settings")
    val unknown=s.t("اندروید دسترسی نداده است. اگر گزینه غیرفعال است، اطلاعات برنامه و سیاست نصب را بررسی کنید. بررسی دستی در دسترس است.",
        "Android has not granted access. If the switch is disabled, check App info and installation policy. Manual review remains available.")
    if(sync!=null)TitleBlock(s.t("دسترسی‌ها","Permissions"),s.t("انتخاب شما، داده‌های شما","Your choice, your data."))
    AccessHeader(Mark.PHONE,s.t("مجوزهای اندروید","Android permissions"),
        s.t("مجوز سیستم از فعال‌سازی کارت جداست.","Access is granted at the system level."),s.t("مدیریت اندروید","Managed by Android"))
    PanelBox{
        Row(Modifier.heightIn(min=46.dp),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
            Glyph(Mark.SMS)
            Text(s.t("پیامک جدید","Incoming SMS"),Modifier.weight(1f),style=MaterialTheme.typography.titleMedium)
            StatusBadge(s,smsState)
        }
        Hint(when(smsState){
            AccessUiState.NOT_REQUIRED->s.t("برای بررسی دستی، پیامک لازم نیست. گیرندهٔ یک کارت را از منابع انتخاب کنید.",
                "Manual review needs no SMS. Select a card receiver in Sources.")
            AccessUiState.GRANTED->s.t("فقط پیامک‌های جدید. صندوق خوانده نمی‌شود.","Incoming SMS only. No inbox access.")
            AccessUiState.RESTRICTED->s.t("سیاست دستگاه استفاده از پیامک را محدود کرده است. با مدیر دستگاه بررسی کنید.",
                "Device policy restricts SMS. Check with the device administrator.")
            AccessUiState.DENIED->unknown
            else->s.t("برای تشخیص واریز از پیامک به رضایت شما نیاز است. می‌توانید دستی ادامه دهید.",
                "New deposit SMS requires your approval. You can continue manually.")
        })
        if(eligible){
            if(!sms && smsState!=AccessUiState.RESTRICTED && !s.demo)
                StrokeButton(s.t("بررسی درخواست پیامک","Review SMS request"),Mark.SMS){select("sms")}
            StrokeButton(review,Mark.GEAR){appSettings()}
            if(smsState==AccessUiState.DENIED || smsState==AccessUiState.RESTRICTED)
                Hint(s.t("اطلاعات برنامه ← مجوزها ← پیامک. اگر «مجاز» غیرفعال است، DApp نمی‌تواند محدودیت نصب یا دستگاه را لغو کند.",
                    "App info → Permissions → SMS. If Allow is greyed out, DApp cannot override device or installation restrictions."))
        }
        Spacer(Modifier.height(4.dp))
    }
    AccessHeader(Mark.STACK,s.t("انتخاب‌های DApp","DApp opt-ins"),s.t("امکانات اختیاری","Features you can allow or keep off."),
        s.t("با اجازهٔ اندروید","Android access"))
    PanelBox {
        for(isBank in listOf(true,false)){
            val tag=if(isBank)listenerState else alertState
            val key=if(isBank)"listener" else "alerts"
            Row(Modifier.fillMaxWidth().clickable(enabled=tag!=AccessUiState.NOT_REQUIRED){select(key)}
                .heightIn(min=56.dp).padding(vertical=6.dp),verticalAlignment=Alignment.CenterVertically,
                horizontalArrangement=Arrangement.spacedBy(8.dp)){
                Glyph(if(isBank)Mark.BANK else Mark.BELL)
                Column(Modifier.weight(1f)){
                    Text(if(isBank)s.t("اعلان بانکی","Bank notifications") else s.t("اعلان‌های DApp","DApp alerts"),
                        style=MaterialTheme.typography.titleSmall)
                    Hint(if(isBank)s.t("تشخیص واریز بانکی","Receive bank notifications") else s.t("هشدارهای برنامه","Updates and alerts"))
                }
                StatusBadge(s,tag)
                if(tag!=AccessUiState.NOT_REQUIRED)Glyph(Mark.NEXT,15)
            }
            if(isBank)HorizontalDivider()
        }
        if(!listener && eligible && (used=="listener" || prefs.getBoolean("LISTENER",false) || listenerBlocked)){
            Hint(unknown)
            Hint(s.t("دسترسی ویژه ← دسترسی اعلان‌ها ← DApp. اگر اندروید اجازه نمی‌دهد و گزینهٔ رسمی در اطلاعات برنامه نیست، با پشتیبانی دستگاه بررسی کنید.",
                "Special app access → Notification access → DApp. If blocked with no option in App info, check with device support."))
            TextButton(onClick={appSettings()}){Text(review)}
        }
        if(!alerts && alertState in listOf(AccessUiState.DENIED,AccessUiState.RESTRICTED))
            TextButton(onClick={settings(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,ctx.packageName))}){Text(review)}
    }
    if(receiver){
        val label=s.profiles.firstOrNull{it.id==id}?.suffix.orEmpty()
        Block(s.t("دریافت برای کارت","Capture for card")+"  •••• "+label){
            Hint(s.t("یک منبع تأییدشده کافی است. پیامک به‌تنهایی اثبات پرداخت نیست.",
                "One verified source is sufficient. SMS alone cannot prove payment."))
            for(type in Channel.entries) {
                val on=remember(tick,id,type){Consent.active(ctx,id,type)}
                Toggle(if(type==Channel.SMS)s.t("پیامک","SMS") else s.t("اعلان بانکی","Bank notifications"),on){enable->
                    if(!enable){failed=!Consent.set(ctx,id,type,false);tick++}
                    else select(if(type==Channel.SMS)"sms" else "listener")
                }
            }
        }
    }
    AccessHeader(Mark.POWER,s.t("دستگاه و همگام‌سازی","Device and sync"),
        s.t("اجرای پس‌زمینه و بررسی اتصال","General app behavior and background work."))
    PanelBox{
        MenuRow(s.t("مصرف باتری","Battery usage"),
            if(battery)s.t("بهینه‌سازی خاموش است","Optimization off") else s.t("زمان‌بندی ممکن است به تأخیر بیفتد","Battery limits may delay checks"),mark=Mark.BATTERY){select("battery")}
        if(sync!=null && !preflight){
            HorizontalDivider()
            MenuRow(s.t("همگام‌سازی","Sync"),s.t("وضعیت صف و پایش","Keep data and state up to date"),mark=Mark.SYNC){sync()}
        }
    }
    if(!bank && !s.licence && !s.demo && !preflight) {
        var active by remember(s.id){mutableStateOf(ReceiptMonitor.active==s.id)}
        LaunchedEffect(s.id){while(true){active=ReceiptMonitor.active==s.id;delay(1500)}}
        Hint(s.t("پایش زنده با پنل فقط به انتخاب شما تا توقف یا محدودیت اندروید فعال است.",
            "Live sync runs only when started, until stopped by you or Android."))
        Action(if(active)s.t("توقف پایش زنده","Stop live sync") else s.t("شروع پایش زنده","Start live sync"),active || alerts){
            val intent=Intent(ctx,ReceiptMonitor::class.java)
            failed=runCatching{if(active)ctx.stopService(intent) else ctx.startForegroundService(intent.putExtra("profile",s.id))}.isFailure
        }
    }
    if(s.demo)Hint(s.t("وضعیت مجوزهای واقعی این دستگاه نمایش داده می‌شود. در پیش‌نمایش دریافت و ارسال خاموش است.",
        "Showing actual system grants. Preview does not collect or send deposits."))
    if(failed)Hint(s.t("اندروید این صفحه را باز نکرد. از تنظیمات برنامه بررسی کنید.","Android did not open this page. Check App info."))
    if(prompt in listOf("sms","listener")){
        val direct=prompt=="sms"
        val granted=if(direct)sms else listener
        val type=if(direct)Channel.SMS else Channel.LISTENER
        val explanation=if(direct)s.t("اندروید پیامک‌های جدید را به برنامه تحویل می‌دهد. فقط فرستنده‌های مشخص برای تشخیص واریز بررسی می‌شوند. صندوق خوانده نمی‌شود.",
            "Android delivers new SMS. Only selected senders are checked for deposits. There is no inbox access.")
            else s.t("اندروید به اعلان‌های برنامه‌های دیگر دسترسی می‌دهد. DApp برنامهٔ مبدأ را قبل از متن بررسی می‌کند. این مجوز را در تنظیمات رسمی تأیید کنید.",
                "Android grants access to other apps’ notifications. DApp checks the posting app before content. Enable only in Android settings.")
        val destination=if(receiver)s.profile?.host.orEmpty() else s.t("پنل کارت پس از اتصال","Paired card panel after setup")
        val message=explanation+"\n\n"+s.t("فقط پس از اتصال و فعال‌سازی کارت، حتی در پس‌زمینه، مبلغ، زمان، مشخصات مقصد و منبع و هش پیگیری در صف رمزگذاری‌شده می‌ماند و با HTTPS به این مقصد می‌رود. متن و رمز ذخیره یا ارسال نمی‌شود.",
            "Only after pairing and enabling a card, even in the background, the encrypted queue stores amount, time, destination details, source and hashed reference for HTTPS delivery. No raw message or OTP is stored or sent.")+
            "\n"+destination+"\n\n"+s.t("از همین کارت یا تنظیمات اندروید متوقف کنید. فعال‌سازی مجدد، ارسال صف قبلی را از سر می‌گیرد.",
                "Stop from this card or Android settings. Re-enabling resumes previous queued events.")
        val enableCard=receiver && granted && !Consent.active(ctx,id,type)
        Confirm(s,if(enableCard)s.t("فعال‌سازی برای همین کارت؟","Enable for this card?")
            else if(direct)s.t("مجوز پیامک جدید","Incoming SMS permission") else s.t("دسترسی اعلان اندروید","Android notification access"),
            if(s.demo)s.t("برای فعال‌سازی دسترسی از پیش‌نمایش خارج شوید. اطلاعات برنامه در اندروید باز می‌شود.",
                "Exit preview to request access. Open Android App info.") else message,{prompt=""}){
            when{
                s.demo->appSettings()
                enableCard->{failed=!Consent.set(ctx,id,type,true);if(!failed)UploadJob.send(ctx.applicationContext,id);tick++}
                !direct->{prefs.edit().putBoolean(type.name,true).apply();listenerSettings()}
                check.runtime || smsState==AccessUiState.RESTRICTED->appSettings()
                else->failed=runCatching{smsRequest.launch(RECEIVE_SMS)}.isFailure
            }
        }
    }
    if(prompt=="alerts")Confirm(s,s.t("اعلان‌های خود DApp","DApp’s own alerts"),
        s.t("فقط هشدار صف یا تغییر رسید در پس‌زمینه روی این گوشی نمایش داده می‌شود. اطلاعاتی به بیرون نمی‌فرستد. از تنظیمات اعلان برنامه قابل لغو است.",
            "Show queue or receipt alerts on this phone in the background. No data leaves this device through this permission. Revoke in notification settings."),{prompt=""}){
        if(!alerts && Build.VERSION.SDK_INT>=33 && !s.demo && alertState!=AccessUiState.RESTRICTED)
            failed=runCatching{alertRequest.launch(POST_NOTIFICATIONS)}.isFailure
        else settings(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE,ctx.packageName))
    }
    if(prompt=="battery")Confirm(s,s.t("مدیریت باتری","Battery settings"),
        s.t("کاهش محدودیت می‌تواند به اجرای صف و بررسی اتصال در پس‌زمینه کمک کند و مصرف را افزایش دهد. دسترسی به داده یا مقصد جدیدی اضافه نمی‌شود. از همین تنظیمات قابل بازگشت است.",
            "Fewer limits may help uploads and connection checks but use more battery. No new data access or destinations. Undo in the same settings."),{prompt=""}){
        settings(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
    }
}
