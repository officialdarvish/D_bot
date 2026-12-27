package ir.dbot.receipts

import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.scale
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.ZoneId

@Composable internal fun Banks(s:Screen,vm:ReceiptModel){
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=12.dp),verticalArrangement=Arrangement.spacedBy(Gap)){
        Banner(s.t("یک منبع تأییدشده کافی است.","One verified source is sufficient."))
        if(s.receiver) {
            Permissions(s,true)
            if(s.payload.length()>0) Sources(s,vm)
            QueueStatus(s,vm)
        } else {
            for(owner in s.profiles.filter{it.parent.isEmpty()}) key(owner.id){SourceGroup(s,owner,vm)}
            if(!s.demo)Hint(s.t("فعال‌سازی خودکار فقط در وب با کارت اختصاصی، سقف و پذیرش ریسک جعل پیامک.",
                "Enable automation only on the web with a dedicated card, cap and acceptance of SMS spoofing risk."))
            val cards=s.payload.rows("items")
            if(cards.isEmpty() && !s.loading && !s.demo)Hint(s.t("کارتی پیدا نشد. روش‌های پرداخت پنل را بررسی کنید.","No cards. Check payment methods on the panel."))
            if(!s.demo)for(card in cards) key(card.str("card_id"),card.str("suffix")) { Account(s,vm,card) }
        }
    }
}

@Composable private fun NumberField(label:String,value:String,change:(String)->Unit){
    OutlinedTextField(value,{change(NotificationParser.normalize(it).filter{c->c in '0'..'9'}.take(14))},
        Modifier.fillMaxWidth(),label={Text(label)},singleLine=true)
}

@Composable private fun Account(s:Screen,vm:ReceiptModel,a:Json) {
    val card=a.str("card_id")
    val suffix=a.str("suffix")
    var bank by remember { mutableStateOf(a.str("bank_id")) }
    var mode by remember { mutableStateOf(a.str("mode")) }
    var paused by remember { mutableStateOf(a.optBoolean("paused")) }
    var wait by remember { mutableStateOf(a.str("wait_seconds")) }
    var range by remember { mutableStateOf(a.str("match_seconds")) }
    var limit by remember { mutableStateOf(a.str("ceiling")) }
    var expanded by remember { mutableStateOf(false) }
    var choose by remember { mutableStateOf(false) }
    val editable=s.payload.optBoolean("editable") && !s.licence && !s.demo
    val child=s.profiles.firstOrNull{it.parent==s.id && it.suffix==suffix}
    Block(s.t("کارت •••• ","Card •••• ")+suffix+"  "+a.str(if(s.fa)"bank_fa" else "bank_id")){
        val status=when {
            a.optBoolean("paused")->s.t("متوقف","Paused")
            a.str("mode")=="auto"->s.t("خودکار","Automatic")
            a.str("mode")=="suggest"->s.t("پیشنهادی","Suggest")
            else->s.t("دستی","Manual")
        }
        PulseTag(s,status,when{
            a.optBoolean("paused")->PulseTone.WAITING
            a.str("mode")=="auto"->PulseTone.GOOD
            a.str("mode")=="suggest"->PulseTone.REVIEW
            else->PulseTone.NEUTRAL
        })
        Hint(s.t("سقف: ","Cap: ")+s.money(a.optLong("ceiling"))+" · "+s.num(a.optInt("match_seconds"))+s.t(" ثانیه"," s"))
        if(child!=null) Action(s.t("مدیریت منابع","Manage sources"),!s.loading,true){vm.page(Page.BANK,child=child.id)}
        else if(editable && a.optBoolean("receiver_available") && s.profiles.none{it.device && it.suffix==suffix}) {
            if(a.str("bank_id").isEmpty()){
                val banks=s.payload.rows("receiver_banks")
                val name=banks.find{it.str("bank_id")==bank}?.str(if(s.fa)"fa" else "en")
                Box{
                    Action(name?.ifEmpty{bank} ?: s.t("انتخاب بانک","Select bank")){choose=true}
                    DropdownMenu(choose,{choose=false}){
                        for(b in banks) DropdownMenuItem(text={Text(b.str(if(s.fa)"fa" else "en").ifEmpty{b.str("bank_id")})},
                            onClick={bank=b.str("bank_id");choose=false})
                    }
                }
            }
            Action(s.t("اتصال این گوشی به کارت","Link this phone"),bank.isNotEmpty()&&!s.loading,true){vm.attach(a,bank)}
        }
        if(editable) {
            Action(s.t("تنظیمات تطبیق","Matching settings")){expanded=!expanded}
            if(expanded) {
                Row(horizontalArrangement=Arrangement.spacedBy(10.dp)) {
                    FilterChip(mode=="manual",{mode="manual"},{Text(s.t("دستی","Manual"))})
                    FilterChip(mode=="suggest",{mode="suggest"},{Text(s.t("پیشنهاد","Suggest"))})
                }
                NumberField(s.t("زمان انتظار به ثانیه","Wait in seconds"),wait){wait=it}
                NumberField(s.t("بازهٔ تطبیق به ثانیه","Match window in seconds"),range){range=it}
                NumberField(s.t("سقف به تومان","Cap in toman"),limit){limit=it}
                Toggle(s.t("توقف تطبیق","Pause matching"),paused){paused=it}
                val valid=wait.toIntOrNull()?.let{it in 60..86400}==true &&
                    range.toIntOrNull()?.let{it in 0..600}==true && limit.toLongOrNull()?.let{it in 0..10000000000000L}==true
                Action(s.t("ذخیره","Save"),!s.loading && valid && (mode!="auto" || paused),true){
                    vm.settings(card,json("mode" to (if(mode=="auto")"suggest" else mode),"paused" to paused,
                        "wait_seconds" to wait.toInt(),"match_seconds" to range.toInt(),"ceiling" to limit.toLong()))
                }
            }
            if(a.str("mode")=="auto" && !a.optBoolean("paused"))
                Action(s.t("توقف فوری و بازگشت به پیشنهاد","Pause now and switch to suggest"),!s.loading){
                    vm.settings(card,json("mode" to "suggest","paused" to true,"wait_seconds" to a.getInt("wait_seconds"),
                        "match_seconds" to a.getInt("match_seconds"),"ceiling" to a.getLong("ceiling")))
                }
        } else if(!s.demo)Hint(s.t("مدیریت کارت در وب‌پنل","Manage this card on the web panel"))
    }
}

@Composable private fun Sources(s:Screen,vm:ReceiptModel) {
    val ctx=LocalContext.current
    val a=s.payload
    val id=s.child.ifEmpty{s.id}
    val sample by Discovery.sample.collectAsStateWithLifecycle()
    var waiting by remember{mutableStateOf(false)}
    var expected by remember(id){mutableStateOf("")}
    var denied by remember{mutableStateOf(false)}
    var remove by remember{mutableStateOf("")}
    var confirm by remember{mutableStateOf<Sample?>(null)}
    DisposableEffect(id){onDispose{Discovery.cancel()}}
    LaunchedEffect(waiting){
        while(waiting && Discovery.waiting(id))delay(1000)
        if(waiting){waiting=false;confirm=null;Discovery.cancel()}
    }
    Block(a.str("bank_id")+"  •••• "+a.str("suffix")){
        for(row in a.rows("sources")){
            val end=row.optLong("valid_until")
            val valid=end>System.currentTimeMillis()/1000
            Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){
                Text(row.str("notification_title"),Modifier.weight(1f),style=MaterialTheme.typography.titleSmall)
                PulseTag(s,if(valid)s.t("ثبت‌شده","Registered") else s.t("منقضی","Expired"),
                    if(valid)PulseTone.INFO else PulseTone.ERROR)
            }
            Hint(row.str("app_package"))
            if(valid)Hint(s.t("اعتبار تا ","Valid until ")+Instant.ofEpochSecond(end).atZone(ZoneId.systemDefault()).toLocalDate())
            Action(s.t("حذف منبع","Remove source"),!s.loading){remove=row.getString("source_id")}
            HorizontalDivider()
        }
        if(remove.isNotEmpty()){
            val selected=remove
            Confirm(s,s.t("حذف منبع؟","Remove source?"),s.t("واریزهای جدید این منبع پردازش نمی‌شوند.","New events from this source will no longer be processed."),
                {remove=""}){vm.changeSource(null,selected)}
        }
        if(!a.has("bank_id")) {
            Hint(s.t("برای تنظیم منبع از پنل استفاده کنید.","Configure this source in the panel."))
            return@Block
        }
        if(a.optInt("registry_version")!=REGISTRY_VERSION) {
            Hint(s.t("نسخه فهرست منابع ناسازگار است. رسید را دستی بررسی کنید.",
                "Unsupported registry version. Review the receipt manually."))
            return@Block
        }
        Hint(if(BankParser.supportsPreview(a.str("bank_id"),a.optInt("template_version")))
            s.t("الگوی اولیهٔ بانک موجود است. تشخیص نمونه، واریز را اثبات نمی‌کند.",
                "Bank preview available. A recognized sample does not prove a deposit.")
            else s.t("فقط شناسایی عمومی فعال است. الگوی اختصاصی تأیید نشده است.",
                "Generic discovery only. No validated bank-specific template."))
        Hint(s.t("نمونه‌گیری فقط در این صفحه تا پنج دقیقه انجام می‌شود. از یک واریز واقعی استفاده کنید. شمارهٔ گزارش‌شده به‌تنهایی معتبر نیست.",
            "Sample one real deposit on this screen for up to five minutes. Reported senders are not trusted automatically."))
        if(!waiting) {
            Hint(s.t("برای نمونه‌گیری، فرستنده یا بستهٔ بانک باید در فهرست همین بانک باشد یا آن را دقیق وارد کنید. این کار منبع را تأیید نمی‌کند.",
                "Sample a sender or bank app listed for this bank, or enter its exact identifier. This does not approve the source."))
            OutlinedTextField(expected,{if(it.length<=100 && '*' !in it)expected=it},Modifier.fillMaxWidth(),singleLine=true,
                label={Text(s.t("فرستنده یا بستهٔ دیگر (اختیاری)","Other sender or app package (optional)"))})
            for((type,label) in listOf("direct_sms" to s.t("پیامک مستقیم","Direct SMS"),
                "bank_notification" to s.t("اعلان موبایل‌بانک","Bank app notification"),
                "bank_sms" to s.t("اعلان پیامک","SMS notification"))) {
                Action(label,!s.loading){
                    denied=!Consent.active(ctx,id,if(type=="direct_sms")Channel.SMS else Channel.LISTENER)
                    if(!denied && Discovery.visible){ Discovery.begin(id,type,expected.trim());waiting=true }
                }
            }
            if(denied) Hint(s.t("ابتدا دسترسی مربوط را در بالای صفحه فعال کنید.","Grant the corresponding access above first."))
        } else {
            val item=sample
            if(item==null)Text(s.t("منتظر واریز آزمایشی…","Waiting for a sample deposit…"))
            else {
                Text(item.title+"  •  "+item.pkg)
                if(item.reported)Hint(s.t("در فهرست گزارش‌شده","Reported candidate"))
                if(item.amount!=null)Text(s.money(item.amount)+"  "+item.time)
                if(item.complete)Hint(s.t("اطلاعات نمونه کامل است. آن را با گردش حساب تطبیق دهید.",
                    "Sample fields complete. Check the transaction against your statement."))
                if(!item.complete)Hint(s.t("نمونه ناقص است. این نمونه برای تأیید خودکار کافی نیست.","Incomplete sample. Insufficient for automatic approval."))
                Action(s.t("تطبیق با گردش حساب","Compare with statement"),!s.loading,true){confirm=item}
            }
            Action(s.t("لغو نمونه‌گیری","Stop sampling")){Discovery.cancel();waiting=false}
        }
        confirm?.let{chosen->
            Confirm(s,s.t("تأیید منبع","Verify source"),chosen.title+"\n"+chosen.pkg+"\n"+
                s.t("آیا مبلغ و زمان با گردش حساب واقعی شما یکی است؟","Do the amount and time match your actual bank statement?"),
                {confirm=null}){vm.changeSource(chosen)}
        }
    }
}

/** A summary never grants Android access or consents for another profile. */
@Composable private fun SourceGroup(s:Screen,owner:Profile,vm:ReceiptModel){
    val ctx=LocalContext.current
    val scheme=MaterialTheme.colorScheme
    val name=if(owner.project=="dbot")"D BOT" else "D Licence"
    val rows=s.profiles.filter{it.belongsTo(owner)}
        .flatMap{p->p.sources.map{p to it}}
    val narrow=compact()
    var tick by remember{mutableIntStateOf(0)}
    LifecycleResumeEffect(owner.id){tick++;onPauseOrDispose{}}
    var explain by remember{mutableStateOf(false)}
    fun open(p:Profile?=null){
        when{
            s.demo->explain=true
            owner.id!=s.id->vm.select(owner.id)
            p!=null->vm.page(Page.BANK,child=p.id)
            else->vm.add(true)
        }
    }
    Row(Modifier.heightIn(min=40.dp),horizontalArrangement=Arrangement.spacedBy(9.dp),verticalAlignment=Alignment.CenterVertically){
        Glyph(Mark.USER,25,scheme.primary)
        Text(s.t("پروفایل: ","Profile: ")+name,Modifier.weight(1f),style=MaterialTheme.typography.titleLarge)
        Text(s.num(rows.size)+s.t(" منبع",if(rows.size==1)" source" else " sources"),style=MaterialTheme.typography.bodyMedium)
    }
    if(rows.isNotEmpty())PanelBox{
        for((index,pair) in rows.withIndex()){
            val (p,type)=pair
            val sms=type==Channel.SMS
            val access=remember(tick,type){if(sms)ctx.hasSms() else ctx.hasListener()}
            val enabled=if(s.demo)sms && p.parent.isNotEmpty() else remember(p.id,type,tick){Consent.active(ctx,p.id,type)}
            val missing=if(s.demo)!sms else !access
            val state=when{
                missing->s.t("نیاز به مجوز","Needs access")
                enabled->s.t("فعال","Enabled")
                else->s.t("خاموش","Disabled")
            }
            val tone=when{missing->PulseTone.WAITING;enabled->PulseTone.GOOD;else->PulseTone.REVIEW}
            if(index>0)HorizontalDivider(color=scheme.outlineVariant)
            Column(Modifier.fillMaxWidth().clickable(enabled=!s.loading){open(p)}.padding(vertical=9.dp)){
                Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp)){
                    Glyph(Mark.BANK,29)
                    Column(Modifier.weight(1f)){
                        Text(name+" – "+if(sms)s.t("پیامک","SMS") else s.t("اعلان بانکی","Bank alert"),style=MaterialTheme.typography.titleSmall)
                        Text("•••• "+s.num(p.suffix),style=MaterialTheme.typography.bodyMedium)
                        val at=if(p.at>0 && p.ok) java.text.DateFormat.getTimeInstance(java.text.DateFormat.SHORT).format(java.util.Date(p.at)) else "—"
                        Hint(s.t("همگام‌سازی: ","Sync: ")+s.num(at))
                        if(narrow)PulseTag(s,state,tone)
                    }
                    if(!narrow)PulseTag(s,state,tone)
                    Switch(checked=enabled,onCheckedChange=null,modifier=Modifier.scale(.83f))
                }
                if(!enabled)Hint(if(missing)s.t("مجوز را در تنظیمات اندروید بررسی کنید.","Review the permission in Android settings.")
                    else s.t("برای دریافت، منبع این کارت را فعال کنید.","Enable this card source to receive signals."))
            }
        }
    }
    StrokeButton(if(owner.id==s.id || s.demo)s.t("اتصال منبع","Connect source") else s.t("باز کردن پروفایل","Open profile"),
        if(owner.id==s.id || s.demo)Mark.PLUS else Mark.NEXT,enabled=!s.loading){open()}
    if(explain)AlertDialog(onDismissRequest={explain=false},title={Text(s.t("نمایش آزمایشی","Preview"))},
        text={Text(s.t("در اتصال واقعی، منبع هر کارت را جداگانه مدیریت کنید.","Pair a profile to manage sources for each card."))},
        confirmButton={TextButton(onClick={explain=false}){Text(s.t("بستن","Close"))}})
}
