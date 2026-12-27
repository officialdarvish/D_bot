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

import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.Alignment
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.sp
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.draw.clip

private fun Screen.amount(x:Long)=num("%,d".format(java.util.Locale.US,x))
private fun Screen.shortStatus(status:String)=when(status){
    "suggested"->t("پیشنهادی","Suggested")
    "review"->t("بررسی","Review")
    else->status(status)
}
private fun Screen.mask(row:Json)=row.str("suffix").takeLast(4).takeIf{it.matches(Regex("[0-9]{4}"))}?.let{"•••• "+num(it)} ?: "—"

@Composable private fun Dashboard(s:Screen,vm:ReceiptModel){
    val amounts=s.payload.optJSONArray("confirmed_hourly_irt")
    val hour=s.payload.optInt("local_hour",-1)
    val counts=s.payload.optJSONObject("counts") ?: Json()
    val total=dashboardTotal(s.payload)
    val c=MaterialTheme.colorScheme
    val keys=listOf("confirmed","waiting","review")
    val high=keys.maxOf{counts.optInt(it)}.coerceAtLeast(1)
    var chart by remember{mutableStateOf(false)}
    val headline:@Composable ColumnScope.()->Unit={
        Text(s.t("تأییدشدهٔ امروز","Today's deposits"),style=MaterialTheme.typography.titleSmall)
        val amount=total?.let{s.amount(it)} ?: "—"
        Text(amount,style=if(amount.length>10)MaterialTheme.typography.headlineSmall else MaterialTheme.typography.headlineLarge)
        Hint(s.t("تومان","Toman")+" · "+(if(counts.has("confirmed"))s.num(counts.optInt("confirmed")) else "—")+" "+s.t("تأیید","approved"))
    }
    val chartBars:@Composable ColumnScope.()->Unit={
        for(key in keys){
            Row(Modifier.fillMaxWidth().padding(vertical=4.dp),verticalAlignment=Alignment.CenterVertically,
                horizontalArrangement=Arrangement.spacedBy(7.dp)){
                Text(s.shortStatus(key),Modifier.weight(1f),style=MaterialTheme.typography.bodyMedium)
                val count=counts.optInt(key)
                Box(Modifier.weight(1.3f).height(9.dp).background(c.outlineVariant,RoundedCornerShape(8.dp))){
                    if(count>0)Box(Modifier.fillMaxWidth((count.toFloat()/high).coerceIn(0f,1f)).fillMaxHeight()
                        .background(if(s.dark && key=="waiting")Color(0xFF92D6F8) else c.primary,RoundedCornerShape(8.dp)))
                }
                Text(if(counts.has(key))s.num(count) else "—",Modifier.widthIn(min=18.dp),style=MaterialTheme.typography.labelLarge,textAlign=TextAlign.End)
            }
        }
    }
    PanelBox(Modifier.clickable{chart=!chart}){
        if(compact())Column(Modifier.padding(vertical=10.dp)){headline();chartBars()}
        else Row(Modifier.heightIn(min=111.dp),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(12.dp)){
            Column(Modifier.weight(.88f),verticalArrangement=Arrangement.spacedBy(4.dp),content=headline)
            VerticalDivider(Modifier.height(78.dp))
            Column(Modifier.weight(1.12f),content=chartBars)
        }
        if(chart){
            if(total!=null && amounts!=null) {
                val values=(0..hour).runningFold(0L){sum,i->sum+amounts.optLong(i)}
                Canvas(Modifier.fillMaxWidth().height(64.dp)){
                    val max=values.last().coerceAtLeast(1L)
                    fun point(i:Int)=Offset(size.width*i/values.lastIndex,size.height*(.94f-.87f*values[i].toFloat()/max))
                    for(i in 1..values.lastIndex)drawLine(c.primary,point(i-1),point(i),2.dp.toPx(),StrokeCap.Round)
                }
            }
            Hint(s.num(s.payload.str("day"))+"  "+s.payload.str("timezone"))
            Action(s.t("رسیدهای تأییدشده","Approved receipts")){vm.page(Page.ORDERS,"confirmed")}
        }
    }
    SectionLink(s.t("وضعیت منابع","Source readiness"),s.t("همهٔ منابع","All sources")){vm.page(Page.BANK)}
    val ctx=LocalContext.current
    Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(10.dp)){
        for(type in Channel.entries) {
            val sms=type==Channel.SMS
            val ready=if(s.demo)sms else s.profiles.any{it.belongsTo(s.profile ?: return@any false) &&
                type in it.sources && Consent.active(ctx,it.id,type)}
            val ink=pulseColor(s,if(ready)PulseTone.GOOD else PulseTone.NEUTRAL)
            Row(Modifier.weight(1f).clip(Shape).border(1.dp,if(ready)c.primary else c.outline,Shape)
                .clickable{vm.page(Page.BANK)}.heightIn(min=48.dp).padding(horizontal=10.dp,vertical=5.dp),
                horizontalArrangement=Arrangement.spacedBy(6.dp),verticalAlignment=Alignment.CenterVertically){
                Glyph(if(sms)Mark.SMS else Mark.BANK,20)
                Text(if(sms)s.t("پیامک","SMS") else s.t("اعلان بانک","Bank alert"),Modifier.weight(1f),style=MaterialTheme.typography.labelLarge)
                if(ready && !compact())Glyph(Mark.MATCH,15,ink)
                Text(if(ready)s.t("فعال","Ready") else s.t("بررسی","Check"),style=MaterialTheme.typography.labelMedium,color=ink)
            }
        }
    }
    SectionLink(s.t("آخرین رسیدها","Recent receipts"),s.t("همهٔ رسیدها","All receipts")){vm.page(Page.ORDERS)}
}

@Composable private fun OrderLine(s:Screen,vm:ReceiptModel,row:Json,home:Boolean){
    val c=MaterialTheme.colorScheme
    val status=row.str("status")
    val stamp=s.num(row.str("submitted").substringAfterLast(' ')).ifBlank{"—"}
    val amount=if(row.isNull("amount"))"—" else s.amount(row.optLong("amount"))
    val label=row.str("license_name").ifBlank{row.str(if(s.fa)"bank_fa" else "bank_id")}
    val suffix=s.mask(row)
    val source=when(row.str("source_kind")){
        "bank_notification"->s.t("اعلان بانک","Bank alert")
        "bank_sms"->s.t("پیامک","SMS")
        else->label.ifBlank{"#"+s.num(row.str("id"))}
    }
    val small=compact() || amount.length>9 || row.str("id").length>9 || stamp.length>8
    Column(Modifier.fillMaxWidth().clickable{vm.detail(row.str("id"))}){
        HorizontalDivider()
        Row(Modifier.fillMaxWidth().heightIn(min=if(home)52.dp else 57.dp).padding(horizontal=4.dp,vertical=6.dp),
            verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp)){
            if(home)Box(Modifier.width(4.dp).height(27.dp).background(c.primary,Shape))
            else Glyph(Mark.PAPER,20,c.primary)
            if(small){
                Column(Modifier.weight(1f)){
                    Text(s.money(row.optLong("amount")).takeUnless{row.isNull("amount")} ?: "—",style=MaterialTheme.typography.titleMedium)
                    Hint("#"+s.num(row.str("id"))+" · "+stamp+" · "+suffix)
                    if(label.isNotBlank())Hint(label)
                }
            }else if(home){
                Text(amount,Modifier.weight(1f),style=MaterialTheme.typography.titleMedium)
                Hint(stamp)
                VerticalDivider(Modifier.height(31.dp))
                Column(Modifier.weight(1.28f)){
                    Text(if(suffix=="—")"#"+s.num(row.str("id")) else s.t("کارت ","A/c ")+suffix,style=MaterialTheme.typography.labelLarge)
                    Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(4.dp)){
                        if(row.str("source_kind") in listOf("bank_sms","bank_notification"))
                            Glyph(if(row.str("source_kind")=="bank_sms")Mark.SMS else Mark.BANK,14)
                        if(source!="#"+s.num(row.str("id")) || suffix!="—")Hint(source) else Hint(s.t("تومان","Toman"))
                    }
                }
            }else{
                Column(Modifier.weight(.8f)){
                    Text("#"+s.num(row.str("id")),style=MaterialTheme.typography.titleSmall)
                    Hint(stamp)
                }
                Row(Modifier.weight(1.12f),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(4.dp)){
                    if(suffix!="—")Glyph(Mark.CARD,17)
                    Text(if(suffix!="—")suffix else label.ifEmpty{"—"},style=MaterialTheme.typography.bodyMedium)
                }
                VerticalDivider(Modifier.height(32.dp))
                Column(Modifier.weight(1.15f)){
                    Text(amount,style=MaterialTheme.typography.titleSmall)
                    Hint(s.t("تومان","TOMAN"))
                }
            }
            PulseTag(s,s.shortStatus(status),receiptTone(status),Modifier.widthIn(max=if(small)100.dp else 88.dp))
        }
    }
}

@Composable internal fun Orders(s:Screen,vm:ReceiptModel) {
    var search by remember{mutableStateOf(s.search)}
    var show by remember{mutableStateOf(false)}
    var oldest by remember{mutableStateOf(false)}
    val rows=s.payload.rows("items")
    val c=MaterialTheme.colorScheme
    val focus=LocalFocusManager.current
    val home=s.page==Page.HOME
    fun submit(){focus.clearFocus();vm.page(Page.ORDERS,s.filter,search.trim())}
    LazyColumn(contentPadding=PaddingValues(vertical=10.dp)){
        if(home)item{Dashboard(s,vm)}
        else{
            item{
                Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp)){
                    Row(Modifier.weight(1f).heightIn(min=48.dp).background(c.surface,Shape).border(1.dp,c.outline,Shape).padding(horizontal=10.dp),
                        verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(8.dp)){
                        Glyph(Mark.SEARCH,20)
                        BasicTextField(search,{search=NotificationParser.normalize(it).take(64)},Modifier.weight(1f),singleLine=true,
                            textStyle=MaterialTheme.typography.bodyLarge.copy(color=c.onSurface),cursorBrush=SolidColor(c.primary),
                            keyboardOptions=KeyboardOptions(imeAction=ImeAction.Search),keyboardActions=KeyboardActions(onSearch={submit()}),
                            decorationBox={field->Box{if(search.isEmpty())Text(s.t("جستجو با شناسهٔ سفارش","Search receipts by order ID"),style=MaterialTheme.typography.bodyMedium);field()}})
                        if(search.isNotBlank() || s.search.isNotBlank())TextButton(onClick={submit()}){Text(s.t("بگرد","Find"))}
                    }
                    Box{
                        IconButton({show=true},Modifier.border(1.dp,c.outline,Shape)){Glyph(Mark.FILTER)}
                        DropdownMenu(show,{show=false}){
                            for(key in listOf("","waiting","review","suggested","confirmed","rejected","processing","queued","delivering","simulated")){
                                DropdownMenuItem(text={Text(s.status(key))},onClick={show=false;vm.page(Page.ORDERS,key,s.search)})
                            }
                        }
                    }
                }
                Spacer(Modifier.height(8.dp))
                Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(6.dp)){
                    for(key in listOf("waiting","suggested","review")){
                        val on=s.filter==key
                        val label=if(compact() && key=="suggested")s.t("پیشنهاد","Suggest") else s.shortStatus(key)
                        val count=if(!compact() && s.filter.isEmpty() && !s.payload.optBoolean("more") && s.offset==0) " ("+s.num(rows.count{it.str("status")==key})+")" else ""
                        StrokeButton(label+count,when(key){"suggested"->Mark.MATCH;"review"->Mark.SYNC;else->Mark.CLOCK},Modifier.weight(1f),
                            if(on)c.primary else c.onSurfaceVariant,filled=on){vm.page(Page.ORDERS,if(on)"" else key,s.search)}
                    }
                }
                SectionLink(if(s.filter=="")s.t("رسیدها","Receipts")+" ("+s.num(rows.size)+")" else s.status(s.filter),
                    if(oldest)s.t("قدیمی‌تر ↑","Oldest first ↑") else s.t("جدیدتر ↓","Newest first ↓")){oldest=!oldest}
            }
        }
        if(!s.live && !s.demo && !s.loading)item{ Hint(s.t("تأیید مستقیم در این سرور فعال نیست.","Direct approval is disabled on this server.")) }
        if(rows.isEmpty() && !s.loading && s.error==0)item { Block{Hint(s.t("رسیدی در این فهرست نیست.","No receipts in this view."))} }
        items(if(home)rows.take(7) else if(oldest)rows.reversed() else rows){ row ->OrderLine(s,vm,row,home)}
        item{
            HorizontalDivider()
            if(!home && (s.offset>0 || s.payload.optBoolean("more")))Row(horizontalArrangement=Arrangement.spacedBy(10.dp),verticalAlignment=Alignment.CenterVertically){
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

    var history by remember{mutableStateOf(false)}
    val signal=item.optJSONObject("signal")
    val receipt=item.optJSONObject("receipt")
    val matched=item.str("reason") in setOf("exact_match","local_exact","match")
    val image=s.image?.asImageBitmap()
    val stamp=item.str("submitted")
    val c=MaterialTheme.colorScheme
    val hasImage=image!=null || s.demo
    val canDecide=!s.demo && item.str("approval_snapshot").isNotEmpty() && item.str("case_status")!="open" &&
        s.online==true && (!item.optBoolean("has_image") || image!=null)
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical=14.dp),verticalArrangement=Arrangement.spacedBy(12.dp)) {
        Row(Modifier.fillMaxWidth(),horizontalArrangement=Arrangement.spacedBy(14.dp),verticalAlignment=Alignment.CenterVertically){
            Box(Modifier.weight(.85f).height(190.dp).clip(Shape).border(1.dp,c.outline,Shape)
                .clickable(enabled=hasImage){zoom=true}.padding(11.dp),contentAlignment=Alignment.Center){
                when {
                    image!=null->Image(image,s.t("تصویر رسید","Receipt"),Modifier.fillMaxSize())
                    s.demo->SamplePaper()
                    s.imageError->Hint(s.t("تصویر در دسترس نیست","Image unavailable"))
                    item.optBoolean("has_image")->CircularProgressIndicator()
                    else->Glyph(Mark.IMAGE,36,c.outline)
                }
            }
            VerticalDivider(Modifier.height(184.dp))
            Column(Modifier.weight(1.3f),verticalArrangement=Arrangement.spacedBy(9.dp)){
                Text(s.t("مبلغ","Amount"),style=MaterialTheme.typography.bodyLarge)
                val amount=if(item.isNull("amount"))"—" else s.amount(item.optLong("amount"))
                Text(amount,style=if(amount.length>9 || compact())MaterialTheme.typography.headlineSmall
                    else MaterialTheme.typography.headlineLarge.copy(fontSize=34.sp,lineHeight=38.sp))
                Text(s.t("تومان","TOMAN"),style=MaterialTheme.typography.titleMedium)
                HorizontalDivider()
                for((icon,label) in listOf(Mark.CLOCK to s.num(stamp),Mark.CARD to (s.t("مقصد ","Destination ")+s.mask(item)))){
                    Row(verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(7.dp)){
                        Glyph(icon,19);Text(label.ifBlank{"—"},style=MaterialTheme.typography.bodyMedium)
                    }
                }
            }
        }
        if(s.imageError)Action(s.t("دریافت دوبارهٔ تصویر","Retry image")){vm.refresh()}
        if(zoom && hasImage) Dialog(onDismissRequest={zoom=false}) {
            var scale by remember{mutableFloatStateOf(1f)}
            var offset by remember{mutableStateOf(Offset.Zero)}
            val transform=rememberTransformableState { z,pan,_ ->
                scale=(scale*z).coerceIn(1f,5f)
                offset=if(scale==1f)Offset.Zero else offset+pan
            }
            Box(Modifier.fillMaxWidth().fillMaxHeight(.79f).graphicsLayer{
                scaleX=scale;scaleY=scale;translationX=offset.x;translationY=offset.y
            }.transformable(transform).clickable{zoom=false}){
                if(image!=null)Image(image,s.t("بزرگ‌نمایی رسید","Zoom receipt"),Modifier.fillMaxSize())
                else if(s.demo) SamplePaper()
            }
        }
        Banner(s.t("واریز از بانک استعلام نشده است","Bank settlement not verified"),Mark.ALERT,pulseColor(s,PulseTone.WAITING))
        Text(s.t("منبع و تطبیق","Source & Matching"),style=MaterialTheme.typography.titleLarge)
        Column {
            val source=when(item.str("source_kind")){
                "bank_sms"->s.t("پیامک","SMS")
                "bank_notification"->s.t("اعلان بانکی","Bank alert")
                else->if(signal!=null)s.t("ثبت شده","Received") else "—"
            }
            fun fact(key:String)=signal?.str(key)?.takeIf{it.isNotBlank()}
            val amountOk=matched && fact("amount")!=null && fact("amount")==receipt?.str("amount") && fact("amount")==item.str("amount")
            val suffixOk=matched && fact("suffix")!=null && fact("suffix")==receipt?.str("suffix") && fact("suffix")==item.str("suffix")
            val timeOk=matched && fact("transaction")!=null && item.str("transaction").isNotBlank()
            for((label,value,ok) in listOf(
                Triple(s.t("رویداد بانکی","Source signal"),source,signal!=null),
                Triple(s.t("تطبیق مبلغ","Amount match"),if(fact("amount")==null)"—" else s.money(signal!!.optLong("amount")),amountOk),
                Triple(s.t("تطبیق مقصد","Card match"),if(signal==null)"—" else s.mask(signal),suffixOk),
                Triple(s.t("تطبیق زمان","Time match"),s.num(fact("transaction") ?: "—"),timeOk),
                Triple(s.t("تسویه بانکی","Bank settlement"),s.t("تأیید نشده","Not verified"),false)
            )){
                HorizontalDivider()
                Row(Modifier.heightIn(min=44.dp),verticalAlignment=Alignment.CenterVertically,horizontalArrangement=Arrangement.spacedBy(10.dp)){
                    Glyph(if(ok)Mark.MATCH else Mark.INFO,20,if(ok)pulseColor(s,PulseTone.GOOD) else c.onSurfaceVariant)
                    Text(label,Modifier.weight(1f),style=MaterialTheme.typography.bodyMedium)
                    Text(value,Modifier.weight(1f),style=MaterialTheme.typography.labelLarge,textAlign=TextAlign.End)
                }
            }
        }
        if(!s.demo){
            val summary=listOf(item.str("license_name"),item.str(if(s.fa)"bank_fa" else "bank_id"),s.reason(item.str("reason"))).filter{it.isNotBlank()}
            if(summary.isNotEmpty())Hint(summary.joinToString(" · "))
            if(item.opt("buyer_notified")==false)Hint(s.t("اطلاع‌رسانی به خریدار هنوز ثبت نشده است.","Buyer notification pending."))
            if(item.str("approval_state") in listOf("attention","running","cancelled","queued")) Hint(s.status(item.str("approval_state")))
        }
        if(canDecide || s.demo)Row(horizontalArrangement=Arrangement.spacedBy(12.dp)){
            for(accept in listOf(true,false)){
                StrokeButton(if(accept)s.t("تأیید","Approve") else s.t("رد","Reject"),if(accept)Mark.YES else Mark.NO,
                    Modifier.weight(1f),pulseColor(s,if(accept)PulseTone.GOOD else PulseTone.ERROR),true,!s.loading){
                    decision=accept
                }
            }
        }
        decision?.let{accept->
            if(s.demo)Confirm(s,s.t("پیش‌نمایش","Preview"),s.t("هیچ تغییری در سفارش ثبت نمی‌شود.","No order will be changed."),{decision=null}){}
            else if(canDecide)Confirm(s,if(accept)s.t("تأیید و تحویل","Approve and deliver") else s.t("رد رسید","Reject receipt"),
                s.profile?.host.orEmpty()+"\n#"+s.detail+" • "+s.money(item.getLong("amount"))+"\n"+
                    s.t("قبل از تصمیم گردش حساب را بررسی کنید.","Check the bank statement before deciding."),
                {decision=null}){vm.decide(item,accept)}
        }
        Row(horizontalArrangement=Arrangement.spacedBy(12.dp)){
            StrokeButton(s.t("تصویر رسید","View image"),Mark.IMAGE,Modifier.weight(1f),c.onSurface,true,hasImage){zoom=true}
            StrokeButton(s.t("سابقه","History"),Mark.CLOCK,Modifier.weight(1f),c.onSurface,true){history=!history}
        }
        if(history)Block(s.t("سابقهٔ رسید","Receipt history")){
            InfoRow(s.t("ثبت","Submitted"),stamp)
            if(item.str("confirmed_at").isNotEmpty())InfoRow(s.t("تأیید","Confirmed"),item.str("confirmed_at"))
            for(key in listOf("receipt","signal")) {
                val facts=item.optJSONObject(key)
                Text(if(key=="receipt")s.t("رسید","Receipt") else s.t("رویداد بانکی","Bank event"),fontWeight=FontWeight.Bold)
                Hint(if(facts==null)"—" else listOf(if(facts.isNull("amount"))"—" else s.money(facts.optLong("amount")),
                    s.mask(facts),if(key=="receipt")item.str("transaction") else facts.str("transaction"),facts.str("received"))
                    .filter{it.isNotEmpty()}.joinToString("  ·  "))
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

@Composable private fun SamplePaper(){
    Box(Modifier.fillMaxSize().background(Color(0xFFE9E6DF),RoundedCornerShape(3.dp)),contentAlignment=Alignment.Center){
        Canvas(Modifier.fillMaxSize().padding(10.dp)){
            for(i in 1..13)if(i !in 6..8){
                val y=size.height*i/14
                drawLine(Color(0x40818687),Offset(0f,y),Offset(size.width*(.48f+i%4*.16f),y),4.dp.toPx(),StrokeCap.Round)
            }
        }
        Text("DEMO",color=Color(0xFF545961),style=MaterialTheme.typography.labelLarge)
    }
}
