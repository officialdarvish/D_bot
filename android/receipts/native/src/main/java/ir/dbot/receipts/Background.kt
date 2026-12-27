package ir.dbot.receipts

import android.app.Notification
import android.app.job.*
import android.content.*
import android.provider.Telephony
import android.service.notification.*
import kotlinx.coroutines.*
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import java.util.concurrent.Executors

class BankSmsReceiver:BroadcastReceiver() {
    companion object { private val worker=Executors.newSingleThreadExecutor() }
    override fun onReceive(context:Context,intent:Intent) {
        if(intent.action!=Telephony.Sms.Intents.SMS_RECEIVED_ACTION ||
            !context.hasSms()) return
        val pending=goAsync()
        val at=System.currentTimeMillis()
        worker.execute {
            try {
                if(Vault(context).profiles().none{Consent.allows(context,it,DIRECT,at)})return@execute
                val parts=Telephony.Sms.Intents.getMessagesFromIntent(intent) ?: return@execute
                if(parts.size !in 1..32) return@execute
                val from=parts.first()?.originatingAddress ?: return@execute
                if(from.length>64 || parts.any{it?.originatingAddress!=from}) return@execute
                Routing.receive(context.applicationContext,DIRECT,from,at) {
                    if(parts.any{it.messageBody==null}) null else parts.joinToString(""){it.messageBody}
                }
            } catch(_:Exception) { /* no raw data in logs */ }
            finally { pending.finish() }
        }
    }
}

class DepositListener:NotificationListenerService() {
    companion object {
        @Volatile var connected=false
            private set
    }
    override fun onListenerConnected() {
        super.onListenerConnected()
        connected=true
    }
    private val worker=Executors.newSingleThreadExecutor()
    override fun onNotificationPosted(posted:StatusBarNotification?) {
        if(posted==null || posted.packageName==DIRECT || posted.packageName==packageName ||
            posted.notification.flags and Notification.FLAG_GROUP_SUMMARY!=0) return
        runCatching { worker.execute {
            try {
                if(!Routing.acceptsPackage(applicationContext,posted.packageName,posted.postTime)) return@execute
                val extras=posted.notification.extras
                val title=extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: return@execute
                Routing.receive(applicationContext,posted.packageName,title,posted.postTime) {
                    (extras.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString()
                }
            } catch(_:Exception) { /* no notification logs */ }
        } }
    }
    override fun onListenerDisconnected() {
        connected=false
        Consent.reconcile(applicationContext)
        super.onListenerDisconnected()
    }
    override fun onDestroy() { connected=false;worker.shutdownNow();super.onDestroy() }
}

class RestoreJobs:BroadcastReceiver() {
    override fun onReceive(context:Context,intent:Intent) {
        if(intent.action==Intent.ACTION_BOOT_COMPLETED || intent.action==Intent.ACTION_MY_PACKAGE_REPLACED)
            schedule(context)
    }
    companion object {
        fun schedule(ctx:Context) {
            runCatching { Consent.reconcile(ctx) }
            runCatching { HeartbeatJob.schedule(ctx) }
            runCatching { UploadJob.schedule(ctx) }
        }
    }
}

private fun Context.jobs()=requireNotNull(getSystemService(JobScheduler::class.java))
private fun Context.builder(id:Int,type:Class<*>)=JobInfo.Builder(id,ComponentName(this,type))
    .setPersisted(true).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)

abstract class NetworkJob:JobService() {
    private val scope=CoroutineScope(SupervisorJob()+Dispatchers.Main)
    private val active=mutableMapOf<Int,Job>()
    abstract suspend fun runWork(id:Int):Boolean
    override fun onStartJob(params:JobParameters):Boolean {
        val id=params.jobId
        active.remove(id)?.cancel()
        active[id]=scope.launch {
            val retry=try { withContext(Dispatchers.IO){runWork(id)} }
                catch(e:CancellationException){throw e}
                catch(_:Exception){true}
            ensureActive()
            active.remove(id)
            jobFinished(params,retry)
        }
        return true
    }
    override fun onStopJob(params:JobParameters):Boolean {
        active.remove(params.jobId)?.cancel()
        return true
    }
    override fun onDestroy(){scope.cancel();super.onDestroy()}
}

class HeartbeatJob:NetworkJob() {
    companion object {
        private fun enqueue(ctx:Context,id:Int)=ctx.jobs().schedule(ctx.builder(id,HeartbeatJob::class.java)
            .setMinimumLatency(300_000).build())==JobScheduler.RESULT_SUCCESS
        fun schedule(ctx:Context) {
            if((5814..5815).all{ctx.jobs().getPendingJob(it)==null}) enqueue(ctx,5814)
        }
    }
    override suspend fun runWork(id:Int):Boolean {
        val parents=Vault(this).profiles().filterNot{it.has("_parent")}
        if(parents.isEmpty())return false
        for(p in parents) {
            currentCoroutineContext().ensureActive()
            // D Licence has no heartbeat endpoint. Use a read-only role-specific request.
            val path=when {
                p.str("project")!="dlicence" -> "/heartbeat"
                p.str("role")=="review" -> "/accounts"
                p.optJSONObject("account")?.has("bank_id")==true -> "/bank-sources"
                else -> continue
            }
            val ok=runCatching { p.call(path) }.isSuccess
            runCatching { Vault(this).poll(p,ok) }
        }
        currentCoroutineContext().ensureActive()
        val next=if(id==5814)5815 else 5814
        return jobs().getPendingJob(next)==null && !enqueue(this,next)
    }
}

internal enum class Outcome { ACK, INVALID, REFRESH, RETRY }
internal fun outcome(reply:Json?,error:Failure?,id:String=""):Outcome=when {
    error==null -> if(reply?.opt("accepted")==true && (!reply.has("event_id") || reply.str("event_id")==id))
        Outcome.ACK else Outcome.RETRY
    error.license.isNotEmpty() || error.status in listOf(401,403) -> Outcome.REFRESH
    error.status in listOf(400,409,413,415,422) -> Outcome.INVALID
    else -> Outcome.RETRY
}

internal fun retryDelay(failures:Int)=minOf(900_000L,15_000L shl failures.coerceIn(0,6))
internal const val UPLOAD_PERIOD=900_000L
internal const val BATCH_SIZE=8

class UploadJob:NetworkJob() {
    companion object {
        private val locks=java.util.concurrent.ConcurrentHashMap<String,Mutex>()
        private fun lock(id:String)=locks.computeIfAbsent(id){Mutex()}
        private val scope=CoroutineScope(SupervisorJob()+Dispatchers.IO)
        @Synchronized fun schedule(ctx:Context) {
            val scheduler=ctx.jobs()
            if(scheduler.getPendingJob(5812)==null) scheduler.schedule(ctx.builder(5812,UploadJob::class.java)
                .setBackoffCriteria(15000,JobInfo.BACKOFF_POLICY_EXPONENTIAL).build())
            if(scheduler.getPendingJob(5813)==null) scheduler.schedule(ctx.builder(5813,UploadJob::class.java)
                .setPeriodic(UPLOAD_PERIOD).build())
        }
        fun retry(ctx:Context,owner:String) {
            scope.launch {
                val v=Vault(ctx)
                runCatching {
                    v.profiles().filter{it.str("role")=="device" && (it.uid==owner || it.str("_parent")==owner)}
                        .forEach { p -> lock(p.uid).withLock { flush(ctx,v,p.uid,manual=true) } }
                }
                runCatching { schedule(ctx) }
            }
        }
        fun send(ctx:Context,id:String) {
            runCatching{schedule(ctx)}
            scope.launch { runCatching { lock(id).withLock { flush(ctx,Vault(ctx),id) } } }
        }
        private suspend fun flush(ctx:Context,v:Vault,id:String,manual:Boolean=false):Boolean {
            val p=v.get(id)
            if(p.str("role")!="device")return false
            if(!manual && p.optLong("_retryAt")-System.currentTimeMillis() in 1..UPLOAD_PERIOD)return true
            val candidates=p.pending().asSequence().filter{Routing.approved(ctx,p,it)}.take(BATCH_SIZE+1).toList()
            if(candidates.isEmpty() && p.pending().isNotEmpty() && p.str("_sync")!="access") {
                v.notice(p,"paused")
            }
            for(event in candidates.take(BATCH_SIZE)) {
                currentCoroutineContext().ensureActive()
                val current=v.get(id)
                if(current.str("token")!=p.str("token"))return true
                if(!Routing.approved(ctx,current,event))continue
                val eventId=event.getString("event_id")
                val pkg=event.str("source_package")
                val state=try {
                    val reply=p.call("/signals","POST",event) { Consent.track(ctx,p,pkg,it) }
                    outcome(reply,null,eventId)
                } catch(e:Failure){outcome(null,e,eventId)}
                  catch(_:java.io.IOException){Outcome.RETRY}
                  catch(_:org.json.JSONException){Outcome.RETRY}
                  finally { Consent.finish(id,pkg) }
                when(state) {
                    Outcome.ACK,Outcome.INVALID -> v.record(p,eventId,state)
                    Outcome.REFRESH -> { v.notice(p,"access");return false }
                    Outcome.RETRY -> { v.notice(p,"retry");return true }
                }
            }
            return candidates.size>BATCH_SIZE
        }
    }
    override suspend fun runWork(id:Int):Boolean=supervisorScope {
        Consent.reconcile(this@UploadJob)
        val v=Vault(this@UploadJob)
        val active=v.profiles().filter{it.str("role")=="device" && it.rows("_queue").isNotEmpty()}
        active.map { p ->
            async {
                try {
                    lock(p.uid).withLock { flush(this@UploadJob,v,p.uid) }
                } catch(e:CancellationException) {
                    throw e
                } catch(_:Exception) {
                    true
                }
            }
        }.awaitAll().any{it}
    }
}
