package ir.dbot.receipts

import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.SystemClock
import android.provider.Telephony
import java.time.ZoneId
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow

internal const val REGISTRY_VERSION=1
internal const val DIRECT="android.telephony.sms"

@Suppress("DEPRECATION")
internal fun Context.certificate(pkg:String):String {
    if(pkg==DIRECT) return ""
    return runCatching {
        val signatures=if(Build.VERSION.SDK_INT>=28)
            packageManager.getPackageInfo(pkg,PackageManager.GET_SIGNING_CERTIFICATES).signingInfo?.apkContentsSigners
        else packageManager.getPackageInfo(pkg,PackageManager.GET_SIGNATURES).signatures
        signatures?.singleOrNull()?.toByteArray()?.digest().orEmpty()
    }.getOrDefault("")
}

internal data class Sample(val id:String,val kind:String,val pkg:String,val title:String,
    val cert:String,val reported:Boolean,val amount:Long?,val time:String,val complete:Boolean)

internal fun candidateSource(a:Json,sms:Boolean,value:String,expected:String):Boolean {
    if(value.isBlank() || '*' in value)return false
    if(expected.isNotEmpty())return value==expected
    val candidates=a.optJSONArray(if(sms)"candidates" else "candidate_packages") ?: return false
    return (0 until candidates.length()).any{candidates.optString(it)==value}
}

internal object Discovery {
    private var profile=""
    private var kind=""
    private var expected=""
    private var started=0L
    private var end=0L
    private val current=MutableStateFlow<Sample?>(null)
    val sample=current.asStateFlow()
    @Volatile var visible=false
    @Synchronized fun cancel() { profile="";expected="";end=0;current.value=null }
    @Synchronized fun begin(id:String,type:String,exact:String) {
        require(visible && id.isNotEmpty() && type in listOf("direct_sms","bank_sms","bank_notification"))
        cancel()
        profile=id
        kind=type
        expected=exact
        started=System.currentTimeMillis()
        end=SystemClock.elapsedRealtime()+300000
    }
    @Synchronized fun waiting(id:String):Boolean =
        visible && id.isNotEmpty() && profile==id && SystemClock.elapsedRealtime()<end
    @Synchronized fun accepts(p:Json,pkg:String,sms:String?,title:String?=null):Boolean {
        if(!waiting(p.uid) || current.value!=null) return false
        val a=p.optJSONObject("account") ?: return false
        if(!a.has("bank_id"))return false
        val smsSource=kind!="bank_notification"
        if(kind=="direct_sms" && pkg!=DIRECT || kind=="bank_sms" && pkg!=sms ||
            !smsSource && (pkg==DIRECT || pkg==sms))return false
        // The default SMS app must be checked before its individual sender title is available.
        if(smsSource && title==null)return true
        val value=if(smsSource)BankParser.senderHint(title!!) else pkg
        return candidateSource(a,smsSource,value,expected)
    }
    @Synchronized fun observe(p:Json,pkg:String,title:String,body:String,posted:Long,cert:String,sms:String?) {
        if(posted<started || !accepts(p,pkg,sms,title)) return
        val a=p.getJSONObject("account")
        if(!title.matches(Regex("[+\\p{L}\\p{N}_ .()‌-]{1,64}")) || title.trim()!=title || title.none{it.isLetterOrDigit()} ||
            Regex("رمز|ورود|تایید|تأیید|otp|password|https?|تومان|ریال|مبلغ|مانده|balance|passcode|verification|\\p{N}{13}",RegexOption.IGNORE_CASE).containsMatchIn(title)
            || !BankParser.candidate(a.str("bank_id"),body)) return
        val parsed=NotificationParser.parse(pkg,body,a.getString("suffix"),ZoneId.of(p.getString("timezone")))
        val hint=BankParser.senderHint(title)
        val reported=listOf("candidates" to hint,"candidate_packages" to pkg).any { (key,value) ->
            a.optJSONArray(key)?.let { list -> (0 until list.length()).any{list.optString(it)==value} }==true
        }
        current.value=Sample(uuid(),if(pkg==DIRECT) "bank_sms" else kind,pkg,title,cert,reported,
            parsed?.getLong("amount_irt"),parsed?.str("transaction_at").orEmpty(),parsed?.has("reference")==true)
    }
    @Synchronized fun approved(id:String,s:Sample):Json {
        if(!waiting(id) || s!=current.value) throw Failure(409)
        return json("action" to "add","confirmed" to true,"sample_complete" to s.complete,
            "source_kind" to s.kind,"app_package" to s.pkg,"notification_title" to s.title,"signing_cert" to s.cert)
    }
}

internal fun syncSources(vault:Vault,p:Json,change:Json?=null) {
    val account=p.getJSONObject("account")
    require(p.str("role")=="device" && BankParser.known(account.str("bank_id")))
    if(account.optInt("registry_version")!=REGISTRY_VERSION ||
        account.optInt("template_version") !in 0..1) throw Failure(426)
    change?.put("bank_id",account.getString("bank_id"))?.put("registry_version",account.getInt("registry_version"))
    val reply=p.call("/bank-sources",if(change==null)"GET" else "POST",change)
    if(reply.str("bank_id")!=account.str("bank_id")) throw Failure(409)
    if(reply.optInt("registry_version")!=REGISTRY_VERSION) throw Failure(426)
    vault.sources(p,reply.getJSONArray("sources"))
    if(change!=null) Discovery.cancel()
}

internal object Routing {
    fun eligible(a:Json,pkg:String,cert:String,now:Long):Boolean {
        if(!a.has("bank_id")) return pkg.isNotEmpty() && (pkg==a.str("package") || pkg==a.str("sms_package"))
        if(a.optInt("registry_version",REGISTRY_VERSION)!=REGISTRY_VERSION ||
            a.optInt("template_version") !in 0..1) return false
        return a.rows("sources").any {
            it.str("app_package")==pkg && it.str("bank_id")==a.str("bank_id") &&
                it.optInt("registry_version")==REGISTRY_VERSION && it.str("approval_status")=="manual_only" &&
                it.optInt("template_version",a.optInt("template_version"))==a.optInt("template_version") &&
                it.optLong("valid_until")>now && it.has("signing_cert") && it.str("signing_cert")==cert
        }
    }

    fun acceptsPackage(ctx:Context,pkg:String,posted:Long):Boolean {
        val cert by lazy { ctx.certificate(pkg) }
        val now=System.currentTimeMillis()/1000
        return Vault(ctx).profiles().any { row ->
            val a=row.optJSONObject("account") ?: return@any false
            Consent.allows(ctx,row,pkg,posted) && (Discovery.accepts(row,pkg,Telephony.Sms.getDefaultSmsPackage(ctx)) ||
                eligible(a,pkg,cert,now))
        }
    }

    fun source(p:Json,pkg:String,title:String,cert:String,sms:String?,now:Long):String? {
        if(p.str("role")!="device") return null
        val a=p.optJSONObject("account") ?: return null
        if(!a.has("bank_id")) {
            if(pkg==DIRECT) return null
            val bank=pkg==a.str("package") && title==a.str("title")
            val text=pkg==a.str("sms_package") && title==a.str("sms_title")
            if(bank==text)return null
            return if(text)"bank_sms" else a.optString("source_kind","bank_notification").takeIf{it in listOf("bank_sms","bank_notification")}
        }
        if(!eligible(a,pkg,cert,now)) return null
        val row=a.rows("sources").singleOrNull {
            it.str("app_package")==pkg && it.str("notification_title")==title &&
            it.optInt("template_version",a.optInt("template_version"))==a.optInt("template_version") &&
            it.str("bank_id")==a.str("bank_id") && it.optInt("registry_version")==REGISTRY_VERSION &&
            it.str("approval_status")=="manual_only" && it.optLong("valid_until")>now &&
            it.has("signing_cert") && it.str("signing_cert")==cert
        } ?: return null
        val kind=row.str("source_kind")
        return kind.takeIf { it==if(pkg==DIRECT || pkg==sms) "bank_sms" else "bank_notification" }
    }

    fun approved(ctx:Context,p:Json,event:Json):Boolean {
        val pkg=event.str("source_package")
        if(pkg.isBlank() || !Consent.allows(ctx,p,pkg))return false
        val a=p.optJSONObject("account") ?: return false
        if(a.str("suffix")!=event.str("suffix"))return false
        val now=System.currentTimeMillis()/1000
        val cert=ctx.certificate(pkg)
        if(!a.has("bank_id") && !event.has("source_title"))return pkg!=DIRECT && eligible(a,pkg,cert,now)
        val sms=if(pkg==DIRECT)null else Telephony.Sms.getDefaultSmsPackage(ctx)
        if(a.has("bank_id") && event.str("signing_cert")!=cert)return false
        return source(p,pkg,event.str("source_title"),cert,sms,now)==event.str("source_kind")
    }

    /** Fetch body lazily only for an exact registered source or an explicit local sample. */
    fun receive(ctx:Context,pkg:String,title:String,posted:Long,body:()->String?) {
        if(title.isEmpty() || title.length>100 || pkg==ctx.packageName) return
        val vault=Vault(ctx)
        val sms=if(pkg==DIRECT) null else Telephony.Sms.getDefaultSmsPackage(ctx)
        val cert=ctx.certificate(pkg)
        val now=System.currentTimeMillis()/1000
        val text by lazy { body()?.takeIf{it.length<=2000} }
        var selected:Pair<Json,Json>?=null
        for(p in vault.profiles().filter{Consent.allows(ctx,it,pkg,posted)}) {
            val a=p.getJSONObject("account")
            if(a.has("bank_id") && Discovery.waiting(p.uid)) {
                if(Discovery.accepts(p,pkg,sms,title)) {
                    Discovery.observe(p,pkg,title,text?:return,posted,cert,sms)
                    continue
                }
            }
            val kind=source(p,pkg,title,cert,sms,now) ?: continue
            val zone=ZoneId.of(p.getString("timezone"))
            val event=if(a.has("bank_id")) BankParser.event(a.str("bank_id"),pkg,text?:return,a.getString("suffix"),zone)
                else NotificationParser.parse(pkg,text?:return,a.getString("suffix"),zone)
            if(event==null) continue
            if(selected!=null) return
            if(a.has("bank_id")) event.put("signing_cert",cert)
            if(p.has("project") || a.has("bank_id")) event.put("source_kind",kind).put("source_title",title)
            selected=p to event
        }
        selected?.let { (p,event) ->
            val accepted=Consent.append(ctx,vault,p,event,posted) ?: return
            if(accepted) UploadJob.send(ctx,p.uid)
            if(p.rows("_queue").size>=500 || accepted && p.rows("_queue").size+1 in listOf(450,500)) runCatching { alert(ctx) }
        }
    }

    private fun alert(ctx:Context) {
        if(Build.VERSION.SDK_INT>=33 && ctx.checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS)
            !=PackageManager.PERMISSION_GRANTED) return
        val manager=ctx.getSystemService(android.app.NotificationManager::class.java) ?: return
        if(!manager.areNotificationsEnabled()) return
        val fa=ctx.getSharedPreferences("appearance",Context.MODE_PRIVATE).getBoolean("fa",true)
        val channel="queue_capacity"
        manager.createNotificationChannel(android.app.NotificationChannel(channel,
            if(fa)"ظرفیت صف" else "Queue capacity",android.app.NotificationManager.IMPORTANCE_DEFAULT))
        manager.notify(5821,android.app.Notification.Builder(ctx,channel)
            .setSmallIcon(android.R.drawable.stat_notify_error).setOnlyAlertOnce(true).setContentTitle("DApp")
            .setVisibility(android.app.Notification.VISIBILITY_PRIVATE)
            .setContentText(if(fa)"ظرفیت صف رو به پایان است. اتصال را بررسی کنید." else "Queue at capacity or nearly full. Check connectivity.")
            .build())
    }
}
