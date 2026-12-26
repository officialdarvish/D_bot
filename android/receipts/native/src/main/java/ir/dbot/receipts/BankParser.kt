package ir.dbot.receipts

import java.time.*
import java.util.regex.Pattern

internal object NotificationParser {
    private val CREDIT = Pattern.compile("واریز(?:[ \\t]+موفق)?|بستانکار|\\bcredit(?:ed)?\\b", Pattern.CASE_INSENSITIVE)
    private val REJECT = Pattern.compile(
        "واریز انجام نشد|موفق نبود|رد شد|تایید نشد|نامعتبر|برداشت|خرید|ناموفق|لغو|رمز|آزمایشی|تستی|تایید|تأیید|کد ورود|کد فعالسازی|کد فعال سازی|کد احراز|کد دسترسی|گذرواژه|یکبار|یک بار مصرف|برگشت|برگشتی|عودت|استرداد|بازپرداخت|غیرموفق|انتقال *داخلی|انتقال *بین|انتقال *به *خود|جابجایی *داخلی|واریز *معکوس|عودتی|ابطال|کارمزد|در حال بررسی|در انتظار|واریز نشده|حواله خروجی|کد *امنیتی|یکبارمصرف|بین *حساب|تسویه|جایزه|تبلیغ|تخفیف|سود|وام|باشگاه|لینک|پرداخت قبض|بدهکار|عدم واریز|واریز نشد|واریز نشده|برداشـت"
        + "|(?:https?[:/]|www[.]|[a-z0-9-]+[.][a-z]{2,}|@)|(?:[-−–] *[0-9][0-9,٬]* *[ریالتومن]|(?:مبلغ|واریز) *[:：]? *[-−–]|[0-9] *[−–-] *(?:ریال|تومان|irt|irr|rial|toman))"
        + "|otp|password|verification|passcode|login code|security code|auth code|one.time|debit|failed|withdraw|revers|refund|purchase|internal|transfer between|balance only|settlement|pending|chargeback|cashback|promo|bonus|cancel|not credited|\\b(?:pin|test)\\b", Pattern.CASE_INSENSITIVE)
    private val AMOUNT = Pattern.compile("(?<![\\d.٫,٬−–-])([0-9][0-9,٬]{0,20})[+ ]?[ \\t]*(تومان|ریال|toman|irt|rial|irr)\\b", Pattern.CASE_INSENSITIVE)
    private val DEST = Pattern.compile("(?:کارت مقصد|حساب مقصد|مقصد|destination)[ \\t:：-]*(?:[0-9]{6}[*•●×xX]{6}|[*•●×xX]*)([0-9][0-9 \\t-]{2,25})(?![0-9*•])", Pattern.CASE_INSENSITIVE)
    private val DATE = Pattern.compile("\\b(\\d{4})[./-](\\d{1,2})[./-](\\d{1,2})\\b")
    private val CLOCK = Pattern.compile("\\b([01]\\d|2[0-3]):([0-5]\\d)(?::([0-5]\\d))?\\b")
    private val REF = Pattern.compile("(?:(?:شماره|کد|شناسه)[ \\t]*(?:پیگیری|رهگیری)|reference|tracking)[ \\t:：]*([0-9]{6,24})(?!\\w)", Pattern.CASE_INSENSITIVE)

    private val COMPACT = Pattern.compile("(?<![0-9])((?:13|14|19|20)[0-9]{2})([01][0-9])([0-3][0-9])(?=[ T-][0-2][0-9]:)")
    private val NEGATIVE = Pattern.compile("(?:^|[\\s:：])[-−–] *[0-9]|[0-9] *[-−–] *(?:$|ریال|تومان|irr|irt|rial|toman)|(?:ریال|تومان|irt|irr|rial|toman) *[-−–]",Pattern.MULTILINE or Pattern.CASE_INSENSITIVE)

    fun rejected(t:String)=REJECT.matcher(t.replace("ـ","")).find() || NEGATIVE.matcher(t).find()
    fun normalize(input:String)=buildString {
        val from="۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يكة"
        for(c in input) {
            if(c.category==CharCategory.FORMAT) continue
            append("01234567890123456789یکه".getOrNull(from.indexOf(c)) ?: c)
        }
    }
    fun credit(t:String):Boolean {
        val m=AMOUNT.matcher(t)
        return CREDIT.matcher(t).find() && m.find() && m.group(1)!!.replace('٬',',')
            .matches(Regex("[0-9]{1,14}|[0-9]{1,3}(?:,[0-9]{3}){1,4}")) && !m.find()
    }
    private fun date(y:Int,m:Int,d:Int):LocalDate {
        if(y in 1900..2200) return LocalDate.of(y,m,d)
        require(y in 1300..1500 && m in 1..12 && d in 1..31)
        val start=LocalDate.of(y+621,3,19)
        val offsets=intArrayOf(0,31,59,90,120,151,181,212,243,273,304,334)
        for(i in 0L..367L) {
            val day=start.plusDays(i)
            val year=day.year-1600
            val n=year+if(day.monthValue>2) 1 else 0
            var days=365*year+(n+3)/4-(n+99)/100+(n+399)/400-80+day.dayOfMonth+offsets[day.monthValue-1]
            var jy=979+33*(days/12053)
            days%=12053
            jy+=4*(days/1461)
            days%=1461
            if(days>365){ jy+=(days-1)/365;days=(days-1)%365 }
            if(jy==y && (if(days<186) 1+days/31 else 7+(days-186)/30)==m &&
                (if(days<186) 1+days%31 else 1+(days-186)%30)==d) return day
        }
        throw DateTimeException("date")
    }
    @JvmStatic fun parse(pkg:String,raw:String,suffix:String,zone:ZoneId):Json? {
        if(raw.length>2000 || !suffix.matches(Regex("[0-9]{4}")))return null
        return runCatching {
            val text=COMPACT.matcher(normalize(raw)).replaceAll("$1/$2/$3")
                .replaceFirst(Regex("([0-9]{4}[./-][0-9]{1,2}[./-][0-9]{1,2})[T-]([0-9]{2}:)"),"$1 $2")
            if(rejected(text)) return null
            fun one(pattern:Pattern):java.util.regex.MatchResult {
                val matcher=pattern.matcher(text)
                require(matcher.find())
                val result=matcher.toMatchResult()
                require(!matcher.find())
                return result
            }
            one(CREDIT)
            one(Pattern.compile("(?:کارت مقصد|حساب مقصد|مقصد|destination)",Pattern.CASE_INSENSITIVE))
            val amount=one(AMOUNT)
            val number=amount.group(1)!!.replace('٬',',')
            require(number.matches(Regex("[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+")))
            var value=number.replace(",","").toLong()
            if(amount.group(2)!!.lowercase() in setOf("ریال","rial","irr")){
                require(value%10==0L)
                value/=10
            }
            require(value in 1..10000000000000L)
            val digits=one(DEST).group(1)!!.filter{it in '0'..'9'}
            require(digits.length in setOf(4,16) && digits.endsWith(suffix))
            val day=one(DATE)
            val time=one(CLOCK)
            val local=date(day.group(1)!!.toInt(),day.group(2)!!.toInt(),day.group(3)!!.toInt())
                .atTime(time.group(1)!!.toInt(),time.group(2)!!.toInt(),time.group(3)?.toInt() ?: 0)
            require(zone.rules.getValidOffsets(local).size==1)
            val id=uuid()
            val out=json("event_id" to id,"kind" to "credit","source_package" to pkg,
                "amount_irt" to value,"suffix" to suffix,"transaction_at" to local.atZone(zone).toInstant().toString())
            if(digits.length==16)out.put("destination_proof","$id:$digits".toByteArray().digest())
            if(REF.matcher(text).find()) {
                one(Pattern.compile("(?:شماره|کد|شناسه)[ \\t]*(?:پیگیری|رهگیری)|reference|tracking",Pattern.CASE_INSENSITIVE))
                val ref=one(REF).group(1)!!
                require(ref.any{it!='0'})
                out.put("reference",ref.toByteArray().digest())
            }
            out
        }.getOrNull()
    }
}

internal object BankParser {
    private val banks = setOf("melli","sepah","keshavarzi","maskan","bim","edbi","ttbank","post","mellat","tejarat","saderat","refah","en","parsian","saman","karafarin","pasargad","sarmayeh","sina","shahr","day","gardeshgari","iz","middleeast","mehr","resalat","melal","ivbb","eih","icb")
    private const val N = "([0-9]{1,3}(?:[,٬][0-9]{3})+|[0-9]{1,14})"
    private val previews=mapOf(
        "saderat" to Pattern.compile("^(?:پایا: *"+N+"[+] +حساب:|انتقال: *"+N+"[+]\\nحساب:)", Pattern.MULTILINE),
        "middleeast" to Pattern.compile("(?s)بانک خاورمیانه(?:\\nانتقال از اینترنت بانک از کارت [0-9]{4}\\n[+]"+N+"\\n|.*?\\n[+]"+N+"\\n.*?واریز پایا$)", Pattern.MULTILINE),
        "refah" to Pattern.compile("^(?:واریز مبلغ +"+N+" *ریال|پایا *"+N+"[+]) *$", Pattern.MULTILINE),
        "saman" to Pattern.compile("^(?:واریز مبلغ +"+N+" *ریال|[^\\n]{1,60}، +"+N+" +ریال به حساب شما نشست[.]?) *$", Pattern.MULTILINE),
    )
    fun known(bank:String)=bank in banks
    fun supportsPreview(bank:String,version:Int)=version==1 && bank in previews
    @JvmStatic fun senderHint(title:String)=if(title.matches(Regex("[+0-9۰-۹٠-٩]+"))) NotificationParser.normalize(title) else title
    @JvmStatic fun conflicts(host:String,project:String,card:Json,otherHost:String,otherProject:String,other:Json)=
        card.str("suffix")==other.str("suffix") && (host!=otherHost || project!=otherProject || card.str("card_id")!=other.str("card_id"))
    @JvmStatic fun candidate(bank:String,raw:String):Boolean {
        if(!known(bank) || raw.length>2000) return false
        val t=NotificationParser.normalize(raw).trim()
        return !NotificationParser.rejected(t) && (previews[bank]?.matcher(t)?.find()==true || NotificationParser.credit(t))
    }
    @JvmStatic fun event(bank:String,pkg:String,text:String,suffix:String,zone:ZoneId)=
        if(known(bank)) NotificationParser.parse(pkg,text,suffix,zone)?.takeIf{it.has("reference")} else null
}
