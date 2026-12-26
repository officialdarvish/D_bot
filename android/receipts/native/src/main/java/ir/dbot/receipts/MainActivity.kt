package ir.dbot.receipts

import android.os.Bundle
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
    override fun onCreate(savedInstanceState:Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        enableEdgeToEdge()
        setContent { DApp(vm) }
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

internal val Gap=12.dp
internal val Shape=RoundedCornerShape(22.dp)
@Composable internal fun Block(title:String="",content:@Composable ColumnScope.()->Unit) {
    Surface(Modifier.fillMaxWidth(),color=MaterialTheme.colorScheme.surface,shape=Shape,
        border=BorderStroke(1.dp,MaterialTheme.colorScheme.outlineVariant.copy(alpha=.45f))) {
        Column(Modifier.padding(17.dp),verticalArrangement=Arrangement.spacedBy(10.dp)) {
            if(title.isNotEmpty()) Text(title,style=MaterialTheme.typography.titleMedium,fontWeight=FontWeight.Bold)
            content()
        }
    }
}
@Composable internal fun Hint(text:String) {
    Text(text,style=MaterialTheme.typography.bodyMedium,color=MaterialTheme.colorScheme.onSurfaceVariant)
}
@Composable internal fun Action(label:String,enabled:Boolean=true,primary:Boolean=false,onClick:()->Unit) {
    val mod=Modifier.fillMaxWidth().heightIn(min=48.dp)
    if(primary) Button(onClick,mod,enabled=enabled,shape=RoundedCornerShape(14.dp)){Text(label)}
    else OutlinedButton(onClick,mod,enabled=enabled,shape=RoundedCornerShape(14.dp)){Text(label)}
}
@Composable internal fun Confirm(s:Screen,title:String,body:String,cancel:()->Unit,accept:()->Unit) {
    AlertDialog(onDismissRequest=cancel,title={Text(title)},text={Text(body,Modifier.verticalScroll(rememberScrollState()))},
        confirmButton={Button(onClick={cancel();accept()}){Text(s.t("تأیید","Confirm"))}},
        dismissButton={TextButton(onClick=cancel){Text(s.t("انصراف","Cancel"))}})
}
@Composable internal fun Brand(s:Screen,sub:String){
    Row(Modifier.fillMaxWidth(),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
        Image(painterResource(R.drawable.emblem),null,Modifier.size(46.dp).clip(RoundedCornerShape(14.dp)))
        Column(Modifier.weight(1f)){
            Text("DApp",style=MaterialTheme.typography.headlineSmall,fontWeight=FontWeight.Black)
            Hint(sub)
        }
    }
}
private fun Screen.title(p:Page)=when(p){
    Page.HOME->t("خانه","Home")
    Page.ORDERS->t("رسیدها","Receipts")
    Page.BANK->t("بانک","Banks")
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
private val navIcons=Page.entries.map { page ->
    ImageVector.Builder(page.name,24.dp,24.dp,24f,24f).apply {
        path(stroke=SolidColor(Color.Black),strokeLineWidth=1.8f,strokeLineCap=StrokeCap.Round,strokeLineJoin=StrokeJoin.Round){
            when(page) {
                Page.HOME->{moveTo(3f,10f);lineTo(12f,3f);lineTo(21f,10f);verticalLineTo(21f);horizontalLineTo(15f);verticalLineTo(14f);horizontalLineTo(9f);verticalLineTo(21f);horizontalLineTo(3f);close()}
                Page.ORDERS->{moveTo(5f,21f);verticalLineTo(3f);horizontalLineTo(19f);verticalLineTo(21f);lineTo(15f,19f);lineTo(12f,21f);lineTo(9f,19f);close();moveTo(9f,8f);horizontalLineTo(15f);moveTo(9f,13f);horizontalLineTo(13f)}
                Page.BANK->{moveTo(2f,9f);lineTo(12f,3f);lineTo(22f,9f);close();for(x in listOf(5f,12f,19f)){moveTo(x,12f);verticalLineTo(17f)};moveTo(3f,21f);horizontalLineTo(21f)}
                Page.SETTINGS->{for(y in listOf(6f,12f,18f)){val x=if(y==12f)16f else 8f;moveTo(3f,y);horizontalLineTo(x-2);moveTo(x+2,y);horizontalLineTo(21f);moveTo(x,y-2);verticalLineTo(y+2)}}
            }
        }
    }.build()
}

@Composable internal fun DApp(vm:ReceiptModel) {
    val s by vm.state.collectAsStateWithLifecycle()
    val scheme=if(s.dark)darkColorScheme(primary=Color(0xFF91C8FF),background=Color(0xFF09121E),surface=Color(0xFF112136),
        surfaceContainer=Color(0xFF101D2E),secondaryContainer=Color(0xFF224972),onSecondaryContainer=Color.White,
        onSurfaceVariant=Color(0xFFB2C4DC),outlineVariant=Color(0xFF426184))
        else lightColorScheme(primary=Color(0xFF1059AE),background=Color(0xFFF1F6FC),surface=Color.White,
            surfaceContainer=Color.White,secondaryContainer=Color(0xFFD6E8FF),onSecondaryContainer=Color(0xFF053973))
    val owner=LocalLifecycleOwner.current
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
        MaterialTheme(colorScheme=scheme) {
            val paired=s.id.isNotEmpty() && !s.adding
            val sub=s.detail.isNotEmpty() || s.child.isNotBlank() || s.adding
            BackHandler(sub || (paired && s.page!=if(s.profile?.device==true)Page.BANK else Page.HOME)){s.back(vm)}
            Scaffold(bottomBar={
                if(paired && !sub)NavigationBar {
                    Page.entries.filter{ s.profile?.device!=true || it==Page.BANK || it==Page.SETTINGS }.forEach { p ->
                        NavigationBarItem(selected=p==s.page,onClick={vm.page(p)},icon={ Icon(navIcons[p.ordinal],null) },label={Text(s.title(p))})
                    }
                }
            }) { padding ->
                Column(Modifier.fillMaxSize().padding(padding).imePadding().padding(horizontal=16.dp)){
                    Row(Modifier.fillMaxWidth().padding(vertical=8.dp),verticalAlignment=Alignment.CenterVertically) {
                        if(sub) TextButton(onClick={s.back(vm)}){Text(s.t("بازگشت","Back"))}
                        Box(Modifier.weight(1f)){ Brand(s,when{
                            s.demo->s.t("نمایش آزمایشی","Preview")
                            !paired->s.t("اتصال امن","Secure pairing")
                            s.licence->"D Licence"
                            else->"D BOT"
                        }) }
                        if(paired) TextButton(enabled=!s.loading,onClick={vm.refresh()}){Text(s.t("تازه‌سازی","Refresh"))}
                        else TextButton(onClick={vm.appearance(!s.fa,s.dark)}){Text(s.t("EN","فارسی"))}
                    }
                    if(paired && !s.demo && s.page!=Page.SETTINGS) {
                        Row(Modifier.fillMaxWidth().padding(bottom=6.dp),verticalAlignment=Alignment.CenterVertically) {
                            Box(Modifier.size(8.dp).background(when(s.online){
                                true->if(s.dark)Color(0xFF63DFC7) else Color(0xFF00765C)
                                false->scheme.error
                                else->scheme.outline
                            },CircleShape))
                            Spacer(Modifier.width(8.dp))
                            Text(s.profile?.host.orEmpty(),style=MaterialTheme.typography.labelMedium,
                                modifier=Modifier.weight(1f),maxLines=1,overflow=androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Text(when(s.online){true->s.t("متصل","Connected"); false->s.t("تأیید نشده","Unverified")
                                null->s.t("در حال اتصال","Connecting")},style=MaterialTheme.typography.labelMedium)
                        }
                    }
                    if(s.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if(s.error!=0 || s.saved) Surface(onClick=vm::clearError,shape=RoundedCornerShape(12.dp),
                        color=if(s.error!=0) scheme.errorContainer else scheme.primaryContainer){
                        Text(if(s.error!=0)s.problem() else s.t("درخواست ثبت شد","Request accepted"),Modifier.fillMaxWidth().padding(12.dp))
                    }
                    key(s.id,s.page,s.detail,s.child,s.offset,s.filter,s.search,s.adding) {
                        val entrance=remember { androidx.compose.animation.core.MutableTransitionState(false).apply { targetState=true } }
                        AnimatedVisibility(visibleState=entrance,enter=fadeIn()+slideInVertically{it/30}) {
                            when {
                                !paired -> Pairing(s,vm)
                                s.detail.isNotEmpty() -> Detail(s,vm)
                                s.page==Page.SETTINGS -> Preferences(s,vm)
                                s.page==Page.BANK -> Banks(s,vm)
                                else -> Orders(s,vm)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable private fun Pairing(s:Screen,vm:ReceiptModel){
    var link by remember{mutableStateOf("")}
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=16.dp),verticalArrangement=Arrangement.spacedBy(18.dp)){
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
        Hint("D BOT  •  Darvish Style   /   0.3.3   B41")
    }
}
