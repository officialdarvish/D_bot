package ir.dbot.receipts

import android.app.NotificationManager
import android.content.*
import android.content.pm.PackageManager
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.geometry.*
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.ui.graphics.SolidColor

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
            TitleBlock(s.t("تنظیمات","Settings"),s.t("رفتار و ظاهر برنامه را انتخاب کنید","Customize DApp behavior and preferences"))
            PanelBox {
                Choices(Mark.COLOR,s.t("ظاهر","Appearance"),s.t("سیستم، تاریک یا روشن","System, Dark or Light"),
                    listOf("system" to s.t("سیستم","System"),"dark" to s.t("تاریک","Dark"),"light" to s.t("روشن","Light")),s.themeMode,vm::theme)
                HorizontalDivider()
                Choices(Mark.WORLD,s.t("زبان","Language"),s.t("زبان برنامه","App language"),
                    listOf("en" to "English","fa" to s.t("فارسی","Persian")),if(s.fa)"fa" else "en"){vm.language(it=="fa")}
            }
            PanelBox{
                MenuRow(s.t("بررسی اتصال","Connection checks"),s.t("آخرین موفقیت · ","Last success · ")+s.elapsed(s.lastSuccess),mark=Mark.BEAT){open(SettingsPane.CONNECTIONS)}
                HorizontalDivider()
                MenuRow(s.t("صف ارسال","Queue"),s.num(s.queued)+s.t(" مورد در صف"," pending"),mark=Mark.STACK){open(SettingsPane.SYNC)}
            }
            PanelBox{
                MenuRow(s.t("اعلان‌ها","Notifications"),s.t("مدیریت دسترسی‌ها و اعلان‌ها","Manage alerts and delivery"),mark=Mark.BELL){open(SettingsPane.PERMISSIONS)}
                HorizontalDivider()
                MenuRow(s.t("امنیت و حریم خصوصی","Security and Privacy"),s.t("اسکرین‌شات و دسترسی‌ها","Screenshots, data and permissions"),mark=Mark.SHIELD){open(SettingsPane.PRIVACY)}
                HorizontalDivider()
                MenuRow(s.t("راهنما","Help"),s.t("پرسش‌های متداول","FAQs and support"),mark=Mark.HELP){open(SettingsPane.HELP)}
                HorizontalDivider()
                MenuRow(s.t("دربارهٔ برنامه","About DApp"),s.t("نسخهٔ ","Version ")+build.versionName,mark=Mark.INFO){open(SettingsPane.ABOUT)}
            }
            if(s.demo)Action(s.t("خروج از پیش‌نمایش","Exit preview")){vm.demo(false)}
        }
        if(pane==SettingsPane.PRIVACY){
            TitleBlock(s.t("حریم خصوصی","Privacy"),s.t("کنترل نمایش اطلاعات","Control what can be captured"))
            Block {
                Toggle(s.t("اجازه گرفتن اسکرین‌شات","Allow screenshots"),screenshotsAllowed){enabled->
                    if(enabled)confirmScreenshots=true else setScreenshotOptIn(false)
                }
                Hint(s.t("انتخاب شما برای همهٔ صفحه‌ها، تصاویر رسید و پنجره‌ها تا زمان خاموش کردن باقی می‌ماند. لینک اتصال مخفی می‌ماند.",
                    "Applies to all screens, receipt photos and dialogs until switched off. Pairing credentials stay masked."))
                MenuRow(s.t("دسترسی‌ها","Permissions"),mark=Mark.PHONE){open(SettingsPane.PERMISSIONS)}
            }
            if(confirmScreenshots)Confirm(s,s.t("اجازه گرفتن اسکرین‌شات؟","Allow screenshots?"),
                s.t("تصویر و ضبط صفحه و پیش‌نمایش برنامه‌های اخیر ممکن است جزئیات بانکی و تصویر رسید را نشان دهند. این انتخاب پس از بستن برنامه باقی می‌ماند. فقط در محیط مطمئن فعال کنید.",
                    "Screenshots, recordings and recent-app previews may show bank details and receipt photos. This choice persists after closing DApp. Enable only in a trusted environment."),
                {confirmScreenshots=false}){setScreenshotOptIn(true)}
        }
        if(pane==SettingsPane.HELP)Block(s.t("راهنما","Help")){
            Hint(s.t("برای بررسی دستی، لینک خصوصی پنل را وارد کنید. برای دریافت رویداد، در بخش منابع روش همان کارت را انتخاب و با گردش حساب تطبیق دهید.",
                "For manual review, pair your panel. For deposits, choose a method in Sources and verify the card against the account statement."))
            Hint(s.t("اگر اندروید دسترسی را مسدود کرد، وضعیت را در تنظیمات رسمی بررسی کنید. برای پیگیری فقط شناسهٔ سفارش را به پشتیبانی پنل بدهید.",
                "If Android blocks access, review system settings. For support, share only the order ID with your panel administrator."))
        }
        if(pane==SettingsPane.ABOUT)Block("DApp"){
            Text("DApp "+build.versionName+" • "+code)
            Hint("© 2026 Darvish Style / D BOT")
            Hint(s.t("اتصال امن به D BOT و D Licence","Secure pairing with D BOT and D Licence"))
        }
        if(pane==SettingsPane.CONNECTIONS){
            Connections(s,vm)
        }
        if(pane==SettingsPane.SYNC && s.id.isNotBlank()){
            Block(s.t("صف و همگام‌سازی","Queue and sync")){
                Text(s.profile?.host.orEmpty())
                if(s.demo)Hint(s.t("پیش‌نمایش صف","Queue preview")+" · "+s.num(s.queued)) else QueueStatus(s,vm)
                Hint(s.t("اهداف زمان‌بندی، پایش اتصال هر ۵ دقیقه و بررسی صف هر ۱۵ دقیقه است. اندروید ممکن است اجرای کارها را به تأخیر بیندازد.",
                    "Connection checks target 5 minutes and queue checks 15 minutes. Android may defer both."))
                InfoRow(s.t("آخرین پایش","Last check"),s.elapsed(s.pollAt))
                InfoRow(s.t("آخرین موفقیت","Last success"),s.elapsed(s.lastSuccess))
                if(!s.demo && s.pollAt>0)Hint(if(s.pollOk)s.t("موفق","Successful") else s.t("ناموفق","Check failed"))
                if(s.blocked) Action(s.t("بایگانی صف و قطع اتصال","Archive queue and disconnect"),!s.loading){quarantine=true}
                if(s.archived.isNotEmpty()) {
                    Hint(s.t("صف‌های بایگانی‌شده برای بررسی دستی","Archived queues for manual review"))
                    s.archived.forEach{Text(it)}
                }
                if(!s.demo)Action(s.t("قطع اتصال فعلی","Disconnect current profile"),!s.loading && s.queued==0){disconnect=true}
            }
            if(quarantine && s.blocked)Confirm(s,s.t("قطع اتصال مسدودشده؟","Disconnect blocked profile?"),
                s.t("صف‌های وابسته فقط در این گوشی رمزگذاری و بایگانی می‌شوند. رسیدها را دستی بررسی کنید. به اتصال تازه منتقل نمی‌شوند.",
                    "Related queues stay encrypted on this phone for manual reconciliation. They cannot be sent through a new connection."),
                {quarantine=false}){quarantine=false;vm.quarantine()}
            if(disconnect)Confirm(s,s.t("قطع اتصال؟","Disconnect?"),s.t("اتصال محلی و منابع وابسته حذف می‌شوند. برای اتصال دوباره لینک تازه لازم است.",
                "Removes the local profile and its linked sources. A fresh pairing link will be required."),{disconnect=false}){vm.disconnect()}
        }
        if(pane==SettingsPane.PERMISSIONS) Permissions(s,s.profile?.device==true){open(SettingsPane.SYNC)}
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


private fun Screen.elapsed(at:Long):String {
    if(at<=0)return "—"
    val age=(System.currentTimeMillis()-at).coerceAtLeast(0)/60000
    return when{
        age<1->t("اکنون","Now")
        age<60->num(age)+t(" دقیقه پیش"," min ago")
        else->localTime(at)
    }
}

@Composable private fun Choices(icon:Mark,title:String,sub:String,values:List<Pair<String,String>>,current:String,select:(String)->Unit){
    val narrow=compact()
    val scheme=MaterialTheme.colorScheme
    val choices:@Composable ()->Unit={
        Row(Modifier.then(if(narrow)Modifier.fillMaxWidth() else Modifier.width(if(values.size==3)188.dp else 156.dp))
            .heightIn(min=48.dp).drawBehind{
                val margin=7.dp.toPx()
                drawRoundRect(scheme.outline,Offset(0f,margin),Size(size.width,size.height-2*margin),
                    CornerRadius(10.dp.toPx()),style=Stroke(1.dp.toPx()))
            },verticalAlignment=Alignment.CenterVertically){
            values.forEach { (key,label)->
                val active=key==current
                Box(Modifier.weight(1f).heightIn(min=48.dp).clickable{select(key)}.padding(vertical=7.dp)
                    .background(if(active)scheme.primary else Color.Transparent,RoundedCornerShape(10.dp))
                    .padding(horizontal=3.dp).heightIn(min=34.dp),contentAlignment=Alignment.Center){
                    Text(label,style=MaterialTheme.typography.labelLarge,color=if(active)scheme.onPrimary else scheme.onSurface)
                }
            }
        }
    }
    Row(Modifier.fillMaxWidth().heightIn(min=62.dp),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
        Glyph(icon,25)
        Column(Modifier.weight(1f)){Text(title,style=MaterialTheme.typography.titleMedium);Hint(sub)}
        if(!narrow)choices()
    }
    if(narrow)choices()
}

@Composable private fun Connections(s:Screen,vm:ReceiptModel){
    val profiles=s.profiles.filter{it.parent.isEmpty()}
    TitleBlock(s.t("اتصال‌ها","Connections"),s.t("حساب‌های متصل و دسترسی‌هایشان","Manage paired accounts and their access"),s.num(profiles.size)+s.t(" متصل"," paired"))
    val c=MaterialTheme.colorScheme
    for(p in profiles){
        val current=p.id==s.id
        val connected=if(current && !s.demo)s.online else if(p.at>0)p.ok else null
        val canSelect=!s.loading && !s.demo && !current
        PanelBox(Modifier.clip(Shape).clickable(enabled=canSelect){vm.select(p.id)}.background(c.primary).padding(start=4.dp)){
            Row(Modifier.heightIn(min=50.dp),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
                Glyph(if(p.project=="dbot")Mark.BOT else Mark.BANK,27,c.primary)
                Text(if(p.project=="dbot")"D BOT" else "D Licence",Modifier.weight(1f),style=MaterialTheme.typography.titleLarge)
                PulseTag(s,when(connected){true->s.t("متصل","Connected");false->s.t("تأیید نشده","Unverified");null->"—"},
                    if(connected==true)PulseTone.GOOD else PulseTone.WAITING)
                if(canSelect || s.demo)Glyph(Mark.NEXT,18)
            }
            val queue=p.events+s.profiles.filter{it.parent==p.id}.sumOf{it.events}
            for((icon,label,value) in listOf(
                Triple(Mark.WORLD,s.t("میزبان","Host"),p.host),
                Triple(Mark.SHIELD,s.t("نقش","Role"),if(p.device)s.t("گیرندهٔ بانک","Bank receiver")+" ••"+p.suffix else s.t("مدیر","Reviewer")),
                Triple(Mark.BEAT,s.t("آخرین پایش","Last heartbeat"),s.elapsed(p.at)),
                Triple(Mark.STACK,s.t("رویدادهای صف","Queued events"),s.num(queue))
            )){
                HorizontalDivider()
                Row(Modifier.heightIn(min=30.dp),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
                    Glyph(icon,17)
                    Text(label,Modifier.weight(1.25f),style=MaterialTheme.typography.bodyMedium)
                    Text(value,Modifier.weight(1f),style=MaterialTheme.typography.bodyMedium)
                }
            }
            Spacer(Modifier.height(6.dp))
        }
    }
    Box(Modifier.fillMaxWidth(),contentAlignment=Alignment.Center){
        StrokeButton(s.t("افزودن اتصال","Add connection"),Mark.PLUS,Modifier.fillMaxWidth(.75f),enabled=!s.loading && !s.demo){vm.add(true)}
    }
    HorizontalDivider()
    Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(14.dp)){
        Glyph(Mark.LINK,23)
        Column{Text(s.t("لینک اتصال","Pairing link"),style=MaterialTheme.typography.titleMedium)
            Hint(s.t("فقط لینک پنل مورد اعتماد را وارد کنید","Enter a pairing link from a trusted source"))}
    }
    var link by remember(s.id){mutableStateOf("")}
    Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
        BasicTextField(link,{link=it.take(900)},Modifier.weight(1f).heightIn(min=48.dp).border(1.dp,c.outline,Shape).padding(12.dp),
            singleLine=true,enabled=!s.demo && !s.loading,visualTransformation=PasswordVisualTransformation(),
            cursorBrush=SolidColor(c.primary),textStyle=MaterialTheme.typography.bodyLarge.copy(color=c.onSurface),
            decorationBox={field->Box{if(link.isBlank())Text(s.t("لینک خصوصی","Paste pairing link"),color=c.onSurfaceVariant);field()}})
        OutlinedButton(onClick={vm.pair(link);link=""},enabled=!s.demo && !s.loading && link.isNotBlank(),
            modifier=Modifier.size(48.dp),shape=Shape,contentPadding=PaddingValues(0.dp)){Text(if(s.fa)"←" else "→")}
    }
    if(!s.demo)Hint(s.t("اعتبار را D Licence مدیریت می‌کند. کد فعال‌سازی را فقط در پنل وب وارد کنید. مدیریت صف و قطع اتصال در تنظیمات ← صف ارسال است.",
        "D Licence manages validity. Enter activation codes only on the web. Manage queues and disconnect in Settings → Queue."))
}
