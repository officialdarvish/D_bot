package ir.dbot.receipts

import android.content.Intent
import android.net.Uri
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.gestures.rememberTransformableState
import androidx.compose.foundation.gestures.transformable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.*
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog

@Composable private fun Dashboard(s:Screen,vm:ReceiptModel){
    val amounts=s.payload.optJSONArray("confirmed_hourly_irt")
    val hour=s.payload.optInt("local_hour",-1)
    val counts=s.payload.optJSONObject("counts") ?: Json()
    val values=if(amounts?.length()==24 && hour in 0..23)
        (0..hour).runningFold(0L){sum,i->sum+amounts.optLong(i)} else emptyList()
    val progress by animateFloatAsState(if(values.isEmpty())0f else 1f,tween(550),label="revenue")
    Column(Modifier.fillMaxWidth().background(Brush.linearGradient(listOf(Color(0xFF14366D),Color(0xFF085EA5),
        Color(0xFF086674))),RoundedCornerShape(26.dp)).padding(20.dp),verticalArrangement=Arrangement.spacedBy(9.dp)){
        Text(s.t("تأییدشدهٔ امروز","Approved today"),color=Color(0xFFD6EBFF))
        Text(values.lastOrNull()?.let{s.money(it)} ?: s.num(counts.optInt("confirmed")),color=Color.White,
            style=MaterialTheme.typography.headlineMedium,fontWeight=FontWeight.Bold)
        if(values.size>1)Canvas(Modifier.fillMaxWidth().height(78.dp)){
            for(i in 0..3) drawLine(Color.White.copy(alpha=.15f),Offset(0f,size.height*i/3),Offset(size.width,size.height*i/3))
            val high=maxOf(1L,values.last())
            fun point(i:Int)=Offset(size.width*i/values.lastIndex,size.height*(.94f-.87f*progress*values[i].toFloat()/high))
            for(i in 1..values.lastIndex)drawLine(Color(0xFF78F7E5),point(i-1),point(i),3.dp.toPx(),StrokeCap.Round)
            drawCircle(Color.White,4.dp.toPx(),point(values.lastIndex))
        }
        Text(s.num(s.payload.str("day"))+"  "+s.payload.str("timezone"),color=Color.White)
    }
    Row(horizontalArrangement=Arrangement.spacedBy(8.dp)){
        for(status in listOf("confirmed","review","waiting")){
            Surface(onClick={vm.page(Page.ORDERS,status)},modifier=Modifier.weight(1f),shape=Shape,color=MaterialTheme.colorScheme.surface){
                Column(Modifier.padding(12.dp)){
                    Text(s.num(counts.optInt(status)),style=MaterialTheme.typography.headlineSmall,fontWeight=FontWeight.Bold)
                    Hint(s.status(status))
                }
            }
        }
    }
}

@Composable internal fun Orders(s:Screen,vm:ReceiptModel) {
    var search by remember{mutableStateOf(s.search)}
    val rows=s.payload.rows("items")
    val home=s.page==Page.HOME
    LazyColumn(verticalArrangement=Arrangement.spacedBy(Gap),contentPadding=PaddingValues(vertical=12.dp)){
        if(home) {
            item{Dashboard(s,vm)}
            item{Text(s.t("آخرین رسیدها","Latest receipts"),style=MaterialTheme.typography.titleLarge)}
        } else {
            item{Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp)){
                OutlinedTextField(search,{search=NotificationParser.normalize(it).take(64)},Modifier.weight(1f),
                    label={Text(s.t("شناسه سفارش","Order ID"))},singleLine=true)
                Button(onClick={vm.page(Page.ORDERS,s.filter,search.trim())}){Text(s.t("جستجو","Find"))}
            }}
            item{Row(Modifier.horizontalScroll(rememberScrollState()),horizontalArrangement=Arrangement.spacedBy(7.dp)){
                for(f in listOf("","waiting","review","suggested","confirmed","rejected","processing","queued","delivering","simulated")){
                    FilterChip(s.filter==f,{vm.page(Page.ORDERS,f,s.search)},{Text(s.status(f))})
                }
            }}
        }
        if(!s.live && !s.demo && !s.loading)item{ Hint(s.t("تأیید مستقیم در این سرور فعال نیست.","Direct approval is disabled on this server.")) }
        if(rows.isEmpty() && !s.loading && s.error==0)item { Block{Hint(s.t("رسیدی در این فهرست نیست.","No receipts in this view."))} }
        items(if(home)rows.take(5) else rows){ row ->
            val status=row.str("status")
            val tone=when(status){"confirmed"->if(s.dark)Color(0xFF60DEBB) else Color(0xFF006453)
                "rejected"->MaterialTheme.colorScheme.error
                else->MaterialTheme.colorScheme.primary}
            Surface(onClick={vm.detail(row.str("id"))},shape=Shape,modifier=Modifier.fillMaxWidth()){
                Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(6.dp)){
                    Row(horizontalArrangement=Arrangement.spacedBy(8.dp),verticalAlignment=Alignment.CenterVertically){
                        Box(Modifier.size(9.dp).background(tone,RoundedCornerShape(8.dp)))
                        Text(s.status(status),color=tone,modifier=Modifier.weight(1f))
                        Hint("#"+row.str("id"))
                    }
                    Text(s.money(row.optLong("amount")),style=MaterialTheme.typography.titleLarge,fontWeight=FontWeight.Bold)
                    Hint(listOf(row.str(if(s.fa)"bank_fa" else "bank_id"),row.str("license_name"),s.num(row.str("submitted"))).filter{it.isNotBlank()}.joinToString("  ·  "))
                }
            }
        }
        item{
            if(home)Action(s.t("تاریخچهٔ تراکنش‌ها","Transaction history")){vm.page(Page.ORDERS)}
            else Row(horizontalArrangement=Arrangement.spacedBy(10.dp),verticalAlignment=Alignment.CenterVertically){
                TextButton(onClick={vm.page(Page.ORDERS,s.filter,s.search,s.offset-50)},enabled=s.offset>0){Text(s.t("قبلی","Previous"))}
                Text(s.num(1+s.offset/50))
                TextButton(onClick={vm.page(Page.ORDERS,s.filter,s.search,s.offset+50)},
                    enabled=s.payload.optBoolean("more") && s.offset<10000){Text(s.t("بعدی","Next"))}
            }
        }
    }
}

private fun Screen.reason(value:String)=when(value) {
    "exact_match","local_exact"->t("مبلغ، مقصد، زمان و پیگیری تطبیق دارند. اصالت واریز مستقلاً استعلام نشده است.","Amount, destination, time and reference match. Settlement was not independently verified.")
    "reference_conflict"->t("شناسه پیگیری متفاوت است.","Reference mismatch.")
    "no_signal"->t("رویداد معتبر دریافت نشده است.","No eligible deposit event.")
    "deadline","late"->t("مهلت تطبیق گذشته است.","Matching window expired.")
    "ambiguous","unreadable_or_conflict"->t("اطلاعات مبهم یا ناسازگار است.","Ambiguous or conflicting evidence.")
    "ceiling"->t("بالاتر از سقف کارت","Card limit exceeded")
    "settling"->t("در انتظار بررسی تکراری بودن","Checking for duplicates")
    "ocr","ocr_timeout"->t("خواندن رسید کامل نشده است.","Receipt extraction incomplete.")
    "delivery_unknown"->t("وضعیت تحویل را در پنل بررسی کنید.","Check delivery in the panel.")
    "case"->t("پرونده باز است.","Case open.")
    ""->""
    "live_evidence_required"->t("برای تحویل خودکار شواهد کافی نیست.","Insufficient evidence for automatic delivery.")
    "existing_order"->t("وضعیت ثبت‌شده در پنل","Recorded by the panel")
    "rejected"->t("رسید رد شد.","Receipt rejected.")
    "match"->t("مبلغ، مقصد و زمان منطبق است.","Amount, destination and time match.")
    "test_only"->t("بدون تحویل واقعی","Simulation only")
    else->t("وضعیت تطبیق را در پنل بررسی کنید.","Review the match in your panel.")
}

@Composable internal fun Detail(s:Screen,vm:ReceiptModel) {
    val item=s.payload
    if(item.str("id")!=s.detail)return
    val ctx=LocalContext.current
    var zoom by remember{mutableStateOf(false)}
    var issue by remember{mutableStateOf("")}
    var decision by remember(item.str("approval_snapshot"),item.optLong("amount")){mutableStateOf<Boolean?>(null)}
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=10.dp),verticalArrangement=Arrangement.spacedBy(Gap)) {
        Block("#"+s.detail+"  ·  "+s.status(item.str("status"))){
            Text(s.money(item.optLong("amount")),style=MaterialTheme.typography.headlineMedium,fontWeight=FontWeight.Bold)
            Hint(listOf(item.str("license_name"),item.str(if(s.fa)"bank_fa" else "bank_id"),"•••• "+item.str("suffix"),item.str("submitted")).filter{it.isNotBlank()}.joinToString("  ·  "))
            if(item.str("confirmed_at").isNotEmpty())Hint(s.t("تأیید در ","Confirmed at ")+item.str("confirmed_at"))
            if(item.opt("buyer_notified")==false) Hint(s.t("اطلاع‌رسانی به خریدار هنوز ثبت نشده است.","Buyer notification pending."))
            if(item.str("approval_state") in listOf("attention","running","cancelled","queued")) Hint(s.status(item.str("approval_state")))
        }
        if(s.image!=null) {
            val image=s.image.asImageBitmap()
            Image(image,s.t("تصویر رسید","Receipt"),Modifier.fillMaxWidth().heightIn(max=360.dp).clickable{zoom=true})
            if(zoom) Dialog(onDismissRequest={zoom=false}) {
                var scale by remember{mutableFloatStateOf(1f)}
                var offset by remember{mutableStateOf(Offset.Zero)}
                val transform=rememberTransformableState { z,pan,_ ->
                    scale=(scale*z).coerceIn(1f,5f)
                    offset=if(scale==1f)Offset.Zero else offset+pan
                }
                Image(image,s.t("بزرگ‌نمایی رسید","Zoom receipt"),Modifier.fillMaxSize().graphicsLayer{
                    scaleX=scale;scaleY=scale;translationX=offset.x;translationY=offset.y
                }.transformable(transform).clickable{zoom=false})
            }
        } else if(s.imageError)Hint(s.t("دریافت تصویر ناموفق بود. تازه‌سازی کنید.","Image unavailable. Refresh to retry."))
        else if(item.optBoolean("has_image")) LinearProgressIndicator(Modifier.fillMaxWidth())
        Block(s.t("مقایسهٔ رسید و واریز","Receipt and deposit")){
            for(key in listOf("receipt","signal")) {
                val facts=item.optJSONObject(key)
                Text(if(key=="receipt")s.t("رسید","Receipt") else s.t("رویداد بانکی","Bank event"),fontWeight=FontWeight.Bold)
                Hint(if(facts==null)"—" else listOf(if(facts.isNull("amount"))"—" else s.money(facts.optLong("amount")),
                    "•••• "+facts.str("suffix"),if(key=="receipt")item.str("transaction") else facts.str("transaction"),facts.str("received"))
                    .filter{it.isNotEmpty()}.joinToString("  ·  "))
            }
            Hint(s.reason(item.str("reason")))
        }
        if(!s.demo && item.str("approval_snapshot").isNotEmpty() && item.str("case_status")!="open" && s.online==true &&
            (!item.optBoolean("has_image") || s.image!=null)){
            Action(s.t("تأیید پرداخت","Approve payment"),!s.loading,true){decision=true}
            Action(s.t("رد رسید","Reject receipt"),!s.loading){decision=false}
            decision?.let { accept ->
                Confirm(s,if(accept)s.t("تأیید و تحویل","Approve and deliver") else s.t("رد رسید","Reject receipt"),
                    s.profile?.host.orEmpty()+"\n#"+s.detail+" • "+s.money(item.getLong("amount"))+"\n"+
                        s.t("قبل از تصمیم گردش حساب را بررسی کنید.","Check the bank statement before deciding."),
                    {decision=null}){vm.decide(item,accept)}
            }
        }
        if(!s.demo && !s.licence) {
            if(item.str("case_status")!="open") {
                OutlinedTextField(issue,{issue=it.take(500)},Modifier.fillMaxWidth(),label={Text(s.t("شرح مشکل","Describe the issue"))})
                Action(s.t("ثبت پرونده","Open case"),issue.trim().length>=3 && !s.loading){vm.flag(issue)}
            }
            val url=item.str("bot_link")
            if(url.matches(Regex("https://t[.]me/[A-Za-z0-9_]{5,32}[?]start=rc_[A-Za-z0-9_-]{32}")))
                Action(s.t("پیگیری در ربات","Follow up in Telegram")){runCatching{ctx.startActivity(Intent(Intent.ACTION_VIEW,Uri.parse(url)))}}
        }
    }
}
