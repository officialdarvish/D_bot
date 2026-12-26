package ir.dbot.receipts

import android.app.Notification
import android.app.job.*
import android.content.*
import android.content.pm.PackageManager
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
            context.checkSelfPermission(android.Manifest.permission.RECEIVE_SMS)!=PackageManager.PERMISSION_GRANTED) return
        val pending=goAsync()
        val at=System.currentTimeMillis()
        worker.execute {
            try {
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
    private val worker=Executors.newSingleThreadExecutor()
    override fun onNotificationPosted(posted:StatusBarNotification?) {
        if(posted==null || posted.packageName==DIRECT || posted.packageName==packageName ||
            posted.notification.flags and Notification.FLAG_GROUP_SUMMARY!=0) return
        runCatching { worker.execute {
            try {
                if(!Routing.acceptsPackage(applicationContext,posted.packageName)) return@execute
                val extras=posted.notification.extras
                val title=extras.getCharSequence(Notification.EXTRA_TITLE)?.toString() ?: return@execute
                Routing.receive(applicationContext,posted.packageName,title,posted.postTime) {
                    (extras.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: extras.getCharSequence(Notification.EXTRA_TEXT))?.toString()
                }
            } catch(_:Exception) { /* no notification logs */ }
        } }
    }
    override fun onDestroy() { worker.shutdownNow();super.onDestroy() }
}

class RestoreJobs:BroadcastReceiver() {
    override fun onReceive(context:Context,intent:Intent) {
        if(intent.action==Intent.ACTION_BOOT_COMPLETED || intent.action==Intent.ACTION_MY_PACKAGE_REPLACED)
            schedule(context)
    }
    companion object {
        fun schedule(ctx:Context) {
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
internal fun outcome(reply:Json?,error:Failure?):Outcome=when {
    error==null -> if(reply?.opt("accepted")==true) Outcome.ACK else Outcome.RETRY
    error.license.isNotEmpty() || error.status in listOf(401,403) -> Outcome.REFRESH
    error.status in listOf(400,409,413,415,422) -> Outcome.INVALID
    else -> Outcome.RETRY
}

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
                .setPeriodic(900_000).build())
        }
        fun send(ctx:Context,id:String) {
            runCatching{schedule(ctx)}
            scope.launch { runCatching { lock(id).withLock { flush(Vault(ctx),id) } } }
        }
        private suspend fun flush(v:Vault,id:String):Boolean {
            val p=v.get(id)
            if(p.str("role")!="device")return false
            for(event in p.rows("_queue").take(8)) {
                currentCoroutineContext().ensureActive()
                if(v.get(id).str("token")!=p.str("token"))return true
                val state=try {outcome(p.call("/signals","POST",event),null)}
                    catch(e:Failure){outcome(null,e)}
                    catch(_:java.io.IOException){Outcome.RETRY}
                when(state) {
                    Outcome.ACK,Outcome.INVALID -> v.ack(p,event.getString("event_id"),state==Outcome.INVALID)
                    Outcome.REFRESH -> { v.notice(p,"access");return false }
                    Outcome.RETRY -> { v.notice(p,"retry");return true }
                }
            }
            return v.get(id).rows("_queue").isNotEmpty()
        }
    }
    override suspend fun runWork(id:Int):Boolean=supervisorScope {
        val v=Vault(this@UploadJob)
        val active=v.profiles().filter{it.str("role")=="device" && it.rows("_queue").isNotEmpty()}
        active.map { p ->
            async {
                try {
                    lock(p.uid).withLock { flush(v,p.uid) }
                } catch(e:CancellationException) {
                    throw e
                } catch(_:Exception) {
                    true
                }
            }
        }.awaitAll().any{it}
    }
}
