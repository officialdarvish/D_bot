package ir.dbot.receipts

import android.app.Application
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import org.json.JSONArray

internal enum class Page { HOME, ORDERS, BANK, SETTINGS }
internal data class Profile(val id:String,val project:String,val host:String,val suffix:String,val device:Boolean,val parent:String,
    val at:Long=0,val ok:Boolean=false,val events:Int=0,val sources:Set<Channel> = emptySet())
internal data class Screen(
    val fa:Boolean=true,val dark:Boolean=true,val loading:Boolean=true,val error:Int=0,val license:String="",
    val page:Page=Page.HOME,val profiles:List<Profile> = emptyList(),val id:String="",val child:String="",
    val offset:Int=0,val filter:String="",val search:String="",val detail:String="",val payload:Json=Json(),
    val image:Bitmap?=null,val imageError:Boolean=false,val online:Boolean?=null,val queued:Int=0,
    val nearLimit:Boolean=false,val missed:Int=0,val invalid:Int=0,val lastUpload:Long=0,
    val warning:Boolean=false,val live:Boolean=false,val demo:Boolean=false,val adding:Boolean=false,
    val paused:Boolean=false,val blocked:Boolean=false,val archived:List<String> = emptyList(),
    val pollAt:Long=0,val pollOk:Boolean=false,val lastSuccess:Long=0,val missedFrom:Long=0,val missedUntil:Long=0,
    val saved:Boolean=false,val themeMode:String=if(dark)"dark" else "light"
) {
    val profile get()=profiles.firstOrNull{it.id==id}
    val receiver get()=profile?.device==true || child.isNotBlank()
    val licence get()=profile?.project=="dlicence"
}

internal fun safeId(value:String):String {
    require(value.matches(Regex("[A-Za-z0-9_-]{1,64}")))
    return value
}
internal fun orderQuery(s:Screen):String {
    val base="/orders?today="+(s.page==Page.HOME)+"&offset="+s.offset.coerceIn(0,10000)
    val status=if(s.filter.isEmpty()) "" else "&status="+safeId(s.filter)
    if(!s.licence && s.search.isNotEmpty()) require(s.search.toLongOrNull()!=null)
    return base+status+if(s.search.isBlank()) "" else "&order_id="+safeId(s.search)
}
internal fun target(rows:List<Json>,id:String,child:String):Json {
    val owner=rows.singleOrNull { it.uid==id && !it.has("_parent") } ?: throw Failure(401)
    if(child.isEmpty())return owner
    return rows.singleOrNull{it.uid==child && it.str("_parent")==id && it.str("role")=="device" &&
        it.getString("token")==owner.getString("token") && it.str("host")==owner.str("host") &&
        it.str("project")==owner.str("project")} ?: throw Failure(403)
}
private fun decode(bytes:ByteArray):Bitmap? {
    val opts=BitmapFactory.Options().apply {inJustDecodeBounds=true}
    BitmapFactory.decodeByteArray(bytes,0,bytes.size,opts)
    if(opts.outWidth !in 1..16000 || opts.outHeight !in 1..16000)return null
    while(maxOf(opts.outWidth,opts.outHeight)/opts.inSampleSize.coerceAtLeast(1)>2200)
        opts.inSampleSize=opts.inSampleSize.coerceAtLeast(1)*2
    opts.inJustDecodeBounds=false
    return BitmapFactory.decodeByteArray(bytes,0,bytes.size,opts)
}

internal class ReceiptModel(app:Application):AndroidViewModel(app) {
    private val vault=Vault(app)
    private val prefs=app.getSharedPreferences("appearance",Context.MODE_PRIVATE)
    private val mutable=MutableStateFlow(Screen(fa=prefs.getBoolean("fa",true),dark=prefs.getBoolean("dark",true),
        themeMode=prefs.getString("themeMode",null)?.takeIf{it in setOf("dark","light","system")}
            ?: if(prefs.getBoolean("dark",true))"dark" else "light"))
    val state=mutable.asStateFlow()
    private var task:Job?=null
    private var writing=false
    private val ctx get()=getApplication<Application>()
    init { load(Screen(),reset=true) }

    fun language(fa:Boolean) {
        prefs.edit().putBoolean("fa",fa).apply()
        mutable.update{it.copy(fa=fa)}
    }
    fun theme(mode:String) {
        require(mode in setOf("system","dark","light"))
        // Retain the old dark flag for compatibility with the earlier APK.
        val dark=if(mode=="system")state.value.dark else mode=="dark"
        prefs.edit().putString("themeMode",mode).putBoolean("dark",dark).apply()
        mutable.update{it.copy(dark=dark,themeMode=mode)}
    }
    fun clearError(){mutable.update{it.copy(error=0,saved=false)}}
    fun refresh(silent:Boolean=false){
        if(!state.value.loading && !writing && !state.value.adding && !state.value.demo && task?.isActive!=true)
            load(state.value,quiet=silent)
    }
    fun page(page:Page,filter:String="",search:String="",offset:Int=0,child:String="",detail:String=""){
        if(writing)return
        Discovery.cancel()
        val s=state.value
        load(s.copy(page=page,filter=filter,search=search,offset=offset,child=child,detail=detail,adding=false))
    }
    fun detail(id:String) {
        val s=state.value
        page(s.page,s.filter,s.search,s.offset,detail=id)
    }
    fun add(on:Boolean) {
        if(writing)return
        Discovery.cancel()
        task?.cancel()
        mutable.update{it.copy(adding=on,loading=false,error=0)}
        if(!on)load(state.value)
    }
    fun demo(on:Boolean) {
        if(writing)return
        load(Screen(demo=on),reset=true)
    }
    private fun stopMonitor(){ctx.stopService(Intent(ctx,ReceiptMonitor::class.java))}
    fun pair(raw:String)=write(reset=true) {
        val link=Link(raw.trim())
        val id=vault.requestId(link)
        fun request(check:Boolean)=Panel.request(link.host,"","POST","/pair",json("code" to link.code),id,check)
        val first=request(true)
        // Older panels return the final credential in the first response.
        val result=if(first.optBoolean("preview") && !first.has("token")) {
            vault.checkConnection(first,link.host)
            request(false)
        } else first
        vault.connect(result,link.host)
        stopMonitor()
        RestoreJobs.schedule(ctx)
        ""
    }
    fun select(id:String)=write(reset=true){vault.select(id);stopMonitor();""}
    fun quarantine()=write(reset=true){vault.quarantine(it.id);stopMonitor();""}
    fun disconnect()=write(reset=true){vault.disconnect(it.id);stopMonitor();""}
    private fun active(s:Screen):Json {
        val snapshot=vault.snapshot()
        if(snapshot.str("active")!=s.id)throw Failure(409)
        return target(snapshot.rows("profiles"),s.id,s.child)
    }
    fun decide(item:Json,accept:Boolean)=write { s ->
        require(s.online==true && s.detail==item.str("id") && item.str("approval_snapshot").isNotBlank() &&
            item.str("approval_snapshot")==s.payload.str("approval_snapshot") &&
            item.getLong("amount")==s.payload.getLong("amount") && s.payload.str("case_status")!="open" &&
            (!s.payload.optBoolean("has_image") || s.image!=null))
        val action=if(accept)"approve" else "reject"
        active(s).call("/orders/"+safeId(s.detail)+"/"+action,"POST",
            json("snapshot" to item.getString("approval_snapshot"),"amount" to item.getLong("amount")))
        ""
    }
    fun flag(reason:String)=write { s ->
        require(!s.licence && reason.trim().length in 3..500)
        active(s).call("/orders/"+safeId(s.detail)+"/case","POST",json("reason" to reason.trim()))
        ""
    }
    fun settings(card:String,body:Json)=write { s ->
        require(!s.licence && body.str("mode") in setOf("manual","suggest"))
        active(s).call("/accounts/"+safeId(card),"PUT",body)
        ""
    }
    fun attach(card:Json,bank:String)=write { s ->
        val p=active(s)
        val id=card.getLong("card_id")
        val suffix=card.getString("suffix")
        require(BankParser.known(bank))
        vault.checkCard(p,id,suffix)
        val reply=p.call("/accounts/$id/receiver","POST",json("bank_id" to bank,"suffix" to suffix))
        vault.attach(p,id,suffix,bank,reply).also { RestoreJobs.schedule(ctx) }
    }
    fun changeSource(sample:Sample?,remove:String="")=write { s ->
        val p=active(s)
        val body=if(sample!=null) {
            if(!Consent.allows(ctx,p,sample.pkg))throw Failure(403)
            Discovery.approved(p.uid,sample)
        } else json("action" to "remove","source_id" to remove)
        syncSources(vault,p,body)
        s.child
    }
    fun retry() { val s=state.value;UploadJob.retry(ctx,s.child.ifEmpty{s.id});refresh() }
    private fun write(reset:Boolean=false,block:(Screen)->String) {
        val before=state.value
        if(writing || before.loading || before.demo)return
        writing=true
        task?.cancel()
        mutable.update{it.copy(loading=true,error=0,saved=false)}
        task=viewModelScope.launch {
            try {
                val child=withContext(Dispatchers.IO){block(before)}
                Discovery.cancel()
                writing=false
                load(if(reset) Screen() else before.copy(child=child),reset=reset,saved=true)
            } catch(e:Exception) {
                writing=false
                if(e is CancellationException)throw e
                failure(e)
                if(before.detail.isNotEmpty()) mutable.update{it.copy(payload=Json(),image=null)}
            }
        }
    }
    private fun failure(e:Exception) {
        val code=when(e) {
            is Failure -> e.status
            is IllegalArgumentException,is java.net.URISyntaxException -> 400
            is java.io.IOException -> 503
            else -> 500
        }
        mutable.update{it.copy(loading=false,online=false,error=code,license=(e as? Failure)?.license.orEmpty())}
    }
    private fun load(next:Screen,reset:Boolean=false,quiet:Boolean=false,saved:Boolean=false) {
        task?.cancel()
        val base=next.copy(fa=state.value.fa,dark=state.value.dark,themeMode=state.value.themeMode,loading=!quiet,error=0,saved=saved,
            payload=if(quiet)next.payload else Json(),image=if(quiet)next.image else null,imageError=false)
        mutable.value=base
        task=viewModelScope.launch {
            try {
                if(base.demo) {
                    mutable.value=preview(base)
                    return@launch
                }
                val data=withContext(Dispatchers.IO){vault.snapshot()}
                val rows=data.rows("profiles")
                val id=data.str("active")
                require(reset || base.id==id)
                val profiles=withContext(Dispatchers.IO){
                    val now=System.currentTimeMillis()/1000
                    val sms=runCatching{android.provider.Telephony.Sms.getDefaultSmsPackage(ctx)}.getOrNull()
                    val certificates=mutableMapOf<String,String>()
                    rows.map{Profile(it.uid,it.optString("project","dbot"),it.str("host"),
                    it.optJSONObject("account")?.str("suffix").orEmpty(),it.str("role")=="device",it.str("_parent"),
                    it.optLong("_pollAt"),it.optBoolean("_pollOk"),it.rows("_queue").size,
                    receiverChannels(it,now,sms){pkg->certificates.getOrPut(pkg){ctx.certificate(pkg)}})}
                }
                val p=if(id.isEmpty())null else target(rows,id,base.child)
                val related=rows.filter{it.uid==id || it.str("_parent")==id}
                val s=base.copy(profiles=profiles,id=id,queued=related.sumOf{it.rows("_queue").size},
                    paused=related.any{it.str("_sync")=="paused"},blocked=related.any(::canArchive),
                    archived=data.rows("_held").map { row ->
                        val queue=row.rows("events")
                        row.str("project")+" • "+row.str("host")+" • "+queue.size+" • "+
                            queue.first().str("transaction_at")+" – "+queue.last().str("transaction_at")
                    },
                    missedFrom=related.map{it.optLong("_missedFrom")}.filter{it>0}.minOrNull()?:0,
                    missedUntil=related.maxOfOrNull{it.optLong("_missedUntil")}?:0,
                    pollAt=p?.optLong("_pollAt")?:0,pollOk=p?.optBoolean("_pollOk")==true,
                    lastSuccess=p?.optLong("_lastSuccess")?:0,
                    nearLimit=related.any{it.rows("_queue").size>=450},
                    missed=related.sumOf{it.optInt("_unaccepted")},
                    invalid=related.sumOf{it.optInt("_invalid")},
                    lastUpload=related.maxOfOrNull{it.optLong("_lastUpload")}?:0L,
                    warning=related.any{it.str("_warning").isNotEmpty() || it.str("_sync").isNotEmpty()},
                    live=p?.optBoolean("live_approval")==true,
                    page=if(p?.str("role")=="device" && base.page!=Page.SETTINGS)Page.BANK else base.page)
                mutable.update{current -> s.copy(loading=p!=null && !quiet,fa=current.fa,dark=current.dark,themeMode=current.themeMode)}
                if(p==null)return@launch
                if(s.receiver && s.page==Page.BANK) mutable.update{it.copy(payload=p.getJSONObject("account"))}
                val result=withContext(Dispatchers.IO) {
                    when {
                        s.page==Page.SETTINGS -> when {
                            !s.licence -> p.call("/heartbeat")
                            !s.receiver -> p.call("/accounts")
                            p.getJSONObject("account").has("bank_id") -> p.call("/bank-sources")
                            else -> throw Failure(501)
                        }
                        s.receiver -> {
                            if(p.getJSONObject("account").has("bank_id"))syncSources(vault,p)
                            else if(!s.licence)p.call("/heartbeat")
                            vault.get(p.uid).getJSONObject("account")
                        }
                        s.page==Page.BANK -> p.call("/accounts")
                        s.detail.isNotEmpty() -> p.call("/orders/"+safeId(s.detail))
                        else -> p.call(orderQuery(s))
                    }
                }
                val hasImage=s.detail.isNotEmpty() && result.optBoolean("has_image")
                val sameReceipt=hasImage && quiet && s.image!=null &&
                    s.payload.str("approval_snapshot")==result.str("approval_snapshot") &&
                    s.payload.str("submitted")==result.str("submitted") &&
                    s.payload.str("amount")==result.str("amount")
                // Discard any old image before presenting a replacement snapshot.
                mutable.update{it.copy(payload=result,loading=false,online=true,license="",
                    image=if(sameReceipt)s.image else null)}
                if(hasImage && !sameReceipt) {
                    val bitmap=withContext(Dispatchers.IO) {
                        runCatching { decode(p.call("/orders/"+safeId(s.detail)+"/image").get("bytes") as ByteArray) }.getOrNull()
                    }
                    mutable.update{it.copy(image=bitmap,imageError=bitmap==null)}
                }
            } catch(e:Exception) {
                if(e is CancellationException) throw e
                failure(e)
            }
        }
    }
}

/** Synthetic examples confined to the explicitly selected, offline preview. */
private fun preview(s:Screen):Screen {
    val statuses=listOf("waiting","suggested","suggested","review","suggested","waiting","suggested","waiting")
    val rows=statuses.mapIndexed{i,state->
        val amount=listOf(220000,125000,780000,200000,650000,375000,500000,110000)[i]
        val suffix=if(i in setOf(0,2,4,6))"2984" else "7712"
        val stamp=listOf("10:18","10:07","10:02","09:43","09:20","08:58","08:41","08:27")[i]
        val facts=json("amount" to amount,"suffix" to suffix,"transaction" to stamp)
        json("id" to (1042-i).toString(),"status" to state,"amount" to amount,"suffix" to suffix,
            "submitted" to stamp,"transaction" to stamp,"signal" to facts,"receipt" to facts,
            "source_kind" to if(i%3==1)"bank_notification" else "bank_sms","reason" to "exact_match")
    }
    val data=when{
        s.detail.isNotEmpty()->rows.first{it.str("id")==s.detail}
        s.page==Page.BANK->json("items" to JSONArray())
        else->json("items" to JSONArray(rows.filter{(s.filter.isEmpty() || it.str("status")==s.filter) &&
            (s.search.isEmpty() || it.str("id")==s.search)}),"counts" to json("confirmed" to 24,"review" to 3,"waiting" to 8),
            "local_hour" to 10,"confirmed_hourly_irt" to JSONArray(List(24){if(it in 6..10)1_150_000 else 0}))
    }
    val now=System.currentTimeMillis()
    val profiles=listOf(Profile("demo","dbot","example.test","",false,"",now-120000,true,4),
        Profile("child","dbot","example.test","2984",true,"demo",now-120000,true,0,Channel.entries.toSet()),
        Profile("other","dlicence","example.test","7712",true,"",now-60000,true,1,setOf(Channel.SMS)))
    return s.copy(id="demo",profiles=profiles,payload=data,loading=false,pollAt=now-120000,
        lastSuccess=now-120000,queued=4,pollOk=true)
}
