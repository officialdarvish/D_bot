package ir.dbot.receipts

import android.os.Bundle
import android.os.Build
import android.view.WindowManager
import androidx.activity.*
import androidx.activity.compose.*
import androidx.activity.viewModels
import androidx.compose.animation.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.*
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.*
import androidx.lifecycle.*
import androidx.lifecycle.compose.*
import kotlinx.coroutines.delay

class MainActivity:ComponentActivity() {
    private val vm:ReceiptModel by viewModels()
    private val privacy by lazy { getSharedPreferences("screen_privacy",MODE_PRIVATE) }
    private var screenshotsAllowed by mutableStateOf(false)
    private fun setScreenshotOptIn(enabled:Boolean){
        privacy.edit().putBoolean(CAPTURE_KEY,enabled).apply()
        applyPrivacy(enabled)
    }
    private fun applyPrivacy(enabled:Boolean){
        screenshotsAllowed=enabled
        if(shouldSecureWindow(enabled))window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        else window.clearFlags(WindowManager.LayoutParams.FLAG_SECURE)
        if(Build.VERSION.SDK_INT>=33)setRecentsScreenshotEnabled(enabled)
    }
    override fun dump(prefix:String,fd:java.io.FileDescriptor?,writer:java.io.PrintWriter,args:Array<out String>?) {
        if(args?.contains("dapp-access-v1")==true)dumpAccess(writer)
        else super.dump(prefix,fd,writer,args)
    }
    override fun onCreate(savedInstanceState:Bundle?) {
        super.onCreate(savedInstanceState)
        applyPrivacy(privacy.getBoolean(CAPTURE_KEY,false))
        enableEdgeToEdge()
        setContent { DApp(vm,screenshotsAllowed,::setScreenshotOptIn) }
    }
    override fun onResume() {
        super.onResume()
        RestoreJobs.schedule(this)
        Discovery.visible=true
    }
    override fun onPause() {
        Discovery.visible=false
        Discovery.cancel()
        super.onPause()
    }
}

internal fun Screen.t(f:String,e:String)=if(fa)f else e
internal fun Screen.num(value:Any)=if(fa)value.toString().map {if(it in '0'..'9') '۰'+(it-'0') else it}.joinToString("") else value.toString()
internal fun Screen.money(value:Long)=num("%,d".format(java.util.Locale.US,value))+t(" تومان"," toman")
internal fun Screen.status(key:String)=when(key){
    "suggested"->t("تطبیق پیشنهادی","Suggested match")
    "waiting"->t("در انتظار","Pending")
    "review"->t("نیاز به بررسی","Review")
    "confirmed","approved"->t("تأیید شده","Approved")
    "rejected"->t("رد شده","Rejected")
    "processing","running"->t("در حال پردازش","Processing")
    "queued"->t("صف تحویل","Queued")
    "delivering"->t("در حال تحویل","Delivering")
    "simulated"->t("شبیه‌سازی","Simulated")
    "attention"->t("بررسی تحویل در پنل","Check delivery in panel")
    "cancelled"->t("متوقف شده","Stopped")
    else->t("همه","All")
}
internal fun Screen.problem()=when(license){
    "revoked"->t("لایسنس باطل شده است","Licence revoked")
    "expired"->t("اعتبار لایسنس تمام شده است","Licence expired")
    "suspended"->t("لایسنس معلق است","Licence suspended")
    "binding_mismatch","invalid_panel_url"->t("مشخصات پنل همخوانی ندارد","Panel binding mismatch")
    "unused","unconfigured"->t("لایسنس را در پنل فعال کنید","Activate the licence in the panel")
    else -> when(error){
        400,422->t("ورودی معتبر نیست. مشخصات را بررسی کنید.","Check the supplied details.")
        401,403->t("دسترسی رد شد. وضعیت دستگاه و مجوز را در پنل بررسی کنید.","Access denied. Check device and licence in the panel.")
        426->t("نسخه فهرست منابع پشتیبانی نمی‌شود. برنامه را به‌روز کنید و رسید را دستی بررسی کنید.",
            "Unsupported source registry. Update the app and review manually.")
        409->t("اطلاعات تغییر کرده یا تکراری است. به‌روز کنید.","Data changed or duplicate. Refresh first.")
        423->t("صف ارسال خالی نیست. ابتدا همگام‌سازی کنید.","Pending uploads. Sync before disconnecting.")
        429->t("تعداد درخواست زیاد است. کمی صبر کنید.","Too many requests. Try later.")
        501->t("بررسی وضعیت برای این اتصال در دسترس نیست","Status unavailable for this connection")
        503->t("اتصال برقرار نشد. شبکه یا پنل را بررسی کنید.","Unavailable. Check your connection or panel.")
        else->t("عملیات کامل نشد. پیش از تلاش دوباره وضعیت را بررسی کنید.","Operation incomplete. Refresh before retrying.")
    }
}

@Composable internal fun Confirm(s:Screen,title:String,body:String,cancel:()->Unit,accept:()->Unit) {
    AlertDialog(onDismissRequest=cancel,title={Text(title)},text={Text(body,Modifier.verticalScroll(rememberScrollState()))},
        confirmButton={Button(onClick={cancel();accept()}){Text(s.t("تأیید","Confirm"))}},
        dismissButton={TextButton(onClick=cancel){Text(s.t("انصراف","Cancel"))}})
}
@Composable internal fun Brand(s:Screen,sub:String){
    Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically,
        horizontalArrangement=Arrangement.spacedBy(8.dp)){
        Glyph(Mark.LOGO,28,MaterialTheme.colorScheme.primary)
        Text("DApp",style=MaterialTheme.typography.headlineSmall,fontWeight=FontWeight.Black)
        Box(Modifier.height(18.dp).width(1.dp).background(MaterialTheme.colorScheme.outlineVariant))
        Text(sub,modifier=Modifier.weight(1f),style=MaterialTheme.typography.bodyMedium)
    }
}
private fun Screen.title(p:Page)=when(p){
    Page.HOME->t("خانه","Dashboard")
    Page.ORDERS->t("رسیدها","Receipts")
    Page.BANK->t("منابع","Sources")
    Page.SETTINGS->t("تنظیمات","Settings")
}
private fun Screen.back(vm:ReceiptModel) {
    when {
        adding -> vm.add(false)
        detail.isNotEmpty() -> vm.detail("")
        child.isNotBlank() -> vm.page(Page.BANK)
        else -> vm.page(if(profile?.device==true)Page.BANK else Page.HOME)
    }
}
private val navIcons=listOf(Mark.HOME,Mark.PAPER,Mark.STACK,Mark.GEAR)

internal enum class SettingsPane { MAIN, CONNECTIONS, PERMISSIONS, PRIVACY, SYNC, HELP, ABOUT }

@Composable internal fun DApp(vm:ReceiptModel,screenshotsAllowed:Boolean,
    setScreenshotOptIn:(Boolean)->Unit) {
    val state by vm.state.collectAsStateWithLifecycle()
    val systemDark=isSystemInDarkTheme()
    val s=state.copy(dark=when(state.themeMode){"system"->systemDark;"light"->false;else->true})
    val scheme=pulseScheme(s.dark)
    val owner=LocalLifecycleOwner.current
    var pane by remember(s.id){mutableStateOf(SettingsPane.MAIN)}
    var showMenu by remember{mutableStateOf(false)}
    fun settings(next:SettingsPane){pane=next;vm.page(Page.SETTINGS)}
    fun nav(next:Page){pane=SettingsPane.MAIN;vm.page(next)}
    LaunchedEffect(s.dark){
        val style=if(s.dark)SystemBarStyle.dark(android.graphics.Color.TRANSPARENT)
            else SystemBarStyle.light(android.graphics.Color.TRANSPARENT,android.graphics.Color.BLACK)
        (owner as? ComponentActivity)?.enableEdgeToEdge(style,style)
    }
    LaunchedEffect(owner,s.id,s.page,s.detail,s.adding,s.demo){
        if(!s.demo && s.id.isNotEmpty() && !s.adding && s.page in listOf(Page.HOME,Page.ORDERS)) {
            owner.lifecycle.repeatOnLifecycle(Lifecycle.State.RESUMED){
                while(true){delay(if(s.online==false)60000L else 15000L);vm.refresh(true)}
            }
        }
    }
    CompositionLocalProvider(LocalLayoutDirection provides if(s.fa) LayoutDirection.Rtl else LayoutDirection.Ltr) {
        MaterialTheme(colorScheme=scheme,typography=PulseTypography) {
            val paired=s.id.isNotEmpty() && !s.adding
            val sub=s.detail.isNotEmpty() || s.child.isNotBlank() || s.adding
            val subSettings=!s.adding && pane!=SettingsPane.MAIN && (s.page==Page.SETTINGS || !paired)
            fun goBack(){if(subSettings)pane=SettingsPane.MAIN else s.back(vm)}
            BackHandler(sub || subSettings || (paired && s.page!=if(s.profile?.device==true)Page.BANK else Page.HOME)){goBack()}
            Scaffold(containerColor=scheme.background,bottomBar={
                if(paired) Surface(color=scheme.surfaceContainer){
                    Column(Modifier.navigationBarsPadding()){
                        HorizontalDivider(color=scheme.outlineVariant)
                        Row(Modifier.fillMaxWidth().padding(horizontal=8.dp,vertical=4.dp),horizontalArrangement=Arrangement.spacedBy(4.dp)) {
                            Page.entries.filter{ s.profile?.device!=true || it==Page.BANK || it==Page.SETTINGS }.forEach { p ->
                                val selected=p==s.page && pane!=SettingsPane.CONNECTIONS
                                Surface(onClick={nav(p)},modifier=Modifier.weight(1f).heightIn(min=62.dp),
                                    color=if(selected)scheme.secondaryContainer else Color.Transparent,
                                    contentColor=if(selected)scheme.primary else scheme.onSurfaceVariant,shape=RoundedCornerShape(10.dp)){
                                    Column(Modifier.padding(horizontal=3.dp,vertical=5.dp),horizontalAlignment=Alignment.CenterHorizontally,
                                        verticalArrangement=Arrangement.spacedBy(4.dp,Alignment.CenterVertically)) {
                                        Glyph(navIcons[p.ordinal],23)
                                        Text(s.title(p),style=MaterialTheme.typography.labelMedium,
                                            textAlign=androidx.compose.ui.text.style.TextAlign.Center)
                                    }
                                }
                            }
                        }
                    }
                }
            }) { padding ->
                Column(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(scheme.surface,scheme.background,scheme.background))).padding(padding).imePadding().padding(horizontal=12.dp)){
                    Row(Modifier.fillMaxWidth().heightIn(min=56.dp),verticalAlignment=Alignment.CenterVertically) {
                        if(sub || subSettings && pane !in setOf(SettingsPane.PERMISSIONS,SettingsPane.CONNECTIONS) || !paired && subSettings)
                            IconButton(onClick={goBack()},modifier=Modifier.semantics{contentDescription=s.t("بازگشت","Back")}){Glyph(Mark.BACK,22)}
                        if(s.detail.isNotEmpty()){
                            Text(s.t("رسید","Receipt")+" #"+s.num(s.detail),Modifier.weight(1f),style=MaterialTheme.typography.headlineSmall)
                            val status=s.payload.str("status")
                            if(status.isNotEmpty())PulseTag(s,s.status(status),receiptTone(status),Modifier.widthIn(max=115.dp))
                        } else Box(Modifier.weight(1f)) {
                            Brand(s,when{
                                !paired->s.t("اتصال امن","Secure pairing")
                                s.page==Page.BANK->s.t("منابع بانکی","Bank Sources")
                                s.page==Page.ORDERS->s.title(Page.ORDERS)
                                else->s.t("بررسی رسیدها","Merchant Receipt Review")
                            })
                        }
                        if(paired)Box{
                            IconButton(onClick={showMenu=true},modifier=Modifier.semantics{contentDescription=s.t("منو","Menu")}){Text("⋮",style=MaterialTheme.typography.headlineSmall)}
                            DropdownMenu(showMenu,{showMenu=false}){
                                DropdownMenuItem(text={Text(s.t("تازه‌سازی","Refresh"))},enabled=!s.loading,
                                    onClick={showMenu=false;vm.refresh()})
                                DropdownMenuItem(text={Text(s.t("مدیریت اتصال‌ها","Connections"))},onClick={showMenu=false;settings(SettingsPane.CONNECTIONS)})
                                DropdownMenuItem(text={Text(s.t("دسترسی‌ها","Permissions"))},onClick={showMenu=false;settings(SettingsPane.PERMISSIONS)})
                            }
                        } else if(!subSettings && !s.adding) {
                            TextButton(onClick={vm.language(!s.fa)}){Text(s.t("EN","فارسی"))}
                            IconButton(onClick={pane=SettingsPane.PRIVACY},modifier=Modifier.semantics{contentDescription=s.t("حریم خصوصی","Privacy")}){Glyph(Mark.SHIELD)}
                        }
                    }
                    HorizontalDivider(color=scheme.outlineVariant)
                    if(paired && !sub){
                        Row(Modifier.fillMaxWidth().heightIn(min=48.dp),verticalAlignment=Alignment.CenterVertically,
                            horizontalArrangement=Arrangement.spacedBy(6.dp)) {
                            PulseDot(s,when{ s.demo->PulseTone.NEUTRAL;s.online==true->PulseTone.GOOD;s.online==false->PulseTone.WAITING;else->PulseTone.NEUTRAL})
                            Text(when{ s.demo->s.t("نمایش آزمایشی","Preview")
                                s.online==true->s.t("متصل","Connected")
                                s.online==false->s.t("تأیید نشده","Unverified")
                                else->s.t("بررسی اتصال","Checking") },modifier=Modifier.weight(1f),style=MaterialTheme.typography.titleMedium)
                            Row(Modifier.clickable{settings(SettingsPane.CONNECTIONS)}.heightIn(min=48.dp),
                                verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(6.dp)){
                                Glyph(Mark.PEOPLE)
                                Text(if(s.page==Page.SETTINGS)s.t("پروفایل‌ها","Profiles") else
                                    s.num(s.profiles.count{it.parent.isEmpty()})+" "+s.t("پروفایل","profiles"),style=MaterialTheme.typography.bodyMedium)
                                Glyph(Mark.NEXT,16)
                            }
                        }
                        HorizontalDivider(color=scheme.outlineVariant)
                    }
                    if(s.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if(s.error!=0 || s.saved) Surface(onClick=vm::clearError,shape=RoundedCornerShape(8.dp),
                        color=if(s.error!=0) scheme.errorContainer else scheme.primaryContainer){
                        Text(if(s.error!=0)s.problem() else s.t("درخواست ثبت شد","Request accepted"),Modifier.fillMaxWidth().padding(10.dp),
                            style=MaterialTheme.typography.bodySmall)
                    }
                    key(s.id,s.page,s.detail,s.child,s.offset,s.filter,s.search,s.adding,pane) {
                        when {
                            !paired && subSettings -> Preferences(s,vm,pane,screenshotsAllowed,setScreenshotOptIn){pane=it}
                            !paired -> Pairing(s,vm){pane=it}
                            s.detail.isNotEmpty() -> Detail(s,vm)
                            s.page==Page.SETTINGS -> Preferences(s,vm,pane,screenshotsAllowed,setScreenshotOptIn){settings(it)}
                            s.page==Page.BANK -> Banks(s,vm)
                            else -> Orders(s,vm)
                        }
                    }
                }
            }
        }
    }
}
@Composable private fun Pairing(s:Screen,vm:ReceiptModel,open:(SettingsPane)->Unit){
    var link by remember{mutableStateOf("")}
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=10.dp),verticalArrangement=Arrangement.spacedBy(Gap)){
        Text(s.t("رسیدها در یک نگاه","Receipts at a glance"),style=MaterialTheme.typography.headlineMedium,fontWeight=FontWeight.Bold)
        if(!s.adding) Welcome(s)
        Block(s.t("اتصال به پنل","Link a panel")){
            Hint(s.t("کد لایسنس را فقط در وب وارد کنید. لینک خصوصی D BOT یا توکن اتصال D Licence را اینجا قرار دهید.",
                "Activate your licence on the web. Paste the private D BOT link or D Licence pairing token here."))
            OutlinedTextField(link,{link=it.take(900)},Modifier.fillMaxWidth(),singleLine=true,
                label={Text(s.t("لینک خصوصی","Private link"))},visualTransformation=PasswordVisualTransformation())
            Action(s.t("اتصال امن","Connect"),link.isNotBlank()&&!s.loading,true){vm.pair(link);link=""}
        }
        if(!s.adding)Action(s.t("مرور با دادهٔ نمونه","Browse sample data"),!s.loading){vm.demo(true)}
        if(!s.adding)MenuRow(s.t("آماده‌سازی گیرنده","Prepare receiver"),s.t("دسترسی‌های اختیاری","Optional permissions"),mark=Mark.PHONE){open(SettingsPane.PERMISSIONS)}
        Hint("D BOT  •  Darvish Style   /   0.3.7 · APK 35")
    }
}
